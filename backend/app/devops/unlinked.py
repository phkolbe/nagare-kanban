"""Work without a card (plano DevOps §6, DVO-07; NGK-134).

Every PR, branch and deploy the tools tell about becomes a :class:`WorkItem` of the
product, with the card its events named. What has no card is the **No card** box: a
person creates a card in the board's Backlog, links it to a card, or ignores it (Paulo,
07/12/2026: the Dependabot PR, a test branch). Linking takes the item's events along —
the card's Delivery timeline, its links and its waits — as if the key had been there.

Also: the share of the work with a card (items seen in the period, ignored ones left out)
and the **real WIP** of a board — cards in progress plus open PRs without a card — against
the declared WIP.
"""

from __future__ import annotations

from datetime import timedelta
from typing import Any

from sqlalchemy import func, or_, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from ..db import iso, parse_iso, utcnow
from ..models import (
    WORK_ITEM_KINDS,
    Board,
    BoardColumn,
    Card,
    Deployment,
    DevopsEvent,
    DevopsEventCard,
    WorkItem,
    as_dict,
)
from .canonical import Normalized, normalize

FLAG = "devops_unlinked_work"
#: The box shows what moved in the last days (and everything still open).
BOX_DAYS = 30
OPEN_STATES = ("open", "reviewed", "active")

__all__ = [
    "box",
    "link_item",
    "pending_count",
    "record_item",
    "renormalize",
]


async def record_item(
    s: AsyncSession,
    product: str,
    n: Normalized,
    spec: tuple[str, str, str | None] | None,
    card_ids: list[str],
) -> None:
    """Keep the work item an event is about (PR, branch, deploy). The caller commits."""
    if spec is None or spec[0] not in WORK_ITEM_KINDS:
        return
    kind, external_id, state = spec
    external_id = external_id[:300]
    link_key = f"{kind}|{external_id}"[:340]
    item = await s.scalar(
        select(WorkItem).where(WorkItem.product_id == product, WorkItem.link_key == link_key)
    )
    title = n.version if kind == "deployment" else (n.title or None)
    if item is None:
        from ..db import new_id

        item = WorkItem(
            id=new_id(),
            product_id=product,
            link_key=link_key,
            kind=kind,
            external_id=external_id[:300],
            title=title,
            url=n.url,
            repository=n.repository,
            state=state,
            environment=n.environment if kind == "deployment" else None,
            actor=n.actor,
            first_seen_at=n.time,
            last_event_at=n.time,
            events=0,
            card_id=card_ids[0] if card_ids else None,
        )
        try:
            async with s.begin_nested():
                s.add(item)
                await s.flush()
        except IntegrityError:
            item = await s.scalar(
                select(WorkItem).where(
                    WorkItem.product_id == product, WorkItem.link_key == link_key
                )
            )
            if item is None:  # pragma: no cover - the other request rolled back
                return
    item.events = (item.events or 0) + 1
    if n.time >= item.last_event_at:
        if not (kind == "pr" and item.state == "merged" and state == "open"):
            item.state = state
        item.last_event_at = n.time
        item.title = title or item.title
        item.url = n.url or item.url
    if n.time < item.first_seen_at:
        item.first_seen_at = n.time
    if card_ids and not item.card_id:
        item.card_id = card_ids[0]


def renormalize(event: DevopsEvent) -> Normalized:
    """An event as the core read it, rebuilt from what is kept for good (the summary)."""
    summary = dict(event.summary or {})
    content = {
        **summary,
        "pipelineName": summary.get("pipeline"),
        "author": summary.get("actor"),
        "state": summary.get("review_state"),
    }
    return normalize(
        {
            "specversion": "1.0",
            "type": event.type,
            "id": event.event_id,
            "source": event.source,
            "time": event.time,
            "subject": event.subject,
            "data": {"subject": {"id": event.subject, "content": content}},
        }
    )


async def link_item(
    s: AsyncSession,
    item: WorkItem,
    card: dict[str, Any],
    *,
    resolution: str,
    user_id: str | None,
) -> int:
    """Tie ``item`` (and every event it had) to ``card``. Returns how many events moved."""
    from . import waits
    from .core import _upsert_link

    product = item.product_id
    item.card_id = card["id"]
    item.resolution = resolution
    item.resolved_at = utcnow()
    item.resolved_by = user_id
    events = (
        await s.scalars(
            select(DevopsEvent)
            .where(DevopsEvent.product_id == product, DevopsEvent.link_key == item.link_key)
            .order_by(DevopsEvent.time, DevopsEvent.id)
        )
    ).all()
    moved = 0
    replay = []
    for event in events:
        known = await s.scalar(
            select(DevopsEventCard.card_id).where(
                DevopsEventCard.event_id == event.id, DevopsEventCard.card_id == card["id"]
            )
        )
        if known:
            continue
        s.add(DevopsEventCard(event_id=event.id, card_id=card["id"]))
        event.result = "accepted"
        event.card_keys = [*list(event.card_keys or []), card["key"]]
        n = renormalize(event)
        await _upsert_link(s, product, card["id"], n, event.id)
        for deployment in (
            await s.scalars(select(Deployment).where(Deployment.event_id == event.id))
        ).all():
            if card["id"] not in (deployment.card_ids or []):
                deployment.card_ids = [*list(deployment.card_ids or []), card["id"]]
        replay.append((n, event.id))
        moved += 1
    await s.commit()
    # The waits the events tell about (an unreviewed PR since it opened...), in order.
    for n, event_id in replay:
        await waits.on_event(s, n, event_id, [card["id"]], product, promote_now=False)
    await waits.promote(s, card_ids={card["id"]})
    await s.commit()
    return moved


def item_out(item: WorkItem, card_key: str | None = None) -> dict[str, Any]:
    return {
        "id": item.id,
        "kind": item.kind,
        "external_id": item.external_id,
        "title": item.title,
        "url": item.url,
        "repository": item.repository,
        "state": item.state,
        "environment": item.environment,
        "actor": item.actor,
        "first_seen_at": item.first_seen_at,
        "last_event_at": item.last_event_at,
        "events": item.events,
        "card_id": item.card_id,
        "card_key": card_key,
        "resolution": item.resolution,
        "resolved_at": item.resolved_at,
    }


def _since(days: int) -> str:
    moment = parse_iso(utcnow())
    assert moment is not None
    return iso(moment - timedelta(days=days))


def _box_condition(product: str, since: str, ignored: bool) -> list[Any]:
    conditions = [
        WorkItem.product_id == product,
        WorkItem.card_id.is_(None),
        or_(WorkItem.last_event_at >= since, WorkItem.state.in_(OPEN_STATES)),
    ]
    if ignored:
        conditions.append(WorkItem.resolution == "ignored")
    else:
        conditions.append(WorkItem.resolution.is_(None))
    return conditions


async def pending_count(s: AsyncSession, product: str, days: int = BOX_DAYS) -> int:
    return int(
        await s.scalar(
            select(func.count())
            .select_from(WorkItem)
            .where(*_box_condition(product, _since(days), False))
        )
        or 0
    )


async def _declared_wip(s: AsyncSession, board: dict[str, Any]) -> int | None:
    """The board's declared WIP: the whole-flow limit, or the sum of the limits of the
    columns between the commitment point and the delivery point."""
    if board.get("wip_max") is not None:
        return int(board["wip_max"])
    from ..routers.cards import board_columns, column_order, commitment_column, delivery_column

    columns = await board_columns(s, board["id"])
    order = column_order(columns)
    start, end = commitment_column(columns), delivery_column(columns)
    if start is None:
        return None
    limits = [
        c["wip_max"]
        for c in columns
        if order[c["id"]] >= order[start["id"]]
        and (end is None or order[c["id"]] < order[end["id"]])
        and c["wip_max"] is not None
    ]
    return sum(limits) if limits else None


async def box(
    s: AsyncSession,
    product: str,
    *,
    board_id: str | None = None,
    ignored: bool = False,
    days: int = BOX_DAYS,
    limit: int = 200,
) -> dict[str, Any]:
    """The No card box, the share of work with a card and the board's real WIP."""
    since = _since(days)
    items = (
        await s.scalars(
            select(WorkItem)
            .where(*_box_condition(product, since, ignored))
            .order_by(WorkItem.last_event_at.desc(), WorkItem.id)
            .limit(limit)
        )
    ).all()
    seen = (
        await s.execute(
            select(WorkItem.card_id.is_not(None), func.count())
            .where(
                WorkItem.product_id == product,
                WorkItem.last_event_at >= since,
                or_(WorkItem.resolution.is_(None), WorkItem.resolution != "ignored"),
            )
            .group_by(WorkItem.card_id.is_not(None))
        )
    ).all()
    with_card = sum(int(n) for linked, n in seen if linked)
    total = sum(int(n) for _linked, n in seen)
    by_kind = dict.fromkeys(WORK_ITEM_KINDS, 0)
    for item in items:
        by_kind[item.kind] = by_kind.get(item.kind, 0) + 1
    out: dict[str, Any] = {
        "items": [item_out(item) for item in items],
        "pending": await pending_count(s, product, days),
        "by_kind": by_kind,
        "days": days,
        "coverage": {
            "with_card": with_card,
            "total": total,
            "pct": round(with_card / total * 100.0, 1) if total else None,
        },
        "wip": None,
    }
    if board_id:
        board = as_dict(await s.get(Board, board_id)) or {}
        if board and board.get("product_id") == product:
            in_progress = int(
                await s.scalar(
                    select(func.count())
                    .select_from(Card)
                    .join(BoardColumn, BoardColumn.id == Card.column_id)
                    .where(
                        Card.board_id == board_id,
                        Card.archived.is_(False),
                        Card.committed_at.is_not(None),
                        Card.delivered_at.is_(None),
                    )
                )
                or 0
            )
            open_prs = int(
                await s.scalar(
                    select(func.count())
                    .select_from(WorkItem)
                    .where(
                        WorkItem.product_id == product,
                        WorkItem.kind == "pr",
                        WorkItem.card_id.is_(None),
                        WorkItem.resolution.is_(None),
                        WorkItem.state.in_(("open", "reviewed")),
                    )
                )
                or 0
            )
            declared = await _declared_wip(s, board)
            out["wip"] = {
                "board_id": board_id,
                "board_name": board.get("name"),
                "cards_in_progress": in_progress,
                "open_prs_without_card": open_prs,
                "real": in_progress + open_prs,
                "declared": declared,
                "over": declared is not None and in_progress + open_prs > declared,
            }
    return out
