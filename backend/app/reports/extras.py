"""The report templates of wave 4, the extras (NGK-122, 30/11/2026; Reports plan §3.3).

Same contract as :mod:`.modelos`: each template is ``build(s, request) -> Document`` and an
entry in :data:`EXTRAS`; the numbers come from :mod:`backend.app.flow.metrics` wherever the
metrics engine already computes them, so a report says what the Metrics screen says.

=========  ==========================  ======================================================
Code       Template                    Reads
=========  ==========================  ======================================================
REP-08     ``demand_capacity``         demand, arrivals and deliveries per week, the stock
REP-10     ``fixed_dates``             fixed-date cards: due-date performance, due dates ahead
REP-06     ``late_cards``              deliveries above the 85th percentile: columns, blockers
REP-15     ``people_focus``            hours, cards worked and cards at once per person (admins)
REP-07     ``card_list``               the cards that match free filters, chosen columns (live)
REP-12     ``kmm_evolution``           the KMM recalculated at the end of each of 12 months
REP-14     ``homologation_acceptance`` a column's cards: accepted, returned (rework), waiting
=========  ==========================  ======================================================
"""

from __future__ import annotations

from datetime import UTC, date, datetime, time, timedelta
from typing import Any
from zoneinfo import ZoneInfo

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from ..card_types import product_types
from ..deps import get_board_or_404, is_flag_effective
from ..errors import BadRequest, NotFound
from ..flow.intervals import DAY, column_at
from ..flow.kmm import compute_kmm
from ..flow.metrics import (
    _DEMAND_TYPE_LABEL,
    _VALUE_AREA_LABEL,
    REWORK_LABELS,
    CardRecord,
    MetricsContext,
    demand,
    percentile,
)
from ..models import Board, BoardColumn, Card, CardEvent, Project, TimeEntry, as_dict
from ..tenancy import current_product, in_product
from ..texts import N_, _, date_label
from ..upstream import FLAG as UPSTREAM_FLAG
from ..upstream import discard_stats
from .documento import bars, kpi, kpis, note, section, table
from .modelos import (
    ReportRequest,
    Template,
    _board,
    _board_scope,
    _card,
    _class_label,
    _contexts,
    _document,
    _names,
)

__all__ = ["EXTRAS"]


# ---------------------------------------------------------------------------
# shared helpers
# ---------------------------------------------------------------------------


def _local_window(first: date, last: date, zone: ZoneInfo) -> tuple[datetime, datetime]:
    """Local days ``first`` to ``last`` inclusive, as ``(first instant, last instant)`` in UTC."""
    begin = datetime.combine(first, time(0, 0), tzinfo=zone).astimezone(UTC)
    after = datetime.combine(last + timedelta(days=1), time(0, 0), tzinfo=zone).astimezone(UTC)
    return begin, after - timedelta(microseconds=1)


def _weeks(first: date, last: date) -> list[tuple[date, date]]:
    """The Monday-to-Sunday weeks of ``first``..``last``, clipped to it."""
    out: list[tuple[date, date]] = []
    monday = first - timedelta(days=first.weekday())
    while monday <= last:
        out.append((max(monday, first), min(monday + timedelta(days=6), last)))
        monday += timedelta(days=7)
    return out


def _share(part: int, whole: int) -> float | None:
    return round(part / whole * 100, 1) if whole else None


# ---------------------------------------------------------------------------
# REP-08 demand and capacity
# ---------------------------------------------------------------------------


def _stock(ctx: MetricsContext, moment: datetime) -> int:
    """Cards in the flow (arrived and not delivered) at ``moment``."""
    return len(ctx.active_at(min(moment, ctx.now)))


async def demand_capacity(s: AsyncSession, request: ReportRequest) -> dict[str, Any]:
    board = await _board(s, request)
    now, before = await _contexts(s, board, request.period)
    meta, meta_before = demand(now)["meta"], demand(before)["meta"]
    period = request.period
    zone = period.zone

    arrived, delivered = meta["arrivals_total"], meta["delivered_total"]
    arrived_before, delivered_before = meta_before["arrivals_total"], meta_before["delivered_total"]
    stock_start = _stock(now, now.window_start)
    stock_end = _stock(now, now.window_end)
    figures = kpis(
        [
            kpi(
                "arrived",
                _("Arrived"),
                arrived,
                "count",
                previous=arrived_before,
                hint=_("Cards that entered the flow in the period."),
            ),
            kpi(
                "delivered",
                _("Delivered"),
                delivered,
                "count",
                previous=delivered_before,
                higher_is_better=True,
            ),
            kpi(
                "net",
                _("Arrived minus delivered"),
                arrived - delivered,
                "count",
                previous=arrived_before - delivered_before,
                higher_is_better=False,
                hint=_("Above zero the stock grows: more arrives than the team delivers."),
            ),
            kpi(
                "stock",
                _("Stock at the end"),
                stock_end,
                "count",
                previous=_stock(before, before.window_end),
                higher_is_better=False,
                hint=_("Cards in the flow, arrived and not delivered, at the end of the period."),
            ),
            kpi(
                "failure_demand",
                _("Failure demand"),
                meta.get("failure_demand_pct"),
                "percent",
                previous=meta_before.get("failure_demand_pct"),
                higher_is_better=False,
                hint=_(
                    "Share of the deliveries that fixed something delivered before: work "
                    "the customer would rather not have needed."
                ),
            ),
        ]
    )
    if stock_end > stock_start:
        verdict = note(
            _(
                "The stock grew from {start} to {end} cards: more arrived than was delivered.",
                start=stock_start,
                end=stock_end,
            ),
            "warning",
        )
    elif stock_end < stock_start:
        verdict = note(
            _(
                "The stock went down from {start} to {end} cards: the team delivered more "
                "than arrived.",
                start=stock_start,
                end=stock_end,
            )
        )
    else:
        verdict = note(_("The stock stayed at {count} cards.", count=stock_end))

    week_rows = []
    for first, last in _weeks(period.start, period.end):
        start, end = _local_window(first, last, zone)
        came = len(now.arrived_between(start, end))
        went = len(now.delivered_between(start, end))
        week_rows.append(
            {
                "week": _("Week of {day}", day=date_label(first, period.end)),
                "arrived": came,
                "delivered": went,
                "net": came - went,
                "stock": _stock(now, end),
            }
        )

    arrivals = now.arrived_between()
    type_rows = []
    delivered_types = {row["key"]: row for row in meta.get("demand_type_mix", [])}
    for key in ("value", "failure", "maintenance"):
        came = sum(1 for r in arrivals if r.card.get("demand_type") == key)
        went = (delivered_types.get(key) or {}).get("count") or 0
        type_rows.append(
            {
                "type": _(_DEMAND_TYPE_LABEL[key]),
                "arrived": came,
                "delivered": went,
                "share": (delivered_types.get(key) or {}).get("pct"),
            }
        )

    arrived_classes = {row["key"]: row for row in meta.get("arrival_service_class_mix", [])}
    delivered_classes = {row["key"]: row for row in meta.get("service_class_mix", [])}
    class_rows = []
    for key in ("expedite", "standard", "fixed_date", "intangible"):
        came_row, went_row = arrived_classes.get(key) or {}, delivered_classes.get(key) or {}
        if not (came_row or went_row):
            continue
        class_rows.append(
            {
                "service_class": came_row.get("label") or went_row.get("label"),
                "arrived": came_row.get("count") or 0,
                "arrived_share": came_row.get("pct"),
                "delivered": went_row.get("count") or 0,
                "delivered_share": went_row.get("pct"),
            }
        )

    sections = [
        section(
            "balance",
            _("Arrivals against deliveries"),
            [figures, verdict],
            description=_(
                "A card arrives when it enters the flow and leaves when it is delivered; what "
                "arrived and was not delivered is the stock."
            ),
        ),
        section(
            "per_week",
            _("Week by week"),
            [
                table(
                    [
                        ("week", _("Week"), "text"),
                        ("arrived", _("Arrived"), "count"),
                        ("delivered", _("Delivered"), "count"),
                        ("net", _("Arrived minus delivered"), "count"),
                        ("stock", _("Stock at the end of the week"), "count"),
                    ],
                    week_rows,
                )
            ],
        ),
        section(
            "mix",
            _("Demand mix"),
            [
                table(
                    [
                        ("type", _("Demand type"), "text"),
                        ("arrived", _("Arrived"), "count"),
                        ("delivered", _("Delivered"), "count"),
                        ("share", _("Share of the deliveries"), "percent"),
                    ],
                    type_rows,
                    title=_("By demand type"),
                ),
                table(
                    [
                        ("service_class", _("Class of service"), "text"),
                        ("arrived", _("Arrived"), "count"),
                        ("arrived_share", _("Share of the arrivals"), "percent"),
                        ("delivered", _("Delivered"), "count"),
                        ("delivered_share", _("Share of the deliveries"), "percent"),
                    ],
                    class_rows,
                    title=_("By class of service"),
                    empty=_("Nothing arrived or was delivered in this period."),
                ),
            ],
        ),
    ]
    return _document(
        "demand_capacity",
        "REP-08",
        _("Demand and capacity"),
        board.get("name"),
        request,
        _board_scope(board),
        sections,
    )


# ---------------------------------------------------------------------------
# REP-10 fixed dates
# ---------------------------------------------------------------------------

#: How far ahead an open fixed-date card counts as "due soon" (plan §3.3).
DUE_SOON_DAYS = 14


async def _projects(s: AsyncSession) -> dict[str, Project]:
    return {p.id: p for p in await s.scalars(select(Project).where(*in_product(Project)))}


def _client_of(card: dict[str, Any], projects: dict[str, Project]) -> str:
    """The card's client (from its SR Adv case), else its project's, else "No client"."""
    project = projects.get(str(card.get("project_id") or ""))
    return card.get("client_name") or (project.client_name if project else None) or _("No client")


def _project_of(card: dict[str, Any], projects: dict[str, Project]) -> str:
    project = projects.get(str(card.get("project_id") or ""))
    return project.name if project else _("No project")


def _local_day(moment: datetime | None, zone: ZoneInfo) -> str | None:
    return moment.astimezone(zone).date().isoformat() if moment else None


def _blocked_at(ctx: MetricsContext, card_id: str, moment: datetime) -> bool:
    for row in ctx.blocker_rows:
        if str(row["card_id"]) != card_id:
            continue
        started, ended = _instant(row.get("started_at")), _instant(row.get("ended_at"))
        if started and started <= moment and (ended is None or ended > moment):
            return True
    return False


def _instant(value: Any) -> datetime | None:
    if not value:
        return None
    if isinstance(value, datetime):
        return value if value.tzinfo else value.replace(tzinfo=UTC)
    return datetime.fromisoformat(str(value).replace("Z", "+00:00"))


def _due_rows(records: list[CardRecord], key: Any, label: str) -> list[dict[str, Any]]:
    """Delivered fixed-date cards grouped by ``key(card)``: on time, late, lateness."""
    groups: dict[str, list[CardRecord]] = {}
    for record in records:
        groups.setdefault(key(record.card), []).append(record)
    rows = []
    for name, members in sorted(groups.items(), key=lambda kv: (-len(kv[1]), kv[0])):
        late = [r for r in members if _is_late(r)]
        rows.append(
            {
                label: name,
                "delivered": len(members),
                "on_time": len(members) - len(late),
                "late": len(late),
                "pct": _share(len(members) - len(late), len(members)),
                "mean_late_days": (
                    round(sum(_days_late(r) for r in late) / len(late), 2) if late else None
                ),
            }
        )
    return rows


def _is_late(record: CardRecord) -> bool:
    return bool(record.delivered_at and record.due_date and record.delivered_at > record.due_date)


def _days_late(record: CardRecord) -> float:
    """Days after the end of the due day (in the workspace's zone) the card was delivered."""
    assert record.delivered_at is not None and record.due_date is not None
    return max(0.0, (record.delivered_at - record.due_date).total_seconds() / DAY)


async def fixed_dates(s: AsyncSession, request: ReportRequest) -> dict[str, Any]:
    board = await _board(s, request)
    now, before = await _contexts(s, board, request.period)
    performance = demand(now)["meta"]["due_date_performance"]
    performance_before = demand(before)["meta"]["due_date_performance"]
    projects = await _projects(s)
    zone = request.period.zone

    fixed = [r for r in now.delivered_between() if r.card.get("service_class") == "fixed_date"]
    delivered = [r for r in fixed if r.due_date]

    as_of = now.as_of
    today = as_of.astimezone(zone).date()
    open_fixed = [
        r
        for r in now.records
        if r.card.get("service_class") == "fixed_date"
        and r.created_at is not None
        and r.created_at <= as_of
        and (r.delivered_at is None or r.delivered_at > as_of)
    ]
    ahead = []
    for record in open_fixed:
        if not record.card.get("due_date"):
            continue
        due = date.fromisoformat(str(record.card["due_date"])[:10])
        days_left = (due - today).days
        if days_left > DUE_SOON_DAYS:
            continue
        where = column_at(record.intervals, as_of)
        ahead.append(
            {
                "due_date": due.isoformat(),
                "card": _card(record.card.get("key"), record.card.get("title")),
                "column": where.column_name if where else "—",
                "days_left": days_left,
                "situation": _("overdue") if days_left < 0 else _("due soon"),
                "blocked": _("yes") if _blocked_at(now, record.id, as_of) else "",
                "project": _project_of(record.card, projects),
                "client": _client_of(record.card, projects),
            }
        )
    ahead.sort(key=lambda row: (row["due_date"], str(row["card"]["key"])))
    overdue = sum(1 for row in ahead if row["days_left"] < 0)
    without_due = (len(fixed) - len(delivered)) + sum(
        1 for r in open_fixed if not r.card.get("due_date")
    )

    late_rows = [
        {
            "card": _card(r.card.get("key"), r.card.get("title")),
            "due_date": str(r.card.get("due_date"))[:10],
            "delivered": _local_day(r.delivered_at, zone),
            "days_late": round(_days_late(r), 2),
            "project": _project_of(r.card, projects),
            "client": _client_of(r.card, projects),
        }
        for r in sorted(delivered, key=lambda r: -_days_late(r) if _is_late(r) else 0)
        if _is_late(r)
    ]

    group_columns = [
        ("delivered", _("Delivered"), "count"),
        ("on_time", _("On time"), "count"),
        ("late", _("Late"), "count"),
        ("pct", _("On time (%)"), "percent"),
        ("mean_late_days", _("Mean delay"), "days"),
    ]
    figures = kpis(
        [
            kpi(
                "delivered",
                _("Delivered with a fixed date"),
                performance["total"],
                "count",
                previous=performance_before["total"],
            ),
            kpi(
                "on_time",
                _("On time"),
                performance["on_time"],
                "count",
                previous=performance_before["on_time"],
                higher_is_better=True,
            ),
            kpi(
                "late",
                _("Late"),
                performance["late"],
                "count",
                previous=performance_before["late"],
                higher_is_better=False,
            ),
            kpi(
                "on_time_pct",
                _("On time (%)"),
                performance["pct"],
                "percent",
                previous=performance_before["pct"],
                higher_is_better=True,
                low_confidence=0 < performance["total"] < 5,
            ),
            kpi("overdue", _("Overdue now"), overdue, "count", compare=False),
            kpi(
                "due_soon",
                _("Due in the next {days} days", days=DUE_SOON_DAYS),
                len(ahead) - overdue,
                "count",
                compare=False,
            ),
        ]
    )
    overview_blocks = [figures]
    if without_due:
        overview_blocks.append(
            note(
                _(
                    "Fixed-date cards without a due date are left out: {count}.",
                    count=without_due,
                ),
                "warning",
            )
        )
    sections = [
        section(
            "overview",
            _("Overview"),
            overview_blocks,
            description=_(
                "A card is on time when it is delivered by the end of its due day, in the "
                "workspace's time zone."
            ),
        ),
        section(
            "by_client",
            _("By client"),
            [
                table(
                    [("client", _("Client"), "text"), *group_columns],
                    _due_rows(delivered, lambda c: _client_of(c, projects), "client"),
                    empty=_("No fixed-date card was delivered in this period."),
                )
            ],
        ),
        section(
            "by_project",
            _("By project"),
            [
                table(
                    [("project", _("Project"), "text"), *group_columns],
                    _due_rows(delivered, lambda c: _project_of(c, projects), "project"),
                    empty=_("No fixed-date card was delivered in this period."),
                )
            ],
        ),
        section(
            "late",
            _("Delivered late"),
            [
                table(
                    [
                        ("card", _("Card"), "card"),
                        ("due_date", _("Due date"), "date"),
                        ("delivered", _("Delivered on"), "date"),
                        ("days_late", _("Days late"), "days"),
                        ("project", _("Project"), "text"),
                        ("client", _("Client"), "text"),
                    ],
                    late_rows,
                    empty=_("No fixed-date card was delivered late in this period."),
                )
            ],
        ),
        section(
            "ahead",
            _("Due dates at risk"),
            [
                table(
                    [
                        ("due_date", _("Due date"), "date"),
                        ("card", _("Card"), "card"),
                        ("column", _("Column"), "text"),
                        ("days_left", _("Days left"), "count"),
                        ("situation", _("Situation"), "text"),
                        ("blocked", _("Blocked"), "text"),
                        ("project", _("Project"), "text"),
                        ("client", _("Client"), "text"),
                    ],
                    ahead,
                    empty=_(
                        "No open fixed-date card is overdue or due in the next {days} days.",
                        days=DUE_SOON_DAYS,
                    ),
                )
            ],
            description=_(
                "Fixed-date cards still open at the end of the period that are overdue or due "
                "in the next {days} days.",
                days=DUE_SOON_DAYS,
            ),
        ),
    ]
    return _document(
        "fixed_dates",
        "REP-10",
        _("Fixed dates"),
        board.get("name"),
        request,
        _board_scope(board),
        sections,
    )


# ---------------------------------------------------------------------------
# REP-06 late cards
# ---------------------------------------------------------------------------

#: Below this many deliveries the 85th percentile says little; the SLE is used instead.
LATE_MIN_SAMPLE = 5


def _late_cohort(
    ctx: MetricsContext, sle_days: Any
) -> tuple[list[CardRecord], float | None, str, list[CardRecord]]:
    """``(delivered, threshold, basis, late)``: basis is ``p85``, ``sle`` or ``none``."""
    delivered = [r for r in ctx.delivered_between() if r.lead.customer_days is not None]
    leads = [float(r.lead.customer_days or 0) for r in delivered]
    if len(delivered) >= LATE_MIN_SAMPLE:
        threshold, basis = percentile(leads, 85), "p85"
    elif sle_days:
        threshold, basis = float(sle_days), "sle"
    else:
        threshold, basis = None, "none"
    late = (
        [r for r in delivered if float(r.lead.customer_days or 0) > threshold]
        if threshold is not None
        else []
    )
    late.sort(key=lambda r: -float(r.lead.customer_days or 0))
    return delivered, threshold, basis, late


def _blocked_days(ctx: MetricsContext, record: CardRecord) -> tuple[int, float]:
    """How many blockers the card had and for how many days, up to its delivery."""
    stop = record.delivered_at or ctx.as_of
    count, seconds = 0, 0.0
    for row in ctx.blocker_rows:
        if str(row["card_id"]) != record.id:
            continue
        started = _instant(row.get("started_at"))
        if started is None or started > stop:
            continue
        ended = min(_instant(row.get("ended_at")) or stop, stop)
        count += 1
        seconds += max(0.0, (ended - started).total_seconds())
    return count, seconds / DAY


async def late_cards(s: AsyncSession, request: ReportRequest) -> dict[str, Any]:
    board = await _board(s, request)
    now, before = await _contexts(s, board, request.period)
    sle_days = board.get("sle_days")
    delivered, threshold, basis, late = _late_cohort(now, sle_days)
    delivered_before, _threshold, _basis, late_before = _late_cohort(before, sle_days)
    zone = request.period.zone

    if basis == "p85":
        explain = note(
            _(
                "Late here means a lead time above {days} days, the 85th percentile of the "
                "{count} cards delivered in the period.",
                days=round(threshold or 0, 1),
                count=len(delivered),
            )
        )
    elif basis == "sle":
        explain = note(
            _(
                "Only {count} cards were delivered in the period, too few for a percentile: "
                "late here means a lead time above the board's SLE, {days} days.",
                count=len(delivered),
                days=sle_days,
            ),
            "warning",
        )
    else:
        explain = note(
            _(
                "Only {count} cards were delivered in the period, too few for a percentile, and "
                "the board has no SLE: there is no limit to compare with.",
                count=len(delivered),
            ),
            "warning",
        )

    # Time in each column of the flow (the delivery column is where the clock stops).
    flow_columns = [c for c in now.all_columns if c.get("kind") != "done"]
    spent: dict[str, dict[str, float]] = {}
    for record in late:
        per_column: dict[str, float] = {}
        for interval in record.intervals:
            if interval.is_terminal:
                continue
            per_column[interval.column_id] = per_column.get(interval.column_id, 0.0) + (
                interval.seconds / DAY
            )
        spent[record.id] = per_column
    shown = [c for c in flow_columns if any(spent[r.id].get(c["id"]) for r in late)]
    keys = {c["id"]: f"column_{index}" for index, c in enumerate(shown)}

    rows = []
    for record in late:
        count, days = _blocked_days(now, record)
        row: dict[str, Any] = {
            "card": _card(record.card.get("key"), record.card.get("title")),
            "delivered": _local_day(record.delivered_at, zone),
            "lead_time": record.lead.customer_days,
        }
        for column in shown:
            value = spent[record.id].get(column["id"])
            row[keys[column["id"]]] = round(value, 2) if value else None
        row["blocked_days"] = round(days, 2) if count else None
        row["blockers"] = count
        rows.append(row)

    totals = [
        {
            "label": column.get("name"),
            "value": round(sum(spent[r.id].get(column["id"], 0.0) for r in late), 2),
        }
        for column in shown
    ]
    sections = [
        section(
            "overview",
            _("Overview"),
            [
                kpis(
                    [
                        kpi(
                            "delivered",
                            _("Delivered"),
                            len(delivered),
                            "count",
                            previous=len(delivered_before),
                        ),
                        kpi(
                            "threshold",
                            _("Late above"),
                            threshold,
                            "days",
                            compare=False,
                            low_confidence=basis != "p85",
                        ),
                        kpi(
                            "late",
                            _("Late cards"),
                            len(late),
                            "count",
                            previous=len(late_before),
                            higher_is_better=False,
                        ),
                        kpi(
                            "late_share",
                            _("Share late"),
                            _share(len(late), len(delivered)),
                            "percent",
                            previous=_share(len(late_before), len(delivered_before)),
                            higher_is_better=False,
                        ),
                    ]
                ),
                explain,
            ],
            description=_(
                "For the retrospective: where the cards that took longest to deliver spent "
                "their time."
            ),
        ),
        section(
            "cards",
            _("Cards delivered late"),
            [
                table(
                    [
                        ("card", _("Card"), "card"),
                        ("delivered", _("Delivered on"), "date"),
                        ("lead_time", _("Lead time (days)"), "days"),
                        *[(keys[c["id"]], str(c.get("name")), "days") for c in shown],
                        ("blocked_days", _("Blocked days"), "days"),
                        ("blockers", _("Blockers"), "count"),
                    ],
                    rows,
                    empty=_("No card was delivered late in this period."),
                )
            ],
            description=_("Days in each column of the flow, all visits added up."),
        ),
        section(
            "where",
            _("Where the late cards waited"),
            [
                bars(
                    totals,
                    title=_("Days in each column, the late cards together"),
                    unit="days",
                    empty=_("No card was delivered late in this period."),
                )
            ],
        ),
    ]
    return _document(
        "late_cards",
        "REP-06",
        _("Late cards"),
        board.get("name"),
        request,
        _board_scope(board),
        sections,
    )


# ---------------------------------------------------------------------------
# REP-15 people and focus (only whoever manages the workspace, R16)
# ---------------------------------------------------------------------------


async def _assignee_history(
    s: AsyncSession, board_id: str
) -> dict[str, list[tuple[datetime, str | None, str | None]]]:
    """Each card's assignee changes, oldest first: ``(when, before, after)``."""
    history: dict[str, list[tuple[datetime, str | None, str | None]]] = {}
    rows = await s.execute(
        select(CardEvent.card_id, CardEvent.created_at, CardEvent.old_value, CardEvent.new_value)
        .where(CardEvent.board_id == board_id, CardEvent.field == "assignee_id")
        .order_by(CardEvent.created_at, CardEvent.id)
    )
    for card_id, at, old, new in rows.all():
        moment = _instant(at)
        if moment is not None:
            history.setdefault(str(card_id), []).append((moment, old or None, new or None))
    return history


def _assignee_at(
    record: CardRecord,
    history: dict[str, list[tuple[datetime, str | None, str | None]]],
    moment: datetime,
) -> str | None:
    """Who the card was assigned to at ``moment``, from its history of changes."""
    changes = history.get(record.id)
    if not changes:
        return record.card.get("assignee_id") or None
    current: str | None = None
    seen = False
    for at, old, new in changes:
        if at > moment:
            # Before the first change the card had the assignee that change replaced.
            return current if seen else old
        current, seen = new, True
    return current


async def _minutes_by_person(
    s: AsyncSession, board_id: str, first: date, last: date
) -> list[tuple[str | None, str, str, int]]:
    """``(user id, name, card id, minutes)`` logged on the board's cards in the days."""
    rows = await s.execute(
        select(
            TimeEntry.user_id, TimeEntry.user_name, TimeEntry.card_id, func.sum(TimeEntry.minutes)
        )
        .join(Card, Card.id == TimeEntry.card_id)
        .where(
            Card.board_id == board_id,
            TimeEntry.worked_on >= first.isoformat(),
            TimeEntry.worked_on <= last.isoformat(),
            *in_product(TimeEntry),
        )
        .group_by(TimeEntry.user_id, TimeEntry.user_name, TimeEntry.card_id)
    )
    return [(uid, str(name), str(card), int(m or 0)) for uid, name, card, m in rows.all()]


async def people_focus(s: AsyncSession, request: ReportRequest) -> dict[str, Any]:
    board = await _board(s, request)
    now, _before = await _contexts(s, board, request.period)
    period = request.period
    zone = period.zone
    names = await _names(s)
    history = await _assignee_history(s, board["id"])

    # Daily samples at the end of each day of the period (up to now).
    moments: list[datetime] = []
    day = period.start
    while day <= period.end:
        end = _local_window(day, day, zone)[1]
        if end >= now.now:
            moments.append(now.now)
            break
        moments.append(end)
        day += timedelta(days=1)

    counts: dict[str, list[int]] = {}
    worked: dict[str, set[str]] = {}
    for index, moment in enumerate(moments):
        for record in now.records:
            # Every card of the person still in the flow and not delivered, in any column
            # (Paulo, 30/11/2026): the work waiting before the commitment also weighs.
            if not record.started_at(moment):
                continue
            who = _assignee_at(record, history, moment)
            if not who:
                continue
            counts.setdefault(who, [0] * len(moments))[index] += 1
            worked.setdefault(who, set()).add(record.id)
    for record in now.delivered_between():
        assert record.delivered_at is not None
        who = _assignee_at(record, history, record.delivered_at)
        if who:
            worked.setdefault(who, set()).add(record.id)

    minutes: dict[str, int] = {}
    with_hours: dict[str, set[str]] = {}
    for user_id, user_name, card_id, spent in await _minutes_by_person(
        s, board["id"], period.start, period.end
    ):
        key = user_id or f"name:{user_name}"
        names.setdefault(key, user_name)
        minutes[key] = minutes.get(key, 0) + spent
        with_hours.setdefault(key, set()).add(card_id)
    minutes_before = sum(
        m
        for *_rest, m in await _minutes_by_person(
            s, board["id"], period.previous_start, period.previous_end
        )
    )

    people = sorted(set(worked) | set(minutes), key=lambda key: (names.get(key) or "—").casefold())
    rows = []
    for key in people:
        samples = counts.get(key) or [0] * len(moments)
        rows.append(
            {
                "person": names.get(key) or "—",
                "hours": round(minutes.get(key, 0) / 60, 2),
                "cards": len(worked.get(key, set()) | with_hours.get(key, set())),
                "cards_with_hours": len(with_hours.get(key, set())),
                "average": round(sum(samples) / len(samples), 2) if samples else None,
                "maximum": max(samples) if samples else None,
            }
        )
    total_minutes = sum(minutes.values())
    sections = [
        section(
            "overview",
            _("Overview"),
            [
                kpis(
                    [
                        kpi("people", _("People"), len(people), "count", compare=False),
                        kpi(
                            "hours",
                            _("Hours in the period"),
                            total_minutes / 60,
                            "hours",
                            previous=minutes_before / 60,
                        ),
                    ]
                ),
                note(
                    _(
                        "This report is about focus and overload, not productivity: many cards "
                        "at the same time means switching between them and waiting. Read it "
                        "with the team; do not rank people by it."
                    ),
                    "warning",
                ),
            ],
        ),
        section(
            "people",
            _("Per person"),
            [
                table(
                    [
                        ("person", _("Person"), "text"),
                        ("hours", _("Hours"), "hours"),
                        ("cards", _("Cards worked"), "count"),
                        ("cards_with_hours", _("Cards with hours"), "count"),
                        ("average", _("Cards at the same time (average)"), "count"),
                        ("maximum", _("Cards at the same time (maximum)"), "count"),
                    ],
                    rows,
                    empty=_("Nobody was assigned to a card in progress or logged hours."),
                )
            ],
            description=_(
                "In alphabetical order. A card counts for whoever it was assigned to while it "
                "was in the flow and not delivered (in any column, before the commitment point "
                "too), read at the end of each day of the period from the card's history, or for "
                "whoever logged hours on it."
            ),
        ),
    ]
    return _document(
        "people_focus",
        "REP-15",
        _("People and focus"),
        board.get("name"),
        request,
        _board_scope(board),
        sections,
    )


# ---------------------------------------------------------------------------
# REP-07 the free card list (never issued nor scheduled; saved filters in the preferences)
# ---------------------------------------------------------------------------

#: The columns the person can choose for the table, in the order they appear.
CARD_FIELDS: tuple[tuple[str, str, str], ...] = (
    ("card", N_("Card"), "card"),
    ("board", N_("Board"), "text"),
    ("column", N_("Column"), "text"),
    ("project", N_("Project"), "text"),
    ("client", N_("Client"), "text"),
    ("service_class", N_("Class of service"), "text"),
    ("demand_type", N_("Demand type"), "text"),
    ("card_type", N_("Card type"), "text"),
    ("assignee", N_("Assignee"), "text"),
    ("tags", N_("Tags"), "text"),
    ("created", N_("Created on"), "date"),
    ("committed", N_("Committed on"), "date"),
    ("delivered", N_("Delivered on"), "date"),
    ("due_date", N_("Due date"), "date"),
    ("lead_time", N_("Lead time (days)"), "days"),
    ("age", N_("Age"), "days"),
    ("blocked", N_("Blocked"), "text"),
)
DEFAULT_CARD_FIELDS: tuple[str, ...] = (
    "card",
    "column",
    "project",
    "service_class",
    "assignee",
    "created",
    "delivered",
)
#: Where the list stops (a note says how many were left out).
MAX_CARD_ROWS = 2000
_SERVICE_CLASSES = ("expedite", "standard", "fixed_date", "intangible")


def card_fields(chosen: str | None) -> list[tuple[str, str, str]]:
    """The table columns asked for (comma-separated keys), in the fixed order; unknown keys
    are ignored and nothing valid means the default set."""
    wanted = {key.strip() for key in (chosen or "").split(",") if key.strip()}
    known = [f for f in CARD_FIELDS if f[0] in wanted]
    if not known:
        known = [f for f in CARD_FIELDS if f[0] in DEFAULT_CARD_FIELDS]
    return known


def _days_between(first: datetime | None, last: datetime | None) -> float | None:
    if first is None or last is None:
        return None
    return round(max(0.0, (last - first).total_seconds()) / DAY, 2)


async def card_list(s: AsyncSession, request: ReportRequest) -> dict[str, Any]:
    options = request.options
    board = await get_board_or_404(s, request.board_id) if request.board_id else None
    service_class = options.get("service_class")
    if service_class and service_class not in _SERVICE_CLASSES:
        raise BadRequest(
            "Unknown class of service.",
            code="report_bad_filter",
            details={"service_class": service_class},
        )
    date_field = options.get("date_field") or "created"
    if date_field not in ("created", "delivered"):
        raise BadRequest(
            "The period filters the cards by creation (created) or delivery (delivered).",
            code="report_bad_filter",
            details={"date_field": date_field},
        )
    project = None
    if request.project_id:
        project = await s.scalar(
            select(Project).where(Project.id == request.project_id, *in_product(Project))
        )
        if project is None:
            raise NotFound("Project", request.project_id, code="project_not_found")

    start, end = request.period.window
    first, last = start.strftime("%Y-%m-%dT%H:%M:%SZ"), end.strftime("%Y-%m-%dT%H:%M:%SZ")
    stamp = Card.delivered_at if date_field == "delivered" else Card.created_at
    query = (
        select(Card)
        .join(Board, Board.id == Card.board_id)
        .where(
            *in_product(Card),
            Card.archived.is_(False),
            Board.kind == "operational",
            stamp >= first,
            stamp <= last,
        )
        .order_by(stamp, Card.key)
    )
    if board is not None:
        query = query.where(Card.board_id == board["id"])
    if project is not None:
        query = query.where(Card.project_id == project.id)
    if service_class:
        query = query.where(Card.service_class == service_class)
    if request.column_id:
        query = query.where(Card.column_id == request.column_id)
    cards = [as_dict(c) or {} for c in await s.scalars(query)]

    projects = await _projects(s)
    client = (options.get("client") or "").casefold()
    if client:
        cards = [c for c in cards if _client_of(c, projects).casefold() == client]
    tag = (options.get("tag") or "").casefold()
    if tag:
        cards = [c for c in cards if any(str(t).casefold() == tag for t in c.get("tags") or [])]

    boards = {b.id: b.name for b in await s.scalars(select(Board).where(*in_product(Board)))}
    board_ids = {str(c["board_id"]) for c in cards}
    columns = (
        {
            c.id: c.name
            for c in await s.scalars(select(BoardColumn).where(BoardColumn.board_id.in_(board_ids)))
        }
        if board_ids
        else {}
    )
    names = await _names(s)
    types = {
        t["key"]: t.get("name") or _(_VALUE_AREA_LABEL[t["key"]])
        if t["key"] in _VALUE_AREA_LABEL
        else t.get("name") or t["key"]
        for t in await product_types(s, current_product() or "")
    }
    as_of = min(end, datetime.now(UTC))
    zone = request.period.zone
    fields = card_fields(options.get("fields"))

    rows = []
    for card in cards[:MAX_CARD_ROWS]:
        created = _instant(card.get("created_at"))
        committed = _instant(card.get("committed_at"))
        delivered = _instant(card.get("delivered_at"))
        started = _instant(card.get("opened_at")) or created
        value: dict[str, Any] = {
            "card": _card(card.get("key"), card.get("title")),
            "board": boards.get(str(card["board_id"]), "—"),
            "column": columns.get(str(card["column_id"]), "—"),
            "project": _project_of(card, projects) if card.get("project_id") else "—",
            "client": _client_of(card, projects),
            "service_class": _class_label(card.get("service_class")),
            "demand_type": _(_DEMAND_TYPE_LABEL[card["demand_type"]])
            if card.get("demand_type") in _DEMAND_TYPE_LABEL
            else "—",
            "card_type": types.get(str(card.get("value_area")), card.get("value_area") or "—"),
            "assignee": names.get(str(card.get("assignee_id")), "—")
            if card.get("assignee_id")
            else "—",
            "tags": ", ".join(str(t) for t in card.get("tags") or []),
            "created": _local_day(created, zone),
            "committed": _local_day(committed, zone),
            "delivered": _local_day(delivered, zone),
            "due_date": str(card["due_date"])[:10] if card.get("due_date") else None,
            "lead_time": _days_between(started, delivered),
            "age": None if delivered else _days_between(committed or started, as_of),
            "blocked": _("yes") if card.get("is_blocked") else "",
        }
        rows.append({key: value[key] for key, _label, _unit in fields})

    blocks: list[dict[str, Any]] = [
        kpis(
            [
                kpi("cards", _("Cards"), len(cards), "count", compare=False),
                kpi(
                    "delivered",
                    _("Delivered"),
                    sum(1 for c in cards if c.get("delivered_at")),
                    "count",
                    compare=False,
                ),
                kpi(
                    "open",
                    _("Not delivered"),
                    sum(1 for c in cards if not c.get("delivered_at")),
                    "count",
                    compare=False,
                ),
            ]
        )
    ]
    if len(cards) > MAX_CARD_ROWS:
        blocks.append(
            note(
                _(
                    "Showing the first {shown} of {total} cards; narrow the filters to see "
                    "the rest.",
                    shown=MAX_CARD_ROWS,
                    total=len(cards),
                ),
                "warning",
            )
        )
    blocks.append(
        table(
            [(key, _(label), unit) for key, label, unit in fields],
            rows,
            empty=_("No card matches these filters."),
        )
    )
    filters = [
        f"{_('Project')}: {project.name}" if project is not None else None,
        f"{_('Client')}: {options['client']}" if options.get("client") else None,
        f"{_('Class of service')}: {_class_label(service_class)}" if service_class else None,
        f"{_('Tag')}: {options['tag']}" if options.get("tag") else None,
        f"{_('Column')}: {columns.get(request.column_id) or '—'}" if request.column_id else None,
    ]
    description = (
        _("Cards delivered in the period.")
        if date_field == "delivered"
        else _("Cards created in the period.")
    )
    shown = [f for f in filters if f]
    if shown:
        description = f"{description} {' · '.join(shown)}"
    scope: dict[str, Any] = _board_scope(board) if board else {}
    if project is not None:
        scope["project"] = {"id": project.id, "key": project.key, "name": project.name}
    return _document(
        "card_list",
        "REP-07",
        _("Card list"),
        board.get("name") if board else _("Every board"),
        request,
        scope,
        [section("cards", _("Cards"), blocks, description=description)],
    )


# ---------------------------------------------------------------------------
# REP-12 maturity over time (KMM), recalculated month by month (decision R38)
# ---------------------------------------------------------------------------

#: How many months the evolution shows, up to the month the period ends in.
KMM_MONTHS = 12
#: The window each month's KMM reads, ending at the month's last instant (the Metrics default).
KMM_WINDOW_DAYS = 90


def _add_months(first: date, months: int) -> date:
    index = first.year * 12 + first.month - 1 + months
    return date(index // 12, index % 12 + 1, 1)


def _month_name(first: date) -> str:
    """``November 2026`` / ``novembro de 2026``, as the month period label writes it."""
    return date_label(first).split(" ", 1)[-1].removeprefix("de ")


def _practices(payload: dict[str, Any]) -> dict[tuple[str, str], str]:
    """The practices the board meets in a KMM payload: ``(level, key) -> "[MLn] label"``."""
    return {
        (level["level"], metric["key"]): f"[{level['level']}] {metric['label']}"
        for level in payload.get("levels", [])
        for metric in level.get("metrics", [])
        if metric.get("available")
    }


def _level_number(payload: dict[str, Any]) -> int:
    return int(str(payload.get("current_level") or "ML0").removeprefix("ML") or 0)


async def kmm_evolution(s: AsyncSession, request: ReportRequest) -> dict[str, Any]:
    board = await _board(s, request)
    zone = request.period.zone
    last_month = request.period.end.replace(day=1)
    months = [_add_months(last_month, -back) for back in range(KMM_MONTHS - 1, -1, -1)]
    # The board exists from its creation, or from its first card when the history is older
    # (an imported board).
    first_card = await s.scalar(
        select(func.min(Card.created_at)).where(Card.board_id == board["id"])
    )
    births = [m for m in (_instant(board.get("created_at")), _instant(first_card)) if m]
    born_month = min(births).astimezone(zone).date().replace(day=1) if births else None
    # NGK-150 (UP8): with the flag on, ML4 also reads the discard rate of each month's window,
    # as the KMM panel does.
    upstream: dict[date, dict[str, Any]] = {}
    if await is_flag_effective(s, UPSTREAM_FLAG):
        for first in months:
            if born_month and first < born_month:
                continue
            last = _add_months(first, 1) - timedelta(days=1)
            end = _local_window(first, last, zone)[1]
            upstream[first] = await discard_stats(
                s, board, end - timedelta(days=KMM_WINDOW_DAYS), end
            )

    def build(session: Any) -> list[tuple[date, dict[str, Any] | None]]:
        out: list[tuple[date, dict[str, Any] | None]] = []
        for first in months:
            if born_month and first < born_month:
                out.append((first, None))
                continue
            last = _add_months(first, 1) - timedelta(days=1)
            end = _local_window(first, last, zone)[1]
            context = MetricsContext(
                session, board, frm=end - timedelta(days=KMM_WINDOW_DAYS), to=end
            )
            out.append((first, compute_kmm(context, upstream.get(first))))
        return out

    readings = await s.run_sync(build)
    computed = [(first, payload) for first, payload in readings if payload is not None]

    rows = []
    previous: dict[tuple[str, str], str] | None = None
    for first, payload in readings:
        if payload is None:
            rows.append(
                {
                    "month": _month_name(first),
                    "level": _("The board did not exist yet"),
                    "readiness": None,
                    "practices": None,
                    "gained": "",
                    "lost": "",
                }
            )
            continue
        met = _practices(payload)
        gained = [
            label for key, label in met.items() if previous is not None and key not in previous
        ]
        lost = [label for key, label in (previous or {}).items() if key not in met]
        rows.append(
            {
                "month": _month_name(first),
                "level": f"{payload['current_level']} · {payload['current_level_name']}",
                "readiness": payload.get("overall_readiness_pct"),
                "practices": len(met),
                "gained": "; ".join(gained) if previous is not None else "—",
                "lost": "; ".join(lost),
            }
        )
        previous = met

    figures: list[dict[str, Any]] = []
    if computed:
        now_payload = computed[-1][1]
        before_payload = computed[-2][1] if len(computed) > 1 else None
        assert now_payload is not None
        figures = [
            kpi(
                "level",
                _("Maturity level (ML)"),
                _level_number(now_payload),
                "count",
                previous=_level_number(before_payload) if before_payload else None,
                higher_is_better=True,
                hint=_("The highest level whose practices the board meets (80% or more)."),
            ),
            kpi(
                "readiness",
                _("Overall readiness"),
                now_payload.get("overall_readiness_pct"),
                "percent",
                previous=before_payload.get("overall_readiness_pct") if before_payload else None,
                higher_is_better=True,
            ),
            kpi(
                "practices",
                _("Practices met"),
                len(_practices(now_payload)),
                "count",
                previous=len(_practices(before_payload)) if before_payload else None,
                higher_is_better=True,
            ),
        ]
    first_payload = computed[0][1] if computed else None
    sections = [
        section(
            "now",
            _("Where the board is"),
            [
                kpis(figures),
                note(
                    _(
                        "From {first} ({first_level}) to {last} ({last_level}).",
                        first=_month_name(computed[0][0]),
                        first_level=first_payload["current_level"] if first_payload else "—",
                        last=_month_name(computed[-1][0]),
                        last_level=computed[-1][1]["current_level"] if computed[-1][1] else "—",
                    )
                    if computed
                    else _("The board did not exist in these months.")
                ),
            ]
            if figures
            else [note(_("The board did not exist in these months."))],
            description=_(
                "The last month against the one before it. Recalculated from the board's "
                "history: at the end of each month, the maturity model of the {days} days "
                "before it, as the Metrics would have shown it then. The workspace's counts "
                "(operational boards, WIP experiments) are today's.",
                days=KMM_WINDOW_DAYS,
            ),
        ),
        section(
            "months",
            _("Month by month"),
            [
                bars(
                    [
                        {"label": row["month"], "value": row["readiness"] or 0}
                        for row in rows
                        if row["readiness"] is not None
                    ],
                    title=_("Overall readiness by month"),
                    unit="percent",
                ),
                table(
                    [
                        ("month", _("Month"), "text"),
                        ("level", _("Level"), "text"),
                        ("readiness", _("Overall readiness"), "percent"),
                        ("practices", _("Practices met"), "count"),
                        ("gained", _("Met from this month on"), "text"),
                        ("lost", _("Lost this month"), "text"),
                    ],
                    rows,
                ),
            ],
        ),
    ]
    return _document(
        "kmm_evolution",
        "REP-12",
        _("Maturity over time (KMM)"),
        board.get("name"),
        request,
        _board_scope(board),
        sections,
    )


# ---------------------------------------------------------------------------
# REP-14 acceptance in the homologation column (decision R37)
# ---------------------------------------------------------------------------

#: The tag the acceptance kit puts on the card it opens when a card is rejected (R37). Since
#: NGK-132 a rejection is a rework recorded on the move back (DV6); the tag still counts, for
#: the data from before.
RETEST_PREFIX = "reteste:"


async def _retests(s: AsyncSession) -> dict[str, list[tuple[str, datetime | None]]]:
    """Retest cards by the key they point to: ``"pplat-123" -> [(retest key, created_at)]``."""
    out: dict[str, list[tuple[str, datetime | None]]] = {}
    for key, tags, created in (
        await s.execute(select(Card.key, Card.tags, Card.created_at).where(*in_product(Card)))
    ).all():
        for tag in tags or []:
            text = str(tag).strip()
            if text.casefold().startswith(RETEST_PREFIX):
                target = text[len(RETEST_PREFIX) :].strip().casefold()
                if target:
                    out.setdefault(target, []).append((str(key), _instant(created)))
    return out


def homologation_column(ctx: MetricsContext, column_id: str | None) -> dict[str, Any]:
    """The column chosen, else the one right before the delivery column."""
    if column_id:
        column = ctx.columns_by_id.get(column_id)
        if column is None:
            raise NotFound("Column", column_id, code="column_not_found")
        return column
    delivery = ctx.delivery_column
    ids = [c["id"] for c in ctx.all_columns]
    if delivery is None or delivery["id"] not in ids or ids.index(delivery["id"]) == 0:
        raise BadRequest(
            "The board has no column before the delivery column; choose the column.",
            code="report_column_required",
        )
    return ctx.all_columns[ids.index(delivery["id"]) - 1]


def _acceptance(
    ctx: MetricsContext,
    column: dict[str, Any],
    retests: dict[str, list[tuple[str, datetime | None]]],
) -> list[dict[str, Any]]:
    """Each card that was in ``column`` during the context's window, as of its end."""
    start, as_of = ctx.window_start, ctx.as_of
    delivery_id = (ctx.delivery_column or {}).get("id")
    out = []
    for record in ctx.records:
        visits = []
        for index, interval in enumerate(record.intervals):
            if interval.column_id != column["id"]:
                continue
            entered = _instant(interval.entered_at)
            exited = _instant(interval.exited_at) if not interval.is_open else None
            if entered is None or entered > as_of:
                continue
            if exited is not None and exited > as_of:
                exited = None  # still there at the end of the period
            if exited is not None and exited < start:
                continue
            following = record.intervals[index + 1] if index + 1 < len(record.intervals) else None
            visits.append((entered, exited, following))
        if not visits:
            continue
        entered, exited, following = visits[-1]
        accepted = bool(exited and following and following.column_id == delivery_id)
        found = [
            key
            for key, created in retests.get(str(record.card.get("key") or "").casefold(), [])
            if created is None or created <= as_of
        ]
        # DV6: the reworks that sent the card back out of this column, up to the end.
        reworks = [
            row
            for row in ctx.rework_rows
            if str(row["card_id"]) == record.id
            and str(row.get("from_column_id")) == str(column["id"])
            and (at := _instant(row.get("moved_at"))) is not None
            and at <= as_of
        ]
        seconds = sum(((leave or as_of) - come).total_seconds() for come, leave, _n in visits)
        out.append(
            {
                "record": record,
                "entered": entered,
                "accepted_at": exited if accepted else None,
                "waiting": exited is None,
                "moved_to": following.column_name
                if exited and not accepted and following
                else None,
                "retests": found,
                "reworks": reworks,
                "days": max(0.0, seconds) / DAY,
                "days_to_accept": (exited - entered).total_seconds() / DAY
                if accepted and exited
                else None,
            }
        )
    out.sort(key=lambda row: (row["entered"], str(row["record"].card.get("key"))))
    return out


async def homologation_acceptance(s: AsyncSession, request: ReportRequest) -> dict[str, Any]:
    board = await _board(s, request)
    now, before = await _contexts(s, board, request.period)
    column = homologation_column(now, request.column_id)
    retests = await _retests(s)
    rows_now = _acceptance(now, column, retests)
    rows_before = _acceptance(before, column, retests)
    zone = request.period.zone
    delivery_name = (now.delivery_column or {}).get("name") or "—"

    def figures(rows: list[dict[str, Any]]) -> dict[str, Any]:
        accepted = [r["days_to_accept"] for r in rows if r["accepted_at"]]
        return {
            "cards": len(rows),
            "accepted": len(accepted),
            "returned": sum(1 for r in rows if r["retests"] or r["reworks"]),
            "waiting": sum(1 for r in rows if r["waiting"]),
            "median": percentile(accepted, 50) if accepted else None,
        }

    current, previous = figures(rows_now), figures(rows_before)

    def situation(row: dict[str, Any]) -> str:
        if row["accepted_at"]:
            return _("accepted")
        if row["retests"] or row["reworks"]:
            return _("returned")
        if row["waiting"]:
            return _("waiting")
        return _("moved to {column}", column=row["moved_to"] or "—")

    table_rows = [
        {
            "card": _card(row["record"].card.get("key"), row["record"].card.get("title")),
            "entered": _local_day(row["entered"], zone),
            "days": round(row["days"], 2),
            "situation": situation(row),
            "returns": "; ".join(
                f"{_(REWORK_LABELS.get(str(r.get('rework_category')), 'Other'))}: "
                f"{r.get('rework_reason') or ''}".strip()
                for r in row["reworks"]
            ),
            "retests": ", ".join(row["retests"]),
            "accepted": _local_day(row["accepted_at"], zone),
        }
        for row in rows_now
    ]
    sections = [
        section(
            "overview",
            _("Overview"),
            [
                kpis(
                    [
                        kpi(
                            "cards",
                            _("Cards in homologation"),
                            current["cards"],
                            "count",
                            previous=previous["cards"],
                        ),
                        kpi(
                            "accepted",
                            _("Accepted"),
                            current["accepted"],
                            "count",
                            previous=previous["accepted"],
                            higher_is_better=True,
                        ),
                        kpi(
                            "returned",
                            _("Returned"),
                            current["returned"],
                            "count",
                            previous=previous["returned"],
                            higher_is_better=False,
                        ),
                        kpi(
                            "waiting",
                            _("Still waiting"),
                            current["waiting"],
                            "count",
                            previous=previous["waiting"],
                        ),
                        kpi(
                            "median_days_to_accept",
                            _("Days to acceptance (median)"),
                            current["median"],
                            "days",
                            previous=previous["median"],
                            higher_is_better=False,
                            low_confidence=0 < current["accepted"] < 5,
                        ),
                    ]
                ),
                note(
                    _(
                        "Homologation column: {column}. Accepted: moved from it to {delivery}. "
                        "Returned: sent back from it as a recorded rework, or (data from before "
                        "the rework) there is a card tagged {tag}<card key>, the way the "
                        "acceptance kit recorded a rejection; a card returned and later "
                        "accepted, or returned and still waiting, counts in both.",
                        column=column.get("name"),
                        delivery=delivery_name,
                        tag=RETEST_PREFIX,
                    )
                ),
            ],
            description=_(
                "The cards that were in the homologation column during the period, as they "
                "stood at its end."
            ),
        ),
        section(
            "cards",
            _("Card by card"),
            [
                table(
                    [
                        ("card", _("Card"), "card"),
                        ("entered", _("In homologation since"), "date"),
                        ("days", _("Days in homologation"), "days"),
                        ("situation", _("Situation"), "text"),
                        ("returns", _("Returns (reason)"), "text"),
                        ("retests", _("Retest cards"), "text"),
                        ("accepted", _("Accepted on"), "date"),
                    ],
                    table_rows,
                    empty=_("No card was in the homologation column in this period."),
                )
            ],
        ),
    ]
    scope = _board_scope(board)
    scope["column"] = {"id": column["id"], "name": column.get("name")}
    return _document(
        "homologation_acceptance",
        "REP-14",
        _("Acceptance in homologation"),
        f"{board.get('name')} · {column.get('name')}",
        request,
        scope,
        sections,
    )


# ---------------------------------------------------------------------------
# the catalogue
# ---------------------------------------------------------------------------

EXTRAS: tuple[Template, ...] = (
    Template(
        "late_cards",
        "REP-06",
        N_("Late cards"),
        N_(
            "The cards delivered above the 85th percentile of the period: how long they stayed "
            "in each column and whether they were blocked. A basis for the retrospective."
        ),
        "board",
        "reports",
        late_cards,
    ),
    Template(
        "card_list",
        "REP-07",
        N_("Card list"),
        N_(
            "A free list of cards: filter by board, project, client, class of service, tag, "
            "column and the period they were created or delivered in, choose the columns and "
            "save the filter. Read live only: not issued nor scheduled."
        ),
        "cards",
        "reports",
        card_list,
        issuable=False,
    ),
    Template(
        "demand_capacity",
        "REP-08",
        N_("Demand and capacity"),
        N_(
            "Arrivals against deliveries week by week (does the stock grow?), the mix by demand "
            "type and class of service, and the failure demand."
        ),
        "board",
        "reports",
        demand_capacity,
    ),
    Template(
        "fixed_dates",
        "REP-10",
        N_("Fixed dates"),
        N_(
            "Fixed-date cards delivered on time or late, by client and by project, and the "
            "open ones overdue or due in the next 14 days."
        ),
        "board",
        "reports",
        fixed_dates,
    ),
    Template(
        "kmm_evolution",
        "REP-12",
        N_("Maturity over time (KMM)"),
        N_(
            "The board's Kanban Maturity Model level month by month over the last 12 months, "
            "recalculated from its history, and the practices met or lost from one month to "
            "the next."
        ),
        "board",
        "reports",
        kmm_evolution,
    ),
    Template(
        "homologation_acceptance",
        "REP-14",
        N_("Acceptance in homologation"),
        N_(
            "The cards that were in the homologation column (by default the one before the "
            "delivery): how long they stayed, accepted, returned for a retest, still waiting."
        ),
        "board",
        "reports",
        homologation_acceptance,
    ),
    Template(
        "people_focus",
        "REP-15",
        N_("People and focus"),
        N_(
            "Per person: hours logged, cards worked and how many cards at the same time. "
            "Focus and overload, never a ranking. Only for whoever manages the workspace."
        ),
        "board",
        "reports",
        people_focus,
        admin_only=True,
    ),
)
