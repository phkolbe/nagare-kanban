"""The status page of the standalone Nagare (NGK-146, 13/12/2026).

``GET /status`` is the whole page (``backend.app.status.build_status``); the rest records
incidents and maintenance windows by hand, the source the Paulo chose on 13/12/2026.
Everything here needs the ``status_page`` capability (master and administrators) and is
the standalone Nagare's administration: a Pampufa token is refused, as in the other
admin screens. ``GET /versao`` (open) lives in ``backend.app.status``.
"""

from __future__ import annotations

from typing import Annotated, Any, Literal

from fastapi import APIRouter, Depends, Request, Response, status
from pydantic import Field, StringConstraints, model_validator
from sqlalchemy import delete
from sqlalchemy.ext.asyncio import AsyncSession

from ..db import new_id, parse_iso, utcnow
from ..deps import CurrentUser, get_session, require_capability, require_standalone
from ..errors import BadRequest, NotFound
from ..models import (
    INCIDENT_STATES,
    MAINTENANCE_STATES,
    StatusIncident,
    StatusIncidentUpdate,
)
from ..schemas import InstantText, Schema
from ..status import build_status, incident_dict, incidents_by_id

router = APIRouter(tags=["status"], dependencies=[Depends(require_standalone)])

status_page = require_capability("status_page")

Kind = Literal["incident", "maintenance"]
Impact = Literal["none", "minor", "major", "critical"]
State = Literal[
    "investigating", "identified", "monitoring", "resolved", "scheduled", "in_progress", "completed"
]
Title = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=200)]
Body = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=4000)]
Component = Annotated[str, StringConstraints(min_length=1, max_length=40)]

_FINAL = {"incident": "resolved", "maintenance": "completed"}


def _check_state(kind: str, state: str) -> None:
    allowed = INCIDENT_STATES if kind == "incident" else MAINTENANCE_STATES
    if state not in allowed:
        raise BadRequest(
            f"A {kind} moves through {', '.join(allowed)}; '{state}' is not one of them.",
            code="status_state_mismatch",
        )


class IncidentCreate(Schema):
    kind: Kind
    title: Title
    #: empty: ``minor`` for an incident, ``none`` for a maintenance
    impact: Impact | None = None
    state: State | None = None
    components: list[Component] = Field(default_factory=list, max_length=20)
    #: empty: now (incident) — a maintenance needs its window
    starts_at: InstantText | None = None
    ends_at: InstantText | None = None
    #: the first update's text
    body: Body

    @model_validator(mode="after")
    def _window(self) -> IncidentCreate:
        if self.kind == "maintenance" and (self.starts_at is None or self.ends_at is None):
            raise ValueError("a maintenance needs starts_at and ends_at")
        return self


class IncidentPatch(Schema):
    title: Title | None = None
    impact: Impact | None = None
    components: list[Component] | None = Field(default=None, max_length=20)
    starts_at: InstantText | None = None
    ends_at: InstantText | None = None


class IncidentUpdateCreate(Schema):
    state: State
    body: Body


async def _get(s: AsyncSession, incident_id: str) -> StatusIncident:
    row = await s.get(StatusIncident, incident_id)
    if row is None:
        raise NotFound("Incident", incident_id)
    return row


async def _out(s: AsyncSession, row: StatusIncident) -> dict[str, Any]:
    updates = await incidents_by_id(s, [row.id])
    return incident_dict(row, updates[row.id])


@router.get("/status", summary="The status page: services, loops, version and incidents")
async def get_status(
    request: Request,
    s: AsyncSession = Depends(get_session),
    _user: CurrentUser = Depends(status_page),
) -> dict[str, Any]:
    return await build_status(
        s,
        pampufa=getattr(request.app.state, "pampufa", None),
        started_at=getattr(request.app.state, "started_at", None),
    )


@router.post(
    "/status/incidents",
    status_code=status.HTTP_201_CREATED,
    summary="Record an incident or a scheduled maintenance",
)
async def create_incident(
    payload: IncidentCreate,
    s: AsyncSession = Depends(get_session),
    user: CurrentUser = Depends(status_page),
) -> dict[str, Any]:
    state = payload.state or ("investigating" if payload.kind == "incident" else "scheduled")
    _check_state(payload.kind, state)
    now = utcnow()
    row = StatusIncident(
        id=new_id(),
        kind=payload.kind,
        title=payload.title,
        impact=payload.impact or ("minor" if payload.kind == "incident" else "none"),
        state=state,
        components=payload.components,
        starts_at=payload.starts_at or now,
        ends_at=payload.ends_at if payload.kind == "maintenance" or state == "resolved" else None,
        created_at=now,
        created_by=user["id"],
        updated_at=now,
    )
    if payload.kind == "incident" and state == "resolved" and row.ends_at is None:
        row.ends_at = now
    s.add(row)
    s.add(
        StatusIncidentUpdate(
            id=new_id(),
            incident_id=row.id,
            state=state,
            body=payload.body,
            created_at=now,
            created_by=user["id"],
        )
    )
    await s.commit()
    return await _out(s, row)


@router.patch("/status/incidents/{incident_id}", summary="Edit an incident or maintenance")
async def patch_incident(
    incident_id: str,
    payload: IncidentPatch,
    s: AsyncSession = Depends(get_session),
    _user: CurrentUser = Depends(status_page),
) -> dict[str, Any]:
    row = await _get(s, incident_id)
    for field in payload.model_fields_set:
        value = getattr(payload, field)
        if value is None and field in ("title", "impact", "components", "starts_at"):
            continue
        setattr(row, field, value)
    row.updated_at = utcnow()
    await s.commit()
    return await _out(s, row)


@router.post(
    "/status/incidents/{incident_id}/updates",
    status_code=status.HTTP_201_CREATED,
    summary="Tell what changed: the new state and a text",
)
async def add_update(
    incident_id: str,
    payload: IncidentUpdateCreate,
    s: AsyncSession = Depends(get_session),
    user: CurrentUser = Depends(status_page),
) -> dict[str, Any]:
    row = await _get(s, incident_id)
    _check_state(row.kind, payload.state)
    now = utcnow()
    s.add(
        StatusIncidentUpdate(
            id=new_id(),
            incident_id=row.id,
            state=payload.state,
            body=payload.body,
            created_at=now,
            created_by=user["id"],
        )
    )
    row.state = payload.state
    if payload.state == _FINAL[row.kind]:
        # resolved now (incident); a maintenance that ends early ends now, too
        planned_end = parse_iso(row.ends_at)
        if row.kind == "incident" or planned_end is None or planned_end > parse_iso(now):
            row.ends_at = now
    elif row.kind == "incident":
        row.ends_at = None
    row.updated_at = now
    await s.commit()
    return await _out(s, row)


@router.delete(
    "/status/incidents/{incident_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    summary="Remove an incident or maintenance recorded by mistake",
)
async def delete_incident(
    incident_id: str,
    s: AsyncSession = Depends(get_session),
    _user: CurrentUser = Depends(status_page),
) -> Response:
    row = await _get(s, incident_id)
    await s.execute(delete(StatusIncidentUpdate).where(StatusIncidentUpdate.incident_id == row.id))
    await s.delete(row)
    await s.commit()
    return Response(status_code=status.HTTP_204_NO_CONTENT)


__all__ = ["router"]
