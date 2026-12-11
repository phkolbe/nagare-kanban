"""DevOps integration, F4 "failure and security" (NGK-136, plano DevOps §6, DVO-14 and 15): HTTP.

- ``GET /devops/project-settings`` and ``PUT /devops/project-settings/{project_id}``: per
  project, what becomes a card (Paulo, 10/12/2026). Read by whoever reads the product;
  changed by master and administrator.
- ``GET /incidents``, ``GET /incidents/{id}`` and
  ``POST /incidents/{id}/changes/{card_id}``: the incidents, their recent changes and the
  person's decision (confirm the cause, dismiss, or back to recent). Behind
  ``devops_failure_demand`` (Business).
- ``GET /security/findings``, ``GET /security/findings/{id}`` and
  ``GET /boards/{id}/metrics/security``: the findings and the fix SLA read as the SLE, per
  severity. Behind ``devops_security_demand`` (Enterprise).

The incidents and findings themselves arrive as events (``POST /events``, the hooks), in
:mod:`backend.app.devops.failure` and :mod:`backend.app.devops.security`.
"""

from __future__ import annotations

from typing import Any, Literal

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession

from ..db import utcnow
from ..deps import (
    CurrentUser,
    check_flag,
    get_current_user,
    get_session,
    is_flag_effective,
    require_capability,
    require_flag,
)
from ..devops import demand, failure, security
from ..errors import BadRequest, NotFound
from ..models import (
    SEVERITIES,
    Board,
    DevopsProjectSettings,
    Environment,
    Project,
    as_dict,
)
from ..tenancy import current_product, set_current_product
from .metrics import _ctx, common_filters

router = APIRouter(tags=["devops"])


def _product() -> str:
    product = current_product()
    assert product, "every guard sets the product"
    return product


def _iso(moment: Any) -> str:
    return moment.strftime("%Y-%m-%dT%H:%M:%SZ")


async def _either_flag(
    s: AsyncSession = Depends(get_session),
    user: CurrentUser = Depends(get_current_user),
) -> None:
    """The project setting serves both capabilities: 403 only when both are off."""
    set_current_product(user["product_id"])
    if await is_flag_effective(s, failure.FLAG):
        return
    await check_flag(s, security.FLAG)


# ---------------------------------------------------------------------------
# the per-project setting
# ---------------------------------------------------------------------------


class _In(BaseModel):
    model_config = ConfigDict(extra="forbid")


class SeverityRule(_In):
    service_class: Literal["expedite", "standard", "fixed_date", "intangible"]
    days: int | None = Field(None, ge=1, le=3650)
    card: bool


class SettingsIn(_In):
    is_default: bool | None = None
    failure_enabled: bool | None = None
    failure_board_id: str | None = Field(None, max_length=60)
    failure_column_id: str | None = Field(None, max_length=60)
    #: ``null`` = the production environments
    failure_environments: list[str] | None = Field(None, max_length=50)
    failure_without_environment: bool | None = None
    failure_min_severity: Literal["critical", "high", "medium", "low", "info"] | None = None
    security_enabled: bool | None = None
    security_board_id: str | None = Field(None, max_length=60)
    security_column_id: str | None = Field(None, max_length=60)
    repositories: list[str] | None = Field(None, max_length=100)
    #: ``null`` = the default map
    security_map: (
        dict[Literal["critical", "high", "medium", "low", "info"], SeverityRule] | None
    ) = None


async def _projects(s: AsyncSession, product: str) -> list[dict[str, Any]]:
    return [
        as_dict(row) or {}
        for row in await s.scalars(
            select(Project)
            .where(Project.product_id == product, Project.archived.is_(False))
            .order_by(Project.key)
        )
    ]


@router.get(
    "/devops/project-settings",
    summary="Per project: which incidents and findings become cards, and where",
    dependencies=[Depends(_either_flag)],
)
async def list_project_settings(
    s: AsyncSession = Depends(get_session),
    _user: CurrentUser = Depends(get_current_user),
) -> dict[str, Any]:
    product = _product()
    rows = {
        row.project_id: as_dict(row)
        for row in await s.scalars(
            select(DevopsProjectSettings).where(DevopsProjectSettings.product_id == product)
        )
    }
    projects = await _projects(s, product)
    return {
        "items": [demand.settings_out(rows.get(p["id"]), p) for p in projects],
        "default_project_id": next(
            (p["id"] for p in projects if (rows.get(p["id"]) or {}).get("is_default")), None
        ),
        "default_security_map": demand.DEFAULT_SECURITY_MAP,
        "severities": list(SEVERITIES),
    }


async def _check_place(
    s: AsyncSession, product: str, board_id: str | None, column_id: str | None
) -> None:
    if board_id:
        board = await s.get(Board, board_id)
        if board is None or board.product_id != product:
            raise NotFound("Board", board_id, code="board_not_found")
    if column_id and not await demand.column_exists(s, board_id, column_id):
        raise BadRequest(
            "That column does not belong to the chosen board.", code="column_board_mismatch"
        )
    if column_id and not board_id:
        raise BadRequest("Choose the board of the column.", code="board_required")


@router.put(
    "/devops/project-settings/{project_id}",
    summary="Change a project's failure and security setting (master, administrator)",
    dependencies=[Depends(_either_flag)],
)
async def put_project_settings(
    project_id: str,
    payload: SettingsIn,
    s: AsyncSession = Depends(get_session),
    user: CurrentUser = Depends(require_capability("manage_boards")),
) -> dict[str, Any]:
    product = _product()
    project = as_dict(await s.get(Project, project_id))
    if project is None or project.get("product_id") != product:
        raise NotFound("Project", project_id, code="project_not_found")
    given = payload.model_dump(exclude_unset=True)
    row = await s.get(DevopsProjectSettings, project_id)
    current = demand.effective(as_dict(row), project_id)
    merged = {**current, **given}
    await _check_place(s, product, merged.get("failure_board_id"), merged.get("failure_column_id"))
    await _check_place(
        s, product, merged.get("security_board_id"), merged.get("security_column_id")
    )
    if merged.get("failure_environments") is not None:
        known = {
            str(k)
            for k in await s.scalars(
                select(Environment.key).where(Environment.product_id == product)
            )
        }
        unknown = [k for k in merged["failure_environments"] if k not in known]
        if unknown:
            raise BadRequest(
                "Unknown environment.", code="environment_unknown", details={"keys": unknown}
            )
    if "security_map" in given and given["security_map"] is not None:
        merged["security_map"] = demand.clean_map(given["security_map"])
    elif "security_map" in given:
        merged["security_map"] = None
    else:
        merged["security_map"] = (as_dict(row) or {}).get("security_map")
    repositories = [r.strip() for r in merged.get("repositories") or [] if r and r.strip()]
    values = {
        "product_id": product,
        "is_default": bool(merged.get("is_default")),
        "failure_enabled": bool(merged.get("failure_enabled")),
        "failure_board_id": merged.get("failure_board_id"),
        "failure_column_id": merged.get("failure_column_id"),
        "failure_environments": merged.get("failure_environments"),
        "failure_without_environment": bool(merged.get("failure_without_environment")),
        "failure_min_severity": merged.get("failure_min_severity"),
        "security_enabled": bool(merged.get("security_enabled")),
        "security_board_id": merged.get("security_board_id"),
        "security_column_id": merged.get("security_column_id"),
        "repositories": list(dict.fromkeys(r[:300] for r in repositories)),
        "security_map": merged.get("security_map"),
        "updated_at": utcnow(),
        "updated_by": user.get("id"),
    }
    if values["is_default"]:
        # One default per product.
        await s.execute(
            update(DevopsProjectSettings)
            .where(
                DevopsProjectSettings.product_id == product,
                DevopsProjectSettings.project_id != project_id,
            )
            .values(is_default=False)
        )
    if row is None:
        s.add(DevopsProjectSettings(project_id=project_id, **values))
    else:
        for key, value in values.items():
            setattr(row, key, value)
    await s.commit()
    return demand.settings_out(as_dict(await s.get(DevopsProjectSettings, project_id)), project)


# ---------------------------------------------------------------------------
# DVO-14: incidents
# ---------------------------------------------------------------------------


@router.get(
    "/incidents",
    summary="The product's incidents, newest first, with their recent changes",
    dependencies=[Depends(require_flag(failure.FLAG))],
)
async def list_incidents(
    state: Literal["open", "resolved"] | None = Query(None),
    project_id: str | None = Query(None, max_length=60),
    since: str | None = Query(None, max_length=40, description="Detected since (open ones too)."),
    limit: int | None = Query(None, ge=1, le=500),
    offset: int = Query(0, ge=0),
    s: AsyncSession = Depends(get_session),
    _user: CurrentUser = Depends(get_current_user),
) -> dict[str, Any]:
    return await failure.list_incidents(
        s,
        _product(),
        state=state,
        project_id=project_id,
        since=since,
        limit=limit,
        offset=offset,
    )


@router.get(
    "/incidents/{incident_id}",
    summary="One incident",
    dependencies=[Depends(require_flag(failure.FLAG))],
)
async def get_incident(
    incident_id: str,
    s: AsyncSession = Depends(get_session),
    _user: CurrentUser = Depends(get_current_user),
) -> dict[str, Any]:
    return await failure.incident_out(s, await failure.get_incident(s, _product(), incident_id))


class DecisionIn(_In):
    decision: Literal["confirmed", "dismissed", "recent"]


@router.post(
    "/incidents/{incident_id}/changes/{card_id}",
    summary="Confirm a recent change as the cause, dismiss it, or put it back",
    dependencies=[Depends(require_flag(failure.FLAG))],
)
async def decide_change(
    incident_id: str,
    card_id: str,
    payload: DecisionIn,
    s: AsyncSession = Depends(get_session),
    user: CurrentUser = Depends(get_current_user),
) -> dict[str, Any]:
    return await failure.decide(s, user, _product(), incident_id, card_id, payload.decision)


# ---------------------------------------------------------------------------
# DVO-15: security findings and the fix SLA
# ---------------------------------------------------------------------------


@router.get(
    "/security/findings",
    summary="The product's security findings, newest first, with the fix SLA",
    dependencies=[Depends(require_flag(security.FLAG))],
)
async def list_findings(
    state: Literal["open", "fixed", "dismissed"] | None = Query(None),
    severity: Literal["critical", "high", "medium", "low", "info"] | None = Query(None),
    project_id: str | None = Query(None, max_length=60),
    board_id: str | None = Query(None, max_length=60),
    limit: int | None = Query(None, ge=1, le=500),
    offset: int = Query(0, ge=0),
    s: AsyncSession = Depends(get_session),
    _user: CurrentUser = Depends(get_current_user),
) -> dict[str, Any]:
    return await security.list_findings(
        s,
        _product(),
        state=state,
        severity=severity,
        project_id=project_id,
        board_id=board_id,
        limit=limit,
        offset=offset,
    )


@router.get(
    "/security/findings/{finding_id}",
    summary="One security finding",
    dependencies=[Depends(require_flag(security.FLAG))],
)
async def get_finding(
    finding_id: str,
    s: AsyncSession = Depends(get_session),
    _user: CurrentUser = Depends(get_current_user),
) -> dict[str, Any]:
    return await security.get_finding(s, _product(), finding_id)


@router.get(
    "/boards/{id}/metrics/security",
    summary="The fix SLA read as the SLE, per severity, for the board's projects",
    dependencies=[Depends(require_flag(security.FLAG))],
)
async def get_security_metrics(
    id: str,
    filters: dict[str, Any] = Depends(common_filters),
    s: AsyncSession = Depends(get_session),
    user: CurrentUser = Depends(require_capability("read_boards_metrics")),
) -> dict[str, Any]:
    ctx = await _ctx(s, id, filters)
    return await security.sla_metrics(
        s,
        _product(),
        board_id=id,
        project_id=filters.get("project_id"),
        start=_iso(ctx.window_start),
        end=_iso(ctx.window_end),
    )
