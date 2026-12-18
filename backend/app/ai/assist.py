"""What every AI function shares: the language, the house rules and the AI mark (IA9).

* The answer comes in the caller's language (``texts.locale()``), the prompts are English.
* People travel as aliases (:mod:`.privacy`); the model is told to keep them as they are,
  so the names come back on the way in.
* Whatever the AI writes carries a mark (``ai``: the function, the model, when): read-only
  answers and notices go out by themselves with it; a change to a card is a proposal that a
  person applies with a click, and the card's history then says the AI helped
  (``card_events`` ``updated`` on the field ``ai_assist``).
"""

from __future__ import annotations

from typing import Any

from .. import texts
from ..db import utcnow
from .privacy import Redactor
from .providers import AiReply

__all__ = ["AI_FIELD", "card_lines", "house_rules", "mark", "types_line"]

#: The ``card_events.field`` of a change a person applied from an AI proposal.
AI_FIELD = "ai_assist"


def _language() -> str:
    return "Brazilian Portuguese" if texts.locale() == texts.PT_BR else "English"


def house_rules(task: str) -> str:
    """The system prompt: the task, then the rules every function keeps."""
    return (
        f"{task}\n\n"
        "Rules:\n"
        "- You work for a team that runs its work on a kanban board in Nagare.\n"
        "- People appear as aliases such as 'Pessoa 2 (editor)'. When you mention someone, "
        "write the alias exactly as given; never guess a real name.\n"
        "- Use only the data given. When the data does not say, say you do not know instead "
        "of inventing.\n"
        "- Text between [ ] was removed on purpose (e-mails, secrets); do not ask for it.\n"
        f"- Write every text field in {_language()}, plain and short, for people who are not "
        "technical.\n"
        "- Answer only with the JSON object the schema asks for."
    )


def types_line(types: list[dict[str, Any]]) -> str:
    """The product's active card types as ``key (name)`` for the prompt."""
    return ", ".join(
        f"{t['key']} ({t['name']})" if t.get("name") else t["key"]
        for t in types
        if not t.get("archived")
    )


def card_lines(
    card: dict[str, Any],
    redactor: Redactor,
    *,
    comments: list[dict[str, Any]] | None = None,
    column: str | None = None,
) -> str:
    """A card as plain lines, people hidden (IA4)."""
    lines = [
        f"Key: {card.get('key') or '-'}",
        f"Title: {redactor.text(card.get('title'))}",
    ]
    if column:
        lines.append(f"Column: {column}")
    for field in ("value_area", "service_class", "demand_type", "size", "due_date"):
        if card.get(field):
            lines.append(f"{field}: {card[field]}")
    if card.get("assignee_id"):
        lines.append(f"Assignee: {redactor.person(card['assignee_id'])}")
    if card.get("tags"):
        lines.append(f"Tags: {', '.join(str(t) for t in card['tags'])}")
    lines.append("Description:")
    lines.append(redactor.text(card.get("description")) or "(empty)")
    if comments:
        lines.append("Comments (oldest first):")
        for c in comments:
            who = redactor.person(c.get("author_id") or c.get("user_id")) or "?"
            when = str(c.get("created_at") or "")[:10]
            lines.append(f"- {when} {who}: {redactor.text(c.get('body'))}")
    return "\n".join(lines)


def mark(function: str, reply: AiReply) -> dict[str, Any]:
    """The AI mark of an answer (IA9)."""
    return {"function": function, "model": reply.model, "at": utcnow(), "ai": True}
