"""Correcting the real dates of a card's timeline (NGK-144, RM-30, decisions DT1 to DT5).

The API stamps every date as "now". Loads of old cards and the ``nagare-sync`` used to fix
the real dates with SQL on the database, around the API, the card's history and the audit
trail. ``PATCH /cards/{id}/timeline`` does it through the API (Paulo, 11/12 and 18/12/2026):

- **DT1, the whole timeline:** the card's creation date and the date of each movement of
  its history. Everything derived from them is recalculated in the same transaction: the
  commitment (``committed_at``), the delivery (``delivered_at``), the opening of the
  envelope (``opened_at``), the time in each column (``seconds_in_from_column``) and the
  history lines the moves wrote (``card_events`` of the creation, of each move and of the
  commitment, delivery and opening they stamped). The card's other dates (comments,
  blockers, tasks, field edits) keep when they happened (Paulo, 18/12/2026).
- **DT2, only an existing card:** a load still creates and moves through the API and
  corrects the dates at the end.
- **DT3, master and administrator.**
- **DT4:** each correction is one history line (``card_events``, ``updated``/``timeline``)
  with who, the before and after of every date that changed and a mandatory reason; and a
  fact of its own in the audit ledger (``timeline``), whose sealed move entries are never
  rewritten (Paulo, 18/12/2026).
- **DT5:** the creation comes strictly before the first movement, each movement strictly
  after the previous one (the order of the movements never changes), and nothing after now.

A date sent without an offset (``2026-11-12T14:00`` or ``2026-11-12``) is read in the
product's time zone, the one the reports use (Paulo, 18/12/2026).
"""

from __future__ import annotations

import json
import logging
from datetime import UTC, date, datetime, time
from itertools import pairwise
from typing import Any
from zoneinfo import ZoneInfo

from fastapi import APIRouter, Depends
from pydantic import BaseModel, ConfigDict, Field, field_validator
from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession

from ..db import seconds_between, utcnow
from ..deps import CurrentUser, get_current_user, get_session
from ..errors import BadRequest, Forbidden
from ..models import Card, CardEvent, CardMovement, as_dict
from ..schemas import OpenSchema
from ..settings import zone
from ..sqltypes import to_iso
from .cards import (
    board_columns,
    card_payload,
    column_order,
    commitment_column,
    delivery_column,
    fetch_card,
    load_board,
    lock_board,
    record_event,
    require_card_write,
)

log = logging.getLogger("nagare.timeline")

router = APIRouter(tags=["cards"])

__all__ = ["CORRECT_ROLES", "TimelineCorrection", "correct_timeline", "parse_moment", "router"]

#: DT3: who corrects the dates (the people who may force a card back, without ``system``).
CORRECT_ROLES = frozenset({"master", "administrator"})

#: The history lines a move writes in its own instant: they follow their movement.
_MOVE_FIELDS = frozenset({"committed_at", "delivered_at", "wip_exceeded"})


class MovementDate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    movement_id: str = Field(min_length=1, max_length=64)
    moved_at: str = Field(min_length=1, max_length=40)


class TimelineCorrection(BaseModel):
    """``PATCH /cards/{id}/timeline`` body: the new dates and why.

    ``created_at`` and each ``movements[]`` item are optional: what is not sent keeps its
    date, and the checks of DT5 run on the whole timeline after the change. The creation
    movement (the card entering its first column) is not sent: it follows ``created_at``.
    """

    model_config = ConfigDict(extra="forbid")

    created_at: str | None = Field(default=None, max_length=40)
    movements: list[MovementDate] = Field(default_factory=list, max_length=500)
    reason: str = Field(min_length=1, max_length=1000)

    @field_validator("reason")
    @classmethod
    def _reason(cls, value: str) -> str:
        value = value.strip()
        if not value:
            raise ValueError("the reason is mandatory")
        return value


class TimelineResult(OpenSchema):
    card: dict[str, Any]
    movements: list[dict[str, Any]] = Field(default_factory=list)
    changes: list[dict[str, Any]] = Field(default_factory=list)
    reason: str
    event_id: str


# ---------------------------------------------------------------------------
# dates
# ---------------------------------------------------------------------------


def parse_moment(value: str, tz: ZoneInfo, field: str) -> str:
    """An ISO date or instant as the API's ``Z`` text; without an offset, in ``tz``."""
    text = str(value).strip()
    try:
        if len(text) == 10 and text.count("-") == 2:
            moment = datetime.combine(date.fromisoformat(text), time(0, 0), tzinfo=tz)
        else:
            if text.endswith(("Z", "z")):
                text = text[:-1] + "+00:00"
            moment = datetime.fromisoformat(text)
            if moment.tzinfo is None:
                moment = moment.replace(tzinfo=tz)
    except ValueError:
        raise BadRequest(
            f"{field}: {value!r} is not an ISO-8601 date or instant.",
            code="invalid_instant",
            details={"field": field, "value": value},
        ) from None
    return to_iso(moment.astimezone(UTC))


def _later(a: str, b: str) -> bool:
    """``a`` strictly after ``b`` (both ``Z`` text of the same precision)."""
    return (seconds_between(b, a) or 0.0) > 0


# ---------------------------------------------------------------------------
# the correction
# ---------------------------------------------------------------------------


async def correct_timeline(
    s: AsyncSession, user: CurrentUser, card_ref: str, body: TimelineCorrection
) -> dict[str, Any]:
    if user.get("role") not in CORRECT_ROLES:
        raise Forbidden(
            "Only a master or an administrator corrects the dates of a card.",
            code="timeline_forbidden",
            details={"allowed_for": sorted(CORRECT_ROLES)},
        )
    card = await fetch_card(s, card_ref)
    board = await require_card_write(s, user, card)
    if body.created_at is None and not body.movements:
        raise BadRequest(
            "Send the new creation date, movement dates or both.",
            code="nothing_to_correct",
            details={"card_id": card["id"]},
        )

    tz = await s.run_sync(zone)
    now = utcnow()
    await lock_board(s, board["id"])
    fresh = as_dict(await s.get(Card, card["id"], populate_existing=True)) or {}
    moves = [
        as_dict(m) or {}
        for m in await s.scalars(
            select(CardMovement)
            .where(CardMovement.card_id == card["id"])
            .order_by(CardMovement.moved_at, CardMovement.id)
        )
    ]
    columns = await board_columns(s, board["id"])
    by_column = {c["id"]: c for c in columns}
    order = column_order(columns)

    # -- the new dates asked for ------------------------------------------------
    creation = moves[0] if moves and moves[0].get("from_column_id") is None else None
    by_id = {m["id"]: m for m in moves}
    asked: dict[str, str] = {}
    for item in body.movements:
        move = by_id.get(item.movement_id)
        if move is None:
            raise BadRequest(
                "That movement is not in this card's history.",
                code="movement_not_on_card",
                details={"card_id": card["id"], "movement_id": item.movement_id},
            )
        if creation is not None and move["id"] == creation["id"]:
            raise BadRequest(
                "The creation movement follows the card's creation date: send created_at.",
                code="creation_movement_follows_created_at",
                details={"card_id": card["id"], "movement_id": item.movement_id},
            )
        if move["id"] in asked:
            raise BadRequest(
                "The same movement was sent twice.",
                code="movement_repeated",
                details={"movement_id": move["id"]},
            )
        asked[move["id"]] = parse_moment(item.moved_at, tz, f"movements[{move['id']}]")
    old_created = fresh["created_at"]
    new_created = (
        parse_moment(body.created_at, tz, "created_at")
        if body.created_at is not None
        else old_created
    )

    # -- the timeline after the change: creation, then each movement in its order ------
    points: list[dict[str, Any]] = []
    if creation is None:
        points.append({"what": "created_at", "move": None, "old": old_created, "new": new_created})
    for move in moves:
        is_creation = creation is not None and move["id"] == creation["id"]
        points.append(
            {
                "what": "created_at" if is_creation else "movement",
                "move": move,
                "old": move["moved_at"],
                "new": new_created if is_creation else asked.get(move["id"], move["moved_at"]),
            }
        )

    def label(point: dict[str, Any]) -> dict[str, Any]:
        move = point["move"]
        if point["what"] == "created_at" or move is None:
            return {"what": "created_at", "at": point["new"]}
        return {
            "what": "movement",
            "movement_id": move["id"],
            "from": by_column.get(move.get("from_column_id") or "", {}).get("name"),
            "to": by_column.get(move["to_column_id"], {}).get("name"),
            "at": point["new"],
        }

    # -- what derives from the timeline (DT1) ------------------------------------
    new_of_move = {p["move"]["id"]: p["new"] for p in points if p["move"] is not None}
    commitment = commitment_column(columns)
    delivery = delivery_column(columns)

    def first(predicate: Any) -> str | None:
        return next((p["new"] for p in points if p["move"] and predicate(p["move"])), None)

    def by_old(old: str | None) -> str | None:
        """Fallback: the point that carried the old date (a board changed since)."""
        return next((p["new"] for p in points if p["old"] == old), None)

    derived: dict[str, str | None] = {}
    if fresh.get("committed_at"):
        rule = (
            first(lambda m: order.get(m["to_column_id"], -1) >= order[commitment["id"]])
            if commitment is not None
            else None
        )
        derived["committed_at"] = rule or by_old(fresh["committed_at"]) or fresh["committed_at"]
    if fresh.get("delivered_at"):
        rule = first(lambda m: m["to_column_id"] == delivery["id"]) if delivery else None
        derived["delivered_at"] = rule or by_old(fresh["delivered_at"]) or fresh["delivered_at"]
    if fresh.get("opened_at"):
        opening = first(
            lambda m: (
                by_column.get(m.get("from_column_id") or "", {}).get("kind") == "envelope"
                and by_column.get(m["to_column_id"], {}).get("kind") != "envelope"
            )
        )
        derived["opened_at"] = opening or new_created

    # -- the changes, for the history line and the ledger ---------------------------
    changes: list[dict[str, Any]] = []
    if new_created != old_created:
        changes.append({"what": "created_at", "before": old_created, "after": new_created})
    for point in points:
        if point["what"] == "movement" and point["new"] != point["old"]:
            entry = label(point)
            entry.pop("at")
            changes.append({**entry, "before": point["old"], "after": point["new"]})
    for field, value in derived.items():
        if value != fresh.get(field):
            changes.append({"what": field, "before": fresh.get(field), "after": value})
    if not changes:
        raise BadRequest(
            "The dates sent are the ones the card already has.",
            code="nothing_to_correct",
            details={"card_id": card["id"]},
        )

    # -- DT5, on the whole timeline after the change ------------------------------
    for point in points:  # nothing after now
        if _later(point["new"], now):
            raise BadRequest(
                "A date of the timeline is in the future.",
                code="timeline_in_future",
                details={"card_id": card["id"], "now": now, **label(point)},
            )
    for previous, point in pairwise(points):  # each strictly after the previous
        if not _later(point["new"], previous["new"]):
            raise BadRequest(
                "The dates are out of order: the creation comes before the first movement "
                "and each movement after the previous one.",
                code="timeline_out_of_order",
                details={"card_id": card["id"], "previous": label(previous), "this": label(point)},
            )

    # -- write -----------------------------------------------------------------
    await s.execute(
        update(Card).where(Card.id == card["id"]).values(created_at=new_created, **derived)
    )
    previous_at: str | None = new_created if creation is None else None
    for point in points:
        move = point["move"]
        if move is None:
            continue
        is_creation = creation is not None and move["id"] == creation["id"]
        seconds = (
            None
            if is_creation or previous_at is None
            else round(max(0.0, seconds_between(previous_at, point["new"]) or 0.0))
        )
        if point["new"] != move["moved_at"] or seconds != move.get("seconds_in_from_column"):
            await s.execute(
                update(CardMovement)
                .where(CardMovement.id == move["id"])
                .values(moved_at=point["new"], seconds_in_from_column=seconds)
            )
        previous_at = point["new"]

    await _move_events(s, card["id"], fresh, points, new_of_move, derived, by_column, new_created)

    content = {"reason": body.reason, "changes": changes}
    event_id = record_event(
        s,
        card,
        "updated",
        actor_id=user["id"],
        field="timeline",
        new_value=json.dumps(content, ensure_ascii=False),
        at=now,
    )
    if board.get("kind") == "operational":
        await _ledger(s, card, board, user, content, now)
    await s.commit()

    updated = await fetch_card(s, card["id"])
    movements = [
        as_dict(m) or {}
        for m in await s.scalars(
            select(CardMovement)
            .where(CardMovement.card_id == card["id"])
            .order_by(CardMovement.moved_at, CardMovement.id)
        )
    ]
    return {
        "card": card_payload(updated, now=now, board=await load_board(s, board["id"])),
        "movements": [
            {
                "id": m["id"],
                "from_column_id": m.get("from_column_id"),
                "from_column": by_column.get(m.get("from_column_id") or "", {}).get("name"),
                "to_column_id": m["to_column_id"],
                "to_column": by_column.get(m["to_column_id"], {}).get("name"),
                "moved_at": m["moved_at"],
                "seconds_in_from_column": m.get("seconds_in_from_column"),
            }
            for m in movements
        ],
        "changes": changes,
        "reason": body.reason,
        "event_id": event_id,
    }


async def _move_events(
    s: AsyncSession,
    card_id: str,
    fresh: dict[str, Any],
    points: list[dict[str, Any]],
    new_of_move: dict[str, str],
    derived: dict[str, str | None],
    by_column: dict[str, dict[str, Any]],
    new_created: str,
) -> None:
    """Carry the history lines the creation and the moves wrote to their new instants.

    A move writes its lines in its own instant (second precision), so a line follows the
    movement that has its old instant. When several movements of a load shared one second,
    a ``moved`` line is matched by its columns (or its rework), the commitment, delivery and
    opening lines take the card's new dates, and anything else the last of them.
    """
    groups: dict[str, list[dict[str, Any]]] = {}
    for point in points:
        if point["move"] is not None:
            groups.setdefault(point["old"], []).append(point["move"])
    events = [
        as_dict(e) or {}
        for e in await s.scalars(
            select(CardEvent).where(CardEvent.card_id == card_id).order_by(CardEvent.created_at)
        )
    ]
    used: set[tuple[str | None, str]] = set()
    for event in events:
        kind, field = event["event_type"], event.get("field")
        target: str | None = None
        values: dict[str, Any] = {}
        if kind == "created":
            target = new_created
        elif kind == "opened_envelope" and event["created_at"] in groups:
            target = derived.get("opened_at") or new_of_move[groups[event["created_at"]][-1]["id"]]
        elif kind == "updated" and field in _MOVE_FIELDS and event["created_at"] in groups:
            if field in ("committed_at", "delivered_at") and derived.get(field):
                target = derived[field]
                values["new_value"] = derived[field]
            else:
                target = new_of_move[groups[event["created_at"]][-1]["id"]]
        elif kind == "moved" and event["created_at"] in groups:
            group = groups[event["created_at"]]
            match = None
            if len(group) > 1:
                for move in group:
                    names = (
                        by_column.get(move.get("from_column_id") or "", {}).get("name"),
                        by_column.get(move["to_column_id"], {}).get("name"),
                    )
                    if field == "rework":
                        fits = move.get("rework_category") == event.get("old_value")
                    else:
                        fits = names == (event.get("old_value"), event.get("new_value"))
                    if fits and (field, move["id"]) not in used:
                        match = move
                        break
            match = match or group[-1]
            used.add((field, match["id"]))
            target = new_of_move[match["id"]]
        if target is None:
            continue
        if target != event["created_at"] or values:
            await s.execute(
                update(CardEvent)
                .where(CardEvent.id == event["id"])
                .values(created_at=target, **values)
            )


async def _ledger(
    s: AsyncSession,
    card: dict[str, Any],
    board: dict[str, Any],
    user: CurrentUser,
    content: dict[str, Any],
    now: str,
) -> None:
    """The correction as a fact of its own in the audit ledger (its sealed moves stay)."""
    from ..devops import audit

    def write(sync: Any) -> None:
        conn = sync.connection()
        person = audit._people(conn, [user.get("id")]).get(str(user.get("id")))
        entry = audit._entry(
            board["product_id"],
            "timeline",
            card["id"],
            now,
            [card["id"]],
            audit._who(person),
            {
                "card": audit._card_ref(audit._cards(conn, [card["id"]]).get(card["id"])),
                "board": {"id": board["id"], "name": board.get("name")},
                "by": person,
                **content,
            },
            now,
        )
        audit.write(conn, [entry])

    try:
        await s.run_sync(write)
    except Exception:  # pragma: no cover - the trail never fails the write
        log.exception("timeline.audit_failed")


@router.patch(
    "/cards/{card_id}/timeline",
    response_model=TimelineResult,
    summary="Correct the real dates of a card: creation and movements (NGK-144)",
)
async def patch_timeline(
    card_id: str,
    body: TimelineCorrection,
    s: AsyncSession = Depends(get_session),
    user: CurrentUser = Depends(get_current_user),
) -> dict[str, Any]:
    """DT1 to DT5: master and administrator; a mandatory reason; dates in order and not in
    the future; commitment, delivery, envelope opening and time in each column recalculated;
    one history line and one audit fact per correction."""
    return await correct_timeline(s, user, card_id, body)
