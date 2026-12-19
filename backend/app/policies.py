"""Explicit policies per column (NGK-159, 18/12/2026).

Decisions PE1–PE5 (decisoes-nagare §27), simple and with no red tape (PS3):

* **Exit criteria** (PE1): each column may say, in up to :data:`MAX_CRITERIA` short
  sentences, what must be done for a card to leave it. There is no entry list: the exit of
  one column is the entry of the next. The column's free description stays as it is.
* **Suggestions** (PE2): ready-made criteria for the 7 standard columns, recognised by name
  (pt or en). The administrator applies one per column and edits or deletes it; nothing is
  filled in by itself.
* **On the move** (PE3): moving a card forward out of a column with criteria shows them to
  tick, without blocking. Whatever was not ticked is a *policy exception*, written on the
  movement (``policy_unmet``), in the card's history and in REP-13. A column without
  criteria asks nothing more. Through the API and the MCP the caller states the criteria it
  met (``policy_checked``); what it does not state is unmet. Automatic moves (an event
  rule, a service bringing its card along, the seed and the simulator) never count.
* **On the board** (PE4): a discreet ⓘ on the header of the columns that have criteria.
* **Plan** (PE5): the flag :data:`FLAG` (Team) says whether the plan offers it; the board's
  ``explicit_policies`` switch, born off, says whether that board uses it (PS1).
"""

from __future__ import annotations

import unicodedata
from typing import Any

from sqlalchemy.ext.asyncio import AsyncSession

from .errors import BadRequest
from .texts import N_, _

__all__ = [
    "FLAG",
    "MAX_CRITERIA",
    "MAX_LENGTH",
    "clean_criteria",
    "policies_active",
    "suggestion_for",
    "unmet_criteria",
]

FLAG = "explicit_policies"

#: PE1: at most five sentences per column, each a short line.
MAX_CRITERIA = 5
MAX_LENGTH = 120

#: Moves that never count as a policy exception: nobody was there to tick anything.
AUTOMATIC_SOURCES = frozenset({"seed", "simulation"})

_BACKLOG = (N_("Request understood: who asked and why"), N_("Priority discussed"))
_ANALYSIS = (
    N_("Open questions answered"),
    N_("Scope and acceptance on the card"),
    N_("Size estimated"),
)
_NEXT = (N_("Priority confirmed"), N_("Nothing prevents starting"))
_BUILD = (N_("Acceptance criteria met"), N_("Tests passing"), N_("Code reviewed"))
_RELEASE = (N_("Released to the test environment"), N_("Test script in a comment"))
_ACCEPTANCE = (N_("The requester tested and accepted"), N_("Released to production"))

#: PE2: the standard columns by their name, without accents and in lower case (pt and en).
#: "Concluído" / "Done" has none: a card does not leave it forward.
SUGGESTIONS: dict[str, tuple[str, ...]] = {
    "backlog": _BACKLOG,
    "em analise": _ANALYSIS,
    "in analysis": _ANALYSIS,
    "proximos": _NEXT,
    "next": _NEXT,
    "em construcao": _BUILD,
    "in progress": _BUILD,
    "aguardando publicacao": _RELEASE,
    "awaiting release": _RELEASE,
    "na homologacao": _ACCEPTANCE,
    "in acceptance": _ACCEPTANCE,
}


def _plain(name: str | None) -> str:
    text = unicodedata.normalize("NFKD", name or "")
    text = "".join(ch for ch in text if not unicodedata.combining(ch))
    return " ".join(text.casefold().split())


def suggestion_for(column: dict[str, Any]) -> list[str] | None:
    """The ready-made criteria of a standard column, in the caller's language (PE2)."""
    if column.get("kind") == "done":
        return None
    found = SUGGESTIONS.get(_plain(column.get("name")))
    return [_(text) for text in found] if found else None


def clean_criteria(raw: list[Any] | None) -> list[str] | None:
    """Trimmed, without blanks or repeats; ``None`` when nothing is left (no policy)."""
    if raw is None:
        return None
    out: list[str] = []
    for item in raw:
        text = " ".join(str(item or "").split())
        if not text or text in out:
            continue
        if len(text) > MAX_LENGTH:
            raise BadRequest(
                f"An exit criterion has at most {MAX_LENGTH} characters.",
                code="exit_criterion_too_long",
                details={"criterion": text, "max_length": MAX_LENGTH},
            )
        out.append(text)
    if len(out) > MAX_CRITERIA:
        raise BadRequest(
            f"A column has at most {MAX_CRITERIA} exit criteria.",
            code="too_many_exit_criteria",
            details={"count": len(out), "max": MAX_CRITERIA},
        )
    return out or None


async def policies_active(s: AsyncSession, board: dict[str, Any]) -> bool:
    """The board uses explicit policies: its switch is on and the plan offers the flag."""
    if not board.get("explicit_policies"):
        return False
    from .deps import is_flag_effective

    return await is_flag_effective(s, FLAG)


def unmet_criteria(origin: dict[str, Any], checked: list[str] | None) -> list[str]:
    """The criteria of the column being left that ``checked`` does not name (PE3)."""
    criteria = origin.get("exit_criteria") or []
    ticked = {" ".join(str(c or "").split()) for c in checked or []}
    return [c for c in criteria if c not in ticked]
