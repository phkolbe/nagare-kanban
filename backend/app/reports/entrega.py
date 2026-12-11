"""REP-16 Delivery and DORA (NGK-135, F3 of the DevOps plan, 09/12/2026).

The board's Delivery panel (:mod:`backend.app.flow.delivery`) as a report, in the Reports'
pattern: the period against the previous one, print, spreadsheet, schedule and MCP. The
numbers are the panel's for the same period. Behind ``devops_delivery_metrics`` (Business).
"""

from __future__ import annotations

from typing import Any

from sqlalchemy.ext.asyncio import AsyncSession

from ..flow import delivery as engine
from ..flow.metrics import MetricsContext
from ..texts import N_, _
from .documento import bars, kpi, kpis, note, section, table
from .modelos import ReportRequest, Template, _board, _board_scope, _card, _contexts, _document

__all__ = ["DELIVERY_TEMPLATES"]

_UNIT = {"per_week": "ratio", "days": "days", "percent": "percent", "hours": "hours"}
_BETTER = {
    "deployment_frequency": True,
    "change_lead_time": False,
    "change_failure_rate": False,
    "recovery_time": False,
    "deployment_rework_rate": False,
}
_RESULT = {"success": N_("success"), "failure": N_("failure"), "rolledback": N_("rolled back")}


async def _panel(s: AsyncSession, ctx: MetricsContext) -> dict[str, Any]:
    data = await s.run_sync(lambda session: engine.load(session, ctx))
    return engine.delivery(ctx, data)


def _hint(item: dict[str, Any]) -> str | None:
    bits = []
    if item.get("level_label"):
        bits.append(_("DORA level: {level}", level=item["level_label"]))
    if item.get("key") == "deployment_frequency":
        bits.append(_("{count} deploys in the period", count=item.get("count") or 0))
    if item.get("key") == "change_lead_time" and item.get("p85") is not None:
        bits.append(_("85th percentile: {days} days", days=item["p85"]))
    if item.get("key") == "change_failure_rate":
        bits.append(_("{failed} failed changes", failed=item.get("failed") or 0))
    return " · ".join(bits) or None


def _failure_sections(now: dict[str, Any]) -> list[dict[str, Any]]:
    """NGK-136 (DVO-14): the change failure rate and recovery per class of service and per
    card type, and the period's incidents (failure demand). Nothing when nothing failed."""
    rate = next((k for k in now["dora"]["kpis"] if k["key"] == "change_failure_rate"), {})
    columns = [
        ("group", _("Group"), "text"),
        ("changes", _("Deploys"), "count"),
        ("failed", _("Failed"), "count"),
        ("rate", _("Change failure rate"), "percent"),
        ("recovery", _("Recovery (50th pct)"), "hours"),
    ]
    blocks: list[dict[str, Any]] = []
    for key, title in (("by_class", _("By class of service")), ("by_type", _("By card type"))):
        rows = rate.get(key) or []
        if not any(row["failed"] for row in rows):
            continue
        blocks.append(
            table(
                columns,
                [
                    {
                        "group": row["label"],
                        "changes": row["changes"],
                        "failed": row["failed"],
                        "rate": row["rate"],
                        "recovery": row["recovery_hours"],
                    }
                    for row in rows
                ],
                title=title,
            )
        )
    demand = now.get("failure_demand")
    if demand and demand["incidents"]:
        blocks.append(
            kpis(
                [
                    kpi("incidents", _("Incidents"), demand["incidents"], "count"),
                    kpi("confirmed", _("Cause confirmed"), demand["confirmed_cause"], "count"),
                    kpi(
                        "recovery",
                        _("Recovery (50th pct)"),
                        demand["recovery_hours"],
                        "hours",
                        higher_is_better=False,
                    ),
                ]
            )
        )
    if not blocks:
        return []
    return [
        section(
            "change_failure",
            _("Change failure by class and type"),
            blocks,
            description=_(
                "Production deploys that failed, were rolled back, had a card sent back or "
                "had a production incident, per class of service and card type of the cards "
                "they carried."
            ),
        )
    ]


async def delivery_report(s: AsyncSession, request: ReportRequest) -> dict[str, Any]:
    board = await _board(s, request)
    now_ctx, before_ctx = await _contexts(s, board, request.period, request.project_id)
    now = await _panel(s, now_ctx)
    before = await _panel(s, before_ctx)
    previous = {item["key"]: item["value"] for item in before["dora"]["kpis"]}

    dora_items = [
        kpi(
            item["key"],
            item["label"],
            item["value"],
            _UNIT.get(item["unit"], item["unit"]),
            previous=previous.get(item["key"]),
            higher_is_better=_BETTER.get(item["key"]),
            low_confidence=item["low_confidence"],
            hint=_hint(item),
        )
        for item in now["dora"]["kpis"]
    ]
    dora_blocks: list[dict[str, Any]] = [kpis(dora_items), note(now["dora"]["note"])]
    if not now["has_production"]:
        dora_blocks.append(
            note(
                _(
                    "No environment of the product has the production mark: the DORA metrics "
                    "need one (Administration › DevOps › Environments)."
                ),
                "warning",
            )
        )
    elif now["dora"]["unlinked_production_deploys"]:
        dora_blocks.append(
            note(
                _(
                    "{n} production deploys of the product carried no card and are not counted "
                    "here (see the No card box).",
                    n=now["dora"]["unlinked_production_deploys"],
                )
            )
        )

    e2e, e2e_before = now["end_to_end"], before["end_to_end"]
    phase_rows = [
        {
            "phase": row["label"],
            "p50": row["p50"],
            "p85": row["p85"],
            "mean": row["mean"],
            "share": row["share_pct"],
            "from_events": row["from_events"],
        }
        for row in e2e["phases"]
    ]
    e2e_section = section(
        "end_to_end",
        _("End to end: from idea to production"),
        [
            kpis(
                [
                    kpi(
                        "lead_p50",
                        _("Customer lead time (50th pct)"),
                        e2e["total"]["p50"],
                        "days",
                        previous=e2e_before["total"]["p50"],
                        higher_is_better=False,
                        low_confidence=e2e["total"]["low_confidence"],
                    ),
                    kpi(
                        "lead_p85",
                        _("Customer lead time (85th pct)"),
                        e2e["total"]["p85"],
                        "days",
                        previous=e2e_before["total"]["p85"],
                        higher_is_better=False,
                        low_confidence=e2e["total"]["low_confidence"],
                    ),
                    kpi(
                        "delivered",
                        _("Cards that reached the end"),
                        e2e["delivered"],
                        "count",
                        previous=e2e_before["delivered"],
                        higher_is_better=True,
                    ),
                    kpi(
                        "in_production",
                        _("Of them, in production"),
                        e2e["in_production"],
                        "count",
                        previous=e2e_before["in_production"],
                        higher_is_better=True,
                    ),
                ]
            ),
            bars(
                [{"label": row["label"], "value": row["mean"]} for row in e2e["phases"]],
                title=_("Average days in each phase"),
                unit="days",
            ),
            table(
                [
                    ("phase", _("Phase"), "text"),
                    ("p50", _("50th pct"), "days"),
                    ("p85", _("85th pct"), "days"),
                    ("mean", _("Average"), "days"),
                    ("share", _("Share of the lead time"), "percent"),
                    ("from_events", _("Ended by an event"), "count"),
                ],
                phase_rows,
            ),
        ],
        description=_(
            "Discovery (created → commitment), build (→ merge), waiting for publication "
            "(→ first deploy outside production), validation (→ production) and release "
            "(→ flag released). Without the event, the board's columns mark the boundary."
        ),
    )

    type_rows = [
        {
            "type": row["label"],
            "count": row["count"],
            "share": row["share_pct"],
            "p50": row["p50"],
            "p85": row["p85"],
        }
        for row in now["by_type"]
    ]
    batch = now["batch"]
    batch_section = section(
        "batch",
        _("Batch and publication window"),
        [
            kpis(
                [
                    kpi(
                        "deploys",
                        _("Production deploys with cards"),
                        batch["deploys"],
                        "count",
                        previous=before["batch"]["deploys"],
                    ),
                    kpi(
                        "batch_p50",
                        _("Cards per deploy (50th pct)"),
                        batch["size"]["p50"],
                        "count",
                        previous=before["batch"]["size"]["p50"],
                        higher_is_better=False,
                        low_confidence=batch["size"]["low_confidence"],
                    ),
                    kpi(
                        "wait_p50",
                        _("Waiting for publication (50th pct)"),
                        batch["wait"]["p50"],
                        "days",
                        previous=before["batch"]["wait"]["p50"],
                        higher_is_better=False,
                        low_confidence=batch["wait"]["low_confidence"],
                    ),
                ]
            ),
            note(batch["reading"]),
            table(
                [
                    ("deployed_at", _("When"), "datetime"),
                    ("version", _("Version"), "text"),
                    ("service", _("Service"), "text"),
                    ("cards", _("Cards that reached production"), "count"),
                    ("lead_p50", _("Their lead time (50th pct)"), "days"),
                ],
                batch["rows"],
                title=_("Batch × lead time"),
                empty=_("No production deploy with cards in this period."),
            ),
            table(
                [
                    ("card", _("Card"), "card"),
                    (
                        "days",
                        _(
                            "Days in {column}",
                            column=(batch["wait_column"] or {}).get("name") or "-",
                        ),
                        "days",
                    ),
                ],
                [
                    {"card": _card(row["key"], row["title"]), "days": row["days"]}
                    for row in batch["waits"][:20]
                ],
                title=_("Longest waits for publication"),
            ),
        ],
    )

    release = now["release"]
    release_section = section(
        "release",
        _("Deploy is not release"),
        [
            kpis(
                [
                    kpi(
                        "released",
                        _("Cards released to the customers"),
                        len(release["released"]),
                        "count",
                        previous=len(before["release"]["released"]),
                    ),
                    kpi(
                        "deploy_to_release",
                        _("Deploy → release (50th pct)"),
                        release["p50"],
                        "days",
                        previous=before["release"]["p50"],
                        higher_is_better=False,
                        low_confidence=release["low_confidence"],
                    ),
                ]
            ),
            table(
                [
                    ("card", _("Card"), "card"),
                    ("production_at", _("In production"), "datetime"),
                    ("released_at", _("Released"), "datetime"),
                    ("days", _("Days between"), "days"),
                ],
                [
                    {
                        "card": _card(row["key"], row["title"]),
                        "production_at": row["production_at"],
                        "released_at": row["released_at"],
                        "days": row["days"],
                    }
                    for row in release["released"]
                ],
                empty=_("No feature flag released a card in this period."),
            ),
        ],
        description=_(
            "A flag served on to everyone or to a targeted audience in production; a partial "
            "rollout is only shown on the card."
        ),
    )

    deploy_rows = [
        {
            "deployed_at": row["deployed_at"],
            "version": row["version"],
            "environment": row["environment"],
            "result": _("failed") if row["failed"] else _(_RESULT.get(row["result"], "success")),
            "rework": _("yes") if row["rework"] else "",
            "cards": ", ".join(str(k) for k in row["cards"]),
        }
        for row in now["deployments"]
    ]
    sections = [
        section(
            "dora",
            _("DORA metrics"),
            dora_blocks,
            description=_(
                "Production deploys that carried a card of the board: frequency, change lead "
                "time (first commit → production), change failure rate, recovery time and "
                "deployment rework."
            ),
        ),
        *_failure_sections(now),
        e2e_section,
        section(
            "by_type",
            _("Flow by card type"),
            [
                table(
                    [
                        ("type", _("Type"), "text"),
                        ("count", _("Cards"), "count"),
                        ("share", _("Share"), "percent"),
                        ("p50", _("Lead time (50th pct)"), "days"),
                        ("p85", _("Lead time (85th pct)"), "days"),
                    ],
                    type_rows,
                )
            ],
        ),
        batch_section,
        release_section,
        section(
            "deployments",
            _("Production deploys"),
            [
                table(
                    [
                        ("deployed_at", _("When"), "datetime"),
                        ("version", _("Version"), "text"),
                        ("environment", _("Environment"), "text"),
                        ("result", _("Result"), "text"),
                        ("rework", _("Rework"), "text"),
                        ("cards", _("Cards"), "text"),
                    ],
                    deploy_rows,
                    empty=_("No production deploy in this period."),
                )
            ],
        ),
    ]
    return _document(
        "delivery_dora",
        "REP-16",
        _("Delivery and DORA"),
        board.get("name"),
        request,
        _board_scope(board),
        sections,
    )


DELIVERY_TEMPLATES: tuple[Template, ...] = (
    Template(
        "delivery_dora",
        "REP-16",
        N_("Delivery and DORA"),
        N_(
            "The DORA metrics next to the flow: customer lead time from idea to production "
            "split by phase, the flow by card type, batch size and the publication window, "
            "deploy against release, and the production deploys."
        ),
        "board",
        engine.FLAG,
        delivery_report,
    ),
)
