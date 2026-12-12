"""Flow degradation alert (NGK-137, F5 DevOps, DVO-19; flag ``devops_flow_insights``).

Process behaviour charts (XmR, Wheeler) over three weekly series of a board, so that a bad
trend shows before the month's report:

``throughput``
    cards delivered in the week. Worse is **down**.
``wip_age``
    the mean age (days since the first commitment) of the work in progress when the week
    ends. Worse is **up**.
``net_flow``
    arrivals minus departures of the week (cards whose flow started, minus cards
    delivered): more coming in than going out. Worse is **up**.

Weeks start on Monday in the workspace's time zone, and only whole weeks count (the
running one is not a point yet). The series starts at the week of the board's first
delivery (before it the process was not running) and keeps at most :data:`MAX_POINTS`
weeks up to the period's end. The period's start does not cut it: the chart needs the
history, and the project and class filters apply.

Limits (Paulo, 10/12/2026): with fewer than :data:`MIN_POINTS` points there is no chart and
nothing warns; from :data:`MIN_POINTS` they are **provisional**, recomputed every week from
all the points; once there are :data:`BASELINE_POINTS`, they are fixed on the first
:data:`BASELINE_POINTS`. Centre = mean; natural limits = centre ± 2.66 × the mean moving
range; moving range limit = 3.268 × the mean moving range.

Rules that warn (all four, Paulo, 10/12/2026), only on the worse side (the better side only
shows on the chart):

``beyond_limit``
    a point beyond the natural limit;
``run_of_eight``
    eight points in a row on the same side of the centre;
``three_of_four``
    three of four points in a row closer to the limit than to the centre;
``moving_range``
    a jump from one week to the next above the moving range limit, towards worse.

A signal is **active** when it holds at the last whole week. Its **episode** began at the
first week of the unbroken run of weeks where it held; the bell and the channel hear of each
episode once (:mod:`..devops.degraded`). Each signal says why: the column holding the
oldest work when the week ended and its oldest cards (for ``net_flow``, the cards that
arrived that week).
"""

from __future__ import annotations

import itertools
from collections import defaultdict
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Any

from .intervals import column_at
from .metrics import CardRecord, MetricsContext

__all__ = [
    "BASELINE_POINTS",
    "MAX_POINTS",
    "MIN_POINTS",
    "RULES",
    "SERIES",
    "Signal",
    "evaluate",
    "xmr",
]

FLAG = "devops_flow_insights"
MIN_POINTS = 6
BASELINE_POINTS = 20
MAX_POINTS = 52
#: Wheeler's scaling constants for individual values and moving ranges.
E2 = 2.66
D4 = 3.268
SERIES = ("throughput", "wip_age", "net_flow")
#: +1: worse is up; -1: worse is down.
WORSE = {"throughput": -1, "wip_age": 1, "net_flow": 1}
RULES = ("beyond_limit", "run_of_eight", "three_of_four", "moving_range")
MAX_CARDS_SHOWN = 5
_DAY = 86400.0


@dataclass
class Limits:
    centre: float
    mr_bar: float
    upper: float
    lower: float
    mr_upper: float
    provisional: bool
    baseline: int


@dataclass
class Signal:
    series: str
    rule: str
    #: index of the last point, and of the first point of the episode
    index: int
    episode_start: int


def _r(value: float | None, digits: int = 2) -> float | None:
    return None if value is None else round(value, digits)


def limits(values: Sequence[float]) -> Limits | None:
    """The XmR limits of ``values`` (``None`` under :data:`MIN_POINTS`)."""
    if len(values) < MIN_POINTS:
        return None
    provisional = len(values) < BASELINE_POINTS
    base = list(values if provisional else values[:BASELINE_POINTS])
    centre = sum(base) / len(base)
    ranges = [abs(b - a) for a, b in itertools.pairwise(base)]
    mr_bar = sum(ranges) / len(ranges) if ranges else 0.0
    return Limits(
        centre=centre,
        mr_bar=mr_bar,
        upper=centre + E2 * mr_bar,
        lower=centre - E2 * mr_bar,
        mr_upper=D4 * mr_bar,
        provisional=provisional,
        baseline=len(base),
    )


def _worse_than(value: float, line: float, worse: int) -> bool:
    return value > line if worse > 0 else value < line


def holds(rule: str, values: Sequence[float], i: int, lim: Limits, worse: int) -> bool:
    """Does ``rule`` hold at point ``i``, on the worse side?"""
    if i < 0 or i >= len(values):
        return False
    limit = lim.upper if worse > 0 else lim.lower
    if rule == "beyond_limit":
        return _worse_than(values[i], limit, worse)
    if rule == "run_of_eight":
        if i < 7:
            return False
        return all(_worse_than(values[j], lim.centre, worse) for j in range(i - 7, i + 1))
    if rule == "three_of_four":
        if i < 3:
            return False
        middle = lim.centre + worse * (E2 / 2) * lim.mr_bar
        return sum(1 for j in range(i - 3, i + 1) if _worse_than(values[j], middle, worse)) >= 3
    if rule == "moving_range":
        if i < 1 or lim.mr_upper <= 0:
            return False
        jump = values[i] - values[i - 1]
        return abs(jump) > lim.mr_upper and (jump > 0) == (worse > 0)
    raise ValueError(rule)


def evaluate(series: str, values: Sequence[float], lim: Limits | None) -> list[Signal]:
    """The signals active at the last point, with where each episode began."""
    if lim is None or not values:
        return []
    worse = WORSE[series]
    last = len(values) - 1
    out: list[Signal] = []
    for rule in RULES:
        if not holds(rule, values, last, lim, worse):
            continue
        first = last
        while first - 1 >= 0 and holds(rule, values, first - 1, lim, worse):
            first -= 1
        out.append(Signal(series=series, rule=rule, index=last, episode_start=first))
    return out


def marks(series: str, values: Sequence[float], lim: Limits | None) -> list[list[str]]:
    """Per point, the rules that hold there on the worse side (for the chart)."""
    if lim is None:
        return [[] for _ in values]
    worse = WORSE[series]
    return [[r for r in RULES if holds(r, values, i, lim, worse)] for i in range(len(values))]


# ---------------------------------------------------------------------------
# the weekly series
# ---------------------------------------------------------------------------


def _week_start(moment: datetime, ctx: MetricsContext) -> datetime:
    local = moment.astimezone(ctx.zone)
    monday = (local - timedelta(days=local.weekday())).replace(
        hour=0, minute=0, second=0, microsecond=0
    )
    return monday


def weeks(ctx: MetricsContext) -> list[tuple[datetime, datetime]]:
    """The whole weeks of the chart, oldest first (module docstring)."""
    firsts = [r.delivered_at for r in ctx.records if r.delivered_at is not None]
    if not firsts:
        return []
    cursor = _week_start(min(firsts), ctx)
    out: list[tuple[datetime, datetime]] = []
    # aware arithmetic keeps the wall time: Monday 00:00 + 7 days is the next Monday 00:00
    while cursor + timedelta(days=7) <= ctx.as_of:
        upto = cursor + timedelta(days=7)
        out.append((cursor, upto))
        cursor = upto
    return out[-MAX_POINTS:]


def _between(moment: datetime | None, start: datetime, end: datetime) -> bool:
    return moment is not None and start <= moment < end


def values_for(
    ctx: MetricsContext, spans: Sequence[tuple[datetime, datetime]]
) -> dict[str, list[float]]:
    out: dict[str, list[float]] = {name: [] for name in SERIES}
    for start, end in spans:
        delivered = sum(1 for r in ctx.records if _between(r.delivered_at, start, end))
        arrived = sum(1 for r in ctx.records if _between(r.start_at, start, end))
        moment = end - timedelta(microseconds=1)
        wip = ctx.in_flight_at(moment)
        ages = [a for a in (r.age_days(moment) for r in wip) if a is not None]
        out["throughput"].append(float(delivered))
        out["wip_age"].append(round(sum(ages) / len(ages), 3) if ages else 0.0)
        out["net_flow"].append(float(arrived - delivered))
    return out


# ---------------------------------------------------------------------------
# why
# ---------------------------------------------------------------------------


def _card(record: CardRecord, moment: datetime, column: str | None) -> dict[str, Any]:
    return {
        "id": record.id,
        "key": record.card.get("key"),
        "title": record.card.get("title"),
        "age_days": _r(record.age_days(moment), 1),
        "column": column,
        "assignee_id": record.card.get("assignee_id"),
    }


def why(ctx: MetricsContext, series: str, span: tuple[datetime, datetime]) -> dict[str, Any]:
    """The column and the cards behind a signal at the week ``span``."""
    start, end = span
    moment = end - timedelta(microseconds=1)
    names = {c["id"]: c.get("name") for c in ctx.all_columns}
    if series == "net_flow":
        arrived = sorted(
            (r for r in ctx.records if _between(r.start_at, start, end)),
            key=lambda r: r.start_at or start,
        )
        by_column: dict[str, int] = defaultdict(int)
        for record in arrived:
            spot = column_at(record.intervals, moment)
            if spot is not None:
                by_column[spot.column_id] += 1
        column_id = max(by_column, key=lambda c: by_column[c]) if by_column else None
        return {
            "column_id": column_id,
            "column": names.get(column_id) if column_id else None,
            "cards": [
                _card(
                    r, moment, names.get(getattr(column_at(r.intervals, moment), "column_id", ""))
                )
                for r in arrived[:MAX_CARDS_SHOWN]
            ],
            "count": len(arrived),
        }
    total: dict[str, float] = defaultdict(float)
    holding: dict[str, list[CardRecord]] = defaultdict(list)
    for record in ctx.in_flight_at(moment):
        spot = column_at(record.intervals, moment)
        if spot is None:
            continue
        total[spot.column_id] += record.age_days(moment) or 0.0
        holding[spot.column_id].append(record)
    if not total:
        return {"column_id": None, "column": None, "cards": [], "count": 0}
    column_id = max(total, key=lambda c: total[c])
    oldest = sorted(holding[column_id], key=lambda r: -(r.age_days(moment) or 0.0))
    return {
        "column_id": column_id,
        "column": names.get(column_id),
        "cards": [_card(r, moment, names.get(column_id)) for r in oldest[:MAX_CARDS_SHOWN]],
        "count": len(oldest),
    }


# ---------------------------------------------------------------------------
# the panel
# ---------------------------------------------------------------------------


def _iso_day(moment: datetime) -> str:
    return moment.date().isoformat()


def xmr(ctx: MetricsContext, *, explain: Callable[[str, str], str] | None = None) -> dict[str, Any]:
    """The three charts, their limits and the signals active at the last whole week."""
    spans = weeks(ctx)
    values = values_for(ctx, spans)
    charts: list[dict[str, Any]] = []
    alerts: list[dict[str, Any]] = []
    for name in SERIES:
        points = values[name]
        lim = limits(points)
        per_point = marks(name, points, lim)
        # no whole week yet (first delivery this week, or none): no point and no moving range
        moving = ([None] + [abs(b - a) for a, b in itertools.pairwise(points)])[: len(points)]
        chart = {
            "series": name,
            "worse": "up" if WORSE[name] > 0 else "down",
            "points": [
                {
                    "week": _iso_day(start),
                    "value": _r(value),
                    "moving_range": _r(mr),
                    "signals": per_point[i],
                }
                for i, ((start, _end), value, mr) in enumerate(
                    zip(spans, points, moving, strict=True)
                )
            ],
            "limits": None
            if lim is None
            else {
                "centre": _r(lim.centre),
                "upper": _r(lim.upper),
                "lower": _r(lim.lower),
                "mr_bar": _r(lim.mr_bar),
                "mr_upper": _r(lim.mr_upper),
                "provisional": lim.provisional,
                "baseline": lim.baseline,
            },
            "enough_sample": lim is not None,
        }
        charts.append(chart)
        for signal in evaluate(name, points, lim):
            assert lim is not None
            start, end = spans[signal.index]
            alerts.append(
                {
                    "series": name,
                    "rule": signal.rule,
                    "week": _iso_day(start),
                    "episode_week": _iso_day(spans[signal.episode_start][0]),
                    "value": _r(points[signal.index]),
                    "centre": _r(lim.centre),
                    "limit": _r(lim.upper if WORSE[name] > 0 else lim.lower),
                    "provisional": lim.provisional,
                    "why": why(ctx, name, (start, end)),
                    **({"text": explain(name, signal.rule)} if explain else {}),
                }
            )
    return {
        "board_id": ctx.board_id,
        "kind": "flow_degradation",
        "charts": charts,
        "alerts": alerts,
        "weeks": len(spans),
        "min_points": MIN_POINTS,
        "baseline_points": BASELINE_POINTS,
        "meta": {"filters": ctx.filters()},
    }
