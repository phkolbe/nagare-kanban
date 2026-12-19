"""REP-19 Impact report (NGK-206, 19/12/2026; decisões RI1–RI8 of the Nagare).

The screen of the impact report of NGK-201: the same numbers as ``GET /impact-report``
(:func:`backend.app.routers.impact.compute_report`), laid out as a report Document so the
Reports area prints it, exports it and issues it like the other templates (RI1).

* Scope ``boards``: one or more boards (up to 20), the period, an optional change date and
  the load threshold (``bulk_threshold``, 10 by default; 0 turns the filter off, RI4).
* No previous period: the comparison is before against after the change date, so the
  Document's ``previous`` is ``None``.
* Issued, never scheduled (RI5): a schedule runs week by week or month by month and the
  change date would fall outside the period.
* Nothing names a card or a person (the report is built to be published, NGK-202).
"""

from __future__ import annotations

from datetime import date
from typing import Any

from sqlalchemy.ext.asyncio import AsyncSession

from ..errors import BadRequest
from ..flow.impact import DEFAULT_BULK_THRESHOLD
from ..routers.impact import board_ids, compute_report
from ..texts import N_, _, num
from .documento import bars, kpi, kpis, note, section, table
from .modelos import ReportRequest, Template, _document

__all__ = ["IMPACT_TEMPLATES", "bulk_threshold_of"]

#: The largest load threshold the screen accepts (as ``GET /impact-report``).
MAX_BULK_THRESHOLD = 10000


def bulk_threshold_of(value: Any) -> int:
    """The load threshold asked (``options["bulk_threshold"]``), 10 when not given."""
    if value is None or str(value).strip() == "":
        return DEFAULT_BULK_THRESHOLD
    try:
        number = int(str(value).strip())
    except ValueError:
        number = -1
    if not 0 <= number <= MAX_BULK_THRESHOLD:
        raise BadRequest(
            f"bulk_threshold: a whole number from 0 to {MAX_BULK_THRESHOLD}.",
            code="report_bad_bulk_threshold",
            details={"bulk_threshold": value},
        )
    return number


def _minute(value: str) -> str:
    """``2026-12-19T02:11`` (UTC) as an instant the screen formats."""
    return f"{value}:00Z"


_KINDS = {"queue": N_("Queue"), "activity": N_("Activity"), "envelope": N_("Envelope")}


def _kind(kind: str | None) -> str:
    return _(_KINDS[kind]) if kind in _KINDS else "—"


def _subtitle(names: list[str]) -> str:
    if len(names) <= 3:
        return " · ".join(names)
    return _("{names} and {more} more", names=" · ".join(names[:3]), more=len(names) - 3)


def _summary(overall: dict[str, Any], change: bool) -> dict[str, Any]:
    deliveries = overall.get("deliveries") or {}
    sle = overall.get("sle") or {}
    system = (overall.get("lead_time") or {}).get("system") or {}
    flow = overall.get("throughput") or {}
    wip = overall.get("wip") or {}
    failure = overall.get("failure_demand") or {}
    items = [
        kpi(
            "counted",
            _("Deliveries counted"),
            deliveries.get("counted"),
            "count",
            compare=False,
            hint=_(
                "{counted} of {total} deliveries in the period; {left_out} left out because "
                "their dates came from a load.",
                counted=deliveries.get("counted") or 0,
                total=deliveries.get("total") or 0,
                left_out=deliveries.get("left_out") or 0,
            )
            if deliveries.get("left_out")
            else _(
                "Every delivery in the period has trustworthy dates ({total}).",
                total=deliveries.get("total") or 0,
            ),
        ),
        kpi(
            "sle_pct",
            _("SLE met"),
            sle.get("pct"),
            "percent",
            compare=False,
            higher_is_better=True,
            hint=_(
                "{within} of {of} deliveries within the board's SLE, counted from the commitment.",
                within=sle.get("within") or 0,
                of=sle.get("of") or 0,
            ),
        ),
        kpi(
            "system_p85",
            _("System lead time (P85)"),
            system.get("p85_days"),
            "days",
            compare=False,
            low_confidence=bool(system.get("low_confidence")),
            hint=_("From the commitment to the delivery: 85% of the deliveries took this or less."),
        ),
    ]
    before, after = flow.get("before"), flow.get("after")
    if change and before and after:
        items.append(
            kpi(
                "throughput_after",
                _("Throughput after the change"),
                after.get("per_week"),
                "cards/week",
                previous=before.get("per_week"),
                higher_is_better=True,
                hint=_("Deliveries per week after the change date, against before it."),
            )
        )
    else:
        items.append(
            kpi(
                "throughput",
                _("Throughput"),
                flow.get("per_week"),
                "cards/week",
                compare=False,
                hint=_("Deliveries counted per week in the period."),
            )
        )
    items += [
        kpi(
            "wip",
            _("Work in progress"),
            wip.get("count"),
            "count",
            compare=False,
            hint=_(
                "At the end of the period: {over} above the SLE; the oldest is {days} days old.",
                over=wip.get("over_sle") or 0,
                days=num(wip.get("oldest_days") or 0, 1),
            ),
        ),
        kpi(
            "failure_pct",
            _("Failure demand"),
            failure.get("pct"),
            "percent",
            compare=False,
            higher_is_better=False,
            hint=_(
                "{failure} of {of} deliveries fixed something that failed.",
                failure=failure.get("failure") or 0,
                of=failure.get("of") or 0,
            ),
        ),
    ]
    blocks: list[dict[str, Any]] = [kpis(items)]
    left_out = int(deliveries.get("left_out") or 0)
    if left_out:
        blocks.append(
            note(
                _(
                    "{left_out} of {total} deliveries were left out because their dates came "
                    "from a load: see “What was left out”.",
                    left_out=left_out,
                    total=deliveries.get("total") or 0,
                ),
                "warning",
            )
        )
    if not deliveries.get("counted"):
        blocks.append(note(_("No delivery with trustworthy dates in this period."), "warning"))
    return section(
        "summary",
        _("In short"),
        blocks,
        _(
            "Only deliveries with trustworthy dates count. The SLE counts from the commitment, "
            "like the SLE warning."
        ),
    )


def _change(report: dict[str, Any], names: dict[str, str]) -> dict[str, Any]:
    flow = (report.get("all") or {}).get("throughput") or {}
    before, after = flow.get("before") or {}, flow.get("after") or {}
    blocks: list[dict[str, Any]] = [
        bars(
            [
                {
                    "label": _("Before the change"),
                    "value": before.get("per_week") or 0,
                    "note": _(
                        "{n} in {days} days",
                        n=before.get("delivered") or 0,
                        days=num(before.get("days") or 0, 0),
                    ),
                },
                {
                    "label": _("After the change"),
                    "value": after.get("per_week") or 0,
                    "note": _(
                        "{n} in {days} days",
                        n=after.get("delivered") or 0,
                        days=num(after.get("days") or 0, 0),
                    ),
                },
            ],
            title=_("Deliveries per week"),
            unit="cards/week",
        ),
    ]
    boards = report.get("boards") or []
    # One board: the bars and the throughput figure already say it all; several: board by board.
    if len(boards) > 1:
        rows = [_change_row(names[b["board_id"]], b.get("throughput") or {}) for b in boards]
        rows.append(_change_row(_("All boards"), flow))
        blocks.append(
            table(
                [
                    ("board", _("Board"), "text"),
                    ("before", _("Delivered before"), "count"),
                    ("before_week", _("Per week before"), "cards/week"),
                    ("after", _("Delivered after"), "count"),
                    ("after_week", _("Per week after"), "cards/week"),
                    ("change_pct", _("Change (%)"), "percent"),
                ],
                rows,
            )
        )
    return section(
        "change",
        _("Before and after the change"),
        blocks,
        _("Throughput of the counted deliveries before and after the change date."),
    )


def _change_row(name: str, flow: dict[str, Any]) -> dict[str, Any]:
    before, after = flow.get("before") or {}, flow.get("after") or {}
    return {
        "board": name,
        "before": before.get("delivered"),
        "before_week": before.get("per_week"),
        "after": after.get("delivered"),
        "after_week": after.get("per_week"),
        "change_pct": flow.get("change_pct"),
    }


def _lead_time(report: dict[str, Any], names: dict[str, str]) -> dict[str, Any]:
    columns = [
        ("board", _("Board"), "text"),
        ("kind", _("Kind"), "text"),
        ("n", _("Deliveries"), "count"),
        ("p50", _("P50"), "days"),
        ("p85", _("P85"), "days"),
        ("mean", _("Mean"), "days"),
    ]
    scopes = [(names[b["board_id"]], b) for b in report.get("boards") or []]
    if len(scopes) > 1:
        scopes.append((_("All boards"), report.get("all") or {}))
    rows = []
    for name, data in scopes:
        lead = data.get("lead_time") or {}
        for key, label in (
            ("system", _("System lead time")),
            ("customer", _("Customer lead time")),
        ):
            stats = lead.get(key) or {}
            rows.append(
                {
                    "board": name,
                    "kind": label,
                    "n": stats.get("n"),
                    "p50": stats.get("p50_days"),
                    "p85": stats.get("p85_days"),
                    "mean": stats.get("mean_days"),
                }
            )
    if len(scopes) == 1:
        columns = columns[1:]
    return section(
        "lead_time",
        _("How long it takes"),
        [table(columns, rows)],
        _(
            "The system lead time runs from the commitment to the delivery; the customer's, "
            "from the card's creation."
        ),
    )


def _waiting(report: dict[str, Any], names: dict[str, str]) -> dict[str, Any]:
    boards = report.get("boards") or []
    blocks: list[dict[str, Any]] = []
    for board in boards:
        title = names[board["board_id"]] if len(boards) > 1 else None
        columns = board.get("time_in_column") or []
        blocks.append(
            bars(
                [{"label": c["column"], "value": c.get("mean_days") or 0} for c in columns],
                title=title or _("Mean time per column"),
                unit="days",
                empty=_("No delivery with trustworthy dates in this period."),
            )
        )
        blocks.append(
            table(
                [
                    ("column", _("Column"), "text"),
                    ("kind", _("Kind"), "text"),
                    ("cards", _("Cards"), "count"),
                    ("mean_days", _("Mean time"), "days"),
                    ("share_pct", _("Share of the time"), "percent"),
                ],
                [
                    {
                        "column": c["column"]
                        + (" · " + _("commitment point") if c.get("is_commitment_point") else ""),
                        "kind": _kind(c.get("kind")),
                        "cards": c.get("cards"),
                        "mean_days": c.get("mean_days"),
                        "share_pct": c.get("share_pct"),
                    }
                    for c in columns
                ],
                empty=_("No delivery with trustworthy dates in this period."),
            )
        )
    return section(
        "waiting",
        _("Where the work waits"),
        blocks,
        _(
            "Mean time the counted deliveries spent in each column before leaving the board, "
            "and its share of the whole time."
        ),
    )


def _boards(report: dict[str, Any], names: dict[str, str]) -> dict[str, Any]:
    rows = []
    for board in report.get("boards") or []:
        deliveries = board.get("deliveries") or {}
        sle = board.get("sle") or {}
        lead = board.get("lead_time") or {}
        rows.append(
            {
                "board": names[board["board_id"]],
                "counted": deliveries.get("counted"),
                "left_out": deliveries.get("left_out"),
                "sle_days": sle.get("days"),
                "sle_pct": sle.get("pct"),
                "system_p85": (lead.get("system") or {}).get("p85_days"),
                "customer_p85": (lead.get("customer") or {}).get("p85_days"),
                "per_week": (board.get("throughput") or {}).get("per_week"),
                "failure_pct": (board.get("failure_demand") or {}).get("pct"),
            }
        )
    return section(
        "boards",
        _("By board"),
        [
            table(
                [
                    ("board", _("Board"), "text"),
                    ("counted", _("Deliveries counted"), "count"),
                    ("left_out", _("Left out"), "count"),
                    ("sle_days", _("SLE (days)"), "count"),
                    ("sle_pct", _("SLE met"), "percent"),
                    ("system_p85", _("System lead time (P85)"), "days"),
                    ("customer_p85", _("Customer lead time (P85)"), "days"),
                    ("per_week", _("Throughput"), "cards/week"),
                    ("failure_pct", _("Failure demand"), "percent"),
                ],
                rows,
            )
        ],
    )


def _wip(report: dict[str, Any], names: dict[str, str]) -> dict[str, Any]:
    rows = []
    for board in report.get("boards") or []:
        wip = board.get("wip") or {}
        rows.append(
            {
                "board": names[board["board_id"]],
                "count": wip.get("count"),
                "oldest": wip.get("oldest_days"),
                "p50": wip.get("p50_age_days"),
                "p85": wip.get("p85_age_days"),
                "over_sle": wip.get("over_sle"),
            }
        )
    columns = [
        ("board", _("Board"), "text"),
        ("count", _("In progress"), "count"),
        ("oldest", _("Oldest"), "days"),
        ("p50", _("Age (P50)"), "days"),
        ("p85", _("Age (P85)"), "days"),
        ("over_sle", _("Above the SLE"), "count"),
    ]
    return section(
        "wip",
        _("Age of the work in progress"),
        [table(columns if len(rows) > 1 else columns[1:], rows)],
        _("The cards committed and not yet delivered at the end of the period, by age."),
    )


def _left_out(report: dict[str, Any], names: dict[str, str], threshold: int) -> dict[str, Any]:
    rows = []
    corrected = kept = 0
    for board in report.get("boards") or []:
        deliveries = board.get("deliveries") or {}
        corrected += int(deliveries.get("corrected_cards") or 0)
        kept += int(deliveries.get("round_minutes_kept") or 0)
        for minute in deliveries.get("bulk_minutes") or []:
            rows.append(
                {
                    "board": names[board["board_id"]],
                    "minute": _minute(minute["minute"]),
                    "movements": minute.get("movements"),
                    "deliveries": minute.get("deliveries"),
                }
            )
    if threshold == 0:
        rule = _("The load filter is off: every delivery in the period counts.")
    else:
        rule = _(
            "A delivery is left out when its commitment or its delivery fell in a minute with "
            "{n} or more movements on the board: a load, whose dates say when it ran, not when "
            "the work happened. Minutes where every movement has zero seconds (dates written "
            "by hand) and cards corrected through the real-dates route still count. Change "
            "the limit under “Advanced”.",
            n=threshold,
        )
    blocks = [note(rule)]
    if corrected or kept:
        blocks.append(
            note(
                _(
                    "Kept in: {corrected} cards with corrected dates and {kept} minutes written "
                    "by hand.",
                    corrected=corrected,
                    kept=kept,
                )
            )
        )
    blocks.append(
        table(
            [
                ("board", _("Board"), "text"),
                ("minute", _("Minute"), "datetime"),
                ("movements", _("Movements"), "count"),
                ("deliveries", _("Deliveries left out"), "count"),
            ],
            rows,
            empty=_("Nothing was left out: no load in this period."),
        )
    )
    return section("left_out", _("What was left out"), blocks)


async def impact_document(s: AsyncSession, request: ReportRequest) -> dict[str, Any]:
    ids = request.board_ids or ([request.board_id] if request.board_id else [])
    if not ids:
        raise BadRequest("Choose at least one board.", code="report_board_required")
    threshold = bulk_threshold_of(request.options.get("bulk_threshold"))
    change_date = request.options.get("change_date")
    report = await compute_report(
        s,
        board_ids(ids),
        request.period.start.isoformat(),
        request.period.end.isoformat(),
        change_date,
        threshold,
    )
    names = {b["board_id"]: b.get("board_name") or "—" for b in report.get("boards") or []}
    has_change = bool(report.get("change_date"))
    sections = [_summary(report.get("all") or {}, has_change)]
    if has_change:
        sections.append(_change(report, names))
    sections.append(_lead_time(report, names))
    sections.append(_waiting(report, names))
    if len(names) > 1:
        sections.append(_boards(report, names))
    sections.append(_wip(report, names))
    sections.append(_left_out(report, names, threshold))
    document = _document(
        "impact",
        "REP-19",
        _("Impact report"),
        _subtitle(list(names.values())),
        request,
        {
            "boards": [{"id": board_id, "name": name} for board_id, name in names.items()],
            "change_date": date.fromisoformat(change_date[:10]).isoformat()
            if change_date
            else None,
            "bulk_threshold": threshold,
        },
        sections,
    )
    # The comparison is before against after the change date, never the previous period.
    document["previous"] = None
    return document


IMPACT_TEMPLATES: tuple[Template, ...] = (
    Template(
        "impact",
        "REP-19",
        N_("Impact report"),
        N_(
            "The numbers of a case study for one or more boards: SLE met, lead time, where the "
            "work waits, throughput before and after a change, the age of the work in progress "
            "and the failure demand, only from deliveries with trustworthy dates."
        ),
        "boards",
        "impact_report",
        impact_document,
        schedulable=False,
    ),
)
