"""DevOps integration, F3 "delivery and DORA" (NGK-135, plano DevOps §6, DVO-09 to 13): HTTP.

All behind ``devops_delivery_metrics`` (Business, off in a Pampufa product until someone
switches it on, DV11), except the list of deploys, which is part of the events (Team):

- ``GET /boards/{id}/metrics/delivery``: the Delivery panel of the Metrics (DORA, end to
  end, by card type, batch and publication window, deploy -> release);
- ``GET /deployments``: the product's deploys (token or person), newest first;
- ``GET /deployments/{id}/release-notes``: the deploy's notes in Markdown, grouped by card
  type and project (token or person). The Nagare writes them; the pipeline publishes them.

The forecast to production (DVO-13) is a parameter of the Metrics forecast
(``GET /boards/{id}/metrics/forecast?to_production=true``) in :mod:`.metrics`.
"""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, Query, Request
from fastapi.responses import PlainTextResponse
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from ..db import parse_iso
from ..deps import (
    CurrentUser,
    check_flag,
    get_current_user,
    get_session,
    require_capability,
    require_flag,
)
from ..devops import core
from ..errors import NotFound
from ..flow import delivery as engine
from ..models import Card, CardType, Deployment, Environment, Project
from ..paging import Page
from ..settings import zone as workspace_zone
from ..tenancy import current_product, set_current_product
from .devops import EVENTS, _bearer, _integration_by_token
from .metrics import _ctx, common_filters

router = APIRouter(tags=["devops"])

FLAG = engine.FLAG


def _product() -> str:
    product = current_product()
    assert product, "every guard sets the product"
    return product


async def _token_or_person(s: AsyncSession, request: Request) -> None:
    """The CLI's integration token (``readiness:read``) or a signed-in person."""
    token = _bearer(request)
    if token and token.startswith(core.TOKEN_PREFIX):
        await _integration_by_token(s, token, "readiness:read", request)
    else:
        user = await get_current_user(request, s)
        set_current_product(user["product_id"])


# ---------------------------------------------------------------------------
# DVO-09 to 11: the Delivery panel
# ---------------------------------------------------------------------------


@router.get(
    "/boards/{id}/metrics/delivery",
    summary="Delivery and DORA: end to end, DORA, by type, batch and deploy -> release",
    dependencies=[Depends(require_flag(FLAG))],
)
async def get_delivery(
    id: str,
    filters: dict[str, Any] = Depends(common_filters),
    s: AsyncSession = Depends(get_session),
    user: CurrentUser = Depends(require_capability("read_boards_metrics")),
) -> dict[str, Any]:
    """The window against the one before, like every metric (``from``/``to``)."""
    ctx = await _ctx(s, id, filters)
    data = await s.run_sync(lambda session: engine.load(session, ctx))
    return engine.delivery(ctx, data)


# ---------------------------------------------------------------------------
# deploys and release notes (DVO-12)
# ---------------------------------------------------------------------------


def _deployment_out(row: Deployment, keys: dict[str, str]) -> dict[str, Any]:
    return {
        "id": row.id,
        "environment": row.environment_key,
        "service": row.service,
        "version": row.version,
        "commit": row.commit,
        "result": row.result,
        "deployed_at": row.deployed_at,
        "actor": row.actor,
        "url": row.url,
        "cards": [keys[c] for c in (row.card_ids or []) if c in keys],
    }


async def _card_keys(s: AsyncSession, ids: set[str]) -> dict[str, str]:
    if not ids:
        return {}
    rows = await s.execute(select(Card.id, Card.key).where(Card.id.in_(list(ids)[:5000])))
    return {str(card_id): key for card_id, key in rows}


@router.get("/deployments", summary="The product's deploys, newest first (token or person)")
async def list_deployments(
    request: Request,
    environment: str | None = Query(None, max_length=40),
    service: str | None = Query(None, max_length=200),
    result: str | None = Query(None, pattern="^(success|failure|rolledback)$"),
    frm: str | None = Query(None, alias="from"),
    to: str | None = Query(None),
    limit: int = Query(50, ge=1, le=500),
    offset: int = Query(0, ge=0),
    s: AsyncSession = Depends(get_session),
) -> dict[str, Any]:
    await _token_or_person(s, request)
    await check_flag(s, EVENTS)
    query = select(Deployment).where(Deployment.product_id == _product())
    if environment:
        query = query.where(Deployment.environment_key == environment)
    if service:
        query = query.where(Deployment.service == service)
    if result:
        query = query.where(Deployment.result == result)
    if frm and parse_iso(frm):
        query = query.where(Deployment.deployed_at >= frm)
    if to and parse_iso(to):
        query = query.where(Deployment.deployed_at <= to)
    total = int(await s.scalar(select(func.count()).select_from(query.subquery())) or 0)
    rows = (
        await s.scalars(
            query.order_by(Deployment.deployed_at.desc(), Deployment.id.desc())
            .limit(limit)
            .offset(offset)
        )
    ).all()
    keys = await _card_keys(s, {str(c) for row in rows for c in (row.card_ids or [])})
    return Page(limit, offset).envelope([_deployment_out(row, keys) for row in rows], total)


@router.get(
    "/deployments/{deployment_id}/release-notes",
    summary="The deploy's release notes, by card type and project (token or person)",
    response_model=None,
)
async def release_notes(
    deployment_id: str,
    request: Request,
    format: str = Query("json", pattern="^(json|markdown)$"),
    s: AsyncSession = Depends(get_session),
) -> dict[str, Any] | PlainTextResponse:
    await _token_or_person(s, request)
    await check_flag(s, FLAG)
    product = _product()
    row = await s.scalar(
        select(Deployment).where(Deployment.id == deployment_id, Deployment.product_id == product)
    )
    if row is None:
        raise NotFound("Deployment", deployment_id, code="deployment_not_found")
    ids = [str(c) for c in (row.card_ids or [])]
    cards = (
        [
            {
                "id": card.id,
                "key": card.key,
                "title": card.title,
                "release_note": card.release_note,
                "value_area": card.value_area,
                "service_class": card.service_class,
                "client_name": card.client_name,
                "project_id": card.project_id,
            }
            for card in await s.scalars(
                select(Card).where(Card.id.in_(ids), Card.product_id == product)
            )
        ]
        if ids
        else []
    )
    type_names = {
        t.key: t.name
        for t in await s.scalars(select(CardType).where(CardType.product_id == product))
        if t.name
    }
    project_ids = {c["project_id"] for c in cards if c["project_id"]}
    projects = (
        {
            p.id: {"id": p.id, "key": p.key, "name": p.name}
            for p in await s.scalars(select(Project).where(Project.id.in_(list(project_ids))))
        }
        if project_ids
        else {}
    )
    environment = await s.scalar(
        select(Environment.name).where(
            Environment.product_id == product, Environment.key == row.environment_key
        )
    )
    notes = engine.release_notes(
        {
            "service": row.service,
            "version": row.version,
            "deployed_at": row.deployed_at,
            "environment_key": row.environment_key,
        },
        cards,
        type_names=type_names,
        projects=projects,
        environment_name=environment,
        zone=await s.run_sync(workspace_zone),
    )
    if format == "markdown":
        return PlainTextResponse(notes["markdown"], media_type="text/markdown; charset=utf-8")
    keys = {c["id"]: c["key"] for c in cards}
    return {"deployment": _deployment_out(row, keys), **notes}
