"""The AI functions (decisoes-nagare §25): proposals and answers, never silent changes.

* ``POST /ai/write-card`` (NGK-190) — a card proposal from a rough text, or a better version
  of an existing card. The person applies it with ``POST /cards`` or ``PATCH /cards/{id}``
  passing ``ai_assist: "write_card"``.
* ``POST /ai/classify`` (NGK-192) — the type, the class of service and the demand type the AI
  suggests for a card being written or an existing one (the fast model).
* ``POST /ai/similar`` (NGK-191) — open and delivered cards about the same work, likely
  duplicates first, and the answer to "have we done something like this?". A local search
  narrows the cards first; with nothing close, no call is made.
* ``POST /ai/cards/{id}/summary`` (NGK-195), ``POST /ai/ask`` (NGK-193),
  ``POST /ai/boards/{id}/weekly-summary`` (NGK-194), ``POST /ai/boards/{id}/blocker-causes``
  (NGK-196) and ``POST /ai/boards/{id}/refinement`` (NGK-197) — answers and notes; the notes
  stay (``GET /ai/notes``).

Everything is guarded by the ``ai`` flag, the provider set up, the function switched on, the
person's daily limit and the month's caps (:func:`..ai.service.run`). Writing functions ask
for the right to write on the board; reading functions only for a signed-in person.
"""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from ..ai import boards as ai_boards
from ..ai import cards as ai_cards
from ..ai import service
from ..deps import (
    CurrentUser,
    check_flag,
    get_current_user,
    get_session,
    require_board_write,
)
from ..errors import BadRequest
from ..models import BoardColumn
from ..schemas import AiFunction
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


class CardTextIn(BaseModel):
    """A card being written (``board_id`` and the text) or an existing card (``card_id``)."""

    model_config = ConfigDict(extra="forbid")

    board_id: str | None = None
    title: str = Field(default="", max_length=500)
    description: str | None = Field(default=None, max_length=20000)
    card_id: str | None = None


async def _card_text(
    s: AsyncSession, payload: CardTextIn
) -> tuple[dict[str, Any], str, str | None, dict[str, Any] | None]:
    """The board, the title and the description to look at, and the card when there is one."""
    if payload.card_id:
        card = await fetch_card(s, payload.card_id)
        return await load_board(s, card["board_id"]), card["title"], card.get("description"), card
    if payload.board_id and len(payload.title.strip()) >= 3:
        board = await load_board(s, payload.board_id)
        return board, payload.title.strip(), payload.description, None
    raise BadRequest("Give the board and the card's title, or the card.", code="validation_error")


@router.post("/ai/classify", summary="Suggest the type, class and demand type (NGK-192)")
async def classify(
    payload: CardTextIn,
    s: AsyncSession = Depends(get_session),
    user: CurrentUser = Depends(get_current_user),
) -> dict[str, Any]:
    """A suggestion; the person applies it with ``ai_assist: "classify"``."""
    board, title, description, _card = await _card_text(s, payload)
    require_board_write(user, board)
    return await ai_cards.classify(s, user, board, title, description)


@router.post("/ai/similar", summary="Similar cards and likely duplicates (NGK-191)")
async def similar(
    payload: CardTextIn,
    s: AsyncSession = Depends(get_session),
    user: CurrentUser = Depends(get_current_user),
) -> dict[str, Any]:
    """Read-only: open and delivered cards about the same work, the duplicates first."""
    _board, title, description, card = await _card_text(s, payload)
    return await ai_cards.similar(s, user, title, description, exclude=card["id"] if card else None)


# ---------------------------------------------------------------------------
# reading functions: notes and answers (NGK-193 to NGK-197)
# ---------------------------------------------------------------------------


@router.get("/ai/notes", summary="The AI notes of a board or a card (newest first)")
async def list_notes(
    function: AiFunction,
    board_id: str | None = None,
    card_id: str | None = None,
    limit: int = Query(20, ge=1, le=100),
    s: AsyncSession = Depends(get_session),
    user: CurrentUser = Depends(get_current_user),
) -> dict[str, Any]:
    """What the AI wrote and stays: summaries, weekly summaries, causes, refinement."""
    await check_flag(s, service.FLAG)
    if card_id:
        card = await fetch_card(s, card_id)
        board_id = card["board_id"]
    if not board_id:
        raise BadRequest("Give the board or the card.", code="validation_error")
    await load_board(s, board_id)
    items = await ai_boards.notes(
        s, function=function, board_id=board_id, card_id=card_id, limit=limit
    )
    return {"items": items}


@router.post("/ai/cards/{card_id}/summary", summary="Summarise a long card (NGK-195)")
async def card_summary(
    card_id: str,
    s: AsyncSession = Depends(get_session),
    user: CurrentUser = Depends(get_current_user),
) -> dict[str, Any]:
    """Where the card stands, what was decided and what is missing; kept as a note."""
    card = await fetch_card(s, card_id)
    column = await s.scalar(select(BoardColumn.name).where(BoardColumn.id == card["column_id"]))
    return await ai_boards.card_summary(s, user, card, column)


class AskIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    board_id: str
    question: str = Field(min_length=3, max_length=2000)


@router.post("/ai/ask", summary="Ask the board a question (NGK-193)")
async def ask(
    payload: AskIn,
    s: AsyncSession = Depends(get_session),
    user: CurrentUser = Depends(get_current_user),
) -> dict[str, Any]:
    """The answer with the cards and charts that show it; WIP limits are proposals."""
    board = await load_board(s, payload.board_id)
    return await ai_boards.ask_board(s, user, board, payload.question)


@router.post("/ai/boards/{board_id}/weekly-summary", summary="The week's summary, now (NGK-194)")
async def weekly_summary(
    board_id: str,
    s: AsyncSession = Depends(get_session),
    user: CurrentUser = Depends(get_current_user),
) -> dict[str, Any]:
    """Kept on the board; the bell tells the master, the administrators and who asked."""
    board = await load_board(s, board_id)
    return await ai_boards.weekly_summary(s, user, board)


class BlockersIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    days: int = Field(default=30, ge=7, le=180)


@router.post("/ai/boards/{board_id}/blocker-causes", summary="Blockers by probable cause (NGK-196)")
async def blocker_causes(
    board_id: str,
    payload: BlockersIn | None = None,
    s: AsyncSession = Depends(get_session),
    user: CurrentUser = Depends(get_current_user),
) -> dict[str, Any]:
    """Groups, actions for the improvement meeting and what held the flow back; kept."""
    board = await load_board(s, board_id)
    return await ai_boards.blocker_causes(s, user, board, (payload or BlockersIn()).days)


class RefinementIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    #: Only this card (from its AI tab); empty: every card before the commitment point.
    card_id: str | None = None


@router.post("/ai/boards/{board_id}/refinement", summary="Prepare the refinement (NGK-197)")
async def refinement(
    board_id: str,
    payload: RefinementIn | None = None,
    s: AsyncSession = Depends(get_session),
    user: CurrentUser = Depends(get_current_user),
) -> dict[str, Any]:
    """Questions, what is missing and a suggested size per card; the size is a proposal."""
    board = await load_board(s, board_id)
    require_board_write(user, board)
    card_id = (payload or RefinementIn()).card_id
    if card_id:
        card = await fetch_card(s, card_id)
        if card["board_id"] != board["id"]:
            raise BadRequest("The card is on another board.", code="validation_error")
    return await ai_boards.refinement(s, user, board, card_id)
