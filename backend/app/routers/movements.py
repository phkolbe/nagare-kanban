"""Card movement, history and audit — SPEC §6.

Every rule in SPEC §6 is enforced here, in one transaction per move:

1. forward-only against the **unified** column ordering (upstream before
   downstream), backward rejected with ``backward_move_blocked``;
2. ``force`` by a master/administrator records ``is_backward = 1`` plus an audit
   event; on a board with ``allow_rework`` (DV6, NGK-132) whoever can move sends a
   card back as a **rework**, with a category and a reason written on the movement,
   except out of the delivery column (decision of the Paulo, 06/12/2026);
3. entering the commitment column stamps ``committed_at`` — once, immutably;
4. entering the delivery column stamps ``delivered_at`` — once, immutably;
5. a sealed envelope card cannot move at all;
6. column, group and whole-flow WIP maxima are checked *inside* the same
   transaction as the insert. Under the product's ``wip_policy = signal`` (DV4/DV5,
   the default since NGK-132) the move passes and is signalled — the card's
   ``over_wip`` mark, a history line, ``wip_breaches`` and ``wip_override`` on the
   movement (REP-13) and the bell once per episode; under ``block`` two simultaneous
   moves can never both slip past the same limit and ``expedite`` bypasses the
   **column** maximum only;
7. WIP minima never block — they surface as ``starving`` warnings;
8. the ``card_movements`` row carries ``seconds_in_from_column``, measured from
   the previous movement (or from card creation for the first move).

The movement log is the substrate for every metric in the product: CFD, lead
time, flow efficiency, aging and the Monte Carlo simulator all replay these
rows. A missing or wrong row is not a cosmetic bug, it is a wrong forecast.
"""

from __future__ import annotations

import json
from typing import Any, Literal

from fastapi import APIRouter, Depends, Query
from sqlalchemy import func, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from .. import on_hold, policies
from ..config import REWORK_CATEGORIES
from ..db import new_id, seconds_between, utcnow
from ..deps import CurrentUser, get_current_user, get_session, require_flag
from ..devops import outbound
from ..devops import rules as devops_rules
from ..errors import BadRequest, Conflict, NotFound
from ..flow.intervals import Interval, TouchWait, touch_wait
from ..integration import close_card
from ..models import (
    BoardColumn,
    Card,
    CardEvent,
    CardMovement,
    CardTask,
    User,
    as_dict,
)
from ..paging import Page, page_params, page_slice
from ..schemas import (
    MovementSource,
    MoveRequest,
    MoveResult,
    OpenSchema,
    ReorderRequest,
    ReorderResult,
)
from .cards import (
    assert_wip_room,
    board_columns,
    breaches_out,
    card_payload,
    column_order,
    commitment_column,
    delivery_column,
    dwell_intervals,
    fetch_card,
    flow_totals,
    interval_out,
    load_board,
    lock_board,
    movement_row,
    movement_select,
    next_position,
    record_event,
    require_card_write,
    signal_wip,
    wip_status,
)

router = APIRouter(tags=["movements"])

__all__ = ["MoveBody", "move_card", "reorder_card", "router"]

#: Roles allowed to force a backward move (SPEC §6.2). ``system``: a service whose own record
#: went back (CONS-2: the SR Adv step returned to "a fazer") brings its card along.
FORCE_ROLES = frozenset({"master", "administrator", "system"})


class MoveBody(MoveRequest):
    """``POST /cards/{id}/move`` body.

    Extends the shared :class:`MoveRequest` with the provenance of the move so
    that the MCP server and the simulator can label their rows correctly; the
    UI never needs to send it.
    """

    source: MovementSource | None = None


class HistoryOut(OpenSchema):
    """``GET /cards/{id}/history`` — movements and events merged into one story."""

    card_id: str
    movements: list[dict[str, Any]] = []
    events: list[dict[str, Any]] = []
    timeline: list[dict[str, Any]] = []
    dwell: list[dict[str, Any]] = []
    totals: dict[str, Any] = {}


# ---------------------------------------------------------------------------
# formatting helpers
# ---------------------------------------------------------------------------


def humanize_seconds(seconds: float | None) -> str | None:
    """Render a duration the way a person reads a board: ``3d 4h``, ``45m``."""
    if seconds is None:
        return None
    total = int(max(0.0, float(seconds)))
    days, rest = divmod(total, 86400)
    hours, rest = divmod(rest, 3600)
    minutes, secs = divmod(rest, 60)
    if days:
        return f"{days}d {hours}h" if hours else f"{days}d"
    if hours:
        return f"{hours}h {minutes}m" if minutes else f"{hours}h"
    if minutes:
        return f"{minutes}m"
    return f"{secs}s"


def _quote(value: Any) -> str:
    return "—" if value in (None, "") else f"“{value}”"


# ---------------------------------------------------------------------------
# WIP policy evaluation for one move
# ---------------------------------------------------------------------------


# ---------------------------------------------------------------------------
# the move itself
# ---------------------------------------------------------------------------


async def move_card(
    s: AsyncSession,
    user: CurrentUser,
    card_ref: str,
    to_column_id: str,
    *,
    note: str | None = None,
    force: bool = False,
    source: str | None = None,
    rework_category: str | None = None,
    rework_reason: str | None = None,
    event_id: str | None = None,
    policy_checked: list[str] | None = None,
    automatic: bool = False,
    cause: str | None = None,
) -> dict[str, Any]:
    """Move one card forward through the flow, enforcing every SPEC §6 rule.

    ``event_id`` (NGK-133) names the DevOps event behind the move — an automatic event rule
    or a proposal a person accepted; the history says so.

    ``policy_checked`` (NGK-159, PE3) are the exit criteria of the column being left that the
    person ticked. On a board with explicit policies, a forward move that leaves any of them
    unticked is a policy exception — recorded, never refused. ``automatic`` marks a move
    nobody confirmed (an event rule, a service bringing its card along): it never counts.

    A card of a project on hold does not move (NGK-245, OH1): ``project_on_hold``. When the
    move is ``automatic`` the refusal is first written in the card's history and committed
    (OH3), with ``cause`` saying in a few words what asked for the move.

    Returns the :class:`~backend.app.schemas.MoveResult` payload: the updated
    card, the movement row that was written, the recomputed WIP status for the
    board, whether an expedite override was used, and any advisory warnings.
    """
    card = await fetch_card(s, card_ref)
    board = await require_card_write(s, user, card)
    columns = await board_columns(s, board["id"])
    by_id = {column["id"]: column for column in columns}
    order = column_order(columns)

    target = by_id.get(to_column_id)
    if target is None:
        exists = await s.scalar(select(BoardColumn.id).where(BoardColumn.id == to_column_id))
        if exists is None:
            raise NotFound("Column", to_column_id, code="column_not_found")
        raise BadRequest(
            "That column belongs to a different board.",
            code="column_board_mismatch",
            details={"board_id": board["id"], "column_id": to_column_id},
        )

    origin = by_id.get(card["column_id"])
    if origin is None:  # pragma: no cover - foreign keys make this unreachable
        raise BadRequest(
            "This card is not sitting in a column of its board.",
            code="card_column_mismatch",
            details={"card_id": card["id"], "column_id": card["column_id"]},
        )

    if card.get("archived"):
        raise Conflict(
            "card_archived",
            f"{card['key']} is archived; restore it before moving it.",
            {"card_id": card["id"]},
        )
    paused = await on_hold.project_on_hold(s, card.get("project_id"), board)
    if paused is not None and target["id"] != origin["id"]:
        if automatic and await on_hold.record_not_moved(s, card, paused, target["name"], cause):
            await s.commit()
        raise on_hold.refusal(paused, "its cards do not move.", [card["key"]])
    if card.get("envelope_state") == "sealed":
        raise Conflict(
            "envelope_sealed",
            f"{card['key']} is still a sealed envelope — open it before moving it.",
            {"card_id": card["id"], "envelope_state": "sealed"},
        )
    if target["id"] == origin["id"]:
        raise Conflict(
            "same_column_move",
            f"{card['key']} is already in {_quote(origin['name'])}.",
            {"card_id": card["id"], "column_id": origin["id"]},
        )

    commitment = commitment_column(columns)
    delivery = delivery_column(columns)
    is_backward = order[target["id"]] < order[origin["id"]]
    reason = (rework_reason or "").strip() or None
    wants_rework = bool(rework_category or reason)
    allow_rework = bool(board.get("allow_rework"))
    is_rework = False
    if is_backward and allow_rework and (wants_rework or not force):
        # DV6: the board allows sending a card back as a recorded rework.
        if card.get("delivered_at") or (delivery is not None and origin["id"] == delivery["id"]):
            raise Conflict(
                "rework_after_delivery",
                f"{card['key']} was already delivered: a delivered card is not sent back "
                "(open a new card for what was found).",
                {"card_id": card["id"], "from_column_id": origin["id"]},
            )
        if rework_category not in REWORK_CATEGORIES or not reason:
            raise BadRequest(
                "Sending a card back needs a category and a reason.",
                code="rework_reason_required",
                details={
                    "card_id": card["id"],
                    "categories": list(REWORK_CATEGORIES),
                    "rework_category": rework_category,
                },
            )
        is_rework = True
    elif wants_rework and not is_backward:
        raise BadRequest(
            "A rework reason only goes with a move back.",
            code="rework_not_backward",
            details={"card_id": card["id"], "to_column_id": target["id"]},
        )
    elif wants_rework and not allow_rework:
        raise Conflict(
            "rework_not_allowed",
            "This board does not allow sending cards back as rework.",
            {"card_id": card["id"], "board_id": board["id"]},
        )
    if is_backward and not is_rework and not (force and user.get("role") in FORCE_ROLES):
        raise Conflict(
            "backward_move_blocked",
            f"Cards flow forward only: {_quote(origin['name'])} sits after "
            f"{_quote(target['name'])} in this value stream.",
            {
                "card_id": card["id"],
                "from_column_id": origin["id"],
                "from_column": origin["name"],
                "to_column_id": target["id"],
                "to_column": target["name"],
                "from_position": order[origin["id"]],
                "to_position": order[target["id"]],
                "force_allowed_for": sorted(FORCE_ROLES),
                "forced": bool(force),
                "allow_rework": allow_rework,
            },
        )

    # -- PE3: the exit criteria of the column being left (a forward move made by someone)
    policy_unmet: list[str] = []
    if (
        not is_backward
        and not automatic
        and (source or "") not in policies.AUTOMATIC_SOURCES
        and origin.get("exit_criteria")
        and await policies.policies_active(s, board)
    ):
        policy_unmet = policies.unmet_criteria(origin, policy_checked)

    now = utcnow()

    # Commitment is crossing the point of no return, not merely touching one
    # particular column: a card pushed straight from the replenishment queue
    # into Build is committed too, and metrics that assume otherwise silently
    # lose it. Delivery, by contrast, is exactly the terminal column.
    will_commit = (
        not card.get("committed_at")
        and commitment is not None
        and order[target["id"]] >= order[commitment["id"]]
    )
    will_deliver = (
        not card.get("delivered_at") and delivery is not None and target["id"] == delivery["id"]
    )

    # Re-read inside the write transaction: the WIP check and the insert
    # have to see the same snapshot, otherwise two moves can both find room
    # for the last slot in a column.
    await lock_board(s, board["id"])
    fresh = as_dict(await s.get(Card, card["id"], populate_existing=True))
    if fresh is None:  # pragma: no cover - deleted between the reads
        raise NotFound("Card", card["id"], code="card_not_found")
    if fresh["column_id"] != origin["id"]:
        raise Conflict(
            "card_moved_elsewhere",
            f"{card['key']} was moved by someone else while you were deciding.",
            {"card_id": card["id"], "column_id": fresh["column_id"]},
        )

    # -- column, group and whole-flow policies (expedite bypasses the column only)
    check = await assert_wip_room(
        s,
        board,
        target,
        service_class=card.get("service_class"),
        origin_group_id=origin.get("group_id"),
        was_in_flight=bool(fresh["committed_at"]) and not fresh["delivered_at"],
        will_be_in_flight=bool(fresh["committed_at"] or will_commit)
        and not (fresh["delivered_at"] or will_deliver),
    )
    wip_override, warnings = check.override, list(check.warnings)

    # -- measure the interval that is closing now ------------------------
    previous = await s.scalar(
        select(CardMovement.moved_at)
        .where(CardMovement.card_id == card["id"])
        .order_by(CardMovement.moved_at.desc(), CardMovement.id.desc())
        .limit(1)
    )
    since = previous if previous else fresh["created_at"]
    seconds_in_from_column = seconds_between(since, now)
    seconds_in_from_column = (
        None if seconds_in_from_column is None else round(max(0.0, seconds_in_from_column))
    )

    movement_id = new_id()
    movement_row_new = CardMovement(
        id=movement_id,
        card_id=card["id"],
        board_id=board["id"],
        from_column_id=origin["id"],
        to_column_id=target["id"],
        from_segment=origin["segment"],
        to_segment=target["segment"],
        moved_at=now,
        moved_by=user["id"],
        seconds_in_from_column=seconds_in_from_column,
        note=note,
        is_backward=bool(is_backward),
        source=source or ("api" if user.get("role") == "system" else "ui"),
        wip_override=bool(wip_override),
        wip_breaches=breaches_out(check),
        rework_category=rework_category if is_rework else None,
        rework_reason=reason if is_rework else None,
        event_id=event_id,
    )
    if policy_unmet:
        # Only set when there is an exception: an unset JSON column stays SQL NULL.
        movement_row_new.policy_unmet = policy_unmet
    s.add(movement_row_new)

    position = await next_position(s, target["id"])
    values: dict[str, Any] = {
        "column_id": target["id"],
        "position": position,
        "over_wip": check.override,
    }
    # committed_at / delivered_at are stamped once and never rewritten.
    if will_commit:
        values["committed_at"] = now
    if will_deliver:
        values["delivered_at"] = now
    await s.execute(update(Card).where(Card.id == card["id"]).values(**values))

    record_event(
        s,
        card,
        "moved",
        actor_id=user["id"],
        field="column",
        old_value=origin["name"],
        new_value=target["name"],
        at=now,
    )
    if is_rework:
        # DV6 — the rework is the board's policy, not an exception: its own history line,
        # with the category and the person's reason.
        record_event(
            s,
            card,
            "moved",
            actor_id=user["id"],
            field="rework",
            old_value=rework_category,
            new_value=reason,
            at=now,
        )
    elif is_backward:
        # SPEC §6.2 — a forced backward move is an exception to the flow
        # policy and must be visible as such in the audit trail.
        record_event(
            s,
            card,
            "moved",
            actor_id=user["id"],
            field="backward_override",
            old_value=origin["name"],
            new_value=target["name"],
            at=now,
        )
    if policy_unmet:
        # PE3: left the column without ticking every exit criterion — the policy exception,
        # with the column (old_value) and what was left unticked (new_value, a JSON list).
        record_event(
            s,
            card,
            "moved",
            actor_id=user["id"],
            field="policy_exception",
            old_value=origin["name"],
            new_value=json.dumps(policy_unmet, ensure_ascii=False),
            at=now,
        )
    if will_commit:
        record_event(
            s,
            card,
            "updated",
            actor_id=user["id"],
            field="committed_at",
            new_value=now,
            at=now,
        )
    if will_deliver:
        record_event(
            s,
            card,
            "updated",
            actor_id=user["id"],
            field="delivered_at",
            new_value=now,
            at=now,
        )
        # A delivered providência card concludes the providência on the Pampufa
        # (NG10); the webhook is queued in this same transaction.
        await close_card(s, card, delivered=True)
    await signal_wip(s, check, card, board, user, now)
    # NGK-133: the Nagare's own events to the product's subscriptions, in this transaction.
    await outbound.card_moved(
        s,
        card=card,
        board=board,
        columns=columns,
        origin=origin,
        target=target,
        actor=user,
        committed=bool(will_commit),
        delivered=bool(will_deliver),
        rework=(rework_category, reason) if is_rework else None,
        breaches=breaches_out(check) or [],
        at=now,
    )
    await s.commit()
    # NGK-133: proposals this card passed close, and a move waiting for a slot in the
    # column just freed is made (wip_policy = block).
    await devops_rules.after_move(s, board, card["id"], origin["id"])
    # NGK-134: a delivered card frees who depended on it; a card that crossed the commitment
    # point gets its dependency blockers (DVO-08).
    from ..devops import waits as devops_waits

    await devops_waits.after_move(s, card["id"])

    # -- post-move advisory signals -----------------------------------------
    status = await wip_status(s, board, columns)
    for column in (origin, target):
        cell = status["columns"].get(column["id"], {})
        if cell.get("state") == "under":
            warnings.append(
                f"{_quote(column['name'])} is starving: {cell['count']} in progress "
                f"against a WIP minimum of {cell['min']}."
            )
        elif cell.get("state") == "over" and column["id"] == target["id"] and not wip_override:
            warnings.append(
                f"{_quote(column['name'])} is over its WIP maximum ({cell['count']}/{cell['max']})."
            )
    flow_cell = status["flow"]
    if flow_cell.get("state") == "over":
        warnings.append(
            f"The whole flow is over its WIP maximum ({flow_cell['count']}/{flow_cell['max']})."
        )
    elif flow_cell.get("state") == "under":
        warnings.append(
            f"The flow is starving: {flow_cell['count']} in flight against a minimum of "
            f"{flow_cell['min']}."
        )
    if is_rework:
        warnings.append(
            f"Sent back as rework ({origin['name']} → {target['name']}); the lead time keeps "
            "counting from the first commitment."
        )
    elif is_backward:
        warnings.append(
            f"Backward move recorded against flow policy and flagged in the audit trail "
            f"({origin['name']} → {target['name']})."
        )
    if policy_unmet:
        warnings.append(
            f"Left {_quote(origin['name'])} without: {'; '.join(policy_unmet)} "
            "(a policy exception, in the history and in REP-13)."
        )
    if card.get("is_blocked"):
        warnings.append(f"{card['key']} is still blocked; the blocker was carried over.")
    if will_deliver:
        open_tasks = int(
            await s.scalar(
                select(func.count()).where(
                    CardTask.card_id == card["id"], CardTask.is_done.is_(False)
                )
            )
            or 0
        )
        if open_tasks:
            warnings.append(
                f"Delivered with {open_tasks} task{'s' if open_tasks > 1 else ''} still open."
            )

    updated = await fetch_card(s, card["id"])
    movement = (await s.execute(movement_select().where(CardMovement.id == movement_id))).first()
    payload = movement_row(movement) if movement is not None else {}
    payload["is_backward"] = bool(payload.get("is_backward"))

    return {
        "card": card_payload(updated, now=now, board=board),
        "movement": payload,
        "wip_override": wip_override,
        "warnings": warnings,
        "wip": status,
        "committed": bool(will_commit),
        "delivered": bool(will_deliver),
        "from_column": {"id": origin["id"], "name": origin["name"], "kind": origin["kind"]},
        "to_column": {"id": target["id"], "name": target["name"], "kind": target["kind"]},
        "seconds_in_from_column": seconds_in_from_column,
        "duration_in_from_column": humanize_seconds(seconds_in_from_column),
        "is_backward": bool(is_backward),
        "is_rework": is_rework,
        "wip_breaches": breaches_out(check) or [],
        "policy_unmet": policy_unmet,
    }


@router.post(
    "/cards/{card_id}/move",
    response_model=MoveResult,
    summary="Move a card forward through the flow (SPEC §6)",
)
async def move(
    card_id: str,
    payload: MoveBody,
    s: AsyncSession = Depends(get_session),
    user: CurrentUser = Depends(get_current_user),
) -> dict[str, Any]:
    """Move a card and return the card, the movement, the new WIP and warnings.

    Confirmation dialogs are a frontend concern driven by ``board.confirm_moves``
    (SPEC §6.9); this endpoint never asks, it decides.
    """
    return await move_card(
        s,
        user,
        card_id,
        payload.to_column_id,
        note=payload.note,
        force=payload.force,
        source=payload.source,
        rework_category=payload.rework_category,
        rework_reason=payload.rework_reason,
        policy_checked=payload.policy_checked,
    )


# ---------------------------------------------------------------------------
# order inside a column (NGK-129, 29/11/2026)
# ---------------------------------------------------------------------------


async def reorder_card(
    s: AsyncSession,
    user: CurrentUser,
    card_ref: str,
    *,
    before: str | None = None,
    after: str | None = None,
) -> dict[str, Any]:
    """Put a card right before (or after) a neighbour of its own column.

    The order is free and shared by everyone on the board (Paulo's decision). It is not a
    movement: no ``card_movements`` row, so lead time, CFD, aging and the forecasts never
    see it; only a ``card_events`` line (``updated``/``position``, 1-based places) records
    it. The column's non-archived cards are renumbered ``0..n-1`` in the new order, which
    also clears the ties older data may carry. A sealed envelope may be reordered: it does
    not leave its column, which is all that rule protects.
    """
    card = await fetch_card(s, card_ref)
    board = await require_card_write(s, user, card)
    if card.get("archived"):
        raise Conflict(
            "card_archived",
            f"{card['key']} is archived; restore it before reordering it.",
            {"card_id": card["id"]},
        )

    await lock_board(s, board["id"])
    fresh = as_dict(await s.get(Card, card["id"], populate_existing=True))
    if fresh is None:  # pragma: no cover - deleted between the reads
        raise NotFound("Card", card["id"], code="card_not_found")
    column_id = fresh["column_id"]
    rows = (
        await s.execute(
            select(Card.id, Card.key, Card.position)
            .where(Card.column_id == column_id, Card.archived.is_(False))
            .order_by(Card.position, Card.created_at, Card.id)
        )
    ).all()
    ids = [row.id for row in rows]
    by_ref = {row.key: row.id for row in rows} | {row.id: row.id for row in rows}

    ref = before if before is not None else after
    neighbour = by_ref.get(ref or "")
    if neighbour is None:
        # Most often someone moved that card away while this person was dragging.
        raise Conflict(
            "reorder_neighbor_elsewhere",
            f"The card to reorder {card['key']} against is not in its column any more.",
            {"card_id": card["id"], "column_id": column_id, "neighbor": ref},
        )
    if neighbour == card["id"]:
        raise BadRequest(
            "A card cannot be placed next to itself.",
            code="reorder_self",
            details={"card_id": card["id"]},
        )

    from_rank = ids.index(card["id"])
    rest = [card_id for card_id in ids if card_id != card["id"]]
    slot = rest.index(neighbour) + (0 if before is not None else 1)
    order = [*rest[:slot], card["id"], *rest[slot:]]
    to_rank = order.index(card["id"])
    changed = order != ids

    if changed:
        now = utcnow()
        current = {row.id: row.position for row in rows}
        for position, card_id in enumerate(order):
            if current[card_id] != position:
                await s.execute(update(Card).where(Card.id == card_id).values(position=position))
        record_event(
            s,
            card,
            "updated",
            actor_id=user["id"],
            field="position",
            old_value=from_rank + 1,
            new_value=to_rank + 1,
            at=now,
        )
    await s.commit()

    updated = await fetch_card(s, card["id"])
    return {
        "card": card_payload(updated, board=board),
        "column_id": column_id,
        "from_rank": from_rank + 1,
        "to_rank": to_rank + 1,
        "changed": changed,
        "order": order,
    }


@router.post(
    "/cards/{card_id}/reorder",
    response_model=ReorderResult,
    summary="Change a card's place inside its own column (not a movement)",
)
async def reorder(
    card_id: str,
    payload: ReorderRequest,
    s: AsyncSession = Depends(get_session),
    user: CurrentUser = Depends(get_current_user),
) -> dict[str, Any]:
    """Place the card right before or after another card of the same column.

    Free order, shared by the whole board; a history line, never a movement, so no
    metric changes. ``changed`` is false (and nothing is written) when the card already
    sits there.
    """
    return await reorder_card(
        s, user, card_id, before=payload.before_card_id, after=payload.after_card_id
    )


# ---------------------------------------------------------------------------
# history
# ---------------------------------------------------------------------------


async def _movements(s: AsyncSession, card_id: str) -> list[dict[str, Any]]:
    """A card's movements, chronological (the id breaks ties: UUID v7 is ordered)."""
    rows = await s.execute(
        movement_select()
        .where(CardMovement.card_id == card_id)
        .order_by(CardMovement.moved_at, CardMovement.id)
    )
    return [movement_row(row) for row in rows]


async def _events(s: AsyncSession, card_id: str) -> list[dict[str, Any]]:
    """A card's audit events with the actor's name, chronological."""
    rows = await s.execute(
        select(CardEvent, User.name.label("actor_name"))
        .outerjoin(User, User.id == CardEvent.actor_id)
        .where(CardEvent.card_id == card_id)
        .order_by(CardEvent.created_at, CardEvent.id)
    )
    out = []
    for row in rows:
        data = as_dict(row[0]) or {}
        data["actor_name"] = row._mapping["actor_name"]
        out.append(data)
    return out


#: Sort rank for entries that share a timestamp: a card is created, then moved,
#: and only afterwards edited.
_RANK = {"created": 0, "movement": 1}


def _event_label(event: dict[str, Any]) -> str:
    """A sentence a human can read in the drawer, for one audit row."""
    field = event.get("field")
    old, new = event.get("old_value"), event.get("new_value")
    kind = event["event_type"]
    if kind == "created":
        return f"Created in {_quote(new)}" if new else "Created"
    if kind == "moved":
        if field == "backward_override":
            return f"Backward move forced from {_quote(old)} to {_quote(new)}"
        if field == "policy_exception":
            # NGK-159 (PE3): left the column without ticking every exit criterion.
            try:
                unmet = json.loads(new or "[]")
            except ValueError:
                unmet = [new]
            return f"Left {_quote(old)} without: {'; '.join(str(u) for u in unmet)}"
        return f"Moved from {_quote(old)} to {_quote(new)}"
    if kind == "blocked":
        return f"Blocked — {new}" if new else "Blocked"
    if kind == "unblocked":
        return f"Unblocked — {old}" if old else "Unblocked"
    if kind == "commented":
        return "Commented"
    if kind == "task_added":
        return f"Task added: {new}"
    if kind == "task_completed":
        return f"Task completed: {new}"
    if kind == "opened_envelope":
        return "Envelope opened"
    if kind == "archived" and field in ("discarded", "aborted"):
        # NGK-150 (UP5): the exit with its reason (old_value) and note (new_value).
        head = "Discarded" if field == "discarded" else "Aborted"
        return f"{head} — {old}: {new}" if new else f"{head} — {old}"
    if kind == "archived":
        return "Archived"
    if kind == "updated" and field == "timeline":
        # NGK-144: a correction of the card's real dates, with its reason.
        try:
            content = json.loads(new or "{}")
        except ValueError:
            content = {}
        asked = ("created_at", "movement")
        count = len([c for c in content.get("changes") or [] if c.get("what") in asked])
        return f"Dates corrected ({count}) — {content.get('reason') or ''}".rstrip(" —")
    if kind == "updated" and field == on_hold.FIELD_NOT_MOVED:
        # NGK-245 (OH3): an automatic move the hold did not let through.
        tail = f" ({old})" if old else ""
        return f"Did not move to {_quote(new)}: project on hold{tail}"
    if kind == "updated" and field == "ai_assist":
        # NGK-190 (IA9): the person applied a proposal of an AI function.
        return f"Applied an AI proposal ({new})"
    label = (field or "field").replace("_", " ")
    if old in (None, "") and new not in (None, ""):
        return f"Set {label} to {_quote(new)}"
    if new in (None, "") and old not in (None, ""):
        return f"Cleared {label} (was {_quote(old)})"
    return f"Changed {label} from {_quote(old)} to {_quote(new)}"


def _movement_label(
    movement: dict[str, Any], closed_seconds: float | None, closed_column: str | None
) -> str:
    """A sentence for one movement row, including how long the card waited."""
    if movement.get("from_column_id") is None:
        return f"Entered the board in {_quote(movement.get('to_column_name'))}"
    duration = humanize_seconds(closed_seconds)
    tail = f" after {duration} in {_quote(closed_column)}" if duration and closed_column else ""
    direction = "Pulled back" if movement.get("is_backward") else "Moved"
    return (
        f"{direction} from {_quote(movement.get('from_column_name'))} to "
        f"{_quote(movement.get('to_column_name'))}{tail}"
    )


@router.get(
    "/cards/{card_id}/history",
    response_model=HistoryOut,
    summary="Merged movement + audit history with dwell times and touch/wait totals",
    dependencies=[Depends(require_flag("card_history"))],
)
async def card_history(
    card_id: str,
    order: Literal["asc", "desc"] = Query("asc"),
    s: AsyncSession = Depends(get_session),
    user: CurrentUser = Depends(get_current_user),
) -> dict[str, Any]:
    """The card's whole story, in the shape the drawer's history tab renders.

    Movements and events are merged into one chronological ``timeline``; each
    entry carries the actor's name, a human-readable label and the running
    touch/wait totals at that point, so the reader can see flow efficiency
    decaying (or not) as the card travels. ``dwell`` aggregates the time spent
    per column, including the still-open interval the card is sitting in.
    """
    card = await fetch_card(s, card_id)
    board = await load_board(s, card["board_id"])
    columns = await board_columns(s, board["id"])
    by_id = {column["id"]: column for column in columns}
    now = utcnow()

    movements = await _movements(s, card["id"])
    events = await _events(s, card["id"])
    intervals = await dwell_intervals(s, card, by_id, now)

    # -- per-column dwell ---------------------------------------------------
    dwell: dict[str, dict[str, Any]] = {}
    for interval in intervals:
        entry = dwell.setdefault(
            interval.column_id,
            {
                "column_id": interval.column_id,
                "column_name": interval.column_name,
                "column_kind": interval.kind,
                "segment": interval.segment,
                "seconds": 0.0,
                "entries": 0,
                "is_current": False,
            },
        )
        entry["seconds"] += interval.seconds
        entry["entries"] += 1
        entry["is_current"] = entry["is_current"] or interval_out(interval)["is_open"]
    dwell_rows = sorted(
        dwell.values(),
        key=lambda row: by_id.get(row["column_id"], {}).get("position", 0),
    )
    for row in dwell_rows:
        row["seconds"] = round(row["seconds"], 3)
        row["days"] = round(row["seconds"] / 86400.0, 2)
        row["duration"] = humanize_seconds(row["seconds"])

    # -- merged timeline with running touch/wait ----------------------------
    entries: list[dict[str, Any]] = []
    for index, movement in enumerate(movements):
        closing = intervals[index - 1] if index > 0 and index - 1 < len(intervals) else None
        entries.append(
            {
                "id": movement["id"],
                "at": movement["moved_at"],
                "kind": "movement",
                "type": "created" if movement["from_column_id"] is None else "moved",
                "actor_id": movement.get("moved_by"),
                "actor_name": movement.get("moved_by_name"),
                "label": _movement_label(
                    movement,
                    None if closing is None else closing.seconds,
                    None if closing is None else closing.column_name,
                ),
                "note": movement.get("note"),
                "from_column_id": movement.get("from_column_id"),
                "from_column_name": movement.get("from_column_name"),
                "to_column_id": movement["to_column_id"],
                "to_column_name": movement.get("to_column_name"),
                "is_backward": bool(movement.get("is_backward")),
                "source": movement.get("source"),
                "seconds_in_from_column": movement.get("seconds_in_from_column"),
                "duration_in_from_column": humanize_seconds(movement.get("seconds_in_from_column")),
                "_closes": closing,
                "_rank": _RANK["movement"],
            }
        )
    for event in events:
        entries.append(
            {
                "id": event["id"],
                "at": event["created_at"],
                "kind": "event",
                "type": event["event_type"],
                "actor_id": event.get("actor_id"),
                "actor_name": event.get("actor_name"),
                "label": _event_label(event),
                "field": event.get("field"),
                "old_value": event.get("old_value"),
                "new_value": event.get("new_value"),
                "_closes": None,
                "_rank": _RANK.get(event["event_type"], 2),
            }
        )
    entries.sort(key=lambda entry: (entry["at"], entry["_rank"], str(entry["id"])))

    include_envelope = bool(board.get("count_envelope_in_metrics"))
    running = TouchWait(include_envelope=include_envelope)
    closed: list[Interval] = []
    for entry in entries:
        closing = entry.pop("_closes", None)
        entry.pop("_rank", None)
        if closing is not None:
            closed.append(closing)
            running = touch_wait(card, closed, include_envelope)
        efficiency = running.flow_efficiency
        entry["touch_seconds_total"] = round(running.touch_seconds, 3)
        entry["wait_seconds_total"] = round(running.wait_seconds, 3)
        entry["envelope_seconds_total"] = round(running.envelope_seconds, 3)
        entry["flow_efficiency_pct"] = None if efficiency is None else round(efficiency, 2)
    if order == "desc":
        entries.reverse()

    totals = flow_totals(card, intervals, include_envelope)
    totals.update(
        {
            "moves": len([m for m in movements if m["from_column_id"] is not None]),
            "backward_moves": len([m for m in movements if m.get("is_backward")]),
            "events": len(events),
            "columns_visited": len(dwell_rows),
            "total_seconds": round(sum(row["seconds"] for row in dwell_rows), 3),
            "touch_duration": humanize_seconds(totals["touch_seconds"]),
            "wait_duration": humanize_seconds(totals["wait_seconds"]),
        }
    )

    return {
        "card_id": card["id"],
        "card_key": card["key"],
        "board_id": board["id"],
        "board_name": board["name"],
        "movements": [
            {**dict(movement), "is_backward": bool(movement.get("is_backward"))}
            for movement in movements
        ],
        "events": [dict(event) for event in events],
        "timeline": entries,
        "dwell": dwell_rows,
        "totals": totals,
        "generated_at": now,
    }


@router.get(
    "/cards/{card_id}/movements",
    summary="Raw movement rows for one card, chronological",
)
async def card_movements(
    card_id: str,
    page: Page = Depends(page_params()),
    s: AsyncSession = Depends(get_session),
    user: CurrentUser = Depends(get_current_user),
) -> dict[str, Any]:
    """The unmerged movement log — what every metric replays."""
    card = await fetch_card(s, card_id)
    rows = await _movements(s, card["id"])
    items = []
    for row in rows:
        item = dict(row)
        item["is_backward"] = bool(row.get("is_backward"))
        item["duration_in_from_column"] = humanize_seconds(row.get("seconds_in_from_column"))
        items.append(item)
    return page.envelope(*page_slice(items, page))


@router.get(
    "/cards/{card_id}/events",
    summary="Raw audit events for one card, chronological",
    dependencies=[Depends(require_flag("card_history"))],
)
async def card_events(
    card_id: str,
    page: Page = Depends(page_params()),
    s: AsyncSession = Depends(get_session),
    user: CurrentUser = Depends(get_current_user),
) -> dict[str, Any]:
    """The field-level audit trail, each row with its actor and a label."""
    card = await fetch_card(s, card_id)
    rows = await _events(s, card["id"])
    items = [{**dict(row), "label": _event_label(row)} for row in rows]
    return page.envelope(*page_slice(items, page))
