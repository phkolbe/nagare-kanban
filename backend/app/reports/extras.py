"""The report templates of wave 4, the extras (NGK-122, 30/11/2026; Reports plan §3.3).

Same contract as :mod:`.modelos`: each template is ``build(s, request) -> Document`` and an
entry in :data:`EXTRAS`; the numbers come from :mod:`backend.app.flow.metrics` wherever the
metrics engine already computes them, so a report says what the Metrics screen says.

=========  ==========================  ======================================================
Code       Template                    Reads
=========  ==========================  ======================================================
REP-08     ``demand_capacity``         demand, arrivals and deliveries per week, the stock
=========  ==========================  ======================================================
"""

from __future__ import annotations

from datetime import UTC, date, datetime, time, timedelta
from typing import Any
from zoneinfo import ZoneInfo

from sqlalchemy.ext.asyncio import AsyncSession

from ..flow.metrics import _DEMAND_TYPE_LABEL, MetricsContext, demand
from ..texts import N_, _, date_label
from .documento import kpi, kpis, note, section, table
from .modelos import (
    ReportRequest,
    Template,
    _board,
    _board_scope,
    _contexts,
    _document,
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
# the catalogue
# ---------------------------------------------------------------------------

EXTRAS: tuple[Template, ...] = (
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
)
