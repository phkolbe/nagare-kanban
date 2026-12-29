"""A project on hold really stops (NGK-245, OH1–OH12 of 28/12/2026, decisoes-nagare §37).

While ``projects.status`` is ``on_hold``:

* **no card of the project changes column (OH1)**, in any direction, on the screen, the API
  or the MCP: ``409 project_on_hold``. The lock follows the *card's* project, because one
  board may hold cards of several. Opening an envelope and draining a column are moves too;
* **a card does not leave the project (OH9)**: changing its project (or swapping the
  product's flow, which recreates the cards elsewhere) would walk around the lock. A card of
  another project may come in, and then it is still;
* **new demand is free at the entrance of the board (OH2, OH12)**: the envelope columns and
  the first column after them. Work that is born by itself lands there instead of further on;
* **an automatic move does not move either (OH3)**: the refusal is written once in the card's
  history (:data:`FIELD_NOT_MOVED`) and nothing tries again;
* archiving, discarding, cancelling, restoring (OH10) and the order inside a column (OH11)
  stay free, and every clock keeps running (OH4).

It holds for every plan and product, with no flag (OH7, OH8). Simulator boards are copies
made to play with, so the lock does not reach them.

``on_hold_since`` is empty for the projects that were already on hold when ng_0027 arrived:
nobody recorded the day, and the screens leave it out instead of inventing one.
"""

from __future__ import annotations

from collections.abc import Iterable, Sequence
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from .db import utcnow
from .errors import Conflict
from .models import Card, CardEvent, Project, as_dict

__all__ = [
    "CODE",
    "FIELD_NOT_MOVED",
    "ON_HOLD",
    "assert_can_enter",
    "assert_not_on_hold",
    "board_projects_on_hold",
    "entry_columns",
    "hold_out",
    "hold_values",
    "project_on_hold",
    "record_not_moved",
    "refusal",
]

ON_HOLD = "on_hold"
#: The error code of every refusal; the screens translate it.
CODE = "project_on_hold"
#: ``card_events.field`` of an automatic move that did not happen: ``new_value`` is the column
#: it would have gone to and ``old_value`` what asked for it.
FIELD_NOT_MOVED = "not_moved_on_hold"


def hold_out(project: dict[str, Any]) -> dict[str, Any]:
    """What the screens say about a project on hold."""
    return {
        "id": project["id"],
        "key": project["key"],
        "name": project["name"],
        "since": project.get("on_hold_since"),
        "reason": project.get("on_hold_reason"),
    }


async def project_on_hold(
    s: AsyncSession, project_id: str | None, board: dict[str, Any] | None = None
) -> dict[str, Any] | None:
    """The project when it is on hold (and the board is a real one); ``None`` otherwise."""
    if not project_id or (board is not None and board.get("kind") == "simulator"):
        return None
    return as_dict(
        await s.scalar(select(Project).where(Project.id == project_id, Project.status == ON_HOLD))
    )


def refusal(project: dict[str, Any], message: str, cards: Iterable[str] = ()) -> Conflict:
    keys = list(cards)
    return Conflict(
        CODE,
        f"{project['key']} is on hold: {message} Set the project back to active first.",
        {
            "project_id": project["id"],
            "project_key": project["key"],
            "project_name": project["name"],
            "on_hold_since": project.get("on_hold_since"),
            "on_hold_reason": project.get("on_hold_reason"),
            **({"cards": keys[:50], "card_count": len(keys)} if keys else {}),
        },
    )


async def assert_not_on_hold(
    s: AsyncSession, cards: Sequence[dict[str, Any]], board: dict[str, Any] | None = None
) -> None:
    """Refuse when any of ``cards`` belongs to a project on hold (a bulk move is all or
    nothing: half a column moved would be worse than none)."""
    wanted = {str(c["project_id"]) for c in cards if c.get("project_id")}
    if not wanted or (board is not None and board.get("kind") == "simulator"):
        return
    project = as_dict(
        await s.scalar(
            select(Project)
            .where(Project.id.in_(sorted(wanted)), Project.status == ON_HOLD)
            .order_by(Project.key)
            .limit(1)
        )
    )
    if project is not None:
        keys = [str(c["key"]) for c in cards if c.get("project_id") == project["id"]]
        raise refusal(project, "its cards do not move.", keys)


def entry_columns(columns: Sequence[dict[str, Any]]) -> list[dict[str, Any]]:
    """Where a project on hold still receives demand (OH12): the envelopes and the first
    column after them. ``columns`` in the unified order."""
    envelopes = [c for c in columns if c.get("kind") == "envelope"]
    first = next((c for c in columns if c.get("kind") != "envelope"), None)
    return [*envelopes, *([first] if first is not None else [])]


async def assert_can_enter(
    s: AsyncSession,
    project: dict[str, Any] | None,
    board: dict[str, Any],
    columns: Sequence[dict[str, Any]],
    column_id: str,
) -> None:
    """A card of a project on hold is only created at the entrance of the board."""
    if project is None or project.get("status") != ON_HOLD or board.get("kind") == "simulator":
        return
    entrance = entry_columns(columns)
    if column_id in {c["id"] for c in entrance}:
        return
    name = entrance[-1]["name"] if entrance else "?"
    raise refusal(project, f"new cards only enter through “{name}”.")


def hold_values(before: dict[str, Any] | None, fields: dict[str, Any], now: str) -> dict[str, Any]:
    """``on_hold_since`` and ``on_hold_reason`` for a project being written with ``fields``.

    Entering the hold stamps the moment; staying in it keeps the moment and changes the
    reason only when one was sent; leaving it clears both.
    """
    was = before is not None and before.get("status") == ON_HOLD
    status = fields.get("status") or (before or {}).get("status")
    if status != ON_HOLD:
        return {"on_hold_since": None, "on_hold_reason": None}
    out: dict[str, Any] = {} if was else {"on_hold_since": now, "on_hold_reason": None}
    if "on_hold_reason" in fields:
        out["on_hold_reason"] = " ".join(str(fields["on_hold_reason"] or "").split()) or None
    return out


async def record_not_moved(
    s: AsyncSession,
    card: dict[str, Any],
    project: dict[str, Any],
    column_name: str,
    cause: str | None,
) -> bool:
    """One history line for an automatic move that did not happen (OH3; no commit).

    A service that repeats the same request during the hold does not repeat the line.
    """
    same = select(CardEvent.id).where(
        CardEvent.card_id == card["id"],
        CardEvent.field == FIELD_NOT_MOVED,
        CardEvent.new_value == column_name,
        CardEvent.old_value.is_(None) if cause is None else CardEvent.old_value == cause,
    )
    if project.get("on_hold_since"):
        same = same.where(CardEvent.created_at >= project["on_hold_since"])
    if await s.scalar(same.limit(1)):
        return False
    s.add(
        CardEvent(
            card_id=card["id"],
            board_id=card["board_id"],
            actor_id=None,
            event_type="updated",
            field=FIELD_NOT_MOVED,
            old_value=cause,
            new_value=column_name,
            created_at=utcnow(),
        )
    )
    return True


async def board_projects_on_hold(s: AsyncSession, board: dict[str, Any]) -> list[dict[str, Any]]:
    """The projects on hold with cards on this board, for the strip on top of it (OH6)."""
    if board.get("kind") == "simulator":
        return []
    of_board = select(Card.project_id).where(
        Card.board_id == board["id"], Card.archived.is_(False), Card.project_id.is_not(None)
    )
    rows = await s.scalars(
        select(Project)
        .where(Project.status == ON_HOLD, Project.id.in_(of_board))
        .order_by(Project.key, Project.id)
    )
    return [hold_out(as_dict(p) or {}) for p in rows]
