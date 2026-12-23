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

The numbers are the Kawa's (:mod:`kawa.indicators.impact`, KAWA-106); here they get the names,
the rounding and the shape of the report.

Nothing here names a card or a person: the report is built to be published (NGK-202).
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from datetime import UTC, datetime, timedelta
from typing import TYPE_CHECKING, Any

from kawa import indicators as _ind
from kawa import stats as _st
from kawa.time import Calendar

from .intervals import DAY

if TYPE_CHECKING:
    from sqlalchemy.orm import Session

__all__ = [
    "DEFAULT_BULK_THRESHOLD",
    "FORMAT_VERSION",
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


def _pct(share: float | None) -> float | None:
    return None if share is None else round(share * 100.0, 1)


def _stats(values: Sequence[float]) -> dict[str, Any]:
    """``{n, p50, p85, mean}`` in days, with the small-sample warning."""
    return {
        "n": len(values),
        "p50_days": _r(_st.percentile(values, 50), 2),
        "p85_days": _r(_st.percentile(values, 85), 2),
        "mean_days": _r(_st.mean(values), 2),
        "low_confidence": _st.is_low_sample(len(values)),
    }


def _time_in_columns(
    figures: _ind.Impact, columns: Mapping[str, Mapping[str, Any]]
) -> list[dict[str, Any]]:
    """Mean days per column of the counted deliveries, in board order (where work waits).

    Every visit counts (a card sent back sums both passes); the delivery column, where the
    clock stops, is left out. The share is of the summed time before the delivery.
    """
    count = len(figures.counted)
    return [
        {
            "column": columns[wait.stage_id].get("name"),
            "kind": columns[wait.stage_id].get("kind"),
            "is_commitment_point": bool(columns[wait.stage_id].get("is_commitment_point")),
            "cards": wait.items,
            "mean_days": _r(wait.seconds / DAY / count, 2) if count else None,
            "share_pct": _pct(wait.share),
        }
        for wait in figures.by_stage
    ]


def _rate(rate: _ind.Rate) -> dict[str, Any]:
    return {
        "from": _iso(rate.start),
        "to": _iso(rate.end),
        "days": _r(rate.days, 1),
        "delivered": rate.delivered,
        "per_week": _r(rate.per_week, 2),
    }


def _throughput(figures: _ind.Impact) -> dict[str, Any]:
    """Throughput over the period and, with a change date, before against after it."""
    whole = figures.rate
    out: dict[str, Any] = {
        "per_week": _r(whole.per_week, 2),
        "delivered": whole.delivered,
        "change_date": _iso(figures.change),
        "before": None,
        "after": None,
        "change_pct": None,
    }
    if figures.before_after is not None:
        before, after = (_rate(rate) for rate in figures.before_after)
        out["before"], out["after"] = before, after
        if before["per_week"] and after["per_week"] is not None:
            change = (after["per_week"] - before["per_week"]) / before["per_week"]
            out["change_pct"] = _pct(change)
    return out


def _wip(figures: _ind.Impact) -> dict[str, Any]:
    """The work in progress at the end: how much, how old, how much past the SLE.

    Ages are measured from the commitment; a card whose commitment fell in a bulk minute
    is counted in the WIP but kept out of the ages (its commitment date is the load's).
    """
    ages = figures.wip.ages
    return {
        "as_of": _iso(figures.end),
        "count": figures.wip.count,
        "aged": len(ages),
        "oldest_days": _r(max(ages, default=None), 1),
        "p50_age_days": _r(_st.percentile(ages, 50), 1),
        "p85_age_days": _r(_st.percentile(ages, 85), 1),
        "over_sle": figures.wip.over_sle,
    }


def _failure(figures: _ind.Impact) -> dict[str, Any]:
    return {
        "failure": figures.failure,
        "of": len(figures.counted),
        "pct": _pct(figures.failure_share),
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
) -> tuple[dict[str, Any], _ind.Impact]:
    """One board's impact numbers, and the Kawa's figures :func:`combine` pools.

    ``start``/``end`` bound the delivery dates; the WIP is read at ``min(end, now)``.
    """
    from . import adapter  # only whoever has a session needs the database layer

    board_id = str(board["id"])
    sle_days = board.get("sle_days")
    snapshot, _cards, columns, _blockers = adapter.board_snapshot(
        db,
        board_id,
        calendar=Calendar(adapter.workspace_zone(db)),
        frm=start,
        to=end,
        now=now or datetime.now(UTC),
        include_envelope=bool(board.get("count_envelope_in_metrics")),
    )
    bulk = _ind.bulk_minutes(
        adapter.load_move_instants(db, board_id) if bulk_threshold > 0 else (),
        threshold=bulk_threshold,
        confirmed=adapter.load_corrected_cards(db, board_id),
    )
    figures = _ind.impact(
        snapshot, sle_days=float(sle_days) if sle_days else None, change=change, bulk=bulk
    )
    sle_percentile = board.get("sle_percentile") or 85
    sle_pct = _pct(figures.sle_share)
    numbers = {
        "board_id": board_id,
        "board_name": board.get("name"),
        "deliveries": {
            "total": figures.total,
            "counted": len(figures.counted),
            "left_out": figures.total - len(figures.counted),
            "corrected_cards": len(bulk.confirmed.intersection(figures.counted)),
            "bulk_minutes": [
                {
                    "minute": _minute(minute),
                    "movements": bulk.excluding[minute],
                    "deliveries": figures.left_out[minute],
                }
                for minute in sorted(figures.left_out)
            ],
            "round_minutes_kept": len(bulk.round_minutes),
        },
        "sle": {
            "days": sle_days,
            "percentile": sle_percentile,
            "within": figures.sle_within if sle_days else None,
            "of": figures.sle_of if sle_days else None,
            "pct": sle_pct,
            "met": (sle_pct >= float(sle_percentile)) if sle_pct is not None else None,
        },
        "lead_time": {"system": _stats(figures.system), "customer": _stats(figures.customer)},
        "time_in_column": _time_in_columns(figures, columns),
        "throughput": _throughput(figures),
        "wip": _wip(figures),
        "failure_demand": _failure(figures),
    }
    return numbers, figures


def combine(
    boards: Sequence[_ind.Impact], start: datetime, end: datetime, change: datetime | None
) -> dict[str, Any]:
    """The pooled numbers of every board: each delivery against its own board's SLE."""
    figures = _ind.pool(boards, start=start, end=end, change=change)
    wip = _wip(figures)
    return {
        "deliveries": {
            "total": figures.total,
            "counted": len(figures.counted),
            "left_out": figures.total - len(figures.counted),
        },
        "sle": {
            "within": figures.sle_within,
            "of": figures.sle_of,
            "pct": _pct(figures.sle_share),
        },
        "lead_time": {"system": _stats(figures.system), "customer": _stats(figures.customer)},
        "throughput": _throughput(figures),
        "wip": {key: wip[key] for key in ("count", "oldest_days", "over_sle")},
        "failure_demand": _failure(figures),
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
        "all": combine([figures for _, figures in per_board], start, end, change),
        "generated_at": _iso(now),
    }
