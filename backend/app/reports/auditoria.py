"""REP-17 Change trail for audit (NGK-137, DVO-16, 11/12/2026).

Per period or per deploy, every change of the board from the commits to the incidents:
commits, approvals (who), merge, pipeline, deploy (who, when, where), acceptance, delivery,
rework and incidents, read from the append-only ledger (:mod:`..devops.audit`). Each row
carries the ledger entry's sequence number and hash; the report starts by checking the
chain, so it says whether the trail can be trusted.

Read live only (not issued nor scheduled, so it never sits where others read it), by master,
administrators and the people marked as auditors (Paulo, 11/12/2026). Exported as CSV,
Excel, JSON (with the ledger entries, enough to recompute every hash) or printed.
"""

from __future__ import annotations

from typing import Any

from sqlalchemy.ext.asyncio import AsyncSession

from ..db import iso
from ..devops import audit
from ..errors import NotFound
from ..models import PRODUCT_STANDALONE
from ..tenancy import current_product
from ..texts import N_, _
from .documento import kpi, kpis, note, section, table
from .modelos import ReportRequest, Template, _board, _board_scope, _card, _document

__all__ = ["AUDIT_TEMPLATES"]

_STEP_LABEL = {
    "commit": N_("Commits"),
    "approval": N_("Approval"),
    "merge": N_("Merge"),
    "pipeline": N_("Pipeline"),
    "deploy": N_("Deploy"),
    "acceptance": N_("Acceptance"),
    "delivery": N_("Delivery"),
    "rework": N_("Rework"),
    "release": N_("Release"),
    "incident": N_("Incident"),
}
_REASON = {
    "edited": N_("the content no longer matches its hash"),
    "relinked": N_("it does not follow the entry before it"),
    "missing": N_("an entry is missing"),
    "head": N_("the end of the chain does not match its last entry"),
}


def _what(step: str, entry: dict[str, Any]) -> str:
    """One line on what happened, from what the ledger kept."""
    c = entry.get("content") or {}
    s = c.get("summary") or {}
    if step == "commit":
        commits = s.get("commits") or []
        first = (commits[0].get("message") or "").splitlines()[0][:120] if commits else ""
        return _("{count} commits: {first}", count=len(commits), first=first)
    if step == "approval":
        state = s.get("review_state") or str(c.get("type") or "").rsplit(".", 1)[-1]
        title = s.get("title") or s.get("pipeline") or ""
        return f"{state} · {title}".strip(" ·")
    if step == "merge":
        return _("Merged {what}", what=s.get("title") or s.get("number") or "")
    if step == "pipeline":
        return f"{s.get('pipeline') or ''} · {s.get('outcome') or ''}".strip(" ·")
    if step == "deploy":
        return _(
            "{version} ({result})",
            version=c.get("version") or c.get("commit") or "—",
            result=c.get("result") or "",
        )
    if step in ("acceptance", "delivery"):
        return _("Moved to {column}", column=(c.get("to") or {}).get("name") or "")
    if step == "rework":
        rework = c.get("rework") or {}
        return _(
            "Sent back to {column}: {reason}",
            column=(c.get("to") or {}).get("name") or "",
            reason=rework.get("reason") or rework.get("category") or "",
        )
    if step == "release":
        return f"{s.get('flag') or ''} · {s.get('outcome') or ''}".strip(" ·")
    if step == "incident":
        if entry["kind"] == "incident_change":
            return _(
                "{title}: change {state}",
                title=c.get("incident_title") or "",
                state=c.get("state") or "",
            )
        return _(
            "{title} ({severity}, {state})",
            title=c.get("title") or "",
            severity=c.get("severity") or "",
            state=c.get("state") or "",
        )
    return ""


def _where(step: str, entry: dict[str, Any]) -> str:
    c = entry.get("content") or {}
    s = c.get("summary") or {}
    if step == "deploy":
        return " · ".join(str(v) for v in (c.get("environment"), c.get("service")) if v)
    if step == "incident":
        return " · ".join(str(v) for v in (c.get("environment"), c.get("service")) if v)
    if step in ("acceptance", "delivery", "rework"):
        return str((c.get("board") or {}).get("name") or "")
    return " · ".join(
        str(v) for v in (s.get("repository"), s.get("environment"), c.get("source")) if v
    )


def _who(entry: dict[str, Any]) -> str:
    if entry.get("actor"):
        return str(entry["actor"])
    c = entry.get("content") or {}
    return str(c.get("actor") or (c.get("summary") or {}).get("actor") or "")


async def change_audit(s: AsyncSession, request: ReportRequest) -> dict[str, Any]:
    board = await _board(s, request)
    product = str(board.get("product_id") or current_product() or PRODUCT_STANDALONE)
    start, end = request.period.window
    frm, to = iso(start), iso(end)
    deployment_id = (request.options or {}).get("deployment_id")
    check = await audit.check_product(s, product)
    await s.commit()  # the seal and the check are facts of their own

    def read(session: Any) -> dict[str, Any]:
        return audit.trail(
            session.connection(),
            product,
            frm=frm,
            to=to,
            board_id=str(board["id"]),
            deployment_id=deployment_id,
        )

    data = await s.run_sync(read)
    if deployment_id and not data["deployments"]:
        raise NotFound("Deployment", deployment_id, code="deployment_not_found")

    chain_blocks: list[dict[str, Any]] = [
        kpis(
            [
                kpi("entries", _("Entries in the chain"), check["entries"], "count", compare=False),
                kpi("cards", _("Cards in the trail"), len(data["cards"]), "count", compare=False),
                kpi("deploys", _("Deploys"), len(data["deployments"]), "count", compare=False),
            ]
        )
    ]
    if check["ok"]:
        chain_blocks.append(
            note(
                _(
                    "Chain checked now: whole, {count} entries, last hash {hash}.",
                    count=check["entries"],
                    hash=check["last_hash"],
                ),
                "info",
            )
        )
    else:
        for problem in check["problems"]:
            chain_blocks.append(
                note(
                    _(
                        "Chain broken at entry {seq}: {reason}.",
                        seq=problem.get("seq"),
                        reason=_(
                            _REASON.get(str(problem.get("reason")), str(problem.get("reason")))
                        ),
                    ),
                    "warning",
                )
            )
    if check["pending"]:
        chain_blocks.append(note(_("{count} facts still to seal.", count=check["pending"]), "info"))

    rows = []
    for row in data["rows"]:
        entry = row["entry"]
        rows.append(
            {
                "card": _card(row["card"]["key"], row["card"]["title"]),
                "step": _(_STEP_LABEL[row["step"]]),
                "when": row["when"],
                "who": _who(entry),
                "what": _what(row["step"], entry),
                "where": _where(row["step"], entry),
                "seq": entry["seq"],
                "hash": (entry["hash"] or "")[:16],
            }
        )
    deploy_rows = [
        {
            "when": d["occurred_at"],
            "environment": (d["content"] or {}).get("environment"),
            "version": (d["content"] or {}).get("version") or (d["content"] or {}).get("commit"),
            "who": _who(d),
            "result": (d["content"] or {}).get("result"),
            "cards": ", ".join(
                str(c.get("key") or c.get("id")) for c in (d["content"] or {}).get("cards") or []
            ),
            "seq": d["seq"],
            "hash": (d["hash"] or "")[:16],
        }
        for d in data["deployments"]
    ]
    sections = [
        section(
            "chain",
            _("The chain"),
            chain_blocks,
            _(
                "Every fact is written when it happens and sealed in a SHA-256 chain: editing, "
                "removing or reordering an entry shows here."
            ),
        ),
        section(
            "trail",
            _("Change trail"),
            [
                table(
                    [
                        ("card", _("Card"), "card"),
                        ("step", _("Step"), "text"),
                        ("when", _("When"), "datetime"),
                        ("who", _("Who"), "text"),
                        ("what", _("What"), "text"),
                        ("where", _("Where"), "text"),
                        ("seq", _("Entry"), "count"),
                        ("hash", _("Hash"), "text"),
                    ],
                    rows,
                    empty=_("No change in this period."),
                )
            ],
            _(
                "Per card, from the commits to the incidents: approvals, merge, pipeline, "
                "deploy, acceptance and delivery."
            ),
        ),
        section(
            "deployments",
            _("Deploys"),
            [
                table(
                    [
                        ("when", _("When"), "datetime"),
                        ("environment", _("Environment"), "text"),
                        ("version", _("Version"), "text"),
                        ("who", _("Who"), "text"),
                        ("result", _("Result"), "text"),
                        ("cards", _("Cards"), "text"),
                        ("seq", _("Entry"), "count"),
                        ("hash", _("Hash"), "text"),
                    ],
                    deploy_rows,
                    empty=_("No deploy in this period."),
                )
            ],
        ),
        section(
            "how",
            _("How to check it yourself"),
            [note(audit.ALGORITHM, "info")],
            _(
                "The JSON export carries every ledger entry of these cards, with its hash: "
                "recompute them in order and compare."
            ),
        ),
    ]
    document = _document(
        "change_audit",
        "REP-17",
        _("Change trail for audit"),
        board.get("name"),
        request,
        _board_scope(board),
        sections,
    )
    # what an auditor needs to recompute the chain from the file alone
    # every ledger entry of the trail's cards, the ones that are not a step included
    ledger = data["entries"]
    document["ledger"] = {
        "algorithm": audit.ALGORITHM,
        "check": {k: check[k] for k in ("ok", "entries", "last_seq", "last_hash", "problems")},
        "entries": ledger,
    }
    if deployment_id:
        document["params"]["deployment_id"] = deployment_id
    return document


AUDIT_TEMPLATES: tuple[Template, ...] = (
    Template(
        "change_audit",
        "REP-17",
        N_("Change trail for audit"),
        N_(
            "Every change of the board from the commits to the incidents (approvals, "
            "pipeline, deploy with who, when and where, acceptance), per period or per "
            "deploy, from the append-only ledger chained by hash, checked when you open it."
        ),
        "board",
        audit.FLAG,
        change_audit,
        issuable=False,
        auditor_only=True,
    ),
)
