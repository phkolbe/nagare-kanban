"""Real flow against the drawn board (NGK-137, F5 DevOps, DVO-18; flag ``devops_flow_insights``).

Process mining over the board's moves and the delivery events: the path each card really
took through the columns, set against the path the board draws. It only **suggests**
(plano DevOps §6): nothing here changes the board.

What it reads, for the cards that moved in the Metrics period:

- **The real path**: every move from one column to the next, as a directly-follows graph
  (forward to the next column, a jump over columns, or a move back), and the most common
  whole paths (variants).
- **Each column's use**: how many cards entered it and how many crossed it without
  stopping (a move from a column before it to a column after it).

What it suggests (each needs the step in at least :data:`MIN_EVIDENCE` cards, and the
whole reading at least :data:`MIN_CARDS` cards that moved, Paulo, 10/12/2026):

``unused_column``
    No card entered the column in the period, while cards crossed it.
``rarely_used``
    Most cards that crossed the column jumped over it (:data:`RARE_SHARE` or less entered).
    Before the commitment point the reading says it may be optional by policy.
``hidden_step``
    A delivery milestone (the merge, the first deploy outside production, the deploy to
    production, the flag released) happened while the card sat in a column it had been in
    before, and it stayed there for a median of :data:`HIDDEN_STEP_DAYS` day or more: a step
    the board does not draw (3 days between the merge and the deploy in hml with the card
    still In progress -> the board lacks a "waiting for publication" column).
``early_start``
    The first commit of the card came while it was still before the commitment point: the
    work starts before the board says it was committed.
``frequent_return``
    Cards go back from one column to an earlier one in :data:`RETURN_SHARE` or more of the
    cards that passed there: a correction loop the board does not show.
"""

from __future__ import annotations

import itertools
from collections import Counter, defaultdict
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any

from ..db import parse_iso
from .delivery import DeliveryData, _deploys_by_card, _milestones
from .intervals import DONE, ENVELOPE
from .metrics import CardRecord, MetricsContext, percentile

__all__ = [
    "FLAG",
    "HIDDEN_STEP_DAYS",
    "MILESTONES",
    "MIN_CARDS",
    "MIN_EVIDENCE",
    "RARE_SHARE",
    "RETURN_SHARE",
    "process",
]

FLAG = "devops_flow_insights"
#: Cards that moved in the period before any suggestion (Paulo, 10/12/2026).
MIN_CARDS = 8
#: Cards a single suggestion needs.
MIN_EVIDENCE = 3
#: A column is rarely used when this share of the cards that crossed it, or less, entered.
RARE_SHARE = 0.2
#: A hidden step lasts this many days, in the median, or more.
HIDDEN_STEP_DAYS = 1.0
#: A return is frequent from this share of the cards that passed the column it leaves.
RETURN_SHARE = 0.2
MAX_VARIANTS = 6
MAX_CARDS_SHOWN = 5
_DAY = 86400.0

#: The delivery milestones, in chain order, and the step each one ends.
MILESTONES = ("merged", "staging", "production", "released")


@dataclass
class _Visit:
    column_id: str
    index: int
    entered: datetime
    exited: datetime | None


@dataclass
class _Trace:
    record: CardRecord
    visits: list[_Visit] = field(default_factory=list)


def _r(value: float | None, digits: int = 2) -> float | None:
    return None if value is None else round(value, digits)


def _visits(record: CardRecord, order: Mapping[str, int]) -> list[_Visit]:
    out: list[_Visit] = []
    for interval in sorted(record.intervals, key=lambda i: (i.entered_at, i.visit)):
        if interval.column_id not in order:
            continue
        entered = parse_iso(interval.entered_at)
        if entered is None:
            continue
        out.append(
            _Visit(
                column_id=interval.column_id,
                index=order[interval.column_id],
                entered=entered,
                exited=parse_iso(interval.exited_at),
            )
        )
    # two visits in a row to the same column (a move inside it) are one
    merged: list[_Visit] = []
    for visit in out:
        if merged and merged[-1].column_id == visit.column_id:
            merged[-1].exited = visit.exited
            continue
        merged.append(visit)
    return merged


def _moved_in(trace: _Trace, start: datetime, end: datetime) -> bool:
    return any(start <= v.entered <= end for v in trace.visits[1:])


def _column_out(column: Mapping[str, Any]) -> dict[str, Any]:
    return {
        "id": column["id"],
        "name": column.get("name"),
        "kind": column.get("kind"),
        "position": column.get("position"),
        "is_commitment_point": bool(column.get("is_commitment_point")),
        "is_delivery_point": bool(column.get("is_delivery_point")),
    }


def _keys(records: Sequence[CardRecord]) -> list[dict[str, Any]]:
    return [
        {"id": r.id, "key": r.card.get("key"), "title": r.card.get("title")}
        for r in records[:MAX_CARDS_SHOWN]
    ]


def _visit_at(visits: Sequence[_Visit], moment: datetime) -> _Visit | None:
    for visit in visits:
        if visit.entered <= moment and (visit.exited is None or moment < visit.exited):
            return visit
    return None


def process(ctx: MetricsContext, data: DeliveryData) -> dict[str, Any]:
    """The real flow panel (module docstring)."""
    start, end, as_of = ctx.window_start, ctx.window_end, ctx.as_of
    columns = [c for c in ctx.all_columns if c.get("kind") != ENVELOPE or ctx.include_envelope]
    order = {c["id"]: i for i, c in enumerate(columns)}
    commit_index = next((i for i, c in enumerate(columns) if c.get("is_commitment_point")), None)
    traces = [_Trace(record=r, visits=_visits(r, order)) for r in ctx.records]
    cohort = [t for t in traces if _moved_in(t, start, end)]

    # -- the directly-follows graph and the variants ------------------------
    edges: Counter[tuple[str, str]] = Counter()
    edge_cards: dict[tuple[str, str], set[str]] = defaultdict(set)
    entered: dict[str, set[str]] = defaultdict(set)
    crossed: dict[str, set[str]] = defaultdict(set)
    passed: dict[str, set[str]] = defaultdict(set)
    days_in: dict[str, list[float]] = defaultdict(list)
    variants: Counter[tuple[str, ...]] = Counter()
    for trace in cohort:
        visits = trace.visits
        cid = trace.record.id
        variants[tuple(v.column_id for v in visits)] += 1
        for visit in visits:
            passed[visit.column_id].add(cid)
            stop = visit.exited or as_of
            days_in[visit.column_id].append(max(0.0, (stop - visit.entered).total_seconds()) / _DAY)
        for before, after in itertools.pairwise(visits):
            if not (start <= after.entered <= end):
                continue
            pair = (before.column_id, after.column_id)
            edges[pair] += 1
            edge_cards[pair].add(cid)
            entered[after.column_id].add(cid)
            if after.index > before.index + 1:
                for skipped in columns[before.index + 1 : after.index]:
                    crossed[skipped["id"]].add(cid)

    def edge_kind(pair: tuple[str, str]) -> str:
        a, b = order[pair[0]], order[pair[1]]
        if b == a + 1:
            return "forward"
        return "skip" if b > a else "back"

    graph = [
        {
            "from": a,
            "to": b,
            "count": count,
            "cards": len(edge_cards[(a, b)]),
            "kind": edge_kind((a, b)),
        }
        for (a, b), count in sorted(
            edges.items(), key=lambda kv: (order[kv[0][0]], order[kv[0][1]])
        )
    ]
    column_rows: list[dict[str, Any]] = []
    for column in columns:
        cid = column["id"]
        used = len(entered[cid])
        skipped = len(crossed[cid] - entered[cid])
        column_rows.append(
            {
                **_column_out(column),
                "entered": used,
                "crossed_without_stopping": skipped,
                "use_share": _r(100.0 * used / (used + skipped), 1) if used + skipped else None,
                "days_p50": _r(percentile(days_in[cid], 50)),
                "cards": len(passed[cid]),
            }
        )
    total = len(cohort)
    variant_rows = [
        {
            "columns": list(path),
            "count": count,
            "share": _r(100.0 * count / total, 1) if total else None,
        }
        for path, count in variants.most_common(MAX_VARIANTS)
    ]

    suggestions: list[dict[str, Any]] = []
    enough = total >= MIN_CARDS
    by_id = {t.record.id: t.record for t in cohort}

    if enough:
        # -- columns nobody uses ------------------------------------------------
        for row, column in zip(column_rows, columns, strict=True):
            cid = column["id"]
            if column.get("is_delivery_point"):
                continue
            skippers = sorted(crossed[cid] - entered[cid])
            if len(skippers) < MIN_EVIDENCE:
                continue
            upstream = commit_index is not None and order[cid] < commit_index
            records = [by_id[c] for c in skippers if c in by_id]
            if row["entered"] == 0:
                suggestions.append(
                    {
                        "kind": "unused_column",
                        "column_id": cid,
                        "column": column.get("name"),
                        "cards": len(skippers),
                        "of": len(skippers),
                        "upstream": upstream,
                        "examples": _keys(records),
                    }
                )
            elif row["entered"] / (row["entered"] + len(skippers)) <= RARE_SHARE:
                suggestions.append(
                    {
                        "kind": "rarely_used",
                        "column_id": cid,
                        "column": column.get("name"),
                        "cards": len(skippers),
                        "of": row["entered"] + len(skippers),
                        "share": row["use_share"],
                        "upstream": upstream,
                        "examples": _keys(records),
                    }
                )

        # -- steps the events reveal ----------------------------------------------
        by_card = _deploys_by_card(data)
        # a delivered card sits in the end column for good: no step hides there
        ends = {
            i for i, c in enumerate(columns) if c.get("is_delivery_point") or c.get("kind") == DONE
        }
        hidden: dict[tuple[str, str], list[tuple[float, CardRecord]]] = defaultdict(list)
        early: list[CardRecord] = []
        for trace in cohort:
            marks = _milestones(trace.record.id, data, by_card)
            for name in MILESTONES:
                moment = getattr(marks, name)
                if moment is None or not (start <= moment <= end):
                    continue
                visit = _visit_at(trace.visits, moment)
                if visit is None or visit.entered >= moment or visit.index in ends:
                    continue
                stop = visit.exited or as_of
                after = max(0.0, (stop - moment).total_seconds()) / _DAY
                hidden[(visit.column_id, name)].append((after, trace.record))
            first = marks.first_change
            if first is not None and start <= first <= end and commit_index is not None:
                visit = _visit_at(trace.visits, first)
                if visit is not None and visit.index < commit_index:
                    early.append(trace.record)
        for (cid, name), rows in sorted(
            hidden.items(), key=lambda kv: (order[kv[0][0]], MILESTONES.index(kv[0][1]))
        ):
            if len(rows) < MIN_EVIDENCE:
                continue
            median = percentile([a for a, _ in rows], 50) or 0.0
            if median < HIDDEN_STEP_DAYS:
                continue
            rows.sort(key=lambda item: -item[0])
            column = columns[order[cid]]
            suggestions.append(
                {
                    "kind": "hidden_step",
                    "column_id": cid,
                    "column": column.get("name"),
                    "after": name,
                    "cards": len(rows),
                    "days_p50": _r(median),
                    "examples": _keys([r for _, r in rows]),
                }
            )
        if len(early) >= MIN_EVIDENCE:
            suggestions.append(
                {
                    "kind": "early_start",
                    "column_id": columns[commit_index]["id"] if commit_index is not None else None,
                    "column": columns[commit_index].get("name")
                    if commit_index is not None
                    else None,
                    "cards": len(early),
                    "examples": _keys(early),
                }
            )

        # -- correction loops -----------------------------------------------------
        for edge in graph:
            if edge["kind"] != "back" or edge["cards"] < MIN_EVIDENCE:
                continue
            through = len(passed[edge["from"]])
            share = edge["cards"] / through if through else 0.0
            if share < RETURN_SHARE:
                continue
            records = [
                by_id[c] for c in sorted(edge_cards[(edge["from"], edge["to"])]) if c in by_id
            ]
            suggestions.append(
                {
                    "kind": "frequent_return",
                    "column_id": edge["from"],
                    "column": columns[order[edge["from"]]].get("name"),
                    "to_column_id": edge["to"],
                    "to_column": columns[order[edge["to"]]].get("name"),
                    "cards": edge["cards"],
                    "of": through,
                    "share": _r(100.0 * share, 1),
                    "examples": _keys(records),
                }
            )

    return {
        "board_id": ctx.board_id,
        "kind": "real_flow",
        "columns": column_rows,
        "graph": graph,
        "variants": variant_rows,
        "suggestions": suggestions,
        "sample_size": total,
        "enough_sample": enough,
        "min_cards": MIN_CARDS,
        "min_evidence": MIN_EVIDENCE,
        "only_suggests": True,
        "meta": {"filters": ctx.filters()},
    }
