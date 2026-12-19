"""The background loops' heartbeat (NGK-146, 13/12/2026).

Each loop of the ``lifespan`` (``main.py``) calls :func:`beat` after a good round and
:func:`fail` after a bad one; the status page (``GET /api/v1/status``) reads
:func:`snapshot`. The registry lives in the process, like the loops themselves: there is
no history, only the last round, the last error and the counts since the boot.

A loop's state:

* ``off``          not started here (switched off, or the Pampufa integration is off);
* ``down``         its task ended (it should run until the app stops);
* ``starting``     started, no round finished yet, still inside the grace period;
* ``degraded``     the last round failed, or no round for longer than the grace period;
* ``operational``  the last round went well and recently.

The grace period is three intervals plus a minute: one slow round is not an alarm.
"""

from __future__ import annotations

import asyncio
import time
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Any

#: The loops, in the order of the ``lifespan``. The labels are on the screen (i18n).
LOOPS: tuple[str, ...] = (
    "pampufa_webhooks",
    "devops_outbound",
    "devops_waits",
    "flow_degraded",
    "audit_seal",
    "sle_notices",
    "notice_purge",
    "report_schedules",
    "ai_rounds",
    "forecast_health",
)

GRACE_INTERVALS = 3
GRACE_EXTRA_S = 60.0
#: An error message is cut here: the screen shows it, the log has the traceback.
ERROR_MAX = 300


def _iso(instant: float | None) -> str | None:
    if instant is None:
        return None
    return datetime.fromtimestamp(instant, UTC).strftime("%Y-%m-%dT%H:%M:%SZ")


@dataclass
class Beat:
    key: str
    enabled: bool = False
    interval_s: float = 0.0
    started_at: float | None = None
    last_run_at: float | None = None
    last_ok_at: float | None = None
    last_error: str | None = None
    last_error_at: float | None = None
    runs: int = 0
    failures: int = 0
    task: asyncio.Task[Any] | None = field(default=None, repr=False)

    def state(self, now: float) -> str:
        if not self.enabled:
            return "off"
        if self.task is not None and self.task.done():
            return "down"
        grace = self.interval_s * GRACE_INTERVALS + GRACE_EXTRA_S
        if self.last_run_at is None:
            started = self.started_at if self.started_at is not None else now
            return "starting" if now - started <= grace else "degraded"
        if self.last_error_at is not None and self.last_error_at >= (self.last_ok_at or 0):
            return "degraded"
        if now - self.last_run_at > grace:
            return "degraded"
        return "operational"

    def as_dict(self, now: float) -> dict[str, Any]:
        return {
            "key": self.key,
            "state": self.state(now),
            "enabled": self.enabled,
            "interval_s": self.interval_s,
            "started_at": _iso(self.started_at),
            "last_run_at": _iso(self.last_run_at),
            "last_ok_at": _iso(self.last_ok_at),
            "last_error": self.last_error,
            "last_error_at": _iso(self.last_error_at),
            "runs": self.runs,
            "failures": self.failures,
        }


_REGISTRY: dict[str, Beat] = {key: Beat(key) for key in LOOPS}


def reset() -> None:
    """Every loop back to ``off`` with no rounds (the app's boot, and tests)."""
    for key in LOOPS:
        _REGISTRY[key] = Beat(key)


def register(key: str, task: asyncio.Task[Any] | None, interval_s: float) -> None:
    """The loop ``key`` was started (``task``) and runs every ``interval_s`` seconds."""
    _REGISTRY[key] = Beat(
        key, enabled=True, interval_s=float(interval_s), started_at=time.time(), task=task
    )


def beat(key: str) -> None:
    """A round of ``key`` went well."""
    entry = _REGISTRY[key]
    now = time.time()
    entry.last_run_at = entry.last_ok_at = now
    entry.runs += 1


def fail(key: str, error: BaseException) -> None:
    """A round of ``key`` failed with ``error`` (the loop keeps going)."""
    entry = _REGISTRY[key]
    now = time.time()
    entry.last_run_at = entry.last_error_at = now
    entry.last_error = (f"{type(error).__name__}: {error}")[:ERROR_MAX]
    entry.runs += 1
    entry.failures += 1


def snapshot(now: float | None = None) -> list[dict[str, Any]]:
    """Every loop's state, in the ``lifespan`` order."""
    instant = time.time() if now is None else now
    return [_REGISTRY[key].as_dict(instant) for key in LOOPS]


def get(key: str) -> Beat:
    return _REGISTRY[key]


__all__ = ["LOOPS", "Beat", "beat", "fail", "get", "register", "reset", "snapshot"]
