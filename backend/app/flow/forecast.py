"""Probabilistic forecasting and the discrete-event flow simulator (SPEC §8).

This module is pure computation: it never touches FastAPI and only reads the
database through a duck-typed handle in :func:`replay`. Everything is
**deterministic given ``seed``** — no wall-clock, no ``random`` module globals,
no set/dict iteration order that depends on hashing of non-deterministic values.

Three families of function live here.

**Monte Carlo** (:func:`monte_carlo_when`, :func:`monte_carlo_how_many`)
    Resample observed weekly throughput with replacement. No distribution is
    assumed and no average is used: the *variability* of the samples is the whole
    point, which is why 10 000 trials of resampling beats "backlog ÷ velocity".

**Discrete-event flow simulator** (:func:`simulate_flow`)
    A pull system. Columns are stations; ``activity`` columns hold a finite
    number of servers, ``queue`` columns are pure buffers. A card advances only
    when the next column has WIP headroom, so queueing is *emergent* rather than
    modelled — which is what makes the WIP experiment honest.

    Two numbers are deliberately kept apart, and this is the single most
    important modelling decision in the file:

    ``capacity``  how many items a team can genuinely work at once. A property
                  of the people, fixed for a scenario.
    ``wip_max``   the *policy* limit written on the board. The experiment dial.

    If they were the same number, lowering a WIP limit would lower capacity and
    every experiment would trivially conclude "less WIP, less throughput". By
    separating them, tightening the limits pushes queueing *upstream of the
    commitment point* — system lead time collapses while throughput holds, until
    the limits fall below capacity and the bottleneck actually starves. That is
    Little's Law made visible.

**Experiments** (:func:`wip_experiment`, :func:`class_of_service_experiment`,
:func:`replay`)
    Each runs the **same pre-drawn demand stream** through several policies. The
    arrival times, service-time draws, sizes and classes are generated once and
    reused, so the only difference between two rows of a comparison table is the
    policy. Anything else would confound the result.
"""

from __future__ import annotations

import math
from collections.abc import Iterable, Mapping, Sequence
from datetime import UTC, date, datetime, timedelta, tzinfo
from typing import Any

from kawa import montecarlo as _mc
from kawa import sim as _sim
from kawa import stats as _stats
from kawa.sim import (
    DEFAULT_CLASS_MIX,
    DEFAULT_EXPEDITE_SHARES,
    DEFAULT_SIZE_MIX,
    SIZE_FACTORS,
    ColumnSpec,
    DemandCard,
    DemandStream,
    SimulationResult,
    column_specs_from_rows,
)
from kawa.time import Calendar

from ..texts import N_, _, _n, date_label, delta_pct, num

__all__ = [
    "CONFIDENCE_LEVELS",
    "DEFAULT_CLASS_MIX",
    "DEFAULT_EXPEDITE_SHARES",
    "DEFAULT_SIZE_MIX",
    # constants
    "DEFAULT_TRIALS",
    "DEFAULT_WIP_CONFIGS",
    "SIZE_FACTORS",
    # simulator
    "ColumnSpec",
    "DemandCard",
    "DemandStream",
    "SimulationResult",
    "build_demand_stream",
    "class_of_service_experiment",
    "column_specs_from_rows",
    "compare_runs",
    "histogram",
    "monte_carlo_how_many",
    # monte carlo
    "monte_carlo_when",
    # statistics helpers
    "percentile",
    "percentiles",
    "replay",
    "simulate_flow",
    "weekly_throughput_from_deliveries",
    # experiments
    "wip_experiment",
]

# ---------------------------------------------------------------------------
# constants
# ---------------------------------------------------------------------------

DEFAULT_TRIALS: int = _mc.DEFAULT_TRIALS
#: The four confidence levels SPEC §7.1 demands wherever a distribution exists.
CONFIDENCE_LEVELS: tuple[int, ...] = _stats.LEVELS

#: Six policies that trace the whole Little's Law curve: no limits, loose, the
#: board's own policy, two progressively tighter buffer settings, and one that
#: tightens the *activity* columns too so the bottleneck genuinely starves.
#: The names are English catalog keys, translated when a run uses the defaults; the
#: numbers are the Kawa's (``kawa.sim.DEFAULT_WIP_POLICIES``).
DEFAULT_WIP_CONFIGS: tuple[dict[str, Any], ...] = (
    {"name": N_("No WIP limits"), "unlimited": True},
    {"name": N_("Loose buffers (x2)"), "queue_scale": 2.0, "flow_scale": 2.0},
    {"name": N_("Board policy"), "scale": 1.0},
    {"name": N_("Tight buffers (x0.6)"), "queue_scale": 0.6, "flow_scale": 0.6},
    {"name": N_("Very tight buffers (x0.35)"), "queue_scale": 0.35, "flow_scale": 0.35},
    {"name": N_("Starved (x0.35 everywhere)"), "scale": 0.35},
)

_EPS = 1e-9
_INF = float("inf")
#: The Nagare's seed for every Monte Carlo and simulation.
SEED = 20260816


# ---------------------------------------------------------------------------
# small numeric helpers (the numbers are the Kawa's; rounding is the screen's, KAWA-D9)
# ---------------------------------------------------------------------------


def _round(value: float | None, places: int = 2) -> float | None:
    """Round for JSON transport; ``None`` and non-finite values survive intact."""
    if value is None:
        return None
    if not math.isfinite(value):
        return None
    return round(float(value), places)


def _pct_change(new: float | None, old: float | None) -> float | None:
    """Percentage change from ``old`` to ``new``; ``None`` when undefined."""
    if new is None or old is None or old == 0:
        return None
    return round((new - old) / abs(old) * 100.0, 1)


def percentile(values: Sequence[float], p: float, *, interpolate: bool = True) -> float | None:
    """The ``p``-th percentile (0-100) of ``values`` (``kawa.stats.percentile``).

    ``interpolate=True`` is the linear-interpolation percentile used for continuous
    quantities such as lead time; ``interpolate=False`` the nearest rank, right for whole
    counts (weeks, items) because it never invents a value the system cannot produce.
    """
    return _stats.percentile(values, p, method="linear" if interpolate else "nearest")


def percentiles(
    values: Sequence[float],
    levels: Sequence[float] = CONFIDENCE_LEVELS,
    *,
    interpolate: bool = True,
    places: int = 2,
) -> dict[str, float]:
    """``{"p50": …, "p70": …}`` for every level, rounded to ``places`` for the screen."""
    raw = _stats.percentiles(values, levels, method="linear" if interpolate else "nearest")
    return {key: round(value, places) for key, value in raw.items()}


_mean = _stats.mean
_stdev = _stats.stdev


def histogram(
    values: Sequence[float], *, max_bins: int = 40, integer: bool = True
) -> list[dict[str, Any]]:
    """A chart-ready histogram of the Kawa's bins (``kawa.stats.histogram``).

    Forecast distributions are usually narrow integers ("6, 7, 8 weeks"), where a bin
    per value is far more readable than fixed-width buckets; only a support wider than
    ``max_bins`` falls back to equal-width bins.
    """
    bins = _stats.histogram(values, max_bins=max_bins, integer=integer)
    if not bins:
        return []
    total = len(values)
    per_value = integer and len(set(values)) <= max_bins
    out: list[dict[str, Any]] = []
    running = 0
    if per_value:
        for item in bins:
            value = item.start
            running += item.count
            out.append(
                {
                    "x": int(value) if float(value).is_integer() else round(float(value), 3),
                    "label": num(int(value)) if float(value).is_integer() else num(value, 2),
                    "count": item.count,
                    "pct": round(item.count / total * 100.0, 3),
                    "cumulative_pct": round(running / total * 100.0, 3),
                }
            )
        return out
    if len(bins) == 1 and bins[0].start == bins[0].end:
        low = bins[0].start
        return [
            {
                "x": round(low, 3),
                "label": num(low, 2),
                "count": total,
                "pct": 100.0,
                "cumulative_pct": 100.0,
            }
        ]
    for item in bins:
        running += item.count
        out.append(
            {
                "x": round(item.middle, 3),
                "x0": round(item.start, 3),
                "x1": round(item.end, 3),
                "label": f"{num(item.start, 1)}–{num(item.end, 1)}",
                "count": item.count,
                "pct": round(item.count / total * 100.0, 3),
                "cumulative_pct": round(running / total * 100.0, 3),
            }
        )
    return out


def _parse_iso(value: Any) -> datetime | None:
    """Parse the app's ISO-8601 ``Z`` timestamps without importing the db layer."""
    if value is None:
        return None
    if isinstance(value, datetime):
        return value if value.tzinfo else value.replace(tzinfo=UTC)
    text = str(value).strip()
    if not text:
        return None
    if text.endswith("Z"):
        text = text[:-1] + "+00:00"
    try:
        parsed = datetime.fromisoformat(text)
    except ValueError:
        return None
    return parsed if parsed.tzinfo else parsed.replace(tzinfo=UTC)


def _format_day(value: date, reference: date | None = None) -> str:
    """``12 Oct`` — with the year appended only when it is not the obvious one."""
    return date_label(value, reference)


def _items(count: float) -> str:
    return _n("item", "items", count)


def _weeks(count: float) -> str:
    return _n("week", "weeks", count)


def weekly_throughput_from_deliveries(
    delivered_at: Iterable[Any],
    *,
    zone: tzinfo,
    end: Any,
    weeks: int | None = None,
    include_empty_weeks: bool = True,
) -> list[int]:
    """Deliveries per whole calendar week, oldest first (``kawa.montecarlo.weekly_samples``).

    Weeks start on Monday 00:00 in ``zone`` (the workspace's) and only whole weeks up to
    ``end`` count (KAWA-D10); ``weeks`` keeps the latest ones, bounded by the history, and
    ``include_empty_weeks`` decides whether weeks with no delivery are samples (KAWA-D8).
    Empty weeks are kept by default: a week in which nothing shipped is a real
    observation and dropping it would flatter every forecast built on the data.
    """
    moments = [moment for moment in (_parse_iso(value) for value in delivered_at) if moment]
    finish = _parse_iso(end)
    if finish is None:
        raise ValueError("weekly throughput needs the instant the sample ends.")
    return _mc.weekly_samples(
        moments,
        Calendar(zone),
        end=finish,
        weeks=weeks,
        include_empty=include_empty_weeks,
    )


def _sample_stats(pool: Sequence[float]) -> dict[str, Any]:
    avg = _mean(pool)
    deviation = _stdev(pool)
    return {
        "weeks": len(pool),
        "values": [int(v) if float(v).is_integer() else round(float(v), 3) for v in pool],
        "mean": _round(avg),
        "stdev": _round(deviation),
        "cv": _round(deviation / avg, 3) if avg and deviation is not None and avg > 0 else None,
        "min": _round(min(pool)) if pool else None,
        "max": _round(max(pool)) if pool else None,
        "median": _round(percentile(pool, 50)),
        "distinct": len(set(pool)),
    }


# ---------------------------------------------------------------------------
# Monte Carlo forecasting (SPEC §8.3)
# ---------------------------------------------------------------------------


def monte_carlo_when(
    throughput_samples: Iterable[Any],
    backlog_size: int,
    trials: int = DEFAULT_TRIALS,
    seed: int = 20260816,
    *,
    start_date: Any = None,
    confidence_levels: Sequence[int] = CONFIDENCE_LEVELS,
    max_weeks: int = 520,
    target_date: Any = None,
) -> dict[str, Any]:
    """ "How long for ``backlog_size`` items?" — resampled weekly throughput.

    Each trial draws weekly throughput values *with replacement* until the
    backlog is cleared and records how many weeks that took. The answer is the
    resulting distribution, not its mean: a team that ships 0-14 items a week
    averaging 7 is a very different promise from one that always ships 7.

    Higher confidence means **more** weeks, so the percentiles ascend.

    With ``target_date`` (NGK-151, SP1) the answer also says the chance of being done by
    then: the share of trials whose finish (start + weeks) falls on or before that day.
    """
    forecast = _mc.when(
        throughput_samples,
        backlog_size,
        seed=seed,
        trials=trials,
        max_weeks=max_weeks,
        levels=confidence_levels,
    )
    pool = forecast.pool
    backlog = forecast.backlog
    trials = forecast.trials
    results = forecast.weeks
    truncated = forecast.truncated

    ordered = sorted(results)
    origin = _resolve_start_date(start_date)
    levels: list[dict[str, Any]] = []
    percentile_map: dict[str, int] = {}
    date_map: dict[str, str] = {}
    for level in confidence_levels:
        weeks = forecast.percentiles[f"p{int(level)}"]
        target = origin + timedelta(weeks=weeks)
        key = f"p{int(level)}"
        percentile_map[key] = weeks
        date_map[key] = target.isoformat()
        levels.append(
            {
                "confidence": int(level),
                "weeks": weeks,
                "days": weeks * 7,
                "date": target.isoformat(),
                "date_label": _format_day(target, origin),
                "sentence": _(
                    "{confidence}% confidence: all {backlog} {items} delivered within "
                    "{weeks} {weeks_word} — by {date}.",
                    confidence=int(level),
                    backlog=backlog,
                    items=_items(backlog),
                    weeks=weeks,
                    weeks_word=_weeks(weeks),
                    date=_format_day(target, origin),
                ),
            }
        )

    headline = next(
        (row for row in levels if row["confidence"] == 85), levels[-1] if levels else None
    )
    target: dict[str, Any] | None = None
    if target_date is not None:
        deadline = _resolve_start_date(target_date)
        weeks_left = (deadline - origin).days / 7.0
        target = {
            "date": deadline.isoformat(),
            "days": (deadline - origin).days,
            "chance": round(_mc.share_within(results, weeks_left) * 100, 1),
        }
    answer: dict[str, Any] = {
        "kind": "monte_carlo_when",
        "question": _(
            "How long to deliver {backlog} {items}?", backlog=backlog, items=_items(backlog)
        ),
        "trials": trials,
        "seed": seed,
        "backlog_size": backlog,
        "unit": "weeks",
        "start_date": origin.isoformat(),
        "samples": _sample_stats(pool),
        "percentiles": percentile_map,
        "dates": date_map,
        "levels": levels,
        "histogram": histogram(results),
        "distribution": {
            "mean_weeks": _round(_mean(results)),
            "min_weeks": min(ordered),
            "max_weeks": max(ordered),
            "stdev_weeks": _round(_stdev(results)),
        },
        "truncated_trials": truncated,
        "sentence": headline["sentence"] if headline else "",
        "verdict": _when_verdict(levels, backlog, pool),
        "low_confidence": _stats.is_low_sample(len(pool)),
    }
    if target is not None:
        answer["target"] = target
    return answer


def _when_verdict(levels: Sequence[dict[str, Any]], backlog: int, pool: Sequence[float]) -> str:
    """A two-sentence read-out: the commitment, and how wide the risk band is."""
    if not levels:
        return ""
    by_level = {row["confidence"]: row for row in levels}
    optimistic = by_level.get(50) or levels[0]
    safe = by_level.get(85) or levels[-1]
    spread = safe["weeks"] - optimistic["weeks"]
    average = _mean(list(pool)) or 0.0
    naive = math.ceil(backlog / average) if average > 0 else 0
    parts = [
        _(
            "A coin-flip date is {optimistic_date} ({optimistic_weeks} {optimistic_word}); "
            "the date worth committing to is {safe_date} ({safe_weeks} {safe_word}).",
            optimistic_date=optimistic["date_label"],
            optimistic_weeks=optimistic["weeks"],
            optimistic_word=_weeks(optimistic["weeks"]),
            safe_date=safe["date_label"],
            safe_weeks=safe["weeks"],
            safe_word=_weeks(safe["weeks"]),
        )
    ]
    if spread <= 0:
        parts.append(_("Throughput has been steady enough that the risk band is a single week."))
    else:
        parts.append(
            _(
                "The {spread}-{weeks_word} gap between them is the cost of throughput "
                "variability, not of the work itself.",
                spread=spread,
                weeks_word=_weeks(spread),
            )
        )
    if naive:
        parts.append(
            _(
                "Dividing the backlog by average throughput would have promised {naive} "
                "{weeks_word} — a date this simulation only reaches {probability}.",
                naive=naive,
                weeks_word=_weeks(naive),
                probability=_reach_probability(levels, naive),
            )
        )
    return " ".join(parts)


def _reach_probability(levels: Sequence[dict[str, Any]], weeks: int) -> str:
    """Describe how safe a naive week count is, in words rather than a number."""
    for row in levels:
        if row["weeks"] >= weeks:
            return _("about {confidence}% of the time", confidence=row["confidence"])
    return _("less often than 95% of the time")


def monte_carlo_how_many(
    throughput_samples: Iterable[Any],
    days: int,
    trials: int = DEFAULT_TRIALS,
    seed: int = 20260816,
    *,
    start_date: Any = None,
    confidence_levels: Sequence[int] = CONFIDENCE_LEVELS,
) -> dict[str, Any]:
    """ "How many items by a date?" — resampled weekly throughput.

    Higher confidence means **fewer** items, so these percentiles descend: a
    forecast you are 95% sure of is by construction a smaller promise than one
    you are 50% sure of. The reported value at confidence *c* is the largest
    count ``N`` for which ``P(delivered ≥ N) ≥ c``, i.e. the ``100 − c`` th
    percentile of the simulated distribution.
    """
    forecast = _mc.how_many(
        throughput_samples, days, seed=seed, trials=trials, levels=confidence_levels
    )
    pool = forecast.pool
    horizon_days = forecast.days
    trials = forecast.trials
    weeks = forecast.weeks
    counts = forecast.counts
    ordered = sorted(counts)
    origin = _resolve_start_date(start_date)
    target = origin + timedelta(days=horizon_days)
    target_label = _format_day(target, origin)

    levels: list[dict[str, Any]] = []
    percentile_map: dict[str, int] = {}
    for level in confidence_levels:
        value = forecast.percentiles[f"p{int(level)}"]
        key = f"p{int(level)}"
        percentile_map[key] = value
        levels.append(
            {
                "confidence": int(level),
                "items": value,
                "date": target.isoformat(),
                "date_label": target_label,
                "sentence": _(
                    "{confidence}% confidence: {value} {items} or more by {date}.",
                    confidence=int(level),
                    value=value,
                    items=_items(value),
                    date=target_label,
                ),
            }
        )

    headline = next(
        (row for row in levels if row["confidence"] == 85), levels[-1] if levels else None
    )
    return {
        "kind": "monte_carlo_how_many",
        "question": _("How many items can we deliver in {days} days?", days=horizon_days),
        "trials": trials,
        "seed": seed,
        "days": horizon_days,
        "weeks": _round(weeks),
        "unit": "items",
        "start_date": origin.isoformat(),
        "target_date": target.isoformat(),
        "target_date_label": target_label,
        "samples": _sample_stats(pool),
        "percentiles": percentile_map,
        "levels": levels,
        "histogram": histogram(counts),
        # The plain ascending percentiles of the simulated distribution, for
        # charts that want to draw the curve rather than read a commitment off it.
        "distribution_percentiles": dict(forecast.distribution),
        "distribution": {
            "mean_items": _round(_mean(counts)),
            "min_items": ordered[0],
            "max_items": ordered[-1],
            "stdev_items": _round(_stdev(counts)),
        },
        "sentence": headline["sentence"] if headline else "",
        "verdict": _how_many_verdict(levels, target_label, pool, weeks),
        "low_confidence": _stats.is_low_sample(len(pool)),
    }


def _how_many_verdict(
    levels: Sequence[dict[str, Any]], target_label: str, pool: Sequence[float], weeks: float
) -> str:
    if not levels:
        return ""
    by_level = {row["confidence"]: row for row in levels}
    optimistic = by_level.get(50) or levels[0]
    safe = by_level.get(85) or levels[-1]
    average = _mean(list(pool)) or 0.0
    naive = int(average * weeks)
    parts = [
        _(
            "Plan on {safe_items} {items} by {date} and you will be right {confidence}% of the "
            "time; plan on {optimistic_items} and it is a coin flip.",
            safe_items=safe["items"],
            items=_items(safe["items"]),
            date=target_label,
            confidence=safe["confidence"],
            optimistic_items=optimistic["items"],
        )
    ]
    gap = optimistic["items"] - safe["items"]
    if gap > 0:
        parts.append(
            _(
                "Those {gap} {items} are the negotiating room variability takes away from you.",
                gap=gap,
                items=_items(gap),
            )
        )
    if naive:
        parts.append(_("Average throughput alone would have promised {naive}.", naive=naive))
    return " ".join(parts)


def _resolve_start_date(value: Any) -> date:
    if value is None:
        return datetime.now(UTC).date()
    if isinstance(value, datetime):
        return value.date()
    if isinstance(value, date):
        return value
    parsed = _parse_iso(value)
    if parsed:
        return parsed.date()
    try:
        return date.fromisoformat(str(value)[:10])
    except ValueError:
        return datetime.now(UTC).date()


# ---------------------------------------------------------------------------
# Discrete-event flow simulator (SPEC §8.2, §8.4): the numbers are the Kawa's
# (``kawa.sim``), full precision; here they are rounded for the screen and the
# experiments get their names and verdicts (KAWA-D4, KAWA-D9).
# ---------------------------------------------------------------------------


def _column_dict(spec: ColumnSpec) -> dict[str, Any]:
    return {**spec.as_dict(), "service_days": _round(spec.service_days, 3)}


def _round_block(block: Mapping[str, Any]) -> dict[str, Any]:
    """The ``{avg, min, max, stdev, samples, p50…}`` distribution block, rounded."""
    return {key: (value if key == "samples" else _round(value)) for key, value in block.items()}


def _round_column_row(row: Mapping[str, Any]) -> dict[str, Any]:
    return {
        **row,
        "avg_wip": _round(row["avg_wip"]),
        "avg_days": _round(row["avg_days"]),
        "utilization_pct": _round(row["utilization_pct"], 1),
        "service_days": _round(row["service_days"], 3),
    }


def _round_result(raw: SimulationResult) -> SimulationResult:
    """The Kawa's result with every number rounded as the Nagare shows it."""
    m = raw.metrics
    columns = [_round_column_row(row) for row in m["columns"]]
    law = m["littles_law"]
    metrics = {
        **m,
        "throughput_per_week": _round(m["throughput_per_week"]),
        "lead_time": _round_block(m["lead_time"]),
        "customer_lead_time": _round_block(m["customer_lead_time"]),
        "flow_efficiency_pct": _round(m["flow_efficiency_pct"], 1),
        "touch_days_total": _round(m["touch_days_total"]),
        "wait_days_total": _round(m["wait_days_total"]),
        "avg_wip": _round(m["avg_wip"]),
        "avg_total_wip": _round(m["avg_total_wip"]),
        "littles_law": {
            "avg_wip": _round(law["avg_wip"]),
            "throughput_per_day": _round(law["throughput_per_day"], 3),
            "throughput_per_week": _round(law["throughput_per_week"]),
            "avg_lead_time_days": _round(law["avg_lead_time_days"]),
            "predicted_wip": _round(law["predicted_wip"]),
            "coherence_ratio": _round(law["coherence_ratio"], 3),
        },
        "by_class": {
            name: {
                **row,
                "share_pct": _round(row["share_pct"], 1),
                "lead_time_avg": _round(row["lead_time_avg"]),
                "lead_time_p50": _round(row["lead_time_p50"]),
                "lead_time_p85": _round(row["lead_time_p85"]),
                "customer_lead_time_avg": _round(row["customer_lead_time_avg"]),
                "throughput_per_week": _round(row["throughput_per_week"]),
            }
            for name, row in m["by_class"].items()
        },
        "due_date_performance_pct": _round(m["due_date_performance_pct"], 1),
        "columns": columns,
        "bottleneck": _round_column_row(m["bottleneck"]) if m["bottleneck"] else None,
        "bottleneck_utilization_pct": _round(m["bottleneck_utilization_pct"], 1),
        "unfinished_avg_age_days": _round(m["unfinished_avg_age_days"]),
    }
    series: dict[str, Any] = {}
    if raw.series:
        series["weekly_throughput"] = raw.series["weekly_throughput"]
        series["lead_time_scatter"] = [
            {**point, "x": _round(point["x"]), "y": _round(point["y"])}
            for point in raw.series["lead_time_scatter"]
        ]
        series["lead_time_histogram"] = histogram(
            [round(value, 1) for value in raw.series["lead_times"]], integer=False
        )
        series["column_wip"] = [
            {"key": row["key"], "name": row["name"], "kind": row["kind"], "avg_wip": row["avg_wip"]}
            for row in columns
        ]
    cards = [
        {
            **card,
            "touch_days": _round(card["touch_days"], 4),
            "wait_days": _round(card["wait_days"], 4),
        }
        for card in raw.cards
    ]
    config = {
        **raw.config,
        "service_scale": _round(raw.config["service_scale"], 4),
        "columns": [
            {
                **column,
                "service_days": _round(column["service_days"], 3),
                "calibrated_service_days": _round(column["calibrated_service_days"], 3),
            }
            for column in raw.config["columns"]
        ],
    }
    return SimulationResult(
        specs=raw.specs,
        cards=cards,
        movements=raw.movements,
        metrics=metrics,
        series=series,
        config=config,
    )


def build_demand_stream(
    specs: Sequence[ColumnSpec], *, seed: int = SEED, **options: Any
) -> DemandStream:
    """``kawa.sim.build_demand_stream`` with the Nagare's seed by default."""
    return _sim.build_demand_stream(specs, seed=seed, **options)


def simulate_flow(
    columns: Sequence[Mapping[str, Any] | ColumnSpec], *, seed: int = SEED, **options: Any
) -> SimulationResult:
    """Run one scenario (``kawa.sim.simulate_flow``) and round it for the screen.

    The clock is event-driven, the pull walks the board right to left, classes of
    service order each column and ``expedite`` bypasses the limits (SPEC §6.6); see the
    Kawa's module for the model.
    """
    return _round_result(_sim.simulate_flow(columns, seed=seed, **options))


def _default_wip_configs() -> list[dict[str, Any]]:
    """:data:`DEFAULT_WIP_CONFIGS` with their names in the caller's language."""
    return [{**entry, "name": _(entry["name"])} for entry in DEFAULT_WIP_CONFIGS]


def _experiment_row(
    name: str, result: SimulationResult, kwargs: Mapping[str, Any]
) -> dict[str, Any]:
    metrics = result.metrics
    lead = metrics["lead_time"]
    customer = metrics["customer_lead_time"]
    return {
        "name": name,
        "flow_wip_max": metrics.get("flow_wip_max"),
        "policy": {
            "unlimited": bool(kwargs.get("unlimited_wip")),
            "scale": kwargs.get("scale"),
            "queue_scale": kwargs.get("queue_scale"),
            "activity_scale": kwargs.get("activity_scale"),
            "flow_wip_max": kwargs.get("flow_wip_max"),
        },
        "lead_time_avg": lead.get("avg"),
        "lead_time_p50": lead.get("p50"),
        "lead_time_p85": lead.get("p85"),
        "lead_time_p95": lead.get("p95"),
        "customer_lead_time_avg": customer.get("avg"),
        "customer_lead_time_p85": customer.get("p85"),
        "throughput_per_week": metrics.get("throughput_per_week"),
        "flow_efficiency_pct": metrics.get("flow_efficiency_pct"),
        "avg_wip": metrics.get("avg_wip"),
        "avg_total_wip": metrics.get("avg_total_wip"),
        "delivered": metrics.get("delivered"),
        "unfinished": metrics.get("unfinished"),
        "bottleneck": (metrics.get("bottleneck") or {}).get("name"),
        "bottleneck_utilization_pct": metrics.get("bottleneck_utilization_pct"),
        "due_date_performance_pct": metrics.get("due_date_performance_pct"),
        "littles_law": metrics.get("littles_law"),
        "columns": metrics.get("columns"),
        "weekly_throughput": result.series.get("weekly_throughput", []),
        "lead_time_histogram": result.series.get("lead_time_histogram", []),
    }


def wip_experiment(
    columns: Sequence[Mapping[str, Any] | ColumnSpec],
    *,
    weeks: float = 16.0,
    arrival_rate: float = 8.0,
    class_mix: Mapping[str, float] | None = None,
    size_mix: Mapping[str, float] | None = None,
    seed: int = SEED,
    configs: Sequence[Mapping[str, Any]] | None = None,
    baseline_flow_wip_max: int | None = None,
    service_times: Mapping[str, float] | None = None,
    capacities: Mapping[str, int] | None = None,
    target_utilization: float = 0.85,
    variability: float = 0.6,
    warmup_weeks: float | None = None,
) -> dict[str, Any]:
    """Run one demand stream through several WIP policies (SPEC §8.4, ``kawa.sim``).

    Every row sees byte-identical demand; only the policy differs, so the comparison is
    causal rather than correlational. The headline result is Little's Law: as the
    whole-flow limit falls, system lead time falls with it while throughput holds —
    right up to the point where the limits drop below the team's capacity.
    """
    rows_config = list(configs) if configs else _default_wip_configs()
    policies = [
        {**config, "label": str(config.get("name") or _("Configuration {n}", n=index + 1))}
        for index, config in enumerate(rows_config)
    ]
    experiment = _sim.wip_experiment(
        columns,
        seed=seed,
        weeks=weeks,
        arrival_rate=arrival_rate,
        class_mix=class_mix,
        size_mix=size_mix,
        policies=policies,
        baseline_flow_wip_max=baseline_flow_wip_max,
        service_times=service_times,
        capacities=capacities,
        target_utilization=target_utilization,
        variability=variability,
        warmup_weeks=warmup_weeks,
    )
    stream = experiment.stream
    rows = [
        _experiment_row(run.policy["label"], _round_result(run.result), run.kwargs)
        for run in experiment.runs
    ]
    return {
        "kind": "wip_experiment",
        "seed": seed,
        "weeks": weeks,
        "arrival_rate": arrival_rate,
        "demand": {
            "cards": len(stream),
            "class_counts": stream.class_counts(),
            "arrivals_per_week": _round(len(stream) / max(1.0, float(weeks))),
        },
        "columns": [_column_dict(spec) for spec in experiment.specs],
        "rows": rows,
        "littles_law": [
            {
                "name": row["name"],
                "avg_wip": row["avg_wip"],
                "throughput_per_week": row["throughput_per_week"],
                "avg_lead_time_days": row["lead_time_avg"],
                "predicted_wip": (row.get("littles_law") or {}).get("predicted_wip"),
                "coherence_ratio": (row.get("littles_law") or {}).get("coherence_ratio"),
            }
            for row in rows
        ],
        "verdict": _wip_verdict(rows),
        "chart": {
            "x": "avg_wip",
            "y": "lead_time_p85",
            "points": [
                {
                    "name": row["name"],
                    "avg_wip": row["avg_wip"],
                    "lead_time_p85": row["lead_time_p85"],
                    "throughput_per_week": row["throughput_per_week"],
                }
                for row in rows
            ],
        },
    }


def _wip_verdict(rows: Sequence[Mapping[str, Any]]) -> str:
    """A written read-out of the experiment, in the language of a coach."""
    usable = [row for row in rows if row.get("lead_time_avg") is not None]
    if len(usable) < 2:
        return _("Not enough delivered work to compare these policies.")
    # The reference is the row without limits; a custom experiment without one
    # falls back to its loosest row (the highest average WIP).
    loosest = next(
        (row for row in usable if (row.get("policy") or {}).get("unlimited")),
        max(usable, key=lambda row: row.get("avg_wip") or 0.0),
    )
    best_throughput = max((row.get("throughput_per_week") or 0.0) for row in usable)
    # The best policy is the one with the shortest lead time that still keeps
    # throughput within 5% of the best any policy achieved. Anything below that
    # threshold is buying speed with delivery, which is not a trade worth making.
    healthy = [
        row for row in usable if (row.get("throughput_per_week") or 0.0) >= best_throughput * 0.95
    ]
    winner = min(healthy or usable, key=lambda row: row.get("lead_time_p85") or _INF)
    starved = [
        row for row in usable if (row.get("throughput_per_week") or 0.0) < best_throughput * 0.95
    ]

    lead_drop = _pct_change(winner.get("lead_time_p85"), loosest.get("lead_time_p85"))
    if winner is loosest or lead_drop is None or lead_drop >= 0:
        return _wip_verdict_no_gain(loosest, starved)

    parts: list[str] = []
    wip_drop = _pct_change(winner.get("avg_wip"), loosest.get("avg_wip"))
    throughput_delta = _pct_change(
        winner.get("throughput_per_week"), loosest.get("throughput_per_week")
    )
    parts.append(
        _(
            "“{winner}” is the policy to run: 85th-percentile system lead time {lead} days "
            "against {loosest_lead} days under “{loosest}”{lead_change}, while throughput held "
            "at {throughput} items/week{throughput_change}.",
            winner=winner["name"],
            lead=num(winner.get("lead_time_p85")),
            loosest_lead=num(loosest.get("lead_time_p85")),
            loosest=loosest["name"],
            lead_change=delta_pct(lead_drop),
            throughput=num(winner.get("throughput_per_week")),
            throughput_change=delta_pct(throughput_delta),
        )
    )
    if wip_drop is not None:
        parts.append(
            _(
                "Average work in progress fell from {loosest_wip} to {wip} items ({change}%) — "
                "lead time tracked it almost exactly, which is Little's Law doing its job: the "
                "only way to finish sooner is to start less.",
                loosest_wip=num(loosest.get("avg_wip")),
                wip=num(winner.get("avg_wip")),
                change=num(wip_drop, "+.1f"),
            )
        )
    if starved:
        worst = min(starved, key=lambda row: row.get("throughput_per_week") or 0.0)
        if worst.get("bottleneck_utilization_pct") is not None:
            parts.append(
                _(
                    "Past that point the trade turns: “{policy}” cut throughput to {throughput} "
                    "items/week with the bottleneck ({bottleneck}) only {utilization}% busy — "
                    "the limits are now below the team's capacity and the board is starving.",
                    policy=worst["name"],
                    throughput=num(worst.get("throughput_per_week")),
                    bottleneck=worst.get("bottleneck"),
                    utilization=num(worst.get("bottleneck_utilization_pct")),
                )
            )
        else:
            parts.append(
                _(
                    "Past that point the trade turns: “{policy}” cut throughput to {throughput} "
                    "items/week — the limits are now below the team's capacity and the board is "
                    "starving.",
                    policy=worst["name"],
                    throughput=num(worst.get("throughput_per_week")),
                )
            )
    customer_change = _pct_change(
        winner.get("customer_lead_time_avg"), loosest.get("customer_lead_time_avg")
    )
    if customer_change is not None and abs(customer_change) < 12:
        parts.append(
            _(
                "Note the honest part: end-to-end customer lead time barely moved ({change}%). "
                "Tight WIP does not make the queue disappear, it moves it in front of the "
                "commitment point where it is still visible, still negotiable, and not yet a "
                "promise.",
                change=num(customer_change, "+.1f"),
            )
        )
    return " ".join(parts)


def _wip_verdict_no_gain(reference: Mapping[str, Any], starved: Sequence[Mapping[str, Any]]) -> str:
    """No limit bought a shorter lead time: say so instead of comparing a row with itself."""
    parts = [
        _(
            "With this demand no WIP limit shortened the 85th-percentile system lead time "
            "without costing throughput: “{reference}” already finishes in {lead} days at "
            "{throughput} items/week. The board has slack, so the limits make no difference here.",
            reference=reference["name"],
            lead=num(reference.get("lead_time_p85")),
            throughput=num(reference.get("throughput_per_week")),
        )
    ]
    if starved:
        worst = min(starved, key=lambda row: row.get("throughput_per_week") or 0.0)
        parts.append(
            _(
                "Tighter limits only starve it: “{policy}” cut throughput to {throughput} "
                "items/week.",
                policy=worst["name"],
                throughput=num(worst.get("throughput_per_week")),
            )
        )
    parts.append(_("Keep the current policy and test again with more arrivals per week."))
    return " ".join(parts)


def class_of_service_experiment(
    columns: Sequence[Mapping[str, Any] | ColumnSpec],
    *,
    weeks: float = 16.0,
    arrival_rate: float = 8.0,
    seed: int = SEED,
    expedite_shares: Sequence[float] = DEFAULT_EXPEDITE_SHARES,
    class_mix: Mapping[str, float] | None = None,
    size_mix: Mapping[str, float] | None = None,
    wip_limits: Mapping[str, Any] | None = None,
    flow_wip_max: int | None = None,
    service_times: Mapping[str, float] | None = None,
    capacities: Mapping[str, int] | None = None,
    target_utilization: float = 0.85,
    variability: float = 0.6,
    warmup_weeks: float | None = None,
    expedite_preemption: bool = True,
) -> dict[str, Any]:
    """Vary the expedite share and measure the damage to standard work (SPEC §8.5).

    The same cards, with nested subsets promoted to expedite (``kawa.sim``): the damage
    reported is caused purely by the priority policy.
    """
    names = [
        _("{share}% expedite", share=num(min(1.0, max(0.0, float(share))) * 100, 0))
        for share in expedite_shares
    ]
    experiment = _sim.class_of_service_experiment(
        columns,
        seed=seed,
        weeks=weeks,
        arrival_rate=arrival_rate,
        expedite_shares=expedite_shares,
        class_mix=class_mix,
        size_mix=size_mix,
        wip_limits=wip_limits,
        flow_wip_max=flow_wip_max,
        service_times=service_times,
        capacities=capacities,
        target_utilization=target_utilization,
        variability=variability,
        warmup_weeks=warmup_weeks,
        expedite_preemption=expedite_preemption,
        labels=names,
    )
    specs = experiment.specs
    base = experiment.base
    rows: list[dict[str, Any]] = []
    for name, run in zip(names, experiment.runs, strict=True):
        share = run.share
        result = _round_result(run.result)
        by_class = result.metrics["by_class"]
        standard = by_class.get("standard", {})
        expedite = by_class.get("expedite", {})
        rows.append(
            {
                "expedite_share": round(share, 4),
                "expedite_share_pct": round(share * 100, 1),
                "expedite_cards": run.promoted,
                "name": name,
                "standard_lead_time_avg": standard.get("lead_time_avg"),
                "standard_lead_time_p85": standard.get("lead_time_p85"),
                "standard_delivered": standard.get("delivered"),
                "expedite_lead_time_avg": expedite.get("lead_time_avg"),
                "expedite_lead_time_p85": expedite.get("lead_time_p85"),
                "expedite_delivered": expedite.get("delivered"),
                "overall_lead_time_avg": result.metrics["lead_time"].get("avg"),
                "overall_lead_time_p85": result.metrics["lead_time"].get("p85"),
                "throughput_per_week": result.metrics.get("throughput_per_week"),
                "flow_efficiency_pct": result.metrics.get("flow_efficiency_pct"),
                "avg_wip": result.metrics.get("avg_wip"),
                "preemptions": result.metrics.get("preemptions"),
                "due_date_performance_pct": result.metrics.get("due_date_performance_pct"),
                "by_class": by_class,
            }
        )

    baseline = rows[0] if rows else None
    for row in rows:
        if baseline:
            row["standard_lead_time_delta_pct"] = _pct_change(
                row.get("standard_lead_time_p85"), baseline.get("standard_lead_time_p85")
            )
            row["throughput_delta_pct"] = _pct_change(
                row.get("throughput_per_week"), baseline.get("throughput_per_week")
            )
    return {
        "kind": "class_of_service_mix",
        "seed": seed,
        "weeks": weeks,
        "arrival_rate": arrival_rate,
        "expedite_preemption": expedite_preemption,
        "demand": {"cards": len(base), "class_counts": base.class_counts()},
        "columns": [_column_dict(spec) for spec in specs],
        "rows": rows,
        "verdict": _class_verdict(rows),
        "chart": {
            "x": "expedite_share_pct",
            "y": "standard_lead_time_p85",
            "points": [
                {
                    "expedite_share_pct": row["expedite_share_pct"],
                    "standard_lead_time_p85": row["standard_lead_time_p85"],
                    "expedite_lead_time_p85": row["expedite_lead_time_p85"],
                    "throughput_per_week": row["throughput_per_week"],
                }
                for row in rows
            ],
        },
    }


def _class_verdict(rows: Sequence[Mapping[str, Any]]) -> str:
    usable = [row for row in rows if row.get("standard_lead_time_p85") is not None]
    if len(usable) < 2:
        return _("Not enough standard-class deliveries to measure the cost of expediting.")
    baseline = usable[0]
    worst = max(usable, key=lambda row: row.get("standard_lead_time_p85") or 0.0)
    change = _pct_change(
        worst.get("standard_lead_time_p85"), baseline.get("standard_lead_time_p85")
    )
    parts = [
        _(
            "Going from {from_share}% to {to_share}% expedite pushed the standard class's "
            "85th-percentile lead time from {from_lead} to {to_lead} days{change}.",
            from_share=num(baseline["expedite_share_pct"], 0),
            to_share=num(worst["expedite_share_pct"], 0),
            from_lead=num(baseline.get("standard_lead_time_p85")),
            to_lead=num(worst.get("standard_lead_time_p85")),
            change=delta_pct(change),
        )
    ]
    if worst.get("expedite_lead_time_p85") is not None:
        parts.append(
            _(
                "The expedited items themselves came through in {lead} days at the 85th "
                "percentile — the queue did not get shorter, it got reordered.",
                lead=num(worst.get("expedite_lead_time_p85")),
            )
        )
    extra_items = (worst.get("expedite_cards") or 0) - (baseline.get("expedite_cards") or 0)
    if extra_items > 0 and change:
        delay = (worst.get("standard_lead_time_p85") or 0) - (
            baseline.get("standard_lead_time_p85") or 0
        )
        per_item = delay / extra_items
        parts.append(
            _(
                "That is roughly {delay} days of delay imposed on the standard class for every "
                "extra item somebody called urgent.",
                delay=num(per_item, 2),
            )
        )
    throughput_change = _pct_change(
        worst.get("throughput_per_week"), baseline.get("throughput_per_week")
    )
    if throughput_change is not None:
        parts.append(
            _(
                "Total throughput moved {change}% — expediting does not create capacity, it only "
                "decides who waits.",
                change=num(throughput_change, "+.1f"),
            )
        )
    return " ".join(parts)


# ---------------------------------------------------------------------------
# Replay of a real board (SPEC §8 — "replay a real board under new policies")
# ---------------------------------------------------------------------------


def board_history(db: Any, board_id: str) -> dict[str, Any]:
    """Read the arrival pattern and observed dwell times of a real board.

    ``db`` is a synchronous SQLAlchemy ``Session`` (routers hand one over through
    ``AsyncSession.run_sync``); the persistence imports stay local to this reader.
    """
    from sqlalchemy import select

    from ..models import BoardColumn, Card, CardMovement
    from ..settings import zone as workspace_zone

    columns = [
        dict(row._mapping)
        for row in db.execute(
            select(
                BoardColumn.id,
                BoardColumn.name,
                BoardColumn.position,
                BoardColumn.segment,
                BoardColumn.kind,
                BoardColumn.wip_min,
                BoardColumn.wip_max,
                BoardColumn.is_commitment_point,
                BoardColumn.is_delivery_point,
            )
            .where(BoardColumn.board_id == board_id)
            .order_by(BoardColumn.position)
        )
    ]
    if not columns:
        raise ValueError("That board has no columns to replay.")
    creations = [
        {"moved_at": moved_at}
        for moved_at in db.scalars(
            select(CardMovement.moved_at)
            .where(CardMovement.board_id == board_id, CardMovement.from_column_id.is_(None))
            .order_by(CardMovement.moved_at)
        )
    ]
    dwells = [
        {"column_id": column_id, "seconds": seconds}
        for column_id, seconds in db.execute(
            select(CardMovement.from_column_id, CardMovement.seconds_in_from_column).where(
                CardMovement.board_id == board_id,
                CardMovement.from_column_id.is_not(None),
                CardMovement.seconds_in_from_column.is_not(None),
                CardMovement.seconds_in_from_column > 0,
            )
        )
    ]
    deliveries = [
        {"delivered_at": delivered_at}
        for delivered_at in db.scalars(
            select(Card.delivered_at)
            .where(Card.board_id == board_id, Card.delivered_at.is_not(None))
            .order_by(Card.delivered_at)
        )
    ]

    moments = [moment for moment in (_parse_iso(row["moved_at"]) for row in creations) if moment]
    moments.sort()
    arrival_days: list[float] = []
    if moments:
        origin = moments[0]
        arrival_days = [(moment - origin).total_seconds() / 86400.0 for moment in moments]

    by_column: dict[str, list[float]] = {}
    for row in dwells:
        by_column.setdefault(str(row["column_id"]), []).append(float(row["seconds"]) / 86400.0)
    observed_service = {
        column_id: percentile(values, 50) or 0.0 for column_id, values in by_column.items()
    }

    span_days = arrival_days[-1] if arrival_days else 0.0
    weeks = max(1.0, span_days / 7.0)
    return {
        "columns": columns,
        "arrival_days": arrival_days,
        "weeks": weeks,
        "arrival_rate": (len(arrival_days) / weeks) if weeks else 0.0,
        "observed_service_days": observed_service,
        "observed_weekly_throughput": weekly_throughput_from_deliveries(
            [row["delivered_at"] for row in deliveries],
            zone=workspace_zone(db),
            end=datetime.now(UTC),
        ),
        "first_arrival_at": moments[0].isoformat().replace("+00:00", "Z") if moments else None,
        "last_arrival_at": moments[-1].isoformat().replace("+00:00", "Z") if moments else None,
    }


def replay(
    db: Any,
    board_id: str,
    *,
    policies: Sequence[Mapping[str, Any]] | None = None,
    seed: int = 20260816,
    weeks: float | None = None,
    use_observed_service_times: bool = True,
    target_utilization: float = 0.85,
    baseline_flow_wip_max: int | None = None,
    class_mix: Mapping[str, float] | None = None,
    warmup_weeks: float | None = None,
) -> dict[str, Any]:
    """Re-run a real board's own arrival pattern under different policies.

    The arrivals are the board's actual card-creation timestamps and the service
    times are its own observed median dwell per activity column, so the baseline
    row should land close to what the board really did. Every other row answers
    "what if we had run this policy instead, against exactly the demand we
    actually received".
    """
    history = board_history(db, board_id)
    service_times = history["observed_service_days"] if use_observed_service_times else None
    specs = column_specs_from_rows(history["columns"], service_times=service_times)
    arrival_days = history["arrival_days"]
    if not arrival_days:
        raise ValueError("That board has no card history to replay.")
    span_weeks = float(weeks) if weeks else float(history["weeks"])
    horizon = span_weeks * 7.0
    kept = [day for day in arrival_days if day <= horizon]
    if len(kept) < 2:
        # A shorter requested window than the board's history simply keeps the
        # most recent slice, which is the useful part of a long-lived board.
        offset = max(0.0, (arrival_days[-1] if arrival_days else 0.0) - horizon)
        kept = [day - offset for day in arrival_days if day >= offset]
    stream = build_demand_stream(
        specs,
        weeks=span_weeks,
        arrival_rate=history["arrival_rate"] or 1.0,
        class_mix=class_mix,
        seed=seed,
        arrival_days=kept,
    )

    rows_config = list(policies) if policies else _default_wip_configs()
    baseline_flow = baseline_flow_wip_max
    if baseline_flow is None:
        from sqlalchemy import select

        from ..models import Board

        wip_max = db.scalar(select(Board.wip_max).where(Board.id == board_id))
        baseline_flow = int(wip_max) if wip_max else None

    rows: list[dict[str, Any]] = []
    for index, config in enumerate(rows_config):
        name = str(config.get("name") or _("Policy {n}", n=index + 1))
        kwargs = _sim.policy_kwargs(config, baseline_flow)
        result = simulate_flow(
            specs,
            stream=stream,
            seed=seed,
            service_times=service_times,
            target_utilization=target_utilization,
            auto_calibrate=not use_observed_service_times,
            warmup_weeks=warmup_weeks,
            label=name,
            **kwargs,
        )
        rows.append(_experiment_row(name, result, kwargs))

    return {
        "kind": "replay",
        "seed": seed,
        "source_board_id": board_id,
        "weeks": _round(span_weeks),
        "demand": {
            "cards": len(stream),
            "class_counts": stream.class_counts(),
            "arrivals_per_week": _round(len(stream) / max(1.0, span_weeks)),
            "first_arrival_at": history["first_arrival_at"],
            "last_arrival_at": history["last_arrival_at"],
        },
        "observed": {
            "weekly_throughput": history["observed_weekly_throughput"],
            "throughput_per_week": _round(_mean(history["observed_weekly_throughput"] or [0])),
            "service_days": {
                key: _round(value, 3) for key, value in history["observed_service_days"].items()
            },
        },
        "columns": [_column_dict(spec) for spec in specs],
        "rows": rows,
        "verdict": _replay_verdict(rows, history),
        "chart": {
            "x": "avg_wip",
            "y": "lead_time_p85",
            "points": [
                {
                    "name": row["name"],
                    "avg_wip": row["avg_wip"],
                    "lead_time_p85": row["lead_time_p85"],
                    "throughput_per_week": row["throughput_per_week"],
                }
                for row in rows
            ],
        },
    }


def _replay_verdict(rows: Sequence[Mapping[str, Any]], history: Mapping[str, Any]) -> str:
    if not rows:
        return _("No policy produced enough delivered work to judge.")
    observed = _mean(history.get("observed_weekly_throughput") or [])
    parts = [
        _(
            "Replayed {arrivals} real arrivals from this board through {policies} policies.",
            arrivals=len(history.get("arrival_days") or []),
            policies=len(rows),
        )
    ]
    if observed:
        parts.append(
            _(
                "The board itself delivered {throughput} items/week over the same demand.",
                throughput=num(observed, 1),
            )
        )
    parts.append(_wip_verdict(rows))
    return " ".join(part for part in parts if part)


# ---------------------------------------------------------------------------
# Cross-run comparison (SPEC §8.6)
# ---------------------------------------------------------------------------

#: metric key -> (label, unit, lower_is_better). Labels are English catalog keys.
COMPARABLE_METRICS: tuple[tuple[str, str, str, bool], ...] = (
    ("lead_time_avg", N_("Lead time (avg)"), "days", True),
    ("lead_time_p85", N_("Lead time (85th)"), "days", True),
    ("customer_lead_time_avg", N_("Customer lead time (avg)"), "days", True),
    ("throughput_per_week", N_("Throughput"), "items/week", False),
    ("flow_efficiency_pct", N_("Flow efficiency"), "%", False),
    ("avg_wip", N_("Average WIP"), "items", True),
    ("delivered", N_("Delivered"), "items", False),
    ("due_date_performance_pct", N_("Due-date performance"), "%", False),
)


def _flatten_run(results: Mapping[str, Any]) -> dict[str, Any]:
    """Pull one comparable metric row out of any run kind's ``results`` blob."""
    kind = str(results.get("kind") or "")
    if kind in {"wip_experiment", "class_of_service_mix", "replay"}:
        rows = results.get("rows") or []
        if not rows:
            return {}
        # The representative row of an experiment is its recommended policy: the
        # fastest one that did not sacrifice throughput.
        usable = [row for row in rows if row.get("lead_time_p85") is not None]
        if not usable:
            return {}
        best_throughput = max((row.get("throughput_per_week") or 0.0) for row in usable)
        healthy = [
            row
            for row in usable
            if (row.get("throughput_per_week") or 0.0) >= best_throughput * 0.95
        ]
        chosen = min(healthy or usable, key=lambda row: row.get("lead_time_p85") or _INF)
        flat = {key: chosen.get(key) for key, _, _, _ in COMPARABLE_METRICS}
        if kind == "class_of_service_mix":
            flat["lead_time_avg"] = chosen.get("overall_lead_time_avg")
            flat["lead_time_p85"] = chosen.get("overall_lead_time_p85")
        flat["highlight"] = chosen.get("name")
        return flat
    if kind in {"monte_carlo_when", "monte_carlo_how_many"}:
        return {
            "forecast_p50": (results.get("percentiles") or {}).get("p50"),
            "forecast_p85": (results.get("percentiles") or {}).get("p85"),
            "forecast_p95": (results.get("percentiles") or {}).get("p95"),
            "unit": results.get("unit"),
            "highlight": results.get("sentence"),
        }
    if "metrics" in results:
        metrics = results["metrics"]
        return {
            "lead_time_avg": (metrics.get("lead_time") or {}).get("avg"),
            "lead_time_p85": (metrics.get("lead_time") or {}).get("p85"),
            "customer_lead_time_avg": (metrics.get("customer_lead_time") or {}).get("avg"),
            "throughput_per_week": metrics.get("throughput_per_week"),
            "flow_efficiency_pct": metrics.get("flow_efficiency_pct"),
            "avg_wip": metrics.get("avg_wip"),
            "delivered": metrics.get("delivered"),
            "due_date_performance_pct": metrics.get("due_date_performance_pct"),
        }
    return {}


def compare_runs(runs: Sequence[Mapping[str, Any]]) -> dict[str, Any]:
    """Align several stored runs into one table with deltas and a verdict.

    ``runs`` are ``simulation_runs`` rows whose ``results`` have already been
    decoded from JSON. The first run is the baseline every delta is measured
    against, because a comparison without a reference point is just a list.
    """
    if len(runs) < 2:
        raise ValueError("Comparing runs needs at least two of them.")
    flattened = [(run, _flatten_run(run.get("results") or {})) for run in runs]
    forecast_only = all(
        str((run.get("results") or {}).get("kind", "")).startswith("monte_carlo")
        for run, _ in flattened
    )

    metric_defs = (
        (
            ("forecast_p50", N_("Forecast (50%)"), "", False),
            ("forecast_p85", N_("Forecast (85%)"), "", False),
            ("forecast_p95", N_("Forecast (95%)"), "", False),
        )
        if forecast_only
        else COMPARABLE_METRICS
    )
    present = [
        definition
        for definition in metric_defs
        if any(flat.get(definition[0]) is not None for _, flat in flattened)
    ]

    baseline_run, baseline_flat = flattened[0]
    rows: list[dict[str, Any]] = []
    for key, label, unit, lower_is_better in present:
        cells = []
        base_value = baseline_flat.get(key)
        for run, flat in flattened:
            value = flat.get(key)
            delta = _pct_change(value, base_value)
            improved = None
            if delta is not None and delta != 0:
                improved = (delta < 0) if lower_is_better else (delta > 0)
            cells.append(
                {
                    "run_id": run.get("id"),
                    "run_name": run.get("name"),
                    "value": value,
                    "delta_pct": delta,
                    "improved": improved,
                }
            )
        rows.append(
            {
                "key": key,
                "label": _(label),
                "unit": unit,
                "lower_is_better": lower_is_better,
                "cells": cells,
                "baseline": base_value,
            }
        )

    deltas: dict[str, Any] = {}
    for run, flat in flattened[1:]:
        deltas[str(run.get("id"))] = {
            key: _pct_change(flat.get(key), baseline_flat.get(key)) for key, _, _, _ in present
        }

    return {
        "metrics": [definition[0] for definition in present],
        "rows": rows,
        "deltas": deltas,
        "baseline_run_id": baseline_run.get("id"),
        "verdict": _compare_verdict(flattened, present),
    }


def _compare_verdict(
    flattened: Sequence[tuple[Mapping[str, Any], Mapping[str, Any]]],
    present: Sequence[tuple[str, str, str, bool]],
) -> str:
    baseline_run, baseline_flat = flattened[0]
    baseline_name = baseline_run.get("name") or _("the baseline run")
    keys = {definition[0] for definition in present}

    if "forecast_p85" in keys:
        parts = [_("Measured against “{baseline}”:", baseline=baseline_name)]
        for run, flat in flattened[1:]:
            delta = _pct_change(flat.get("forecast_p85"), baseline_flat.get("forecast_p85"))
            parts.append(
                _(
                    "“{run}” forecasts {forecast} at 85% confidence{change}.",
                    run=run.get("name"),
                    forecast=num(flat.get("forecast_p85")),
                    change=delta_pct(delta),
                )
            )
        return " ".join(parts)

    ranked = [
        (run, flat)
        for run, flat in flattened
        if flat.get("lead_time_p85") is not None and flat.get("throughput_per_week") is not None
    ]
    if not ranked:
        return _(
            "“{baseline}” is the only run with enough delivered work to compare.",
            baseline=baseline_name,
        )
    best_throughput = max((flat.get("throughput_per_week") or 0.0) for _, flat in ranked)
    healthy = [
        (run, flat)
        for run, flat in ranked
        if (flat.get("throughput_per_week") or 0.0) >= best_throughput * 0.95
    ]
    winner_run, winner_flat = min(
        healthy or ranked, key=lambda pair: pair[1].get("lead_time_p85") or _INF
    )
    lead_delta = _pct_change(winner_flat.get("lead_time_p85"), baseline_flat.get("lead_time_p85"))
    wip_delta = _pct_change(winner_flat.get("avg_wip"), baseline_flat.get("avg_wip"))
    throughput_delta = _pct_change(
        winner_flat.get("throughput_per_week"), baseline_flat.get("throughput_per_week")
    )
    if winner_run is baseline_run:
        return _(
            "“{baseline}” is still the best of these {runs} runs: {lead} days at the 85th "
            "percentile on {throughput} items/week. Nothing tried here beat it without costing "
            "delivery.",
            baseline=baseline_name,
            runs=len(flattened),
            lead=num(winner_flat.get("lead_time_p85")),
            throughput=num(winner_flat.get("throughput_per_week")),
        )
    values = {
        "winner": winner_run.get("name"),
        "lead": num(winner_flat.get("lead_time_p85")),
        "throughput": num(winner_flat.get("throughput_per_week")),
        "throughput_change": delta_pct(throughput_delta),
    }
    if lead_delta is not None:
        first = _(
            "“{winner}” wins: 85th-percentile lead time {lead} days ({change}% vs “{baseline}”) "
            "at {throughput} items/week{throughput_change}.",
            change=num(lead_delta, "+.1f"),
            baseline=baseline_name,
            **values,
        )
    else:
        first = _(
            "“{winner}” wins: 85th-percentile lead time {lead} days at {throughput} "
            "items/week{throughput_change}.",
            **values,
        )
    parts = [first]
    if wip_delta is not None:
        parts.append(
            _(
                "It carries {change}% work in progress to do it.",
                change=num(wip_delta, "+.1f"),
            )
        )
    if winner_flat.get("highlight"):
        parts.append(
            _(
                "Recommended policy inside that run: “{policy}”.",
                policy=winner_flat["highlight"],
            )
        )
    return " ".join(parts)
