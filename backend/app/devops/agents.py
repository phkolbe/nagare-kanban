"""Who wrote the code: a person, an AI agent or a bot (NGK-137, F5, DVO-17).

The plano DevOps §6 asks to mark every author as person, agent or bot by three things: the
tool's own actor type (``nagareactorkind``, which the CLI and the adapters send), the
patterns the product configures (a ``Co-Authored-By: Claude`` trailer in a commit) and the
tool's login (``copilot-swe-agent[bot]``). The patterns come by default with the known
coding agents (Paulo, 10/12/2026) and each product adds or removes its own in Administração ›
DevOps, kept in ``product_settings.devops_settings`` (ng_0017).

The classification is done when the metrics are read, not when the event arrives: changing
a pattern reclassifies the history. Order (the first that matches wins):

1. the actor's login matches an agent login -> ``agent``;
2. a commit has a co-author matching an agent co-author -> ``agent``;
3. the event says ``agent`` (``nagareactorkind``) -> ``agent``;
4. the login matches a bot login, or the event says ``bot`` -> ``bot``;
5. anything else -> ``human``.

Nothing here names or ranks people (as the REP-15): the login is only matched, never shown.
"""

from __future__ import annotations

import re
from collections.abc import Iterable, Mapping, Sequence
from typing import Any

from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import Session

from ..db import utcnow
from ..models import ProductSettings

__all__ = [
    "DEFAULT_PATTERNS",
    "KINDS",
    "Patterns",
    "classify",
    "coauthors_in",
    "load_patterns",
    "load_patterns_sync",
    "save_patterns",
]

KINDS = ("human", "agent", "bot")

#: The known coding agents (Paulo, 10/12/2026). Co-authors match a whole word of the
#: trailer's name or e-mail; logins match whole, ``*`` standing for any run of characters.
DEFAULT_PATTERNS: dict[str, list[str]] = {
    "coauthors": ["Claude", "Copilot", "Cursor", "Devin", "Codex", "Aider", "Gemini"],
    "agent_logins": [
        "claude[bot]",
        "copilot-swe-agent[bot]",
        "devin-ai-integration[bot]",
        "cursor[bot]",
        "codex[bot]",
    ],
    "bot_logins": ["dependabot[bot]", "renovate[bot]", "github-actions[bot]", "*[bot]"],
}
_FIELDS = tuple(DEFAULT_PATTERNS)
MAX_PATTERNS = 50
MAX_PATTERN_LENGTH = 100

#: ``Co-Authored-By: Name <email>`` on a line of its own, as git writes the trailer.
_TRAILER = re.compile(r"^\s*co-authored-by:\s*(.+?)\s*$", re.IGNORECASE | re.MULTILINE)


def coauthors_in(text: str | None) -> list[str]:
    """The co-authors a commit message names (``Name <email>``), at most 10."""
    seen: list[str] = []
    for match in _TRAILER.finditer(text or ""):
        value = match.group(1)[:200]
        if value not in seen:
            seen.append(value)
    return seen[:10]


def _login_regex(pattern: str) -> re.Pattern[str]:
    parts = (re.escape(piece) for piece in pattern.strip().split("*"))
    return re.compile("^" + ".*".join(parts) + "$", re.IGNORECASE)


def _word_regex(pattern: str) -> re.Pattern[str]:
    return re.compile(r"(?<![A-Za-z0-9])" + re.escape(pattern.strip()) + r"(?![A-Za-z0-9])", re.I)


class Patterns:
    """One product's patterns, compiled once per reading."""

    def __init__(self, values: Mapping[str, Sequence[str]] | None = None) -> None:
        self.values: dict[str, list[str]] = clean(values)
        self._coauthors = [_word_regex(p) for p in self.values["coauthors"]]
        self._agents = [_login_regex(p) for p in self.values["agent_logins"]]
        self._bots = [_login_regex(p) for p in self.values["bot_logins"]]

    def agent_login(self, login: str | None) -> bool:
        return bool(login) and any(r.match(str(login)) for r in self._agents)

    def bot_login(self, login: str | None) -> bool:
        return bool(login) and any(r.match(str(login)) for r in self._bots)

    def agent_coauthor(self, coauthor: str) -> bool:
        return any(r.search(coauthor) for r in self._coauthors)


def clean(values: Mapping[str, Any] | None) -> dict[str, list[str]]:
    """The three lists, trimmed and without repeats; a missing list takes the default."""
    out: dict[str, list[str]] = {}
    for field in _FIELDS:
        given = (values or {}).get(field)
        if given is None:
            out[field] = list(DEFAULT_PATTERNS[field])
            continue
        items: list[str] = []
        for item in given if isinstance(given, (list, tuple)) else []:
            text = str(item).strip()[:MAX_PATTERN_LENGTH]
            if text and text.lower() not in {i.lower() for i in items}:
                items.append(text)
        out[field] = items[:MAX_PATTERNS]
    return out


def _commit_coauthors(summary: Mapping[str, Any]) -> Iterable[str]:
    for commit in summary.get("commits") or []:
        if not isinstance(commit, Mapping):
            continue
        names = commit.get("coauthors")
        if names:
            yield from (str(n) for n in names)
        else:
            # events kept before ng_0017 without the raw payload: the trailer may still be
            # inside the 300 characters kept
            yield from coauthors_in(str(commit.get("message") or ""))


def classify(summary: Mapping[str, Any], patterns: Patterns) -> str:
    """``human``, ``agent`` or ``bot`` for one code event's summary (module docstring)."""
    login = summary.get("actor")
    declared = str(summary.get("actor_kind") or "").lower()
    if patterns.agent_login(login):
        return "agent"
    if any(patterns.agent_coauthor(name) for name in _commit_coauthors(summary)):
        return "agent"
    if declared == "agent":
        return "agent"
    if declared == "bot" or patterns.bot_login(login):
        return "bot"
    return "human"


# ---------------------------------------------------------------------------
# storage (product_settings.devops_settings, ng_0017)
# ---------------------------------------------------------------------------


def _from_row(row: ProductSettings | None) -> dict[str, list[str]]:
    settings = (row.devops_settings if row is not None else None) or {}
    return clean(settings.get("agents") if isinstance(settings, Mapping) else None)


def load_patterns_sync(db: Session, product: str) -> Patterns:
    return Patterns(_from_row(db.get(ProductSettings, product)))


async def load_patterns(s: AsyncSession, product: str) -> dict[str, list[str]]:
    return _from_row(await s.get(ProductSettings, product))


async def save_patterns(
    s: AsyncSession, product: str, values: Mapping[str, Any] | None
) -> dict[str, list[str]]:
    """Keep the product's patterns; ``None`` (or the defaults) goes back to the defaults."""
    row = await s.get(ProductSettings, product)
    if row is None:
        row = ProductSettings(product_id=product, flags={}, updated_at=utcnow())
        s.add(row)
    current = dict(row.devops_settings or {})
    if values is None:
        current.pop("agents", None)
    else:
        current["agents"] = clean(values)
    row.devops_settings = current or None
    row.updated_at = utcnow()
    await s.flush()
    return _from_row(row)
