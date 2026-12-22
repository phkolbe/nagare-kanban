"""Reading the board from the database for the flow engine (the Kawa's C4, KAWA-104).

Every query the engine's calculation needs is here, one per table and never per card, so the
modules that compute stay importable without the database. The movements leave as the Kawa's
objects; columns and cards stay rows, because the panels still show their names and titles.
"""

from __future__ import annotations

from collections.abc import Collection, Mapping, Sequence
from datetime import datetime
from typing import Any

from kawa.model import Move
from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session

from ..instants import parse_iso
from ..models import (
    Blocker,
    Board,
    BoardColumn,
    Card,
    CardEvent,
    CardMovement,
    Project,
    SimulationRun,
    as_dict,
)
from ..settings import zone as workspace_zone
from .intervals import (
    CardFlow,
    reference_instant,
    to_exit,
    to_item,
    to_moves,
    to_stages,
    visits_of,
)

__all__ = [
    "board_flows",
    "load_blockers",
    "load_cards",
    "load_columns",
    "load_corrected_cards",
    "load_move_instants",
    "load_movements",
    "load_operational_board_count",
    "load_projects",
    "load_reworks",
    "load_wip_experiment_count",
    "workspace_zone",
]

#: Ids per ``IN`` clause, well inside every driver's bound-parameter limit.
_CHUNK = 400


def load_columns(db: Session, board_id: str) -> dict[str, dict[str, Any]]:
    """Every column on a board, keyed by id, ordered fields intact."""
    rows = [
        as_dict(column) or {}
        for column in db.scalars(
            select(BoardColumn)
            .where(BoardColumn.board_id == board_id)
            .order_by(BoardColumn.position, BoardColumn.name)
        )
    ]
    for row in rows:
        row["is_commitment_point"] = bool(row["is_commitment_point"])
        row["is_delivery_point"] = bool(row["is_delivery_point"])
        row["position"] = int(row["position"] or 0)
    return {row["id"]: row for row in rows}


def load_movements(
    db: Session, board_id: str, card_ids: Sequence[str] | None = None
) -> dict[str, list[Move]]:
    """All movements for a board in **one** query, as the Kawa's moves, by card id.

    ``card_ids`` narrows the scan when only part of the board is in play. Ties on
    ``moved_at`` fall back to the id (UUID v7 is ordered by creation). Only the three
    columns a move has are read: this is the biggest table of a board.
    """
    base = select(CardMovement.card_id, CardMovement.to_column_id, CardMovement.moved_at).where(
        CardMovement.board_id == board_id
    )
    ordering = (CardMovement.card_id, CardMovement.moved_at, CardMovement.id)
    if card_ids is None:
        queries = [base.order_by(*ordering)]
    else:
        unique = list(dict.fromkeys(str(cid) for cid in card_ids))
        queries = [
            base.where(CardMovement.card_id.in_(unique[at : at + _CHUNK])).order_by(*ordering)
            for at in range(0, len(unique), _CHUNK)
        ]
    bucketed: dict[str, list[Move]] = {}
    for query in queries:
        for card_id, column_id, moved_at in db.execute(query):
            moment = parse_iso(moved_at)
            if moment is not None:
                bucketed.setdefault(card_id, []).append(Move(card_id, column_id, moment))
    return bucketed


def load_cards(
    db: Session,
    board_id: str,
    *,
    include_archived: bool = False,
    project_id: str | None = None,
    service_class: str | None = None,
) -> list[dict[str, Any]]:
    """Board cards with the SPEC §5 metric filters applied in SQL."""
    query = select(Card).where(Card.board_id == board_id)
    if not include_archived:
        query = query.where(Card.archived.is_(False))
    if project_id:
        query = query.where(Card.project_id == project_id)
    if service_class:
        query = query.where(Card.service_class == service_class)
    return [as_dict(card) or {} for card in db.scalars(query.order_by(Card.created_at, Card.id))]


def board_flows(
    db: Session,
    board_id: str,
    *,
    cards: Sequence[Mapping[str, Any]] | None = None,
    columns: Mapping[str, Mapping[str, Any]] | None = None,
    now: str | datetime | None = None,
    **card_filters: Any,
) -> tuple[list[CardFlow], dict[str, dict[str, Any]]]:
    """Load a whole board and return ``(card flows, columns by id)``.

    Three queries total — columns, cards, movements — regardless of how many
    cards the board holds.
    """
    resolved_columns = (
        {key: dict(column) for key, column in columns.items()}
        if columns is not None
        else load_columns(db, board_id)
    )
    resolved_cards = list(cards) if cards is not None else load_cards(db, board_id, **card_filters)
    movements = load_movements(db, board_id, [str(c["id"]) for c in resolved_cards])
    stages = to_stages(resolved_columns)
    reference = reference_instant(now)
    flows = [
        CardFlow(
            card=dict(card),
            intervals=visits_of(
                to_item(card),
                movements.get(str(card["id"])) or to_moves(card, ()),
                stages,
                resolved_columns,
                now=reference,
                exit=to_exit(card),
            ),
        )
        for card in resolved_cards
    ]
    return flows, resolved_columns


# ---------------------------------------------------------------------------
# what else the panels read
# ---------------------------------------------------------------------------


def load_blockers(
    db: Session,
    board_id: str,
    *,
    project_id: str | None = None,
    service_class: str | None = None,
) -> list[dict[str, Any]]:
    """Blockers on this board's (filtered) cards, one query."""
    query = (
        select(
            Blocker.id,
            Blocker.card_id,
            Blocker.reason,
            Blocker.category,
            Blocker.started_at,
            Blocker.ended_at,
            Card.key.label("card_key"),
            Card.title.label("card_title"),
            Card.service_class,
            Card.project_id,
        )
        .join(Card, Card.id == Blocker.card_id)
        .where(Card.board_id == board_id, Card.archived.is_(False))
    )
    if project_id:
        query = query.where(Card.project_id == project_id)
    if service_class:
        query = query.where(Card.service_class == service_class)
    rows = db.execute(query.order_by(Blocker.started_at, Blocker.id))
    return [dict(row._mapping) for row in rows]


def load_reworks(db: Session, board_id: str, card_ids: Collection[str]) -> list[dict[str, Any]]:
    """Moves back recorded as rework (DV6, NGK-132) on ``card_ids``, one query."""
    if not card_ids:
        return []
    rows = db.execute(
        select(
            CardMovement.card_id,
            CardMovement.from_column_id,
            CardMovement.to_column_id,
            CardMovement.moved_at,
            CardMovement.rework_category,
            CardMovement.rework_reason,
        )
        .where(CardMovement.board_id == board_id, CardMovement.rework_category.is_not(None))
        .order_by(CardMovement.moved_at, CardMovement.id)
    )
    return [dict(row._mapping) for row in rows if str(row.card_id) in card_ids]


def load_projects(db: Session) -> dict[str, dict[str, Any]]:
    """The projects the caller can see, keyed by id."""
    return {
        project.id: {
            "id": project.id,
            "name": project.name,
            "key": project.key,
            "color": project.color,
            "status": project.status,
            "target_date": project.target_date,
        }
        for project in db.scalars(select(Project))
    }


def load_operational_board_count(db: Session) -> int:
    """Operational boards in the workspace, read by the maturity model (KMM)."""
    return int(
        db.scalar(
            select(func.count()).where(Board.kind == "operational", Board.archived.is_(False))
        )
        or 0
    )


def load_wip_experiment_count(db: Session, board_id: str) -> int:
    """WIP experiments run against this board or a clone of it (KMM)."""
    return int(
        db.scalar(
            select(func.count())
            .select_from(SimulationRun)
            .join(Board, Board.id == SimulationRun.board_id)
            .where(
                SimulationRun.kind == "wip_experiment",
                or_(Board.id == board_id, Board.source_board_id == board_id),
            )
        )
        or 0
    )


# ---------------------------------------------------------------------------
# the impact report's bulk minutes
# ---------------------------------------------------------------------------


def load_corrected_cards(db: Session, board_id: str) -> frozenset[str]:
    """The cards whose timeline someone corrected (NGK-144): their dates are real."""
    return frozenset(
        str(card_id)
        for card_id in db.scalars(
            select(CardEvent.card_id).where(
                CardEvent.board_id == board_id,
                CardEvent.event_type == "updated",
                CardEvent.field == "timeline",
            )
        )
    )


def load_move_instants(db: Session, board_id: str) -> list[datetime]:
    """When each movement of the board happened (archived cards too)."""
    rows = db.scalars(select(CardMovement.moved_at).where(CardMovement.board_id == board_id))
    return [moment for raw in rows if (moment := parse_iso(raw)) is not None]
