"""The AI functions (decisoes-nagare §25): proposals and answers, never silent changes.

* ``POST /ai/write-card`` (NGK-190) — a card proposal from a rough text, or a better version
  of an existing card. The person applies it with ``POST /cards`` or ``PATCH /cards/{id}``
  passing ``ai_assist: "write_card"``.

Everything is guarded by the ``ai`` flag, the provider set up, the function switched on, the
person's daily limit and the month's caps (:func:`..ai.service.run`). Writing functions ask
for the right to write on the board; reading functions only for a signed-in person.
"""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy.ext.asyncio import AsyncSession

from ..ai import cards as ai_cards
from ..deps import CurrentUser, get_current_user, get_session, require_board_write
from ..errors import BadRequest
from .cards import fetch_card, load_board

router = APIRouter(tags=["ai"])

__all__ = ["router"]


class WriteCardIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    board_id: str | None = None
    #: The rough request; optional when improving a card (then it says what to change).
    text: str = Field(default="", max_length=20000)
    #: Improve this card instead of writing a new one.
    card_id: str | None = None


@router.post("/ai/write-card", summary="Propose a card written from a rough text (NGK-190)")
async def write_card(
    payload: WriteCardIn,
    s: AsyncSession = Depends(get_session),
    user: CurrentUser = Depends(get_current_user),
) -> dict[str, Any]:
    """A proposal: nothing is written until a person applies it."""
    card = None
    if payload.card_id:
        card = await fetch_card(s, payload.card_id)
        board = await load_board(s, card["board_id"])
    elif payload.board_id and len(payload.text.strip()) >= 3:
        board = await load_board(s, payload.board_id)
    else:
        raise BadRequest(
            "Give the board and the text of the request, or the card to improve.",
            code="validation_error",
        )
    require_board_write(user, board)
    return await ai_cards.write_card(s, user, board, payload.text, card)
