"""The Nagare's side of the Pampufa integration: identities in, notifications out.

* **Identities in (NG5, NG6).** A Pampufa access token (EdDSA, ``aud`` containing
  ``nagare``) is validated offline against the platform's JWKS with the
  ``pampufa-sdk`` validator. The token carries roles but no name or e-mail, so the
  first time a person shows up the Nagare reads ``GET /api/v1/auth/eu`` with that
  same token and creates — or links, by e-mail — the local user.
* **Notifications out (NG10).** A card that stands for a providência tells the
  Pampufa when it is delivered or archived. The message is written to
  ``webhook_outbox`` in the same transaction as the change and posted with the
  Nagare's service token until the platform confirms it.

Everything that talks to the network sits behind :class:`PampufaGateway`, which
the tests replace with an in-memory double.
"""

from __future__ import annotations

import asyncio
import logging
import uuid
from dataclasses import dataclass
from datetime import timedelta
from typing import Any

import httpx
from opentelemetry import trace
from pampufa_sdk.auth.token import Identidade, TokenInvalido, ValidadorDeToken
from pampufa_sdk.servicos import ClienteDeServico, ErroDeIntegracao
from sqlalchemy import func, or_, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from . import heartbeat, observability
from .config import Settings
from .db import add_days, advisory_lock, iso, new_id, parse_iso, utcnow
from .errors import Unauthorized
from .models import OutboundSubscription, User, WebhookOutbox

log = logging.getLogger("nagare.pampufa")

__all__ = [
    "PampufaGateway",
    "PampufaProfile",
    "deliver_pending",
    "enqueue_webhook",
    "is_pampufa_token",
    "user_for_identity",
    "webhook_loop",
]

#: Events the Nagare sends to the Pampufa.
EVENT_DELIVERED = "cartao.entregue"
EVENT_ARCHIVED = "cartao.arquivado"
#: A swap of flow (NG14) recreated the card on the new board: new key and link.
EVENT_MOVED = "cartao.movido"
#: PPLAT-568: a new card was opened from a cancelled one, with a new providência.
EVENT_REOPENED = "cartao.reaberto"

_MAX_BACKOFF = timedelta(minutes=10)


@dataclass(frozen=True)
class PampufaProfile:
    """Who a Pampufa identity is, as ``/auth/eu`` tells it."""

    sub: str
    email: str
    name: str


class PampufaGateway:
    """Network access to the Pampufa: JWKS validation, profiles and the webhook."""

    def __init__(self, settings: Settings) -> None:
        self.settings = settings
        self.validator = ValidadorDeToken(
            servico=settings.pampufa_audience,
            emissor=settings.pampufa_issuer,
            jwks_url=settings.pampufa_jwks_url,
        )
        self._service = ClienteDeServico(
            pampufa_url=settings.pampufa_url,
            cliente_id=settings.pampufa_client_id,
            segredo=settings.pampufa_client_secret,
        )

    async def validate(self, token: str) -> Identidade:
        return await self.validator.validar(token)

    async def profile(self, token: str) -> PampufaProfile:
        """``GET /api/v1/auth/eu`` with the person's own token."""
        url = f"{self.settings.pampufa_url}/api/v1/auth/eu"
        async with httpx.AsyncClient(timeout=10) as http:
            response = await http.get(url, headers={"Authorization": f"Bearer {token}"})
        if response.status_code != 200:
            raise Unauthorized(
                "The Pampufa did not confirm who this token belongs to.",
                code="pampufa_profile_unavailable",
                details={"status": response.status_code},
            )
        user = response.json().get("usuario") or {}
        return PampufaProfile(
            sub=str(user.get("id")), email=str(user.get("email")), name=str(user.get("nome"))
        )

    async def people(self, product_id: str) -> list[dict[str, Any]]:
        """Who has a ``nagare.*`` role in the product (decision of 17/10/2026).

        ``[{sub, email, nome, papeis}]`` from the Pampufa, with the Nagare's service
        token: the Pampufa is the directory, the Nagare only mirrors it.
        """
        url = f"{self.settings.pampufa_url}/api/v1/integracao/nagare/pessoas"
        response = await self._service.requisitar("GET", url, params={"produto": product_id})
        return list(response.json())

    async def post_event(self, event: str, payload: dict[str, Any]) -> None:
        """Deliver one notification; raises when the Pampufa does not take it."""
        url = f"{self.settings.pampufa_url}/api/v1/integracao/nagare/eventos"
        await self._service.requisitar("POST", url, json={"evento": event, **payload})


def is_pampufa_token(token: str) -> bool:
    """Pampufa tokens are EdDSA with a ``kid``; the local login signs HS256."""
    import jwt

    try:
        header = jwt.get_unverified_header(token)
    except jwt.PyJWTError:
        return False
    return header.get("alg") == "EdDSA"


#: The namespace of the user ids derived from a Pampufa ``sub`` (see :func:`person_id`).
_PERSON_NAMESPACE = uuid.UUID("6a2b3c4d-5e6f-4a1b-9c8d-7e6f5a4b3c2d")


def person_id(sub: str) -> str:
    """The Nagare user id of a Pampufa person, the same before and after the row exists.

    The assignee picker lists people who never opened the Nagare under this id without
    creating anything (a GET does not write); the user is created with it when someone
    assigns them a card, or when they first sign in.
    """
    return str(uuid.uuid5(_PERSON_NAMESPACE, f"pampufa:{sub}"))


async def user_for_identity(
    s: AsyncSession, gateway: PampufaGateway, identity: Identidade, token: str
) -> User:
    """The Nagare user behind a Pampufa identity, created or linked on first sight.

    Lookup order: the Pampufa ``sub`` already linked; else a local user with the
    same e-mail, which gets linked (same person, same history); else a new user
    without a password (it only signs in through the Pampufa). Service identities
    (``servico:<name>``) map to one ``system`` user each.
    """
    user = await s.scalar(select(User).where(User.external_subject == identity.sub))
    if user is not None:
        return user
    # The screens open with several requests at once: the first creates the user, the
    # others wait for it here and find it.
    await advisory_lock(s, "person", identity.sub)
    user = await s.scalar(select(User).where(User.external_subject == identity.sub))
    if user is not None:
        return user
    try:
        return await _create_identity_user(s, gateway, identity, token)
    except IntegrityError:
        # SQLite has no advisory lock: the other request won the race. Use its row.
        await s.rollback()
        user = await s.scalar(select(User).where(User.external_subject == identity.sub))
        if user is None:
            raise
        return user


async def _create_identity_user(
    s: AsyncSession, gateway: PampufaGateway, identity: Identidade, token: str
) -> User:
    if identity.eh_servico:
        name = identity.sub.split(":", 1)[-1]
        user = User(
            id=new_id(),
            email=f"{name}@servico.pampufa",
            name=f"Pampufa ({name})",
            password_hash=None,
            role="system",
            is_active=True,
            created_at=utcnow(),
            external_subject=identity.sub,
        )
        s.add(user)
        await s.commit()
        return user

    profile = await gateway.profile(token)
    email = profile.email.strip().lower()
    user = await s.scalar(select(User).where(User.email == email))
    if user is not None:
        if user.external_subject and user.external_subject != identity.sub:
            raise Unauthorized(
                "This e-mail is already linked to another Pampufa account.",
                code="pampufa_link_conflict",
            )
        user.external_subject = identity.sub
        log.info("pampufa.user_linked", extra={"user_id": user.id})
    else:
        # The local role only matters for the local login, which this user does not
        # have; the role inside each product comes from the Pampufa token.
        user = User(
            id=person_id(identity.sub),
            email=email,
            name=profile.name,
            password_hash=None,
            role="viewer",
            is_active=True,
            created_at=utcnow(),
            external_subject=identity.sub,
        )
        s.add(user)
    await s.commit()
    return user


# ---------------------------------------------------------------------------
# webhook outbox
# ---------------------------------------------------------------------------


async def pampufa_subscription(s: AsyncSession, product_id: str) -> str:
    """The product's ``pampufa`` subscription (NGK-133): the bridge as a subscription like
    the others, created the first time the product needs it."""
    found = await s.scalar(
        select(OutboundSubscription.id).where(
            OutboundSubscription.product_id == product_id,
            OutboundSubscription.format == "pampufa",
        )
    )
    if found:
        return str(found)
    sub_id = new_id()
    s.add(
        OutboundSubscription(
            id=sub_id,
            product_id=product_id,
            name="Pampufa",
            url=None,
            format="pampufa",
            secret=None,
            event_types=[],
            filters={},
            is_active=True,
            system=True,
            created_at=utcnow(),
        )
    )
    await s.flush()
    return sub_id


async def enqueue_webhook(
    s: AsyncSession, event: str, product_id: str, payload: dict[str, Any]
) -> None:
    """Write one notification in the caller's transaction (sent by :func:`webhook_loop`)."""
    now = utcnow()
    s.add(
        WebhookOutbox(
            id=new_id(),
            event=event,
            product_id=product_id,
            payload=payload,
            created_at=now,
            attempts=0,
            next_attempt_at=now,
            subscription_id=await pampufa_subscription(s, product_id),
        )
    )


def _bridge_rows() -> Any:
    """Rows of the Pampufa bridge: its subscription, or none (written before ng_0013)."""
    bridge = select(OutboundSubscription.id).where(OutboundSubscription.format == "pampufa")
    return or_(WebhookOutbox.subscription_id.is_(None), WebhookOutbox.subscription_id.in_(bridge))


def _backoff(attempts: int) -> timedelta:
    return min(timedelta(seconds=5 * 2 ** max(0, attempts - 1)), _MAX_BACKOFF)


async def deliver_pending(
    sessions: async_sessionmaker[AsyncSession], gateway: PampufaGateway, limit: int = 50
) -> int:
    """Post every due notification once; returns how many the Pampufa accepted.

    The rows are locked for the round and rows another worker already holds are
    skipped (``FOR UPDATE SKIP LOCKED`` on PostgreSQL; SQLite has a single process),
    so two workers never send the same notification.
    """
    now = utcnow()
    delivered = 0
    async with sessions() as s:
        rows = (
            await s.scalars(
                select(WebhookOutbox)
                .where(
                    WebhookOutbox.delivered_at.is_(None),
                    WebhookOutbox.next_attempt_at <= now,
                    _bridge_rows(),
                )
                .order_by(WebhookOutbox.created_at, WebhookOutbox.id)
                .limit(limit)
                .with_for_update(skip_locked=True)
            )
        ).all()
        for row in rows:
            await _deliver_one(gateway, row, now)
            if row.delivered_at is not None:
                delivered += 1
        pending = await s.scalar(
            select(func.count())
            .select_from(WebhookOutbox)
            .where(WebhookOutbox.delivered_at.is_(None), _bridge_rows())
        )
        observability.WEBHOOK_PENDING.set(int(pending or 0))
        await s.commit()
    return delivered


async def _deliver_one(gateway: PampufaGateway, row: WebhookOutbox, now: str) -> None:
    """One delivery inside a producer span (OBS-I).

    The httpx instrumentation carries the ``traceparent`` to the Pampufa, so its
    server span joins this trace: the card delivered in the Nagare and the
    providência closed in the platform are one picture.
    """
    with observability.tracer().start_as_current_span(
        f"webhook {row.event}",
        kind=trace.SpanKind.PRODUCER,
        attributes={
            "messaging.destination.name": row.event,
            "pampufa.product_id": row.product_id or "-",
            "nagare.webhook.attempts": row.attempts,
        },
    ) as span:
        try:
            await gateway.post_event(row.event, {"product_id": row.product_id, **row.payload})
        except Exception as error:
            # Any failure is this row's, retried later with backoff: an unexpected one
            # must not abort the round (the rows already sent would be sent again) nor
            # put the same row first in every round.
            if not isinstance(error, ErroDeIntegracao | httpx.HTTPError | TokenInvalido):
                log.exception("pampufa.webhook_unexpected_error", extra={"event": row.event})
            span.record_exception(error)
            span.set_status(trace.Status(trace.StatusCode.ERROR, str(error)[:200]))
            observability.WEBHOOKS.labels(row.event, "failed").inc()
            row.attempts += 1
            row.last_error = str(error)[:500]
            moment = parse_iso(now)
            row.next_attempt_at = (
                iso(moment + _backoff(row.attempts)) if moment else add_days(now, 0)
            )
            log.warning(
                "pampufa.webhook_failed",
                extra={"event": row.event, "attempts": row.attempts, "error": row.last_error},
            )
        else:
            observability.WEBHOOKS.labels(row.event, "delivered").inc()
            row.attempts += 1
            row.delivered_at = utcnow()
            row.last_error = None


async def webhook_loop(
    sessions: async_sessionmaker[AsyncSession], gateway: PampufaGateway, interval_s: float
) -> None:
    """Background task: keep delivering until the app shuts down."""
    while True:
        try:
            await deliver_pending(sessions, gateway)
            heartbeat.beat("pampufa_webhooks")
        except asyncio.CancelledError:
            raise
        except Exception as exc:  # pragma: no cover - a bad round must not kill the loop
            log.exception("pampufa.webhook_round_failed")
            heartbeat.fail("pampufa_webhooks", exc)
        await asyncio.sleep(interval_s)
