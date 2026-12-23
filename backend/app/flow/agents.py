"""AI agents in the flow (NGK-137, F5 DevOps, DVO-17; flag ``devops_ai_agents``, Business).

The pain of 2026 the plano DevOps §6 names: agents multiply the PRs, and human review turns
into the bottleneck. This module answers three questions on a board, for the Metrics period:

**Who wrote the code.** Every code change of the board's cards (a PR, or a commit merged
without one) is ``human``, ``agent`` or ``bot`` by :func:`..devops.agents.classify` over
its author events (opening, update, merge, commits). Reviews are not authorship: a
``change.reviewed`` event says who reviewed, and counts in the review load.

**Agents' cards against people's** (Paulo, 10/12/2026: three groups). A card is ``agent``
when all the code linked to it is an agent's, ``human`` when all is a person's and ``mixed``
when both wrote it; bots do not decide the group (a card with only a bot's code, or no code
at all, is outside the comparison and counted apart). For each group: the WIP now, the
system lead time (P50, P85) of the cards delivered in the period, and the rework rate
(delivered cards sent back at least once, DV6).

**The human review load the agents create.** On the agents' PRs first seen in the period:
how many asked for a human review (a ready PR opens a review wait, DVO-06), how many
reviews people did on them, how long the review waited (the review waits of the F2, from
the PR ready to the first review, merge or close; still open, until now) and the share of
all the reviews people did that went to agents' PRs. The people's PRs come alongside to
compare.

No person is named or ranked (as the REP-15): logins are matched against the patterns and
never leave this module.
"""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Iterable, Sequence
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any

from kawa import indicators as _ind
from sqlalchemy import select
from sqlalchemy.orm import Session

from ..db import parse_iso
from ..devops.agents import classify, load_patterns_sync
from ..models import DevopsEvent, DevopsEventCard, DevopsWait
from .metrics import LOW_CONFIDENCE_SAMPLE, MetricsContext, percentile

__all__ = ["FLAG", "GROUPS", "AgentData", "agents", "card_groups", "load"]

FLAG = "devops_ai_agents"
GROUPS = ("agent", "human", "mixed")
_REVIEWED = ".change.reviewed"
_HOUR = 3600.0
_DAY = 86400.0


@dataclass
class Change:
    """One PR (or one commit merged without a PR) of the board's cards."""

    key: str
    kind: str  # ``pr`` or ``commit``
    first_at: datetime | None = None
    cards: set[str] = field(default_factory=set)
    authors: list[str] = field(default_factory=list)
    #: the reviewer kind of every review event
    reviews: list[tuple[datetime | None, str]] = field(default_factory=list)
    author_kind: str = "human"


@dataclass
class AgentData:
    changes: dict[str, Change]
    #: per change key: ``(started, ended)`` of each review wait
    review_waits: dict[str, list[tuple[datetime, datetime | None]]]
    patterns: dict[str, list[str]]


def _chunks(values: Sequence[str], size: int = 500) -> Iterable[Sequence[str]]:
    for start in range(0, len(values), size):
        yield values[start : start + size]


def _change_key(link_key: str | None) -> tuple[str, str] | None:
    """``(kind, key)`` of a PR or commit link key (``pr|repo#12``, ``commit|repo@sha``)."""
    if not link_key or "|" not in link_key:
        return None
    kind, _sep, _rest = link_key.partition("|")
    if kind not in ("pr", "commit"):
        return None
    return kind, link_key


def load(db: Session, ctx: MetricsContext) -> AgentData:
    """The board cards' code events and review waits, in a few queries."""
    product = str(ctx.board.get("product_id") or "nagare")
    patterns = load_patterns_sync(db, product)
    card_ids = list(ctx.records_by_id)
    changes: dict[str, Change] = {}
    event_change: dict[str, str] = {}
    for chunk in _chunks(card_ids):
        rows = db.execute(
            select(
                DevopsEventCard.card_id,
                DevopsEvent.id,
                DevopsEvent.time,
                DevopsEvent.type,
                DevopsEvent.summary,
                DevopsEvent.link_key,
            )
            .join(DevopsEvent, DevopsEvent.id == DevopsEventCard.event_id)
            .where(DevopsEventCard.card_id.in_(chunk), DevopsEvent.kind == "change")
            .order_by(DevopsEvent.time, DevopsEvent.id)
        )
        seen: set[tuple[str, str]] = set()
        for card_id, event_id, time_, type_, summary, link_key in rows:
            parsed = _change_key(link_key)
            if parsed is None:
                continue
            kind, key = parsed
            change = changes.setdefault(key, Change(key=key, kind=kind))
            change.cards.add(str(card_id))
            event_change[str(event_id)] = key
            if (str(event_id), key) in seen:
                continue  # the same event naming two cards counts once
            seen.add((str(event_id), key))
            at = parse_iso(time_)
            if at is not None and (change.first_at is None or at < change.first_at):
                change.first_at = at
            who = classify(dict(summary or {}), patterns)
            if _REVIEWED in str(type_ or ""):
                change.reviews.append((at, who))
            else:
                change.authors.append(who)
    for change in changes.values():
        kinds = set(change.authors)
        # only reviews told about it (no author event): outside the counts
        change.author_kind = (
            "agent" if "agent" in kinds else "human" if "human" in kinds else "bot" if kinds else ""
        )
    review_waits: dict[str, list[tuple[datetime, datetime | None]]] = defaultdict(list)
    for chunk in _chunks(card_ids):
        rows = db.execute(
            select(
                DevopsWait.started_at,
                DevopsWait.resolved_at,
                DevopsWait.subject,
                DevopsEvent.link_key,
            )
            .outerjoin(DevopsEvent, DevopsEvent.id == DevopsWait.event_id)
            .where(DevopsWait.card_id.in_(chunk), DevopsWait.kind == "review")
        )
        done: set[tuple[str, str]] = set()
        for started, resolved, subject, link_key in rows:
            key = link_key if link_key in changes else None
            if key is None:
                continue
            if (key, str(started)) in done:
                continue  # one PR waits once, whatever the number of cards it names
            done.add((key, str(started)))
            begin = parse_iso(started)
            if begin is not None:
                review_waits[key].append((begin, parse_iso(resolved)))
    return AgentData(changes=changes, review_waits=dict(review_waits), patterns=patterns.values)


# ---------------------------------------------------------------------------
# the panel
# ---------------------------------------------------------------------------


def _r(value: float | None, digits: int = 2) -> float | None:
    return None if value is None else round(value, digits)


def _pct(part: float, whole: float) -> float | None:
    return None if not whole else round(100.0 * part / whole, 1)


def _stats(values: Sequence[float]) -> dict[str, Any]:
    return {
        "p50": _r(percentile(values, 50)),
        "p85": _r(percentile(values, 85)),
        "sample_size": len(values),
        "low_confidence": len(values) < LOW_CONFIDENCE_SAMPLE,
    }


def card_groups(data: AgentData) -> dict[str, str]:
    """``agent``, ``human`` or ``mixed`` per card with code; bots do not decide."""
    kinds: dict[str, set[str]] = defaultdict(set)
    for change in data.changes.values():
        if change.author_kind in ("bot", ""):
            continue
        for card_id in change.cards:
            kinds[card_id].add(change.author_kind)
    out: dict[str, str] = {}
    for card_id, found in kinds.items():
        out[card_id] = "mixed" if len(found) > 1 else next(iter(found))
    return out


def _in(moment: datetime | None, start: datetime, end: datetime) -> bool:
    return moment is not None and start <= moment <= end


def _review_block(
    data: AgentData,
    keys: Sequence[str],
    *,
    as_of: datetime,
    start: datetime,
    end: datetime,
) -> dict[str, Any]:
    prs = [data.changes[k] for k in keys if data.changes[k].kind == "pr"]
    waits: list[float] = []
    waited = 0
    waiting_now = 0
    human_reviews = 0
    for change in prs:
        spans = data.review_waits.get(change.key, [])
        if spans:
            waited += 1
        for begin, ended in spans:
            stop = min(ended or as_of, as_of)
            waits.append(max(0.0, (stop - begin).total_seconds()) / _HOUR)
            if ended is None or ended > as_of:
                waiting_now += 1
        human_reviews += sum(
            1
            for at, who in change.reviews
            if who == "human" and (at is None or _in(at, start, end))
        )
    return {
        "prs": len(prs),
        "asked_review": waited,
        "waiting_now": waiting_now,
        "human_reviews": human_reviews,
        "reviews_per_pr": _r(human_reviews / len(prs)) if prs else None,
        "wait_hours": {
            **_stats(waits),
            "total": _r(sum(waits), 1),
        },
    }


def _weekly(ctx: MetricsContext, changes: Sequence[Change]) -> list[dict[str, Any]]:
    """Code changes first seen per week of the period, by author kind (weeks from Monday in
    the workspace's zone, the Kawa's calendar, KAWA-D10)."""
    weeks: list[dict[str, Any]] = []
    cursor = ctx.calendar.week_start(ctx.window_start)
    while cursor <= ctx.window_end and len(weeks) < 60:
        upto = ctx.calendar.next_period(cursor, "week")
        bucket = {"week": ctx.calendar.day(cursor).isoformat(), "human": 0, "agent": 0, "bot": 0}
        for change in changes:
            if change.first_at is not None and cursor <= change.first_at < upto:
                bucket[change.author_kind] += 1
        weeks.append(bucket)
        cursor = upto
    return weeks


def agents(ctx: MetricsContext, data: AgentData) -> dict[str, Any]:
    """The AI agents panel of the Metrics (module docstring)."""
    start, end, as_of = ctx.window_start, ctx.window_end, ctx.as_of
    in_period = [c for c in data.changes.values() if c.author_kind and _in(c.first_at, start, end)]
    by_kind = {kind: 0 for kind in ("human", "agent", "bot")}
    by_type: dict[str, dict[str, int]] = {
        "pr": dict.fromkeys(by_kind, 0),
        "commit": dict.fromkeys(by_kind, 0),
    }
    for change in in_period:
        by_kind[change.author_kind] += 1
        by_type[change.kind][change.author_kind] += 1

    groups_of = card_groups(data)
    returns = ctx.returns
    delivered = ctx.delivered_between(start, end)
    wip = ctx.in_flight_at(as_of)
    groups: list[dict[str, Any]] = []
    for group in GROUPS:
        done = [r for r in delivered if groups_of.get(r.id) == group]
        flow = ctx.snapshot.only(r.flow for r in done)
        leads = _ind.lead_time(flow, basis="system").values
        reworked = _ind.rework(flow, returns).reworked
        groups.append(
            {
                "key": group,
                "wip": sum(1 for r in wip if groups_of.get(r.id) == group),
                "delivered": len(done),
                "lead_time_days": _stats(leads),
                "rework_rate": _pct(reworked, len(done)),
                "reworked": reworked,
            }
        )
    no_code = sum(1 for r in delivered if r.id not in groups_of)

    agent_keys = [c.key for c in in_period if c.author_kind == "agent"]
    human_keys = [c.key for c in in_period if c.author_kind == "human"]
    review_agent = _review_block(data, agent_keys, as_of=as_of, start=start, end=end)
    review_human = _review_block(data, human_keys, as_of=as_of, start=start, end=end)
    all_human_reviews = (
        review_agent["human_reviews"]
        + review_human["human_reviews"]
        + sum(
            1
            for c in in_period
            if c.author_kind == "bot"
            for at, who in c.reviews
            if who == "human" and (at is None or _in(at, start, end))
        )
    )
    review_load = {
        "agent": review_agent,
        "human": review_human,
        "share_of_human_reviews": _pct(review_agent["human_reviews"], all_human_reviews),
        "human_reviews_total": all_human_reviews,
    }
    agent_share = _pct(by_kind["agent"], sum(by_kind.values()))
    return {
        "board_id": ctx.board_id,
        "kind": "ai_agents",
        "changes": {
            "total": len(in_period),
            "by_kind": by_kind,
            "by_type": by_type,
            "agent_share": agent_share,
            "weekly": _weekly(ctx, in_period),
        },
        "groups": groups,
        "delivered": len(delivered),
        "delivered_without_code": no_code,
        "review_load": review_load,
        "patterns": data.patterns,
        "sample_size": len(in_period),
        "low_confidence": len(in_period) < LOW_CONFIDENCE_SAMPLE,
        "meta": {"filters": ctx.filters()},
    }
