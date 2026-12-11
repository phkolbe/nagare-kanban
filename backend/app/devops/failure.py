"""Failure tied to its cause (NGK-136, F4 of the DevOps plan, DVO-14).

An incident a tool tells about (``incident.detected``/``.reported``) becomes a **failure
demand** card (expedite, demand type failure), tied to the deploy active in that
environment and service when it was detected. The cards that deploy carried are the
incident's **recent changes** (Paulo, 10/12/2026: the list is mechanical, the Nagare makes
no analysis; the person confirms the cause or dismisses each one on the failure card's
Delivery tab). ``incident.resolved`` closes the recovery and proposes the delivery.

Paulo's decisions of 10/12/2026 (``decisoes-nagare`` §15):

* What becomes a card is the project's setting (:mod:`.demand`); by default the incidents
  of a production environment, or of none, of any severity.
* The project is the one of the deploy's cards; without cards, the product's default.
* The card is born in the project's board, in the Backlog (the column is a setting).
* The incident counts as a failed change of that production deploy as soon as it opens,
  and leaves the count when every recent change is dismissed.
* Recovered when the tool says resolved; if the card is delivered first, at the delivery.

Behind the ``devops_failure_demand`` flag (Business). Without it the incident is only a
link and a line on the cards the tool named, as in F1.
"""

from __future__ import annotations

from typing import Any

from sqlalchemy import or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from ..db import new_id, utcnow
from ..errors import BadRequest, NotFound
from ..models import (
    Card,
    CardLink,
    Deployment,
    DevopsEventCard,
    Incident,
    IncidentChange,
    User,
    as_dict,
)
from ..texts import _, effective_locale, set_locale
from . import demand
from .canonical import Normalized

__all__ = [
    "FLAG",
    "card_incidents",
    "counts_as_failure",
    "decide",
    "incident_out",
    "list_incidents",
    "on_event",
]

FLAG = "devops_failure_demand"
#: The card types a failure card prefers, in order (the first the product has).
FAILURE_TYPES = ("defect", "bug", "falha", "defeito", "incident", "incidente")


async def _flag(s: AsyncSession, product: str) -> bool:
    from .waits import _flag as flag_on

    return await flag_on(s, product, FLAG)


async def _attach(
    s: AsyncSession,
    product: str,
    card_id: str,
    incident: Incident,
    event_row_id: str | None,
    state: str,
    at: str,
) -> None:
    """The incident on the card's Delivery tab: the link and the timeline line."""
    if event_row_id and not await s.get(DevopsEventCard, (event_row_id, card_id)):
        s.add(DevopsEventCard(event_id=event_row_id, card_id=card_id))
    link = await s.scalar(
        select(CardLink).where(
            CardLink.card_id == card_id,
            CardLink.kind == "incident",
            CardLink.external_id == incident.external_id[:300],
        )
    )
    if link is None:
        s.add(
            CardLink(
                id=new_id(),
                product_id=product,
                card_id=card_id,
                kind="incident",
                external_id=incident.external_id[:300],
                title=incident.title,
                url=incident.url,
                state=state,
                environment=None,
                first_seen_at=at,
                last_event_at=at,
                last_event_id=event_row_id,
            )
        )
    else:
        link.state = state
        if at >= link.last_event_at:
            link.last_event_at = at
            link.last_event_id = event_row_id or link.last_event_id


async def _active_deployment(
    s: AsyncSession, product: str, environment: str | None, service: str | None, at: str
) -> Deployment | None:
    """The last good deploy before the incident, in its environment (none told: the
    production ones) and service (when the product deploys that service at all)."""
    query = select(Deployment).where(
        Deployment.product_id == product,
        Deployment.result == "success",
        Deployment.deployed_at <= at,
    )
    if environment:
        query = query.where(Deployment.environment_key == environment)
    else:
        production = await demand.production_keys(s, product)
        if not production:
            return None
        query = query.where(Deployment.environment_key.in_(sorted(production)))
    if service:
        named = await s.scalar(
            query.where(Deployment.service == service)
            .order_by(Deployment.deployed_at.desc(), Deployment.id.desc())
            .limit(1)
        )
        if named is not None:
            return named
    return await s.scalar(
        query.order_by(Deployment.deployed_at.desc(), Deployment.id.desc()).limit(1)
    )


async def _locale_of(s: AsyncSession, integration: dict[str, Any]) -> None:
    """The texts written on the card, in the language of whoever made the integration."""
    chosen = None
    if integration.get("created_by"):
        chosen = await s.scalar(select(User.locale).where(User.id == integration["created_by"]))
    set_locale(effective_locale(chosen, "local"))


def _passes(settings: dict[str, Any], incident: Incident, production: set[str]) -> str | None:
    """Why the project's setting keeps this incident from becoming a card, or ``None``."""
    if not settings["failure_enabled"]:
        return "disabled"
    env = incident.environment_key
    if env:
        wanted = settings["failure_environments"]
        allowed = set(wanted) if wanted is not None else production
        if env not in allowed:
            return "environment"
    elif not settings["failure_without_environment"]:
        return "environment"
    floor = settings["failure_min_severity"]
    if floor and demand.severity_rank(incident.severity) > demand.severity_rank(floor):
        return "severity"
    return None


def _description(incident: Incident, deploy: Deployment | None, tool: str) -> str:
    lines = [
        _("Incident told by {tool}.", tool=tool),
        _("Severity: {severity}", severity=incident.severity),
    ]
    if incident.environment_key:
        lines.append(_("Environment: {env}", env=incident.environment_key))
    if incident.service:
        lines.append(_("Service: {service}", service=incident.service))
    if deploy is not None:
        lines.append(
            _(
                "Active deploy: {version} in {env} since {at}",
                version=deploy.version or deploy.commit or "?",
                env=deploy.environment_key,
                at=deploy.deployed_at,
            )
        )
    if incident.url:
        lines.append(incident.url)
    return "\n".join(lines)


async def on_event(
    s: AsyncSession,
    n: Normalized,
    event_row_id: str,
    named_cards: list[str],
    product: str,
    integration: dict[str, Any],
) -> None:
    """Open, reopen or resolve the incident an event tells about (DVO-14)."""
    if n.kind != "incident" or not await _flag(s, product):
        return
    external = (n.subject or n.event_id)[:300]
    incident = await s.scalar(
        select(Incident).where(
            Incident.product_id == product,
            Incident.source == n.source[:500],
            Incident.external_id == external,
        )
    )
    if n.base.endswith(".resolved"):
        await _resolve(s, n, event_row_id, incident, external, product, integration)
        return
    now = utcnow()
    if incident is not None and incident.state == "open":
        # The same incident again (a repeat, an acknowledgement): newer facts, same card.
        incident.title = n.title or incident.title
        incident.url = n.url or incident.url
        if demand.severity_rank(n.severity) < demand.severity_rank(incident.severity):
            incident.severity = n.severity or incident.severity
        for card_id in named_cards:
            await _add_change(s, incident, card_id, "named")
            await _attach(s, product, card_id, incident, event_row_id, "open", n.time)
        if incident.card_id:
            await _attach(s, product, incident.card_id, incident, event_row_id, "open", n.time)
        await s.commit()
        return
    deploy = await _active_deployment(s, product, n.environment, n.service, n.time)
    if incident is None:
        incident = Incident(
            id=new_id(),
            product_id=product,
            source=n.source[:500],
            external_id=external,
            created_at=now,
        )
        s.add(incident)
    else:
        # Reopened after being resolved: a new occurrence, with its own clock and card.
        await s.execute(
            IncidentChange.__table__.delete().where(IncidentChange.incident_id == incident.id)
        )
        old_card = as_dict(await s.get(Card, incident.card_id)) if incident.card_id else None
        if old_card and (old_card.get("delivered_at") or old_card.get("archived")):
            incident.card_id = None
    incident.title = (n.title or n.subject or external)[:2000]
    incident.url = n.url
    incident.severity = n.severity or "high"
    incident.environment_key = n.environment
    incident.service = n.service
    incident.state = "open"
    incident.detected_at = n.time
    incident.resolved_at = None
    incident.deployment_id = deploy.id if deploy else None
    incident.event_id = event_row_id
    incident.skipped = None
    await s.flush()
    changes = [str(c) for c in (deploy.card_ids or [])] if deploy else []
    for card_id in changes:
        await _add_change(s, incident, card_id, "deployment")
    for card_id in named_cards:
        if card_id not in changes:
            await _add_change(s, incident, card_id, "named")
    for card_id in dict.fromkeys(changes + named_cards):
        await _attach(s, product, card_id, incident, event_row_id, "open", n.time)
    await s.commit()

    project_id = await demand.project_of_cards(
        s, changes + named_cards
    ) or await demand.default_project(s, product)
    incident = await s.get(Incident, incident.id)
    assert incident is not None
    incident.project_id = project_id
    if project_id is None:
        incident.skipped = "no_project"
        await s.commit()
        return
    if incident.card_id:
        await _attach(s, product, incident.card_id, incident, event_row_id, "open", n.time)
        await s.commit()
        return
    settings = await demand.load(s, project_id)
    why = _passes(settings, incident, await demand.production_keys(s, product))
    if why:
        incident.skipped = why
        await s.commit()
        return
    place = await demand.board_and_column(
        s, product, project_id, settings["failure_board_id"], settings["failure_column_id"]
    )
    if place is None:
        incident.skipped = "no_board"
        await s.commit()
        return
    board, column = place
    tool = integration.get("name") or integration.get("source") or "?"
    incident_id, title = incident.id, incident.title or external
    await _locale_of(s, integration)
    created = await demand.make_card(
        s,
        product,
        actor_name=tool,
        board=board,
        column=column,
        project_id=project_id,
        title=_("Incident: {title}", title=title),
        description=_description(incident, deploy, tool),
        service_class="expedite",
        demand_type="failure",
        value_area_choices=FAILURE_TYPES,
        on_top=True,
    )
    incident = await s.get(Incident, incident_id)
    assert incident is not None
    if created is None:
        incident.skipped = "no_board"
        await s.commit()
        return
    incident.card_id = created["id"]
    await _attach(s, product, created["id"], incident, event_row_id, "open", n.time)
    await s.commit()


async def _add_change(s: AsyncSession, incident: Incident, card_id: str, origin: str) -> None:
    if await s.get(IncidentChange, (incident.id, card_id)) is None:
        exists = await s.scalar(select(Card.id).where(Card.id == card_id))
        if exists:
            s.add(IncidentChange(incident_id=incident.id, card_id=card_id, origin=origin))


async def _resolve(
    s: AsyncSession,
    n: Normalized,
    event_row_id: str,
    incident: Incident | None,
    external: str,
    product: str,
    integration: dict[str, Any],
) -> None:
    from ..routers.cards import board_columns, delivery_column
    from .rules import _open_proposal

    if incident is None:
        # Resolved before (or without) the detection reached the Nagare: recorded only.
        s.add(
            Incident(
                id=new_id(),
                product_id=product,
                source=n.source[:500],
                external_id=external,
                title=(n.title or external)[:2000],
                url=n.url,
                severity=n.severity or "high",
                environment_key=n.environment,
                service=n.service,
                state="resolved",
                detected_at=n.time,
                resolved_at=n.time,
                event_id=event_row_id,
                skipped="resolved_only",
                created_at=utcnow(),
            )
        )
        await s.commit()
        return
    if incident.state == "resolved" and incident.resolved_at and incident.resolved_at <= n.time:
        return
    incident.state = "resolved"
    incident.resolved_at = max(n.time, incident.detected_at)
    changes = [
        row.card_id
        for row in await s.scalars(
            select(IncidentChange).where(IncidentChange.incident_id == incident.id)
        )
    ]
    for card_id in changes:
        change = await s.get(IncidentChange, (incident.id, card_id))
        state = "resolved" if change is None or change.state == "recent" else change.state
        await _attach(s, product, card_id, incident, event_row_id, state, n.time)
    card_id = incident.card_id
    if card_id:
        await _attach(s, product, card_id, incident, event_row_id, "resolved", n.time)
    await s.commit()
    if not card_id:
        return
    card = as_dict(await s.get(Card, card_id))
    if not card or card.get("delivered_at") or card.get("archived"):
        return
    columns = await board_columns(s, card["board_id"])
    target = delivery_column(columns)
    if target is None or target["id"] == card["column_id"]:
        return
    await _locale_of(s, integration)
    await _open_proposal(
        s,
        card,
        target["id"],
        "forward",
        None,
        event_row_id,
        _(
            "Incident resolved in {tool}: ready to deliver",
            tool=integration.get("name") or integration.get("source") or "?",
        ),
    )


# ---------------------------------------------------------------------------
# reading and deciding
# ---------------------------------------------------------------------------


def counts_as_failure(production_deploy: bool, change_states: list[str]) -> bool:
    """Paulo, 10/12/2026: an incident tied to a production deploy counts as that change
    failing as soon as it opens; it leaves the count when every recent change is
    dismissed (it was not the deploy)."""
    if not production_deploy:
        return False
    return not (change_states and all(state == "dismissed" for state in change_states))


async def incident_out(s: AsyncSession, incident: Incident) -> dict[str, Any]:
    deploy = await s.get(Deployment, incident.deployment_id) if incident.deployment_id else None
    production = await demand.production_keys(s, incident.product_id)
    rows = (
        await s.execute(
            select(IncidentChange, Card.key, Card.title, Card.board_id)
            .join(Card, Card.id == IncidentChange.card_id)
            .where(IncidentChange.incident_id == incident.id)
            .order_by(Card.key)
        )
    ).all()
    changes = [
        {
            "card_id": change.card_id,
            "card_key": key,
            "title": title,
            "board_id": board_id,
            "origin": change.origin,
            "state": change.state,
            "decided_at": change.decided_at,
            "decided_by": change.decided_by,
        }
        for change, key, title, board_id in rows
    ]
    card = as_dict(await s.get(Card, incident.card_id)) if incident.card_id else None
    recovered_at = incident.resolved_at
    if (
        card
        and card.get("delivered_at")
        and (recovered_at is None or card["delivered_at"] < recovered_at)
    ):
        recovered_at = card["delivered_at"]
    from ..db import seconds_between

    hours = None
    if recovered_at:
        seconds = seconds_between(incident.detected_at, recovered_at)
        hours = None if seconds is None else round(max(0.0, seconds) / 3600, 2)
    in_production = bool(deploy is not None and deploy.environment_key in production)
    return {
        "id": incident.id,
        "source": incident.source,
        "external_id": incident.external_id,
        "title": incident.title,
        "url": incident.url,
        "severity": incident.severity,
        "environment": incident.environment_key,
        "service": incident.service,
        "state": incident.state,
        "detected_at": incident.detected_at,
        "resolved_at": incident.resolved_at,
        "recovered_at": recovered_at,
        "recovery_hours": hours,
        "project_id": incident.project_id,
        "card": {"id": card["id"], "key": card["key"], "title": card["title"]} if card else None,
        "skipped": incident.skipped,
        "deployment": {
            "id": deploy.id,
            "environment": deploy.environment_key,
            "service": deploy.service,
            "version": deploy.version,
            "commit": deploy.commit,
            "deployed_at": deploy.deployed_at,
            "is_production": in_production,
        }
        if deploy
        else None,
        "changes": changes,
        "counts_as_failure": counts_as_failure(in_production, [c["state"] for c in changes]),
    }


async def card_incidents(s: AsyncSession, card_id: str) -> dict[str, Any]:
    """For the Delivery tab: the incident the card is the failure demand of, and the
    incidents where the card is a recent change."""
    own = await s.scalar(
        select(Incident).where(Incident.card_id == card_id).order_by(Incident.detected_at.desc())
    )
    others = (
        await s.scalars(
            select(Incident)
            .join(IncidentChange, IncidentChange.incident_id == Incident.id)
            .where(IncidentChange.card_id == card_id)
            .order_by(Incident.detected_at.desc())
            .limit(20)
        )
    ).all()
    return {
        "incident": await incident_out(s, own) if own else None,
        "recent_change_of": [await incident_out(s, row) for row in others],
    }


async def list_incidents(
    s: AsyncSession,
    product: str,
    *,
    state: str | None = None,
    project_id: str | None = None,
    since: str | None = None,
    limit: int | None = None,
    offset: int = 0,
) -> dict[str, Any]:
    query = select(Incident).where(Incident.product_id == product)
    if state:
        query = query.where(Incident.state == state)
    if project_id:
        query = query.where(Incident.project_id == project_id)
    if since:
        query = query.where(or_(Incident.detected_at >= since, Incident.state == "open"))
    rows = (await s.scalars(query.order_by(Incident.detected_at.desc(), Incident.id.desc()))).all()
    total = len(rows)
    page = rows[offset : offset + limit] if limit else rows[offset:]
    return {
        "items": [await incident_out(s, row) for row in page],
        "total": total,
        "has_more": bool(limit) and offset + len(page) < total,
    }


async def get_incident(s: AsyncSession, product: str, incident_id: str) -> Incident:
    row = await s.get(Incident, incident_id)
    if row is None or row.product_id != product:
        raise NotFound("Incident", incident_id, code="incident_not_found")
    return row


async def decide(
    s: AsyncSession,
    user: dict[str, Any],
    product: str,
    incident_id: str,
    card_id: str,
    decision: str,
) -> dict[str, Any]:
    """Confirm a recent change as the cause, dismiss it, or put it back (``recent``).

    Whoever can move the failure card decides (on the incident without a card, whoever
    can move the change)."""
    from ..routers.cards import fetch_card, record_event, require_card_write

    if decision not in ("confirmed", "dismissed", "recent"):
        raise BadRequest(
            "decision is confirmed, dismissed or recent.", code="incident_decision_invalid"
        )
    incident = await get_incident(s, product, incident_id)
    change = await s.get(IncidentChange, (incident.id, card_id))
    if change is None:
        # The card's key works too (the MCP and the API are driven by keys).
        card_id = (await fetch_card(s, card_id))["id"]
        change = await s.get(IncidentChange, (incident.id, card_id))
    if change is None:
        raise NotFound("Recent change", card_id, code="incident_change_not_found")
    guard = await fetch_card(s, incident.card_id or card_id)
    await require_card_write(s, user, guard)
    old = change.state
    if old != decision:
        change.state = decision
        change.decided_at = utcnow() if decision != "recent" else None
        change.decided_by = user.get("id") if decision != "recent" else None
        link_state = (
            decision
            if decision != "recent"
            else ("open" if incident.state == "open" else "resolved")
        )
        await _attach(s, product, card_id, incident, None, link_state, utcnow())
        changed = await fetch_card(s, card_id)
        record_event(
            s,
            changed,
            "updated",
            actor_id=user.get("id"),
            field="incident_cause",
            old_value=f"{incident.title or incident.external_id} · {old}",
            new_value=f"{incident.title or incident.external_id} · {decision}",
        )
        await s.commit()
    return await incident_out(s, await get_incident(s, product, incident_id))
