"""The audit ledger of the change trail (NGK-137, DVO-16, plano DevOps §6, 11/12/2026).

Paulo's answers (11/12/2026, decisions IF13 to IF17):

- **An append-only ledger** (``audit_entries``): every fact of the trail is written when it
  happens, in the same transaction as the fact: a DevOps event received, a card move (the
  acceptance among them), a deploy, an incident and each decision on its recent changes.
  The history from before ng_0018 entered once, in the migration, as the starting point.
- **A hash chain per product:** an entry is *sealed* a few seconds later by the background
  round (or right before a check): it gets the next ``seq`` of its product, the previous
  hash, and ``hash = SHA-256(previous hash + "\\n" + the entry's canonical JSON)``. Editing,
  removing or reordering a sealed entry shows on the next check. Sealing apart from the
  writes keeps the event intake and the moves free of a lock on the chain's head.
- **The check** recomputes the chain. A break is shown where it is, goes into the chain as
  a fact of its own (``chain_broken``) and warns master and administrators in the bell.
  Nothing is fixed by itself.
- **Who reads:** master, administrators and the people marked as auditors
  (``users.is_auditor``), behind the ``devops_audit_trail`` flag (Enterprise).

The capture is a ``Session`` ``after_flush`` hook, so every writer of the facts (screens,
API, MCP, events, rules) is covered without each one remembering it; the bulk move of the
board, a Core insert, calls :func:`capture_movements` itself. Simulator boards and
``simulation`` moves are not facts of the trail. The capture never fails the write: a
problem is logged and the write goes on.
"""

from __future__ import annotations

import asyncio
import hashlib
import json
import logging
from collections.abc import Iterable, Mapping
from typing import Any

from sqlalchemy import event, func, insert, select, text, update
from sqlalchemy.engine import Connection
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker
from sqlalchemy.orm import Session, attributes

from .. import heartbeat
from ..db import new_id, utcnow
from ..models import (
    PRODUCT_STANDALONE,
    AuditEntry,
    AuditHead,
    Board,
    BoardColumn,
    Card,
    CardMovement,
    Deployment,
    DevopsEvent,
    Incident,
    IncidentChange,
    Notification,
    User,
)
from ..texts import N_

log = logging.getLogger("nagare.devops.audit")

FLAG = "devops_audit_trail"
KIND_BROKEN = "audit_chain_broken"
#: the hash before the first entry of a chain
GENESIS = "0" * 64
#: the version of the canonical form below; a new one would be a new chain
VERSION = 1
ALGORITHM = (
    "hash = SHA-256(prev_hash + '\\n' + JSON of {v, seq, product_id, kind, ref_id, "
    "occurred_at, recorded_at, card_ids, actor, content}, keys sorted, no spaces, UTF-8); "
    "prev_hash of the first entry = 64 zeros"
)
ENTRY_KINDS = (
    "start",
    "event",
    "move",
    "deployment",
    "incident",
    "incident_change",
    "chain_broken",
    # NGK-144: a correction of a card's real dates (its sealed moves are never rewritten)
    "timeline",
)
_BATCH = 500
_MANAGERS = ("master", "administrator")


# ---------------------------------------------------------------------------
# the hash
# ---------------------------------------------------------------------------


def canonical(entry: Mapping[str, Any], seq: int) -> str:
    """The entry as the chain sees it: what the hash covers, in one fixed form."""
    body = {
        "v": VERSION,
        "seq": seq,
        "product_id": entry["product_id"],
        "kind": entry["kind"],
        "ref_id": entry.get("ref_id"),
        "occurred_at": entry["occurred_at"],
        "recorded_at": entry["recorded_at"],
        "card_ids": list(entry.get("card_ids") or []),
        "actor": entry.get("actor"),
        "content": entry.get("content") or {},
    }
    return json.dumps(body, sort_keys=True, ensure_ascii=False, separators=(",", ":"))


def entry_hash(prev_hash: str, entry: Mapping[str, Any], seq: int) -> str:
    data = (prev_hash + "\n" + canonical(entry, seq)).encode("utf-8")
    return hashlib.sha256(data).hexdigest()


def can_audit(user: Mapping[str, Any]) -> bool:
    """Master and administrators always; anyone else marked as an auditor (Paulo, 11/12)."""
    return user.get("role") in _MANAGERS or bool(user.get("is_auditor"))


# ---------------------------------------------------------------------------
# what each fact says (one batch of rows of one table at a time)
# ---------------------------------------------------------------------------


def _ids(values: Iterable[Any]) -> list[str]:
    return sorted({str(v) for v in values if v})


def _people(conn: Connection, ids: Iterable[Any]) -> dict[str, dict[str, Any]]:
    wanted = _ids(ids)
    if not wanted:
        return {}
    rows = conn.execute(select(User.id, User.name, User.email).where(User.id.in_(wanted))).all()
    return {str(r.id): {"id": str(r.id), "name": r.name, "email": r.email} for r in rows}


def _who(person: Mapping[str, Any] | None) -> str | None:
    if not person:
        return None
    return f"{person['name']} <{person['email']}>"[:320]


def _cards(conn: Connection, ids: Iterable[Any]) -> dict[str, dict[str, Any]]:
    wanted = _ids(ids)
    out: dict[str, dict[str, Any]] = {}
    for start in range(0, len(wanted), _BATCH):
        rows = conn.execute(
            select(Card.id, Card.key, Card.title, Card.board_id).where(
                Card.id.in_(wanted[start : start + _BATCH])
            )
        ).all()
        for r in rows:
            out[str(r.id)] = {
                "id": str(r.id),
                "key": r.key,
                "title": r.title,
                "board_id": str(r.board_id) if r.board_id else None,
            }
    return out


def _cards_by_key(conn: Connection, product: str, keys: Iterable[Any]) -> dict[str, str]:
    wanted = sorted({str(k) for k in keys if k})
    if not wanted:
        return {}
    rows = conn.execute(
        select(Card.id, Card.key).where(Card.product_id == product, Card.key.in_(wanted))
    ).all()
    return {r.key: str(r.id) for r in rows}


def _card_ref(card: Mapping[str, Any] | None) -> dict[str, Any] | None:
    if not card:
        return None
    return {"id": card["id"], "key": card["key"], "title": card["title"]}


def _entry(
    product: str,
    kind: str,
    ref_id: str | None,
    occurred_at: Any,
    card_ids: list[str],
    actor: str | None,
    content: dict[str, Any],
    recorded_at: str,
) -> dict[str, Any]:
    return {
        "id": new_id(),
        "product_id": product or PRODUCT_STANDALONE,
        "seq": None,
        "kind": kind,
        "ref_id": ref_id,
        "occurred_at": occurred_at or recorded_at,
        "recorded_at": recorded_at,
        "card_ids": card_ids,
        "actor": actor,
        "content": content,
        "prev_hash": None,
        "hash": None,
    }


def movement_entries(
    conn: Connection, moves: list[Mapping[str, Any]], now: str
) -> list[dict[str, Any]]:
    """A card move: from where to where, by whom, and whether it was the acceptance (the
    board's ready column, or the delivery point when it has none) or the delivery."""
    moves = [m for m in moves if m.get("source") != "simulation"]
    if not moves:
        return []
    boards = {
        str(r.id): r
        for r in conn.execute(
            select(Board.id, Board.name, Board.product_id, Board.kind, Board.ready_column_id).where(
                Board.id.in_(_ids(m.get("board_id") for m in moves))
            )
        ).all()
    }
    column_ids = _ids(
        [m.get("from_column_id") for m in moves] + [m.get("to_column_id") for m in moves]
    )
    columns = {
        str(r.id): r
        for r in conn.execute(
            select(BoardColumn.id, BoardColumn.name, BoardColumn.is_delivery_point).where(
                BoardColumn.id.in_(column_ids or ["-"])
            )
        ).all()
    }
    cards = _cards(conn, (m.get("card_id") for m in moves))
    people = _people(conn, (m.get("moved_by") for m in moves))
    out: list[dict[str, Any]] = []
    for m in moves:
        board = boards.get(str(m.get("board_id")))
        if board is None or board.kind != "operational":
            continue
        to = columns.get(str(m.get("to_column_id")))
        frm = columns.get(str(m.get("from_column_id"))) if m.get("from_column_id") else None
        delivered = bool(to and to.is_delivery_point)
        ready = board.ready_column_id
        accepted = (str(m.get("to_column_id")) == str(ready)) if ready else delivered
        person = people.get(str(m.get("moved_by")))
        card = cards.get(str(m.get("card_id")))
        rework = (
            {"category": m.get("rework_category"), "reason": m.get("rework_reason")}
            if m.get("rework_category")
            else None
        )
        out.append(
            _entry(
                str(board.product_id),
                "move",
                str(m.get("id")),
                m.get("moved_at"),
                [str(m.get("card_id"))],
                _who(person),
                {
                    "card": _card_ref(card),
                    "board": {"id": str(board.id), "name": board.name},
                    "from": {"id": str(frm.id), "name": frm.name} if frm else None,
                    "to": {
                        "id": str(m.get("to_column_id")),
                        "name": to.name if to else None,
                        "delivery_point": delivered,
                    },
                    "accepted": accepted,
                    "delivered": delivered,
                    "backward": bool(m.get("is_backward")),
                    "rework": rework,
                    "source": m.get("source"),
                    "event_id": m.get("event_id"),
                    "by": person,
                },
                now,
            )
        )
    return out


def event_entries(
    conn: Connection, events: list[Mapping[str, Any]], now: str
) -> list[dict[str, Any]]:
    """A DevOps event as it was received: commits, reviews and approvals, pipelines,
    deploys, incidents... (the summary kept for good, not the raw payload)."""
    out: list[dict[str, Any]] = []
    by_product: dict[str, list[Mapping[str, Any]]] = {}
    for e in events:
        by_product.setdefault(str(e.get("product_id") or PRODUCT_STANDALONE), []).append(e)
    for product, items in by_product.items():
        keys = _cards_by_key(conn, product, (k for e in items for k in e.get("card_keys") or []))
        for e in items:
            summary = dict(e.get("summary") or {})
            card_ids = sorted({keys[k] for k in e.get("card_keys") or [] if k in keys})
            out.append(
                _entry(
                    product,
                    "event",
                    str(e.get("id")),
                    e.get("time"),
                    card_ids,
                    (str(summary.get("actor"))[:320] if summary.get("actor") else None),
                    {
                        "source": e.get("source"),
                        "event_id": e.get("event_id"),
                        "type": e.get("type"),
                        "kind": e.get("kind"),
                        "subject": e.get("subject"),
                        "time": e.get("time"),
                        "result": e.get("result"),
                        "card_keys": list(e.get("card_keys") or []),
                        "link_key": e.get("link_key"),
                        "summary": summary,
                    },
                    now,
                )
            )
    return out


def deployment_entries(
    conn: Connection, deployments: list[Mapping[str, Any]], now: str, *, update: bool = False
) -> list[dict[str, Any]]:
    """A deploy: where, which version and commit, by whom, the result, the cards."""
    cards = _cards(conn, (c for d in deployments for c in d.get("card_ids") or []))
    out: list[dict[str, Any]] = []
    for d in deployments:
        ids = [str(c) for c in d.get("card_ids") or []]
        out.append(
            _entry(
                str(d.get("product_id") or PRODUCT_STANDALONE),
                "deployment",
                str(d.get("id")),
                d.get("deployed_at"),
                ids,
                (str(d.get("actor"))[:320] if d.get("actor") else None),
                {
                    "environment": d.get("environment_key"),
                    "service": d.get("service"),
                    "version": d.get("version"),
                    "commit": d.get("commit"),
                    "result": d.get("result"),
                    "deployed_at": d.get("deployed_at"),
                    "actor": d.get("actor"),
                    "url": d.get("url"),
                    "cards": [_card_ref(cards.get(i)) or {"id": i} for i in ids],
                    "update": update or None,
                },
                now,
            )
        )
    return out


def incident_entries(
    conn: Connection, incidents: list[Mapping[str, Any]], now: str
) -> list[dict[str, Any]]:
    """An incident when detected and when it changes state (resolved, reopened)."""
    cards = _cards(conn, (i.get("card_id") for i in incidents))
    out: list[dict[str, Any]] = []
    for i in incidents:
        resolved = i.get("state") == "resolved"
        card = cards.get(str(i.get("card_id"))) if i.get("card_id") else None
        out.append(
            _entry(
                str(i.get("product_id") or PRODUCT_STANDALONE),
                "incident",
                str(i.get("id")),
                (i.get("resolved_at") if resolved else i.get("detected_at")),
                [card["id"]] if card else [],
                None,
                {
                    "source": i.get("source"),
                    "external_id": i.get("external_id"),
                    "title": i.get("title"),
                    "url": i.get("url"),
                    "severity": i.get("severity"),
                    "environment": i.get("environment_key"),
                    "service": i.get("service"),
                    "state": i.get("state"),
                    "detected_at": i.get("detected_at"),
                    "resolved_at": i.get("resolved_at"),
                    "deployment_id": i.get("deployment_id"),
                    "card": _card_ref(card),
                    "skipped": i.get("skipped"),
                },
                now,
            )
        )
    return out


def change_entries(
    conn: Connection, changes: list[Mapping[str, Any]], now: str
) -> list[dict[str, Any]]:
    """A card the incident's deploy carried (a recent change) and each decision on it."""
    if not changes:
        return []
    incidents = {
        str(r.id): r
        for r in conn.execute(
            select(Incident.id, Incident.product_id, Incident.title, Incident.deployment_id).where(
                Incident.id.in_(_ids(c.get("incident_id") for c in changes))
            )
        ).all()
    }
    cards = _cards(conn, (c.get("card_id") for c in changes))
    people = _people(conn, (c.get("decided_by") for c in changes))
    out: list[dict[str, Any]] = []
    for c in changes:
        incident = incidents.get(str(c.get("incident_id")))
        if incident is None:
            continue
        person = people.get(str(c.get("decided_by")))
        out.append(
            _entry(
                str(incident.product_id),
                "incident_change",
                f"{c.get('incident_id')}:{c.get('card_id')}"[:80],
                c.get("decided_at") or now,
                [str(c.get("card_id"))],
                _who(person),
                {
                    "incident_id": str(incident.id),
                    "incident_title": incident.title,
                    "deployment_id": incident.deployment_id,
                    "card": _card_ref(cards.get(str(c.get("card_id")))),
                    "origin": c.get("origin"),
                    "state": c.get("state"),
                    "decided_at": c.get("decided_at"),
                    "decided_by": person,
                },
                now,
            )
        )
    return out


def write(conn: Connection, entries: list[dict[str, Any]]) -> int:
    """Append pending entries (sealed later)."""
    for entry in entries:
        # the content is kept as JSON reads it back, so the hash is the same after a reload
        entry["content"] = json.loads(json.dumps(entry["content"], default=str))
    for start in range(0, len(entries), _BATCH):
        conn.execute(insert(AuditEntry.__table__), entries[start : start + _BATCH])
    return len(entries)


def capture_movements(conn: Connection, moves: list[Mapping[str, Any]]) -> int:
    """For the writers that insert moves without the ORM (the board's bulk move)."""
    try:
        return write(conn, movement_entries(conn, list(moves), utcnow()))
    except Exception:  # pragma: no cover - the trail never fails the move
        log.exception("audit.capture_failed")
        return 0


# ---------------------------------------------------------------------------
# the capture: every flush that writes a fact of the trail
# ---------------------------------------------------------------------------


def _row(obj: Any) -> dict[str, Any]:
    return {c.key: getattr(obj, c.key) for c in attributes.instance_state(obj).mapper.column_attrs}


def _changed(obj: Any, *names: str) -> bool:
    state = attributes.instance_state(obj)
    return any(state.attrs[name].history.has_changes() for name in names)


@event.listens_for(Session, "after_flush")
def _after_flush(session: Session, flush_context: Any) -> None:
    if session.info.get("audit_off"):
        return
    moves: list[dict[str, Any]] = []
    events: list[dict[str, Any]] = []
    deploys: list[dict[str, Any]] = []
    deploy_updates: list[dict[str, Any]] = []
    incidents: list[dict[str, Any]] = []
    changes: list[dict[str, Any]] = []
    for obj in session.new:
        if isinstance(obj, CardMovement):
            moves.append(_row(obj))
        elif isinstance(obj, DevopsEvent):
            events.append(_row(obj))
        elif isinstance(obj, Deployment):
            deploys.append(_row(obj))
        elif isinstance(obj, Incident):
            incidents.append(_row(obj))
        elif isinstance(obj, IncidentChange):
            changes.append(_row(obj))
    for obj in session.dirty:
        if isinstance(obj, Incident) and _changed(obj, "state", "card_id"):
            incidents.append(_row(obj))
        elif isinstance(obj, IncidentChange) and _changed(obj, "state"):
            changes.append(_row(obj))
        elif isinstance(obj, Deployment) and _changed(obj, "card_ids", "result"):
            deploy_updates.append(_row(obj))
    if not (moves or events or deploys or deploy_updates or incidents or changes):
        return
    try:
        conn = session.connection()
        now = utcnow()
        entries = (
            event_entries(conn, events, now)
            + deployment_entries(conn, deploys, now)
            + deployment_entries(conn, deploy_updates, now, update=True)
            + movement_entries(conn, moves, now)
            + incident_entries(conn, incidents, now)
            + change_entries(conn, changes, now)
        )
        write(conn, entries)
    except Exception:  # pragma: no cover - the trail never fails the write
        log.exception("audit.capture_failed")


# ---------------------------------------------------------------------------
# the starting point (ng_0018): the history before the ledger, once
# ---------------------------------------------------------------------------


#: the columns the starting point reads from each table: only these, so a column added to
#: a model later does not break ng_0018 on a fresh database
_BACKFILL_COLUMNS = {
    "devops_events": (
        "id",
        "product_id",
        "source",
        "event_id",
        "type",
        "kind",
        "subject",
        "time",
        "result",
        "card_keys",
        "summary",
        "link_key",
    ),
    "deployments": (
        "id",
        "product_id",
        "environment_key",
        "service",
        "version",
        "commit",
        "result",
        "deployed_at",
        "actor",
        "url",
        "card_ids",
    ),
    "card_movements": (
        "id",
        "card_id",
        "board_id",
        "from_column_id",
        "to_column_id",
        "moved_at",
        "moved_by",
        "is_backward",
        "source",
        "rework_category",
        "rework_reason",
        "event_id",
    ),
    "incidents": (
        "id",
        "product_id",
        "source",
        "external_id",
        "title",
        "url",
        "severity",
        "environment_key",
        "service",
        "state",
        "detected_at",
        "resolved_at",
        "deployment_id",
        "card_id",
        "skipped",
    ),
    "incident_changes": ("incident_id", "card_id", "origin", "state", "decided_at", "decided_by"),
}


def _all(conn: Connection, table: Any, order: Any) -> Iterable[list[dict[str, Any]]]:
    columns = [table.c[name] for name in _BACKFILL_COLUMNS[table.name]]
    offset = 0
    while True:
        rows = [
            dict(r._mapping)
            for r in conn.execute(select(*columns).order_by(order).limit(_BATCH).offset(offset))
        ]
        if not rows:
            return
        yield rows
        offset += len(rows)


def backfill(conn: Connection) -> dict[str, int]:
    """Write the history that already exists into the ledger and seal it, once.

    Each product's chain starts with a ``start`` entry saying how many facts came from
    before the ledger: those prove nothing about the time before ng_0018, only that they
    were not changed after it.
    """
    now = utcnow()
    counts: dict[str, int] = {}
    pending: list[dict[str, Any]] = []
    tables = (
        (DevopsEvent.__table__, DevopsEvent.__table__.c.time, event_entries),
        (Deployment.__table__, Deployment.__table__.c.deployed_at, deployment_entries),
        (CardMovement.__table__, CardMovement.__table__.c.moved_at, movement_entries),
        (Incident.__table__, Incident.__table__.c.detected_at, incident_entries),
    )
    for table, order, build in tables:
        for rows in _all(conn, table, order):
            pending.extend(build(conn, rows, now))
    decided = IncidentChange.__table__
    for rows in _all(conn, decided, decided.c.incident_id):
        pending.extend(change_entries(conn, rows, now))
    pending.sort(key=lambda e: (str(e["occurred_at"]), e["kind"], str(e["ref_id"])))
    products = sorted({e["product_id"] for e in pending})
    for product in products:
        counts[product] = sum(1 for e in pending if e["product_id"] == product)
    start = [
        _entry(
            product,
            "start",
            None,
            now,
            [],
            None,
            {
                "note": "History recorded before the audit ledger existed (ng_0018).",
                "facts_before": counts[product],
            },
            now,
        )
        for product in products
    ]
    # sealed first, then the history in time order (``_seal_product(order_by_time)``)
    write(conn, start)
    write(conn, pending)
    for product in products:
        _seal_product(conn, product, order_by_time=True)
    return counts


# ---------------------------------------------------------------------------
# sealing and checking
# ---------------------------------------------------------------------------


def _lock(conn: Connection, product: str) -> None:
    if conn.dialect.name == "postgresql":
        conn.execute(
            text("SELECT pg_advisory_xact_lock(hashtextextended(:key, 0))"),
            {"key": f"audit:{product}"},
        )


def _head(conn: Connection, product: str) -> dict[str, Any]:
    row = conn.execute(select(AuditHead.__table__).where(AuditHead.product_id == product)).first()
    if row is None:
        conn.execute(insert(AuditHead.__table__).values(product_id=product, seq=0, hash=GENESIS))
        return {"product_id": product, "seq": 0, "hash": GENESIS}
    return dict(row._mapping)


def _seal_product(conn: Connection, product: str, *, order_by_time: bool = False) -> int:
    _lock(conn, product)
    head = _head(conn, product)
    seq, prev = int(head["seq"]), str(head["hash"])
    t = AuditEntry.__table__
    order = (
        (t.c.kind != "start", t.c.occurred_at, t.c.id)
        if order_by_time
        else (t.c.recorded_at, t.c.id)
    )
    sealed = 0
    while True:
        rows = conn.execute(
            select(t)
            .where(t.c.product_id == product, t.c.seq.is_(None))
            .order_by(*order)
            .limit(_BATCH)
        ).all()
        if not rows:
            break
        for r in rows:
            entry = dict(r._mapping)
            seq += 1
            digest = entry_hash(prev, entry, seq)
            conn.execute(
                update(t).where(t.c.id == entry["id"]).values(seq=seq, prev_hash=prev, hash=digest)
            )
            prev = digest
            sealed += 1
    if sealed:
        conn.execute(
            update(AuditHead.__table__)
            .where(AuditHead.product_id == product)
            .values(seq=seq, hash=prev)
        )
    return sealed


def seal(conn: Connection, product: str | None = None) -> int:
    """Seal the pending entries into their products' chains (all products by default)."""
    t = AuditEntry.__table__
    if product:
        products = [product]
    else:
        products = [
            str(p)
            for p in conn.execute(
                select(t.c.product_id).where(t.c.seq.is_(None)).distinct()
            ).scalars()
        ]
    return sum(_seal_product(conn, p) for p in products)


def verify(conn: Connection, product: str) -> dict[str, Any]:
    """Recompute the product's chain from its first entry.

    Every problem found is listed (up to 20): a hash that does not match the content
    (edited), a ``prev_hash`` that is not the previous entry's hash (reordered or an entry
    taken out and the chain re-linked by hand) and a gap in ``seq`` (removed).
    """
    t = AuditEntry.__table__
    head = conn.execute(select(AuditHead.__table__).where(AuditHead.product_id == product)).first()
    expected_seq, prev = 0, GENESIS
    problems: list[dict[str, Any]] = []
    entries = 0
    offset = 0
    while True:
        rows = conn.execute(
            select(t)
            .where(t.c.product_id == product, t.c.seq.is_not(None))
            .order_by(t.c.seq)
            .limit(_BATCH)
            .offset(offset)
        ).all()
        if not rows:
            break
        offset += len(rows)
        for r in rows:
            entry = dict(r._mapping)
            entries += 1
            seq = int(entry["seq"])
            if seq != expected_seq + 1:
                problems.append({"seq": expected_seq + 1, "reason": "missing", "found_seq": seq})
            if entry["prev_hash"] != prev:
                problems.append(
                    {
                        "seq": seq,
                        "reason": "relinked",
                        "expected": prev,
                        "found": entry["prev_hash"],
                    }
                )
            digest = entry_hash(str(entry["prev_hash"]), entry, seq)
            if digest != entry["hash"]:
                problems.append(
                    {"seq": seq, "reason": "edited", "expected": digest, "found": entry["hash"]}
                )
            expected_seq, prev = seq, str(entry["hash"])
    if head is not None and (int(head.seq) != expected_seq or str(head.hash) != prev):
        problems.append(
            {
                "seq": int(head.seq),
                "reason": "head",
                "expected": prev,
                "found": str(head.hash),
                "found_seq": expected_seq,
            }
        )
    pending = conn.execute(
        select(func.count()).select_from(t).where(t.c.product_id == product, t.c.seq.is_(None))
    ).scalar_one()
    return {
        "product_id": product,
        "ok": not problems,
        "entries": entries,
        "pending": int(pending),
        "last_seq": expected_seq,
        "last_hash": prev,
        "problems": problems[:20],
        "algorithm": ALGORITHM,
    }


def _known_breaks(conn: Connection, product: str) -> set[tuple[Any, ...]]:
    t = AuditEntry.__table__
    rows = conn.execute(
        select(t.c.content).where(t.c.product_id == product, t.c.kind == "chain_broken")
    ).scalars()
    out: set[tuple[Any, ...]] = set()
    for content in rows:
        for p in (content or {}).get("problems") or []:
            out.add((p.get("seq"), p.get("reason"), p.get("found")))
    return out


def check(conn: Connection, product: str) -> tuple[dict[str, Any], list[dict[str, Any]]]:
    """Seal, verify, and write a ``chain_broken`` fact for any break not told before.

    Returns the result and the new problems (for the bell)."""
    seal(conn, product)
    result = verify(conn, product)
    known = _known_breaks(conn, product)
    new = [
        p
        for p in result["problems"]
        if (p.get("seq"), p.get("reason"), p.get("found")) not in known
    ]
    now = utcnow()
    if new:
        write(
            conn,
            [
                _entry(
                    product,
                    "chain_broken",
                    None,
                    now,
                    [],
                    None,
                    {"problems": new, "checked_last_seq": result["last_seq"]},
                    now,
                )
            ],
        )
        seal(conn, product)
    first = result["problems"][0]["seq"] if result["problems"] else None
    conn.execute(
        update(AuditHead.__table__)
        .where(AuditHead.product_id == product)
        .values(checked_at=now, check_ok=result["ok"], broken_seq=first)
    )
    result["checked_at"] = now
    return result, new


def status(conn: Connection, product: str) -> dict[str, Any]:
    t = AuditEntry.__table__
    head = conn.execute(select(AuditHead.__table__).where(AuditHead.product_id == product)).first()
    pending = conn.execute(
        select(func.count()).select_from(t).where(t.c.product_id == product, t.c.seq.is_(None))
    ).scalar_one()
    return {
        "product_id": product,
        "entries": int(head.seq) if head else 0,
        "pending": int(pending),
        "last_hash": str(head.hash) if head else GENESIS,
        "checked_at": head.checked_at if head else None,
        "check_ok": head.check_ok if head else None,
        "broken_seq": head.broken_seq if head else None,
        "algorithm": ALGORITHM,
    }


# ---------------------------------------------------------------------------
# reading the ledger
# ---------------------------------------------------------------------------


def _out(entry: Mapping[str, Any]) -> dict[str, Any]:
    return {
        "seq": entry["seq"],
        "kind": entry["kind"],
        "ref_id": entry["ref_id"],
        "occurred_at": entry["occurred_at"],
        "recorded_at": entry["recorded_at"],
        "card_ids": list(entry["card_ids"] or []),
        "actor": entry["actor"],
        "content": entry["content"] or {},
        "prev_hash": entry["prev_hash"],
        "hash": entry["hash"],
        "product_id": entry["product_id"],
    }


def entries(
    conn: Connection,
    product: str,
    *,
    frm: str | None = None,
    to: str | None = None,
    card_ids: list[str] | None = None,
    after_seq: int = 0,
    limit: int = 500,
) -> list[dict[str, Any]]:
    """Sealed entries in chain order, filtered by when the fact happened or by card."""
    t = AuditEntry.__table__
    q = select(t).where(t.c.product_id == product, t.c.seq.is_not(None), t.c.seq > after_seq)
    if frm:
        q = q.where(t.c.occurred_at >= frm)
    if to:
        q = q.where(t.c.occurred_at <= to)
    q = q.order_by(t.c.seq)
    if card_ids is None:
        q = q.limit(limit)
    rows = [dict(r._mapping) for r in conn.execute(q)]
    if card_ids is not None:
        wanted = set(card_ids)
        rows = [r for r in rows if wanted & {str(c) for c in r["card_ids"] or []}]
    return [_out(r) for r in rows[:limit]]


#: the steps of the trail, in the order of a change's life
STEPS = (
    "commit",
    "approval",
    "merge",
    "pipeline",
    "deploy",
    "acceptance",
    "delivery",
    "rework",
    "release",
    "incident",
)


def steps_of(entry: Mapping[str, Any]) -> list[str]:
    """The steps of the change trail an entry shows: a merge that carries its commits shows
    the commits too (a team that only sends merges still has the authorship in the trail)."""
    step = step_of(entry)
    if step is None:
        return []
    summary = (entry.get("content") or {}).get("summary") or {}
    if step == "merge" and summary.get("commits"):
        return ["commit", "merge"]
    return [step]


def step_time(step: str, entry: Mapping[str, Any]) -> str:
    """When the step happened: the commits at the first commit's time, when known."""
    if step == "commit":
        summary = (entry.get("content") or {}).get("summary") or {}
        times = sorted(str(c["time"]) for c in summary.get("commits") or [] if c.get("time"))
        if times:
            return times[0]
    return str(entry["occurred_at"])


def step_of(entry: Mapping[str, Any]) -> str | None:
    """Which step of the change trail an entry is (None: it stays in the ledger only)."""
    kind = entry["kind"]
    content = entry.get("content") or {}
    if kind == "deployment":
        return "deploy"
    if kind in ("incident", "incident_change"):
        return "incident"
    if kind == "move":
        if content.get("rework") or content.get("backward"):
            return "rework"
        if content.get("accepted"):
            return "acceptance"
        if content.get("delivered"):
            return "delivery"
        return None
    if kind != "event":
        return None
    ev_kind = content.get("kind")
    summary = content.get("summary") or {}
    base = str(content.get("type") or "")
    if ev_kind == "approval":
        return "approval"
    if ev_kind == "change":
        if ".merged" in base:
            return "merge"
        if summary.get("review_state"):
            return "approval"
        if summary.get("commits"):
            return "commit"
        return None
    if ev_kind == "branch" and summary.get("commits"):
        return "commit"
    if ev_kind == "pipeline" and ".finished" in base:
        return "pipeline"
    if ev_kind == "feature":
        return "release"
    return None


def trail(
    conn: Connection,
    product: str,
    *,
    frm: str,
    to: str,
    board_id: str | None = None,
    deployment_id: str | None = None,
) -> dict[str, Any]:
    """The change trail: the cards of the period (or of one deploy) and every step of each
    one, from the commits to the incidents, as the ledger has them."""
    t = AuditEntry.__table__
    if deployment_id:
        row = conn.execute(
            select(t.c.card_ids)
            .where(t.c.product_id == product, t.c.kind == "deployment", t.c.ref_id == deployment_id)
            .order_by(t.c.seq.desc())
        ).first()
        cards_wanted = {str(c) for c in (row.card_ids if row else [])}
    else:
        in_period = conn.execute(
            select(t.c.card_ids).where(
                t.c.product_id == product,
                t.c.seq.is_not(None),
                t.c.occurred_at >= frm,
                t.c.occurred_at <= to,
                t.c.kind.in_(("event", "deployment", "move", "incident", "incident_change")),
            )
        ).scalars()
        cards_wanted = {str(c) for ids in in_period for c in ids or []}
    cards = _cards(conn, cards_wanted)
    if board_id:
        cards = {k: v for k, v in cards.items() if v["board_id"] == str(board_id)}
    history: list[dict[str, Any]] = []
    rows: list[dict[str, Any]] = []
    deploys: dict[str, dict[str, Any]] = {}
    if cards:
        history = entries(conn, product, card_ids=list(cards), limit=1_000_000)
        for e in history:
            for step in steps_of(e):
                for card_id in e["card_ids"]:
                    if card_id not in cards:
                        continue
                    rows.append(
                        {
                            "card": cards[card_id],
                            "step": step,
                            "when": step_time(step, e),
                            "entry": e,
                        }
                    )
            if e["kind"] == "deployment":
                deploys[str(e["ref_id"])] = e
    rows.sort(key=lambda r: (r["card"]["key"] or "", r["when"], r["entry"]["seq"]))
    in_window = [
        d
        for d in deploys.values()
        if (deployment_id and str(d["ref_id"]) == deployment_id)
        or (not deployment_id and frm <= str(d["occurred_at"]) <= to)
    ]
    in_window.sort(key=lambda d: str(d["occurred_at"]))
    return {
        "cards": list(cards.values()),
        "rows": rows,
        "deployments": in_window,
        "entries": history,
    }


# ---------------------------------------------------------------------------
# the bell and the background round
# ---------------------------------------------------------------------------


async def notify_break(s: AsyncSession, product: str, problems: list[dict[str, Any]]) -> int:
    """Master and administrators of the standalone Nagare hear of a new break."""
    if product != PRODUCT_STANDALONE or not problems:
        return 0
    from .. import texts

    people = await s.scalars(select(User).where(User.is_active.is_(True), User.role.in_(_MANAGERS)))
    sent = 0
    first = problems[0]
    for person in people:
        token = texts.set_locale(texts.effective_locale(person.locale, "local"))
        try:
            title = texts._("The audit chain is broken")
            body = texts._(
                "Entry {seq}: {reason}. Nothing was fixed; check the change trail.",
                seq=first.get("seq"),
                reason=texts._(_REASONS.get(str(first.get("reason")), str(first.get("reason")))),
            )
        finally:
            texts.current_locale.reset(token)
        s.add(
            Notification(
                user_id=person.id,
                product_id=PRODUCT_STANDALONE,
                kind=KIND_BROKEN,
                title=title[:300],
                body=body[:500],
                link="/reports/change_audit",
                created_at=utcnow(),
            )
        )
        sent += 1
    return sent


_REASONS = {
    "edited": N_("the content no longer matches its hash"),
    "relinked": N_("it does not follow the entry before it"),
    "missing": N_("an entry is missing"),
    "head": N_("the end of the chain does not match its last entry"),
}


async def check_product(s: AsyncSession, product: str) -> dict[str, Any]:
    """Seal and check one product's chain (button, report and round), telling a new break."""
    result, new = await s.run_sync(lambda ss: check(ss.connection(), product))
    if new:
        await notify_break(s, product, new)
    return result


async def audit_loop(
    sessions: async_sessionmaker[AsyncSession], seal_s: float, check_s: float
) -> None:
    """Background task: seal every ``seal_s`` seconds, check every chain every ``check_s``."""
    since_check = check_s  # check once soon after start
    while True:
        try:
            async with sessions() as s:
                sealed = await s.run_sync(lambda ss: seal(ss.connection()))
                await s.commit()
            if sealed:
                log.debug("audit.sealed n=%s", sealed)
            since_check += seal_s
            if since_check >= check_s:
                since_check = 0
                async with sessions() as s:
                    products = (await s.scalars(select(AuditHead.product_id))).all()
                for product in products:
                    async with sessions() as s:
                        result = await check_product(s, str(product))
                        await s.commit()
                    if not result["ok"]:
                        log.warning(
                            "audit.chain_broken product=%s first=%s",
                            product,
                            result["problems"][0] if result["problems"] else None,
                        )
            heartbeat.beat("audit_seal")
        except asyncio.CancelledError:
            raise
        except Exception as exc:  # pragma: no cover - one bad round must not kill the loop
            log.exception("audit.round_failed")
            heartbeat.fail("audit_seal", exc)
        await asyncio.sleep(seal_s)


__all__ = [
    "ALGORITHM",
    "FLAG",
    "STEPS",
    "audit_loop",
    "backfill",
    "can_audit",
    "capture_movements",
    "check_product",
    "entries",
    "entry_hash",
    "seal",
    "status",
    "step_of",
    "steps_of",
    "trail",
    "verify",
]
