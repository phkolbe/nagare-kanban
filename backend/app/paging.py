"""Optional pagination for list endpoints (NGK-124, RM-06).

Every list answers ``{"items": [...], "total": n, "has_more": bool}``. ``limit`` and
``offset`` are *optional*: a caller that sends no ``limit`` keeps getting the whole list,
exactly as before, so the screens, the MCP, Sarah's kit, SR Adv and the Financeiro do not
break. ``total`` is always the size of the whole (filtered) list, never of the page, and
``has_more`` says whether a next page exists (``offset + len(items) < total``).

The order of every paginated list ends in the row id, so pages never repeat or skip a row
when two rows share a timestamp.
"""

from __future__ import annotations

from collections.abc import Callable, Sequence
from dataclasses import dataclass
from typing import Any

from fastapi import Query
from sqlalchemy import Select

LIMIT_HELP = "Page size. Without it the whole list comes back (NGK-124)."
OFFSET_HELP = "Rows to skip before the page starts."


@dataclass(frozen=True)
class Page:
    limit: int | None = None
    offset: int = 0

    def slice[T](self, rows: Sequence[T]) -> list[T]:
        """The page out of a list already in memory."""
        end = None if self.limit is None else self.offset + self.limit
        return list(rows[self.offset : end])

    def apply(self, stmt: Select[Any]) -> Select[Any]:
        """The page as SQL (``OFFSET``/``LIMIT``); the statement must be ordered."""
        if self.offset:
            stmt = stmt.offset(self.offset)
        if self.limit is not None:
            stmt = stmt.limit(self.limit)
        return stmt

    def has_more(self, shown: int, total: int) -> bool:
        return self.offset + shown < total

    def envelope(self, items: list[Any], total: int | None = None, **extra: Any) -> dict[str, Any]:
        """``{items, total, has_more}`` plus any extra keys the list already had."""
        whole = len(items) if total is None else total
        return {
            "items": items,
            "total": whole,
            "has_more": self.has_more(len(items), whole),
            **extra,
        }


def page_params(max_limit: int = 1000) -> Callable[..., Page]:
    """A FastAPI dependency reading the optional ``limit`` and ``offset``."""

    def dependency(
        limit: int | None = Query(None, ge=1, le=max_limit, description=LIMIT_HELP),
        offset: int = Query(0, ge=0, description=OFFSET_HELP),
    ) -> Page:
        return Page(limit=limit, offset=offset)

    return dependency


def page_slice[T](rows: Sequence[T], page: Page) -> tuple[list[T], int]:
    """The page and the whole count, for lists computed in memory."""
    return page.slice(rows), len(rows)
