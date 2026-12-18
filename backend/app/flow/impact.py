"""The impact report: the numbers of a case study, for any boards and period (NGK-201).

The Paulo decided on 18/12/2026 (decisões EC6, EC10 and EC11 of the Nagare) that a case
study is not a PDF: the Nagare computes its numbers for whichever boards and period are
asked, from the same movement history every other metric reads.

**Only deliveries with trustworthy dates count (EC11).** A board assembled by a load has
many movements stamped in the same minute, and their dates say when the load ran, not when
the work happened. A delivery is left out when its commitment or its delivery falls in a
*bulk minute*: a minute with ``bulk_threshold`` (10) or more movements on the board. Two
exceptions keep real dates in:

* a **round minute**, where every movement has its seconds at zero, is a date someone wrote
  by hand from a record (the loads of October and November had their real days written
  this way, at 12:00, 13:00, 22:00…);
* a card whose timeline was **corrected through the real-dates route** (NGK-144) has its
  dates confirmed by a person, with a reason.

A bulk close stays on its date and is counted apart (EC10): the report says how many
deliveries were left out and in which minutes, never which cards.

**The SLE counts from the commitment** (the system lead time), as the SLE warning does
since R31-a. The other numbers: the customer and system lead time (p50, p85), where the
work waits (mean time per column of the counted deliveries), throughput before and after a
change date, the age of the work in progress and the failure demand.

Nothing here names a card or a person: the report is built to be published (NGK-202).
"""

from __future__ import annotations

from collections import Counter, defaultdict
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from ..db import parse_iso
from ..models import CardEvent, CardMovement
from .intervals import DAY, DONE
from .metrics import LOW_CONFIDENCE_SAMPLE, CardRecord, MetricsContext, percentile

__all__ = [
    "DEFAULT_BULK_THRESHOLD",
    "FORMAT_VERSION",
    "BulkMinutes",
    "anonymise",
    "board_impact",
    "combine",
    "impact_report",
]

#: A minute with this many movements on one board is a load (EC11).
DEFAULT_BULK_THRESHOLD = 10
#: The shape of the report; a frozen case keeps the version it was frozen with (NGK-202).
FORMAT_VERSION = 1


def _r(value: float | None, digits: int = 2) -> float | None:
    return None if value is None else round(float(value), digits)


def _iso(moment: datetime | None) -> str | None:
    return None if moment is None else moment.astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")


def _minute(moment: datetime) -> str:
    return moment.astimezone(UTC).strftime("%Y-%m-%dT%H:%M")


def _stats(values: Sequence[float]) -> dict[str, Any]:
    """``{n, p50, p85, mean}`` in days, with the small-sample warning."""
    count = len(values)
    return {
        "n": count,
        "p50_days": _r(percentile(values, 50), 2),
        "p85_days": _r(percentile(values, 85), 2),
        "mean_days": _r(sum(values) / count, 2) if count else None,
        "low_confidence": count < LOW_CONFIDENCE_SAMPLE,
    }


@dataclass(slots=True)
class BulkMinutes:
    """The board's bulk minutes, and the cards whose dates a person confirmed."""

    #: Movements per bulk minute that is not round (the ones that exclude).
    excluding: dict[str, int]
    #: Bulk minutes kept because every movement in them has its seconds at zero.
    round_minutes: dict[str, int]
    #: Cards corrected through ``PATCH /cards/{id}/timeline``.
    corrected: frozenset[str]

    def trusted(self, record: CardRecord) -> bool:
        """Do the commitment and the delivery of ``record`` carry real dates?"""
        if record.id in self.corrected:
            return True
        for moment in (record.committed_at, record.delivered_at):
            if moment is not None and _minute(moment) in self.excluding:
                return False
        return True

    def reason(self, record: CardRecord) -> str | None:
        """The bulk minute that leaves ``record`` out (the delivery's first)."""
        for moment in (record.delivered_at, record.committed_at):
            if moment is not None and _minute(moment) in self.excluding:
                return _minute(moment)
        return None


def bulk_minutes(db: Session, board_id: str, threshold: int) -> BulkMinutes:
    """Every movement of the board (archived cards too) counted per minute, one query."""
    corrected = frozenset(
        str(card_id)
        for card_id in db.scalars(
            select(CardEvent.card_id).where(
                CardEvent.board_id == board_id,
                CardEvent.event_type == "updated",
                CardEvent.field == "timeline",
            )
        )
    )
    if threshold <= 0:
        return BulkMinutes({}, {}, corrected)
    per_minute: Counter[str] = Counter()
    not_round: set[str] = set()
    for raw in db.scalars(select(CardMovement.moved_at).where(CardMovement.board_id == board_id)):
        moment = parse_iso(raw)
        if moment is None:
            continue
        key = _minute(moment)
        per_minute[key] += 1
        if moment.second or moment.microsecond:
            not_round.add(key)
    excluding: dict[str, int] = {}
    kept: dict[str, int] = {}
    for key, count in per_minute.items():
        if count < threshold:
            continue
        (excluding if key in not_round else kept)[key] = count
    return BulkMinutes(excluding, kept, corrected)


def _time_in_columns(ctx: MetricsContext, records: Sequence[CardRecord]) -> list[dict[str, Any]]:
    """Mean days per column of the counted deliveries, in board order (where work waits).

    Every visit counts (a card sent back sums both passes); the delivery column, where the
    clock stops, is left out. The share is of the summed time before the delivery.
    """
    seconds: dict[str, float] = defaultdict(float)
    cards: dict[str, set[str]] = defaultdict(set)
    for record in records:
        for interval in record.intervals:
            if interval.kind == DONE or interval.is_terminal:
                continue
            seconds[interval.column_id] += interval.seconds
            cards[interval.column_id].add(record.id)
    total = sum(seconds.values())
    count = len(records)
    out: list[dict[str, Any]] = []
    for column in ctx.all_columns:
        column_id = column["id"]
        if column.get("kind") == DONE:
            continue
        spent = seconds.get(column_id, 0.0)
        out.append(
            {
                "column": column.get("name"),
                "kind": column.get("kind"),
                "is_commitment_point": bool(column.get("is_commitment_point")),
                "cards": len(cards.get(column_id, ())),
                "mean_days": _r(spent / DAY / count, 2) if count else None,
                "share_pct": _r(spent / total * 100.0, 1) if total else None,
            }
        )
    return out


def _weekly(records: Iterable[CardRecord], start: datetime, end: datetime) -> dict[str, Any]:
    """Deliveries in ``[start, end)`` and the rate per week."""
    days = max((end - start).total_seconds() / DAY, 0.0)
    delivered = sum(
        1 for r in records if r.delivered_at is not None and start <= r.delivered_at < end
    )
    return {
        "from": _iso(start),
        "to": _iso(end),
        "days": _r(days, 1),
        "delivered": delivered,
        "per_week": _r(delivered / (days / 7.0), 2) if days >= 1 else None,
    }


def _throughput(
    records: Sequence[CardRecord], start: datetime, end: datetime, change: datetime | None
) -> dict[str, Any]:
    """Throughput over the period and, with a change date, before against after it."""
    whole = _weekly(records, start, end)
    out: dict[str, Any] = {"per_week": whole["per_week"], "delivered": whole["delivered"]}
    if change is None or not (start < change < end):
        out["change_date"] = _iso(change)
        out["before"] = out["after"] = None
        out["change_pct"] = None
        return out
    before = _weekly(records, start, change)
    after = _weekly(records, change, end)
    change_pct = None
    if before["per_week"] and after["per_week"] is not None:
        change_pct = _r((after["per_week"] - before["per_week"]) / before["per_week"] * 100.0, 1)
    out.update(
        {"change_date": _iso(change), "before": before, "after": after, "change_pct": change_pct}
    )
    return out


def _wip(ctx: MetricsContext, bulk: BulkMinutes, as_of: datetime) -> dict[str, Any]:
    """The work in progress at ``as_of``: how much, how old, how much past the SLE.

    Ages are measured from the commitment; a card whose commitment fell in a bulk minute
    is counted in the WIP but kept out of the ages (its commitment date is the load's).
    """
    in_flight = [r for r in ctx.records if r.in_flight_at(as_of)]
    trusted = [
        r
        for r in in_flight
        if r.id in bulk.corrected
        or r.committed_at is None
        or _minute(r.committed_at) not in bulk.excluding
    ]
    ages = [a for a in (r.age_days(as_of) for r in trusted) if a is not None]
    sle_days = ctx.board.get("sle_days")
    over = sum(1 for a in ages if sle_days and a > float(sle_days))
    return {
        "as_of": _iso(as_of),
        "count": len(in_flight),
        "aged": len(ages),
        "oldest_days": _r(max(ages), 1) if ages else None,
        "p50_age_days": _r(percentile(ages, 50), 1),
        "p85_age_days": _r(percentile(ages, 85), 1),
        "over_sle": over if sle_days else None,
    }


def board_impact(
    db: Session,
    board: Mapping[str, Any],
    *,
    start: datetime,
    end: datetime,
    change: datetime | None = None,
    bulk_threshold: int = DEFAULT_BULK_THRESHOLD,
    now: datetime | None = None,
) -> tuple[dict[str, Any], dict[str, Any]]:
    """One board's impact numbers, and the raw values :func:`combine` pools.

    ``start``/``end`` bound the delivery dates; the WIP is read at ``min(end, now)``.
    """
    now = now or datetime.now(UTC)
    ctx = MetricsContext(db, board, frm=start, to=end, now=now)
    bulk = bulk_minutes(db, ctx.board_id, bulk_threshold)
    delivered = [r for r in ctx.delivered_between(start, end) if r.committed_at is not None]
    counted = [r for r in delivered if bulk.trusted(r)]
    left_out: Counter[str] = Counter()
    for record in delivered:
        if not bulk.trusted(record):
            left_out[bulk.reason(record) or "?"] += 1

    system = [r.lead.system_days for r in counted if r.lead.system_days is not None]
    customer = [r.lead.customer_days for r in counted if r.lead.customer_days is not None]
    sle_days = board.get("sle_days")
    sle_percentile = board.get("sle_percentile") or 85
    within = sum(1 for v in system if sle_days and v <= float(sle_days))
    sle_pct = _r(within / len(system) * 100.0, 1) if (sle_days and system) else None
    failure = sum(1 for r in counted if r.card.get("demand_type") == "failure")
    as_of = min(end, now)
    period_end = min(end, now)

    numbers = {
        "board_id": ctx.board_id,
        "board_name": board.get("name"),
        "deliveries": {
            "total": len(delivered),
            "counted": len(counted),
            "left_out": len(delivered) - len(counted),
            "corrected_cards": sum(1 for r in counted if r.id in bulk.corrected),
            "bulk_minutes": [
                {"minute": key, "movements": bulk.excluding[key], "deliveries": left_out[key]}
                for key in sorted(left_out)
                if key in bulk.excluding
            ],
            "round_minutes_kept": len(bulk.round_minutes),
        },
        "sle": {
            "days": sle_days,
            "percentile": sle_percentile,
            "within": within if sle_days else None,
            "of": len(system) if sle_days else None,
            "pct": sle_pct,
            "met": (sle_pct >= float(sle_percentile)) if sle_pct is not None else None,
        },
        "lead_time": {"system": _stats(system), "customer": _stats(customer)},
        "time_in_column": _time_in_columns(ctx, counted),
        "throughput": _throughput(counted, start, period_end, change),
        "wip": _wip(ctx, bulk, as_of),
        "failure_demand": {
            "failure": failure,
            "of": len(counted),
            "pct": _r(failure / len(counted) * 100.0, 1) if counted else None,
        },
    }
    raw = {
        "system": system,
        "customer": customer,
        "within": within if sle_days else 0,
        "sle_of": len(system) if sle_days else 0,
        "counted": counted,
        "total": len(delivered),
        "failure": failure,
    }
    return numbers, raw


def combine(
    boards: Sequence[tuple[dict[str, Any], dict[str, Any]]],
    start: datetime,
    end: datetime,
    change: datetime | None,
) -> dict[str, Any]:
    """The pooled numbers of every board: each delivery against its own board's SLE."""
    system = [v for _, raw in boards for v in raw["system"]]
    customer = [v for _, raw in boards for v in raw["customer"]]
    counted = [r for _, raw in boards for r in raw["counted"]]
    within = sum(raw["within"] for _, raw in boards)
    sle_of = sum(raw["sle_of"] for _, raw in boards)
    failure = sum(raw["failure"] for _, raw in boards)
    total = sum(raw["total"] for _, raw in boards)
    wip = [numbers["wip"] for numbers, _ in boards]
    oldest = [w["oldest_days"] for w in wip if w["oldest_days"] is not None]
    over = [w["over_sle"] for w in wip if w["over_sle"] is not None]
    return {
        "deliveries": {"total": total, "counted": len(counted), "left_out": total - len(counted)},
        "sle": {
            "within": within,
            "of": sle_of,
            "pct": _r(within / sle_of * 100.0, 1) if sle_of else None,
        },
        "lead_time": {"system": _stats(system), "customer": _stats(customer)},
        "throughput": _throughput(counted, start, end, change),
        "wip": {
            "count": sum(w["count"] for w in wip),
            "oldest_days": max(oldest) if oldest else None,
            "over_sle": sum(over) if over else None,
        },
        "failure_demand": {
            "failure": failure,
            "of": len(counted),
            "pct": _r(failure / len(counted) * 100.0, 1) if counted else None,
        },
    }


def anonymise(report: Mapping[str, Any], labels: Mapping[str, str]) -> dict[str, Any]:
    """The report as a case shows it (NGK-202, EC1, EC7): each board under the label the
    administrator wrote, without its id or name. Nothing else in the report names a card or
    a person; the columns keep their names (the flow's steps, not the product's)."""
    out = {key: value for key, value in report.items() if key != "boards"}
    out["boards"] = [
        {
            "label": labels.get(str(board.get("board_id")), ""),
            **{k: v for k, v in board.items() if k not in {"board_id", "board_name"}},
        }
        for board in report.get("boards", [])
    ]
    return out


def impact_report(
    db: Session,
    boards: Sequence[Mapping[str, Any]],
    *,
    start: datetime,
    end: datetime,
    change: datetime | None = None,
    bulk_threshold: int = DEFAULT_BULK_THRESHOLD,
    now: datetime | None = None,
) -> dict[str, Any]:
    """The whole report: per board, and pooled across the boards asked."""
    now = now or datetime.now(UTC)
    end = min(end, now)
    per_board = [
        board_impact(
            db, board, start=start, end=end, change=change, bulk_threshold=bulk_threshold, now=now
        )
        for board in boards
    ]
    return {
        "format_version": FORMAT_VERSION,
        "period": {
            "from": _iso(start),
            "to": _iso(end),
            "days": _r((end - start) / timedelta(days=1), 1),
        },
        "change_date": _iso(change),
        "rules": {
            "bulk_threshold": bulk_threshold,
            "sle_from": "commitment",
            "trusted": "deliveries whose commitment and delivery are outside bulk minutes; "
            "round minutes and corrected timelines count",
        },
        "boards": [numbers for numbers, _ in per_board],
        "all": combine(per_board, start, end, change),
        "generated_at": _iso(now),
    }
