"""Column types that keep the API contract while the database gets real types.

The API (and the MCP server, and the vanilla frontend) speaks in strings: ids are
dashed UUID text and every instant is ISO-8601 UTC ending in ``Z``. The database
should not: on PostgreSQL ids are native ``uuid`` and instants are
``timestamptz``. These decorators translate at the boundary, so Python code keeps
handling the exact values it always handled and the schema is typed properly.

On SQLite (tests and the demo) the values are stored as that same canonical text,
which keeps raw SQL in the tests readable and byte-for-byte comparable.
"""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import Any

from sqlalchemy import JSON, String
from sqlalchemy.dialects import postgresql
from sqlalchemy.engine import Dialect
from sqlalchemy.types import TypeDecorator, TypeEngine

from .instants import day_of, from_iso, to_iso

__all__ = ["NIL_ID", "Day", "Id", "Instant", "Json", "day_of", "from_iso", "to_iso"]

#: Bound in place of a value that is not a UUID; no row ever has this id.
NIL_ID = uuid.UUID(int=0)


class Id(TypeDecorator[str]):
    """UUID: native ``uuid`` on PostgreSQL, dashed text elsewhere; ``str`` in Python."""

    impl = String(36)
    cache_ok = True

    def load_dialect_impl(self, dialect: Dialect) -> TypeEngine[Any]:
        if dialect.name == "postgresql":
            return dialect.type_descriptor(postgresql.UUID(as_uuid=True))
        return dialect.type_descriptor(String(36))

    def process_bind_param(self, value: Any, dialect: Dialect) -> Any:
        if value is None:
            return None
        try:
            parsed = value if isinstance(value, uuid.UUID) else uuid.UUID(str(value))
        except ValueError:
            # The API accepts human handles (a card key, a board slug) wherever an id
            # goes and falls back to them when the id lookup finds nothing. A value
            # that is not a UUID can never be an id: compare against the nil UUID,
            # which matches no row, instead of failing the query on PostgreSQL.
            parsed = NIL_ID
        return parsed if dialect.name == "postgresql" else str(parsed)

    def process_result_value(self, value: Any, dialect: Dialect) -> str | None:
        return None if value is None else str(value)


class Instant(TypeDecorator[str]):
    """A moment in time: ``timestamptz`` on PostgreSQL, ISO ``Z`` text elsewhere.

    Python always sees the ISO ``Z`` string. Bind values may be an ISO string (with
    ``Z`` or an offset), a bare date (taken as midnight UTC) or a ``datetime``.
    """

    impl = String(20)
    cache_ok = True

    def load_dialect_impl(self, dialect: Dialect) -> TypeEngine[Any]:
        if dialect.name == "postgresql":
            return dialect.type_descriptor(postgresql.TIMESTAMP(timezone=True))
        return dialect.type_descriptor(String(20))

    def process_bind_param(self, value: Any, dialect: Dialect) -> Any:
        moment = from_iso(value)
        if moment is None:
            return None
        if dialect.name == "postgresql":
            return moment.replace(microsecond=0)
        return to_iso(moment)

    def process_result_value(self, value: Any, dialect: Dialect) -> str | None:
        if value is None:
            return None
        if isinstance(value, datetime):
            return to_iso(value)
        return to_iso(from_iso(value))  # type: ignore[arg-type]


class Day(Instant):
    """A whole day (a card's due date, a project's start and target), 04/11/2026.

    Stored exactly like ``Instant`` (midnight UTC that starts the day), so no data moves;
    Python and the API see ``2026-11-30``. When the day ends is the reader's business: the
    metrics use the workspace time zone (``flow.metrics.end_of_day``).
    """

    cache_ok = True

    def process_bind_param(self, value: Any, dialect: Dialect) -> Any:
        return super().process_bind_param(day_of(value), dialect)

    def process_result_value(self, value: Any, dialect: Dialect) -> str | None:
        moment = super().process_result_value(value, dialect)
        return None if moment is None else moment[:10]


#: JSON documents: ``jsonb`` on PostgreSQL, JSON text elsewhere; ``list``/``dict`` in Python.
Json = JSON().with_variant(postgresql.JSONB(), "postgresql")
