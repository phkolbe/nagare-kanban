"""Ingestion, linking, deployments, the Delivery tab and readiness (plano DevOps §4.3-§4.6).

The core only knows the canonical event (§3.1). One request's events are handled one by
one: duplicate check (``source`` + ``id``), card keys (the ``nagarecardkeys`` extension, or
the keys written in the branch, title, body and commit messages), the event row, the card
links, the deployment, then the board rules (:mod:`.rules`), which may propose or make
moves under the board's usual rules.
"""

from __future__ import annotations

import hashlib
import hmac
import secrets
import time as _time
from collections import defaultdict, deque
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from .. import observability
from ..db import new_id, utcnow
from ..errors import ApiError
from ..models import (
    Board,
    BoardColumn,
    Card,
    CardLink,
    Deployment,
    DevopsEvent,
    DevopsEventCard,
    Environment,
    EventProposal,
    Integration,
    as_dict,
)
from ..texts import _
from .canonical import (
    Normalized,
    base_type,
    check_envelope,
    finding_key,
    keys_in,
    looks_like_commit,
    normalize,
)

__all__ = [
    "SCOPES",
    "card_delivery",
    "card_delivery_badges",
    "hash_token",
    "ingest",
    "integration_out",
    "new_secret",
    "new_token",
    "readiness",
    "verify_signature",
]

TOKEN_PREFIX = "ngi_"
SCOPES = ("events:write", "readiness:read")
#: Requests per integration per minute (§4.3 "limite de taxa por integração"), per process.
RATE_PER_MINUTE = 600
_calls: dict[str, deque[float]] = defaultdict(deque)


def new_token() -> tuple[str, str, str]:
    """``(token, prefix shown, SHA-256 digest kept)``."""
    token = TOKEN_PREFIX + secrets.token_urlsafe(32)
    return token, token[:10], hash_token(token)


def hash_token(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


def new_secret() -> str:
    return secrets.token_urlsafe(32)


def check_rate(integration_id: str, now: float | None = None) -> None:
    """429 when an integration sends more than :data:`RATE_PER_MINUTE` requests a minute."""
    now = _time.monotonic() if now is None else now
    window = _calls[integration_id]
    while window and now - window[0] > 60:
        window.popleft()
    if len(window) >= RATE_PER_MINUTE:
        raise ApiError(
            "rate_limited",
            "Too many requests from this integration; slow down.",
            status=429,
            details={"limit_per_minute": RATE_PER_MINUTE},
        )
    window.append(now)


def verify_signature(secret: str, body: bytes, signature: str | None, prefix: str = "") -> bool:
    """``sha256=<hex>`` of HMAC-SHA256(secret, prefix + body), compared in constant time."""
    if not signature:
        return False
    expected = hmac.new(secret.encode(), prefix.encode() + body, hashlib.sha256).hexdigest()
    given = signature.split("=", 1)[1] if signature.startswith("sha256=") else signature
    return hmac.compare_digest(expected, given.strip().lower())


def integration_out(row: dict[str, Any], events_total: int = 0) -> dict[str, Any]:
    """An integration as the API shows it — never the token or the secret."""
    return {
        "id": row["id"],
        "product_id": row["product_id"],
        "name": row["name"],
        "source": row["source"],
        "scopes": list(row.get("scopes") or []),
        "env_map": dict(row.get("env_map") or {}),
        "token_prefix": row["token_prefix"],
        "hook_url": f"/nagare/kanban/api/v1/hooks/{row['id']}/{row['source']}",
        "is_active": bool(row.get("is_active")),
        "created_at": row["created_at"],
        "last_event_at": row.get("last_event_at"),
        "events_total": events_total,
        "revoked_at": row.get("revoked_at"),
    }


# ---------------------------------------------------------------------------
# ingestion
# ---------------------------------------------------------------------------


def _link_for(n: Normalized) -> tuple[str, str, str | None] | None:
    """``(kind, external_id, state)`` of the card link an event makes, if any."""
    repo = n.repository or ""
    prefix = f"{repo}" if repo else ""
    if n.kind == "branch":
        name = n.subject or n.branch
        if not name:
            return None
        state = "deleted" if n.base.endswith(".deleted") else "active"
        return "branch", f"{prefix}:{name}" if prefix else name, state
    if n.kind == "change":
        if not n.number and looks_like_commit(n.subject):
            state = "merged" if n.trigger == "change_merged" else "pushed"
            return "commit", f"{prefix}@{n.subject}" if prefix else str(n.subject), state
        number = n.number or n.subject
        if not number:
            return None
        state = {
            "dev.cdevents.change.created": "open",
            "dev.cdevents.change.updated": "open",
            "dev.cdevents.change.reviewed": "reviewed",
            "dev.cdevents.change.merged": "merged",
            "dev.cdevents.change.abandoned": "closed",
        }.get(n.base, "open")
        return "pr", f"{prefix}#{number}" if prefix else f"#{number}", state
    if n.kind == "pipeline":
        state = n.outcome if n.base.endswith(".finished") else "running"
        return "pipeline", f"{n.pipeline or 'pipeline'}#{n.subject or n.event_id}", state
    if n.kind == "deployment" and n.environment:
        return "deployment", f"{n.environment}:{n.version or n.event_id}", n.outcome
    if n.kind == "incident":
        state = "resolved" if n.base.endswith(".resolved") else "open"
        return "incident", n.subject or n.event_id, state
    if n.kind == "vulnerability":
        state = (
            "fixed"
            if n.base.endswith(".fixed")
            else "dismissed"
            if n.base.endswith(".dismissed")
            else "open"
        )
        # NGK-136: one link per finding (CVE + package + repository), whatever the tool
        return "vulnerability", finding_key(n), state
    if n.kind == "feature":
        # NGK-135: a partial rollout is "partial", not released; one link per environment
        state = n.outcome if n.outcome in ("released", "partial", "rolledback") else "released"
        name = n.flag or n.subject or n.event_id
        return "feature_flag", f"{n.environment}:{name}" if n.environment else name, state
    return None


async def _upsert_link(
    s: AsyncSession, product: str, card_id: str, n: Normalized, event_row_id: str
) -> None:
    spec = _link_for(n)
    if spec is None:
        return
    kind, external_id, state = spec
    external_id = external_id[:300]
    link = await s.scalar(
        select(CardLink).where(
            CardLink.card_id == card_id,
            CardLink.kind == kind,
            CardLink.external_id == external_id,
        )
    )
    title = n.version if kind == "deployment" else (n.title or n.subject)
    if link is None:
        s.add(
            CardLink(
                id=new_id(),
                product_id=product,
                card_id=card_id,
                kind=kind,
                external_id=external_id,
                title=title,
                url=n.url,
                state=state,
                environment=n.environment if kind == "deployment" else None,
                first_seen_at=n.time,
                last_event_at=n.time,
                last_event_id=event_row_id,
            )
        )
        return
    # Out of order is fine (§3.5): only a newer event changes the state.
    if n.time >= link.last_event_at:
        if not (kind == "pr" and link.state == "merged" and state == "open"):
            link.state = state
        link.last_event_at = n.time
        link.last_event_id = event_row_id
        link.title = title or link.title
        link.url = n.url or link.url
    if n.time < link.first_seen_at:
        link.first_seen_at = n.time


async def _deployment(
    s: AsyncSession, product: str, n: Normalized, event_row_id: str, card_ids: list[str]
) -> None:
    if n.kind != "deployment" or not n.environment or n.base.endswith((".removed", ".published")):
        return
    env = await s.scalar(
        select(Environment).where(
            Environment.product_id == product, Environment.key == n.environment
        )
    )
    s.add(
        Deployment(
            id=new_id(),
            product_id=product,
            environment_id=env.id if env else None,
            environment_key=n.environment,
            service=(n.subject or None) if n.kind == "deployment" else None,
            version=n.version,
            commit=n.commit or (n.commits[0].get("id") if n.commits else None),
            result=n.outcome if n.outcome in ("success", "failure", "rolledback") else "success",
            deployed_at=n.time,
            actor=n.actor,
            url=n.url,
            card_ids=card_ids,
            event_id=event_row_id,
        )
    )


async def ingest(
    s: AsyncSession,
    integration: dict[str, Any],
    events: list[dict[str, Any]],
    *,
    apply_rules: bool = True,
) -> list[dict[str, Any]]:
    """Take a request's events for ``integration``; one result per event (§4.3)."""
    from . import failure, security, unlinked, waits
    from .rules import apply_event  # rules move cards through the movements router

    product = integration["product_id"]
    results: list[dict[str, Any]] = []
    events = expand_native(events)
    for raw in events:
        started = utcnow()
        reason = check_envelope(raw) if isinstance(raw, dict) else "not an object"
        if reason:
            results.append(_result(raw, "rejected", reason))
            observability.DEVOPS_EVENTS.labels(integration["source"], "-", "rejected").inc()
            continue
        n = normalize(raw, integration.get("env_map") or {})
        if n.product and n.product != product:
            results.append(_result(raw, "rejected", "nagareproduct is another product"))
            observability.DEVOPS_EVENTS.labels(integration["source"], n.base, "rejected").inc()
            continue
        known = await s.scalar(
            select(DevopsEvent.id).where(
                DevopsEvent.product_id == product,
                DevopsEvent.source == n.source,
                DevopsEvent.event_id == n.event_id,
            )
        )
        if known:
            results.append(_result(raw, "duplicate", None))
            observability.DEVOPS_EVENTS.labels(integration["source"], n.base, "duplicate").inc()
            continue
        keys = n.explicit_keys or keys_in(*n.texts())
        cards = (
            (
                await s.execute(
                    select(Card.id, Card.key).where(
                        Card.product_id == product,
                        Card.key.in_(keys[:50]),
                        Card.archived.is_(False),
                    )
                )
            ).all()
            if keys
            else []
        )
        result = "accepted" if cards else "unlinked"
        row_id = new_id()
        spec = _link_for(n)
        link_key = f"{spec[0]}|{spec[1][:300]}"[:340] if spec else None
        try:
            async with s.begin_nested():
                s.add(
                    DevopsEvent(
                        id=row_id,
                        product_id=product,
                        integration_id=integration["id"],
                        source=n.source[:500],
                        event_id=n.event_id[:300],
                        type=n.type[:200],
                        kind=n.kind,
                        subject=n.subject,
                        time=n.time,
                        received_at=started,
                        result=result,
                        card_keys=[key for _, key in cards],
                        summary=n.summary(),
                        raw=raw,
                        link_key=link_key,
                    )
                )
                await s.flush()
        except IntegrityError:
            # The same event arrived twice at once: the other request kept it.
            results.append(_result(raw, "duplicate", None))
            continue
        for card_id, _key in cards:
            s.add(DevopsEventCard(event_id=row_id, card_id=card_id))
            await _upsert_link(s, product, card_id, n, row_id)
        await _deployment(s, product, n, row_id, [card_id for card_id, _ in cards])
        # NGK-134 (DVO-07): the PR, branch or deploy, with or without a card.
        await unlinked.record_item(s, product, n, spec, [cid for cid, _ in cards])
        row = await s.get(Integration, integration["id"])
        if row is not None:
            row.last_event_at = started
        await s.commit()
        observability.DEVOPS_EVENTS.labels(integration["source"], n.base, result).inc()
        lag = _lag_seconds(n.time, started)
        if lag is not None:
            observability.DEVOPS_LAG.observe(lag)
        entry = _result(raw, result, None)
        entry["cards"] = [key for _, key in cards]
        # NGK-134: the waits the event opens or resolves (DVO-06), and the dependencies of
        # any card it may satisfy (DVO-08, the event of another team names no card here).
        await waits.on_event(s, n, row_id, [card_id for card_id, _ in cards], product)
        await waits.dependencies_on_event(s, n, row_id, product)
        # NGK-136: the incident becomes failure demand (DVO-14), the finding security
        # demand (DVO-15); both may make a card, so even an event naming none counts.
        if n.kind == "incident":
            await failure.on_event(
                s, n, row_id, [card_id for card_id, _ in cards], product, integration
            )
        elif n.kind in ("vulnerability", "scan"):
            await security.on_event(
                s, n, row_id, [card_id for card_id, _ in cards], product, integration
            )
        if apply_rules and cards and n.trigger:
            moved, proposed = await apply_event(
                s, n, row_id, [card_id for card_id, _ in cards], integration
            )
            entry["moved"], entry["proposed"] = moved, proposed
        results.append(entry)
    return results


#: NGK-136: a tool's own payload carried in a CloudEvent, translated here by the embedded
#: translator. The relay and the CLI use it, so the translators live in one place.
NATIVE_TYPE = "dev.nagare.ext.native"


def expand_native(events: list[Any]) -> list[Any]:
    """Replace each ``dev.nagare.ext.native`` event by what its tool's translator makes of
    its ``data`` (``{"headers": {...}, "body": ...}``); the tool is the ``nagarenative``
    extension. An unknown tool or an empty translation leaves nothing."""
    from .adapters import TRANSLATORS, translate

    out: list[Any] = []
    for raw in events:
        if not (isinstance(raw, dict) and base_type(str(raw.get("type") or "")) == NATIVE_TYPE):
            out.append(raw)
            continue
        source = str(raw.get("nagarenative") or "")
        data = raw.get("data") if isinstance(raw.get("data"), dict) else {}
        if source not in TRANSLATORS:
            out.append({**raw, "specversion": None})  # rejected, with the reason below
            continue
        headers = data.get("headers") if isinstance(data.get("headers"), dict) else {}
        out.extend(
            translate(source, {str(k): str(v) for k, v in headers.items()}, data.get("body"))
        )
    return out


def _lag_seconds(event_time: str, received: str) -> float | None:
    from ..db import seconds_between

    value = seconds_between(event_time, received)
    return None if value is None else max(0.0, value)


def _result(raw: Any, result: str, reason: str | None) -> dict[str, Any]:
    event_id = raw.get("id") if isinstance(raw, dict) else None
    return {
        "id": None if event_id is None else str(event_id),
        "result": result,
        "reason": reason,
        "cards": [],
        "moved": [],
        "proposed": [],
    }


# ---------------------------------------------------------------------------
# the Delivery tab and the board badges (§4.4, DVO-02)
# ---------------------------------------------------------------------------


async def _environments(s: AsyncSession, product: str) -> list[dict[str, Any]]:
    rows = await s.scalars(
        select(Environment)
        .where(Environment.product_id == product)
        .order_by(Environment.position, Environment.key)
    )
    return [as_dict(row) or {} for row in rows]


def _env_state(
    links: list[dict[str, Any]], environments: list[dict[str, Any]]
) -> list[dict[str, Any]]:
    """Per environment: since when the card is there, the version and the last result.

    "Since" is the first successful deploy that carried the card; the card stays shown
    until a later deploy of that environment that carried it failed back (rolled back).
    Environments the tools name but the product has not registered come last.
    """
    by_env: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for link in links:
        if link.get("environment"):
            by_env[str(link["environment"])].append(link)
    known = {env["key"] for env in environments}
    ordered = environments + [
        {"key": key, "name": key, "is_production": False, "url": None, "position": 999}
        for key in sorted(by_env)
        if key not in known
    ]
    out = []
    for env in ordered:
        items = sorted(by_env.get(env["key"], []), key=lambda item: item["last_event_at"])
        ok = [item for item in items if item.get("state") == "success"]
        latest = items[-1] if items else None
        out.append(
            {
                "key": env["key"],
                "name": env.get("name") or env["key"],
                "is_production": bool(env.get("is_production")),
                "url": env.get("url"),
                "since": min(item["first_seen_at"] for item in ok) if ok else None,
                "version": ok[-1].get("title") if ok else None,
                "result": latest.get("state") if latest else None,
            }
        )
    return out


def _deployed(state: dict[str, Any]) -> bool:
    return bool(state["since"]) and state["result"] != "rolledback"


async def open_proposals(s: AsyncSession, card_ids: list[str]) -> dict[str, list[dict[str, Any]]]:
    """Open proposals per card, with the target column's name (obsolete ones left out)."""
    if not card_ids:
        return {}
    rows = (
        await s.execute(
            select(EventProposal, BoardColumn.name, Card.key, DevopsEvent.type)
            .join(BoardColumn, BoardColumn.id == EventProposal.to_column_id)
            .join(Card, Card.id == EventProposal.card_id)
            .outerjoin(DevopsEvent, DevopsEvent.id == EventProposal.event_id)
            .where(EventProposal.card_id.in_(card_ids), EventProposal.state == "open")
            .order_by(EventProposal.created_at.desc())
        )
    ).all()
    out: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for proposal, column_name, key, event_type in rows:
        out[proposal.card_id].append(
            proposal_out(as_dict(proposal) or {}, column_name, key, event_type)
        )
    return out


def proposal_out(
    row: dict[str, Any], column_name: str | None, card_key: str | None, event_type: str | None
) -> dict[str, Any]:
    return {
        "id": row["id"],
        "card_id": row["card_id"],
        "card_key": card_key,
        "to_column_id": row["to_column_id"],
        "to_column_name": column_name,
        "kind": row["kind"],
        "state": row["state"],
        "reason": row.get("reason"),
        "event_type": event_type,
        "created_at": row["created_at"],
    }


async def card_delivery_badges(
    s: AsyncSession, product: str, card_ids: list[str]
) -> dict[str, dict[str, Any] | None]:
    """``{card_id: {"environments": [...], "proposal": ... }}`` for a board view, in two
    queries. Cards with nothing get ``None``."""
    if not card_ids:
        return {}
    environments = await _environments(s, product)
    links = (
        await s.scalars(
            select(CardLink).where(CardLink.card_id.in_(card_ids), CardLink.kind == "deployment")
        )
    ).all()
    by_card: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for link in links:
        by_card[link.card_id].append(as_dict(link) or {})
    proposals = await open_proposals(s, card_ids)
    out: dict[str, dict[str, Any] | None] = {}
    for card_id in card_ids:
        envs = [
            {k: state[k] for k in ("key", "name", "since", "is_production", "version")}
            for state in _env_state(by_card.get(card_id, []), environments)
            if _deployed(state)
        ]
        proposal = (proposals.get(card_id) or [None])[0]
        out[card_id] = {"environments": envs, "proposal": proposal} if envs or proposal else None
    return out


def _timeline_title(
    kind: str, summary: dict[str, Any], base: str, subject: str | None = None
) -> str:
    env = summary.get("environment")
    version = summary.get("version")
    title = summary.get("title")
    if kind == "deployment":
        outcome = summary.get("outcome")
        if outcome == "rolledback":
            return _("Rolled back in {env}", env=env or "?")
        if outcome == "failure":
            return _("Deploy to {env} failed", env=env or "?")
        return (
            _("Deployed to {env} ({version})", env=env or "?", version=version)
            if version
            else _("Deployed to {env}", env=env or "?")
        )
    if kind == "pipeline":
        name = summary.get("pipeline") or "pipeline"
        outcome = summary.get("outcome")
        if base.endswith(".finished"):
            if outcome == "success":
                return _("Pipeline {name} passed", name=name)
            return _("Pipeline {name} failed", name=name)
        return _("Pipeline {name} started", name=name)
    if kind == "change":
        number = summary.get("number")
        # A commit straight to the main branch (the CLI, a plain CDEvent) has no PR number:
        # the commit names it, from the content or from the subject id.
        commit = summary.get("commit") or (subject if looks_like_commit(subject) else "")
        label = f"#{number}" if number else (commit or "")[:10]
        if base.endswith(".merged"):
            return _("Merged {label}: {title}", label=label, title=title or "")
        if base.endswith(".abandoned"):
            return _("Closed {label}: {title}", label=label, title=title or "")
        if base.endswith(".reviewed"):
            return _("Reviewed {label}: {title}", label=label, title=title or "")
        return _("Opened {label}: {title}", label=label, title=title or "")
    if kind == "branch":
        return _("Branch {name}", name=summary.get("branch") or title or "")
    if kind == "incident":
        name = title or subject or ""
        if base.endswith(".resolved"):
            return _("Incident resolved: {title}", title=name)
        return _(
            "Incident ({severity}): {title}", severity=summary.get("severity") or "?", title=name
        )
    if kind == "vulnerability":
        what = summary.get("identifier") or summary.get("rule") or title or ""
        if base.endswith(".fixed"):
            return _("Vulnerability fixed: {what}", what=what)
        if base.endswith(".dismissed"):
            return _("Vulnerability dismissed: {what}", what=what)
        return _(
            "Vulnerability ({severity}): {what}", severity=summary.get("severity") or "?", what=what
        )
    return title or base


async def card_delivery(s: AsyncSession, card: dict[str, Any]) -> dict[str, Any]:
    """The card's Delivery tab: environments, links, proposals and the event timeline."""
    product = card["product_id"]
    links = [
        as_dict(row) or {}
        for row in await s.scalars(
            select(CardLink)
            .where(CardLink.card_id == card["id"])
            .order_by(CardLink.last_event_at.desc())
        )
    ]
    environments = _env_state(
        [link for link in links if link["kind"] == "deployment"], await _environments(s, product)
    )
    rows = (
        await s.execute(
            select(DevopsEvent, Integration.name)
            .join(DevopsEventCard, DevopsEventCard.event_id == DevopsEvent.id)
            .outerjoin(Integration, Integration.id == DevopsEvent.integration_id)
            .where(DevopsEventCard.card_id == card["id"])
            .order_by(DevopsEvent.time.desc(), DevopsEvent.id.desc())
            .limit(200)
        )
    ).all()
    timeline = []
    for event, integration_name in rows:
        summary = dict(event.summary or {})
        timeline.append(
            {
                "id": event.id,
                "time": event.time,
                "type": event.type,
                "kind": event.kind,
                "title": _timeline_title(event.kind, summary, base_type(event.type), event.subject),
                "url": summary.get("url"),
                "actor": summary.get("actor"),
                "actor_kind": summary.get("actor_kind"),
                "integration": integration_name,
            }
        )
    proposals = (await open_proposals(s, [card["id"]])).get(card["id"], [])
    # NGK-135 (DVO-11): "in production" and "released to the customers" are two dates.
    from ..flow.delivery import card_dates

    production = {env["key"] for env in environments if env.get("is_production")}
    deploys = [
        {
            "id": link["id"],
            "environment": link.get("environment"),
            "service": None,
            "result": link.get("state"),
            "deployed_at": link["first_seen_at"],
        }
        for link in sorted(links, key=lambda item: item["first_seen_at"])
        if link["kind"] == "deployment"
    ]
    flow_events = [
        {"time": event.time, "kind": event.kind, "type": event.type, "summary": event.summary}
        for event in await s.scalars(
            select(DevopsEvent)
            .join(DevopsEventCard, DevopsEventCard.event_id == DevopsEvent.id)
            .where(
                DevopsEventCard.card_id == card["id"],
                DevopsEvent.kind.in_(("change", "feature")),
            )
            .order_by(DevopsEvent.time, DevopsEvent.id)
        )
    ]
    dates = card_dates(card["id"], production, deploys, flow_events)
    # NGK-136: the incident (DVO-14) and the security finding (DVO-15) of the card, each
    # only when its flag is on.
    from . import failure, security
    from .waits import _flag

    incidents = (
        await failure.card_incidents(s, card["id"])
        if await _flag(s, product, failure.FLAG)
        else None
    )
    finding = (
        await security.card_finding(s, card["id"])
        if await _flag(s, product, security.FLAG)
        else None
    )
    return {
        "dates": dates,
        "incident": (incidents or {}).get("incident"),
        "recent_change_of": (incidents or {}).get("recent_change_of") or [],
        "finding": finding,
        "environments": environments,
        "links": [
            {
                key: link.get(key)
                for key in (
                    "id",
                    "kind",
                    "external_id",
                    "title",
                    "url",
                    "state",
                    "environment",
                    "first_seen_at",
                    "last_event_at",
                )
            }
            for link in links
        ],
        "timeline": timeline,
        "proposals": proposals,
    }


# ---------------------------------------------------------------------------
# readiness (§4.6)
# ---------------------------------------------------------------------------


async def readiness(s: AsyncSession, product: str, keys: list[str]) -> dict[str, Any]:
    """Whether the cards may go on: reached the board's readiness column, not blocked,
    no open rework proposal, no open incident. Only answers; the pipeline decides."""
    keys = [key.strip() for key in keys if key and key.strip()][:100]
    rows = (
        (await s.execute(select(Card).where(Card.product_id == product, Card.key.in_(keys))))
        .scalars()
        .all()
        if keys
        else []
    )
    found = {row.key: as_dict(row) or {} for row in rows}
    boards: dict[str, dict[str, Any]] = {}
    columns: dict[str, list[dict[str, Any]]] = {}
    cards_out, reasons = [], []
    now = utcnow()
    for key in keys:
        card = found.get(key)
        if card is None:
            reasons.append(_("{key} does not exist in this product", key=key))
            cards_out.append({"key": key, "found": False})
            continue
        board_id = card["board_id"]
        if board_id not in boards:
            boards[board_id] = as_dict(await s.get(Board, board_id)) or {}
            columns[board_id] = [
                as_dict(c) or {}
                for c in await s.scalars(
                    select(BoardColumn).where(BoardColumn.board_id == board_id)
                )
            ]
        board, cols = boards[board_id], columns[board_id]
        from ..routers.cards import column_order, delivery_column

        ordered = sorted(
            cols, key=lambda c: (0 if c["segment"] == "upstream" else 1, c["position"])
        )
        order = column_order(ordered)
        ready_col = next(
            (c for c in ordered if c["id"] == board.get("ready_column_id")), None
        ) or delivery_column(ordered)
        current = next((c for c in ordered if c["id"] == card["column_id"]), {})
        accepted = bool(
            ready_col and order.get(card["column_id"], -1) >= order.get(ready_col["id"], 10**6)
        )
        open_rework = int(
            await s.scalar(
                select(func.count())
                .select_from(EventProposal)
                .where(
                    EventProposal.card_id == card["id"],
                    EventProposal.state == "open",
                    EventProposal.kind == "rework",
                )
            )
            or 0
        )
        incidents = int(
            await s.scalar(
                select(func.count())
                .select_from(CardLink)
                .where(
                    CardLink.card_id == card["id"],
                    CardLink.kind == "incident",
                    CardLink.state == "open",
                )
            )
            or 0
        )
        anchor = card.get("committed_at")
        age = None
        if anchor:
            from ..db import seconds_between

            seconds = seconds_between(anchor, card.get("delivered_at") or now)
            age = None if seconds is None else round(seconds / 86400, 1)
        sle_days = board.get("sle_days")
        blocked = bool(card.get("is_blocked"))
        if not accepted:
            reasons.append(
                _(
                    "{key} has not been accepted yet (it must reach {column})",
                    key=key,
                    column=ready_col["name"] if ready_col else "?",
                )
            )
        if blocked:
            reasons.append(_("{key} is blocked", key=key))
        if open_rework:
            reasons.append(_("{key} has a rework proposed", key=key))
        if incidents:
            reasons.append(_("{key} has an open incident", key=key))
        cards_out.append(
            {
                "key": key,
                "found": True,
                "column": current.get("name"),
                "accepted": accepted,
                "blocked": blocked,
                "open_rework": open_rework,
                "linked_incidents": incidents,
                "sle": {
                    "age_days": age,
                    "sle_days": sle_days,
                    "breached": bool(age is not None and sle_days and age > sle_days),
                },
            }
        )
    return {"ready": bool(keys) and not reasons, "cards": cards_out, "reasons": reasons}
