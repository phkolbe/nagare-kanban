"""Security as demand (NGK-136, F4 of the DevOps plan, DVO-15).

A vulnerability a tool finds (``dev.nagare.ext.vulnerability.found``) becomes a card in the
project's Backlog, with the service class and the fix deadline of its severity, once per
finding: the same CVE in the same package and repository is one card, whatever tool told
it (Paulo, 10/12/2026; without a CVE, the rule and file — a code finding). "Fixed"
(``.fixed``, or a scan that no longer lists it) proposes the delivery. The **fix SLA** is
read as the SLE: from the finding to the fix (or the card's delivery, whichever comes
first) against the days of its severity.

Paulo's decisions of 10/12/2026 (``decisoes-nagare`` §15): the map is per project
(:mod:`.demand`), by default critical = expedite in 2 days, high = fixed date in 7,
medium = standard in 30, low = standard in 90; each severity says whether it becomes a
card, by default low and info only count; the project is the one listing the repository,
else the product's default.

Behind the ``devops_security_demand`` flag (Enterprise).
"""

from __future__ import annotations

from collections import defaultdict
from datetime import timedelta
from typing import Any

from sqlalchemy import or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from ..db import new_id, parse_iso, seconds_between, utcnow
from ..errors import NotFound
from ..models import (
    SEVERITIES,
    Card,
    CardLink,
    DevopsEventCard,
    DevopsProjectSettings,
    SecurityFinding,
    as_dict,
)
from ..texts import _
from . import demand
from .canonical import Normalized, finding_key

__all__ = ["FLAG", "card_finding", "finding_out", "list_findings", "on_event", "sla_metrics"]

FLAG = "devops_security_demand"
#: The card types a security card prefers, in order (the first the product has).
SECURITY_TYPES = ("security", "seguranca", "segurança", "risk", "risco", "compliance")
_DAY = 86400.0


async def _flag(s: AsyncSession, product: str) -> bool:
    from .waits import _flag as flag_on

    return await flag_on(s, product, FLAG)


def _tool(n: Normalized, integration: dict[str, Any]) -> str:
    return (n.scanner or integration.get("source") or "tool")[:40]


def _state_of(sources: dict[str, Any]) -> str:
    states = [
        (value.get("state") if isinstance(value, dict) else value) for value in sources.values()
    ]
    if any(state == "open" for state in states):
        return "open"
    if any(state == "fixed" for state in states):
        return "fixed"
    return "dismissed" if states else "open"


async def _attach(
    s: AsyncSession,
    product: str,
    finding: SecurityFinding,
    card_id: str,
    event_row_id: str | None,
    at: str,
) -> None:
    if event_row_id and not await s.get(DevopsEventCard, (event_row_id, card_id)):
        s.add(DevopsEventCard(event_id=event_row_id, card_id=card_id))
    link = await s.scalar(
        select(CardLink).where(
            CardLink.card_id == card_id,
            CardLink.kind == "vulnerability",
            CardLink.external_id == finding.finding_key[:300],
        )
    )
    if link is None:
        s.add(
            CardLink(
                id=new_id(),
                product_id=product,
                card_id=card_id,
                kind="vulnerability",
                external_id=finding.finding_key[:300],
                title=finding.title,
                url=finding.url,
                state=finding.state,
                first_seen_at=at,
                last_event_at=at,
                last_event_id=event_row_id,
            )
        )
    else:
        link.state = finding.state
        if at >= link.last_event_at:
            link.last_event_at = at
            link.last_event_id = event_row_id or link.last_event_id


def _title(finding: SecurityFinding) -> str:
    what = finding.identifier or finding.rule or finding.title or "?"
    where = finding.package or finding.file
    label = {
        "critical": _("critical"),
        "high": _("high"),
        "medium": _("medium"),
        "low": _("low"),
        "info": _("info"),
    }[finding.severity]
    if where:
        return _(
            "Vulnerability ({severity}): {what} in {where}", severity=label, what=what, where=where
        )
    return _("Vulnerability ({severity}): {what}", severity=label, what=what)


def _description(finding: SecurityFinding, n: Normalized, tool: str) -> str:
    lines = [_("Found by {tool}.", tool=tool)]
    if finding.title and finding.title != finding.identifier:
        lines.append(finding.title)
    if finding.repository:
        lines.append(_("Repository: {repo}", repo=finding.repository))
    if finding.package:
        version = f" {n.package_version}" if n.package_version else ""
        lines.append(_("Package: {package}", package=f"{finding.package}{version}"))
    if n.fixed_version:
        lines.append(_("Fixed in: {version}", version=n.fixed_version))
    if finding.file:
        lines.append(_("File: {file}", file=finding.file))
    if finding.sla_days:
        lines.append(_("Fix deadline: {days} days", days=finding.sla_days))
    if finding.url:
        lines.append(finding.url)
    return "\n".join(lines)


async def on_event(
    s: AsyncSession,
    n: Normalized,
    event_row_id: str,
    named_cards: list[str],
    product: str,
    integration: dict[str, Any],
) -> None:
    """A finding found, fixed or dismissed, or a whole scan (DVO-15)."""
    if n.kind not in ("vulnerability", "scan") or not await _flag(s, product):
        return
    tool = _tool(n, integration)
    if n.kind == "scan":
        await _scanned(s, n, event_row_id, product, tool, integration)
        return
    key = finding_key(n)
    finding = await s.scalar(
        select(SecurityFinding).where(
            SecurityFinding.product_id == product, SecurityFinding.finding_key == key
        )
    )
    if n.base.endswith((".fixed", ".dismissed")):
        if finding is None:
            return
        state = "fixed" if n.base.endswith(".fixed") else "dismissed"
        await _closed(s, finding, tool, state, n.time, event_row_id, product, integration)
        return
    await _found(s, n, finding, key, tool, event_row_id, named_cards, product, integration)


async def _found(
    s: AsyncSession,
    n: Normalized,
    finding: SecurityFinding | None,
    key: str,
    tool: str,
    event_row_id: str,
    named_cards: list[str],
    product: str,
    integration: dict[str, Any],
) -> None:
    now = utcnow()
    entry = {"state": "open", "target": n.target, "at": n.time}
    reopened = False
    if finding is None:
        project_id = await demand.project_for_repository(s, product, n.repository)
        if project_id is None and named_cards:
            project_id = await demand.project_of_cards(s, named_cards)
        settings = await demand.load(s, project_id) if project_id else None
        severity = n.severity or "medium"
        rule = (settings or demand.effective(None, ""))["security_map"][severity]
        finding = SecurityFinding(
            id=new_id(),
            product_id=product,
            finding_key=key,
            identifier=n.identifier,
            package=n.package,
            repository=n.repository,
            rule=n.rule,
            file=n.file,
            title=(n.title or n.identifier or n.rule or key)[:2000],
            url=n.url,
            severity=severity,
            state="open",
            sources={tool: entry},
            found_at=n.time,
            sla_days=rule["days"],
            service_class=rule["service_class"],
            project_id=project_id,
            created_at=now,
            updated_at=now,
        )
        s.add(finding)
    else:
        sources = dict(finding.sources or {})
        was = finding.state
        sources[tool] = entry
        finding.sources = sources
        if demand.severity_rank(n.severity) < demand.severity_rank(finding.severity):
            finding.severity = n.severity or finding.severity
        finding.url = finding.url or n.url
        if was != "open":
            # Back after the fix: a new exposure, with its own clock.
            reopened = True
            finding.state = "open"
            finding.fixed_at = None
            finding.found_at = n.time
        elif n.time < finding.found_at:
            finding.found_at = n.time
        finding.updated_at = now
    await s.flush()
    for card_id in named_cards:
        await _attach(s, product, finding, card_id, event_row_id, n.time)
    card = as_dict(await s.get(Card, finding.card_id)) if finding.card_id else None
    if card and not card.get("archived") and not (reopened and card.get("delivered_at")):
        await _attach(s, product, finding, card["id"], event_row_id, n.time)
        await s.commit()
        return
    finding.card_id = None
    await s.commit()
    await _make_card(s, finding.id, n, tool, event_row_id, product, integration)


async def _make_card(
    s: AsyncSession,
    finding_id: str,
    n: Normalized,
    tool: str,
    event_row_id: str,
    product: str,
    integration: dict[str, Any],
) -> None:
    from .failure import _locale_of

    finding = await s.get(SecurityFinding, finding_id)
    if finding is None or not finding.project_id:
        return
    settings = await demand.load(s, finding.project_id)
    rule = settings["security_map"][finding.severity]
    if not settings["security_enabled"] or not rule["card"]:
        return
    place = await demand.board_and_column(
        s,
        product,
        finding.project_id,
        settings["security_board_id"],
        settings["security_column_id"],
    )
    if place is None:
        return
    board, column = place
    due = None
    if rule["service_class"] == "fixed_date" and rule["days"]:
        moment = parse_iso(finding.found_at)
        if moment is not None:
            due = (moment + timedelta(days=int(rule["days"]))).date().isoformat()
    await _locale_of(s, integration)
    title, description = _title(finding), _description(finding, n, tool)
    project_id, severity = finding.project_id, finding.severity
    created = await demand.make_card(
        s,
        product,
        actor_name=integration.get("name") or tool,
        board=board,
        column=column,
        project_id=project_id,
        title=title,
        description=description,
        service_class=rule["service_class"],
        demand_type="maintenance",
        value_area_choices=SECURITY_TYPES,
        due_date=due,
        tags=["security", f"severity:{severity}"],
        on_top=rule["service_class"] == "expedite",
    )
    finding = await s.get(SecurityFinding, finding_id)
    if created is None or finding is None:
        return
    finding.card_id = created["id"]
    await _attach(s, product, finding, created["id"], event_row_id, n.time)
    await s.commit()


async def _closed(
    s: AsyncSession,
    finding: SecurityFinding,
    tool: str,
    state: str,
    at: str,
    event_row_id: str | None,
    product: str,
    integration: dict[str, Any],
) -> None:
    from ..routers.cards import board_columns, delivery_column
    from .rules import _open_proposal

    sources = dict(finding.sources or {})
    previous = sources.get(tool) if isinstance(sources.get(tool), dict) else {}
    sources[tool] = {**(previous or {}), "state": state, "at": at}
    finding.sources = sources
    finding.updated_at = utcnow()
    was = finding.state
    finding.state = _state_of(sources)
    if finding.state != "open" and was == "open":
        finding.fixed_at = max(at, finding.found_at)
    card_id = finding.card_id
    if card_id:
        await _attach(s, product, finding, card_id, event_row_id, at)
    await s.commit()
    if not card_id or finding.state == "open" or was != "open":
        return
    card = as_dict(await s.get(Card, card_id))
    if not card or card.get("delivered_at") or card.get("archived"):
        return
    columns = await board_columns(s, card["board_id"])
    target = delivery_column(columns)
    if target is None or target["id"] == card["column_id"]:
        return
    from .failure import _locale_of

    await _locale_of(s, integration)
    reason = (
        _("Vulnerability fixed in {tool}: ready to deliver", tool=tool)
        if finding.state == "fixed"
        else _("Vulnerability dismissed in {tool}: ready to deliver", tool=tool)
    )
    await _open_proposal(s, card, target["id"], "forward", None, event_row_id, reason)


async def _scanned(
    s: AsyncSession,
    n: Normalized,
    event_row_id: str,
    product: str,
    tool: str,
    integration: dict[str, Any],
) -> None:
    """A whole scan of one target: the tool's open findings of that repository and target
    that the scan did not list again are fixed."""
    present = set(n.present)
    repo = (n.repository or "").strip().lower()
    rows = (
        await s.scalars(
            select(SecurityFinding).where(
                SecurityFinding.product_id == product, SecurityFinding.state == "open"
            )
        )
    ).all()
    for finding in rows:
        entry = (finding.sources or {}).get(tool)
        if not isinstance(entry, dict) or entry.get("state") != "open":
            continue
        if (finding.repository or "").strip().lower() != repo:
            continue
        if (entry.get("target") or None) != (n.target or None):
            continue
        if finding.finding_key in present or (entry.get("at") or "") > n.time:
            continue
        await _closed(s, finding, tool, "fixed", n.time, event_row_id, product, integration)


# ---------------------------------------------------------------------------
# reading: the finding, the list and the fix SLA
# ---------------------------------------------------------------------------


def _clock(finding: dict[str, Any], delivered_at: str | None, now: str) -> tuple[float, str | None]:
    """Days from the finding to the fix (or the delivery, whichever first; open: now)."""
    end = finding.get("fixed_at")
    if delivered_at and (end is None or delivered_at < end):
        end = delivered_at
    seconds = seconds_between(finding["found_at"], end or now) or 0.0
    return max(0.0, seconds) / _DAY, end


def finding_out(
    finding: dict[str, Any], card: dict[str, Any] | None, now: str | None = None
) -> dict[str, Any]:
    now = now or utcnow()
    days, closed_at = _clock(finding, (card or {}).get("delivered_at"), now)
    sla = finding.get("sla_days")
    return {
        "id": finding["id"],
        "key": finding["finding_key"],
        "identifier": finding.get("identifier"),
        "package": finding.get("package"),
        "repository": finding.get("repository"),
        "rule": finding.get("rule"),
        "file": finding.get("file"),
        "title": finding.get("title"),
        "url": finding.get("url"),
        "severity": finding["severity"],
        "state": finding["state"],
        "tools": sorted((finding.get("sources") or {}).keys()),
        "found_at": finding["found_at"],
        "fixed_at": finding.get("fixed_at"),
        "closed_at": closed_at,
        "project_id": finding.get("project_id"),
        "service_class": finding.get("service_class"),
        "card": {"id": card["id"], "key": card["key"], "title": card["title"]} if card else None,
        "sla": {
            "days": sla,
            "age_days": round(days, 2),
            "percent": round(days / sla * 100, 1) if sla else None,
            "breached": bool(sla and days > sla),
            "due_at": (parse_iso(finding["found_at"]) + timedelta(days=sla)).strftime(
                "%Y-%m-%dT%H:%M:%SZ"
            )
            if sla and parse_iso(finding["found_at"])
            else None,
        },
    }


async def _cards(s: AsyncSession, ids: list[str]) -> dict[str, dict[str, Any]]:
    if not ids:
        return {}
    rows = await s.scalars(select(Card).where(Card.id.in_(ids)))
    return {row.id: as_dict(row) or {} for row in rows}


async def card_finding(s: AsyncSession, card_id: str) -> dict[str, Any] | None:
    row = await s.scalar(select(SecurityFinding).where(SecurityFinding.card_id == card_id))
    if row is None:
        return None
    card = as_dict(await s.get(Card, card_id))
    return finding_out(as_dict(row) or {}, card)


async def _board_projects(s: AsyncSession, board_id: str) -> set[str]:
    """The projects a board shows findings of: those with cards on it, and those whose
    security cards are born on it."""
    found = {
        str(pid)
        for pid in await s.scalars(
            select(Card.project_id).where(Card.board_id == board_id, Card.project_id.is_not(None))
        )
        if pid
    }
    found |= {
        str(pid)
        for pid in await s.scalars(
            select(DevopsProjectSettings.project_id).where(
                DevopsProjectSettings.security_board_id == board_id
            )
        )
    }
    return found


async def list_findings(
    s: AsyncSession,
    product: str,
    *,
    state: str | None = None,
    severity: str | None = None,
    project_id: str | None = None,
    board_id: str | None = None,
    limit: int | None = None,
    offset: int = 0,
) -> dict[str, Any]:
    query = select(SecurityFinding).where(SecurityFinding.product_id == product)
    if state:
        query = query.where(SecurityFinding.state == state)
    if severity:
        query = query.where(SecurityFinding.severity == severity)
    if project_id:
        query = query.where(SecurityFinding.project_id == project_id)
    if board_id:
        projects = await _board_projects(s, board_id)
        on_board = select(Card.id).where(Card.board_id == board_id)
        query = query.where(
            or_(SecurityFinding.project_id.in_(projects), SecurityFinding.card_id.in_(on_board))
        )
    rows = [
        as_dict(row) or {}
        for row in await s.scalars(
            query.order_by(SecurityFinding.found_at.desc(), SecurityFinding.id.desc())
        )
    ]
    total = len(rows)
    page = rows[offset : offset + limit] if limit else rows[offset:]
    cards = await _cards(s, [r["card_id"] for r in page if r.get("card_id")])
    now = utcnow()
    return {
        "items": [finding_out(r, cards.get(r.get("card_id") or ""), now) for r in page],
        "total": total,
        "has_more": bool(limit) and offset + len(page) < total,
    }


def _percentile(values: list[float], pct: float) -> float | None:
    from ..flow.metrics import percentile

    return percentile(values, pct)


async def sla_metrics(
    s: AsyncSession,
    product: str,
    *,
    board_id: str | None,
    project_id: str | None,
    start: str,
    end: str,
) -> dict[str, Any]:
    """The fix SLA read as the SLE, per severity: of the findings closed in the period,
    how many within the deadline (and P50/P85 of the days); of the open ones now, how
    many past it; the open ones nearest to (or past) their deadline first."""
    listed = await list_findings(s, product, board_id=board_id, project_id=project_id)
    now = utcnow()
    per: dict[str, dict[str, Any]] = {
        name: {"found": 0, "closed": 0, "in_sla": 0, "open": 0, "overdue": 0, "days": []}
        for name in SEVERITIES
    }
    sla_days: dict[str, set[int]] = defaultdict(set)
    open_items = []
    for item in listed["items"]:
        bucket = per[item["severity"]]
        if item["sla"]["days"]:
            sla_days[item["severity"]].add(int(item["sla"]["days"]))
        if start <= item["found_at"] <= end:
            bucket["found"] += 1
        closed = item["closed_at"]
        if closed and start <= closed <= end:
            bucket["closed"] += 1
            bucket["days"].append(item["sla"]["age_days"])
            if not item["sla"]["breached"]:
                bucket["in_sla"] += 1
        if not closed:
            bucket["open"] += 1
            bucket["overdue"] += 1 if item["sla"]["breached"] else 0
            open_items.append(item)
    rows = []
    for name in SEVERITIES:
        bucket = per[name]
        days = bucket.pop("days")
        rows.append(
            {
                "severity": name,
                "sla_days": sorted(sla_days[name]),
                **bucket,
                "in_sla_rate": round(bucket["in_sla"] / bucket["closed"] * 100, 1)
                if bucket["closed"]
                else None,
                "p50_days": None if not days else round(_percentile(days, 50) or 0, 2),
                "p85_days": None if not days else round(_percentile(days, 85) or 0, 2),
            }
        )
    open_items.sort(key=lambda item: -(item["sla"]["percent"] or 0))
    closed_total = sum(r["closed"] for r in rows)
    in_sla_total = sum(r["in_sla"] for r in rows)
    return {
        "from": start,
        "to": end,
        "generated_at": now,
        "by_severity": rows,
        "found": sum(r["found"] for r in rows),
        "closed": closed_total,
        "in_sla": in_sla_total,
        "in_sla_rate": round(in_sla_total / closed_total * 100, 1) if closed_total else None,
        "open": sum(r["open"] for r in rows),
        "overdue": sum(r["overdue"] for r in rows),
        "open_items": open_items[:20],
        "small_sample": closed_total < 8,
    }


async def get_finding(s: AsyncSession, product: str, finding_id: str) -> dict[str, Any]:
    row = await s.get(SecurityFinding, finding_id)
    if row is None or row.product_id != product:
        raise NotFound("Finding", finding_id, code="finding_not_found")
    card = as_dict(await s.get(Card, row.card_id)) if row.card_id else None
    return finding_out(as_dict(row) or {}, card)
