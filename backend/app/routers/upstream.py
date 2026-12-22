"""Cost of delay, triage and discard with a reason (NGK-150, UP1–UP9) — the routes.

* ``GET /boards/{id}/triage`` — the upstream options ranked by CD3 (UP3);
* ``POST /cards/{id}/discard`` — ``{reason, note}``: the card leaves the board, *discarded*
  before the commitment point and *aborted* after it (UP5); ``PATCH archived: false`` brings
  it back and clears the exit;
* ``GET /boards/{id}/metrics/discard`` — the discard and abort rates of the window (UP7);
* ``/discard-reasons`` — the product's list (UP4), edited like the card types;
* ``/cost-of-delay/settings`` — scale or money, and the days per size (UP1, UP2).

Reading needs ``read_boards_metrics``; discarding, the same right as archiving a card;
the list and the settings, ``manage_boards``. Every route sits behind the flag (UP9).
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from typing import Any, Literal

from fastapi import APIRouter, Depends, status
from kawa.model import exit_kind
from kawa.time import Calendar
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import func, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from ..config import ROLE_CAPABILITIES
from ..db import new_id, utcnow
from ..deps import (
    CurrentUser,
    get_board_or_404,
    get_current_user,
    get_session,
    require_capability,
    require_flag,
)
from ..errors import BadRequest, Conflict, NotFound
from ..flow.metrics import DEFAULT_WINDOW_DAYS, _parse_bound
from ..integration import close_card
from ..models import Card, DiscardReason, ProductSettings
from ..settings import zone as settings_zone
from ..tenancy import product_for_new_rows
from ..upstream import (
    DEFAULT_REASONS,
    FLAG,
    SIZES,
    cod_settings,
    discard_stats,
    materialise_reasons,
    product_reasons,
    reason_key_from_name,
    triage,
)
from .cards import _bool, card_payload, fetch_card, record_event, require_card_write
from .metrics import common_filters

router = APIRouter(tags=["upstream"], dependencies=[Depends(require_flag(FLAG))])

__all__ = ["router"]


# ---------------------------------------------------------------------------
# triage and rates
# ---------------------------------------------------------------------------


@router.get("/boards/{id}/triage", summary="The upstream options ranked by CD3")
async def get_triage(
    id: str,
    s: AsyncSession = Depends(get_session),
    user: CurrentUser = Depends(require_capability("read_boards_metrics")),
) -> dict[str, Any]:
    """UP3: cost of delay ÷ duration for every open upstream card, best first."""
    return await triage(s, await get_board_or_404(s, id))


@router.get(
    "/boards/{id}/metrics/discard",
    summary="Discard rate upstream and abort rate downstream, with the reasons",
)
async def get_discard_rate(
    id: str,
    filters: dict[str, Any] = Depends(common_filters),
    s: AsyncSession = Depends(get_session),
    user: CurrentUser = Depends(require_capability("read_boards_metrics")),
) -> dict[str, Any]:
    """UP7: discarded ÷ (discarded + committed) and aborted ÷ (aborted + delivered)."""
    board = await get_board_or_404(s, id)
    # a janela vai de meia-noite a meia-noite do fuso do workspace, como nas Métricas (KAWA-D10)
    calendar = Calendar(await s.run_sync(settings_zone))
    end = _parse_bound(filters.get("to"), end_of_day=True, calendar=calendar) or datetime.now(UTC)
    start = _parse_bound(filters.get("frm"), end_of_day=False, calendar=calendar) or (
        end - timedelta(days=DEFAULT_WINDOW_DAYS)
    )
    if start > end:
        start, end = end, start
    return await discard_stats(s, board, start, end, project_id=filters.get("project_id"))


# ---------------------------------------------------------------------------
# discard / abort
# ---------------------------------------------------------------------------


class DiscardIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    reason: str = Field(min_length=1, max_length=20)
    note: str | None = Field(default=None, max_length=500)


@router.post("/cards/{card_id}/discard", summary="Discard (or abort) a card with a reason")
async def discard_card(
    card_id: str,
    body: DiscardIn,
    s: AsyncSession = Depends(get_session),
    user: CurrentUser = Depends(get_current_user),
) -> dict[str, Any]:
    """UP5: before the commitment point the card is *discarded*, after it *aborted*.

    Both archive the card and keep the reason; the history says who and why.
    """
    row = await fetch_card(s, card_id)
    board = await require_card_write(s, user, row)
    if _bool(row.get("archived")):
        raise Conflict("card_archived", "The card is already out of the board.", {"id": row["id"]})
    if row.get("delivered_at"):
        raise Conflict(
            "card_delivered",
            "A delivered card is not discarded: archive it instead.",
            {"id": row["id"]},
        )
    reasons = {r["key"]: r for r in await product_reasons(s, str(row["product_id"]))}
    reason = reasons.get(body.reason)
    if reason is None or reason["archived"]:
        raise BadRequest(
            f"“{body.reason}” is not a discard reason of this product.",
            code="invalid_discard_reason",
            details={
                "reason": body.reason,
                "allowed": [k for k, r in reasons.items() if not r["archived"]],
            },
        )
    note = " ".join((body.note or "").split()) or None
    if body.reason == "other" and not note:
        raise BadRequest("Say why in a few words.", code="discard_note_required")
    kind = exit_kind(committed=bool(row.get("committed_at")))
    now = utcnow()
    await s.execute(
        update(Card)
        .where(Card.id == row["id"])
        .values(
            archived=True,
            exit_kind=kind,
            exit_reason=body.reason,
            exit_note=note,
            exited_at=now,
        )
    )
    record_event(
        s,
        row,
        "archived",
        actor_id=user["id"],
        field=kind,
        old_value=body.reason,
        new_value=note,
        at=now,
    )
    await close_card(s, row, delivered=False)
    await s.commit()
    return card_payload(await fetch_card(s, row["id"]), board=board)


# ---------------------------------------------------------------------------
# the product's reasons (UP4)
# ---------------------------------------------------------------------------


class ReasonIn(BaseModel):
    name: str = Field(min_length=1, max_length=80)


class ReasonPatch(BaseModel):
    #: Empty (``null``) on a reason of the default list goes back to the screens' label.
    name: str | None = Field(default=None, max_length=80)
    archived: bool | None = None


class ReasonOrder(BaseModel):
    keys: list[str] = Field(min_length=1, max_length=100)


async def _reasons(s: AsyncSession, user: CurrentUser) -> dict[str, Any]:
    product = product_for_new_rows()
    return {
        "product_id": product,
        "items": await product_reasons(s, product),
        "can_edit": user.get("role") in ROLE_CAPABILITIES["manage_boards"],
    }


async def _reason_row(s: AsyncSession, key: str) -> DiscardReason:
    row = await s.scalar(
        select(DiscardReason).where(
            DiscardReason.product_id == product_for_new_rows(), DiscardReason.key == key
        )
    )
    if row is None:
        raise NotFound("Discard reason", key, code="discard_reason_not_found")
    return row


def _clean(name: str | None) -> str | None:
    return " ".join((name or "").split()) or None


async def _active_others(s: AsyncSession, key: str) -> int:
    return int(
        await s.scalar(
            select(func.count())
            .select_from(DiscardReason)
            .where(
                DiscardReason.product_id == product_for_new_rows(),
                DiscardReason.key != key,
                DiscardReason.archived.is_(False),
            )
        )
        or 0
    )


async def _name_taken(s: AsyncSession, name: str, key: str | None = None) -> None:
    rows = await s.scalars(
        select(DiscardReason).where(DiscardReason.product_id == product_for_new_rows())
    )
    for row in rows:
        if row.key != key and row.name and row.name.casefold() == name.casefold():
            raise Conflict(
                "discard_reason_name_taken",
                f"There is already a reason called “{name}”.",
                {"name": name, "key": row.key},
            )


@router.get("/discard-reasons", summary="The product's discard reasons (archived ones included)")
async def list_reasons(
    s: AsyncSession = Depends(get_session),
    user: CurrentUser = Depends(require_capability("read_boards_metrics")),
) -> dict[str, Any]:
    return await _reasons(s, user)


@router.post(
    "/discard-reasons", status_code=status.HTTP_201_CREATED, summary="Add a discard reason"
)
async def create_reason(
    payload: ReasonIn,
    s: AsyncSession = Depends(get_session),
    user: CurrentUser = Depends(require_capability("manage_boards")),
) -> dict[str, Any]:
    product = product_for_new_rows()
    name = _clean(payload.name)
    if name is None:
        raise BadRequest("Give the reason a name.", code="discard_reason_name_required")
    await materialise_reasons(s, product)
    await _name_taken(s, name)
    rows = (await s.scalars(select(DiscardReason).where(DiscardReason.product_id == product))).all()
    s.add(
        DiscardReason(
            id=new_id(),
            product_id=product,
            key=reason_key_from_name(name, {row.key for row in rows}),
            name=name,
            position=max((row.position for row in rows), default=-1) + 1,
            archived=False,
            created_at=utcnow(),
        )
    )
    await s.commit()
    return await _reasons(s, user)


@router.patch("/discard-reasons/{key}", summary="Rename, archive or bring back a discard reason")
async def update_reason(
    key: str,
    payload: ReasonPatch,
    s: AsyncSession = Depends(get_session),
    user: CurrentUser = Depends(require_capability("manage_boards")),
) -> dict[str, Any]:
    await materialise_reasons(s, product_for_new_rows())
    row = await _reason_row(s, key)
    changes = payload.model_dump(exclude_unset=True)
    if "name" in changes:
        name = _clean(changes["name"])
        if name is None and key not in DEFAULT_REASONS:
            raise BadRequest("Give the reason a name.", code="discard_reason_name_required")
        if name is not None:
            await _name_taken(s, name, key)
        row.name = name
    if changes.get("archived") is True and not row.archived:
        if await _active_others(s, key) == 0:
            raise Conflict(
                "discard_reason_last_active",
                "The product needs at least one reason in use.",
                {"key": key},
            )
        row.archived = True
    elif changes.get("archived") is False:
        row.archived = False
    await s.commit()
    return await _reasons(s, user)


@router.post("/discard-reasons/order", summary="Put the product's discard reasons in a new order")
async def order_reasons(
    payload: ReasonOrder,
    s: AsyncSession = Depends(get_session),
    user: CurrentUser = Depends(require_capability("manage_boards")),
) -> dict[str, Any]:
    product = product_for_new_rows()
    await materialise_reasons(s, product)
    rows = {
        row.key: row
        for row in await s.scalars(select(DiscardReason).where(DiscardReason.product_id == product))
    }
    if sorted(payload.keys) != sorted(rows):
        raise BadRequest(
            "The new order must list every reason of the product once.",
            code="discard_reason_order_mismatch",
            details={"keys": sorted(rows)},
        )
    for position, key in enumerate(payload.keys):
        rows[key].position = position
    await s.commit()
    return await _reasons(s, user)


@router.delete("/discard-reasons/{key}", summary="Remove a discard reason no card has")
async def delete_reason(
    key: str,
    s: AsyncSession = Depends(get_session),
    user: CurrentUser = Depends(require_capability("manage_boards")),
) -> dict[str, Any]:
    product = product_for_new_rows()
    await materialise_reasons(s, product)
    row = await _reason_row(s, key)
    used = int(
        await s.scalar(
            select(func.count())
            .select_from(Card)
            .where(Card.product_id == product, Card.exit_reason == key)
        )
        or 0
    )
    if used:
        raise Conflict(
            "discard_reason_in_use",
            f"{used} card(s) left with this reason: archive it instead, so they keep it.",
            {"key": key, "cards": used},
        )
    if not row.archived and await _active_others(s, key) == 0:
        raise Conflict(
            "discard_reason_last_active",
            "The product needs at least one reason in use.",
            {"key": key},
        )
    await s.delete(row)
    await s.commit()
    return await _reasons(s, user)


# ---------------------------------------------------------------------------
# settings (UP1, UP2)
# ---------------------------------------------------------------------------


class CodSettingsIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    mode: Literal["scale", "money"] | None = None
    #: days per size (``xs``..``xl``); ``null`` goes back to the default table
    size_days: dict[str, float] | None = None


async def _settings_out(s: AsyncSession, user: CurrentUser) -> dict[str, Any]:
    out = await cod_settings(s, product_for_new_rows())
    out["can_edit"] = user.get("role") in ROLE_CAPABILITIES["manage_boards"]
    return out


@router.get("/cost-of-delay/settings", summary="Scale or money, and the days per size")
async def get_cod_settings(
    s: AsyncSession = Depends(get_session),
    user: CurrentUser = Depends(require_capability("read_boards_metrics")),
) -> dict[str, Any]:
    return await _settings_out(s, user)


@router.put("/cost-of-delay/settings", summary="Change the cost of delay settings")
async def put_cod_settings(
    body: CodSettingsIn,
    s: AsyncSession = Depends(get_session),
    user: CurrentUser = Depends(require_capability("manage_boards")),
) -> dict[str, Any]:
    changes = body.model_dump(exclude_unset=True)
    if "size_days" in changes and changes["size_days"] is not None:
        days = changes["size_days"]
        wrong = [k for k, v in days.items() if k not in SIZES or not (0 < float(v) <= 3650)]
        if wrong:
            raise BadRequest(
                "Days per size go from xs to xl, each above 0 and up to 3650.",
                code="invalid_size_days",
                details={"sizes": sorted(wrong)},
            )
    product = product_for_new_rows()
    row = await s.get(ProductSettings, product)
    if row is None:
        row = ProductSettings(product_id=product, flags={}, updated_at=utcnow())
        s.add(row)
    if "mode" in changes:
        row.cod_mode = changes["mode"]
    if "size_days" in changes:
        row.size_days = (
            None
            if changes["size_days"] is None
            else {k: float(v) for k, v in changes["size_days"].items()}
        )
    row.updated_at = utcnow()
    await s.commit()
    return await _settings_out(s, user)
