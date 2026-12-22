"""Instants as the app reads and writes them: ISO-8601 UTC text ending in ``Z``.

Pure on purpose (standard library only): the flow engine reads instants without pulling the
database layer in (KAWA-104). :mod:`.sqltypes` and :mod:`.db` re-export these names.
"""

from __future__ import annotations

from datetime import UTC, date, datetime, time
from typing import Any

__all__ = ["day_of", "from_iso", "parse_iso", "to_iso"]


def to_iso(moment: datetime) -> str:
    """``2026-10-15T12:00:00Z`` — second precision, always UTC."""
    if moment.tzinfo is None:
        moment = moment.replace(tzinfo=UTC)
    return moment.astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")


def from_iso(value: Any) -> datetime | None:
    """Parse what the API accepts for an instant: ISO timestamp, ``Z`` or offset, or a date."""
    if value is None:
        return None
    if isinstance(value, datetime):
        return value if value.tzinfo else value.replace(tzinfo=UTC)
    if isinstance(value, date):
        return datetime.combine(value, time(0, 0), tzinfo=UTC)
    text = str(value).strip()
    if not text:
        return None
    if text.endswith(("Z", "z")):
        text = text[:-1] + "+00:00"
    try:
        parsed = datetime.fromisoformat(text)
    except ValueError as exc:
        raise ValueError(f"Not an ISO-8601 instant: {value!r}") from exc
    return parsed if parsed.tzinfo else parsed.replace(tzinfo=UTC)


def parse_iso(value: Any) -> datetime | None:
    """Parse any timestamp this app writes back into an aware UTC datetime."""
    try:
        return from_iso(value)
    except ValueError:
        return None


def day_of(value: Any) -> str | None:
    """The calendar day a value names, ``2026-11-30``: a date, or the date part of an ISO
    timestamp in its own offset (``2026-11-30T23:00:00-03:00`` is still the 30th)."""
    if value is None:
        return None
    if isinstance(value, datetime):
        return value.date().isoformat()
    if isinstance(value, date):
        return value.isoformat()
    text = str(value).strip()
    if not text:
        return None
    if text.endswith(("Z", "z")):
        text = text[:-1] + "+00:00"
    try:
        return datetime.fromisoformat(text).date().isoformat()
    except ValueError as exc:
        raise ValueError(f"Not an ISO-8601 date: {value!r}") from exc
