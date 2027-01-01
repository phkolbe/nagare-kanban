"""DevOps integration, F2 "where the developer waits" (NGK-134, plano DevOps §6): HTTP.

- ``devops_dev_feedback`` (Team): the card's CI time (DVO-04), its waits and the board's
  wait limits (DVO-06), and the PR status the CLI writes (DVO-05);
- ``devops_unlinked_work`` (Business): the No card box, the share of work with a card and
  the real WIP (DVO-07);
- ``devops_dependencies`` (Enterprise): "depends on" a PR, a deploy or another card, with
  the ``dependency`` blocker that lets go by itself (DVO-08).

All three start off in a Pampufa product (DV11) and on in the standalone Nagare.
"""

from __future__ import annotations

from typing import Any, Literal

from fastapi import APIRouter, Depends, Query, Request
from pydantic import BaseModel, ConfigDict, Field, model_validator
from sqlalchemy import select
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
from ..devops import core, feedback, unlinked, waits
from ..errors import BadRequest, Conflict, NotFound
from ..models import Board, Card, CardDependency, WorkItem, as_dict
from ..tenancy import current_product, in_product, set_current_product
from .devops import _bearer, _integration_by_token

router = APIRouter(tags=["devops"])

FEEDBACK = waits.FEEDBACK
UNLINKED = unlinked.FLAG
DEPENDENCIES = waits.DEPENDENCIES


class _In(BaseModel):
    model_config = ConfigDict(extra="forbid")


def _product() -> str:
    product = current_product()
    assert product, "every guard sets the product"
    return product


# ---------------------------------------------------------------------------
# DVO-04 and DVO-06: the card's CI time and waits, the board's limits
# ---------------------------------------------------------------------------


@router.get("/cards/{card_id}/ci", summary="The card's CI time, red time, reruns, flaky tests")
async def card_ci(
    card_id: str,
    s: AsyncSession = Depends(get_session),
    _flag: None = Depends(require_flag(FEEDBACK)),
) -> dict[str, Any]:
    from .cards import fetch_card

    card = await fetch_card(s, card_id)
    return await feedback.card_ci(s, card)


@router.get("/cards/{card_id}/waits", summary="What the card waits on (DVO-06)")
async def card_waits(
    card_id: str,
    s: AsyncSession = Depends(get_session),
    _flag: None = Depends(require_flag(FEEDBACK)),
) -> list[dict[str, Any]]:
    from .cards import fetch_card

    card = await fetch_card(s, card_id)
    board = as_dict(await s.get(Board, card["board_id"])) or {}
    return await waits.waits_out(s, card["id"], board)


class WaitLimitsIn(_In):
    pipeline_hours: int | None = Field(None, ge=1, le=720)
    review_hours: int | None = Field(None, ge=1, le=720)
    approval_hours: int | None = Field(None, ge=1, le=720)


def _limits_payload(board: dict[str, Any]) -> dict[str, Any]:
    limits = waits.limits_out(board)
    return {
        "board_id": board["id"],
        "pipeline_hours": limits["pipeline"],
        "review_hours": limits["review"],
        "approval_hours": limits["approval"],
        "defaults": {f"{k}_hours": v for k, v in waits.DEFAULT_LIMITS.items()},
    }


@router.get("/boards/{board_id}/wait-limits", summary="When a wait becomes a blocker")
async def get_wait_limits(
    board_id: str,
    s: AsyncSession = Depends(get_session),
    _flag: None = Depends(require_flag(FEEDBACK)),
) -> dict[str, Any]:
    return _limits_payload(await get_board_or_404(s, board_id))


@router.put(
    "/boards/{board_id}/wait-limits",
    summary="Change the wait limits (hours; null switches one off)",
)
async def set_wait_limits(
    board_id: str,
    payload: WaitLimitsIn,
    s: AsyncSession = Depends(get_session),
    _flag: None = Depends(require_flag(FEEDBACK)),
    _user: CurrentUser = Depends(require_capability("manage_boards")),
) -> dict[str, Any]:
    board = await get_board_or_404(s, board_id)
    row = await s.get(Board, board["id"])
    assert row is not None
    row.wait_pipeline_hours = payload.pipeline_hours
    row.wait_review_hours = payload.review_hours
    row.wait_approval_hours = payload.approval_hours
    await s.commit()
    # A shorter limit may already have passed: promote now rather than at the next round.
    ids = [
        str(i)
        for i in await s.scalars(
            select(Card.id).where(Card.board_id == row.id, Card.delivered_at.is_(None))
        )
    ]
    if ids:
        await waits.promote(s, card_ids=ids)
        await s.commit()
    return _limits_payload(as_dict(row) or {})


# ---------------------------------------------------------------------------
# DVO-05: the PR status (token or person)
# ---------------------------------------------------------------------------


@router.get("/pr-status", summary="What the PR shows: age, % of the SLE, class, blocker")
async def pr_status(
    request: Request,
    cards: str = Query(..., min_length=1, max_length=2000),
    s: AsyncSession = Depends(get_session),
) -> dict[str, Any]:
    token = _bearer(request)
    if token and token.startswith(core.TOKEN_PREFIX):
        await _integration_by_token(s, token, "readiness:read", request)
    else:
        user = await get_current_user(request, s)
        set_current_product(user["product_id"])
    await check_flag(s, FEEDBACK)
    keys = [k for k in cards.split(",") if k.strip()]
    if not keys:
        raise BadRequest("Give ?cards=KEY-1,KEY-2.", code="no_cards")
    return await feedback.pr_status(s, _product(), keys)


# ---------------------------------------------------------------------------
# DVO-07: work without a card
# ---------------------------------------------------------------------------


@router.get("/unlinked-work", summary="The No card box, coverage and real WIP")
async def list_unlinked(
    board_id: str | None = Query(None, max_length=60),
    ignored: bool = Query(False),
    days: int = Query(unlinked.BOX_DAYS, ge=1, le=365),
    s: AsyncSession = Depends(get_session),
    _flag: None = Depends(require_flag(UNLINKED)),
) -> dict[str, Any]:
    board = (await get_board_or_404(s, board_id))["id"] if board_id else None
    return await unlinked.box(s, _product(), board_id=board, ignored=ignored, days=days)


@router.get("/unlinked-work/count", summary="How many items are in the No card box")
async def count_unlinked(
    s: AsyncSession = Depends(get_session),
    _flag: None = Depends(require_flag(UNLINKED)),
) -> dict[str, Any]:
    return {"pending": await unlinked.pending_count(s, _product())}


async def _item(s: AsyncSession, item_id: str) -> WorkItem:
    row = await s.scalar(select(WorkItem).where(WorkItem.id == item_id, *in_product(WorkItem)))
    if row is None:
        raise NotFound("Work item", item_id, code="work_item_not_found")
    return row


class LinkIn(_In):
    card_id: str | None = Field(None, max_length=60)
    card_key: str | None = Field(None, max_length=40)


async def _card_by(s: AsyncSession, card_id: str | None, card_key: str | None) -> dict[str, Any]:
    from .cards import fetch_card

    if card_key and not card_id:
        found = await s.scalar(
            select(Card.id).where(Card.key == card_key.strip().upper(), *in_product(Card))
        )
        if not found:
            raise NotFound("Card", card_key, code="card_not_found")
        card_id = str(found)
    if not card_id:
        raise BadRequest("Give card_id or card_key.", code="card_required")
    return await fetch_card(s, card_id)


@router.post("/unlinked-work/{item_id}/link", summary="Link an item to a card")
async def link_unlinked(
    item_id: str,
    payload: LinkIn,
    s: AsyncSession = Depends(get_session),
    _flag: None = Depends(require_flag(UNLINKED)),
    user: CurrentUser = Depends(get_current_user),
) -> dict[str, Any]:
    from .cards import require_card_write

    item = await _item(s, item_id)
    card = await _card_by(s, payload.card_id, payload.card_key)
    await require_card_write(s, user, card)
    moved = await unlinked.link_item(s, item, card, resolution="linked", user_id=user.get("id"))
    return {"item": unlinked.item_out(item, card["key"]), "events": moved}


class NewCardIn(_In):
    board_id: str = Field(max_length=60)
    title: str | None = Field(None, min_length=1, max_length=500)


@router.post(
    "/unlinked-work/{item_id}/card",
    status_code=201,
    summary="Create a card in the board's Backlog for an item",
)
async def card_for_unlinked(
    item_id: str,
    payload: NewCardIn,
    request: Request,
    s: AsyncSession = Depends(get_session),
    _flag: None = Depends(require_flag(UNLINKED)),
    user: CurrentUser = Depends(get_current_user),
) -> dict[str, Any]:
    from ..schemas import CardCreate
    from .cards import board_columns, create_card

    item = await _item(s, item_id)
    if item.card_id:
        raise Conflict("work_item_linked", "This item already has a card.")
    board = await get_board_or_404(s, payload.board_id)
    columns = await board_columns(s, board["id"])
    backlog = next((c for c in columns if c["kind"] != "envelope"), None)
    if backlog is None:
        raise BadRequest("This board has no columns yet.", code="board_has_no_columns")
    title = payload.title or item.title or item.external_id
    description = "\n".join(part for part in (item.url, f"{item.kind}: {item.external_id}") if part)
    created = await create_card(
        CardCreate(
            board_id=board["id"],
            column_id=backlog["id"],
            title=title[:500],
            description=description,
        ),
        request,
        s,
        user,
    )
    from .cards import fetch_card

    card = await fetch_card(s, created["id"])
    item = await _item(s, item_id)
    moved = await unlinked.link_item(s, item, card, resolution="carded", user_id=user.get("id"))
    return {"item": unlinked.item_out(item, card["key"]), "card": created, "events": moved}


@router.post("/unlinked-work/{item_id}/ignore", summary="Leave an item out of the box")
async def ignore_unlinked(
    item_id: str,
    s: AsyncSession = Depends(get_session),
    _flag: None = Depends(require_flag(UNLINKED)),
    user: CurrentUser = Depends(require_capability("manage_cards")),
) -> dict[str, Any]:
    item = await _item(s, item_id)
    if item.card_id:
        raise Conflict("work_item_linked", "This item already has a card.")
    item.resolution = "ignored"
    item.resolved_at = utcnow()
    item.resolved_by = user.get("id")
    await s.commit()
    return unlinked.item_out(item)


@router.post("/unlinked-work/{item_id}/restore", summary="Put an ignored item back in the box")
async def restore_unlinked(
    item_id: str,
    s: AsyncSession = Depends(get_session),
    _flag: None = Depends(require_flag(UNLINKED)),
    _user: CurrentUser = Depends(require_capability("manage_cards")),
) -> dict[str, Any]:
    item = await _item(s, item_id)
    if item.resolution == "ignored":
        item.resolution = None
        item.resolved_at = None
        item.resolved_by = None
        await s.commit()
    return unlinked.item_out(item)


# ---------------------------------------------------------------------------
# DVO-08: dependencies
# ---------------------------------------------------------------------------


class DependencyIn(_In):
    kind: Literal["card", "pr", "deployment"]
    card_key: str | None = Field(None, max_length=40)
    repository: str | None = Field(None, max_length=300)
    number: str | None = Field(None, max_length=50, pattern=r"^\d{1,10}$")
    environment: str | None = Field(None, max_length=40)
    service: str | None = Field(None, max_length=200)
    version: str | None = Field(None, max_length=200)
    url: str | None = Field(None, max_length=1000, pattern=r"^https?://")
    label: str | None = Field(None, max_length=500)

    @model_validator(mode="after")
    def _complete(self) -> DependencyIn:
        needs = {
            "card": ("card_key",),
            "pr": ("repository", "number"),
            "deployment": ("environment",),
        }[self.kind]
        missing = [name for name in needs if not getattr(self, name)]
        if missing:
            raise ValueError(f"a '{self.kind}' dependency needs: {', '.join(missing)}")
        return self


async def dependency_out(
    s: AsyncSession, row: CardDependency, side: str = "depends_on"
) -> dict[str, Any]:
    target = None
    if row.target_card_id:
        found = (
            await s.execute(
                select(Card.key, Card.title, Card.board_id, Card.delivered_at, Board.name)
                .join(Board, Board.id == Card.board_id)
                .where(Card.id == row.target_card_id)
            )
        ).first()
        if found:
            target = {
                "id": row.target_card_id,
                "key": found.key,
                "title": found.title,
                "board_id": found.board_id,
                "board_name": found.name,
                "delivered": bool(found.delivered_at),
            }
    card = (
        await s.execute(select(Card.key, Card.title, Card.board_id).where(Card.id == row.card_id))
    ).first()
    return {
        "id": row.id,
        "side": side,
        "card_id": row.card_id,
        "card_key": card.key if card else None,
        "card_title": card.title if card else None,
        "kind": row.kind,
        "label": row.label,
        "url": row.url,
        "target_card": target,
        "repository": row.repository,
        "number": row.number,
        "environment": row.environment,
        "service": row.service,
        "version": row.version,
        "state": row.state,
        "created_at": row.created_at,
        "resolved_at": row.resolved_at,
        "resolved_by_event": bool(row.resolved_event_id),
    }


@router.get("/cards/{card_id}/dependencies", summary="What the card depends on, and who on it")
async def list_card_dependencies(
    card_id: str,
    s: AsyncSession = Depends(get_session),
    _flag: None = Depends(require_flag(DEPENDENCIES)),
) -> dict[str, Any]:
    from .cards import fetch_card

    card = await fetch_card(s, card_id)
    mine = (
        await s.scalars(
            select(CardDependency)
            .where(CardDependency.card_id == card["id"])
            .order_by(CardDependency.state, CardDependency.created_at)
        )
    ).all()
    theirs = (
        await s.scalars(
            select(CardDependency)
            .where(CardDependency.target_card_id == card["id"])
            .order_by(CardDependency.state, CardDependency.created_at)
        )
    ).all()
    return {
        "depends_on": [await dependency_out(s, d) for d in mine],
        "blocking": [await dependency_out(s, d, "blocking") for d in theirs],
    }


@router.post(
    "/cards/{card_id}/dependencies", status_code=201, summary="Declare a dependency (DVO-08)"
)
async def create_dependency(
    card_id: str,
    payload: DependencyIn,
    s: AsyncSession = Depends(get_session),
    _flag: None = Depends(require_flag(DEPENDENCIES)),
    user: CurrentUser = Depends(get_current_user),
) -> dict[str, Any]:
    from .cards import fetch_card, require_card_write

    card = await fetch_card(s, card_id)
    await require_card_write(s, user, card)
    target_id = None
    label = payload.label
    if payload.kind == "card":
        key = (payload.card_key or "").strip().upper()
        target = await s.scalar(select(Card).where(Card.key == key, *in_product(Card)))
        if target is None:
            raise NotFound("Card", key, code="card_not_found")
        if target.id == card["id"]:
            raise BadRequest("A card cannot depend on itself.", code="dependency_self")
        target_id = target.id
        label = label or f"{target.key} — {target.title}"
    elif payload.kind == "pr":
        label = label or f"{payload.repository}#{payload.number}"
    else:
        label = label or " ".join(
            part for part in (payload.service, payload.version, "→", payload.environment) if part
        )
    duplicate = await s.scalar(
        select(CardDependency.id).where(
            CardDependency.card_id == card["id"],
            CardDependency.state == "open",
            CardDependency.kind == payload.kind,
            CardDependency.target_card_id == target_id
            if target_id
            else CardDependency.label == label,
        )
    )
    if duplicate:
        raise Conflict("dependency_exists", "The card already depends on this.")
    row = CardDependency(
        id=new_id(),
        product_id=card["product_id"],
        card_id=card["id"],
        kind=payload.kind,
        target_card_id=target_id,
        repository=(payload.repository or "").strip() or None,
        number=payload.number,
        environment=(payload.environment or "").strip() or None,
        service=(payload.service or "").strip() or None,
        version=(payload.version or "").strip() or None,
        label=label[:500],
        url=payload.url,
        state="open",
        created_at=utcnow(),
        created_by=user.get("id"),
    )
    s.add(row)
    await s.flush()
    if target_id:
        delivered = await s.scalar(select(Card.delivered_at).where(Card.id == target_id))
        if delivered:
            row.state = "resolved"
            row.resolved_at = row.created_at
    if row.state == "open":
        await waits.open_dependency_wait(s, row)
        await waits.tell_target(s, row, row.created_at)
    await s.commit()
    return await dependency_out(s, row)


async def _dependency(s: AsyncSession, dependency_id: str) -> CardDependency:
    row = await s.scalar(
        select(CardDependency).where(
            CardDependency.id == dependency_id, *in_product(CardDependency)
        )
    )
    if row is None:
        raise NotFound("Dependency", dependency_id, code="dependency_not_found")
    return row


@router.post("/dependencies/{dependency_id}/resolve", summary="Mark a dependency as done")
async def resolve_dependency(
    dependency_id: str,
    s: AsyncSession = Depends(get_session),
    _flag: None = Depends(require_flag(DEPENDENCIES)),
    user: CurrentUser = Depends(get_current_user),
) -> dict[str, Any]:
    from .cards import fetch_card, require_card_write

    row = await _dependency(s, dependency_id)
    await require_card_write(s, user, await fetch_card(s, row.card_id))
    await waits.resolve_dependency(s, row, utcnow(), user_id=user.get("id"))
    await s.commit()
    return await dependency_out(s, row)


@router.delete("/dependencies/{dependency_id}", summary="Remove a dependency")
async def delete_dependency(
    dependency_id: str,
    s: AsyncSession = Depends(get_session),
    _flag: None = Depends(require_flag(DEPENDENCIES)),
    user: CurrentUser = Depends(get_current_user),
) -> dict[str, Any]:
    from .cards import fetch_card, require_card_write

    row = await _dependency(s, dependency_id)
    await require_card_write(s, user, await fetch_card(s, row.card_id))
    # Its blocker lets go first (the wait goes with the dependency).
    await waits.resolve_dependency(s, row, utcnow(), user_id=user.get("id"))
    await s.delete(row)
    await s.commit()
    return {"ok": True}


@router.get("/dependencies", summary="The product's dependencies (the map)")
async def list_dependencies(
    state: Literal["open", "resolved", "all"] = Query("open"),
    s: AsyncSession = Depends(get_session),
    _flag: None = Depends(require_flag(DEPENDENCIES)),
) -> list[dict[str, Any]]:
    query = select(CardDependency).where(*in_product(CardDependency))
    if state != "all":
        query = query.where(CardDependency.state == state)
    rows = (await s.scalars(query.order_by(CardDependency.created_at).limit(500))).all()
    return [await dependency_out(s, d) for d in rows]
