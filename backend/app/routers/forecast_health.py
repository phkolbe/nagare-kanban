"""The project's forecast health (NGK-151, SP1–SP9; the engine is :mod:`..forecast_health`).

* ``GET /projects/{id}/forecast-health`` — the badge and the night's run (the Monte Carlo
  redrawn from its stored inputs, in the reader's language). Every role that reads the
  metrics.
* ``PATCH /projects/{id}/forecast-health`` — ``{"enabled": bool}``: the project's switch,
  for its owner or an administrator (SP5). On computes at once.
* ``POST /projects/{id}/forecast-health/refresh`` — compute now, without waiting for the
  night (the owner or an administrator); the bell hears a new entry into red.

All three need the ``forecast_health`` flag (Business; off in the Pampufa products).
"""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends
from pydantic import BaseModel, ConfigDict
from sqlalchemy.ext.asyncio import AsyncSession

from .. import forecast_health as health
from ..deps import CurrentUser, get_session, require_capability, require_flag
from ..errors import Conflict, Forbidden
from .projects import _get_project_or_404

router = APIRouter(
    tags=["projects"],
    dependencies=[Depends(require_flag(health.FLAG))],
)

__all__ = ["router"]


class HealthSwitch(BaseModel):
    model_config = ConfigDict(extra="forbid")

    enabled: bool


def _may_switch(user: CurrentUser, project: dict[str, Any]) -> None:
    if not health.can_switch(user, project):
        raise Forbidden(
            "Only the project's owner or an administrator can change its forecast health.",
            code="insufficient_role",
            details={"role": user.get("role"), "required": ["owner", "master", "administrator"]},
        )


@router.get(
    "/projects/{id}/forecast-health",
    summary="The project's forecast health: the badge and the night's Monte Carlo",
)
async def get_forecast_health(
    id: str,
    s: AsyncSession = Depends(get_session),
    user: CurrentUser = Depends(require_capability("read_boards_metrics")),
) -> dict[str, Any]:
    project = await _get_project_or_404(s, id)
    out = await health.detail(s, project)
    out["can_switch"] = health.can_switch(user, project)
    return out


@router.patch(
    "/projects/{id}/forecast-health",
    summary="Switch the project's forecast health on or off (owner or administrator)",
)
async def switch_forecast_health(
    id: str,
    payload: HealthSwitch,
    s: AsyncSession = Depends(get_session),
    user: CurrentUser = Depends(require_capability("read_boards_metrics")),
) -> dict[str, Any]:
    project = await _get_project_or_404(s, id)
    _may_switch(user, project)
    await health.switch(s, project, payload.enabled, user.get("id"))
    await s.commit()
    out = await health.detail(s, project)
    out["can_switch"] = True
    return out


@router.post(
    "/projects/{id}/forecast-health/refresh",
    summary="Compute the project's forecast health now (owner or administrator)",
)
async def refresh_forecast_health(
    id: str,
    s: AsyncSession = Depends(get_session),
    user: CurrentUser = Depends(require_capability("read_boards_metrics")),
) -> dict[str, Any]:
    project = await _get_project_or_404(s, id)
    _may_switch(user, project)
    if not health.eligible(project):
        raise Conflict(
            "forecast_health_not_eligible",
            "The forecast health needs a target date and an active or discovery project.",
            {"target_date": project.get("target_date"), "status": project.get("status")},
        )
    current = await health.detail(s, project)
    if not current["enabled"]:
        raise Conflict(
            "forecast_health_off",
            "The forecast health is switched off for this project.",
            {"project_id": project["id"]},
        )
    await health.refresh(s, project, by=user.get("id"))
    await s.commit()
    out = await health.detail(s, project)
    out["can_switch"] = True
    return out
