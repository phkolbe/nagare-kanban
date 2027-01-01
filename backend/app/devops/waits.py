"""Invisible waiting becomes a blocker (plano DevOps §6, DVO-06 and DVO-08; NGK-134).

A wait is what the delivery chain shows the card is stuck on: a red pipeline, a PR nobody
reviewed, a pending approval, an open dependency on another team. The event that starts
it opens a :class:`~backend.app.models.DevopsWait`; the event that resolves it closes it.

When a wait lasts longer than the board's limit (DV23: 4 h for a red pipeline, 24 h for a
PR without review and for a pending approval, wall-clock hours; empty switches one off) it
becomes the card's blocker, with the category of the wait. A dependency blocks as soon as
the card is committed. Decisions of the Paulo (07/12/2026):

- **one blocker at a time, in a queue**: a card already blocked (by a person or another
  wait) keeps its blocker; the wait blocks when that one lets go. Blocked time never counts
  twice;
- **the blocker starts when the wait started** (never before the previous blocker ended):
  a pipeline red for 5 h counts 5 h in the Pareto and in the flow efficiency;
- **a person who unblocks by hand releases that wait**: it does not block again; a new wait
  (a new red after a green) may.

The resolving event closes the wait and its blocker at the event's time, and the next wait
of the card in the queue gets its turn. A round in the background (:func:`wait_loop`)
promotes the waits whose limit passed with no event at all.
"""

from __future__ import annotations

import asyncio
import logging
from collections.abc import Iterable
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from .. import heartbeat
from ..db import new_id, seconds_between, utcnow
from ..models import (
    Blocker,
    Board,
    Card,
    CardDependency,
    DevopsWait,
    User,
    as_dict,
)
from ..tenancy import current_product, set_current_product
from ..texts import EN, SUPPORTED_LOCALES, _, current_locale, set_locale
from .canonical import Normalized, looks_like_commit

log = logging.getLogger("nagare.devops")

FEEDBACK = "devops_dev_feedback"
DEPENDENCIES = "devops_dependencies"
ORIGIN = "devops"
#: The blocker category of each wait (the blockers' list, ``schemas.BlockerCategory``).
CATEGORY = {
    "pipeline": "pipeline",
    "review": "review",
    "approval": "approval",
    "dependency": "dependency",
}
LIMIT_FIELDS = {
    "pipeline": "wait_pipeline_hours",
    "review": "wait_review_hours",
    "approval": "wait_approval_hours",
}
DEFAULT_LIMITS = {"pipeline": 4, "review": 24, "approval": 24}

__all__ = [
    "after_move",
    "limits_out",
    "on_event",
    "promote",
    "release_by_person",
    "resolve_dependency",
    "wait_loop",
    "waits_out",
]


def _max(*moments: str | None) -> str:
    return max(m for m in moments if m)


def limits_out(board: dict[str, Any]) -> dict[str, int | None]:
    """A board's wait limits, in hours (``None`` = that wait never blocks)."""
    return {kind: board.get(field) for kind, field in LIMIT_FIELDS.items()}


def _limit_seconds(board: dict[str, Any], kind: str) -> float | None:
    if kind == "dependency":
        return 0.0
    hours = board.get(LIMIT_FIELDS[kind])
    return None if hours is None else float(hours) * 3600.0


async def _flag(s: AsyncSession, product: str, key: str) -> bool:
    from ..deps import is_flag_effective

    previous = current_product()
    set_current_product(product)
    try:
        return await is_flag_effective(s, key)
    finally:
        set_current_product(previous)


# ---------------------------------------------------------------------------
# opening and resolving waits (from events)
# ---------------------------------------------------------------------------


def _pipeline_subject(n: Normalized) -> str:
    name = n.pipeline or "pipeline"
    return f"{name}@{n.branch}"[:340] if n.branch else name[:340]


def _pr_subject(n: Normalized) -> str | None:
    if n.kind != "change" or (not n.number and looks_like_commit(n.subject)):
        return None
    number = n.number or n.subject
    if not number:
        return None
    return (f"{n.repository}#{number}" if n.repository else f"#{number}")[:340]


async def _open(
    s: AsyncSession,
    product: str,
    card_id: str,
    kind: str,
    subject: str,
    started_at: str,
    *,
    title: str | None = None,
    url: str | None = None,
    event_id: str | None = None,
    dependency_id: str | None = None,
) -> bool:
    """Open a wait unless one is open for the same thing, or a later event already
    resolved it (events may arrive out of order)."""
    rows = (
        await s.scalars(
            select(DevopsWait).where(
                DevopsWait.card_id == card_id,
                DevopsWait.kind == kind,
                DevopsWait.subject == subject,
            )
        )
    ).all()
    if any(w.state == "open" for w in rows):
        return False
    if any(w.resolved_at and w.resolved_at > started_at for w in rows):
        return False
    s.add(
        DevopsWait(
            id=new_id(),
            product_id=product,
            card_id=card_id,
            kind=kind,
            subject=subject,
            title=(title or None) and str(title)[:500],
            url=url,
            state="open",
            started_at=started_at,
            event_id=event_id,
            dependency_id=dependency_id,
        )
    )
    await s.flush()
    return True


async def _close_wait(
    s: AsyncSession, wait: DevopsWait, at: str, event_id: str | None
) -> str | None:
    """Close ``wait`` at ``at`` and let its blocker go; returns the card id when a blocker
    was released (so the card's queue moves)."""
    at = _max(at, wait.started_at)
    if wait.state == "open":
        wait.state = "resolved"
    wait.resolved_at = at
    wait.resolved_event_id = event_id
    if not wait.blocker_id:
        return None
    blocker = await s.get(Blocker, wait.blocker_id)
    if blocker is None or blocker.ended_at is not None:
        return None
    blocker.ended_at = _max(at, blocker.started_at)
    await _after_unblock(s, wait.card_id, blocker)
    return wait.card_id


async def _after_unblock(s: AsyncSession, card_id: str, blocker: Blocker) -> None:
    """The card's flag, the history line and the outbound event after a blocker closed."""
    from ..routers.cards import record_event
    from . import outbound

    still = await s.scalar(
        select(Blocker.id).where(
            Blocker.card_id == card_id, Blocker.ended_at.is_(None), Blocker.id != blocker.id
        )
    )
    card = await s.get(Card, card_id)
    if card is None:
        return
    if not still:
        card.is_blocked = False
    row = as_dict(card) or {}
    record_event(
        s,
        row,
        "unblocked",
        actor_id=None,
        field="blocker",
        old_value=blocker.reason,
        at=blocker.ended_at,
    )
    board = as_dict(await s.get(Board, card.board_id)) or {}
    await outbound.card_unblocked(s, row, board, {"id": None, "name": "Nagare"})


async def _resolve(
    s: AsyncSession,
    card_ids: Iterable[str],
    kind: str,
    subject: str,
    at: str,
    event_id: str | None,
) -> set[str]:
    released: set[str] = set()
    ids = list(card_ids)
    if not ids:
        return released
    for wait in (
        await s.scalars(
            select(DevopsWait).where(
                DevopsWait.card_id.in_(ids),
                DevopsWait.kind == kind,
                DevopsWait.subject == subject,
                DevopsWait.state.in_(("open", "released")),
                DevopsWait.resolved_at.is_(None),
                DevopsWait.started_at <= at,
            )
        )
    ).all():
        card = await _close_wait(s, wait, at, event_id)
        if card:
            released.add(card)
    return released


async def on_event(
    s: AsyncSession,
    n: Normalized,
    event_row_id: str,
    card_ids: list[str],
    product: str,
    *,
    promote_now: bool = True,
) -> None:
    """Open or resolve the waits an event tells about, for the cards it names (DVO-06)."""
    if not card_ids or not await _flag(s, product, FEEDBACK):
        return
    touched: set[str] = set(card_ids)
    if n.kind == "pipeline" and n.base.endswith(".finished"):
        subject = _pipeline_subject(n)
        if n.outcome in ("failure", "error"):
            for card_id in card_ids:
                await _open(
                    s,
                    product,
                    card_id,
                    "pipeline",
                    subject,
                    n.time,
                    title=n.pipeline or "pipeline",
                    url=n.url,
                    event_id=event_row_id,
                )
        elif n.outcome == "success":
            await _resolve(s, card_ids, "pipeline", subject, n.time, event_row_id)
    elif n.kind == "change":
        subject = _pr_subject(n)
        if subject:
            if n.base == "dev.cdevents.change.created" and not n.draft:
                for card_id in card_ids:
                    await _open(
                        s,
                        product,
                        card_id,
                        "review",
                        subject,
                        n.time,
                        title=n.title,
                        url=n.url,
                        event_id=event_row_id,
                    )
            elif n.base in (
                "dev.cdevents.change.reviewed",
                "dev.cdevents.change.merged",
                "dev.cdevents.change.abandoned",
            ):
                await _resolve(s, card_ids, "review", subject, n.time, event_row_id)
    elif n.kind == "approval":
        subject = (n.subject or n.title or n.event_id)[:340]
        if n.base == "dev.nagare.ext.approval.requested":
            for card_id in card_ids:
                await _open(
                    s,
                    product,
                    card_id,
                    "approval",
                    subject,
                    n.time,
                    title=n.title or n.subject,
                    url=n.url,
                    event_id=event_row_id,
                )
        else:
            await _resolve(s, card_ids, "approval", subject, n.time, event_row_id)
    await s.flush()
    if promote_now:
        await promote(s, card_ids=touched)
    await s.commit()


# ---------------------------------------------------------------------------
# dependencies (DVO-08)
# ---------------------------------------------------------------------------


async def resolve_dependency(
    s: AsyncSession,
    dependency: CardDependency,
    at: str,
    *,
    event_id: str | None = None,
    user_id: str | None = None,
) -> None:
    """Mark ``dependency`` done and let its ``dependency`` blocker go."""
    if dependency.state != "open":
        return
    dependency.state = "resolved"
    dependency.resolved_at = at
    dependency.resolved_by = user_id
    dependency.resolved_event_id = event_id
    for wait in (
        await s.scalars(
            select(DevopsWait).where(
                DevopsWait.dependency_id == dependency.id, DevopsWait.resolved_at.is_(None)
            )
        )
    ).all():
        await _close_wait(s, wait, at, event_id)
    await s.flush()
    await promote(s, card_ids={dependency.card_id})
    await tell_target(s, dependency, at)


async def tell_target(s: AsyncSession, dependency: CardDependency, at: str) -> None:
    """One more, or one less, waits for the card ``dependency`` points at."""
    from . import outbound

    if dependency.target_card_id:
        await outbound.card_updated(s, dependency.target_card_id, at=at)


async def open_dependency_wait(s: AsyncSession, dependency: CardDependency) -> None:
    """The wait of a new dependency; it blocks once the card is committed."""
    await _open(
        s,
        dependency.product_id,
        dependency.card_id,
        "dependency",
        dependency.id,
        dependency.created_at,
        title=dependency.label,
        url=dependency.url,
        dependency_id=dependency.id,
    )
    await s.flush()
    await promote(s, card_ids={dependency.card_id})


def _same(a: str | None, b: str | None) -> bool:
    return bool(a and b and a.strip().lower() == b.strip().lower())


async def dependencies_on_event(
    s: AsyncSession, n: Normalized, event_row_id: str, product: str
) -> None:
    """A merge or a good deploy may be what another card was waiting for — whatever cards
    the event names (another team's repository usually names none)."""
    if n.trigger == "change_merged" and n.number:
        kind = "pr"
    elif n.trigger == "deployment_succeeded" and n.environment:
        kind = "deployment"
    else:
        return
    rows = (
        await s.scalars(
            select(CardDependency).where(
                CardDependency.product_id == product,
                CardDependency.kind == kind,
                CardDependency.state == "open",
            )
        )
    ).all()
    if not rows or not await _flag(s, product, DEPENDENCIES):
        return
    for dep in rows:
        if kind == "pr":
            hit = str(dep.number or "") == str(n.number) and (
                not dep.repository
                or _same(dep.repository, n.repository)
                or _same(dep.repository.rsplit("/", 1)[-1], (n.repository or "").rsplit("/", 1)[-1])
            )
        else:
            hit = (
                _same(dep.environment, n.environment)
                and (not dep.service or _same(dep.service, n.subject))
                and (not dep.version or _same(dep.version, n.version))
                and n.time >= dep.created_at
            )
        if hit:
            await resolve_dependency(s, dep, n.time, event_id=event_row_id)
    await s.commit()


async def after_move(s: AsyncSession, card_id: str) -> None:
    """After a committed move: a delivered card resolves who depended on it; a card that
    crossed the commitment point gets its dependency waits promoted."""
    card = await s.get(Card, card_id)
    if card is None:
        return
    if card.delivered_at:
        for dep in (
            await s.scalars(
                select(CardDependency).where(
                    CardDependency.target_card_id == card_id, CardDependency.state == "open"
                )
            )
        ).all():
            await resolve_dependency(s, dep, card.delivered_at)
    await promote(s, card_ids={card_id})
    await s.commit()


# ---------------------------------------------------------------------------
# waits become blockers
# ---------------------------------------------------------------------------


def _reason(wait: DevopsWait) -> str:
    title = wait.title or wait.subject
    if wait.kind == "pipeline":
        return _("Pipeline {name} is red", name=title)
    if wait.kind == "review":
        pr = wait.subject.rsplit("#", 1)[-1]
        return _("PR #{number} waiting for review: {title}", number=pr, title=title)
    if wait.kind == "approval":
        return _("Approval pending: {name}", name=title)
    return _("Depends on {label}", label=title)


async def _locale_of(s: AsyncSession, assignee_id: str | None) -> str:
    if assignee_id:
        chosen = await s.scalar(select(User.locale).where(User.id == assignee_id))
        if chosen in SUPPORTED_LOCALES:
            return str(chosen)
    return EN


async def promote(
    s: AsyncSession,
    *,
    card_ids: Iterable[str] | None = None,
    now: str | None = None,
    own_locale: bool = False,
) -> int:
    """Turn the open waits past their limit into blockers, one per card at a time.

    ``card_ids`` limits the round to those cards (after an event or a move); ``None`` is
    the background round over every product. ``own_locale`` writes the reason in the
    language of the card's assignee (the background round has no request to take it from).
    Returns how many blockers were opened. The caller commits.
    """
    from ..avisos import notify_blocked
    from ..routers.cards import record_event
    from . import outbound

    moment = now or utcnow()
    query = (
        select(DevopsWait, Card, Board)
        .join(Card, Card.id == DevopsWait.card_id)
        .join(Board, Board.id == Card.board_id)
        .where(
            DevopsWait.state == "open",
            DevopsWait.blocker_id.is_(None),
            DevopsWait.resolved_at.is_(None),
            Card.archived.is_(False),
            Card.delivered_at.is_(None),
            Board.archived.is_(False),
        )
        .order_by(DevopsWait.started_at, DevopsWait.id)
    )
    if card_ids is not None:
        ids = list(card_ids)
        if not ids:
            return 0
        query = query.where(DevopsWait.card_id.in_(ids))
    rows = (await s.execute(query)).all()
    flags: dict[tuple[str, str], bool] = {}
    blocked_now: set[str] = set()
    opened = 0
    for wait, card, board in rows:
        if card.id in blocked_now:
            continue
        flag = DEPENDENCIES if wait.kind == "dependency" else FEEDBACK
        if (card.product_id, flag) not in flags:
            flags[(card.product_id, flag)] = await _flag(s, card.product_id, flag)
        if not flags[(card.product_id, flag)]:
            continue
        board_row = as_dict(board) or {}
        limit = _limit_seconds(board_row, wait.kind)
        if limit is None:
            continue
        if wait.kind == "dependency":
            if not card.committed_at:
                continue
        elif (seconds_between(wait.started_at, moment) or 0.0) < limit:
            continue
        busy = await s.scalar(
            select(Blocker.id).where(Blocker.card_id == card.id, Blocker.ended_at.is_(None))
        )
        if busy:
            continue
        last_end = await s.scalar(
            select(Blocker.ended_at)
            .where(Blocker.card_id == card.id, Blocker.ended_at.is_not(None))
            .order_by(Blocker.ended_at.desc())
            .limit(1)
        )
        start = _max(wait.started_at, last_end)
        if start > moment:
            start = moment
        token = None
        if own_locale:
            token = set_locale(await _locale_of(s, card.assignee_id))
        try:
            reason = _reason(wait)
        finally:
            if token is not None:
                current_locale.reset(token)
        blocker = Blocker(
            id=new_id(),
            card_id=card.id,
            reason=reason,
            category=CATEGORY[wait.kind],
            started_at=start,
            ended_at=None,
            created_by=None,
            origin=ORIGIN,
        )
        s.add(blocker)
        wait.blocker_id = blocker.id
        card.is_blocked = True
        card_row = as_dict(card) or {}
        record_event(
            s, card_row, "blocked", actor_id=None, field="blocker", new_value=reason, at=moment
        )
        nagare = {"id": None, "name": "Nagare", "email": None}
        await notify_blocked(s, card_row, board_row, nagare, reason)
        await outbound.card_blocked(s, card_row, board_row, nagare, reason)
        await s.flush()
        blocked_now.add(card.id)
        opened += 1
    return opened


async def release_by_person(s: AsyncSession, blocker_ids: list[str], card_id: str) -> None:
    """A person unblocked by hand: the waits behind those blockers do not block again
    (Paulo, 07/12/2026); the next wait of the card may take its turn."""
    if not blocker_ids:
        return
    for wait in (
        await s.scalars(
            select(DevopsWait).where(
                DevopsWait.blocker_id.in_(blocker_ids), DevopsWait.state == "open"
            )
        )
    ).all():
        wait.state = "released"
    await s.flush()
    await promote(s, card_ids={card_id})


async def waits_out(s: AsyncSession, card_id: str, board: dict[str, Any]) -> list[dict[str, Any]]:
    """The card's waits for the Delivery tab: open ones first, then the last resolved."""
    now = utcnow()
    rows = (
        await s.scalars(
            select(DevopsWait)
            .where(DevopsWait.card_id == card_id)
            .order_by(DevopsWait.started_at.desc())
            .limit(50)
        )
    ).all()
    out = []
    for wait in rows:
        limit = _limit_seconds(board, wait.kind)
        end = wait.resolved_at or now
        out.append(
            {
                "id": wait.id,
                "kind": wait.kind,
                "subject": wait.subject,
                "title": wait.title,
                "url": wait.url,
                "state": wait.state,
                "started_at": wait.started_at,
                "resolved_at": wait.resolved_at,
                "seconds": seconds_between(wait.started_at, end),
                "limit_hours": None if limit is None else round(limit / 3600.0, 2),
                "blocking": bool(wait.blocker_id)
                and wait.resolved_at is None
                and wait.state == "open",
                "blocker_id": wait.blocker_id,
                "dependency_id": wait.dependency_id,
            }
        )
    out.sort(key=lambda w: (w["resolved_at"] is not None, w["state"] != "open"))
    return out


# ---------------------------------------------------------------------------
# the background round
# ---------------------------------------------------------------------------


async def check_waits(sessions: async_sessionmaker[AsyncSession], now: str | None = None) -> int:
    """One round over every product: the waits whose limit passed become blockers, and a
    dependency on a card delivered meanwhile resolves. ``now`` is for the tests."""
    async with sessions() as s:
        delivered = (
            await s.execute(
                select(CardDependency, Card.delivered_at)
                .join(Card, Card.id == CardDependency.target_card_id)
                .where(CardDependency.state == "open", Card.delivered_at.is_not(None))
            )
        ).all()
        for dep, delivered_at in delivered:
            await resolve_dependency(s, dep, delivered_at)
        opened = await promote(s, now=now, own_locale=True)
        await s.commit()
    return opened


async def wait_loop(sessions: async_sessionmaker[AsyncSession], interval_s: float) -> None:
    """Background task: a round every ``interval_s`` seconds until the app stops."""
    while True:
        try:
            opened = await check_waits(sessions)
            if opened:
                log.info("devops.waits_round blocked=%s", opened)
            heartbeat.beat("devops_waits")
        except asyncio.CancelledError:
            raise
        except Exception as exc:  # pragma: no cover - a bad round must not kill the loop
            log.exception("devops.waits_round_failed")
            heartbeat.fail("devops_waits", exc)
        await asyncio.sleep(interval_s)
