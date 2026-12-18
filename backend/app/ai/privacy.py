"""What leaves for the provider, and how people are hidden (IA4, NGK-189).

* People become roles: each person gets an alias with the role (``Pessoa 2 (editor)``),
  the same along the whole request; their names and e-mails in any text become the
  alias. The answer comes back with the names restored before anyone sees it.
* Any other e-mail address becomes ``[e-mail]``; anything after ``senha``, ``password``,
  ``token``, ``chave`` or ``api key`` becomes ``[omitido]``.
* Attachments never go (the Nagare has none to send); comments go only where the function
  needs them and the administrator did not switch them off.
"""

from __future__ import annotations

import re
from collections.abc import Iterable, Mapping
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from ..models import User

__all__ = ["Redactor", "redactor_for"]

_EMAIL = re.compile(r"[\w.+-]+@[\w-]+(?:\.[\w-]+)+")
_SECRET = re.compile(
    r"(?i)\b(senha|password|passwd|token|chave|api[ _-]?key|secret|segredo)(\s*[:=]\s*)(\S+)"
)
_ROLE_PT = {
    "master": "master",
    "administrator": "administrador",
    "editor": "editor",
    "viewer": "leitor",
    "simulator": "simulador",
    "system": "sistema",
}


class Redactor:
    """Swaps people for aliases on the way out and back on the way in."""

    def __init__(self, people: Iterable[Mapping[str, Any]], *, english: bool = False) -> None:
        self._alias: dict[str, str] = {}
        self._names: list[tuple[re.Pattern[str], str]] = []
        self._back: dict[str, str] = {}
        word = "Person" if english else "Pessoa"
        for n, person in enumerate(
            sorted(people, key=lambda p: str(p.get("created_at") or p.get("id"))), start=1
        ):
            role = str(person.get("role") or "")
            label = role if english else _ROLE_PT.get(role, role)
            alias = f"{word} {n} ({label})" if label else f"{word} {n}"
            self._alias[str(person["id"])] = alias
            name = str(person.get("name") or "").strip()
            if name:
                self._back[alias] = name
            for text in (person.get("email"), name if len(name) >= 4 else None):
                if text:
                    self._names.append((re.compile(re.escape(str(text)), re.IGNORECASE), alias))
        # Longer names first, so "Ana Maria" goes before "Ana".
        self._names.sort(key=lambda item: -len(item[0].pattern))

    def person(self, user_id: str | None) -> str | None:
        """The alias of a person id (``None`` for nobody)."""
        if not user_id:
            return None
        return self._alias.get(str(user_id), "?")

    def text(self, value: Any) -> str:
        """``value`` with people, e-mails and secrets hidden."""
        if value is None:
            return ""
        out = str(value)
        for pattern, alias in self._names:
            out = pattern.sub(alias, out)
        out = _EMAIL.sub("[e-mail]", out)
        return _SECRET.sub(lambda m: f"{m.group(1)}{m.group(2)}[omitido]", out)

    def restore(self, value: Any) -> Any:
        """The answer with the names back (strings, lists and dicts, recursively)."""
        if isinstance(value, str):
            out = value
            for alias, name in sorted(self._back.items(), key=lambda kv: -len(kv[0])):
                out = out.replace(alias, name)
            return out
        if isinstance(value, list):
            return [self.restore(v) for v in value]
        if isinstance(value, dict):
            return {k: self.restore(v) for k, v in value.items()}
        return value


async def redactor_for(s: AsyncSession, *, english: bool = False) -> Redactor:
    rows = await s.execute(select(User.id, User.name, User.email, User.role, User.created_at))
    return Redactor([dict(r._mapping) for r in rows], english=english)
