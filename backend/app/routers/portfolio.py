"""The portfolio (NGK-149, PF1–PF15) — the routes. The rules live in :mod:`..portfolio`.

* ``GET /portfolio/status`` and ``PUT /portfolio/enabled`` — work with the portfolio off: they
  are how an administrator finds it and switches it on;
* ``GET /portfolio`` — the phases with their occupancy, the projects and who is to be placed;
* ``PUT /portfolio/phases``, ``PATCH /portfolio/settings`` — the phases, their limits and what
  a phase over its limit does;
* ``POST /projects/{id}/phase|position``, ``PUT /projects/{id}/phase-dates`` and
  ``GET /projects/{id}/phase-history`` — one project;
* ``GET /portfolio/waiting`` and ``/boards/{id}/waiting-columns`` — what waits for a person.

Reading needs ``read_boards_metrics``; changing, the roles that shape projects (PF: master and
administrator). Everything but the first two answers ``403 feature_disabled`` while it is off,
and in the Pampufa products always (PF9).
"""

from __future__ import annotations

from typing import Any, Literal

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel, Field
from sqlalchemy import func, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from .. import avisos, forecast_health, on_hold, portfolio
from ..config import FLAG_BY_KEY, plan_tier
from ..db import utcnow
from ..deps import (
    CurrentUser,
    check_flag,
    get_active_plan,
    get_board_or_404,
    get_current_user,
    get_session,
    is_flag_effective,
    require_capability,
)
from ..errors import BadRequest, Conflict, Forbidden
from ..models import (
    PRODUCT_STANDALONE,
    Board,
    BoardColumn,
    Card,
    FeatureFlag,
    ProductSettings,
    Project,
    User,
    as_dict,
)
from ..paging import Page, page_params, page_slice
from ..tenancy import product_for_new_rows, set_current_product
from .boards import assert_board_writable, canonical_columns, require_structure_write
from .projects import _get_project_or_404, _project_counts, _require_project_write

router = APIRouter(tags=["portfolio"])

__all__ = ["router"]

Reader = Depends(require_capability("read_boards_metrics"))
_ROLES = frozenset({"master", "administrator"})


async def portfolio_on(
    s: AsyncSession = Depends(get_session), user: CurrentUser = Depends(get_current_user)
) -> None:
    """403 while the portfolio is off, and in every Pampufa product (PF9)."""
    set_current_product(user["product_id"])
    await check_flag(s, portfolio.FLAG)
    if not await portfolio.is_on(s):
        raise Forbidden(
            "The portfolio is switched off for this workspace.",
            code="feature_disabled",
            details={"flag": portfolio.FLAG},
        )


On = Depends(portfolio_on)


# ---------------------------------------------------------------------------
# switching it on
# ---------------------------------------------------------------------------


class EnabledIn(BaseModel):
    enabled: bool


async def _status(s: AsyncSession, user: CurrentUser) -> dict[str, Any]:
    here = product_for_new_rows() == PRODUCT_STANDALONE
    flag = await s.get(FeatureFlag, portfolio.FLAG) if here else None
    plan = await get_active_plan(s)
    unlocked = flag is not None and plan_tier(flag.min_plan) <= plan_tier(
        plan.get("slug") if plan else None
    )
    return {
        # It exists here and the plan offers it.
        "available": unlocked,
        "enabled": flag is not None and await is_flag_effective(s, portfolio.FLAG),
        "can_switch": here and user.get("role") in _ROLES,
        "min_plan": flag.min_plan if flag else FLAG_BY_KEY[portfolio.FLAG]["min_plan"],
    }


@router.get("/portfolio/status", summary="Whether the portfolio exists here and is on")
async def get_status(
    s: AsyncSession = Depends(get_session), user: CurrentUser = Reader
) -> dict[str, Any]:
    return await _status(s, user)


@router.put("/portfolio/enabled", summary="Switch the portfolio on or off")
async def put_enabled(
    payload: EnabledIn, s: AsyncSession = Depends(get_session), user: CurrentUser = Reader
) -> dict[str, Any]:
    """The administrator's switch (the master also has the flags screen). Switching it off
    keeps phases, limits and history; the projects go back to an edited status."""
    _require_project_write(user)
    state = await _status(s, user)
    if product_for_new_rows() != PRODUCT_STANDALONE:
        raise Conflict(
            "flag_standalone_only",
            "This feature only exists in the standalone Nagare.",
            {"flag": portfolio.FLAG},
        )
    if payload.enabled and not state["available"]:
        raise Forbidden(
            "The portfolio is not part of this plan.",
            code="plan_upgrade_required",
            details={"flag": portfolio.FLAG, "min_plan": state["min_plan"]},
        )
    await s.execute(
        update(FeatureFlag)
        .where(FeatureFlag.key == portfolio.FLAG)
        .values(is_enabled=payload.enabled)
    )
    await s.commit()
    return await _status(s, user)


# ---------------------------------------------------------------------------
# the board of projects
# ---------------------------------------------------------------------------


def _project_row(project: dict[str, Any], counts: dict[str, int], owner: str | None) -> Any:
    keep = (
        "id",
        "key",
        "name",
        "color",
        "status",
        "owner_id",
        "phase_id",
        "phase_since",
        "phase_committed_at",
        "phase_delivered_at",
        "on_hold_since",
        "on_hold_reason",
        "started_at",
        "target_date",
        "created_at",
    )
    return {
        **{key: project.get(key) for key in keep},
        "owner_name": owner,
        "card_count": counts.get("card_count", 0),
        "in_flight_count": counts.get("in_flight_count", 0),
        "delivered_count": counts.get("delivered_count", 0),
    }


async def _overview(s: AsyncSession, user: CurrentUser) -> dict[str, Any]:
    in_use = await portfolio.phases(s)
    cards = await _project_counts(s)
    rows = await s.execute(
        select(Project, User.name.label("owner_name"))
        .outerjoin(User, User.id == Project.owner_id)
        .where(
            Project.product_id == PRODUCT_STANDALONE,
            Project.archived.is_(False),
            Project.external_source.is_(None),
        )
        .order_by(Project.key, Project.id)
        .execution_options(populate_existing=True)
    )
    projects, to_place, every = [], [], []
    for row in rows:
        project = as_dict(row[0]) or {}
        every.append(project)
        item = _project_row(project, cards.get(project["id"], {}), row._mapping["owner_name"])
        if portfolio.placed_phase(project, in_use) is not None:
            projects.append(item)
            continue
        suggested = portfolio.suggested_phase(project, in_use, item["delivered_count"])
        item["suggested_phase_id"] = suggested["id"] if suggested else None
        to_place.append(item)
    # Who has been longest in the phase comes first; the unknown dates, on top of them.
    projects.sort(key=lambda p: (p["phase_since"] or "", p["key"]))
    to_place.sort(key=lambda p: (p["status"] in portfolio.OUTCOMES, p["key"]))
    held = portfolio.counts(every, in_use)
    return {
        "phases": [portfolio.phase_out(p, held[p["id"]]) for p in in_use],
        "projects": projects,
        "to_place": to_place,
        "limit_policy": await portfolio.limit_policy(s),
        "can_edit": user.get("role") in _ROLES,
    }


@router.get("/portfolio", summary="The projects by phase", dependencies=[On])
async def get_portfolio(
    s: AsyncSession = Depends(get_session), user: CurrentUser = Reader
) -> dict[str, Any]:
    """The phases in order with how many projects each holds, the projects, and the ones that
    still have to be placed (``to_place``), each with a suggested phase."""
    return await _overview(s, user)


class PhaseIn(BaseModel):
    #: Empty: a new phase.
    id: str | None = Field(default=None, max_length=36)
    #: Empty on a built-in phase: its own name, translated.
    name: str | None = Field(default=None, max_length=80)
    status: Literal["discovery", "active", "closed"]
    limit_max: int | None = Field(default=None, ge=1, le=999)
    is_commitment: bool = False
    is_delivery: bool = False


class PhasesIn(BaseModel):
    phases: list[PhaseIn] = Field(min_length=3, max_length=50)


@router.put("/portfolio/phases", summary="Replace the list of phases", dependencies=[On])
async def put_phases(
    payload: PhasesIn, s: AsyncSession = Depends(get_session), user: CurrentUser = Reader
) -> dict[str, Any]:
    """The whole list, in order: rename, add, remove, reorder, limit. All or nothing."""
    _require_project_write(user)
    await portfolio.lock(s)
    await portfolio.save_phases(s, [p.model_dump() for p in payload.phases])
    await s.commit()
    return await _overview(s, user)


class SettingsIn(BaseModel):
    limit_policy: Literal["signal", "block"]


@router.patch("/portfolio/settings", summary="What a full phase does", dependencies=[On])
async def patch_settings(
    payload: SettingsIn, s: AsyncSession = Depends(get_session), user: CurrentUser = Reader
) -> dict[str, Any]:
    """``signal``: the project goes in with a reason. ``block``: it does not."""
    _require_project_write(user)
    row = await s.get(ProductSettings, PRODUCT_STANDALONE)
    if row is None:
        row = ProductSettings(product_id=PRODUCT_STANDALONE, flags={}, updated_at=utcnow())
        s.add(row)
    row.portfolio_limit_policy = payload.limit_policy
    row.updated_at = utcnow()
    await s.commit()
    return {"limit_policy": payload.limit_policy}


# ---------------------------------------------------------------------------
# one project
# ---------------------------------------------------------------------------


class MoveIn(BaseModel):
    #: The id or the key of the phase.
    phase_id: str = Field(min_length=1, max_length=40)
    reason: str | None = Field(default=None, max_length=500)
    outcome: Literal["done", "cancelled"] | None = None


class PlaceIn(BaseModel):
    phase_id: str = Field(min_length=1, max_length=40)
    #: ``{phase id or key: "YYYY-MM-DD"}``; empty for the dates nobody knows.
    dates: dict[str, str | None] = Field(default_factory=dict, max_length=50)
    outcome: Literal["done", "cancelled"] | None = None


class DatesIn(BaseModel):
    dates: dict[str, str | None] = Field(max_length=50)


async def _locked(s: AsyncSession, user: CurrentUser, ref: str) -> dict[str, Any]:
    """The project, ours to change, read again after the portfolio's lock."""
    _require_project_write(user)
    project = await _get_project_or_404(s, ref)
    if not portfolio.kept_here(project):
        raise Conflict(
            "project_managed_elsewhere",
            "This project is kept in another module; change it there.",
            {"url": project.get("external_url")},
        )
    await portfolio.lock(s)
    project = await portfolio.reread(s, project)
    if project["archived"]:
        raise Conflict(
            "project_archived",
            f"{project['key']} is archived; restore it first.",
            {"project_id": project["id"]},
        )
    return project


async def _save(
    s: AsyncSession, user: CurrentUser, before: dict[str, Any], fields: dict[str, Any], now: str
) -> dict[str, Any]:
    """Write the project and what follows from it, like ``PATCH /projects/{id}``."""
    if fields:
        fields = {**fields, **on_hold.hold_values(before, fields, now)}
        if (
            before["status"] == on_hold.ON_HOLD
            and fields.get("status", on_hold.ON_HOLD) != on_hold.ON_HOLD
        ):
            await avisos.notify_project_resumed(s, {**before, **fields}, now)
        await s.execute(update(Project).where(Project.id == before["id"]).values(**fields))
    await s.commit()
    after = await _get_project_or_404(s, before["id"])
    if after["status"] != before["status"]:
        await forecast_health.after_project_change(s, after, user.get("id"))
    return await _detail(s, before["id"])


async def _detail(s: AsyncSession, project_id: str) -> dict[str, Any]:
    in_use = await portfolio.phases(s)
    project = as_dict(await s.get(Project, project_id, populate_existing=True)) or {}
    phase = portfolio.placed_phase(project, in_use) if portfolio.kept_here(project) else None
    owner = (
        await s.scalar(select(User.name).where(User.id == project["owner_id"]))
        if project["owner_id"]
        else None
    )
    counts = (await _project_counts(s)).get(project_id, {})
    return {
        "project": _project_row(project, counts, owner),
        "phase": portfolio.phase_out(phase) if phase else None,
        "in_portfolio": portfolio.kept_here(project),
        "history": await portfolio.history(s, project_id),
        "cards_in_progress": await portfolio.cards_in_progress(s, project_id),
    }


@router.get(
    "/projects/{id}/phase-history",
    summary="A project's phase, its history and its cards in progress",
    dependencies=[On],
)
async def get_phase_history(
    id: str, s: AsyncSession = Depends(get_session), user: CurrentUser = Reader
) -> dict[str, Any]:
    """When, who and why of each change, the newest first; ``informed`` marks the dates a
    person told. ``cards_in_progress`` is what closing it waits for."""
    project = await _get_project_or_404(s, id)
    return await _detail(s, project["id"])


@router.post("/projects/{id}/phase", summary="Move a project to a phase", dependencies=[On])
async def move_project(
    id: str,
    payload: MoveIn,
    s: AsyncSession = Depends(get_session),
    user: CurrentUser = Reader,
) -> dict[str, Any]:
    """Going back, closing and passing a limit ask a ``reason``; closing also asks the
    ``outcome`` and is refused while the project has cards in progress."""
    project = await _locked(s, user, id)
    in_use = await portfolio.phases(s)
    if portfolio.placed_phase(project, in_use) is None:
        raise Conflict(
            "project_not_placed",
            f"{project['key']} is not in a phase yet; place it first.",
            {"project_id": project["id"]},
        )
    now = utcnow()
    fields = await portfolio.change_phase(
        s,
        user,
        project,
        portfolio.phase_or_400(in_use, payload.phase_id),
        in_use,
        reason=payload.reason,
        outcome=payload.outcome,
        now=now,
    )
    return await _save(s, user, project, fields, now)


@router.post(
    "/projects/{id}/position", summary="Say which phase a project is in", dependencies=[On]
)
async def place_project(
    id: str,
    payload: PlaceIn,
    s: AsyncSession = Depends(get_session),
    user: CurrentUser = Reader,
) -> dict[str, Any]:
    """For a project that already existed when the portfolio was switched on. The dates are
    the real ones, kept as informed; what nobody knows stays empty."""
    project = await _locked(s, user, id)
    in_use = await portfolio.phases(s)
    now = utcnow()
    fields = await portfolio.place(
        s,
        user,
        project,
        portfolio.phase_or_400(in_use, payload.phase_id),
        in_use,
        dates={k: v for k, v in payload.dates.items() if v},
        outcome=payload.outcome,
        now=now,
    )
    return await _save(s, user, project, fields, now)


@router.put(
    "/projects/{id}/phase-dates", summary="Correct a project's informed dates", dependencies=[On]
)
async def put_phase_dates(
    id: str,
    payload: DatesIn,
    s: AsyncSession = Depends(get_session),
    user: CurrentUser = Reader,
) -> dict[str, Any]:
    """The whole set again: a date left out becomes unknown. What the Nagare recorded by
    itself, as it happened, does not change."""
    project = await _locked(s, user, id)
    in_use = await portfolio.phases(s)
    fields = await portfolio.rewrite_dates(
        s, user, project, in_use, dates={k: v for k, v in payload.dates.items() if v}
    )
    if fields:
        await s.execute(update(Project).where(Project.id == project["id"]).values(**fields))
    await s.commit()
    return await _detail(s, project["id"])


# ---------------------------------------------------------------------------
# what waits for a person (PF13)
# ---------------------------------------------------------------------------


@router.get("/portfolio/waiting", summary="The cards that wait for a person", dependencies=[On])
async def get_waiting(
    project_id: str | None = Query(None, description="Only this project (id or key)"),
    board_id: str | None = Query(None, description="Only this board"),
    page: Page = Depends(page_params()),
    s: AsyncSession = Depends(get_session),
    user: CurrentUser = Reader,
) -> dict[str, Any]:
    """Cards in the columns marked "waits for a person" and blocked cards, of every board,
    who waits longest first. ``marked_columns`` counts the marked columns."""
    if project_id:
        project_id = (await _get_project_or_404(s, project_id))["id"]
    if board_id:
        board_id = (await get_board_or_404(s, board_id))["id"]
    items = await portfolio.waiting(s, project_id=project_id, board_id=board_id)
    marked = await s.scalar(
        select(func.count())
        .select_from(BoardColumn)
        .join(Board, Board.id == BoardColumn.board_id)
        .where(
            BoardColumn.waits_for_person.is_(True),
            Board.product_id == PRODUCT_STANDALONE,
            Board.kind == "operational",
            Board.archived.is_(False),
        )
    )
    return page.envelope(*page_slice(items, page), marked_columns=int(marked or 0))


def _can_wait(column: dict[str, Any]) -> bool:
    """A card waits between entering the flow and being delivered."""
    return column["kind"] not in ("envelope", "done") and not column["is_delivery_point"]


async def _waiting_columns(s: AsyncSession, board: dict[str, Any]) -> dict[str, Any]:
    held = {
        row.column_id: int(row.total)
        for row in await s.execute(
            select(Card.column_id, func.count().label("total"))
            .where(Card.board_id == board["id"], Card.archived.is_(False))
            .group_by(Card.column_id)
        )
    }
    items = [
        {
            "id": c["id"],
            "name": c["name"],
            "waits_for_person": bool(c["waits_for_person"]),
            "can_wait": _can_wait(c),
            "card_count": held.get(c["id"], 0),
        }
        for c in await canonical_columns(s, board["id"])
    ]
    return {"board_id": board["id"], "board_name": board["name"], "items": items}


class WaitingColumnsIn(BaseModel):
    column_ids: list[str] = Field(max_length=200)


@router.get(
    "/boards/{id}/waiting-columns",
    summary="The columns where the cards wait for a person",
    dependencies=[On],
)
async def get_waiting_columns(
    id: str, s: AsyncSession = Depends(get_session), user: CurrentUser = Reader
) -> dict[str, Any]:
    return await _waiting_columns(s, await get_board_or_404(s, id))


@router.put(
    "/boards/{id}/waiting-columns",
    summary="Mark the columns where the cards wait for a person",
    dependencies=[On],
)
async def put_waiting_columns(
    id: str,
    payload: WaitingColumnsIn,
    s: AsyncSession = Depends(get_session),
    user: CurrentUser = Reader,
) -> dict[str, Any]:
    """The whole set: a column left out is unmarked."""
    board = await get_board_or_404(s, id)
    _require_project_write(user)
    require_structure_write(user, board)
    assert_board_writable(board)
    if board["kind"] != "operational":
        raise Conflict(
            "simulator_board",
            "A simulator board has no one waiting on it.",
            {"board_id": board["id"]},
        )
    columns = {c["id"]: c for c in await canonical_columns(s, board["id"])}
    wanted = set(payload.column_ids)
    wrong = sorted(c for c in wanted if c not in columns or not _can_wait(columns[c]))
    if wrong:
        raise BadRequest(
            "Only the columns between the envelope and the delivery can be marked.",
            code="column_cannot_wait",
            details={"column_ids": wrong},
        )
    for column_id, column in columns.items():
        if bool(column["waits_for_person"]) != (column_id in wanted):
            await s.execute(
                update(BoardColumn)
                .where(BoardColumn.id == column_id)
                .values(waits_for_person=column_id in wanted)
            )
    await s.commit()
    return await _waiting_columns(s, board)
