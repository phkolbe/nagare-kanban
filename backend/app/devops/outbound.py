"""The Nagare's own events to the outside (plano DevOps §4.7, NGK-133).

A move, a block, an SLE breach becomes a CloudEvent (``dev.nagare.*``) written in the same
transaction as the change, once per product subscription that wants it (outbox, at least
once). :func:`outbound_loop` sends them: CloudEvents 1.0 signed with the subscription's
secret, or the message format of Slack, Microsoft Teams or Google Chat.

The Pampufa bridge is the product's ``pampufa`` subscription and keeps its own sender and
body (:mod:`app.pampufa`); this module never touches its rows.
"""

from __future__ import annotations

import asyncio
import hashlib
import hmac
import json
import logging
import time as _time
from datetime import timedelta
from typing import Any

import httpx
from sqlalchemy import delete, func, null, select, update
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from .. import heartbeat
from ..db import iso, new_id, parse_iso, utcnow
from ..deps import is_flag_effective
from ..integration import card_url
from ..models import (
    Board,
    BoardColumn,
    Card,
    CardDependency,
    DevopsEvent,
    OutboundSubscription,
    WebhookOutbox,
    as_dict,
)
from ..tenancy import current_product, set_current_product
from ..texts import _

__all__ = [
    "NAGARE_TYPES",
    "card_blocked",
    "card_moved",
    "card_unblocked",
    "card_updated",
    "deliver_outbound",
    "emit",
    "outbound_loop",
    "purge_raw",
    "render",
    "send_test",
    "sle_breached",
]

log = logging.getLogger("nagare.devops.outbound")

#: What the Nagare publishes (the plan's §4.7 list), in the order the screen shows them.
NAGARE_TYPES = (
    "dev.nagare.card.committed",
    "dev.nagare.card.moved",
    "dev.nagare.card.blocked",
    "dev.nagare.card.unblocked",
    "dev.nagare.card.reworked",
    "dev.nagare.card.accepted",
    "dev.nagare.card.delivered",
    # NCI-115: the class, the cost of delay, the due date or who waits for the card changed
    "dev.nagare.card.updated",
    "dev.nagare.wip.exceeded",
    "dev.nagare.sle.breached",
    # NGK-137 (DVO-19): the flow got worse (a process behaviour chart signal)
    "dev.nagare.flow.degraded",
)
#: Too frequent for a chat channel: only a subscription that names the type gets it, never
#: one that hears everything.
ASKED_ONLY = frozenset({"dev.nagare.card.updated"})
#: The card fields that make a ``dev.nagare.card.updated``.
TOLD_FIELDS = frozenset(
    {
        "title",
        "service_class",
        "due_date",
        "size",
        "cod_value",
        "cod_urgency",
        "cod_weekly",
        "archived",
    }
)
PING = "dev.nagare.ping"
FLAG = "devops_outbound"

_TIMEOUT = httpx.Timeout(10.0)
_MAX_BACKOFF = timedelta(hours=1)
#: An event nobody accepted for three days is dropped; the subscription says why.
_GIVE_UP_AFTER = timedelta(days=3)
#: Tests put an ``httpx.MockTransport`` here; ``None`` is the real network.
transport: httpx.AsyncBaseTransport | None = None


# ---------------------------------------------------------------------------
# writing (in the caller's transaction)
# ---------------------------------------------------------------------------


async def _flag_on(s: AsyncSession, product_id: str) -> bool:
    previous = current_product()
    set_current_product(product_id)
    try:
        return await is_flag_effective(s, FLAG)
    finally:
        set_current_product(previous)


def _wants(sub: OutboundSubscription, type_: str, scope: dict[str, Any]) -> bool:
    types = [str(t) for t in (sub.event_types or [])]
    if type_ not in types and (types or type_ in ASKED_ONLY):
        return False
    for key in ("board_id", "project_id", "service_class"):
        wanted = (sub.filters or {}).get(key)
        if wanted and scope.get(key) != wanted:
            return False
    return True


def envelope(
    product_id: str, type_: str, subject: str | None, data: dict[str, Any], at: str
) -> dict[str, Any]:
    """A structured CloudEvent 1.0 of the Nagare."""
    return {
        "specversion": "1.0",
        "id": new_id(),
        "source": f"/nagare/{product_id}",
        "type": type_,
        "subject": subject,
        "time": at,
        "datacontenttype": "application/json",
        "data": data,
    }


async def emit(
    s: AsyncSession,
    *,
    product_id: str,
    type_: str,
    subject: str | None,
    data: dict[str, Any],
    scope: dict[str, Any] | None = None,
    at: str | None = None,
) -> int:
    """Queue one event for every active subscription of the product that wants it.

    Nothing is written while ``devops_outbound`` is off for the product. ``scope``
    (``board_id``, ``project_id``, ``service_class``) is what the filters look at.
    Returns how many rows were queued.
    """
    subs = (
        await s.scalars(
            select(OutboundSubscription).where(
                OutboundSubscription.product_id == product_id,
                OutboundSubscription.is_active.is_(True),
                OutboundSubscription.format != "pampufa",
            )
        )
    ).all()
    wanted = [sub for sub in subs if _wants(sub, type_, scope or {})]
    if not wanted or not await _flag_on(s, product_id):
        return 0
    moment = at or utcnow()
    event = envelope(product_id, type_, subject, data, moment)
    for sub in wanted:
        s.add(
            WebhookOutbox(
                id=new_id(),
                event=type_,
                product_id=product_id,
                payload=event,
                created_at=moment,
                attempts=0,
                next_attempt_at=moment,
                subscription_id=sub.id,
            )
        )
    return len(wanted)


async def _card_data(
    s: AsyncSession, card: dict[str, Any], board: dict[str, Any]
) -> dict[str, Any]:
    """The card as the events show it, with what a queue elsewhere needs to rank it."""
    waiting = await s.scalar(
        select(func.count())
        .select_from(CardDependency)
        .where(CardDependency.target_card_id == card["id"], CardDependency.state == "open")
    )
    return {
        "id": card["id"],
        "key": card["key"],
        "title": card.get("title"),
        "service_class": card.get("service_class"),
        "project_id": card.get("project_id"),
        "url": card_url(card),
        "board": {
            "id": board["id"],
            "name": board.get("name"),
            "sle_days": board.get("sle_days"),
        },
        "size": card.get("size"),
        "due_date": card.get("due_date"),
        "committed_at": card.get("committed_at"),
        "archived": bool(card.get("archived")),
        "cod_value": card.get("cod_value"),
        "cod_urgency": card.get("cod_urgency"),
        "cod_weekly": card.get("cod_weekly"),
        #: how many cards wait for this one
        "waiting": waiting or 0,
    }


def _scope(card: dict[str, Any]) -> dict[str, Any]:
    return {
        "board_id": card.get("board_id"),
        "project_id": card.get("project_id"),
        "service_class": card.get("service_class"),
    }


def _actor(user: dict[str, Any] | None) -> dict[str, Any] | None:
    if not user or not user.get("id"):
        return None
    return {"id": user["id"], "name": user.get("name"), "role": user.get("role")}


def _col(column: dict[str, Any] | None) -> dict[str, Any] | None:
    if not column:
        return None
    return {
        "id": column["id"],
        "name": column.get("name"),
        "type": column.get("type"),
        "wip_max": column.get("wip_max"),
    }


async def card_updated(
    s: AsyncSession, card_id: str, actor: dict[str, Any] | None = None, at: str | None = None
) -> None:
    """Something a queue elsewhere ranks by changed, and the card did not move (NCI-115).

    Reads the card as the caller's transaction left it. A delivered card says nothing.
    """
    await s.flush()
    card = as_dict(await s.get(Card, card_id, populate_existing=True))
    if card is None or card["delivered_at"]:
        return
    board = as_dict(await s.get(Board, card["board_id"])) or {}
    column = as_dict(await s.get(BoardColumn, card["column_id"]))
    await emit(
        s,
        product_id=card["product_id"],
        type_="dev.nagare.card.updated",
        subject=card["key"],
        data={
            "card": await _card_data(s, card, board),
            "column": _col(column),
            "actor": _actor(actor),
            "summary": _("{key} changed", key=card["key"]),
        },
        scope=_scope(card),
        at=at,
    )


async def card_moved(
    s: AsyncSession,
    *,
    card: dict[str, Any],
    board: dict[str, Any],
    columns: list[dict[str, Any]] | dict[str, dict[str, Any]],
    origin: dict[str, Any],
    target: dict[str, Any],
    actor: dict[str, Any] | None,
    committed: bool,
    delivered: bool,
    rework: tuple[str | None, str | None] | None,
    breaches: list[dict[str, Any]],
    at: str,
) -> None:
    """The events of one move: ``moved`` always, plus what the move meant."""
    product_id = card.get("product_id") or board.get("product_id")
    if not product_id:
        return
    if committed:
        card = {**card, "committed_at": card.get("committed_at") or at}
    base = {
        "card": await _card_data(s, card, board),
        "from": _col(origin),
        "to": _col(target),
        "actor": _actor(actor),
    }
    scope = _scope(card)
    key = card["key"]
    to_name = target.get("name")

    async def one(type_: str, summary: str, **extra: Any) -> None:
        await emit(
            s,
            product_id=product_id,
            type_=type_,
            subject=key,
            data={**base, **extra, "summary": summary},
            scope=scope,
            at=at,
        )

    await one(
        "dev.nagare.card.moved",
        _("{key} moved to {column}", key=key, column=to_name),
    )
    if committed:
        await one("dev.nagare.card.committed", _("{key} was committed", key=key))
    if rework:
        category, reason = rework
        await one(
            "dev.nagare.card.reworked",
            _("{key} went back to {column} (rework)", key=key, column=to_name),
            rework={"category": category, "reason": reason},
        )
    ready = board.get("ready_column_id")
    if (ready and target["id"] == ready) or (not ready and delivered):
        await one("dev.nagare.card.accepted", _("{key} was accepted", key=key))
    if delivered:
        await one("dev.nagare.card.delivered", _("{key} was delivered", key=key))
    if breaches:
        await one(
            "dev.nagare.wip.exceeded",
            _("WIP limit exceeded when {key} moved to {column}", key=key, column=to_name),
            breaches=breaches,
        )


async def card_blocked(
    s: AsyncSession,
    card: dict[str, Any],
    board: dict[str, Any],
    actor: dict[str, Any] | None,
    reason: str | None,
) -> None:
    await emit(
        s,
        product_id=card["product_id"],
        type_="dev.nagare.card.blocked",
        subject=card["key"],
        data={
            "card": await _card_data(s, card, board),
            "actor": _actor(actor),
            "reason": reason,
            "summary": _("{key} is blocked: {reason}", key=card["key"], reason=reason or "-"),
        },
        scope=_scope(card),
    )


async def card_unblocked(
    s: AsyncSession,
    card: dict[str, Any],
    board: dict[str, Any],
    actor: dict[str, Any] | None,
) -> None:
    await emit(
        s,
        product_id=card["product_id"],
        type_="dev.nagare.card.unblocked",
        subject=card["key"],
        data={
            "card": await _card_data(s, card, board),
            "actor": _actor(actor),
            "summary": _("{key} is no longer blocked", key=card["key"]),
        },
        scope=_scope(card),
    )


async def sle_breached(
    s: AsyncSession, card: dict[str, Any], board: dict[str, Any], days: int, at: str
) -> None:
    await emit(
        s,
        product_id=card["product_id"],
        type_="dev.nagare.sle.breached",
        subject=card["key"],
        data={
            "card": await _card_data(s, card, board),
            "sle_days": days,
            "summary": _("{key} passed the board's SLE ({days} days)", key=card["key"], days=days),
        },
        scope=_scope(card),
        at=at,
    )


# ---------------------------------------------------------------------------
# formats and delivery
# ---------------------------------------------------------------------------


def _line(event: dict[str, Any]) -> tuple[str, str | None]:
    data = event.get("data") or {}
    text = str(data.get("summary") or event.get("type") or "")
    url = (data.get("card") or {}).get("url") or data.get("url")
    return text, url


def render(
    sub_format: str, secret: str | None, event: dict[str, Any], now: float | None = None
) -> tuple[bytes, dict[str, str]]:
    """The request body and headers of ``event`` in the subscription's format."""
    if sub_format == "cloudevents":
        body = json.dumps(event, ensure_ascii=False, separators=(",", ":")).encode()
        stamp = str(int(now if now is not None else _time.time()))
        headers = {
            "Content-Type": "application/cloudevents+json; charset=utf-8",
            "X-Nagare-Event": str(event.get("type")),
            "X-Nagare-Delivery": str(event.get("id")),
            "X-Nagare-Timestamp": stamp,
        }
        if secret:
            digest = hmac.new(secret.encode(), stamp.encode() + b"." + body, hashlib.sha256)
            headers["X-Nagare-Signature-256"] = "sha256=" + digest.hexdigest()
        return body, headers
    text, url = _line(event)
    if sub_format in ("slack", "google_chat"):
        # Both read ``<url|label>`` as a link in ``text``.
        message = f"{text} <{url}|{event.get('subject') or url}>" if url else text
        payload: dict[str, Any] = {"text": message}
    elif sub_format == "teams":
        blocks: list[dict[str, Any]] = [{"type": "TextBlock", "text": text, "wrap": True}]
        actions = [
            {"type": "Action.OpenUrl", "title": event.get("subject") or "Nagare", "url": url}
        ]
        payload = {
            "type": "message",
            "attachments": [
                {
                    "contentType": "application/vnd.microsoft.card.adaptive",
                    "content": {
                        "$schema": "http://adaptivecards.io/schemas/adaptive-card.json",
                        "type": "AdaptiveCard",
                        "version": "1.4",
                        "body": blocks,
                        **({"actions": actions} if url else {}),
                    },
                }
            ],
        }
    else:
        raise ValueError(f"unknown format {sub_format!r}")
    body = json.dumps(payload, ensure_ascii=False).encode()
    return body, {"Content-Type": "application/json; charset=utf-8"}


async def _post(
    sub: OutboundSubscription, event: dict[str, Any]
) -> tuple[bool, int | None, str | None]:
    if not sub.url:
        return False, None, "no url"
    body, headers = render(sub.format, sub.secret, event)
    try:
        async with httpx.AsyncClient(timeout=_TIMEOUT, transport=transport) as client:
            answer = await client.post(sub.url, content=body, headers=headers)
    except httpx.HTTPError as error:
        return False, None, f"{type(error).__name__}: {error}"[:500]
    if 200 <= answer.status_code < 300:
        return True, answer.status_code, None
    return False, answer.status_code, f"HTTP {answer.status_code}: {answer.text[:300]}"


async def send_test(sub: OutboundSubscription) -> dict[str, Any]:
    """Send a ``dev.nagare.ping`` right now (the screen's "Test" button)."""
    event = envelope(
        sub.product_id,
        PING,
        None,
        {"summary": _("Test message from the Nagare: this subscription works")},
        utcnow(),
    )
    ok, status, error = await _post(sub, event)
    return {"ok": ok, "status": status, "error": error}


def _backoff(attempts: int) -> timedelta:
    return min(timedelta(seconds=5 * 2 ** max(0, attempts - 1)), _MAX_BACKOFF)


async def deliver_outbound(sessions: async_sessionmaker[AsyncSession], limit: int = 50) -> int:
    """Send every due row of the outside subscriptions once; returns how many went."""
    now = utcnow()
    sent = 0
    async with sessions() as s:
        outside = select(OutboundSubscription.id).where(
            OutboundSubscription.format != "pampufa", OutboundSubscription.is_active.is_(True)
        )
        rows = (
            await s.scalars(
                select(WebhookOutbox)
                .where(
                    WebhookOutbox.delivered_at.is_(None),
                    WebhookOutbox.next_attempt_at <= now,
                    WebhookOutbox.subscription_id.in_(outside),
                )
                .order_by(WebhookOutbox.created_at, WebhookOutbox.id)
                .limit(limit)
                .with_for_update(skip_locked=True)
            )
        ).all()
        subs = {
            sub.id: sub
            for sub in await s.scalars(
                select(OutboundSubscription).where(
                    OutboundSubscription.id.in_({r.subscription_id for r in rows})
                )
            )
        }
        for row in rows:
            sub = subs.get(row.subscription_id or "")
            if sub is None:
                continue
            ok, _status, error = await _post(sub, row.payload)
            row.attempts += 1
            if ok:
                row.delivered_at = utcnow()
                row.last_error = None
                sub.last_delivery_at = row.delivered_at
                sub.last_error = None
                sent += 1
                continue
            row.last_error = error
            sub.last_error = error
            born = parse_iso(row.created_at)
            moment = parse_iso(now)
            if born and moment and moment - born > _GIVE_UP_AFTER:
                log.warning("devops.outbound_gave_up", extra={"event": row.event, "error": error})
                await s.delete(row)
                continue
            if moment:
                row.next_attempt_at = iso(moment + _backoff(row.attempts))
        await s.commit()
    return sent


async def purge_raw(sessions: async_sessionmaker[AsyncSession], days: int) -> int:
    """Clear the raw payload of events older than ``days`` (90 by default, 06/12/2026) and
    drop delivered outside rows of the same age. The summary stays for good."""
    moment = parse_iso(utcnow())
    if moment is None or days <= 0:
        return 0
    limit = iso(moment - timedelta(days=days))
    async with sessions() as s:
        cleared = await s.execute(
            update(DevopsEvent)
            .where(DevopsEvent.received_at < limit, DevopsEvent.raw.is_not(None))
            .values(raw=null())  # SQL NULL, not the JSON null
            .execution_options(synchronize_session=False)
        )
        outside = select(OutboundSubscription.id).where(OutboundSubscription.format != "pampufa")
        await s.execute(
            delete(WebhookOutbox)
            .where(
                WebhookOutbox.delivered_at.is_not(None),
                WebhookOutbox.delivered_at < limit,
                WebhookOutbox.subscription_id.in_(outside),
            )
            .execution_options(synchronize_session=False)
        )
        await s.commit()
    return int(getattr(cleared, "rowcount", 0) or 0)


async def outbound_loop(
    sessions: async_sessionmaker[AsyncSession],
    interval_s: float,
    retention_days: int,
    purge_every_s: float = 3600,
) -> None:
    """Background task: deliver the outside subscriptions and keep the retention."""
    last_purge = 0.0
    while True:
        try:
            await deliver_outbound(sessions)
            if _time.monotonic() - last_purge >= purge_every_s:
                await purge_raw(sessions, retention_days)
                last_purge = _time.monotonic()
            heartbeat.beat("devops_outbound")
        except asyncio.CancelledError:
            raise
        except Exception as exc:  # pragma: no cover - a bad round must not kill the loop
            log.exception("devops.outbound_round_failed")
            heartbeat.fail("devops_outbound", exc)
        await asyncio.sleep(interval_s)
