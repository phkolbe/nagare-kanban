"""Cost of delay (CD3) and discard with a reason upstream (NGK-150, 18/12/2026).

Decisions UP1–UP9 (decisoes-nagare §26):

* **Cost of delay** (UP1): by default a scale picked from lists — the value for the customer
  (``low``, ``medium``, ``high``, ``very_high``) times the urgency (``can_wait``, ``decays``,
  ``fixed_date``, ``now``), in points per week; or, when the product chose ``money``, the
  amount lost per week of delay typed on the card.
* **CD3** (UP2) is the cost of delay per week divided by the duration in weeks. The duration
  comes from the card's size: the median lead time (commitment → delivery) of the board's
  cards of that size over the last year, with at least :data:`MIN_SAMPLE` of them; otherwise
  the product's table (:data:`DEFAULT_SIZE_DAYS` until the administrator changes it). A card
  without a size or without a cost has no CD3, and says which one is missing.
* **Exit with a reason** (UP5): before the commitment point a card is *discarded* — a good,
  cheap decision —, after it *aborted* (the Kawa's rule, ``kawa.model.exit_kind``). Both
  archive the card; restoring it clears the exit.
* **Rates** (UP7): discard rate = discarded ÷ (discarded + committed) in the window; abort
  rate = aborted ÷ (aborted + delivered).

The arithmetic (cost, typical durations, CD3 and rates) is the Kawa's (:mod:`kawa.indicators`,
KAWA-106); the scales, the table, the rounding and the names are the product's.

Everything here sits behind the flag :data:`FLAG` (Business, on in the standalone Nagare and
in the Pampufa products, PPLAT-568).
"""

from __future__ import annotations

import re
import unicodedata
from datetime import UTC, datetime, timedelta
from typing import Any

from kawa import indicators as _ind
from kawa.flow import exit_counts
from kawa.model import Exit
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from .db import iso, new_id, parse_iso, utcnow
from .errors import BadRequest
from .models import (
    PRODUCT_STANDALONE,
    BoardColumn,
    Card,
    DiscardReason,
    ProductSettings,
    as_dict,
)
from .texts import N_, _

__all__ = [
    "COD_MODES",
    "COD_URGENCY",
    "COD_VALUE",
    "DEFAULT_REASONS",
    "DEFAULT_SIZE_DAYS",
    "FLAG",
    "MIN_SAMPLE",
    "OTHER",
    "PRODUCT_REASONS",
    "REASON_LABELS",
    "check_reason",
    "cod_settings",
    "default_reasons",
    "discard_stats",
    "materialise_reasons",
    "product_reasons",
    "reason_key_from_name",
    "reason_label",
    "size_durations",
    "triage",
]

FLAG = "cost_of_delay"

#: UP1: the value for the customer, in points.
COD_VALUE: dict[str, int] = {"low": 1, "medium": 3, "high": 5, "very_high": 8}
#: UP1: how the value is lost while the card waits, as a multiplier.
COD_URGENCY: dict[str, int] = {"can_wait": 1, "decays": 2, "fixed_date": 3, "now": 5}
COD_MODES: tuple[str, ...] = ("scale", "money")

SIZES: tuple[str, ...] = ("xs", "s", "m", "l", "xl")
#: UP2: the days per size while the board has too few delivered cards of that size.
DEFAULT_SIZE_DAYS: dict[str, float] = {"xs": 1, "s": 3, "m": 8, "l": 20, "xl": 40}
#: Delivered cards of a size the board needs before its own median replaces the table.
MIN_SAMPLE = 5
#: How far back the board's history counts for the durations.
HISTORY_DAYS = 365

#: UP4: the reasons a product starts with; ``other`` asks for a text.
DEFAULT_REASONS: tuple[str, ...] = (
    "no_value",
    "duplicate",
    "solved_elsewhere",
    "too_costly",
    "missed_window",
    "other",
)
#: PPLAT-568: the list a Pampufa product starts with (Paulo, 24/12/2026).
PRODUCT_REASONS: tuple[str, ...] = (
    "not_needed",
    "duplicate",
    "solved_elsewhere",
    "opened_by_mistake",
    "client_gave_up",
    "other",
)
#: The reason that asks for a text.
OTHER = "other"
REASON_LABELS: dict[str, str] = {
    "not_needed": N_("Not needed anymore"),
    "opened_by_mistake": N_("Opened by mistake"),
    "client_gave_up": N_("The client gave up"),
    "no_value": N_("Not enough value"),
    "duplicate": N_("Duplicate"),
    "solved_elsewhere": N_("Solved another way"),
    "too_costly": N_("Costs too much"),
    "missed_window": N_("Missed the window"),
    "other": N_("Other"),
}
EXIT_LABELS: dict[str, str] = {"discarded": N_("Discarded"), "aborted": N_("Aborted")}


# ---------------------------------------------------------------------------
# the product's settings (UP1, UP2)
# ---------------------------------------------------------------------------


def _size_days(raw: Any) -> dict[str, float]:
    out = dict(DEFAULT_SIZE_DAYS)
    for size, days in (raw or {}).items():
        if size in out and isinstance(days, int | float) and days > 0:
            out[size] = float(days)
    return out


async def cod_settings(s: AsyncSession, product_id: str) -> dict[str, Any]:
    """``{mode, size_days}`` of the product (the defaults where it set nothing)."""
    row = await s.get(ProductSettings, product_id)
    mode = row.cod_mode if row is not None and row.cod_mode in COD_MODES else "scale"
    return {"mode": mode, "size_days": _size_days(row.size_days if row is not None else None)}


# ---------------------------------------------------------------------------
# the product's reasons (UP4), like the card types
# ---------------------------------------------------------------------------


def reason_label(key: str | None, name: str | None = None) -> str:
    """The reason's name in the caller's language."""
    if name:
        return name
    if key in REASON_LABELS:
        return _(REASON_LABELS[key])
    return key or "—"


def default_reasons(product_id: str) -> tuple[str, ...]:
    """The list before the product changes it: its own in the Pampufa products."""
    return DEFAULT_REASONS if product_id == PRODUCT_STANDALONE else PRODUCT_REASONS


async def product_reasons(s: AsyncSession, product_id: str) -> list[dict[str, Any]]:
    """The product's reasons in order, archived ones included (``builtin``: the default list)."""
    rows = (
        await s.scalars(
            select(DiscardReason)
            .where(DiscardReason.product_id == product_id)
            .order_by(DiscardReason.position, DiscardReason.key)
        )
    ).all()
    if not rows:
        return [
            {"key": key, "name": None, "position": i, "archived": False, "builtin": True}
            for i, key in enumerate(default_reasons(product_id))
        ]
    return [
        {
            "key": row.key,
            "name": row.name,
            "position": int(row.position or 0),
            "archived": bool(row.archived),
            "builtin": False,
        }
        for row in rows
    ]


async def check_reason(s: AsyncSession, product_id: str, key: str) -> dict[str, Any]:
    """The reason ``key`` if it is an active reason of the product."""
    for reason in await product_reasons(s, product_id):
        if reason["key"] == key and not reason["archived"]:
            return reason
    raise BadRequest(
        f"“{key}” is not a discard reason of this product.",
        code="invalid_discard_reason",
        details={"reason": key},
    )


async def materialise_reasons(s: AsyncSession, product_id: str) -> None:
    """Copy the default list into rows, so the product can change it (no-op if it has one)."""
    exists = await s.scalar(
        select(func.count())
        .select_from(DiscardReason)
        .where(DiscardReason.product_id == product_id)
    )
    if exists:
        return
    now = utcnow()
    for position, key in enumerate(default_reasons(product_id)):
        s.add(
            DiscardReason(
                id=new_id(),
                product_id=product_id,
                key=key,
                name=None,
                position=position,
                archived=False,
                created_at=now,
            )
        )
    await s.flush()


def reason_key_from_name(name: str, taken: set[str]) -> str:
    """A stable key for a new reason: the name without accents, ``_`` for the rest, unique."""
    plain = unicodedata.normalize("NFKD", name).encode("ascii", "ignore").decode("ascii")
    base = re.sub(r"[^a-z0-9]+", "_", plain.lower()).strip("_")[:20].strip("_") or "motivo"
    key, n = base, 2
    while key in taken:
        suffix = f"_{n}"
        key = f"{base[: 20 - len(suffix)]}{suffix}"
        n += 1
    return key


async def _reason_names(s: AsyncSession, product_id: str) -> dict[str, str]:
    return {
        r["key"]: reason_label(r["key"], r["name"]) for r in await product_reasons(s, product_id)
    }


# ---------------------------------------------------------------------------
# durations and CD3 (UP2)
# ---------------------------------------------------------------------------


async def size_durations(
    s: AsyncSession, board: dict[str, Any], *, now: datetime | None = None
) -> dict[str, dict[str, Any]]:
    """Per size, ``{days, source, sample}``: the board's median lead time or the table."""
    now = now or datetime.now(UTC)
    table = (await cod_settings(s, str(board["product_id"])))["size_days"]
    rows = await s.execute(
        select(Card.size, Card.committed_at, Card.delivered_at).where(
            Card.board_id == board["id"],
            Card.size.is_not(None),
            Card.committed_at.is_not(None),
            Card.delivered_at.is_not(None),
            Card.delivered_at >= iso(now - timedelta(days=HISTORY_DAYS)),
        )
    )
    history = [
        (size, (end - start).total_seconds() / 86400.0)
        for size, committed, delivered in rows.all()
        if (start := parse_iso(committed)) and (end := parse_iso(delivered)) and end >= start
    ]
    durations = _ind.typical_durations(
        history, {size: table[size] for size in SIZES}, min_sample=MIN_SAMPLE
    )
    return {
        size: {
            "days": round(one.days, 1) if one.source == "history" else table[size],
            "source": one.source,
            "sample": one.sample,
        }
        for size, one in durations.items()
    }


def cost_of_delay(card: dict[str, Any], mode: str) -> float | None:
    """The card's cost of delay per week, in points (scale) or money, or ``None``."""
    if mode == "money":
        weekly = card.get("cod_weekly")
        return float(weekly) if weekly is not None and float(weekly) >= 0 else None
    value, urgency = (
        COD_VALUE.get(card.get("cod_value") or ""),
        COD_URGENCY.get(card.get("cod_urgency") or ""),
    )
    if value is None or urgency is None:
        return None
    return _ind.cost_of_delay(value, urgency)


def cd3_of(card: dict[str, Any], mode: str, durations: dict[str, dict[str, Any]]) -> dict[str, Any]:
    """``{cod, duration_days, duration_source, cd3, missing}`` for one card."""
    cod = cost_of_delay(card, mode)
    duration = durations.get(card.get("size") or "")
    missing = None if cod is not None else "cost"
    if duration is None:
        missing = missing or "size"
    cd3 = None
    if cod is not None and duration is not None:
        cd3 = round(_ind.cd3(cod, float(duration["days"])), 2)
    return {
        "cod": cod,
        "duration_days": duration["days"] if duration else None,
        "duration_source": duration["source"] if duration else None,
        "cd3": cd3,
        "missing": missing,
    }


async def triage(s: AsyncSession, board: dict[str, Any]) -> dict[str, Any]:
    """UP3: the upstream options of the board ranked by CD3 (the ones without one last)."""
    settings = await cod_settings(s, str(board["product_id"]))
    durations = await size_durations(s, board)
    columns = {
        column.id: column
        for column in await s.scalars(
            select(BoardColumn).where(
                BoardColumn.board_id == board["id"], BoardColumn.segment == "upstream"
            )
        )
    }
    items: list[dict[str, Any]] = []
    if columns:
        cards = await s.scalars(
            select(Card).where(
                Card.board_id == board["id"],
                Card.column_id.in_(list(columns)),
                Card.archived.is_(False),
                Card.delivered_at.is_(None),
            )
        )
        for row in cards:
            card = as_dict(row) or {}
            column = columns[card["column_id"]]
            items.append(
                {
                    "id": card["id"],
                    "key": card["key"],
                    "title": card["title"],
                    "column_id": card["column_id"],
                    "column_name": column.name,
                    "column_position": int(column.position or 0),
                    "size": card.get("size"),
                    "service_class": card.get("service_class"),
                    "cod_value": card.get("cod_value"),
                    "cod_urgency": card.get("cod_urgency"),
                    "cod_weekly": card.get("cod_weekly"),
                    "created_at": card.get("created_at"),
                    **cd3_of(card, settings["mode"], durations),
                }
            )
    items.sort(
        key=lambda item: (
            item["cd3"] is None,
            -(item["cd3"] or 0.0),
            item["column_position"],
            item["key"],
        )
    )
    for rank, item in enumerate(items, start=1):
        item["rank"] = rank if item["cd3"] is not None else None
    return {
        "board_id": board["id"],
        "mode": settings["mode"],
        "durations": durations,
        "items": items,
        "with_cd3": sum(1 for item in items if item["cd3"] is not None),
        "generated_at": utcnow(),
    }


# ---------------------------------------------------------------------------
# rates (UP7)
# ---------------------------------------------------------------------------


def _pct(share: float | None) -> float | None:
    return None if share is None else round(share * 100.0, 1)


async def discard_stats(
    s: AsyncSession,
    board: dict[str, Any],
    start: datetime,
    end: datetime,
    *,
    project_id: str | None = None,
) -> dict[str, Any]:
    """Discards and aborts of the window, the two rates and the reasons grouped."""
    lo, hi = iso(start), iso(end)
    base = [Card.board_id == board["id"]]
    if project_id:
        base.append(Card.project_id == project_id)

    async def count(*conditions: Any) -> int:
        return int(
            await s.scalar(select(func.count()).select_from(Card).where(*base, *conditions)) or 0
        )

    committed = await count(Card.committed_at >= lo, Card.committed_at <= hi)
    delivered = await count(Card.delivered_at >= lo, Card.delivered_at <= hi)
    exits = (
        await s.scalars(
            select(Card)
            .where(*base, Card.exit_kind.is_not(None), Card.exited_at >= lo, Card.exited_at <= hi)
            # newest exit first; two exits in the same second keep a stable order
            .order_by(Card.exited_at.desc(), Card.created_at.desc(), Card.id)
        )
    ).all()
    counts = exit_counts(
        Exit(card.id, card.exit_kind, at)  # type: ignore[arg-type]
        for card in exits
        if (at := parse_iso(card.exited_at)) is not None
    )
    rates = _ind.ExitRates(
        committed=committed,
        delivered=delivered,
        discarded=counts["discarded"],
        aborted=counts["aborted"],
    )
    names = await _reason_names(s, str(board["product_id"]))
    grouped: dict[tuple[str, str], int] = {}
    for card in exits:
        pair = (str(card.exit_kind), str(card.exit_reason or "other"))
        grouped[pair] = grouped.get(pair, 0) + 1
    reasons = [
        {
            "kind": kind,
            "reason": reason,
            "name": names.get(reason) or reason_label(reason),
            "count": n,
        }
        for (kind, reason), n in sorted(grouped.items(), key=lambda kv: (-kv[1], kv[0]))
    ]
    return {
        "board_id": board["id"],
        "from": lo,
        "to": hi,
        "discarded": rates.discarded,
        "committed": committed,
        "aborted": rates.aborted,
        "delivered": delivered,
        "discard_rate_pct": _pct(rates.discard),
        "abort_rate_pct": _pct(rates.abort),
        "decided": rates.decided,
        "low_confidence": rates.decided < MIN_SAMPLE,
        "reasons": reasons,
        "cards": [
            {
                "id": card.id,
                "key": card.key,
                "title": card.title,
                "kind": card.exit_kind,
                "reason": card.exit_reason,
                "reason_name": names.get(card.exit_reason or "") or reason_label(card.exit_reason),
                "note": card.exit_note,
                "exited_at": card.exited_at,
            }
            for card in exits[:50]
        ],
    }
