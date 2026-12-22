"""How long each card sat in each column: the Nagare's view of the Kawa's flow model.

The reconstruction itself — dwell intervals, touch and wait, lead times, first reach — is
:mod:`kawa.flow` (KAWA-104). This module speaks both languages:

* **in:** :func:`to_stages`, :func:`to_item`, :func:`to_moves` and :func:`to_exit` turn the
  rows the app works with (dicts with ISO strings) into the package's objects;
* **out:** :class:`Interval`, :class:`TouchWait` and :class:`LeadTimes` give the numbers back
  with the column's name, the rounding and the ISO text the screens and the API read.

There is no SQL here and nothing imports it: the readers are in :mod:`.adapter`.

Column ``kind`` decides what a dwell *means* (SPEC §2.4):

===========  ==========================================================
``activity`` touch time — someone is actually working the item
``queue``    wait time — the item is parked between activities
``envelope`` sealed demand, counted only when the board opts in (Req. 8)
``done``     terminal; the card has left the system, the clock stops
===========  ==========================================================

The envelope is the Nagare's own idea. To the Kawa it is a queue (nobody is working the
item); keeping it apart, or out, is done here.
"""

from __future__ import annotations

from bisect import bisect_right
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass, field, replace
from datetime import UTC, datetime
from typing import Any

from kawa import flow as _flow
from kawa.model import Exit, Item, Move, Stage
from kawa.model import Interval as Visit
from kawa.time import DAY

from ..instants import parse_iso, to_iso

__all__ = [
    "ACTIVITY",
    "DAY",
    "DONE",
    "ENVELOPE",
    "QUEUE",
    "CardFlow",
    "Interval",
    "LeadTimes",
    "TouchWait",
    "card_intervals",
    "column_at",
    "first_reach_times",
    "flow_start",
    "lead_times",
    "overlap_seconds",
    "reached_by",
    "reference_instant",
    "to_exit",
    "to_item",
    "to_moves",
    "to_stages",
    "touch_wait",
]

ENVELOPE = "envelope"
QUEUE = "queue"
ACTIVITY = "activity"
DONE = "done"


# ---------------------------------------------------------------------------
# rows -> the Kawa's objects
# ---------------------------------------------------------------------------


def to_stages(columns: Mapping[str, Mapping[str, Any]]) -> dict[str, Stage]:
    """The board's columns as stages, by id. An envelope is a queue to the package."""
    out: dict[str, Stage] = {}
    for column_id, column in columns.items():
        kind = str(column.get("kind") or QUEUE)
        out[column_id] = Stage(
            id=column_id,
            kind=QUEUE if kind == ENVELOPE else kind,  # type: ignore[arg-type]
            segment=column.get("segment") or "downstream",  # type: ignore[arg-type]
            position=int(column.get("position") or 0),
            is_commitment=bool(column.get("is_commitment_point")),
            is_delivery=bool(column.get("is_delivery_point")),
        )
    return out


def to_item(card: Mapping[str, Any], include_envelope: bool = False) -> Item:
    """The card without its title: ids, instants and categories.

    The customer's clock starts at :func:`flow_start`; the commitment is the one stamped on
    the card (people may correct it), never one guessed from the movements.
    """
    created = parse_iso(card.get("created_at")) or parse_iso(card.get("opened_at"))
    if created is None:
        raise ValueError(f"card {card.get('id')!r} has no creation date")
    return Item(
        id=str(card.get("id")),
        created_at=created,
        started_at=parse_iso(flow_start(card, include_envelope)),
        committed_at=parse_iso(card.get("committed_at")),
        class_of_service=card.get("service_class"),
        demand_type=card.get("demand_type"),
        size=card.get("size"),
    )


def to_exit(card: Mapping[str, Any]) -> Exit | None:
    """How the card left the flow: delivered, or discarded/aborted with a reason (UP5)."""
    delivered = parse_iso(card.get("delivered_at"))
    if delivered is not None:
        return Exit(str(card.get("id")), "delivered", delivered)
    left = parse_iso(card.get("exited_at"))
    if left is not None and card.get("exit_kind"):
        return Exit(str(card.get("id")), card["exit_kind"], left)
    return None


def to_moves(card: Mapping[str, Any], rows: Iterable[Mapping[str, Any]]) -> list[Move]:
    """The card's ``card_movements`` rows as moves, in the order given.

    A card with no history is taken to be in its current column since it was created: better
    an honest single interval than a silent empty result (boards imported without history).
    """
    card_id = str(card.get("id"))
    moves = [
        Move(card_id, str(row["to_column_id"]), at)
        for row in rows
        if row.get("to_column_id") and (at := parse_iso(row.get("moved_at"))) is not None
    ]
    if moves:
        return moves
    created = parse_iso(card.get("created_at"))
    if not card.get("column_id") or created is None:
        return []
    return [Move(card_id, str(card["column_id"]), created)]


# ---------------------------------------------------------------------------
# the Kawa's numbers -> what the screens read
# ---------------------------------------------------------------------------


@dataclass(slots=True)
class Interval:
    """One continuous visit of one card to one column: the Kawa's visit plus the column."""

    kawa: Visit
    column: Mapping[str, Any]

    @property
    def card_id(self) -> str:
        return self.kawa.item_id

    @property
    def column_id(self) -> str:
        return self.kawa.stage_id

    @property
    def column_name(self) -> str:
        return str(self.column.get("name") or "")

    @property
    def kind(self) -> str:
        """The column's kind, ``envelope`` included (a queue to the Kawa)."""
        return str(self.column.get("kind") or QUEUE)

    @property
    def segment(self) -> str:
        return str(self.column.get("segment") or "downstream")

    @property
    def position(self) -> int:
        return int(self.column.get("position") or 0)

    @property
    def entered(self) -> datetime:
        return self.kawa.entered_at

    @property
    def exited(self) -> datetime | None:
        return self.kawa.exited_at

    @property
    def entered_at(self) -> str:
        return to_iso(self.kawa.entered_at)

    @property
    def exited_at(self) -> str | None:
        exited = self.kawa.exited_at
        return None if exited is None else to_iso(exited)

    @property
    def seconds(self) -> float:
        return self.kawa.seconds

    @property
    def is_open(self) -> bool:
        return self.kawa.is_open

    @property
    def is_terminal(self) -> bool:
        return self.kawa.is_terminal

    @property
    def visit(self) -> int:
        return self.kawa.visit

    def as_dict(self) -> dict[str, Any]:
        """JSON-friendly projection (used by the tests)."""
        return {
            "card_id": self.card_id,
            "column_id": self.column_id,
            "column_name": self.column_name,
            "kind": self.kind,
            "segment": self.segment,
            "position": self.position,
            "entered_at": self.entered_at,
            "exited_at": self.exited_at,
            "seconds": round(self.seconds, 3),
            "days": round(self.seconds / DAY, 4),
            "is_open": self.is_open,
            "is_terminal": self.is_terminal,
            "visit": self.visit,
        }


@dataclass(slots=True)
class TouchWait:
    """The touch/wait split of a single card (SPEC §7.1)."""

    touch_seconds: float = 0.0
    wait_seconds: float = 0.0
    envelope_seconds: float = 0.0
    include_envelope: bool = False
    by_column: dict[str, dict[str, Any]] = field(default_factory=dict)

    @property
    def total_seconds(self) -> float:
        """Touch + wait, plus envelope time when the board counts it."""
        total = self.touch_seconds + self.wait_seconds
        if self.include_envelope:
            total += self.envelope_seconds
        return total

    @property
    def flow_efficiency(self) -> float | None:
        """``touch / (touch + wait) × 100``; ``None`` when nothing elapsed."""
        total = self.total_seconds
        if total <= 0:
            return None
        return self.touch_seconds / total * 100.0

    def as_dict(self) -> dict[str, Any]:
        efficiency = self.flow_efficiency
        return {
            "touch_seconds": round(self.touch_seconds, 3),
            "wait_seconds": round(self.wait_seconds, 3),
            "envelope_seconds": round(self.envelope_seconds, 3),
            "total_seconds": round(self.total_seconds, 3),
            "touch_days": round(self.touch_seconds / DAY, 4),
            "wait_days": round(self.wait_seconds / DAY, 4),
            "envelope_days": round(self.envelope_seconds / DAY, 4),
            "total_days": round(self.total_seconds / DAY, 4),
            "flow_efficiency": None if efficiency is None else round(efficiency, 2),
            "include_envelope": self.include_envelope,
        }


@dataclass(slots=True)
class LeadTimes:
    """The three lead times of SPEC §7.1, in seconds (``None`` when unknowable)."""

    customer: float | None = None
    discovery: float | None = None
    system: float | None = None
    #: ``committed_at − created_at`` regardless of the envelope toggle, so the
    #: raw SPEC formula stays available next to the toggle-aware number.
    discovery_full: float | None = None
    start_at: str | None = None
    committed_at: str | None = None
    delivered_at: str | None = None

    @staticmethod
    def _days(value: float | None) -> float | None:
        return None if value is None else round(value / DAY, 4)

    @property
    def customer_days(self) -> float | None:
        return self._days(self.customer)

    @property
    def discovery_days(self) -> float | None:
        return self._days(self.discovery)

    @property
    def system_days(self) -> float | None:
        return self._days(self.system)

    def as_dict(self) -> dict[str, Any]:
        return {
            "customer": None if self.customer is None else round(self.customer, 3),
            "discovery": None if self.discovery is None else round(self.discovery, 3),
            "system": None if self.system is None else round(self.system, 3),
            "discovery_full": (
                None if self.discovery_full is None else round(self.discovery_full, 3)
            ),
            "customer_days": self.customer_days,
            "discovery_days": self.discovery_days,
            "system_days": self.system_days,
            "discovery_full_days": self._days(self.discovery_full),
            "start_at": self.start_at,
            "committed_at": self.committed_at,
            "delivered_at": self.delivered_at,
        }


@dataclass(slots=True)
class CardFlow:
    """A card bundled with its reconstructed intervals."""

    card: dict[str, Any]
    intervals: list[Interval] = field(default_factory=list)

    @property
    def id(self) -> str:
        return str(self.card.get("id"))


# ---------------------------------------------------------------------------
# the calculation, card by card
# ---------------------------------------------------------------------------


def reference_instant(now: str | datetime | None) -> datetime:
    """The 'as of' instant used to measure in-flight intervals (the clock when ``None``)."""
    return parse_iso(now) or datetime.now(UTC)


def visits_of(
    item: Item,
    moves: Iterable[Move],
    stages: Mapping[str, Stage],
    columns: Mapping[str, Mapping[str, Any]],
    *,
    now: datetime,
    exit: Exit | None,
) -> list[Interval]:
    """:func:`kawa.flow.intervals` with each visit next to its column."""
    return [
        Interval(visit, columns[visit.stage_id])
        for visit in _flow.intervals(item, moves, stages, now=now, exit=exit)
    ]


def card_intervals(
    card: Mapping[str, Any],
    movements: Iterable[Mapping[str, Any]],
    columns: Mapping[str, Mapping[str, Any]],
    now: str | datetime | None = None,
) -> list[Interval]:
    """One card's per-column intervals, from rows.

    ``columns`` maps ``column_id`` to a column row (``name``, ``kind``, ``segment``,
    ``position``). ``now`` is the instant an unfinished interval is measured against; pass it
    explicitly for reproducible analysis.
    """
    return visits_of(
        to_item(card),
        to_moves(card, movements),
        to_stages(columns),
        columns,
        now=reference_instant(now),
        exit=to_exit(card),
    )


def touch_wait(
    card: Mapping[str, Any],
    intervals: Sequence[Interval],
    include_envelope: bool = False,
) -> TouchWait:
    """Split a card's intervals into touch, wait and envelope time.

    ``include_envelope`` mirrors ``boards.count_envelope_in_metrics``: when the board counts
    sealed-envelope time, that time behaves as queue time (nobody is working the item) and
    therefore enters the flow-efficiency denominator. Either way it is reported apart.

    Intervals of another card are ignored; the ``card`` is never trusted for durations, which
    come only from the movement history.
    """
    own = [i for i in intervals if i.card_id == str(card.get("id"))]
    whole = _flow.touch_wait(i.kawa for i in own)
    sealed = [i.kawa for i in own if i.kind == ENVELOPE]
    wait = whole.wait
    if sealed:
        wait = _flow.touch_wait(i.kawa for i in own if i.kind != ENVELOPE).wait
    columns = {i.column_id: i for i in own}
    return TouchWait(
        touch_seconds=whole.touch,
        wait_seconds=wait,
        envelope_seconds=_flow.touch_wait(sealed).wait,
        include_envelope=include_envelope,
        by_column={
            column_id: {
                "column_id": column_id,
                "column_name": columns[column_id].column_name,
                "kind": columns[column_id].kind,
                "segment": columns[column_id].segment,
                "position": columns[column_id].position,
                "seconds": spent.seconds,
                "visits": spent.visits,
            }
            for column_id, spent in whole.by_stage.items()
        },
    )


def flow_start(card: Mapping[str, Any], include_envelope: bool = False) -> str | None:
    """When the customer's clock starts for this card.

    With the envelope counted, that is ``created_at`` — the moment demand was
    captured, sealed or not. Without it, the clock starts when the envelope was
    opened (``opened_at``), falling back to ``created_at`` for cards that never
    passed through an envelope column.
    """
    created = card.get("created_at")
    if include_envelope:
        return created or card.get("opened_at")
    return card.get("opened_at") or created


def lead_times(card: Mapping[str, Any], include_envelope: bool = False) -> LeadTimes:
    """Customer / discovery / system lead time in seconds (SPEC §7.1).

    * **customer** — ``delivered_at − start`` where *start* honours the envelope
      toggle (see :func:`flow_start`).
    * **discovery** — ``committed_at − start``: the time demand spends being
      shaped before the team commits. The unconditional
      ``committed_at − created_at`` form is kept as ``discovery_full`` so the raw
      SPEC formula is never lost when a board excludes envelope time.
    * **system** — ``delivered_at − committed_at``: cycle time, the part of the
      flow the delivery team actually controls.
    """
    item = to_item(card, include_envelope)
    lead = _flow.lead_times(item, to_exit(card))
    full = lead
    if item.started_at != item.created_at:
        full = _flow.lead_times(replace(item, started_at=None))
    return LeadTimes(
        customer=lead.customer,
        discovery=lead.discovery,
        system=lead.system,
        discovery_full=full.discovery,
        start_at=flow_start(card, include_envelope),
        committed_at=card.get("committed_at"),
        delivered_at=card.get("delivered_at"),
    )


def column_at(intervals: Sequence[Interval], moment: datetime) -> Interval | None:
    """Which interval covers ``moment`` (the card's column at that instant)."""
    found: Interval | None = None
    for interval in intervals:
        visit = interval.kawa
        if visit.entered_at > moment:
            continue
        if visit.exited_at is None or visit.exited_at > moment or visit.is_terminal:
            found = interval
    return found


def overlap_seconds(
    a_start: datetime | None,
    a_end: datetime | None,
    b_start: datetime | None,
    b_end: datetime | None,
) -> float:
    """Seconds shared by two half-open intervals; 0 when they do not overlap."""
    if a_start is None or a_end is None:
        return 0.0
    lo = a_start if b_start is None else max(a_start, b_start)
    hi = a_end if b_end is None else min(a_end, b_end)
    return max(0.0, (hi - lo).total_seconds())


def first_reach_times(
    flows: Iterable[CardFlow], ordered_column_ids: Sequence[str]
) -> list[list[datetime]]:
    """For each column index, the sorted instants cards first reached it *or beyond* (the
    primitive behind the cumulative flow diagram, :func:`kawa.flow.first_reach_times`)."""
    return _flow.first_reach_times(
        ([interval.kawa for interval in flow.intervals] for flow in flows), ordered_column_ids
    )


def reached_by(reach: Sequence[datetime], moment: datetime) -> int:
    """How many cards had reached a column (or beyond) by ``moment``."""
    return bisect_right(reach, moment)
