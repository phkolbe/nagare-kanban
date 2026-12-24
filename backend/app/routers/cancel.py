"""Leave the board with a reason, and open a new card from one that left (PPLAT-568).

* ``POST /cards/{id}/discard`` — ``{reason, note, confirm}`` (NGK-150, UP5): *discarded*
  before the commitment point, *aborted* after it;
* ``POST /cards/{id}/reopen`` — products only: a **new** card from a cancelled one;
* ``GET /boards/{id}/cancelled`` — the cards that left with a reason, newest first;
* ``GET /discard-reasons`` — the reasons to pick from.

In the Pampufa products cancelling is part of the board, whatever the plan and the switches
say; in the standalone Nagare it stays behind the ``cost_of_delay`` flag (UP9). Whoever edits
the card cancels it and opens it again.
"""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, Response, status
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy.ext.asyncio import AsyncSession

from ..cancel import (
    NOTE_MAX,
    cancel_card,
    cancelled_cards,
    previous_and_next,
    reopen_card,
    target_board,
)
from ..deps import (
    CurrentUser,
    assert_board_writable,
    check_flag,
    get_board_or_404,
    get_current_user,
    get_session,
    require_board_write,
    require_capability,
)
from ..models import PRODUCT_STANDALONE
from ..tenancy import set_current_product
from ..upstream import FLAG
from .cards import card_payload, fetch_card, require_card_write
from .upstream import reasons_out


async def _enabled(
    s: AsyncSession = Depends(get_session), user: CurrentUser = Depends(get_current_user)
) -> None:
    set_current_product(user["product_id"])
    if user["product_id"] == PRODUCT_STANDALONE:
        await check_flag(s, FLAG)


router = APIRouter(tags=["upstream"], dependencies=[Depends(_enabled)])

__all__ = ["router"]


class DiscardIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    reason: str = Field(min_length=1, max_length=20)
    note: str | None = Field(default=None, max_length=NOTE_MAX)
    #: A card with a court deadline is only cancelled with the confirmation spelled out.
    confirm: bool = False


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
    await cancel_card(
        s,
        row,
        reason=body.reason,
        note=body.note,
        actor_id=user["id"],
        confirmed=body.confirm,
    )
    await s.commit()
    return card_payload(await fetch_card(s, row["id"]), board=board)


@router.post(
    "/cards/{card_id}/reopen",
    status_code=status.HTTP_201_CREATED,
    summary="Open a new card from one that left the board (Pampufa products)",
)
async def open_again(
    card_id: str,
    response: Response,
    s: AsyncSession = Depends(get_session),
    user: CurrentUser = Depends(get_current_user),
) -> dict[str, Any]:
    """The cancelled card stays as it is. Asking again answers the same new card (``200``)."""
    row = await fetch_card(s, card_id)
    board = await target_board(s, row)
    require_board_write(user, board)
    assert_board_writable(board)
    card, created = await reopen_card(s, row, dict(user))
    await s.commit()
    if not created:
        response.status_code = status.HTTP_200_OK
    fresh = await fetch_card(s, card["id"])
    return {
        **card_payload(fresh, board=board),
        **await previous_and_next(s, fresh),
        "created": created,
    }


@router.get("/boards/{id}/cancelled", summary="The cards that left the board with a reason")
async def list_cancelled(
    id: str,
    s: AsyncSession = Depends(get_session),
    user: CurrentUser = Depends(require_capability("read_boards_metrics")),
) -> dict[str, Any]:
    return await cancelled_cards(s, await get_board_or_404(s, id))


@router.get("/discard-reasons", summary="The product's discard reasons (archived ones included)")
async def list_reasons(
    s: AsyncSession = Depends(get_session),
    user: CurrentUser = Depends(require_capability("read_boards_metrics")),
) -> dict[str, Any]:
    return await reasons_out(s, user)
