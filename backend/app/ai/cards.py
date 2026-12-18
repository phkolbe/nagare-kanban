"""The AI functions on one card: write it (NGK-190).

Each function builds its prompt with people hidden (IA4), calls :func:`.service.run` and
returns a *proposal*: nothing here writes to a card (IA9). The screens show the proposal and
a person applies it with the ordinary card routes, passing ``ai_assist`` so the history says
the AI helped.
"""

from __future__ import annotations

from typing import Any

from sqlalchemy.ext.asyncio import AsyncSession

from .. import texts
from ..card_types import product_types
from ..config import CARD_SIZES, DEMAND_TYPES, SERVICE_CLASSES
from . import service
from .assist import card_lines, house_rules, mark, types_line
from .privacy import redactor_for

__all__ = ["write_card"]

_TITLE_MAX = 200
_TAGS_MAX = 5


def _english() -> bool:
    return texts.locale() != texts.PT_BR


def _strings(value: Any, limit: int) -> list[str]:
    if not isinstance(value, list):
        return []
    out = [str(v).strip() for v in value if str(v).strip()]
    return out[:limit]


def _first_line(text: str) -> str:
    line = next((ln.strip(" #-*\t") for ln in text.splitlines() if ln.strip()), "")
    return line[:80] or text.strip()[:80]


# ---------------------------------------------------------------------------
# NGK-190: write the card
# ---------------------------------------------------------------------------

_WRITE_TASK = (
    "Turn a person's rough request (an e-mail, a chat message, notes) into one clear kanban "
    "card. The title says the outcome in a few words. The description, in Markdown, has three "
    "short parts: the context (why), what to deliver, and the acceptance criteria as a "
    "checklist ('- [ ] ...') a tester can check. Pick the card type, the class of service, "
    "the demand type and the size from the lists given; use the class 'expedite' only when "
    "the text shows real urgency and 'fixed_date' only when it names a date. Leave the size "
    "empty when the text does not let you guess it. List what is missing to start the work as "
    "short questions. When a current card is given, improve it and keep what it already says "
    "right."
)


def _write_schema(type_keys: list[str]) -> dict[str, Any]:
    return {
        "type": "object",
        "properties": {
            "title": {"type": "string"},
            "description": {"type": "string"},
            "value_area": {"type": "string", "enum": type_keys},
            "service_class": {"type": "string", "enum": list(SERVICE_CLASSES)},
            "demand_type": {"type": "string", "enum": list(DEMAND_TYPES)},
            "size": {"type": "string", "enum": [*CARD_SIZES, ""]},
            "tags": {"type": "array", "items": {"type": "string"}},
            "questions": {"type": "array", "items": {"type": "string"}},
        },
        "required": [
            "title",
            "description",
            "value_area",
            "service_class",
            "demand_type",
            "size",
            "tags",
            "questions",
        ],
        "additionalProperties": False,
    }


def _write_fake(text: str, type_keys: list[str]) -> dict[str, Any]:
    """The fake provider's card: deterministic, built from the text itself."""
    english = _english()
    body = text.strip()
    title = _first_line(body)
    if english:
        description = (
            f"## Context\n\n{body}\n\n## What to deliver\n\n{title}.\n\n"
            "## Acceptance criteria\n\n- [ ] It works as described above.\n"
        )
        questions = ["Who is waiting for this delivery?"]
    else:
        description = (
            f"## Contexto\n\n{body}\n\n## O que entregar\n\n{title}.\n\n"
            "## Critérios de aceite\n\n- [ ] Funciona como descrito acima.\n"
        )
        questions = ["Quem está esperando esta entrega?"]
    urgent = any(w in body.lower() for w in ("urgente", "urgent", "hoje", "today", "parado"))
    return {
        "title": title,
        "description": description,
        "value_area": type_keys[0] if type_keys else "feature",
        "service_class": "expedite" if urgent else "standard",
        "demand_type": "failure"
        if any(w in body.lower() for w in ("erro", "error", "bug"))
        else "value",
        "size": "",
        "tags": [],
        "questions": questions,
    }


async def write_card(
    s: AsyncSession,
    user: dict[str, Any],
    board: dict[str, Any],
    text: str,
    card: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """A card proposal from ``text`` (and the current ``card``, to improve it)."""
    types = [t for t in await product_types(s, board["product_id"]) if not t["archived"]]
    type_keys = [t["key"] for t in types] or ["feature"]
    redactor = await redactor_for(s, english=_english())
    parts = [
        f"Board: {redactor.text(board.get('name'))}",
        f"Card types: {types_line(types) or 'feature'}",
        f"Classes of service: {', '.join(SERVICE_CLASSES)}",
        f"Demand types: {', '.join(DEMAND_TYPES)}",
        f"Sizes: {', '.join(CARD_SIZES)}",
    ]
    if card is not None:
        parts += ["", "Current card:", card_lines(card, redactor)]
    parts += ["", "The person's text:", redactor.text(text) or "(none: improve the current card)"]
    # The fake provider writes from the text, or from the card being improved.
    source = text.strip() or "\n\n".join(
        str(v) for v in ((card or {}).get("title"), (card or {}).get("description")) if v
    )
    reply = await service.run(
        s,
        user=user,
        function="write_card",
        system=house_rules(_WRITE_TASK),
        prompt="\n".join(parts),
        schema=_write_schema(type_keys),
        fake=lambda: _write_fake(source, type_keys),
    )
    data = redactor.restore(reply.data)
    title = str(data.get("title") or "").strip()[:_TITLE_MAX] or _first_line(source)
    proposal: dict[str, Any] = {
        "title": title,
        "description": str(data.get("description") or "").strip(),
        "value_area": data.get("value_area") if data.get("value_area") in type_keys else None,
        "service_class": data.get("service_class")
        if data.get("service_class") in SERVICE_CLASSES
        else "standard",
        "demand_type": data.get("demand_type")
        if data.get("demand_type") in DEMAND_TYPES
        else "value",
        "size": data.get("size") if data.get("size") in CARD_SIZES else None,
        "tags": _strings(data.get("tags"), _TAGS_MAX),
    }
    return {
        "proposal": proposal,
        "questions": _strings(data.get("questions"), 8),
        "ai": mark("write_card", reply),
    }
