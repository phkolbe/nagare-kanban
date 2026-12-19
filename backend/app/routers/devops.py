"""DevOps integration, F1 (NGK-133, plano-integracao-devops §4): the HTTP surface.

Tools send events with an integration token (``POST /events``) or their native webhooks
(``POST /hooks/{id}/{source}``, checked by the integration's secret). People administer
integrations, environments, event rules and outbound subscriptions, read a card's
Delivery tab and accept or dismiss proposals. ``devops_events`` gates the first part,
``devops_outbound`` the subscriptions; both start off in a Pampufa product (DV11).
"""

from __future__ import annotations

import base64
import hmac
import json
import time as _time
from typing import Any, Literal

from fastapi import APIRouter, Depends, Query, Request
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import delete, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from ..db import new_id, utcnow
from ..deps import (
    CurrentUser,
    check_flag,
    get_board_or_404,
    get_current_user,
    get_session,
    require_capability,
    require_flag,
)
from ..devops import core, outbound
from ..devops import rules as devops_rules
from ..devops.adapters import translate
from ..devops.canonical import MAX_BODY, EventError, parse_request
from ..errors import ApiError, BadRequest, Conflict, NotFound, Unauthorized
from ..models import (
    INTEGRATION_SOURCES,
    RULE_TRIGGERS,
    SUBSCRIPTION_FORMATS,
    Board,
    BoardColumn,
    Card,
    Deployment,
    DevopsEvent,
    Environment,
    EventRule,
    Integration,
    OutboundSubscription,
    WebhookOutbox,
    as_dict,
)
from ..tenancy import current_product, in_product, set_current_product
from ..texts import EN, PT_BR, set_locale

router = APIRouter(tags=["devops"])

EVENTS = "devops_events"
OUTBOUND = "devops_outbound"
_HOOK_SOURCES = (
    "github",
    "gitlab",
    "azure_devops",
    "bitbucket",
    "generic",
    # F2 (NGK-134): the independent CI/CD tools.
    "jenkins",
    "argocd",
    "flux",
    "tekton",
    "spinnaker",
    # F3 (NGK-135, DVO-11): the feature flag tools.
    "launchdarkly",
    "unleash",
    "openfeature",
    # F4 (NGK-136): incidents (DVO-14) and security findings (DVO-15).
    "pagerduty",
    "opsgenie",
    "sentry",
    "alertmanager",
    "dependabot",
    "snyk",
    "trivy",
    "codeql",
)
#: Tools that cannot sign a body send the integration's secret as ``X-Nagare-Token`` (or
#: sign like the generic hook); Flux's ``generic-hmac`` provider signs as ``X-Signature``.
#: Opsgenie, Alertmanager/Grafana and a CI step posting a Trivy report send it as a custom
#: header, a Bearer credential or the password of Basic auth.
_TOKEN_SOURCES = (
    "jenkins",
    "argocd",
    "flux",
    "tekton",
    "spinnaker",
    "openfeature",
    "opsgenie",
    "alertmanager",
    "trivy",
)
_Source = Literal[
    "github",
    "gitlab",
    "azure_devops",
    "bitbucket",
    "generic",
    "cli",
    "jenkins",
    "argocd",
    "flux",
    "tekton",
    "spinnaker",
    "launchdarkly",
    "unleash",
    "openfeature",
    "pagerduty",
    "opsgenie",
    "sentry",
    "alertmanager",
    "dependabot",
    "snyk",
    "trivy",
    "codeql",
]
_CLOCK_SKEW_S = 300


class _In(BaseModel):
    model_config = ConfigDict(extra="forbid")


# ---------------------------------------------------------------------------
# who is calling
# ---------------------------------------------------------------------------


def _bearer(request: Request) -> str | None:
    header = request.headers.get("authorization") or ""
    if header.lower().startswith("bearer "):
        return header[7:].strip() or None
    return None


def _header_locale(request: Request | None) -> str:
    """A token call has no person to take the language from: the ``Accept-Language``
    header decides (the CLI sends ``pt-BR``); without one, English, as before."""
    header = (request.headers.get("accept-language") or "") if request is not None else ""
    for part in header.split(","):
        tag = part.split(";", 1)[0].strip().lower()
        if tag.startswith("pt"):
            return PT_BR
        if tag.startswith("en"):
            return EN
    return EN


async def _integration_by_token(
    s: AsyncSession, token: str, scope: str, request: Request | None = None
) -> dict[str, Any]:
    set_locale(_header_locale(request))
    row = await s.scalar(
        select(Integration).where(
            Integration.token_hash == core.hash_token(token), Integration.is_active.is_(True)
        )
    )
    if row is None:
        raise Unauthorized("Unknown or revoked integration token.", code="invalid_token")
    if scope not in (row.scopes or []):
        raise ApiError(
            "insufficient_scope",
            f"This integration token has no '{scope}' scope.",
            status=403,
            details={"scope": scope},
        )
    integration = as_dict(row) or {}
    set_current_product(integration["product_id"])
    await check_flag(s, EVENTS)
    core.check_rate(integration["id"])
    return integration


def _token_auth(scope: str) -> Any:
    async def _guard(request: Request, s: AsyncSession = Depends(get_session)) -> dict[str, Any]:
        token = _bearer(request)
        if not token or not token.startswith(core.TOKEN_PREFIX):
            raise Unauthorized("Send the integration token as 'Authorization: Bearer ngi_...'.")
        return await _integration_by_token(s, token, scope, request)

    return _guard


def _product() -> str:
    product = current_product()
    if not product:  # pragma: no cover - every guard sets it
        raise Unauthorized()
    return product


# ---------------------------------------------------------------------------
# integrations (admin)
# ---------------------------------------------------------------------------


class IntegrationIn(_In):
    name: str = Field(min_length=1, max_length=200)
    source: _Source
    scopes: list[Literal["events:write", "readiness:read"]] | None = None
    env_map: dict[str, str] | None = None


class IntegrationPatch(_In):
    name: str | None = Field(None, min_length=1, max_length=200)
    scopes: list[Literal["events:write", "readiness:read"]] | None = None
    env_map: dict[str, str] | None = None
    is_active: bool | None = None


async def _event_totals(s: AsyncSession, ids: list[str]) -> dict[str, int]:
    if not ids:
        return {}
    rows = await s.execute(
        select(DevopsEvent.integration_id, func.count())
        .where(DevopsEvent.integration_id.in_(ids))
        .group_by(DevopsEvent.integration_id)
    )
    return {str(i): int(n) for i, n in rows.all()}


async def _integration(s: AsyncSession, integration_id: str) -> Integration:
    row = await s.scalar(
        select(Integration).where(Integration.id == integration_id, *in_product(Integration))
    )
    if row is None:
        raise NotFound("Integration", integration_id, code="integration_not_found")
    return row


async def _integration_payload(s: AsyncSession, row: Integration) -> dict[str, Any]:
    totals = await _event_totals(s, [row.id])
    return core.integration_out(as_dict(row) or {}, totals.get(row.id, 0))


@router.get("/integrations", summary="The product's integrations (no secrets)")
async def list_integrations(
    s: AsyncSession = Depends(get_session),
    _flag: None = Depends(require_flag(EVENTS)),
    _user: CurrentUser = Depends(require_capability("manage_boards")),
) -> list[dict[str, Any]]:
    rows = (
        await s.scalars(
            select(Integration).where(*in_product(Integration)).order_by(Integration.created_at)
        )
    ).all()
    totals = await _event_totals(s, [r.id for r in rows])
    return [core.integration_out(as_dict(r) or {}, totals.get(r.id, 0)) for r in rows]


@router.post("/integrations", status_code=201, summary="Create an integration")
async def create_integration(
    payload: IntegrationIn,
    s: AsyncSession = Depends(get_session),
    _flag: None = Depends(require_flag(EVENTS)),
    user: CurrentUser = Depends(require_capability("manage_boards")),
) -> dict[str, Any]:
    product = _product()
    taken = await s.scalar(
        select(Integration.id).where(
            Integration.product_id == product, Integration.name == payload.name
        )
    )
    if taken:
        raise Conflict("integration_name_taken", "An integration with this name exists.")
    token, prefix, digest = core.new_token()
    secret = core.new_secret()
    row = Integration(
        id=new_id(),
        product_id=product,
        name=payload.name,
        source=payload.source,
        token_prefix=prefix,
        token_hash=digest,
        secret=secret,
        scopes=list(payload.scopes if payload.scopes is not None else core.SCOPES),
        env_map=dict(payload.env_map or {}),
        is_active=True,
        created_at=utcnow(),
        created_by=user.get("id"),
    )
    s.add(row)
    await s.commit()
    return {"integration": await _integration_payload(s, row), "token": token, "secret": secret}


@router.patch("/integrations/{integration_id}", summary="Change an integration")
async def update_integration(
    integration_id: str,
    payload: IntegrationPatch,
    s: AsyncSession = Depends(get_session),
    _flag: None = Depends(require_flag(EVENTS)),
    _user: CurrentUser = Depends(require_capability("manage_boards")),
) -> dict[str, Any]:
    row = await _integration(s, integration_id)
    changes = payload.model_dump(exclude_unset=True)
    for field in ("name", "scopes", "env_map", "is_active"):
        if field in changes and changes[field] is not None:
            setattr(row, field, changes[field])
    if changes.get("is_active") is True:
        row.revoked_at = None
    await s.commit()
    return await _integration_payload(s, row)


@router.post("/integrations/{integration_id}/rotate", summary="New token and secret")
async def rotate_integration(
    integration_id: str,
    s: AsyncSession = Depends(get_session),
    _flag: None = Depends(require_flag(EVENTS)),
    _user: CurrentUser = Depends(require_capability("manage_boards")),
) -> dict[str, Any]:
    row = await _integration(s, integration_id)
    token, prefix, digest = core.new_token()
    secret = core.new_secret()
    row.token_prefix, row.token_hash, row.secret = prefix, digest, secret
    await s.commit()
    return {"integration": await _integration_payload(s, row), "token": token, "secret": secret}


@router.delete("/integrations/{integration_id}", summary="Revoke an integration")
async def revoke_integration(
    integration_id: str,
    s: AsyncSession = Depends(get_session),
    _flag: None = Depends(require_flag(EVENTS)),
    _user: CurrentUser = Depends(require_capability("manage_boards")),
) -> dict[str, Any]:
    row = await _integration(s, integration_id)
    row.is_active = False
    row.revoked_at = utcnow()
    await s.commit()
    return {"ok": True}


# ---------------------------------------------------------------------------
# environments
# ---------------------------------------------------------------------------


class EnvironmentIn(_In):
    key: str = Field(min_length=1, max_length=40, pattern=r"^[a-z0-9][a-z0-9_-]*$")
    name: str = Field(min_length=1, max_length=100)
    position: int | None = None
    is_production: bool = False
    url: str | None = Field(None, max_length=500)


class EnvironmentPatch(_In):
    key: str | None = Field(None, min_length=1, max_length=40, pattern=r"^[a-z0-9][a-z0-9_-]*$")
    name: str | None = Field(None, min_length=1, max_length=100)
    position: int | None = None
    is_production: bool | None = None
    url: str | None = Field(None, max_length=500)


def _environment_out(row: Environment) -> dict[str, Any]:
    return {
        "id": row.id,
        "key": row.key,
        "name": row.name,
        "position": row.position,
        "is_production": bool(row.is_production),
        "url": row.url,
    }


async def _environment(s: AsyncSession, environment_id: str) -> Environment:
    row = await s.scalar(
        select(Environment).where(Environment.id == environment_id, *in_product(Environment))
    )
    if row is None:
        raise NotFound("Environment", environment_id, code="environment_not_found")
    return row


async def _key_free(s: AsyncSession, key: str, but: str | None = None) -> None:
    query = select(Environment.id).where(
        Environment.product_id == _product(), Environment.key == key
    )
    found = await s.scalar(query)
    if found and found != but:
        raise Conflict("environment_key_taken", f"There is already an environment '{key}'.")


@router.get("/environments", summary="The product's environments, in pipeline order")
async def list_environments(
    s: AsyncSession = Depends(get_session),
    _flag: None = Depends(require_flag(EVENTS)),
) -> list[dict[str, Any]]:
    rows = await s.scalars(
        select(Environment)
        .where(*in_product(Environment))
        .order_by(Environment.position, Environment.created_at)
    )
    return [_environment_out(r) for r in rows]


@router.post("/environments", status_code=201, summary="Create an environment")
async def create_environment(
    payload: EnvironmentIn,
    s: AsyncSession = Depends(get_session),
    _flag: None = Depends(require_flag(EVENTS)),
    _user: CurrentUser = Depends(require_capability("manage_boards")),
) -> dict[str, Any]:
    await _key_free(s, payload.key)
    position = payload.position
    if position is None:
        last = await s.scalar(
            select(func.max(Environment.position)).where(*in_product(Environment))
        )
        position = int(last or 0) + 1 if last is not None else 0
    row = Environment(
        id=new_id(),
        product_id=_product(),
        key=payload.key,
        name=payload.name,
        position=position,
        is_production=payload.is_production,
        url=payload.url,
        created_at=utcnow(),
    )
    s.add(row)
    await s.commit()
    return _environment_out(row)


@router.patch("/environments/{environment_id}", summary="Change an environment")
async def update_environment(
    environment_id: str,
    payload: EnvironmentPatch,
    s: AsyncSession = Depends(get_session),
    _flag: None = Depends(require_flag(EVENTS)),
    _user: CurrentUser = Depends(require_capability("manage_boards")),
) -> dict[str, Any]:
    row = await _environment(s, environment_id)
    changes = payload.model_dump(exclude_unset=True)
    if changes.get("key"):
        await _key_free(s, changes["key"], row.id)
    for field, value in changes.items():
        if value is not None or field == "url":
            setattr(row, field, value)
    await s.commit()
    return _environment_out(row)


@router.delete("/environments/{environment_id}", summary="Remove an environment")
async def delete_environment(
    environment_id: str,
    s: AsyncSession = Depends(get_session),
    _flag: None = Depends(require_flag(EVENTS)),
    _user: CurrentUser = Depends(require_capability("manage_boards")),
) -> dict[str, Any]:
    row = await _environment(s, environment_id)
    await s.delete(row)
    await s.commit()
    return {"ok": True}


# ---------------------------------------------------------------------------
# ingestion
# ---------------------------------------------------------------------------


@router.post("/events", status_code=202, summary="Send CloudEvents (integration token)")
async def post_events(
    request: Request,
    s: AsyncSession = Depends(get_session),
    integration: dict[str, Any] = Depends(_token_auth("events:write")),
) -> dict[str, Any]:
    body = await request.body()
    try:
        events = parse_request(body, request.headers)
    except EventError as error:
        status = 413 if error.code == "payload_too_large" else 400
        raise ApiError(error.code, str(error), status=status) from None
    return {"results": await core.ingest(s, integration, events)}


def _hook_ok(source: str, secret: str, body: bytes, request: Request) -> bool:
    headers = request.headers
    if source == "github":
        return core.verify_signature(secret, body, headers.get("x-hub-signature-256"))
    if source == "bitbucket":
        return core.verify_signature(
            secret, body, headers.get("x-hub-signature-256") or headers.get("x-hub-signature")
        )
    if source == "gitlab":
        return hmac.compare_digest(secret, headers.get("x-gitlab-token") or "")
    if source == "azure_devops":
        given = headers.get("x-nagare-token") or ""
        auth = headers.get("authorization") or ""
        if auth.lower().startswith("basic "):
            try:
                given = base64.b64decode(auth[6:]).decode().split(":", 1)[-1]
            except (ValueError, UnicodeDecodeError):
                return False
        return bool(given) and hmac.compare_digest(secret, given)
    if source == "launchdarkly":
        # X-LD-Signature: the hex HMAC-SHA256 of the body with the webhook's secret.
        return core.verify_signature(secret, body, headers.get("x-ld-signature"))
    if source == "unleash":
        # The webhook addon sends a configurable Authorization header: the secret itself.
        given = headers.get("x-nagare-token") or headers.get("authorization") or ""
        if given.lower().startswith("bearer "):
            given = given[7:].strip()
        return bool(given) and hmac.compare_digest(secret, given)
    if source in ("dependabot", "codeql"):
        # GitHub's own webhooks (dependabot_alert, code_scanning_alert).
        return core.verify_signature(secret, body, headers.get("x-hub-signature-256"))
    if source == "snyk":
        return core.verify_signature(secret, body, headers.get("x-hub-signature"))
    if source == "sentry":
        return core.verify_signature(secret, body, headers.get("sentry-hook-signature"))
    if source == "pagerduty":
        # X-PagerDuty-Signature: "v1=<hex>[,v1=<hex>]" (one per secret while rotating).
        given = [
            part.strip()[3:]
            for part in (headers.get("x-pagerduty-signature") or "").split(",")
            if part.strip().startswith("v1=")
        ]
        return any(core.verify_signature(secret, body, value) for value in given)
    if source in _TOKEN_SOURCES:
        token = headers.get("x-nagare-token") or ""
        auth = headers.get("authorization") or ""
        if not token and source in ("opsgenie", "alertmanager", "trivy"):
            if auth.lower().startswith("bearer "):
                token = auth[7:].strip()
            elif auth.lower().startswith("basic "):
                try:
                    token = base64.b64decode(auth[6:]).decode().split(":", 1)[-1]
                except (ValueError, UnicodeDecodeError):
                    return False
        if token:
            return hmac.compare_digest(secret, token)
        if source == "flux" and headers.get("x-signature"):
            return core.verify_signature(secret, body, headers.get("x-signature"))
    # generic: the Nagare's own signature, over "<timestamp>.<body>", fresh.
    stamp = headers.get("x-nagare-timestamp") or ""
    if not stamp.isdigit() or abs(_time.time() - int(stamp)) > _CLOCK_SKEW_S:
        return False
    return core.verify_signature(secret, body, headers.get("x-nagare-signature-256"), stamp + ".")


@router.post(
    "/hooks/{integration_id}/{source}",
    status_code=202,
    summary="A tool's native webhook, checked by the integration's secret",
)
async def post_hook(
    integration_id: str,
    source: str,
    request: Request,
    s: AsyncSession = Depends(get_session),
) -> dict[str, Any]:
    if source not in _HOOK_SOURCES:
        raise NotFound("Webhook source", source, code="hook_source_unknown")
    row = await s.get(Integration, integration_id)
    if row is None or not row.is_active:
        raise NotFound("Integration", integration_id, code="integration_not_found")
    if source != row.source and not (source == "generic" and row.source in ("generic", "cli")):
        raise BadRequest(
            f"This integration takes '{row.source}' webhooks.", code="hook_source_mismatch"
        )
    body = await request.body()
    if len(body) > MAX_BODY:
        raise ApiError("payload_too_large", "The body is over 1 MB.", status=413)
    if not _hook_ok(source, row.secret, body, request):
        raise Unauthorized("The webhook signature does not match.", code="invalid_signature")
    integration = as_dict(row) or {}
    set_current_product(integration["product_id"])
    await check_flag(s, EVENTS)
    if "events:write" not in (row.scopes or []):
        raise ApiError("insufficient_scope", "This integration cannot send events.", status=403)
    core.check_rate(integration["id"])
    try:
        if source == "generic":
            events = parse_request(body, request.headers)
        else:
            try:
                payload = json.loads(body.decode("utf-8")) if body else {}
            except (UnicodeDecodeError, json.JSONDecodeError):
                raise EventError("invalid_json", "The body is not valid JSON.") from None
            events = translate(source, request.headers, payload)
            if (
                source == "tekton"
                and not events
                and request.headers.get("ce-type", "").startswith("dev.cdevents.")
            ):
                # Tekton's own CDEvents (binary mode) need no translation.
                events = parse_request(body, request.headers)
    except EventError as error:
        raise ApiError(error.code, str(error), status=400) from None
    return {"results": await core.ingest(s, integration, events)}


@router.get("/events/last-deployment", summary="The last good deploy to an environment")
async def last_deployment(
    environment: str = Query(..., min_length=1, max_length=40),
    service: str | None = Query(None, max_length=200),
    s: AsyncSession = Depends(get_session),
    integration: dict[str, Any] = Depends(_token_auth("events:write")),
) -> dict[str, Any]:
    query = select(Deployment).where(
        Deployment.product_id == integration["product_id"],
        Deployment.environment_key == environment,
        Deployment.result == "success",
    )
    if service:
        query = query.where(Deployment.service == service)
    row = await s.scalar(query.order_by(Deployment.deployed_at.desc()).limit(1))
    if row is None:
        return {"deployment": None}
    return {
        "deployment": {
            "id": row.id,
            "environment": row.environment_key,
            "service": row.service,
            "version": row.version,
            "commit": row.commit,
            "result": row.result,
            "deployed_at": row.deployed_at,
            "actor": row.actor,
            "url": row.url,
            "cards": list(row.card_ids or []),
        }
    }


# ---------------------------------------------------------------------------
# a card's Delivery tab, proposals, readiness
# ---------------------------------------------------------------------------


@router.get("/cards/{card_id}/delivery", summary="A card's Delivery tab")
async def card_delivery(
    card_id: str,
    s: AsyncSession = Depends(get_session),
    _flag: None = Depends(require_flag(EVENTS)),
) -> dict[str, Any]:
    from .cards import fetch_card

    return await core.card_delivery(s, await fetch_card(s, card_id))


@router.get("/cards/{card_id}/proposals", summary="A card's open proposals")
async def card_proposals(
    card_id: str,
    s: AsyncSession = Depends(get_session),
    _flag: None = Depends(require_flag(EVENTS)),
) -> list[dict[str, Any]]:
    from .cards import fetch_card

    card = await fetch_card(s, card_id)
    return (await core.open_proposals(s, [card["id"]])).get(card["id"], [])


class AcceptIn(_In):
    rework_category: str | None = Field(None, max_length=40)
    rework_reason: str | None = Field(None, max_length=2000)
    #: NGK-159 (PE3): the exit criteria of the column being left that the person ticked
    policy_checked: list[str] | None = Field(None, max_length=20)


@router.post("/proposals/{proposal_id}/accept", summary="Accept a proposal: the move")
async def accept_proposal(
    proposal_id: str,
    payload: AcceptIn | None = None,
    s: AsyncSession = Depends(get_session),
    _flag: None = Depends(require_flag(EVENTS)),
    user: CurrentUser = Depends(get_current_user),
) -> dict[str, Any]:
    body = payload or AcceptIn()
    return await devops_rules.accept_proposal(
        s,
        user,
        proposal_id,
        rework_category=body.rework_category,
        rework_reason=body.rework_reason,
        policy_checked=body.policy_checked,
    )


@router.post("/proposals/{proposal_id}/dismiss", summary="Dismiss a proposal")
async def dismiss_proposal(
    proposal_id: str,
    s: AsyncSession = Depends(get_session),
    _flag: None = Depends(require_flag(EVENTS)),
    user: CurrentUser = Depends(get_current_user),
) -> dict[str, Any]:
    await devops_rules.dismiss_proposal(s, user, proposal_id)
    return {"ok": True}


@router.get("/readiness", summary="May these cards go on? (token or person)")
async def readiness(
    request: Request,
    cards: str | None = Query(None, max_length=4000),
    deployment: str | None = Query(None, max_length=40),
    s: AsyncSession = Depends(get_session),
) -> dict[str, Any]:
    token = _bearer(request)
    if token and token.startswith(core.TOKEN_PREFIX):
        await _integration_by_token(s, token, "readiness:read", request)
    else:
        user = await get_current_user(request, s)
        set_current_product(user["product_id"])
        await check_flag(s, EVENTS)
    product = _product()
    keys = [k for k in (cards or "").split(",") if k.strip()]
    if deployment:
        row = await s.scalar(
            select(Deployment).where(Deployment.id == deployment, Deployment.product_id == product)
        )
        if row is None:
            raise NotFound("Deployment", deployment, code="deployment_not_found")
        ids = list(row.card_ids or [])
        if ids:
            keys += [str(k) for k in await s.scalars(select(Card.key).where(Card.id.in_(ids)))]
    if not keys:
        raise BadRequest("Give ?cards=KEY-1,KEY-2 or ?deployment=<id>.", code="no_cards")
    return await core.readiness(s, product, keys)


# ---------------------------------------------------------------------------
# event rules
# ---------------------------------------------------------------------------


class RuleIn(_In):
    trigger: Literal[
        "branch_created",
        "change_opened",
        "change_merged",
        "pipeline_succeeded",
        "pipeline_failed",
        "deployment_succeeded",
        "deployment_failed",
        "feature_released",
    ]
    column_id: str
    mode: Literal["propose", "auto"] = "propose"
    environment_key: str | None = Field(None, max_length=40)
    branch: str | None = Field(None, max_length=200)
    is_active: bool = True
    position: int | None = None


class RulePatch(_In):
    trigger: (
        Literal[
            "branch_created",
            "change_opened",
            "change_merged",
            "pipeline_succeeded",
            "pipeline_failed",
            "deployment_succeeded",
            "deployment_failed",
            "feature_released",
        ]
        | None
    ) = None
    column_id: str | None = None
    mode: Literal["propose", "auto"] | None = None
    environment_key: str | None = Field(None, max_length=40)
    branch: str | None = Field(None, max_length=200)
    is_active: bool | None = None
    position: int | None = None


assert set(RULE_TRIGGERS) == set(RuleIn.model_fields["trigger"].annotation.__args__)  # type: ignore[union-attr]


async def _board_column(s: AsyncSession, board_id: str, column_id: str) -> BoardColumn:
    column = await s.scalar(
        select(BoardColumn).where(BoardColumn.id == column_id, BoardColumn.board_id == board_id)
    )
    if column is None:
        raise BadRequest("The column is not on this board.", code="column_not_on_board")
    return column


async def _rule(s: AsyncSession, rule_id: str) -> EventRule:
    row = await s.scalar(select(EventRule).where(EventRule.id == rule_id, *in_product(EventRule)))
    if row is None:
        raise NotFound("Event rule", rule_id, code="event_rule_not_found")
    return row


async def _rules_out(s: AsyncSession, board_id: str) -> list[dict[str, Any]]:
    rows = (
        await s.execute(
            select(EventRule, BoardColumn.name)
            .join(BoardColumn, BoardColumn.id == EventRule.column_id)
            .where(EventRule.board_id == board_id)
            .order_by(EventRule.position, EventRule.created_at)
        )
    ).all()
    return [devops_rules.rule_out(as_dict(rule) or {}, name) for rule, name in rows]


@router.get("/boards/{board_id}/event-rules", summary="A board's event rules")
async def list_rules(
    board_id: str,
    s: AsyncSession = Depends(get_session),
    _flag: None = Depends(require_flag(EVENTS)),
) -> list[dict[str, Any]]:
    board = await get_board_or_404(s, board_id)
    return await _rules_out(s, board["id"])


async def _add_rule(
    s: AsyncSession, board: dict[str, Any], data: dict[str, Any], user: CurrentUser
) -> EventRule:
    await _board_column(s, board["id"], data["column_id"])
    position = data.get("position")
    if position is None:
        last = await s.scalar(
            select(func.max(EventRule.position)).where(EventRule.board_id == board["id"])
        )
        position = 0 if last is None else int(last) + 1
    row = EventRule(
        id=new_id(),
        product_id=board["product_id"],
        board_id=board["id"],
        position=position,
        trigger=data["trigger"],
        environment_key=data.get("environment_key") or None,
        branch=data.get("branch") or None,
        column_id=data["column_id"],
        mode=data.get("mode") or "propose",
        is_active=data.get("is_active", True),
        created_at=utcnow(),
        created_by=user.get("id"),
    )
    s.add(row)
    return row


@router.post("/boards/{board_id}/event-rules", status_code=201, summary="Add an event rule")
async def create_rule(
    board_id: str,
    payload: RuleIn,
    s: AsyncSession = Depends(get_session),
    _flag: None = Depends(require_flag(EVENTS)),
    user: CurrentUser = Depends(require_capability("manage_boards")),
) -> dict[str, Any]:
    board = await get_board_or_404(s, board_id)
    row = await _add_rule(s, board, payload.model_dump(), user)
    await s.commit()
    return devops_rules.rule_out(
        as_dict(row) or {}, await devops_rules.column_name(s, row.column_id)
    )


@router.post(
    "/boards/{board_id}/event-rules/suggested",
    summary="Create the plan's suggested rules for this board",
)
async def create_suggested_rules(
    board_id: str,
    s: AsyncSession = Depends(get_session),
    _flag: None = Depends(require_flag(EVENTS)),
    user: CurrentUser = Depends(require_capability("manage_boards")),
) -> list[dict[str, Any]]:
    from .cards import board_columns

    board = await get_board_or_404(s, board_id)
    columns = await board_columns(s, board["id"])
    environments = [
        _environment_out(e)
        for e in await s.scalars(
            select(Environment)
            .where(Environment.product_id == board["product_id"])
            .order_by(Environment.position, Environment.created_at)
        )
    ]
    existing = {
        (r.trigger, r.environment_key, r.column_id)
        for r in await s.scalars(select(EventRule).where(EventRule.board_id == board["id"]))
    }
    for item in devops_rules.suggested_rules(columns, environments):
        if (item["trigger"], item.get("environment_key"), item["column_id"]) in existing:
            continue
        await _add_rule(s, board, item, user)
        await s.flush()
    await s.commit()
    return await _rules_out(s, board["id"])


@router.patch("/event-rules/{rule_id}", summary="Change an event rule")
async def update_rule(
    rule_id: str,
    payload: RulePatch,
    s: AsyncSession = Depends(get_session),
    _flag: None = Depends(require_flag(EVENTS)),
    _user: CurrentUser = Depends(require_capability("manage_boards")),
) -> dict[str, Any]:
    row = await _rule(s, rule_id)
    changes = payload.model_dump(exclude_unset=True)
    if changes.get("column_id"):
        await _board_column(s, row.board_id, changes["column_id"])
    for field, value in changes.items():
        if field in ("environment_key", "branch"):
            setattr(row, field, value or None)
        elif value is not None:
            setattr(row, field, value)
    await s.commit()
    return devops_rules.rule_out(
        as_dict(row) or {}, await devops_rules.column_name(s, row.column_id)
    )


@router.delete("/event-rules/{rule_id}", summary="Remove an event rule")
async def delete_rule(
    rule_id: str,
    s: AsyncSession = Depends(get_session),
    _flag: None = Depends(require_flag(EVENTS)),
    _user: CurrentUser = Depends(require_capability("manage_boards")),
) -> dict[str, Any]:
    row = await _rule(s, rule_id)
    await s.delete(row)
    await s.commit()
    return {"ok": True}


class ReadyColumnIn(_In):
    column_id: str | None = None


@router.put(
    "/boards/{board_id}/ready-column",
    summary="Where a card counts as accepted for readiness (empty: the delivery column)",
)
async def set_ready_column(
    board_id: str,
    payload: ReadyColumnIn,
    s: AsyncSession = Depends(get_session),
    _flag: None = Depends(require_flag(EVENTS)),
    _user: CurrentUser = Depends(require_capability("manage_boards")),
) -> dict[str, Any]:
    board = await get_board_or_404(s, board_id)
    if payload.column_id:
        await _board_column(s, board["id"], payload.column_id)
    row = await s.get(Board, board["id"])
    assert row is not None
    row.ready_column_id = payload.column_id
    await s.commit()
    return {"board_id": board["id"], "ready_column_id": payload.column_id}


# ---------------------------------------------------------------------------
# outbound subscriptions
# ---------------------------------------------------------------------------


class SubscriptionFilters(_In):
    board_id: str | None = None
    project_id: str | None = None
    service_class: str | None = None


class SubscriptionIn(_In):
    name: str = Field(min_length=1, max_length=200)
    url: str = Field(min_length=8, max_length=2000, pattern=r"^https?://")
    format: Literal["cloudevents", "slack", "teams", "google_chat"] = "cloudevents"
    event_types: list[str] | None = None
    filters: SubscriptionFilters | None = None


class SubscriptionPatch(_In):
    name: str | None = Field(None, min_length=1, max_length=200)
    url: str | None = Field(None, min_length=8, max_length=2000, pattern=r"^https?://")
    format: Literal["cloudevents", "slack", "teams", "google_chat"] | None = None
    event_types: list[str] | None = None
    filters: SubscriptionFilters | None = None
    is_active: bool | None = None


assert set(SUBSCRIPTION_FORMATS) - {"pampufa"} == {"cloudevents", "slack", "teams", "google_chat"}
assert set(INTEGRATION_SOURCES) >= set(_HOOK_SOURCES)


def _check_types(types: list[str] | None) -> list[str]:
    wrong = [t for t in types or [] if t not in outbound.NAGARE_TYPES]
    if wrong:
        raise BadRequest(
            "Unknown event type(s).",
            code="unknown_event_type",
            details={"types": wrong, "known": list(outbound.NAGARE_TYPES)},
        )
    return list(dict.fromkeys(types or []))


async def _subscription(s: AsyncSession, subscription_id: str) -> OutboundSubscription:
    row = await s.scalar(
        select(OutboundSubscription).where(
            OutboundSubscription.id == subscription_id, *in_product(OutboundSubscription)
        )
    )
    if row is None:
        raise NotFound("Subscription", subscription_id, code="subscription_not_found")
    return row


def _system_read_only(row: OutboundSubscription) -> None:
    if row.system:
        raise Conflict(
            "subscription_system",
            "The Pampufa bridge is part of the platform and cannot be changed here.",
        )


async def _subscription_out(
    s: AsyncSession, row: OutboundSubscription, pending: int | None = None
) -> dict[str, Any]:
    if pending is None:
        pending = int(
            await s.scalar(
                select(func.count())
                .select_from(WebhookOutbox)
                .where(
                    WebhookOutbox.subscription_id == row.id, WebhookOutbox.delivered_at.is_(None)
                )
            )
            or 0
        )
    filters = dict(row.filters or {})
    return {
        "id": row.id,
        "name": row.name,
        "url": row.url,
        "format": row.format,
        "event_types": list(row.event_types or []),
        "filters": {k: filters.get(k) for k in ("board_id", "project_id", "service_class")},
        "is_active": bool(row.is_active),
        "system": bool(row.system),
        "created_at": row.created_at,
        "last_delivery_at": row.last_delivery_at,
        "last_error": row.last_error,
        "pending": pending,
    }


@router.get("/subscriptions", summary="Who hears the Nagare's events")
async def list_subscriptions(
    s: AsyncSession = Depends(get_session),
    _flag: None = Depends(require_flag(OUTBOUND)),
    _user: CurrentUser = Depends(require_capability("manage_boards")),
) -> list[dict[str, Any]]:
    rows = (
        await s.scalars(
            select(OutboundSubscription)
            .where(*in_product(OutboundSubscription))
            .order_by(OutboundSubscription.system.desc(), OutboundSubscription.created_at)
        )
    ).all()
    pending = dict(
        (
            await s.execute(
                select(WebhookOutbox.subscription_id, func.count())
                .where(
                    WebhookOutbox.subscription_id.in_([r.id for r in rows]),
                    WebhookOutbox.delivered_at.is_(None),
                )
                .group_by(WebhookOutbox.subscription_id)
            )
        ).all()
    )
    return [await _subscription_out(s, r, int(pending.get(r.id, 0))) for r in rows]


@router.post("/subscriptions", status_code=201, summary="Add a subscription")
async def create_subscription(
    payload: SubscriptionIn,
    s: AsyncSession = Depends(get_session),
    _flag: None = Depends(require_flag(OUTBOUND)),
    user: CurrentUser = Depends(require_capability("manage_boards")),
) -> dict[str, Any]:
    secret = core.new_secret() if payload.format == "cloudevents" else None
    row = OutboundSubscription(
        id=new_id(),
        product_id=_product(),
        name=payload.name,
        url=payload.url,
        format=payload.format,
        secret=secret,
        event_types=_check_types(payload.event_types),
        filters=(payload.filters or SubscriptionFilters()).model_dump(),
        is_active=True,
        system=False,
        created_at=utcnow(),
        created_by=user.get("id"),
    )
    s.add(row)
    await s.commit()
    return {"subscription": await _subscription_out(s, row, 0), "secret": secret}


@router.patch("/subscriptions/{subscription_id}", summary="Change a subscription")
async def update_subscription(
    subscription_id: str,
    payload: SubscriptionPatch,
    s: AsyncSession = Depends(get_session),
    _flag: None = Depends(require_flag(OUTBOUND)),
    _user: CurrentUser = Depends(require_capability("manage_boards")),
) -> dict[str, Any]:
    row = await _subscription(s, subscription_id)
    _system_read_only(row)
    changes = payload.model_dump(exclude_unset=True)
    if "event_types" in changes:
        row.event_types = _check_types(changes.pop("event_types"))
    if "filters" in changes:
        row.filters = (payload.filters or SubscriptionFilters()).model_dump()
        changes.pop("filters")
    for field, value in changes.items():
        if value is not None:
            setattr(row, field, value)
    if row.format == "cloudevents" and not row.secret:
        row.secret = core.new_secret()
    await s.commit()
    return await _subscription_out(s, row)


@router.delete("/subscriptions/{subscription_id}", summary="Remove a subscription")
async def delete_subscription(
    subscription_id: str,
    s: AsyncSession = Depends(get_session),
    _flag: None = Depends(require_flag(OUTBOUND)),
    _user: CurrentUser = Depends(require_capability("manage_boards")),
) -> dict[str, Any]:
    row = await _subscription(s, subscription_id)
    _system_read_only(row)
    await s.execute(
        delete(WebhookOutbox)
        .where(WebhookOutbox.subscription_id == row.id, WebhookOutbox.delivered_at.is_(None))
        .execution_options(synchronize_session=False)
    )
    await s.delete(row)
    await s.commit()
    return {"ok": True}


@router.post("/subscriptions/{subscription_id}/test", summary="Send a test event now")
async def test_subscription(
    subscription_id: str,
    s: AsyncSession = Depends(get_session),
    _flag: None = Depends(require_flag(OUTBOUND)),
    _user: CurrentUser = Depends(require_capability("manage_boards")),
) -> dict[str, Any]:
    row = await _subscription(s, subscription_id)
    _system_read_only(row)
    return await outbound.send_test(row)
