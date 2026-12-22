"""Flow metrics endpoints (SPEC §5 "Metrics"; formulas in SPEC §7).

Every route here is a thin HTTP shell: :mod:`backend.app.flow.metrics` and
:mod:`backend.app.flow.kmm` already contain every formula, percentile and chart
envelope. This module's whole job is to turn query parameters into a
:class:`~backend.app.flow.metrics.MetricsContext` once per request and hand it
to the right pure function.

Two rules from SPEC §5 shape every route:

* **Read access is universal.** Every role in the workspace — down to
  ``viewer`` and ``simulator`` — can read metrics; only *writing* boards and
  cards is restricted. ``require_capability("read_boards_metrics")`` encodes
  exactly that (SPEC §4).
* **Feature flags gate by tier, not by role.** ``metrics_basic`` covers the
  three foundational numbers (summary, throughput, distribution);
  ``metrics_advanced`` covers everything that needs a real analytics tier
  (CFD, scatter, aging, flow efficiency, blockers, demand, Little's Law);
  ``kmm_dashboard`` gates the maturity ladder on its own, since a workspace can
  buy Business without wanting the KMM view turned on for every board;
  ``monte_carlo`` gates the read-only forecast panel (18/10/2026).
"""

from __future__ import annotations

import math
from datetime import UTC, datetime, timedelta
from typing import Any

from fastapi import APIRouter, Depends, Query
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from ..deps import (
    CurrentUser,
    check_flag,
    get_board_or_404,
    get_session,
    is_flag_effective,
    require_capability,
    require_flag,
)
from ..errors import BadRequest
from ..flow import delivery as delivery_engine
from ..flow import forecast
from ..flow.kmm import compute_kmm
from ..flow.metrics import (
    MetricsContext,
)
from ..flow.metrics import (
    aging as aging_metric,
)
from ..flow.metrics import (
    blockers as blockers_metric,
)
from ..flow.metrics import (
    cfd as cfd_metric,
)
from ..flow.metrics import (
    demand as demand_metric,
)
from ..flow.metrics import (
    distribution as distribution_metric,
)
from ..flow.metrics import (
    flow_efficiency as flow_efficiency_metric,
)
from ..flow.metrics import (
    littles_law as littles_law_metric,
)
from ..flow.metrics import (
    rework as rework_metric,
)
from ..flow.metrics import (
    scatter as scatter_metric,
)
from ..flow.metrics import (
    summary as summary_metric,
)
from ..flow.metrics import (
    throughput as throughput_metric,
)
from ..models import Card
from ..schemas import KmmOut, OpenSchema, SeriesOut, SummaryOut
from ..settings import zone as settings_zone
from ..upstream import FLAG as UPSTREAM_FLAG
from ..upstream import discard_stats

router = APIRouter(tags=["metrics"])


class ReworkOut(OpenSchema):
    """``GET /boards/{id}/metrics/rework`` — the rework rate (DV6, NGK-132)."""

    board_id: str
    delivered: int = 0
    delivered_with_rework: int = 0
    rate_pct: float | None = None
    reworks: int = 0


__all__ = ["router"]


# ---------------------------------------------------------------------------
# shared query parameters (SPEC §5: "all accept ?from=&to=&project_id=&
# service_class=&segment=")
# ---------------------------------------------------------------------------


def common_filters(
    frm: str | None = Query(None, alias="from", description="ISO-8601 lower bound (inclusive)."),
    to: str | None = Query(None, description="ISO-8601 upper bound (inclusive)."),
    project_id: str | None = Query(None, description="Restrict to one project."),
    service_class: str | None = Query(
        None,
        pattern="^(expedite|standard|fixed_date|intangible)$",
        description="Restrict to one class of service.",
    ),
    segment: str = Query(
        "unified",
        pattern="^(upstream|downstream|unified)$",
        description="Which half of the flow to analyse.",
    ),
) -> dict[str, Any]:
    """The five filters every metrics endpoint honours (SPEC §5, §7)."""
    return {
        "frm": frm,
        "to": to,
        "project_id": project_id,
        "service_class": service_class,
        "segment": segment,
    }


async def _ctx(s: AsyncSession, board_id: str, filters: dict[str, Any]) -> MetricsContext:
    """Resolve the board and build the one snapshot every metric reads from.

    The metric engine is synchronous and pure; it reads the board once, through
    the session's synchronous face, and computes from memory afterwards.
    """
    board = await get_board_or_404(s, board_id)
    return await s.run_sync(lambda session: MetricsContext(session, board, **filters))


# ---------------------------------------------------------------------------
# metrics_basic — summary, throughput, distribution
# ---------------------------------------------------------------------------


@router.get(
    "/boards/{id}/metrics/summary",
    response_model=SummaryOut,
    summary="Headline KPI set",
    dependencies=[Depends(require_flag("metrics_basic"))],
)
async def get_summary(
    id: str,
    filters: dict[str, Any] = Depends(common_filters),
    s: AsyncSession = Depends(get_session),
    user: CurrentUser = Depends(require_capability("read_boards_metrics")),
) -> dict[str, Any]:
    """Every SPEC §7.1 KPI, each with its trend, sample size and confidence flag."""
    return summary_metric(await _ctx(s, id, filters))


@router.get(
    "/boards/{id}/metrics/throughput",
    response_model=SeriesOut,
    summary="Delivered counts per period, with rolling average",
    dependencies=[Depends(require_flag("metrics_basic"))],
)
async def get_throughput(
    id: str,
    period: str = Query("week", pattern="^(day|week|month)$"),
    rolling: int = Query(4, ge=1, le=26, description="Rolling-average window, in periods."),
    filters: dict[str, Any] = Depends(common_filters),
    s: AsyncSession = Depends(get_session),
    user: CurrentUser = Depends(require_capability("read_boards_metrics")),
) -> dict[str, Any]:
    """Delivered items per day/week/month plus a rolling average and variability read."""
    return throughput_metric(await _ctx(s, id, filters), period=period, rolling=rolling)


@router.get(
    "/boards/{id}/metrics/distribution",
    response_model=SeriesOut,
    summary="Lead-time histogram with percentile markers",
    dependencies=[Depends(require_flag("metrics_basic"))],
)
async def get_distribution(
    id: str,
    metric: str = Query("customer", pattern="^(customer|system|discovery)$"),
    bin_days: float | None = Query(
        None, gt=0, description="Fixed bin width; auto-sized when omitted."
    ),
    filters: dict[str, Any] = Depends(common_filters),
    s: AsyncSession = Depends(get_session),
    user: CurrentUser = Depends(require_capability("read_boards_metrics")),
) -> dict[str, Any]:
    """A lead-time histogram (auto-binned by default) with 50/70/85/95 markers."""
    return distribution_metric(await _ctx(s, id, filters), bin_days=bin_days, metric=metric)


# ---------------------------------------------------------------------------
# metrics_advanced — cfd, scatter, aging, flow-efficiency, blockers, demand,
# littles-law
# ---------------------------------------------------------------------------


@router.get(
    "/boards/{id}/metrics/cfd",
    response_model=SeriesOut,
    summary="Cumulative flow diagram",
    dependencies=[Depends(require_flag("metrics_advanced"))],
)
async def get_cfd(
    id: str,
    interval: str = Query("auto", pattern="^(auto|day|week)$"),
    filters: dict[str, Any] = Depends(common_filters),
    s: AsyncSession = Depends(get_session),
    user: CurrentUser = Depends(require_capability("read_boards_metrics")),
) -> dict[str, Any]:
    """One stacked-area series per column, ordered upstream to downstream."""
    return cfd_metric(await _ctx(s, id, filters), interval=interval)


@router.get(
    "/boards/{id}/metrics/scatter",
    response_model=SeriesOut,
    summary="Lead-time scatter with percentile and SLE reference lines",
    dependencies=[Depends(require_flag("metrics_advanced"))],
)
async def get_scatter(
    id: str,
    metric: str = Query("customer", pattern="^(customer|system|discovery)$"),
    filters: dict[str, Any] = Depends(common_filters),
    s: AsyncSession = Depends(get_session),
    user: CurrentUser = Depends(require_capability("read_boards_metrics")),
) -> dict[str, Any]:
    """One dot per delivered card against its delivery date, plus reference lines."""
    return scatter_metric(await _ctx(s, id, filters), metric=metric)


@router.get(
    "/boards/{id}/metrics/aging",
    response_model=SeriesOut,
    summary="In-flight cards against the percentile bands they have crossed",
    dependencies=[Depends(require_flag("metrics_advanced"))],
)
async def get_aging(
    id: str,
    filters: dict[str, Any] = Depends(common_filters),
    s: AsyncSession = Depends(get_session),
    user: CurrentUser = Depends(require_capability("read_boards_metrics")),
) -> dict[str, Any]:
    """Every in-flight card plotted by column and age, banded against SLE percentiles."""
    return aging_metric(await _ctx(s, id, filters))


@router.get(
    "/boards/{id}/metrics/flow-efficiency",
    response_model=SeriesOut,
    summary="Touch/wait split, aggregate and per column",
    dependencies=[Depends(require_flag("metrics_advanced"))],
)
async def get_flow_efficiency(
    id: str,
    filters: dict[str, Any] = Depends(common_filters),
    s: AsyncSession = Depends(get_session),
    user: CurrentUser = Depends(require_capability("read_boards_metrics")),
) -> dict[str, Any]:
    """Aggregate flow efficiency plus the per-column wait-time Pareto."""
    result = flow_efficiency_metric(await _ctx(s, id, filters))
    # NGK-134 (DVO-04): the "pipeline" slice — CI time inside the touch time. It stays touch
    # time in the efficiency (Paulo, 07/12/2026); the slice only shows its cost.
    if await is_flag_effective(s, "devops_dev_feedback"):
        from ..devops.feedback import pipeline_seconds

        meta = result.setdefault("meta", {})
        per_card = meta.get("per_card") or []
        seconds = await pipeline_seconds(s, [str(c["card_id"]) for c in per_card])
        total = 0.0
        for card in per_card:
            touch = float(card.get("touch_days") or 0) * 86400.0
            value = min(seconds.get(str(card["card_id"]), 0.0), touch)
            card["pipeline_days"] = round(value / 86400.0, 3)
            total += value
        touch_total = float(meta.get("touch_days") or 0) * 86400.0
        meta["pipeline_days"] = round(total / 86400.0, 2)
        meta["pipeline_share_of_touch_pct"] = (
            round(total / touch_total * 100.0, 1) if touch_total > 0 else None
        )
    return result


@router.get(
    "/boards/{id}/metrics/blockers",
    response_model=SeriesOut,
    summary="Blocked time, count and Pareto by category",
    dependencies=[Depends(require_flag("metrics_advanced"))],
)
async def get_blockers(
    id: str,
    filters: dict[str, Any] = Depends(common_filters),
    s: AsyncSession = Depends(get_session),
    user: CurrentUser = Depends(require_capability("read_boards_metrics")),
) -> dict[str, Any]:
    """Blocked days by category, ranked, with the worst-affected cards."""
    return blockers_metric(await _ctx(s, id, filters))


@router.get(
    "/boards/{id}/metrics/demand",
    response_model=SeriesOut,
    summary="Class-of-service mix, demand type, failure demand and due-date performance",
    dependencies=[Depends(require_flag("metrics_advanced"))],
)
async def get_demand(
    id: str,
    filters: dict[str, Any] = Depends(common_filters),
    s: AsyncSession = Depends(get_session),
    user: CurrentUser = Depends(require_capability("read_boards_metrics")),
) -> dict[str, Any]:
    """Demand analysis: service-class mix, demand type, per-project split, flow debt."""
    return demand_metric(await _ctx(s, id, filters))


@router.get(
    "/boards/{id}/metrics/littles-law",
    response_model=SeriesOut,
    summary="WIP / throughput / lead-time coherence",
    dependencies=[Depends(require_flag("metrics_advanced"))],
)
async def get_littles_law(
    id: str,
    filters: dict[str, Any] = Depends(common_filters),
    s: AsyncSession = Depends(get_session),
    user: CurrentUser = Depends(require_capability("read_boards_metrics")),
) -> dict[str, Any]:
    """Observed WIP against throughput × lead time, with a stability verdict."""
    return littles_law_metric(await _ctx(s, id, filters))


@router.get(
    "/boards/{id}/metrics/rework",
    response_model=ReworkOut,
    summary="Rework rate: delivered items sent back at least once, by column and reason",
    dependencies=[Depends(require_flag("metrics_basic"))],
)
async def get_rework(
    id: str,
    filters: dict[str, Any] = Depends(common_filters),
    s: AsyncSession = Depends(get_session),
    user: CurrentUser = Depends(require_capability("read_boards_metrics")),
) -> dict[str, Any]:
    """DV6: the share of delivered items with a recorded rework, and the reworks of the
    window by the column they left, by category and card by card."""
    return rework_metric(await _ctx(s, id, filters))


# ---------------------------------------------------------------------------
# kmm_dashboard — the maturity ladder
# ---------------------------------------------------------------------------


@router.get(
    "/boards/{id}/metrics/kmm",
    response_model=KmmOut,
    summary="Kanban Maturity Model readiness (ML0..ML6)",
    dependencies=[Depends(require_flag("kmm_dashboard"))],
)
async def get_kmm(
    id: str,
    filters: dict[str, Any] = Depends(common_filters),
    s: AsyncSession = Depends(get_session),
    user: CurrentUser = Depends(require_capability("read_boards_metrics")),
) -> dict[str, Any]:
    """Per-level metric availability, current level and concrete next actions."""
    ctx = await _ctx(s, id, filters)
    upstream = None
    if await is_flag_effective(s, UPSTREAM_FLAG):
        # NGK-150 (UP8): the discard rate joins ML4 while the flag is on.
        upstream = await discard_stats(
            s, ctx.board, ctx.window_start, ctx.window_end, project_id=ctx.project_id
        )
    return compute_kmm(ctx, upstream)


# ---------------------------------------------------------------------------
# monte_carlo — the read-only forecast panel (18/10/2026)
# ---------------------------------------------------------------------------


@router.get(
    "/boards/{id}/metrics/forecast",
    summary="Monte Carlo forecast from the board's own weekly throughput (read only)",
    dependencies=[Depends(require_flag("monte_carlo"))],
)
async def get_forecast(
    id: str,
    question: str = Query("when", pattern="^(when|how_many)$"),
    backlog_size: int = Query(10, ge=1, le=10_000, description="Items to deliver ('when')."),
    days: int = Query(28, ge=1, le=3_650, description="Days ahead ('how_many')."),
    sample_weeks: int | None = Query(None, ge=1, le=520, description="Weeks of history to sample."),
    to_production: bool = Query(
        False,
        description="NGK-135 (DVO-13): also answer when the items reach production ('when').",
    ),
    s: AsyncSession = Depends(get_session),
    user: CurrentUser = Depends(require_capability("read_boards_metrics")),
) -> dict[str, Any]:
    """The simulator's two Monte Carlo questions on this board, without saving a run:
    the same sample pool (the board's delivered-per-week history), trials and seed, so
    both screens give the same answer. Every role that reads metrics can ask.

    With ``to_production`` (``devops_delivery_metrics``), the "when" answer also says when
    the items are **in production**, adding the board's real publication time."""
    board = await get_board_or_404(s, id)
    result = await board_forecast(s, board, question, backlog_size, days, sample_weeks)
    if to_production and question == "when":
        await check_flag(s, delivery_engine.FLAG)
        result["production"] = await production_forecast(
            s, board, backlog_size, result.get("samples", {}).get("values") or []
        )
    return result


async def production_forecast(
    s: AsyncSession, board: dict[str, Any], backlog_size: int, throughput: list[float]
) -> dict[str, Any]:
    """DVO-13: the "when" forecast plus the publication time drawn from the board's history
    (delivery -> first good production deploy, or the release when a flag released it)."""
    ctx = await s.run_sync(
        lambda session: MetricsContext(session, board, frm="2000-01-01", to=None)
    )
    data = await s.run_sync(lambda session: delivery_engine.load(session, ctx))
    pub = delivery_engine.publication_delays(ctx, data)
    try:
        answer = delivery_engine.when_in_production(throughput, backlog_size, pub["delays"])
    except ValueError as exc:
        raise BadRequest(
            str(exc), code="forecast_failed", details={"board_id": board["id"]}
        ) from exc
    origin = datetime.now(UTC).date()
    for level in answer["levels"]:
        days = level["days"] or 0
        level["date"] = (origin + timedelta(days=math.ceil(days))).isoformat()
    answer.update(
        {
            "has_production": pub["has_production"],
            "pending": pub["pending"],
            "pending_oldest_days": pub["pending_oldest_days"],
        }
    )
    return answer


async def board_forecast(
    s: AsyncSession,
    board: dict[str, Any],
    question: str,
    backlog_size: int,
    days: int,
    sample_weeks: int | None,
) -> dict[str, Any]:
    """The forecast panel's answer; also what ``POST /forecasts/records`` keeps (REP-09)."""
    delivered = (
        await s.scalars(
            select(Card.delivered_at).where(
                Card.board_id == board["id"],
                Card.delivered_at.is_not(None),
                Card.archived.is_(False),
            )
        )
    ).all()
    samples = forecast.weekly_throughput_from_deliveries(
        iter(delivered),
        zone=await s.run_sync(settings_zone),
        weeks=sample_weeks,
        end=datetime.now(UTC),
    )
    try:
        if question == "when":
            return forecast.monte_carlo_when(samples, backlog_size)
        return forecast.monte_carlo_how_many(samples, days)
    except ValueError as exc:
        raise BadRequest(
            str(exc), code="forecast_failed", details={"board_id": board["id"]}
        ) from exc
