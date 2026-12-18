"""The AI functions on one card: write it (NGK-190), classify it (NGK-192), find similar
cards and likely duplicates (NGK-191).

Each function builds its prompt with people hidden (IA4), calls :func:`.service.run` and
returns a *proposal*: nothing here writes to a card (IA9). The screens show the proposal and
a person applies it with the ordinary card routes, passing ``ai_assist`` so the history says
the AI helped.
"""

from __future__ import annotations

import math
import re
import unicodedata
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from .. import texts
from ..card_types import product_types
from ..config import CARD_SIZES, DEMAND_TYPES, SERVICE_CLASSES
from ..models import Board, BoardColumn, Card
from ..tenancy import in_product
from . import service
from .assist import card_lines, house_rules, mark, types_line
from .privacy import redactor_for

__all__ = ["classify", "similar", "write_card"]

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


# ---------------------------------------------------------------------------
# NGK-192: classify the card
# ---------------------------------------------------------------------------

_CLASSIFY_TASK = (
    "Classify one kanban card from its title and description. Pick its card type from the list "
    "given. Pick its demand type: 'failure' when it fixes something that should have worked "
    "(rework, a defect, an incident), 'maintenance' when it keeps what exists in order, "
    "'value' when it is something new someone asked for. Pick its class of service: "
    "'expedite' only for real urgency (something stopped, a loss today), 'fixed_date' only "
    "when a date or deadline is named, 'intangible' for an improvement with no visible "
    "urgency, otherwise 'standard'. Say why in one short sentence."
)

_FAILURE_WORDS = ("erro", "error", "bug", "falha", "quebr", "broken", "defeito", "defect")
_URGENT_WORDS = ("urgente", "urgent", "parado", "fora do ar", "down", "hoje", "today")


def _classify_schema(type_keys: list[str]) -> dict[str, Any]:
    return {
        "type": "object",
        "properties": {
            "value_area": {"type": "string", "enum": type_keys},
            "service_class": {"type": "string", "enum": list(SERVICE_CLASSES)},
            "demand_type": {"type": "string", "enum": list(DEMAND_TYPES)},
            "reason": {"type": "string"},
        },
        "required": ["value_area", "service_class", "demand_type", "reason"],
        "additionalProperties": False,
    }


def _classify_fake(text: str, type_keys: list[str]) -> dict[str, Any]:
    low = text.lower()
    failure = any(w in low for w in _FAILURE_WORDS)
    defect = "defect" if "defect" in type_keys else None
    return {
        "value_area": (defect if failure and defect else type_keys[0]) if type_keys else "feature",
        "service_class": "expedite" if any(w in low for w in _URGENT_WORDS) else "standard",
        "demand_type": "failure" if failure else "value",
        "reason": "Pelas palavras do texto." if not _english() else "From the words in the text.",
    }


async def classify(
    s: AsyncSession,
    user: dict[str, Any],
    board: dict[str, Any],
    title: str,
    description: str | None,
) -> dict[str, Any]:
    """The type, class of service and demand type the AI suggests (the fast model)."""
    types = [t for t in await product_types(s, board["product_id"]) if not t["archived"]]
    type_keys = [t["key"] for t in types] or ["feature"]
    redactor = await redactor_for(s, english=_english())
    prompt = "\n".join(
        [
            f"Card types: {types_line(types) or 'feature'}",
            f"Classes of service: {', '.join(SERVICE_CLASSES)}",
            f"Demand types: {', '.join(DEMAND_TYPES)}",
            "",
            f"Title: {redactor.text(title)}",
            "Description:",
            redactor.text(description) or "(empty)",
        ]
    )
    reply = await service.run(
        s,
        user=user,
        function="classify",
        system=house_rules(_CLASSIFY_TASK),
        prompt=prompt,
        schema=_classify_schema(type_keys),
        fake=lambda: _classify_fake(f"{title}\n{description or ''}", type_keys),
    )
    data = redactor.restore(reply.data)
    suggestion = {
        "value_area": data.get("value_area") if data.get("value_area") in type_keys else None,
        "service_class": data.get("service_class")
        if data.get("service_class") in SERVICE_CLASSES
        else None,
        "demand_type": data.get("demand_type") if data.get("demand_type") in DEMAND_TYPES else None,
    }
    return {
        "suggestion": suggestion,
        "reason": str(data.get("reason") or "").strip(),
        "ai": mark("classify", reply),
    }


# ---------------------------------------------------------------------------
# NGK-191: similar cards and likely duplicates
# ---------------------------------------------------------------------------

_SIMILAR_TASK = (
    "Someone is about to create a kanban card. Among the existing cards listed, find the ones "
    "about the same work. Mark 'duplicate' when an existing card is the same work (creating "
    "the new one would repeat it) and 'similar' when it is related work worth looking at "
    "(the same feature, the same problem, something already delivered like it). Leave out "
    "cards that only share words. Give each match one short reason. Then answer the question "
    "'have we done something like this before?' in one sentence."
)

#: How many existing cards the local search hands to the model, at most.
_CANDIDATES = 25
#: The local search's floor: below it a card is not worth the model's time.
_FLOOR = 0.18
_STOP = frozenset(
    {
        "a",
        "o",
        "e",
        "as",
        "os",
        "de",
        "da",
        "do",
        "das",
        "dos",
        "em",
        "no",
        "na",
        "nos",
        "nas",
        "um",
        "uma",
        "uns",
        "umas",
        "para",
        "por",
        "com",
        "que",
        "se",
        "ao",
        "aos",
        "the",
        "of",
        "and",
        "to",
        "in",
        "for",
        "on",
        "with",
        "an",
        "is",
        "be",
        "are",
        "this",
        "that",
        "from",
        "by",
        "at",
        "it",
        "como",
        "mais",
        "sem",
        "sobre",
        "quando",
        "onde",
        "nao",
        "não",
        "ser",
        "ter",
        "fazer",
        "feito",
        "novo",
        "nova",
        "card",
        "cartao",
        "cartão",
    }
)


def _words(text: str | None) -> set[str]:
    plain = unicodedata.normalize("NFKD", str(text or "").lower())
    plain = "".join(ch for ch in plain if not unicodedata.combining(ch))
    out = set()
    for word in re.findall(r"[a-z0-9]{3,}", plain):
        if word in _STOP:
            continue
        out.add(word[:-1] if len(word) > 4 and word.endswith("s") else word)
    return out


def _score(a: set[str], b: set[str]) -> float:
    if not a or not b:
        return 0.0
    return len(a & b) / math.sqrt(len(a) * len(b))


async def _candidates(
    s: AsyncSession, words: set[str], exclude: str | None
) -> list[dict[str, Any]]:
    """The existing cards closest to ``words`` (open and delivered, not archived, real boards)."""
    rows = await s.execute(
        select(
            Card.id,
            Card.key,
            Card.title,
            Card.description,
            Card.delivered_at,
            Card.created_at,
            Board.name.label("board_name"),
            BoardColumn.name.label("column_name"),
        )
        .join(Board, Board.id == Card.board_id)
        .join(BoardColumn, BoardColumn.id == Card.column_id)
        .where(Card.archived.is_(False), Board.kind == "operational", *in_product(Card))
        .order_by(Card.created_at.desc())
        .limit(3000)
    )
    scored = []
    for row in rows:
        data = dict(row._mapping)
        if data["id"] == exclude:
            continue
        mine = _words(data["title"]) | _words(str(data["description"] or "")[:400])
        score = _score(words, mine)
        if score >= _FLOOR:
            scored.append({**data, "score": round(score, 3)})
    scored.sort(key=lambda c: -c["score"])
    return scored[:_CANDIDATES]


def _similar_schema() -> dict[str, Any]:
    return {
        "type": "object",
        "properties": {
            "matches": {
                "type": "array",
                "items": {
                    "type": "object",
                    "properties": {
                        "key": {"type": "string"},
                        "kind": {"type": "string", "enum": ["duplicate", "similar"]},
                        "reason": {"type": "string"},
                    },
                    "required": ["key", "kind", "reason"],
                    "additionalProperties": False,
                },
            },
            "answer": {"type": "string"},
        },
        "required": ["matches", "answer"],
        "additionalProperties": False,
    }


def _similar_fake(candidates: list[dict[str, Any]]) -> dict[str, Any]:
    english = _english()
    matches = [
        {
            "key": c["key"],
            "kind": "duplicate" if c["score"] >= 0.6 else "similar",
            "reason": "Same words in the title." if english else "Mesmas palavras no título.",
        }
        for c in candidates[:5]
        if c["score"] >= 0.25
    ]
    if matches:
        answer = "Yes, there is similar work." if english else "Sim, já há trabalho parecido."
    else:
        answer = "Nothing like it." if english else "Nada parecido."
    return {"matches": matches, "answer": answer}


async def similar(
    s: AsyncSession,
    user: dict[str, Any],
    title: str,
    description: str | None,
    exclude: str | None = None,
) -> dict[str, Any]:
    """Cards about the same work: a local search narrows them, the fast model judges."""
    await service.ready(s, "similar", user.get("id"))
    words = _words(title) | _words(str(description or "")[:400])
    candidates = await _candidates(s, words, exclude)
    if not candidates:
        # Nothing shares the words: no call, no token spent.
        return {"matches": [], "answer": None, "searched": 0, "ai": None}
    redactor = await redactor_for(s, english=_english())
    lines = [
        "New card:",
        f"Title: {redactor.text(title)}",
        f"Description: {redactor.text(str(description or '')[:1500]) or '(empty)'}",
        "",
        "Existing cards (key | title | column | delivered | start of the description):",
    ]
    for c in candidates:
        lines.append(
            f"{c['key']} | {redactor.text(c['title'])} | {c['column_name']} | "
            f"{'yes' if c['delivered_at'] else 'no'} | "
            f"{redactor.text(str(c['description'] or '')[:200]).replace(chr(10), ' ')}"
        )
    reply = await service.run(
        s,
        user=user,
        function="similar",
        system=house_rules(_SIMILAR_TASK),
        prompt="\n".join(lines),
        schema=_similar_schema(),
        fake=lambda: _similar_fake(candidates),
    )
    data = redactor.restore(reply.data)
    by_key = {c["key"]: c for c in candidates}
    matches = []
    seen: set[str] = set()
    for m in data.get("matches") or []:
        card = by_key.get(str(m.get("key") or "").strip())
        if card is None or card["key"] in seen:
            continue
        seen.add(card["key"])
        matches.append(
            {
                "id": card["id"],
                "key": card["key"],
                "title": card["title"],
                "board_name": card["board_name"],
                "column_name": card["column_name"],
                "delivered": bool(card["delivered_at"]),
                "kind": "duplicate" if m.get("kind") == "duplicate" else "similar",
                "reason": str(m.get("reason") or "").strip(),
            }
        )
    matches.sort(key=lambda m: m["kind"] != "duplicate")
    return {
        "matches": matches,
        "answer": str(data.get("answer") or "").strip() or None,
        "searched": len(candidates),
        "ai": mark("similar", reply),
    }
