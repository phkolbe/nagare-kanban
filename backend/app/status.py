"""The status page of the standalone Nagare (NGK-146, 13/12/2026).

Two things live here:

* ``GET /versao`` at the service's root (not under ``/api/v1``): the version contract
  common to every service of the Pampufa platform, which the Pampufa's own status page
  reads from each service's internal port (``:8770`` here). Open, like ``/health``::

      {"servico": "nagare", "versao", "commit", "data_build", "no_ar_desde", "ambiente"}

  The values come from ``APP_VERSAO``, ``APP_COMMIT`` and ``APP_DATA_BUILD`` (build-args
  of the image, from the tag, in ``imagem.yml``), ``APP_NO_AR_DESDE`` (written by the
  platform's ``implantar.sh`` when the version changes) and ``APP_AMBIENTE``. In
  development, without them, ``versao`` is ``"local"``.

* :func:`build_status`: what ``GET /api/v1/status`` shows to the master and the
  administrators: the overall band, every service (API, database, background loops,
  Pampufa JWKS and webhooks, DevOps integrations and subscriptions) with its state,
  latency and check time, the version, and the incidents and maintenance recorded on the
  screen.

There is no 90-day availability: the Nagare keeps no history of its checks (decision of
13/12/2026: that section stays out until a history exists).
"""

from __future__ import annotations

import os
import re
import time
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import httpx
from fastapi import APIRouter
from sqlalchemy import func, or_, select, text
from sqlalchemy.ext.asyncio import AsyncSession

from . import __version__, heartbeat
from .config import BASE_DIR, settings
from .db import iso, parse_iso
from .models import (
    Integration,
    OutboundSubscription,
    StatusIncident,
    StatusIncidentUpdate,
    WebhookOutbox,
)

SERVICE = "nagare"

#: The overall band and every service's state, best to worst.
OPERATIONAL, DEGRADED, OUTAGE = "operational", "degraded", "outage"
#: A service in these states is left out of the overall band.
_NEUTRAL = {"off", "starting"}

#: A webhook to the Pampufa pending longer than this is late (the loop runs every 5 s).
WEBHOOK_LATE = timedelta(minutes=10)
#: The JWKS answer is kept this long: the screen refreshes every 30 s, one fetch is enough.
JWKS_CACHE_S = 30.0
JWKS_TIMEOUT_S = 3.0
#: Incidents and maintenance that ended up to this many days ago are "recent".
RECENT_DAYS = 30
RECENT_MAX = 20

_OPEN_INCIDENT = ("investigating", "identified", "monitoring")
_OPEN_MAINTENANCE = ("scheduled", "in_progress")


# ---------------------------------------------------------------------------
# /versao
# ---------------------------------------------------------------------------


def _env(name: str) -> str | None:
    value = os.environ.get(name, "").strip()
    return value or None


def version_payload() -> dict[str, Any]:
    """The common version contract, from the ``APP_*`` variables."""
    return {
        "servico": SERVICE,
        "versao": _env("APP_VERSAO") or "local",
        "commit": _env("APP_COMMIT"),
        "data_build": _env("APP_DATA_BUILD"),
        "no_ar_desde": _env("APP_NO_AR_DESDE"),
        "ambiente": _env("APP_AMBIENTE") or settings.environment,
    }


version_router = APIRouter(tags=["meta"])


@version_router.get("/versao", summary="Version, commit, build date and deploy date")
async def versao() -> dict[str, Any]:
    """The platform's common version contract (NGK-146); no sign-in, like ``/health``."""
    return version_payload()


# ---------------------------------------------------------------------------
# the checks
# ---------------------------------------------------------------------------


def _now_iso() -> str:
    return iso(datetime.now(UTC))


def _service(
    key: str,
    group: str,
    state: str,
    *,
    latency_ms: float | None = None,
    detail: dict[str, Any] | None = None,
    checked_at: str | None = None,
) -> dict[str, Any]:
    return {
        "key": key,
        "group": group,
        "state": state,
        "latency_ms": None if latency_ms is None else round(latency_ms, 1),
        "checked_at": checked_at or _now_iso(),
        "detail": detail or {},
    }


async def _check_database(s: AsyncSession) -> dict[str, Any]:
    started = time.perf_counter()
    try:
        await s.execute(text("SELECT 1"))
    except Exception as exc:  # pragma: no cover - only when the database is unreachable
        return _service(
            "database", "core", OUTAGE, detail={"error": f"{type(exc).__name__}: {exc}"[:300]}
        )
    return _service(
        "database",
        "core",
        OPERATIONAL,
        latency_ms=(time.perf_counter() - started) * 1000,
        detail={"dialect": s.bind.dialect.name if s.bind is not None else None},
    )


def _check_api(started_at: datetime | None) -> dict[str, Any]:
    return _service(
        "api",
        "core",
        OPERATIONAL,
        detail={"up_since": iso(started_at) if started_at else None, "version": __version__},
    )


def _loop_services() -> list[dict[str, Any]]:
    out = []
    for beat in heartbeat.snapshot():
        state = beat.pop("state")
        if state == "down":
            state = OUTAGE
        out.append(
            _service(
                beat.pop("key"),
                "loop",
                state,
                detail=beat,
                checked_at=beat.get("last_run_at") or _now_iso(),
            )
        )
    return out


#: (monotonic instant, service) of the last JWKS check
_jwks_cache: tuple[float, dict[str, Any]] | None = None


def reset_jwks_cache() -> None:
    global _jwks_cache
    _jwks_cache = None


async def _check_jwks(pampufa: Any) -> dict[str, Any]:
    """The Pampufa's JWKS: the Nagare validates every platform token offline against it."""
    global _jwks_cache
    if pampufa is None or not settings.pampufa_enabled:
        return _service("pampufa_jwks", "external", "off")
    if _jwks_cache is not None and time.monotonic() - _jwks_cache[0] < JWKS_CACHE_S:
        return _jwks_cache[1]
    url = settings.pampufa_jwks_url
    started = time.perf_counter()
    try:
        async with httpx.AsyncClient(timeout=JWKS_TIMEOUT_S) as http:
            response = await http.get(url)
        latency = (time.perf_counter() - started) * 1000
        keys = len(response.json().get("keys") or []) if response.status_code == 200 else 0
        state = OPERATIONAL if keys else DEGRADED
        result = _service(
            "pampufa_jwks",
            "external",
            state,
            latency_ms=latency,
            detail={"status": response.status_code, "keys": keys},
        )
    except Exception as exc:
        result = _service(
            "pampufa_jwks",
            "external",
            OUTAGE,
            latency_ms=(time.perf_counter() - started) * 1000,
            detail={"error": f"{type(exc).__name__}: {exc}"[:300]},
        )
    _jwks_cache = (time.monotonic(), result)
    return result


async def _check_webhooks(s: AsyncSession, pampufa: Any) -> dict[str, Any]:
    """The notifications to the Pampufa still waiting, and the oldest one."""
    if pampufa is None:
        return _service("pampufa_outbox", "external", "off")
    bridge = select(OutboundSubscription.id).where(OutboundSubscription.format == "pampufa")
    pending = (
        select(
            func.count(),
            func.min(WebhookOutbox.created_at),
            func.max(WebhookOutbox.attempts),
        )
        .select_from(WebhookOutbox)
        .where(
            WebhookOutbox.delivered_at.is_(None),
            or_(WebhookOutbox.subscription_id.is_(None), WebhookOutbox.subscription_id.in_(bridge)),
        )
    )
    count, oldest, attempts = (await s.execute(pending)).one()
    oldest_dt = parse_iso(oldest)
    late = bool(oldest_dt and datetime.now(UTC) - oldest_dt > WEBHOOK_LATE)
    last_error = None
    if count:
        last_error = await s.scalar(
            select(WebhookOutbox.last_error)
            .where(WebhookOutbox.delivered_at.is_(None), WebhookOutbox.last_error.is_not(None))
            .order_by(WebhookOutbox.created_at.desc())
            .limit(1)
        )
    return _service(
        "pampufa_outbox",
        "external",
        DEGRADED if late else OPERATIONAL,
        detail={
            "pending": int(count or 0),
            "oldest_pending_at": oldest,
            "max_attempts": int(attempts or 0),
            "last_error": (last_error or None) and str(last_error)[:300],
        },
    )


async def _check_integrations(s: AsyncSession) -> dict[str, Any]:
    """The DevOps tools that send events (directly or through the relay)."""
    active = (
        Integration.is_active.is_(True),
        Integration.revoked_at.is_(None),
    )
    count, last = (
        await s.execute(select(func.count(), func.max(Integration.last_event_at)).where(*active))
    ).one()
    if not count:
        return _service("devops_integrations", "external", "off", detail={"active": 0})
    return _service(
        "devops_integrations",
        "external",
        OPERATIONAL,
        detail={"active": int(count), "last_event_at": last},
    )


async def _check_subscriptions(s: AsyncSession) -> dict[str, Any]:
    """The DevOps subscriptions (webhooks and chat): failing when the last try failed."""
    rows = (
        await s.execute(
            select(
                OutboundSubscription.name,
                OutboundSubscription.last_delivery_at,
                OutboundSubscription.last_error,
            ).where(
                OutboundSubscription.is_active.is_(True),
                OutboundSubscription.format != "pampufa",
            )
        )
    ).all()
    if not rows:
        return _service("devops_subscriptions", "external", "off", detail={"active": 0})
    failing = [name for name, _delivered, error in rows if error]
    return _service(
        "devops_subscriptions",
        "external",
        DEGRADED if failing else OPERATIONAL,
        detail={
            "active": len(rows),
            "failing": failing[:10],
            "last_delivery_at": max((d for _n, d, _e in rows if d), default=None),
        },
    )


# ---------------------------------------------------------------------------
# incidents and maintenance
# ---------------------------------------------------------------------------


def incident_dict(row: StatusIncident, updates: list[StatusIncidentUpdate]) -> dict[str, Any]:
    return {
        "id": row.id,
        "kind": row.kind,
        "title": row.title,
        "impact": row.impact,
        "state": row.state,
        "components": list(row.components or []),
        "starts_at": row.starts_at,
        "ends_at": row.ends_at,
        "created_at": row.created_at,
        "updated_at": row.updated_at,
        "updates": [
            {
                "id": u.id,
                "state": u.state,
                "body": u.body,
                "created_at": u.created_at,
                "created_by": u.created_by,
            }
            for u in sorted(updates, key=lambda u: (u.created_at, u.id), reverse=True)
        ],
    }


async def incidents_by_id(s: AsyncSession, ids: list[str]) -> dict[str, list[StatusIncidentUpdate]]:
    if not ids:
        return {}
    out: dict[str, list[StatusIncidentUpdate]] = {i: [] for i in ids}
    for update in await s.scalars(
        select(StatusIncidentUpdate).where(StatusIncidentUpdate.incident_id.in_(ids))
    ):
        out[update.incident_id].append(update)
    return out


async def _incidents(s: AsyncSession) -> dict[str, list[dict[str, Any]]]:
    since = iso(datetime.now(UTC) - timedelta(days=RECENT_DAYS))
    open_rows = list(
        await s.scalars(
            select(StatusIncident)
            .where(
                or_(
                    (StatusIncident.kind == "incident") & StatusIncident.state.in_(_OPEN_INCIDENT),
                    (StatusIncident.kind == "maintenance")
                    & StatusIncident.state.in_(_OPEN_MAINTENANCE),
                )
            )
            .order_by(StatusIncident.starts_at)
        )
    )
    recent_rows = list(
        await s.scalars(
            select(StatusIncident)
            .where(
                StatusIncident.state.in_(("resolved", "completed")),
                or_(StatusIncident.ends_at.is_(None), StatusIncident.ends_at >= since),
            )
            .order_by(StatusIncident.starts_at.desc())
            .limit(RECENT_MAX)
        )
    )
    updates = await incidents_by_id(s, [r.id for r in open_rows + recent_rows])
    return {
        "active": [incident_dict(r, updates[r.id]) for r in open_rows if r.kind == "incident"],
        "maintenance": [
            incident_dict(r, updates[r.id]) for r in open_rows if r.kind == "maintenance"
        ],
        "recent": [incident_dict(r, updates[r.id]) for r in recent_rows],
    }


# ---------------------------------------------------------------------------
# release notes (CHANGELOG.md)
# ---------------------------------------------------------------------------

CHANGELOG = BASE_DIR / "CHANGELOG.md"
RELEASE_NOTES_MAX = 6
_HEADING = re.compile(r"^## \[(?P<version>[^\]]+)\](?:\s+[—-]\s+(?P<date>\d{4}-\d{2}-\d{2}))?")
UNRELEASED = "Não publicado"


def release_notes(running: str | None = None, path: Path | None = None) -> list[dict[str, Any]]:
    """The latest sections of ``CHANGELOG.md``: ``[{version, date, items, current}]``.

    ``version`` is ``unreleased`` for the "Não publicado" section. ``current`` marks the
    section of the version that is running (``APP_VERSAO`` without the ``v``); in
    development (``local``) that is the unreleased one. An empty "Não publicado" (right
    after a release) is left out; in development the latest release is then the current one.
    """
    try:
        lines = (path or CHANGELOG).read_text(encoding="utf-8").splitlines()
    except OSError:
        return []
    running_version = None if running in (None, "local") else running.removeprefix("v")
    sections: list[dict[str, Any]] = []
    for line in lines:
        heading = _HEADING.match(line)
        if heading:
            _drop_empty_unreleased(sections)
            if len(sections) == RELEASE_NOTES_MAX:
                break
            raw = heading.group("version")
            version = "unreleased" if raw == UNRELEASED else raw
            current = (
                version == "unreleased" if running_version is None else version == running_version
            )
            sections.append(
                {"version": version, "date": heading.group("date"), "items": [], "current": current}
            )
        elif sections and line.startswith("- "):
            sections[-1]["items"].append(line[2:].strip())
        elif sections and line.startswith("  ") and line.strip() and sections[-1]["items"]:
            sections[-1]["items"][-1] += " " + line.strip()
    _drop_empty_unreleased(sections)
    if running_version is None and sections and not any(s["current"] for s in sections):
        sections[0]["current"] = True
    return sections


def _drop_empty_unreleased(sections: list[dict[str, Any]]) -> None:
    if sections and sections[-1]["version"] == "unreleased" and not sections[-1]["items"]:
        sections.pop()


# ---------------------------------------------------------------------------
# the page
# ---------------------------------------------------------------------------


def overall(services: list[dict[str, Any]], incidents: dict[str, list[dict[str, Any]]]) -> str:
    """The band: ``outage`` beats ``degraded`` beats ``operational``.

    * the API or the database out, or a critical incident open -> ``outage``;
    * any other service out or degraded, a major or minor incident open, or a maintenance
      in progress -> ``degraded``;
    * services switched off or still starting do not count.
    """
    band = OPERATIONAL
    for service in services:
        state = service["state"]
        if state in _NEUTRAL or state == OPERATIONAL:
            continue
        if state == OUTAGE and service["group"] == "core":
            return OUTAGE
        band = DEGRADED
    for incident in incidents["active"]:
        if incident["impact"] == "critical":
            return OUTAGE
        if incident["impact"] in ("major", "minor"):
            band = DEGRADED
    if any(m["state"] == "in_progress" for m in incidents["maintenance"]):
        band = DEGRADED
    return band


async def build_status(
    s: AsyncSession, *, pampufa: Any, started_at: datetime | None
) -> dict[str, Any]:
    services = [_check_api(started_at), await _check_database(s)]
    services += _loop_services()
    services += [
        await _check_jwks(pampufa),
        await _check_webhooks(s, pampufa),
        await _check_integrations(s),
        await _check_subscriptions(s),
    ]
    incidents = await _incidents(s)
    version = version_payload()
    return {
        "overall": overall(services, incidents),
        "checked_at": _now_iso(),
        "version": {**version, "code_version": __version__},
        "services": services,
        "incidents": incidents,
        "release_notes": release_notes(version["versao"]),
    }


__all__ = [
    "SERVICE",
    "build_status",
    "incident_dict",
    "incidents_by_id",
    "overall",
    "release_notes",
    "reset_jwks_cache",
    "version_payload",
    "version_router",
]
