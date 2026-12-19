"""REP-18 Upstream: triage and discard (NGK-150, UP8, 18/12/2026).

The discard and abort rates of the period against the previous one, the reasons grouped,
the cards that left the board with their reason, and today's triage of the upstream
options by CD3 (cost of delay ÷ duration).
"""

from __future__ import annotations

from typing import Any

from sqlalchemy.ext.asyncio import AsyncSession

from ..texts import N_, _
from ..upstream import EXIT_LABELS, FLAG, discard_stats, triage
from .documento import kpi, kpis, note, section, table
from .modelos import ReportRequest, Template, _board, _board_scope, _card, _document

__all__ = ["UPSTREAM_TEMPLATES"]


async def upstream_report(s: AsyncSession, request: ReportRequest) -> dict[str, Any]:
    board = await _board(s, request)
    start, end = request.period.window
    previous_start, previous_end = request.period.previous_window
    now = await discard_stats(s, board, start, end, project_id=request.project_id)
    before = await discard_stats(
        s, board, previous_start, previous_end, project_id=request.project_id
    )
    ranking = await triage(s, board)
    money = ranking["mode"] == "money"

    figures = kpis(
        [
            kpi(
                "discard_rate",
                _("Discard rate (upstream)"),
                now["discard_rate_pct"],
                "percent",
                previous=before["discard_rate_pct"],
                low_confidence=bool(now["low_confidence"]),
                hint=_("Discarded ÷ (discarded + committed) in the period."),
            ),
            kpi(
                "abort_rate",
                _("Abort rate (after commitment)"),
                now["abort_rate_pct"],
                "percent",
                previous=before["abort_rate_pct"],
                higher_is_better=False,
                hint=_("Aborted ÷ (aborted + delivered) in the period."),
            ),
            kpi(
                "discarded", _("Discarded"), now["discarded"], "count", previous=before["discarded"]
            ),
            kpi(
                "committed", _("Committed"), now["committed"], "count", previous=before["committed"]
            ),
            kpi("aborted", _("Aborted"), now["aborted"], "count", previous=before["aborted"]),
        ]
    )
    reasons = [
        {"kind": _(EXIT_LABELS.get(r["kind"], r["kind"])), "reason": r["name"], "count": r["count"]}
        for r in now["reasons"]
    ]
    exits = [
        {
            "card": _card(c["key"], c["title"]),
            "kind": _(EXIT_LABELS.get(c["kind"] or "", c["kind"] or "")),
            "reason": c["reason_name"],
            "note": c["note"] or "",
            "exited_at": c["exited_at"],
        }
        for c in now["cards"]
    ]
    options = [
        {
            "rank": item["rank"],
            "card": _card(item["key"], item["title"]),
            "column": item["column_name"],
            "cod": item["cod"],
            "days": item["duration_days"],
            "cd3": item["cd3"],
        }
        for item in ranking["items"][:20]
    ]
    blocks_rates: list[dict[str, Any]] = [figures]
    if now["low_confidence"]:
        blocks_rates.append(
            note(
                _(
                    "Few options were decided in the period: read the discard rate as a hint, "
                    "not a trend."
                ),
                "warning",
            )
        )
    sections = [
        section(
            "rates",
            _("Discard and abort"),
            blocks_rates,
            _(
                "Discarding upstream is a good, cheap decision; aborting after the commitment "
                "point is the expensive one."
            ),
        ),
        section(
            "reasons",
            _("Reasons"),
            [
                table(
                    [
                        ("kind", _("Exit"), "text"),
                        ("reason", _("Reason"), "text"),
                        ("count", _("Cards"), "count"),
                    ],
                    reasons,
                    empty=_("No card left the board with a reason in this period."),
                )
            ],
        ),
        section(
            "exits",
            _("Cards that left the board"),
            [
                table(
                    [
                        ("card", _("Card"), "card"),
                        ("kind", _("Exit"), "text"),
                        ("reason", _("Reason"), "text"),
                        ("note", _("Note"), "text"),
                        ("exited_at", _("When"), "datetime"),
                    ],
                    exits,
                    empty=_("No card left the board with a reason in this period."),
                )
            ],
        ),
        section(
            "triage",
            _("Triage of the upstream today"),
            [
                table(
                    [
                        ("rank", _("Rank"), "count"),
                        ("card", _("Card"), "card"),
                        ("column", _("Column"), "text"),
                        (
                            "cod",
                            _("Cost of delay per week (money)")
                            if money
                            else _("Cost of delay per week (points)"),
                            "ratio",
                        ),
                        ("days", _("Duration"), "days"),
                        ("cd3", _("CD3"), "ratio"),
                    ],
                    options,
                    empty=_("No open option upstream."),
                )
            ],
            _(
                "CD3 is the cost of delay per week divided by the duration in weeks; the "
                "duration is the board's median lead time for the card's size."
            ),
        ),
    ]
    return _document(
        "upstream_triage",
        "REP-18",
        _("Upstream: triage and discard"),
        board.get("name"),
        request,
        _board_scope(board),
        sections,
    )


UPSTREAM_TEMPLATES: tuple[Template, ...] = (
    Template(
        "upstream_triage",
        "REP-18",
        N_("Upstream: triage and discard"),
        N_(
            "The discard rate upstream and the abort rate after the commitment point, with "
            "the reasons and the cards that left, and the upstream options ranked by CD3."
        ),
        "board",
        FLAG,
        upstream_report,
    ),
)
