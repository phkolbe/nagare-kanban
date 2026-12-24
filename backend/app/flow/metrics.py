"""Every flow metric in SPEC §7.1, computed from movement history.

The numbers are the Kawa's (:mod:`kawa.indicators`, KAWA-106): each panel here asks it for the
figures of :attr:`MetricsContext.snapshot` and dresses them with what is the Nagare's own — the
cards' names and titles, the labels in the caller's language, the verdicts, the rounding and
the shape of the charts.

Design rules this module follows, because a flow dashboard that lies is worse
than no dashboard:

1. **Nothing is estimated from the card's current column.** Durations come from
   :mod:`backend.app.flow.intervals`, i.e. from ``card_movements``.
2. **Percentiles use linear interpolation** between order statistics (the
   ``R type 7`` / ``numpy`` default). Kanban capability claims live or die on the
   85th percentile, and nearest-rank quantisation visibly distorts it on the
   small samples real teams have.
3. **Small samples are labelled, not hidden.** Every KPI carries
   ``sample_size`` and sets ``low_confidence`` below eight observations
   (SPEC §7.1) instead of quietly rendering a confident-looking number.
4. **One load, many metrics.** :class:`MetricsContext` reads columns, cards,
   movements and blockers once (through :mod:`.adapter`, the only place with SQL)
   and builds the Kawa's snapshot; no function below touches the database.
5. **Filters are honoured everywhere.** ``from``/``to``/``project_id``/
   ``service_class``/``segment`` and the board's ``count_envelope_in_metrics``
   toggle change the numbers, never the response shape.

Every series-shaped result uses one envelope so the charts agent can render any
of them with the same code::

    {"series": [{"key", "label", "color_role", "points": [{"x", "y", ...}]}],
     "meta": {...}}
"""

from __future__ import annotations

import math
from collections import Counter, defaultdict
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import UTC, date, datetime, time, timedelta
from typing import TYPE_CHECKING, Any
from zoneinfo import ZoneInfo

from kawa import indicators as _ind
from kawa import stats as _stats
from kawa.flow import FlowSnapshot, ItemFlow
from kawa.model import Rework
from kawa.time import Calendar

from ..instants import parse_iso
from ..texts import N_, _, num
from .intervals import (
    ACTIVITY,
    DAY,
    DONE,
    ENVELOPE,
    QUEUE,
    Interval,
    LeadTimes,
    TouchWait,
    lead_times,
    touch_wait,
)

if TYPE_CHECKING:
    from sqlalchemy.orm import Session

__all__ = [
    "LOW_CONFIDENCE_SAMPLE",
    "PERCENTILES",
    "MetricsContext",
    "aging",
    "blockers",
    "cfd",
    "demand",
    "distribution",
    "flow_efficiency",
    "littles_law",
    "percentile",
    "percentile_set",
    "rework",
    "scatter",
    "summary",
    "throughput",
]

#: The four percentiles SPEC §7.1 requires wherever a distribution exists.
PERCENTILES: tuple[int, ...] = _stats.LEVELS

#: Below this many observations a KPI is flagged ``low_confidence`` (SPEC §7.1, the Kawa's).
LOW_CONFIDENCE_SAMPLE = _stats.LOW_SAMPLE

DEFAULT_WINDOW_DAYS = 90

#: Hard ceiling on points in a time series, so a five-year window cannot make the
#: browser render 1 800 stacked polygons.
MAX_SERIES_POINTS = 400

#: Bars of the lead-time histogram: a histogram nobody can read is not a histogram.
MAX_BINS = 120

_SERVICE_CLASS_ROLE = {
    "expedite": "sc-expedite",
    "standard": "sc-standard",
    "fixed_date": "sc-fixed-date",
    "intangible": "sc-intangible",
}

#: Display labels (English catalog keys; translate with ``_`` at use time).
_SERVICE_CLASS_LABEL = {
    "expedite": N_("Expedite"),
    "standard": N_("Standard"),
    "fixed_date": N_("Fixed date"),
    "intangible": N_("Intangible"),
}

_DEMAND_TYPE_LABEL = {
    "value": N_("Value demand"),
    "failure": N_("Failure demand"),
    "maintenance": N_("Maintenance"),
}

#: ``key.replace("_", " ").title()`` for every known value, so it can be translated.
_VALUE_AREA_LABEL = {
    "feature": N_("Feature"),
    "defect": N_("Defect"),
    "risk": N_("Risk"),
    "debt": N_("Debt"),
    "compliance": N_("Compliance"),
    "unknown": N_("Unknown"),
}

_BLOCKER_CATEGORY_LABEL = {
    "dependency": N_("Dependency"),
    "external_vendor": N_("External Vendor"),
    "waiting_on_customer": N_("Waiting On Customer"),
    "technical": N_("Technical"),
    "people": N_("People"),
    "compliance": N_("Compliance"),
    "environment": N_("Environment"),
    "other": N_("Other"),
    # NGK-134 (DVO-06): the waits the delivery tools turn into blockers.
    "pipeline": N_("Pipeline"),
    "review": N_("Review"),
    "approval": N_("Approval"),
}

_PERIOD_TITLE = {"day": N_("Day"), "week": N_("Week"), "month": N_("Month")}
_DELIVERED_PER = {
    "day": N_("Delivered per day"),
    "week": N_("Delivered per week"),
    "month": N_("Delivered per month"),
}
_ROLLING_AVERAGE = {
    "day": N_("{n}-day rolling average"),
    "week": N_("{n}-week rolling average"),
    "month": N_("{n}-month rolling average"),
}

_DEMAND_TYPE_ROLE = {"value": "success", "failure": "danger", "maintenance": "info"}

_COLUMN_KIND_ROLE = {
    ENVELOPE: "envelope",
    QUEUE: "queue",
    ACTIVITY: "activity",
    DONE: "done",
}


# ---------------------------------------------------------------------------
# statistics
# ---------------------------------------------------------------------------


def percentile(values: Sequence[float], p: float) -> float | None:
    """The ``p``-th percentile with linear interpolation (``kawa.stats.percentile``).

    Matches ``numpy.percentile(..., method="linear")`` and R's type-7 quantile.
    Nearest-rank would round an 85th percentile of a 10-item sample to the 9th
    value, overstating capability by a whole order statistic — which is exactly
    the number teams turn into a service level expectation.
    """
    return _stats.percentile(values, p)


def percentile_set(
    values: Sequence[float], points: Sequence[int] = PERCENTILES
) -> dict[str, float]:
    """``{"p50": …, "p70": …, "p85": …, "p95": …}``, rounded to 4 places for the screen
    (the Kawa does not round, KAWA-D9); empty when there is no data."""
    return {key: round(value, 4) for key, value in _stats.percentiles(values, points).items()}


_mean = _stats.mean
_stdev = _stats.stdev


def _r(value: Any, digits: int = 3) -> float | None:
    """Round for transport, turning NaN/inf into ``None`` so the JSON stays valid."""
    if value is None:
        return None
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    if not math.isfinite(number):
        return None
    return round(number, digits)


def _pct(part: float, whole: float) -> float | None:
    """``part / whole × 100`` with an explicit zero-denominator guard."""
    if not whole:
        return None
    return part / whole * 100.0


def _pc(share: float | None) -> float | None:
    """The Kawa's share (0 to 1) as the percentage the screens show."""
    return None if share is None else share * 100.0


# ---------------------------------------------------------------------------
# time helpers
# ---------------------------------------------------------------------------


def _utc(moment: datetime) -> datetime:
    return moment if moment.tzinfo else moment.replace(tzinfo=UTC)


def _parse_bound(
    value: str | datetime | None, *, end_of_day: bool, calendar: Calendar
) -> datetime | None:
    """Parse a ``from``/``to`` filter; a bare date is the whole day in the workspace's zone
    (KAWA-D10), from its local midnight to the last instant before the next one."""
    if value is None or value == "":
        return None
    if isinstance(value, datetime):
        return _utc(value)
    text = str(value).strip()
    parsed = parse_iso(text)
    if parsed is None:
        return None
    date_only = len(text) == 10 and text.count("-") == 2
    if date_only:
        day = date.fromisoformat(text)
        return calendar.day_end(day) if end_of_day else calendar.day_start(day)
    return parsed


def end_of_day(day: str | datetime | None, zone: ZoneInfo) -> datetime | None:
    """When a due day is over: the midnight that ends it in the workspace time zone. A card
    delivered on its due day is on time (04/11/2026; it used to be the midnight UTC that
    starts the day, so the due day itself counted as late)."""
    moment = parse_iso(day)
    if moment is None:
        return None
    following = moment.date() + timedelta(days=1)
    return datetime.combine(following, time(0, 0), tzinfo=zone).astimezone(UTC)


def _iso(moment: datetime | None) -> str | None:
    if moment is None:
        return None
    return _utc(moment).strftime("%Y-%m-%dT%H:%M:%SZ")


def _day_key(moment: datetime, calendar: Calendar) -> str:
    """The local day of ``moment`` in the workspace's zone, ``YYYY-MM-DD``."""
    return calendar.day(moment).isoformat()


def _period_start(moment: datetime, period: str, calendar: Calendar) -> datetime:
    """The start of the local day / week (Monday) / month of an instant (KAWA-D10)."""
    return calendar.period_start(moment, period)  # type: ignore[arg-type]


# ---------------------------------------------------------------------------
# per-card snapshot
# ---------------------------------------------------------------------------


@dataclass(slots=True)
class CardRecord:
    """One card with everything the metrics need, computed exactly once."""

    card: dict[str, Any]
    #: The card in the Kawa's snapshot: what every calculation reads.
    flow: ItemFlow
    intervals: list[Interval]
    lead: LeadTimes
    split: TouchWait
    created_at: datetime | None
    start_at: datetime | None
    committed_at: datetime | None
    delivered_at: datetime | None
    #: When the due day ends (``end_of_day``): delivered at or before it is on time.
    due_date: datetime | None

    @property
    def id(self) -> str:
        return str(self.card.get("id"))

    @property
    def is_delivered(self) -> bool:
        return self.delivered_at is not None

    def in_flight_at(self, moment: datetime) -> bool:
        """Committed but not yet delivered as of ``moment`` (SPEC §7.1 WIP)."""
        return self.flow.in_progress_at(moment)

    def started_at(self, moment: datetime) -> bool:
        """Present in the flow (not sealed, not delivered) as of ``moment``."""
        return self.flow.present_at(moment)

    def age_days(self, moment: datetime) -> float:
        """Aging: ``now − committed_at``, falling back to the flow start upstream."""
        return self.flow.age_days(moment)


# ---------------------------------------------------------------------------
# context
# ---------------------------------------------------------------------------


class MetricsContext:
    """One filtered snapshot of a board, shared by every metric function.

    Everything is read in the constructor — columns, cards, movements, blockers,
    projects and the two workspace counts the maturity model needs — so the
    context is plain data afterwards. Routers build it inside
    ``AsyncSession.run_sync`` and then compute with no database in sight.
    """

    def __init__(
        self,
        db: Session,
        board: Mapping[str, Any],
        *,
        frm: str | datetime | None = None,
        to: str | datetime | None = None,
        project_id: str | None = None,
        service_class: str | None = None,
        segment: str = "unified",
        include_envelope: bool | None = None,
        now: str | datetime | None = None,
    ) -> None:
        # The readers need the database layer; whoever only computes must not import it.
        from . import adapter

        self.board = dict(board)
        self.board_id = str(board["id"])

        self.now = _utc(parse_iso(now) or datetime.now(UTC)) if now else datetime.now(UTC)
        self.segment = segment if segment in {"upstream", "downstream", "unified"} else "unified"
        self.project_id = project_id or None
        self.service_class = service_class or None
        self.include_envelope = (
            bool(board.get("count_envelope_in_metrics"))
            if include_envelope is None
            else bool(include_envelope)
        )

        #: The workspace's calendar: days, weeks (from Monday) and months are local (KAWA-D10).
        self.zone = adapter.workspace_zone(db)
        self.calendar = Calendar(self.zone)
        window_end = _parse_bound(to, end_of_day=True, calendar=self.calendar) or self.now
        window_start = _parse_bound(frm, end_of_day=False, calendar=self.calendar) or (
            window_end - timedelta(days=DEFAULT_WINDOW_DAYS)
        )
        if window_start > window_end:
            window_start, window_end = window_end, window_start
        self.window_start = window_start
        self.window_end = window_end
        #: Analysis instant. A window that ends in the past makes every "current"
        #: metric an as-of reading rather than a mix of past and present.
        self.as_of = min(window_end, self.now)
        span = window_end - window_start
        self.previous_end = window_start
        self.previous_start = window_start - span

        # -- board structure and flow -----------------------------------------
        #: The flow of the period as the Kawa sees it (KAWA-106): what the indicators read.
        self.snapshot: FlowSnapshot
        self.snapshot, cards, columns, self._blockers = adapter.board_snapshot(
            db,
            self.board_id,
            calendar=self.calendar,
            frm=window_start,
            to=window_end,
            now=self.now,
            include_envelope=self.include_envelope,
            project_id=self.project_id,
            service_class=self.service_class,
        )
        self.window_days = self.snapshot.days
        self.columns_by_id: dict[str, dict[str, Any]] = columns
        self.all_columns: list[dict[str, Any]] = sorted(
            columns.values(), key=lambda row: (int(row.get("position") or 0), row.get("name") or "")
        )
        self.commitment_column = next(
            (c for c in self.all_columns if c.get("is_commitment_point")), None
        )
        self.delivery_column = next(
            (c for c in self.all_columns if c.get("is_delivery_point")),
            next((c for c in reversed(self.all_columns) if c.get("kind") == DONE), None),
        )
        self.flow_columns: list[dict[str, Any]] = [
            column for column in self.all_columns if self._column_in_scope(column)
        ]
        self.flow_column_ids: list[str] = [c["id"] for c in self.flow_columns]

        # -- per-card snapshot ----------------------------------------------
        self.records: list[CardRecord] = [
            self._record(card, flow) for card, flow in zip(cards, self.snapshot.flows, strict=True)
        ]
        self.records_by_id: dict[str, CardRecord] = {r.id: r for r in self.records}
        self._reworks: list[dict[str, Any]] = adapter.load_reworks(
            db, self.board_id, self.records_by_id.keys()
        )
        self._projects: dict[str, dict[str, Any]] = adapter.load_projects(db)
        #: Read by the maturity model (KMM): operational boards in the workspace, and
        #: WIP experiments run against this board or a clone of it.
        self.operational_board_count = adapter.load_operational_board_count(db)
        self.wip_experiment_count = adapter.load_wip_experiment_count(db, self.board_id)

    # -- construction helpers ------------------------------------------------

    def _column_in_scope(self, column: Mapping[str, Any]) -> bool:
        """Is this column part of the filtered flow the caller asked about?"""
        if column.get("kind") == ENVELOPE and not self.include_envelope:
            return False
        if self.segment == "unified":
            return True
        return column.get("segment") == self.segment

    def _record(self, card: dict[str, Any], flow: ItemFlow) -> CardRecord:
        intervals = [
            Interval(visit, self.columns_by_id[visit.stage_id]) for visit in flow.intervals
        ]
        #: Intervals that count toward touch/wait under the current filters.
        scoped = [i for i in intervals if self._column_in_scope(i.column)]
        return CardRecord(
            card=card,
            flow=flow,
            intervals=intervals,
            lead=lead_times(card, self.include_envelope),
            split=touch_wait(card, scoped, self.include_envelope),
            created_at=flow.item.created_at,
            start_at=flow.started_at,
            committed_at=flow.committed_at,
            delivered_at=flow.delivered_at,
            due_date=end_of_day(card.get("due_date"), self.zone),
        )

    # -- loaded data ---------------------------------------------------------

    @property
    def rework_rows(self) -> list[dict[str, Any]]:
        """Reworks on this board's (filtered) cards, oldest first."""
        return self._reworks

    @property
    def returns(self) -> list[Rework]:
        """The same reworks as the Kawa's, for :func:`kawa.indicators.rework`."""
        return [
            Rework(
                str(row["card_id"]),
                str(row.get("from_column_id")),
                at,
                str(row.get("rework_category") or "other"),
            )
            for row in self._reworks
            if (at := parse_iso(row.get("moved_at"))) is not None
        ]

    @property
    def previous(self) -> FlowSnapshot:
        """The window of equal length just before this one: what the trends compare with."""
        return self.snapshot.during(self.previous_start, self.previous_end)

    def fixed_dates(self) -> dict[str, datetime]:
        """When the due day ends, per fixed-date card that has one."""
        return {
            r.id: r.due_date
            for r in self.records
            if r.due_date is not None and r.card.get("service_class") == "fixed_date"
        }

    @property
    def blocker_rows(self) -> list[dict[str, Any]]:
        """Blockers on this board's (filtered) cards."""
        return self._blockers

    @property
    def projects(self) -> dict[str, dict[str, Any]]:
        """Projects referenced by this board's cards, keyed by id."""
        return self._projects

    # -- cohorts -------------------------------------------------------------

    def delivered_between(
        self, start: datetime | None = None, end: datetime | None = None
    ) -> list[CardRecord]:
        """Cards whose ``delivered_at`` falls in ``(start, end]``."""
        start = self.window_start if start is None else start
        end = self.window_end if end is None else end
        return [
            record
            for record in self.records
            if record.delivered_at is not None and start <= record.delivered_at <= end
        ]

    def arrived_between(
        self, start: datetime | None = None, end: datetime | None = None
    ) -> list[CardRecord]:
        """Cards whose flow clock started in ``(start, end]`` — the arrival rate."""
        start = self.window_start if start is None else start
        end = self.window_end if end is None else end
        return [
            record
            for record in self.records
            if record.start_at is not None and start <= record.start_at <= end
        ]

    def in_flight_at(self, moment: datetime | None = None) -> list[CardRecord]:
        """WIP: committed and not delivered as of ``moment`` (SPEC §7.1)."""
        moment = self.as_of if moment is None else moment
        return [record for record in self.records if record.in_flight_at(moment)]

    def active_at(self, moment: datetime | None = None) -> list[CardRecord]:
        """Every card present in the flow — upstream options included."""
        moment = self.as_of if moment is None else moment
        out: list[CardRecord] = []
        for record in self.records:
            if record.card.get("envelope_state") == "sealed" and not self.include_envelope:
                continue
            if not record.started_at(moment) and not (
                record.card.get("envelope_state") == "sealed"
                and self.include_envelope
                and record.created_at is not None
                and record.created_at <= moment
            ):
                continue
            out.append(record)
        return out

    # -- shared descriptors --------------------------------------------------

    def filters(self) -> dict[str, Any]:
        """Echo of the filters that produced this snapshot."""
        return {
            "from": _iso(self.window_start),
            "to": _iso(self.window_end),
            "as_of": _iso(self.as_of),
            "project_id": self.project_id,
            "service_class": self.service_class,
            "segment": self.segment,
            "include_envelope": self.include_envelope,
            "window_days": _r(self.window_days, 2),
        }

    def envelope(
        self,
        kind: str,
        series: list[dict[str, Any]],
        *,
        meta: dict[str, Any] | None = None,
        percentiles: dict[str, float] | None = None,
        categories: list[Any] | None = None,
        x_label: str | None = None,
        y_label: str | None = None,
        unit: str | None = None,
        sample_size: int = 0,
    ) -> dict[str, Any]:
        """The one chart-shaped response every series endpoint returns."""
        payload: dict[str, Any] = {
            "board_id": self.board_id,
            "board_name": self.board.get("name"),
            "kind": kind,
            "series": series,
            "categories": categories or [],
            "percentiles": percentiles or {},
            "x_label": x_label,
            "y_label": y_label,
            "unit": unit,
            "sample_size": sample_size,
            "low_confidence": sample_size < LOW_CONFIDENCE_SAMPLE,
            "meta": {**(meta or {}), "filters": self.filters()},
            "generated_at": _iso(self.now),
        }
        return payload


def _titled(key: str, table: Mapping[str, str]) -> str:
    """The translated label of a known key, else the key in title case."""
    label = table.get(key)
    return _(label) if label else key.replace("_", " ").title()


def _percentile_label(name: str, value: float) -> str:
    """``85th percentile — 6.2d`` for a ``p85`` reference line."""
    return _("{p}th percentile — {value}d", p=name[1:], value=num(value, 1))


def _series(
    key: str,
    label: str,
    color_role: str,
    points: list[dict[str, Any]],
    **meta: Any,
) -> dict[str, Any]:
    """One renderable series. ``color_role`` is a design-token role, not a hex."""
    entry: dict[str, Any] = {
        "key": key,
        "label": label,
        "color_role": color_role,
        "points": points,
    }
    if meta:
        entry.update(meta)
    return entry


def _metric(
    value: float | int | None,
    unit: str,
    *,
    label: str,
    description: str,
    sample_size: int = 0,
    previous: float | int | None = None,
    higher_is_better: bool | None = True,
    digits: int = 2,
) -> dict[str, Any]:
    """The uniform KPI envelope of SPEC §7.1.

    ``trend_pct`` is the relative change against the previous window of equal
    length; ``higher_is_better`` lets the UI colour that change without
    hard-coding a list of metric names.
    """
    rounded = _r(value, digits)
    previous_rounded = _r(previous, digits)
    trend: float | None = None
    if rounded is not None and previous_rounded not in (None, 0):
        trend = (rounded - previous_rounded) / abs(previous_rounded) * 100.0
    return {
        "value": rounded,
        "unit": unit,
        "trend_pct": _r(trend, 1),
        "sample_size": int(sample_size),
        "previous_value": previous_rounded,
        "low_confidence": int(sample_size) < LOW_CONFIDENCE_SAMPLE,
        "label": label,
        "description": description,
        "higher_is_better": higher_is_better,
    }


# ---------------------------------------------------------------------------
# 1. summary
# ---------------------------------------------------------------------------


@dataclass(slots=True)
class _Figures:
    """The Kawa's numbers the summary shows, for one window. Reused for the trend."""

    snapshot: FlowSnapshot
    customer: _ind.LeadTime
    system: _ind.LeadTime
    discovery: _ind.LeadTime
    efficiency: _ind.FlowEfficiency
    #: Deliveries per week of the window.
    weekly: _ind.Throughput
    little: _ind.LittlesLaw
    ages: list[float]
    sle_share: float | None
    punctuality: _ind.Punctuality
    blockers: _ind.Blockers
    rework: _ind.ReworkRate
    wait_seconds: float

    @property
    def delivered(self) -> int:
        return self.little.departures

    def per_week(self, count: int) -> float:
        return count / (self.snapshot.days / 7.0)

    def per_item(self, seconds: float) -> float | None:
        return seconds / DAY / self.delivered if self.delivered else None

    @property
    def failure_share(self) -> float | None:
        failure = sum(1 for f in self.snapshot.delivered if f.item.demand_type == "failure")
        return failure / self.delivered if self.delivered else None


def _figures(ctx: MetricsContext, snapshot: FlowSnapshot) -> _Figures:
    """Every raw number the summary needs, for the window of ``snapshot``."""
    efficiency = _ind.flow_efficiency(snapshot, stages=ctx.flow_column_ids)
    sle_days = ctx.board.get("sle_days")
    return _Figures(
        snapshot=snapshot,
        customer=_ind.lead_time(snapshot, basis="customer"),
        system=_ind.lead_time(snapshot, basis="system"),
        discovery=_ind.lead_time(snapshot, basis="discovery"),
        efficiency=efficiency,
        weekly=_ind.throughput(snapshot, "week", end=snapshot.to),
        little=_ind.littles_law(snapshot, max_points=MAX_SERIES_POINTS),
        ages=[flow.age_days(snapshot.as_of) for flow in snapshot.in_progress()],
        # No SLE, no attainment: the card shows "—", not 0% (KAWA-106).
        sle_share=(
            _ind.sle(snapshot, float(sle_days), basis="customer").share if sle_days else None
        ),
        punctuality=_ind.punctuality(snapshot, ctx.fixed_dates()),
        blockers=_ind.blockers(snapshot),
        rework=_ind.rework(snapshot, ctx.returns),
        wait_seconds=_seconds_in(ctx, efficiency, QUEUE),
    )


def _seconds_in(ctx: MetricsContext, efficiency: _ind.FlowEfficiency, kind: str) -> float:
    """The time in the columns of ``kind``: the envelope is a queue to the Kawa, not here."""
    return sum(
        load.seconds
        for load in efficiency.by_stage
        if ctx.columns_by_id[load.stage_id].get("kind") == kind
    )


def summary(ctx: MetricsContext) -> dict[str, Any]:
    """The headline KPI set of SPEC §7.1, each with its trend and sample size."""
    current = _figures(ctx, ctx.snapshot)
    previous = _figures(ctx, ctx.previous)

    delivered_n = current.delivered
    percentiles = percentile_set(current.customer.values)
    system_percentiles = percentile_set(current.system.values)
    wip, previous_wip = len(current.ages), len(previous.ages)

    metrics: dict[str, dict[str, Any]] = {
        "customer_lead_time": _metric(
            current.customer.mean,
            "days",
            label=_("Customer lead time"),
            description=(
                _(
                    "Mean elapsed time from the moment demand entered the flow to delivery "
                    "(sealed-envelope time counted)."
                )
                if ctx.include_envelope
                else _("Mean elapsed time from the moment demand entered the flow to delivery.")
            ),
            sample_size=len(current.customer.items),
            previous=previous.customer.mean,
            higher_is_better=False,
        ),
        "customer_lead_time_p85": _metric(
            percentiles.get("p85"),
            "days",
            label=_("Lead time (85th pct)"),
            description=_("85% of delivered work finished within this many days."),
            sample_size=len(current.customer.items),
            previous=percentile_set(previous.customer.values).get("p85"),
            higher_is_better=False,
        ),
        "system_lead_time": _metric(
            current.system.mean,
            "days",
            label=_("System lead time"),
            description=_("Mean cycle time from the commitment point to delivery."),
            sample_size=len(current.system.items),
            previous=previous.system.mean,
            higher_is_better=False,
        ),
        "discovery_lead_time": _metric(
            current.discovery.mean,
            "days",
            label=_("Discovery lead time"),
            description=_("Mean time demand spends upstream before the team commits to it."),
            sample_size=len(current.discovery.items),
            previous=previous.discovery.mean,
            higher_is_better=False,
        ),
        "touch_time": _metric(
            current.per_item(current.efficiency.touch),
            "days",
            label=_("Touch time"),
            description=_("Mean time per delivered item spent in activity columns."),
            sample_size=delivered_n,
            previous=previous.per_item(previous.efficiency.touch),
            higher_is_better=None,
        ),
        "wait_time": _metric(
            current.per_item(current.wait_seconds),
            "days",
            label=_("Wait time"),
            description=_("Mean time per delivered item spent parked in queue columns."),
            sample_size=delivered_n,
            previous=previous.per_item(previous.wait_seconds),
            higher_is_better=False,
        ),
        "flow_efficiency": _metric(
            _pc(current.efficiency.share),
            "percent",
            label=_("Flow efficiency"),
            description=_("Touch time as a share of total lead time. Most teams start near 15%."),
            sample_size=delivered_n,
            previous=_pc(previous.efficiency.share),
            higher_is_better=True,
        ),
        "throughput": _metric(
            current.per_week(delivered_n),
            "cards/week",
            label=_("Throughput"),
            description=_("Delivered items per week across the selected window."),
            sample_size=delivered_n,
            previous=previous.per_week(previous.delivered),
            higher_is_better=True,
        ),
        "delivered": _metric(
            delivered_n,
            "count",
            label=_("Delivered"),
            description=_("Items that reached the delivery point inside the window."),
            sample_size=delivered_n,
            previous=previous.delivered,
            higher_is_better=True,
            digits=0,
        ),
        "arrival_rate": _metric(
            current.per_week(current.little.arrivals),
            "cards/week",
            label=_("Arrival rate"),
            description=_("New demand entering the flow per week. Compare with throughput."),
            sample_size=current.little.arrivals,
            previous=previous.per_week(previous.little.arrivals),
            higher_is_better=None,
        ),
        "net_flow": _metric(
            current.little.net_flow,
            "count",
            label=_("Net flow"),
            description=_(
                "Arrivals minus departures. Sustained positive net flow grows the queue."
            ),
            sample_size=current.little.arrivals + delivered_n,
            previous=previous.little.net_flow,
            higher_is_better=False,
            digits=0,
        ),
        "wip": _metric(
            wip,
            "count",
            label=_("Work in progress"),
            description=_("Committed items not yet delivered, as of the end of the window."),
            sample_size=wip,
            previous=previous_wip,
            higher_is_better=False,
            digits=0,
        ),
        "avg_wip": _metric(
            current.little.avg_wip,
            "count",
            label=_("Average WIP"),
            description=_("Mean daily work in progress across the window."),
            sample_size=wip,
            previous=previous.little.avg_wip,
            higher_is_better=False,
        ),
        "average_age": _metric(
            _mean(current.ages),
            "days",
            label=_("Average age"),
            description=_("Mean age of items currently in flight, measured from commitment."),
            sample_size=wip,
            previous=_mean(previous.ages),
            higher_is_better=False,
        ),
        "oldest_age": _metric(
            max(current.ages, default=None),
            "days",
            label=_("Oldest item"),
            description=_("Age of the longest-running item in flight. The first thing to unblock."),
            sample_size=wip,
            previous=max(previous.ages, default=None),
            higher_is_better=False,
        ),
        "sle_attainment": _metric(
            _pc(current.sle_share),
            "percent",
            label=_("SLE attainment"),
            description=(
                _(
                    "Share of delivered work inside the {days}-day service level expectation "
                    "(target {percentile}%).",
                    days=num(ctx.board.get("sle_days")),
                    percentile=num(ctx.board.get("sle_percentile")),
                )
                if ctx.board.get("sle_days")
                else _("No service level expectation is set on this board.")
            ),
            sample_size=len(current.customer.items),
            previous=_pc(previous.sle_share),
            higher_is_better=True,
        ),
        "due_date_performance": _metric(
            _pc(current.punctuality.share),
            "percent",
            label=_("Due-date performance"),
            description=_("Fixed-date items delivered on or before their due date."),
            sample_size=current.punctuality.of,
            previous=_pc(previous.punctuality.share),
            higher_is_better=True,
        ),
        "failure_demand": _metric(
            _pc(current.failure_share),
            "percent",
            label=_("Failure demand"),
            description=_("Delivered items that existed only because something else failed."),
            sample_size=delivered_n,
            previous=_pc(previous.failure_share),
            higher_is_better=False,
        ),
        "blocked_time": _metric(
            _pc(current.blockers.lead_time_share),
            "percent",
            label=_("Lead time blocked"),
            description=_("Share of delivered items' lead time spent explicitly blocked."),
            sample_size=delivered_n,
            previous=_pc(previous.blockers.lead_time_share),
            higher_is_better=False,
        ),
        "blocked_cards": _metric(
            len(current.blockers.items),
            "count",
            label=_("Cards blocked"),
            description=_("Distinct cards that were blocked at some point in the window."),
            sample_size=len(current.blockers.items),
            previous=len(previous.blockers.items),
            higher_is_better=False,
            digits=0,
        ),
        "throughput_variability": _metric(
            current.weekly.cov,
            "ratio",
            label=_("Throughput variability"),
            description=_(
                "Coefficient of variation of weekly throughput. Below 0.5 the flow is "
                "predictable enough to forecast without heroics."
            ),
            sample_size=len(current.weekly.points),
            previous=previous.weekly.cov,
            higher_is_better=False,
        ),
        "rework_rate": _metric(
            _pc(current.rework.rate),
            "percent",
            label=_("Rework rate"),
            description=_(
                "Delivered items that were sent back at least once (a recorded rework) before "
                "delivery."
            ),
            sample_size=delivered_n,
            previous=_pc(previous.rework.rate),
            higher_is_better=False,
        ),
        "littles_law_coherence": _metric(
            current.little.coherence,
            "ratio",
            label=_("Little's Law coherence"),
            description=_(
                "Observed average WIP divided by throughput × cycle time. A value near "
                "1.0 means the system is stable and the metrics can be trusted."
            ),
            sample_size=delivered_n,
            previous=None,
            higher_is_better=None,
        ),
    }

    return {
        "board_id": ctx.board_id,
        "board_name": ctx.board.get("name"),
        "from": _iso(ctx.window_start),
        "to": _iso(ctx.window_end),
        "metrics": metrics,
        "percentiles": percentiles,
        "system_percentiles": system_percentiles,
        "filters": ctx.filters(),
        "sample_size": delivered_n,
        "low_confidence": delivered_n < LOW_CONFIDENCE_SAMPLE,
        "generated_at": _iso(ctx.now),
    }


#: The rework categories the Paulo chose (DV6, 06/12/2026), labelled in the caller's language.
REWORK_LABELS: dict[str, str] = {
    "defect": N_("Defect"),
    "acceptance_not_met": N_("Acceptance criteria not met"),
    "requirement_changed": N_("Requirement changed or missing"),
    "technical_impediment": N_("Technical impediment"),
    "other": N_("Other"),
}


def rework(ctx: MetricsContext) -> dict[str, Any]:
    """The rework rate (DV6, NGK-132): delivered items sent back at least once, and the
    reworks of the window by the column they left and by category.

    A rework never rewinds the clocks: lead time and age keep counting from the first
    commitment, time per column adds up the passes and the CFD follows the furthest stage
    reached (``flow/intervals.py``). This only counts the moves back.
    """
    figures = _ind.rework(ctx.snapshot, ctx.returns)
    by_card: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for row in ctx.rework_rows:
        at = parse_iso(row.get("moved_at"))
        if at is not None and ctx.window_start <= at <= ctx.as_of:
            by_card[str(row["card_id"])].append(row)

    def column_name(column_id: str) -> str:
        return str((ctx.columns_by_id.get(column_id) or {}).get("name") or "—")

    order = {c["id"]: i for i, c in enumerate(ctx.all_columns)}
    cards = []
    for card_id, rows in by_card.items():
        record = ctx.records_by_id.get(card_id)
        if record is None:
            continue
        last = rows[-1]
        cards.append(
            {
                "card_id": card_id,
                "card_key": record.card.get("key"),
                "card_title": record.card.get("title"),
                "count": len(rows),
                "last_at": last.get("moved_at"),
                "last_from": column_name(str(last.get("from_column_id"))),
                "last_to": column_name(str(last.get("to_column_id"))),
                "last_category": last.get("rework_category"),
                "last_reason": last.get("rework_reason"),
            }
        )
    cards.sort(key=lambda c: (-int(c["count"]), str(c["last_at"] or "")))
    return {
        "board_id": ctx.board_id,
        "board_name": ctx.board.get("name"),
        "allow_rework": bool(ctx.board.get("allow_rework")),
        "delivered": figures.delivered,
        "delivered_with_rework": figures.reworked,
        "rate_pct": _pc(figures.rate),
        "previous_rate_pct": _pc(_ind.rework(ctx.previous, ctx.returns).rate),
        "reworks": len(figures.returns),
        "by_origin": sorted(
            (
                {"column_id": cid, "column": column_name(cid), "count": n}
                for cid, n in figures.by_stage.items()
            ),
            key=lambda item: order.get(item["column_id"], 999),
        ),
        "by_category": [
            {
                "category": key,
                "label": _(REWORK_LABELS.get(key, key)),
                "count": figures.by_reason[key],
            }
            for key in REWORK_LABELS
            if figures.by_reason.get(key)
        ],
        "cards": cards,
        "sample_size": figures.delivered,
        "low_confidence": figures.low_sample,
        "filters": ctx.filters(),
        "generated_at": _iso(ctx.now),
    }


# ---------------------------------------------------------------------------
# 2. cumulative flow diagram
# ---------------------------------------------------------------------------


def cfd(ctx: MetricsContext, interval: str = "auto") -> dict[str, Any]:
    """Cumulative flow: one series per column, ordered upstream → downstream.

    Each point carries two numbers:

    ``cumulative``
        how many cards had reached this column *or any column downstream of it*
        by that instant — the classic CFD curve, monotone non-decreasing.
    ``y``
        the band thickness, ``cumulative[i] − cumulative[i+1]``: the number of
        cards sitting in that column. Stack these from the most downstream
        column upward and you reproduce the cumulative curves exactly.

    Rendering (``meta.render``): draw one filled area per series from zero up to
    ``cumulative``, painting the series in array order. Each area covers the
    previous one, so the visible band for a column is precisely its ``y``.
    """
    columns = ctx.flow_columns
    if not columns:
        return ctx.envelope(
            "cfd",
            [],
            meta={"render": "areas", "reason": "no_columns"},
            x_label=_("Date"),
            y_label=_("Cards"),
            unit="count",
        )

    span_days = (ctx.window_end - ctx.window_start).total_seconds() / DAY
    if interval not in {"day", "week"}:
        interval = "day" if span_days <= 180 else "week"

    diagram = _ind.cfd(
        ctx.snapshot,
        interval,  # type: ignore[arg-type]
        stages=ctx.flow_column_ids,
        max_points=MAX_SERIES_POINTS,
    )
    series: list[dict[str, Any]] = []
    last = len(columns) - 1
    for index, column in enumerate(columns):
        points = [
            {
                "x": _day_key(point.start, ctx.calendar),
                "y": point.standing[index],
                "cumulative": point.reached[index],
                "t": _iso(point.start),
            }
            for point in diagram.points
        ]
        series.append(
            _series(
                str(column["id"]),
                str(column["name"]),
                _COLUMN_KIND_ROLE.get(str(column.get("kind")), "neutral"),
                points,
                column_kind=column.get("kind"),
                segment=column.get("segment"),
                position=column.get("position"),
                ramp=round(index / last, 4) if last else 0.0,
                is_commitment_point=bool(column.get("is_commitment_point")),
                is_delivery_point=bool(column.get("is_delivery_point")),
            )
        )

    # Derived reads: the vertical gap is WIP, the horizontal gap is lead time.
    derived = [
        {
            "x": _day_key(point.start, ctx.calendar),
            "t": _iso(point.start),
            "wip": point.wip,
            "approx_lead_time_days": _r(point.lead_time_days, 2),
            "arrived": point.reached[0],
            "delivered": 0 if diagram.delivery is None else point.reached[diagram.delivery],
        }
        for point in diagram.points
    ]

    wip_values = [point["wip"] for point in derived if point["wip"] is not None]
    lead_values = [
        point["approx_lead_time_days"]
        for point in derived
        if point["approx_lead_time_days"] is not None
    ]

    return ctx.envelope(
        "cfd",
        series,
        categories=[
            {
                "id": column["id"],
                "name": column["name"],
                "kind": column.get("kind"),
                "segment": column.get("segment"),
            }
            for column in columns
        ],
        meta={
            "interval": interval,
            "render": (
                "Draw one filled area per series from y=0 to point.cumulative in array "
                "order (upstream first); each area covers the previous, so the visible "
                "band equals point.y — the number of cards in that column."
            ),
            "stack_from": list(reversed(ctx.flow_column_ids)),
            "commitment_column_id": ctx.commitment_column["id"] if ctx.commitment_column else None,
            "delivery_column_id": ctx.delivery_column["id"] if ctx.delivery_column else None,
            "derived": derived,
            "approx_wip_avg": _r(_mean(wip_values), 2),
            "approx_lead_time_avg_days": _r(_mean(lead_values), 2),
            "total_cards": len(ctx.records),
        },
        x_label=_("Date"),
        y_label=_("Cards"),
        unit="count",
        sample_size=len(ctx.records),
    )


# ---------------------------------------------------------------------------
# 3. lead-time scatter
# ---------------------------------------------------------------------------


_SCATTER_METRICS = {
    "customer": ("customer_days", N_("Customer lead time")),
    "system": ("system_days", N_("System lead time")),
    "discovery": ("discovery_days", N_("Discovery lead time")),
}


def scatter(ctx: MetricsContext, metric: str = "customer") -> dict[str, Any]:
    """One dot per delivered card plus the percentile and SLE reference lines."""
    metric = metric if metric in _SCATTER_METRICS else "customer"
    attribute, label = _SCATTER_METRICS[metric]
    label = _(label)

    figures = _ind.lead_time(ctx.snapshot, basis=metric)  # type: ignore[arg-type]
    values = figures.values
    points: list[dict[str, Any]] = []
    for item in figures.items:
        record = ctx.records_by_id[item.item_id]
        project = ctx.projects.get(str(record.card.get("project_id") or ""))
        points.append(
            {
                "x": _iso(record.delivered_at),
                "y": _r(getattr(record.lead, attribute), 3),
                "date": _day_key(record.delivered_at, ctx.calendar)
                if record.delivered_at
                else None,
                "card_id": record.id,
                "key": record.card.get("key"),
                "title": record.card.get("title"),
                "service_class": record.card.get("service_class"),
                "demand_type": record.card.get("demand_type"),
                "value_area": record.card.get("value_area"),
                "size": record.card.get("size"),
                "project_id": record.card.get("project_id"),
                "project": project.get("name") if project else None,
                "project_key": project.get("key") if project else None,
                "color_role": _SERVICE_CLASS_ROLE.get(
                    str(record.card.get("service_class")), "accent"
                ),
                "customer_days": record.lead.customer_days,
                "system_days": record.lead.system_days,
                "discovery_days": record.lead.discovery_days,
                "flow_efficiency": _r(record.split.flow_efficiency, 1),
                "blocked": bool(record.card.get("is_blocked")),
            }
        )

    percentiles = percentile_set(values)
    series = [_series("delivered", label, "accent", points, mark="dot", metric=metric)]

    # Percentile lines span the window so the chart can draw them as flat rules.
    x_from = _iso(ctx.window_start)
    x_to = _iso(min(ctx.window_end, ctx.now))
    role_for = {"p50": "info", "p70": "success", "p85": "warning", "p95": "danger"}
    for name, value in percentiles.items():
        series.append(
            _series(
                name,
                _percentile_label(name, value),
                role_for.get(name, "muted"),
                [{"x": x_from, "y": value}, {"x": x_to, "y": value}],
                mark="rule",
                dashed=name not in {"p85"},
            )
        )
    sle_days = ctx.board.get("sle_days")
    if sle_days:
        series.append(
            _series(
                "sle",
                _(
                    "SLE — {percentile}% in {days}d",
                    percentile=num(ctx.board.get("sle_percentile") or 85),
                    days=num(sle_days),
                ),
                "info",
                [{"x": x_from, "y": float(sle_days)}, {"x": x_to, "y": float(sle_days)}],
                mark="rule",
                dashed=True,
            )
        )

    return ctx.envelope(
        "scatter",
        series,
        percentiles=percentiles,
        meta={
            "metric": metric,
            "metric_label": label,
            "mean_days": _r(figures.mean, 2),
            "max_days": _r(max(values), 2) if values else None,
            "min_days": _r(min(values), 2) if values else None,
            "sle_days": sle_days,
            "sle_percentile": ctx.board.get("sle_percentile"),
            "sle_attainment_pct": _attainment(values, sle_days),
            "available_metrics": list(_SCATTER_METRICS),
        },
        x_label=_("Delivered"),
        y_label=_("{metric} (days)", metric=label),
        unit="days",
        sample_size=len(values),
    )


def _attainment(values: Sequence[float], sle_days: Any) -> float | None:
    """The % of ``values`` inside the SLE; ``None`` when the board has none (KAWA-106)."""
    return _r(_pc(_stats.share_within(values, float(sle_days))), 1) if sle_days else None


# ---------------------------------------------------------------------------
# 4. throughput
# ---------------------------------------------------------------------------


def throughput(ctx: MetricsContext, period: str = "week", rolling: int = 4) -> dict[str, Any]:
    """Delivered counts per period with a rolling average and a CoV of variability."""
    period = period if period in {"day", "week", "month"} else "week"
    rolling = max(1, min(int(rolling or 4), 26))

    figures = _ind.throughput(ctx.snapshot, period, rolling=rolling)  # type: ignore[arg-type]
    counts = figures.counts
    points = [
        {
            "x": _day_key(point.start, ctx.calendar),
            "y": point.count,
            "t": _iso(point.start),
            "period_end": _iso(point.end - timedelta(seconds=1)),
            "by_service_class": dict(point.by_class),
        }
        for point in figures.points
    ]
    rolling_points = [
        {
            "x": _day_key(point.start, ctx.calendar),
            "y": _r(point.rolling, 2),
            "t": _iso(point.start),
        }
        for point in figures.points
    ]
    variability = figures.cov
    return ctx.envelope(
        "throughput",
        [
            _series("throughput", _(_DELIVERED_PER[period]), "accent", points, mark="bar"),
            _series(
                "rolling",
                _(_ROLLING_AVERAGE[period], n=rolling),
                "info",
                rolling_points,
                mark="line",
            ),
        ],
        percentiles=percentile_set(counts),
        categories=[point["x"] for point in points],
        meta={
            "period": period,
            "rolling_window": rolling,
            "total": figures.total,
            "periods": len(counts),
            "mean": _r(_mean(counts), 2),
            "median": _r(percentile(counts, 50), 2),
            "stdev": _r(_stdev(counts), 3),
            "cov": _r(variability, 3),
            "variability_label": _variability_label(variability),
            "max": max(counts) if counts else 0,
            "min": min(counts) if counts else 0,
            "zero_periods": sum(1 for value in counts if value == 0),
        },
        x_label=_(_PERIOD_TITLE[period]),
        y_label=_("Delivered"),
        unit="count",
        sample_size=figures.total,
    )


def _variability_label(cov: float | None) -> str:
    """Plain words for a coefficient of variation, the way a coach would say it."""
    if cov is None:
        return _("Not enough periods to judge variability.")
    if cov < 0.35:
        return _("Highly predictable — forecasts from this history will be tight.")
    if cov < 0.75:
        return _("Normal variability — probabilistic forecasting works well here.")
    if cov < 1.2:
        return _("Lumpy delivery — expect wide forecast ranges until batch sizes drop.")
    return _("Erratic — investigate batching, blockers and unplanned work before forecasting.")


# ---------------------------------------------------------------------------
# 5. aging work in progress
# ---------------------------------------------------------------------------


def aging(ctx: MetricsContext) -> dict[str, Any]:
    """Every in-flight card plotted against the percentile bands it has crossed."""
    figures = _ind.aging(ctx.snapshot)
    system_bands = {key: round(value, 4) for key, value in figures.system.items()}
    customer_bands = {key: round(value, 4) for key, value in figures.customer.items()}

    moment = ctx.as_of
    columns = {column["id"]: column for column in ctx.flow_columns}
    points: list[dict[str, Any]] = []
    for item in figures.items:
        record = ctx.records_by_id[item.item_id]
        if record.card.get("envelope_state") == "sealed" and not ctx.include_envelope:
            continue
        column_id = item.stage_id or str(record.card.get("column_id"))
        column = columns.get(column_id)
        if column is None or column.get("kind") == DONE:
            continue
        project = ctx.projects.get(str(record.card.get("project_id") or ""))
        points.append(
            {
                "x": column_id,
                "y": _r(item.age_days, 2),
                "column_id": column_id,
                "column_name": column.get("name"),
                "column_kind": column.get("kind"),
                "segment": column.get("segment"),
                "position": column.get("position"),
                "card_id": record.id,
                "key": record.card.get("key"),
                "title": record.card.get("title"),
                "service_class": record.card.get("service_class"),
                "color_role": _SERVICE_CLASS_ROLE.get(
                    str(record.card.get("service_class")), "accent"
                ),
                "project_id": record.card.get("project_id"),
                "project": project.get("name") if project else None,
                "project_key": project.get("key") if project else None,
                "assignee_id": record.card.get("assignee_id"),
                "is_blocked": bool(record.card.get("is_blocked")),
                "days_in_flight": _r(item.age_days, 2),
                "days_in_column": _r(item.days_in_stage, 2),
                "committed": item.committed,
                "band": item.band,
                "band_scale": "system" if item.committed else "customer",
                "over_sle": (
                    bool(ctx.board.get("sle_days")) and item.age_days > float(ctx.board["sle_days"])
                ),
            }
        )

    points.sort(key=lambda point: (point["position"] or 0, -(point["y"] or 0)))
    band_series = _band_series(system_bands, ctx)
    ages = [point["y"] for point in points if point["y"] is not None]

    return ctx.envelope(
        "aging",
        [_series("cards", _("In-flight cards"), "accent", points, mark="dot"), *band_series],
        percentiles=system_bands,
        categories=[
            {
                "id": column["id"],
                "name": column["name"],
                "kind": column.get("kind"),
                "segment": column.get("segment"),
                "count": sum(1 for point in points if point["column_id"] == column["id"]),
                "wip_max": column.get("wip_max"),
                "wip_min": column.get("wip_min"),
            }
            for column in ctx.flow_columns
            if column.get("kind") != DONE
        ],
        meta={
            "bands": system_bands,
            "customer_bands": customer_bands,
            "band_basis": _("system lead time of items delivered in this window"),
            "sle_days": ctx.board.get("sle_days"),
            "sle_percentile": ctx.board.get("sle_percentile"),
            "as_of": _iso(moment),
            "wip": len([point for point in points if point["committed"]]),
            "mean_age_days": _r(_mean(ages), 2),
            "median_age_days": _r(percentile(ages, 50), 2),
            "oldest": max(points, key=lambda point: point["y"] or 0) if points else None,
            "over_p85": sum(1 for point in points if point["band"] in {"p85", "p95"}),
            "blocked": sum(1 for point in points if point["is_blocked"]),
        },
        x_label=_("Column"),
        y_label=_("Age (days)"),
        unit="days",
        sample_size=len(points),
    )


def _band_series(bands: Mapping[str, float], ctx: MetricsContext) -> list[dict[str, Any]]:
    role_for = {"p50": "info", "p70": "success", "p85": "warning", "p95": "danger"}
    out: list[dict[str, Any]] = []
    for name in ("p50", "p70", "p85", "p95"):
        value = bands.get(name)
        if value is None:
            continue
        out.append(
            _series(
                name,
                _percentile_label(name, value),
                role_for[name],
                [
                    {"x": column["id"], "y": value}
                    for column in ctx.flow_columns
                    if column.get("kind") != DONE
                ],
                mark="band",
            )
        )
    return out


# ---------------------------------------------------------------------------
# 6. flow efficiency
# ---------------------------------------------------------------------------


def flow_efficiency(ctx: MetricsContext) -> dict[str, Any]:
    """Touch/wait split: aggregate, per card, and per column.

    The per-column breakdown is the actionable half. An aggregate of 18% tells a
    team it has a problem; ``Build Done: 41% of all wait time`` tells it where.
    """
    delivered = ctx.delivered_between()
    figures = _ind.flow_efficiency(ctx.snapshot, stages=ctx.flow_column_ids)
    touch_total = figures.touch
    wait_total = _seconds_in(ctx, figures, QUEUE)
    envelope_total = _seconds_in(ctx, figures, ENVELOPE)
    grand_total = figures.total

    per_card: list[dict[str, Any]] = []
    for record in sorted(delivered, key=lambda r: r.delivered_at or ctx.now):
        split = record.split
        per_card.append(
            {
                "card_id": record.id,
                "key": record.card.get("key"),
                "title": record.card.get("title"),
                "service_class": record.card.get("service_class"),
                "delivered_at": _iso(record.delivered_at),
                "touch_days": _r(split.touch_seconds / DAY, 3),
                "wait_days": _r(split.wait_seconds / DAY, 3),
                "envelope_days": _r(split.envelope_seconds / DAY, 3),
                "lead_time_days": record.lead.customer_days,
                "flow_efficiency": _r(split.flow_efficiency, 2),
            }
        )

    # -- per column ---------------------------------------------------------
    ordered: list[dict[str, Any]] = []
    for load in figures.by_stage:
        column = ctx.columns_by_id[load.stage_id]
        ordered.append(
            {
                "column_id": load.stage_id,
                "column_name": str(column.get("name") or ""),
                "kind": str(column.get("kind") or QUEUE),
                "segment": str(column.get("segment") or "downstream"),
                "position": int(column.get("position") or 0),
                "seconds": load.seconds,
                "visits": load.visits,
                "cards": load.items,
            }
        )
    waiting = {e["column_id"]: e for e in ordered if e["kind"] in {QUEUE, ENVELOPE}}
    pareto = [
        {
            "column_id": row.key,
            "column_name": waiting[str(row.key)]["column_name"],
            "kind": waiting[str(row.key)]["kind"],
            "days": _r(row.value / DAY, 2),
            "share_pct": _r(_pc(row.share), 1),
            "cumulative_pct": _r(_pc(row.cumulative), 1),
        }
        for row in _stats.shares({key: entry["seconds"] for key, entry in waiting.items()})
    ]

    column_points: list[dict[str, Any]] = []
    for entry in ordered:
        column_points.append(
            {
                "x": entry["column_name"],
                "y": _r(entry["seconds"] / DAY / max(1, entry["cards"]), 3),
                "column_id": entry["column_id"],
                "kind": entry["kind"],
                "segment": entry["segment"],
                "total_days": _r(entry["seconds"] / DAY, 2),
                "cards": entry["cards"],
                "visits": entry["visits"],
                "share_of_lead_time_pct": _r(_pct(entry["seconds"], grand_total), 1),
                "color_role": _COLUMN_KIND_ROLE.get(entry["kind"], "neutral"),
            }
        )

    efficiencies = [
        record.split.flow_efficiency
        for record in delivered
        if record.split.flow_efficiency is not None
    ]

    split_series = [
        _series(
            "touch",
            _("Touch time"),
            "success",
            [
                {
                    "x": "flow",
                    "y": _r(touch_total / DAY, 2),
                    "pct": _r(_pct(touch_total, grand_total), 1),
                }
            ],
            mark="bar",
        ),
        _series(
            "wait",
            _("Wait time"),
            "warning",
            [
                {
                    "x": "flow",
                    "y": _r(wait_total / DAY, 2),
                    "pct": _r(_pct(wait_total, grand_total), 1),
                }
            ],
            mark="bar",
        ),
    ]
    if ctx.include_envelope:
        split_series.append(
            _series(
                "envelope",
                _("Sealed envelope"),
                "muted",
                [
                    {
                        "x": "flow",
                        "y": _r(envelope_total / DAY, 2),
                        "pct": _r(_pct(envelope_total, grand_total), 1),
                    }
                ],
                mark="bar",
            )
        )
    split_series.append(
        _series(
            "by_column",
            _("Average days per card by column"),
            "neutral",
            column_points,
            mark="bar",
            stacked=False,
        )
    )

    return ctx.envelope(
        "flow-efficiency",
        split_series,
        percentiles=percentile_set(efficiencies),
        categories=[entry["column_name"] for entry in ordered],
        meta={
            "flow_efficiency": _r(_pct(touch_total, grand_total), 2),
            "median_card_efficiency": _r(percentile(efficiencies, 50), 2),
            "touch_days": _r(touch_total / DAY, 2),
            "wait_days": _r(wait_total / DAY, 2),
            "envelope_days": _r(envelope_total / DAY, 2),
            "total_days": _r(grand_total / DAY, 2),
            "include_envelope": ctx.include_envelope,
            "by_column": [
                {
                    **entry,
                    "days": _r(entry["seconds"] / DAY, 2),
                    "avg_days_per_card": _r(entry["seconds"] / DAY / max(1, entry["cards"]), 3),
                    "share_of_lead_time_pct": _r(_pct(entry["seconds"], grand_total), 1),
                    "seconds": _r(entry["seconds"], 0),
                }
                for entry in ordered
            ],
            "wait_pareto": pareto,
            "worst_queue": pareto[0] if pareto else None,
            "per_card": per_card,
            "interpretation": _efficiency_label(_pct(touch_total, grand_total)),
        },
        x_label=_("Column"),
        y_label=_("Days"),
        unit="days",
        sample_size=len(delivered),
    )


def _efficiency_label(value: float | None) -> str:
    if value is None:
        return _("No delivered work in this window, so there is no efficiency to report.")
    if value >= 40:
        return _("Excellent — very little of the lead time is spent waiting.")
    if value >= 25:
        return _("Healthy for knowledge work; most teams sit below this.")
    if value >= 15:
        return _("Typical. The lever is queue removal, not working faster.")
    return _("Queue-dominated: over 85% of lead time is waiting. Attack the biggest queue first.")


# ---------------------------------------------------------------------------
# 7. lead-time distribution
# ---------------------------------------------------------------------------


def distribution(
    ctx: MetricsContext, bin_days: float | None = None, metric: str = "customer"
) -> dict[str, Any]:
    """Lead-time histogram with a configurable bin width and percentile markers."""
    metric = metric if metric in _SCATTER_METRICS else "customer"
    _attribute, label = _SCATTER_METRICS[metric]
    label = _(label)
    figures = _ind.lead_time(ctx.snapshot, basis=metric)  # type: ignore[arg-type]
    values = figures.values
    wanted = float(bin_days) if bin_days and float(bin_days) > 0 else None
    percentiles = percentile_set(values)

    bins = _stats.fixed_bins(values, wanted, max_bins=MAX_BINS)
    width = bins[0].width if bins else wanted or _stats.bin_width(values)
    points: list[dict[str, Any]] = []
    running = 0
    for one in bins:
        running += one.count
        points.append(
            {
                "x": _r(one.start, 3),
                "x_end": _r(one.end, 3),
                "y": one.count,
                "label": _("{low}–{high}d", low=num(one.start, "g"), high=num(one.end, "g")),
                "pct": _r(_pct(one.count, len(values)), 1),
                "cumulative_pct": _r(_pct(running, len(values)), 1),
            }
        )

    sle_days = ctx.board.get("sle_days")
    series = [
        _series("count", _("{metric} distribution", metric=label), "accent", points, mark="bar")
    ]
    role_for = {"p50": "info", "p70": "success", "p85": "warning", "p95": "danger"}
    for name, value in percentiles.items():
        series.append(
            _series(
                name,
                _percentile_label(name, value),
                role_for.get(name, "muted"),
                [{"x": value, "y": None}],
                mark="rule",
                orientation="vertical",
            )
        )

    tail_ratio = figures.tail_ratio

    return ctx.envelope(
        "distribution",
        series,
        percentiles=percentiles,
        meta={
            "metric": metric,
            "metric_label": label,
            "bin_days": _r(width, 3),
            "bins": len(points),
            "mean_days": _r(figures.mean, 2),
            "median_days": _r(percentiles.get("p50"), 2),
            "min_days": _r(min(values), 2) if values else None,
            "max_days": _r(max(values), 2) if values else None,
            "stdev_days": _r(figures.stdev, 3),
            "cov": _r(figures.cov, 3),
            "tail_ratio_p95_p50": _r(tail_ratio, 2),
            "sle_days": sle_days,
            "sle_percentile": ctx.board.get("sle_percentile"),
            "sle_attainment_pct": _attainment(values, sle_days),
            "shape": _shape_label(tail_ratio),
        },
        x_label=_("{metric} (days)", metric=label),
        y_label=_("Items"),
        unit="count",
        sample_size=len(values),
    )


def _shape_label(tail_ratio: float | None) -> str:
    if tail_ratio is None:
        return _("Not enough delivered work to describe the shape of the distribution.")
    if tail_ratio < 2:
        return _("Tight distribution — the process behaves consistently across item types.")
    if tail_ratio < 3.5:
        return _(
            "Typical right-skewed Kanban distribution. Forecast with percentiles, not averages."
        )
    return _(
        "Long tail: the slowest 5% take several times the median. Look for blocked or oversized items."
    )


# ---------------------------------------------------------------------------
# 8. blockers
# ---------------------------------------------------------------------------


def blockers(ctx: MetricsContext) -> dict[str, Any]:
    """Blocked time, count, mean duration, Pareto by category, % of lead time."""
    figures = _ind.blockers(ctx.snapshot)
    rows = {str(row["id"]): row for row in ctx.blocker_rows}
    entries: list[dict[str, Any]] = []
    for one in figures.entries:
        row = rows[str(one.block.id)]
        entries.append(
            {
                "id": row["id"],
                "card_id": row["card_id"],
                "card_key": row.get("card_key"),
                "card_title": row.get("card_title"),
                "service_class": row.get("service_class"),
                "category": one.block.reason_kind,
                "reason": row.get("reason"),
                "started_at": row.get("started_at"),
                "ended_at": row.get("ended_at"),
                "is_open": one.block.end is None,
                "days": one.days,
                "total_days": one.total_days,
            }
        )
    durations = [entry["days"] for entry in entries]
    open_now = [entry for entry in entries if entry["is_open"]]

    counts = Counter(entry["category"] for entry in entries)
    pareto = [
        {
            "category": part.key,
            "label": _titled(str(part.key), _BLOCKER_CATEGORY_LABEL),
            "count": counts[part.key],
            "days": _r(part.value, 2),
            "mean_days": _r(part.value / counts[part.key], 2),
            "share_pct": _r(_pc(part.share), 1),
            "cumulative_pct": _r(_pc(part.cumulative), 1),
        }
        for part in figures.by_reason
    ]

    per_card: dict[str, dict[str, Any]] = {}
    for entry in entries:
        bucket = per_card.setdefault(
            entry["card_id"],
            {
                "card_id": entry["card_id"],
                "key": entry["card_key"],
                "title": entry["card_title"],
                "days": 0.0,
                "count": 0,
                "open": False,
            },
        )
        bucket["days"] += entry["days"]
        bucket["count"] += 1
        bucket["open"] = bucket["open"] or entry["is_open"]
    worst = sorted(per_card.values(), key=lambda bucket: bucket["days"], reverse=True)[:10]
    for bucket in worst:
        bucket["days"] = _r(bucket["days"], 2)

    return ctx.envelope(
        "blockers",
        [
            _series(
                "blocked_days",
                _("Blocked days by category"),
                "danger",
                [
                    {
                        "x": bucket["label"],
                        "y": bucket["days"],
                        "count": bucket["count"],
                        "category": bucket["category"],
                    }
                    for bucket in pareto
                ],
                mark="bar",
            ),
            _series(
                "cumulative",
                _("Cumulative share"),
                "muted",
                [{"x": bucket["label"], "y": bucket["cumulative_pct"]} for bucket in pareto],
                mark="line",
                axis="right",
                unit="percent",
            ),
        ],
        categories=[bucket["label"] for bucket in pareto],
        meta={
            "total_blocked_days": _r(figures.days, 2),
            "blocker_count": len(entries),
            "cards_affected": len(figures.items),
            "mean_duration_days": _r(_mean(durations), 2),
            "median_duration_days": _r(percentile(durations, 50), 2),
            "p85_duration_days": _r(percentile(durations, 85), 2),
            "currently_blocked": len(open_now),
            "currently_blocked_days": _r(sum(e["days"] for e in open_now), 2),
            "pct_of_lead_time_blocked": _r(_pc(figures.lead_time_share), 2),
            "pareto": pareto,
            "top_blocked_cards": worst,
            "open_blockers": sorted(
                (
                    {
                        **entry,
                        "days": _r(entry["days"], 2),
                        "total_days": _r(entry["total_days"], 2),
                    }
                    for entry in open_now
                ),
                key=lambda entry: entry["days"] or 0,
                reverse=True,
            ),
        },
        x_label=_("Category"),
        y_label=_("Blocked days"),
        unit="days",
        sample_size=len(entries),
    )


# ---------------------------------------------------------------------------
# 9. demand analysis
# ---------------------------------------------------------------------------


def demand(ctx: MetricsContext) -> dict[str, Any]:
    """Class-of-service mix, failure demand, per-project mix, due-date performance."""
    delivered = ctx.delivered_between()
    arrivals = ctx.arrived_between()

    def mix(records: Sequence[CardRecord], field_name: str) -> list[dict[str, Any]]:
        parts = _stats.shares((str(r.card.get(field_name) or "unknown"), 1) for r in records)
        labels = {**_VALUE_AREA_LABEL, **_DEMAND_TYPE_LABEL, **_SERVICE_CLASS_LABEL}
        return [
            {
                "key": part.key,
                "label": _titled(str(part.key), labels),
                "count": int(part.value),
                "pct": _r(_pc(part.share), 1),
            }
            for part in parts
        ]

    delivered_classes = mix(delivered, "service_class")
    arrival_classes = mix(arrivals, "service_class")
    demand_types = mix(delivered, "demand_type")
    value_areas = mix(delivered, "value_area")

    # Lead time by class of service — how much flow debt expedite is creating.
    by_class: list[dict[str, Any]] = []
    for name in ("expedite", "standard", "fixed_date", "intangible"):
        of_class = ctx.snapshot.only(r.flow for r in delivered if r.card["service_class"] == name)
        values = _ind.lead_time(of_class, basis="customer").values
        if not values:
            continue
        by_class.append(
            {
                "service_class": name,
                "label": _(_SERVICE_CLASS_LABEL[name]),
                "count": len(values),
                "mean_days": _r(_mean(values), 2),
                "p50_days": _r(percentile(values, 50), 2),
                "p85_days": _r(percentile(values, 85), 2),
                "color_role": _SERVICE_CLASS_ROLE[name],
            }
        )

    # Per-project mix.
    by_project: dict[str, list[ItemFlow]] = defaultdict(list)
    for record in ctx.records:
        by_project[str(record.card.get("project_id") or "")].append(record.flow)
    delivered_total = len(delivered)
    per_project: list[dict[str, Any]] = []
    for project_id, flows in by_project.items():
        project = ctx.projects.get(project_id)
        part = ctx.snapshot.only(flows)
        created, done, wip = len(part.arrived), len(part.delivered), len(part.in_progress())
        if not (created or done or wip):
            continue
        values = _ind.lead_time(part, basis="customer").values
        per_project.append(
            {
                "project_id": project_id or None,
                "name": project.get("name") if project else _("Unassigned"),
                "key": project.get("key") if project else None,
                "color": project.get("color") if project else None,
                "status": project.get("status") if project else None,
                "created": created,
                "delivered": done,
                "wip": wip,
                "share_pct": _r(_pct(done, delivered_total), 1),
                "mean_lead_time_days": _r(_mean(values), 2),
                "p85_lead_time_days": _r(percentile(values, 85), 2),
            }
        )
    per_project.sort(key=lambda row: -row["delivered"])

    # Due-date performance for fixed-date work.
    due = _ind.punctuality(ctx.snapshot, ctx.fixed_dates())
    by_demand = {row["key"]: row["pct"] for row in demand_types}
    no_demand = 0.0 if delivered else None

    series = [
        _series(
            "service_class",
            _("Class of service (delivered)"),
            "accent",
            [
                {
                    "x": row["label"],
                    "y": row["count"],
                    "pct": row["pct"],
                    "key": row["key"],
                    "color_role": _SERVICE_CLASS_ROLE.get(row["key"], "neutral"),
                }
                for row in delivered_classes
            ],
            mark="arc",
        ),
        _series(
            "demand_type",
            _("Demand type (delivered)"),
            "info",
            [
                {
                    "x": row["label"],
                    "y": row["count"],
                    "pct": row["pct"],
                    "key": row["key"],
                    "color_role": _DEMAND_TYPE_ROLE.get(row["key"], "neutral"),
                }
                for row in demand_types
            ],
            mark="arc",
        ),
        _series(
            "per_project",
            _("Delivered by project"),
            "neutral",
            [
                {
                    "x": row["key"] or row["name"],
                    "y": row["delivered"],
                    "project_id": row["project_id"],
                    "label": row["name"],
                    "wip": row["wip"],
                    "created": row["created"],
                }
                for row in per_project
            ],
            mark="bar",
        ),
    ]

    return ctx.envelope(
        "demand",
        series,
        meta={
            "delivered_total": delivered_total,
            "arrivals_total": len(arrivals),
            "service_class_mix": delivered_classes,
            "arrival_service_class_mix": arrival_classes,
            "demand_type_mix": demand_types,
            "value_area_mix": value_areas,
            "failure_demand_pct": by_demand.get("failure", no_demand),
            "value_demand_pct": by_demand.get("value", no_demand),
            "maintenance_demand_pct": by_demand.get("maintenance", no_demand),
            "lead_time_by_class": by_class,
            "flow_debt": _flow_debt(by_class),
            "per_project": per_project,
            "due_date_performance": {
                "total": due.of,
                "on_time": due.on_time,
                "late": due.late,
                "pct": _r(_pc(due.share), 1),
                "mean_lateness_days": _r(_mean(due.late_days), 2),
                "worst_lateness_days": _r(max(due.late_days, default=None), 2),
            },
        },
        x_label=_("Class"),
        y_label=_("Items"),
        unit="count",
        sample_size=delivered_total,
    )


def _flow_debt(by_class: Sequence[Mapping[str, Any]]) -> dict[str, Any]:
    """Expedite vs standard lead time — the price the standard class is paying.

    Anderson calls the lead time the ordinary class loses to interruptions *flow
    debt*: expedite work is only free if nothing else slows down, and this ratio
    is the receipt.
    """
    expedite = next((row for row in by_class if row["service_class"] == "expedite"), None)
    standard = next((row for row in by_class if row["service_class"] == "standard"), None)
    if not expedite or not standard or not standard.get("p85_days"):
        return {
            "available": False,
            "ratio": None,
            "note": _("Needs delivered work in both classes."),
        }
    ratio = (expedite.get("p85_days") or 0) / standard["p85_days"]
    return {
        "available": True,
        "expedite_p85_days": expedite.get("p85_days"),
        "standard_p85_days": standard.get("p85_days"),
        "ratio": _r(ratio, 3),
        "expedite_share_pct": None,
        "note": (
            _(
                "Expedite work clears far faster than standard work; the standard class is "
                "absorbing the interruption cost."
            )
            if ratio < 0.6
            else _(
                "Expedite and standard classes finish at comparable speed — the expedite "
                "lane is not distorting the flow."
            )
        ),
    }


# ---------------------------------------------------------------------------
# 10. Little's Law
# ---------------------------------------------------------------------------


def littles_law(ctx: MetricsContext) -> dict[str, Any]:
    """WIP / throughput / lead time coherence — is the system stable enough to trust?

    Little's Law holds for a stable system: ``WIP = throughput × lead time``. When
    the observed average WIP and the product of the other two disagree, the
    system is not in a steady state (arrivals ≠ departures, or items are entering
    and leaving without being recorded) and every forecast built on it is soft.
    """
    law = _ind.littles_law(ctx.snapshot, max_points=MAX_SERIES_POINTS)
    system_values = _ind.lead_time(ctx.snapshot, basis="system").values
    coherence = law.coherence

    series = [
        _series(
            "wip",
            _("Work in progress"),
            "accent",
            [
                {
                    "x": _day_key(sample.at, ctx.calendar),
                    "y": sample.count,
                    "t": _iso(sample.at),
                }
                for sample in law.samples
            ],
            mark="line",
        )
    ]

    return ctx.envelope(
        "littles-law",
        series,
        percentiles=percentile_set(system_values),
        meta={
            "avg_wip": _r(law.avg_wip, 2),
            "wip_now": len(ctx.snapshot.in_progress()),
            "throughput_per_day": _r(law.throughput_per_day, 4),
            "throughput_per_week": _r(law.throughput_per_day * 7, 2),
            "avg_system_lead_time_days": _r(law.lead_time_days, 2),
            "avg_customer_lead_time_days": _r(
                _ind.lead_time(ctx.snapshot, basis="customer").mean, 2
            ),
            "predicted_wip": _r(law.predicted_wip, 2),
            "implied_lead_time_days": _r(law.implied_lead_time_days, 2),
            "coherence_ratio": _r(coherence, 3),
            "arrivals": law.arrivals,
            "departures": law.departures,
            "conservation_gap": law.net_flow,
            "stable": bool(coherence is not None and 0.75 <= coherence <= 1.35),
            "verdict": _littles_law_verdict(coherence, law.net_flow, law.departures),
        },
        x_label=_("Date"),
        y_label=_("WIP"),
        unit="count",
        sample_size=law.departures,
    )


def _littles_law_verdict(coherence: float | None, conservation: int, delivered: int) -> str:
    if delivered == 0:
        return _("Nothing was delivered in this window, so Little's Law cannot be evaluated.")
    if delivered < LOW_CONFIDENCE_SAMPLE:
        return _("Too few deliveries in this window to check Little's Law.")
    if coherence is None:
        return _("Not enough committed work in flight to compare observed and predicted WIP.")
    if 0.75 <= coherence <= 1.35:
        base = _(
            "The system is behaving as a stable queue: observed WIP matches throughput × "
            "cycle time."
        )
    elif coherence > 1.35:
        base = _(
            "Observed WIP is well above throughput × cycle time — work is entering faster "
            "than it leaves, so lead times will keep growing."
        )
    else:
        base = _(
            "Observed WIP is below throughput × cycle time — the window probably closed on a "
            "batch of deliveries, or items are leaving the board without a delivery movement."
        )
    if conservation > max(3, delivered * 0.25):
        return _(
            "{verdict} Arrivals are outpacing departures; the queue is still growing.",
            verdict=base,
        )
    if conservation < -max(3, delivered * 0.25):
        return _(
            "{verdict} Departures outpaced arrivals; the team is draining an existing queue.",
            verdict=base,
        )
    return _("{verdict} Arrivals and departures are balanced.", verdict=base)
