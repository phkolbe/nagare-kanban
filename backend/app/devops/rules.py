"""Event -> column rules and proposals (plano DevOps §4.5, DV3).

The event proposes; moving by itself is a column's explicit policy (``mode = auto``),
always forward. A rule pointing back only ever proposes a rework (DV3, DV6), and only for a
failure (DV19: a progress event for a card already further on does nothing). An automatic
move goes through :func:`~backend.app.routers.movements.move_card` with the system
identity, so every board rule holds as for a person or the MCP (§3.6): roles, the flow
lock, forward-only and the WIP policy — under ``block`` a full column turns the move
into a ``wait_slot`` proposal, made by the server when a slot opens.
"""

from __future__ import annotations

import logging
from typing import Any

from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession

from .. import on_hold
from ..db import new_id, utcnow
from ..deps import CurrentUser
from ..errors import ApiError, BadRequest, Conflict
from ..models import BoardColumn, Card, EventProposal, EventRule, as_dict
from ..texts import _
from .canonical import Normalized

log = logging.getLogger("nagare.devops")

#: DV19 (Paulo, 06/12/2026): only a failure points a card back. A progress event (branch,
#: PR, merge, green pipeline, good deploy) for a card already past the rule's column — a fix
#: committed while the card is in homologation — leaves the card alone.
REWORK_TRIGGERS = frozenset({"pipeline_failed", "deployment_failed"})

__all__ = [
    "after_move",
    "apply_event",
    "rule_out",
    "suggested_rules",
    "system_user",
]


def system_user(product: str, name: str) -> CurrentUser:
    """Who an automatic move is made by: the system identity, on behalf of the integration."""
    return CurrentUser(
        {
            "id": None,
            "name": name,
            "email": None,
            "role": "system",
            "product_id": product,
            "via": "devops",
        }
    )


def rule_out(row: dict[str, Any], column_name: str | None) -> dict[str, Any]:
    return {
        "id": row["id"],
        "board_id": row["board_id"],
        "trigger": row["trigger"],
        "environment_key": row.get("environment_key"),
        "branch": row.get("branch"),
        "column_id": row["column_id"],
        "column_name": column_name,
        "mode": row["mode"],
        "is_active": bool(row.get("is_active")),
        "position": row.get("position") or 0,
    }


def _matches(rule: EventRule, n: Normalized) -> bool:
    if rule.trigger != n.trigger:
        return False
    if rule.environment_key and rule.environment_key != n.environment:
        return False
    return not (rule.branch and rule.branch not in (n.target_branch, n.branch))


def _detail(n: Normalized) -> str:
    """A short human trace of the event for the history and the proposal."""
    bits = [n.base.removeprefix("dev.cdevents.").removeprefix("dev.nagare.ext.")]
    if n.environment:
        bits.append(n.environment)
    if n.version:
        bits.append(n.version)
    if n.number:
        bits.append(f"#{n.number}")
    elif n.commit or (n.subject and n.kind == "change"):
        bits.append(str(n.commit or n.subject)[:10])
    return " · ".join(bits)


async def _open_proposal(
    s: AsyncSession,
    card: dict[str, Any],
    column_id: str,
    kind: str,
    rule_id: str | None,
    event_row_id: str | None,
    reason: str,
) -> bool:
    exists = await s.scalar(
        select(EventProposal.id).where(
            EventProposal.card_id == card["id"],
            EventProposal.to_column_id == column_id,
            EventProposal.state == "open",
        )
    )
    if exists:
        return False
    s.add(
        EventProposal(
            id=new_id(),
            product_id=card["product_id"],
            card_id=card["id"],
            rule_id=rule_id,
            event_id=event_row_id,
            to_column_id=column_id,
            kind=kind,
            state="open",
            reason=reason[:2000],
            created_at=utcnow(),
        )
    )
    await s.commit()
    return True


async def apply_event(
    s: AsyncSession,
    n: Normalized,
    event_row_id: str,
    card_ids: list[str],
    integration: dict[str, Any],
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """Run the first matching rule of each card's board; ``(moved, proposed)``."""
    from ..routers.cards import board_columns, column_order, fetch_card
    from ..routers.movements import move_card

    moved: list[dict[str, Any]] = []
    proposed: list[dict[str, Any]] = []
    actor = system_user(integration["product_id"], integration["name"])
    for card_id in card_ids:
        try:
            card = await fetch_card(s, card_id)
        except ApiError:
            continue
        if card.get("archived") or card.get("delivered_at"):
            continue
        rules = (
            await s.scalars(
                select(EventRule)
                .where(EventRule.board_id == card["board_id"], EventRule.is_active.is_(True))
                .order_by(EventRule.position, EventRule.created_at)
            )
        ).all()
        rule = next((r for r in rules if _matches(r, n)), None)
        if rule is None:
            continue
        columns = await board_columns(s, card["board_id"])
        order = column_order(columns)
        names = {c["id"]: c["name"] for c in columns}
        # Plain values: a rollback below expires the ORM objects (MissingGreenlet).
        rule_id, rule_mode = rule.id, rule.mode
        target, current = rule.column_id, card["column_id"]
        if target not in order or current not in order or order[target] == order[current]:
            continue
        detail = _detail(n)
        if order[target] < order[current]:
            if n.trigger not in REWORK_TRIGGERS:
                continue  # DV19: the card is already further on
            # Never back by itself (DV3): at most a proposed rework.
            if await _open_proposal(
                s,
                card,
                target,
                "rework",
                rule_id,
                event_row_id,
                _("Event {detail} points back to {column}", detail=detail, column=names[target]),
            ):
                proposed.append({"card": card["key"], "to": names[target], "kind": "rework"})
            continue
        if rule_mode == "propose":
            if await _open_proposal(
                s,
                card,
                target,
                "forward",
                rule_id,
                event_row_id,
                _("Ready to pull: {detail}", detail=detail),
            ):
                proposed.append({"card": card["key"], "to": names[target], "kind": "forward"})
            continue
        try:
            await move_card(
                s,
                actor,
                card["id"],
                target,
                note=_("Moved by event {detail}", detail=detail),
                source="api",
                event_id=event_row_id,
                automatic=True,
                cause=detail,
            )
        except Conflict as error:
            await s.rollback()
            if error.code == "wip_limit_exceeded":
                if await _open_proposal(
                    s,
                    card,
                    target,
                    "wait_slot",
                    rule_id,
                    event_row_id,
                    _(
                        "Waiting for a slot in {column}: {detail}",
                        column=names[target],
                        detail=detail,
                    ),
                ):
                    proposed.append({"card": card["key"], "to": names[target], "kind": "wait_slot"})
            else:
                log.info(
                    "devops.auto_move_refused", extra={"card": card["key"], "code": error.code}
                )
            continue
        except ApiError as error:
            await s.rollback()
            log.info("devops.auto_move_refused", extra={"card": card["key"], "code": error.code})
            continue
        moved.append({"card": card["key"], "to": names[target]})
    return moved, proposed


async def after_move(
    s: AsyncSession, board: dict[str, Any], card_id: str, freed_column_id: str
) -> None:
    """After a committed move: proposals the card already passed become obsolete, and the
    oldest ``wait_slot`` proposal into the column just freed gets its move (§4.5)."""
    from ..routers.cards import board_columns, column_order
    from ..routers.movements import move_card

    columns = await board_columns(s, board["id"])
    order = column_order(columns)
    card = as_dict(await s.get(Card, card_id))
    if card is None:
        return
    here = order.get(card["column_id"], -1)
    stale = []
    for proposal in await s.scalars(
        select(EventProposal).where(EventProposal.card_id == card_id, EventProposal.state == "open")
    ):
        there = order.get(proposal.to_column_id, -1)
        if (proposal.kind == "rework" and here <= there) or (
            proposal.kind != "rework" and here >= there
        ):
            stale.append(proposal.id)
    if stale:
        await s.execute(
            update(EventProposal)
            .where(EventProposal.id.in_(stale))
            .values(state="obsolete", resolved_at=utcnow())
        )
        await s.commit()

    # Plain values, oldest first: a move below commits and expires the ORM objects.
    waiting = (
        await s.execute(
            select(EventProposal.id, EventProposal.event_id, EventProposal.card_id)
            .join(Card, Card.id == EventProposal.card_id)
            .where(
                EventProposal.to_column_id == freed_column_id,
                EventProposal.kind == "wait_slot",
                EventProposal.state == "open",
                Card.board_id == board["id"],
            )
            .order_by(EventProposal.created_at, EventProposal.id)
        )
    ).all()
    actor = system_user(board["product_id"], "Nagare")
    for waiting_id, event_id, waiting_card in waiting:
        state = "accepted"
        try:
            await move_card(
                s,
                actor,
                waiting_card,
                freed_column_id,
                note=_("Moved when a slot opened (event rule)"),
                source="api",
                event_id=event_id,
                automatic=True,
                cause=_("a slot opened"),
            )
        except ApiError as error:
            await s.rollback()
            if error.code != on_hold.CODE:
                return
            # NGK-245 (OH3): its turn came during the hold. The history has it, the proposal
            # leaves the queue (a person moves the card on the way back) and the slot goes to
            # the next one waiting.
            state = "obsolete"
        await s.execute(
            update(EventProposal)
            .where(EventProposal.id == waiting_id)
            .values(state=state, resolved_at=utcnow())
        )
        await s.commit()
        if state == "accepted":
            return


def suggested_rules(
    columns: list[dict[str, Any]], environments: list[dict[str, Any]]
) -> list[dict[str, Any]]:
    """The §4.5 examples for a board, from the column kinds and order (unified order in).

    Branch or PR with the key -> the first activity column after the commitment point
    (propose); merge on the main branch -> the next wait column after it (auto); a good
    deploy to the first environment that is not production -> the next activity column
    after that wait (auto); a deploy to production -> the delivery column (propose).
    """
    from ..routers.cards import commitment_column, delivery_column

    out: list[dict[str, Any]] = []
    commitment = commitment_column(columns)
    if commitment is None:
        return out
    start = next(i for i, c in enumerate(columns) if c["id"] == commitment["id"])
    after = columns[start:]
    build = next((c for c in after if c["kind"] == "activity"), None)
    if build is None:
        return out
    out.append({"trigger": "change_opened", "column_id": build["id"], "mode": "propose"})
    out.append({"trigger": "branch_created", "column_id": build["id"], "mode": "propose"})
    rest = after[after.index(build) + 1 :]
    waiting = next((c for c in rest if c["kind"] == "queue"), None)
    if waiting is not None:
        out.append({"trigger": "change_merged", "column_id": waiting["id"], "mode": "auto"})
        rest = rest[rest.index(waiting) + 1 :]
    staging = next((e for e in environments if not e.get("is_production")), None)
    check = next((c for c in rest if c["kind"] == "activity"), None)
    if staging is not None and check is not None:
        out.append(
            {
                "trigger": "deployment_succeeded",
                "column_id": check["id"],
                "mode": "auto",
                "environment_key": staging["key"],
            }
        )
    production = next((e for e in environments if e.get("is_production")), None)
    delivery = delivery_column(columns)
    if production is not None and delivery is not None:
        out.append(
            {
                "trigger": "deployment_succeeded",
                "column_id": delivery["id"],
                "mode": "propose",
                "environment_key": production["key"],
            }
        )
    return out


async def accept_proposal(
    s: AsyncSession,
    user: CurrentUser,
    proposal_id: str,
    *,
    rework_category: str | None = None,
    rework_reason: str | None = None,
    policy_checked: list[str] | None = None,
) -> dict[str, Any]:
    """A person accepts: the move under their name, noted with the event (one click)."""
    from ..routers.cards import fetch_card
    from ..routers.movements import move_card

    proposal = await _proposal(s, proposal_id)
    if proposal.state != "open":
        raise Conflict(
            "proposal_closed",
            "This proposal is no longer open.",
            {"proposal_id": proposal_id, "state": proposal.state},
        )
    if proposal.kind == "wait_slot":
        raise Conflict(
            "proposal_waits_slot",
            "This move happens by itself when the column has a free slot.",
            {"proposal_id": proposal_id},
        )
    card = await fetch_card(s, proposal.card_id)
    proposal_id, event_id, target, reason = (
        proposal.id,
        proposal.event_id,
        proposal.to_column_id,
        proposal.reason,
    )
    if proposal.kind == "rework" and not (rework_category and rework_reason):
        raise BadRequest(
            "Sending a card back needs a category and a reason.",
            code="rework_reason_required",
            details={"proposal_id": proposal_id},
        )
    result = await move_card(
        s,
        user,
        card["id"],
        target,
        note=reason,
        event_id=event_id,
        rework_category=rework_category if proposal.kind == "rework" else None,
        rework_reason=rework_reason if proposal.kind == "rework" else None,
        policy_checked=policy_checked,
    )
    await s.execute(
        update(EventProposal)
        .where(EventProposal.id == proposal_id)
        .values(state="accepted", resolved_at=utcnow(), resolved_by=user.get("id"))
    )
    await s.commit()
    return result


async def dismiss_proposal(s: AsyncSession, user: CurrentUser, proposal_id: str) -> None:
    from ..routers.cards import fetch_card, require_card_write

    proposal = await _proposal(s, proposal_id)
    card = await fetch_card(s, proposal.card_id)
    await require_card_write(s, user, card)
    if proposal.state == "open":
        proposal.state = "dismissed"
        proposal.resolved_at = utcnow()
        proposal.resolved_by = user.get("id")
        await s.commit()


async def _proposal(s: AsyncSession, proposal_id: str) -> EventProposal:
    from ..errors import NotFound
    from ..tenancy import in_product

    proposal = await s.scalar(
        select(EventProposal).where(EventProposal.id == proposal_id, *in_product(EventProposal))
    )
    if proposal is None:
        raise NotFound("Proposal", proposal_id, code="proposal_not_found")
    return proposal


async def column_name(s: AsyncSession, column_id: str) -> str | None:
    return await s.scalar(select(BoardColumn.name).where(BoardColumn.id == column_id))
