"""The project's forecast health (NGK-151, SP1–SP9 of 19/12/2026, decisoes-nagare §28).

Every night a Monte Carlo answers, for each project with a target date, "with what chance is
everything still open done by then?":

* **what counts (SP1):** every open card of the project, on any operational board — neither
  delivered nor taken off the board (a discarded or aborted card is archived, NGK-150) —
  against the weekly throughput of the last 12 weeks of the project's boards (every
  delivery on them, the way the board's forecast panel samples it);
* **when (SP2, SP8):** the round (:func:`health_loop`) runs every
  ``NAGARE_SAUDE_PREVISAO_INTERVALO`` seconds and computes each project once a day, from
  ``NAGARE_SAUDE_PREVISAO_HORA`` (2h) in the product's time zone; recording or changing the
  target date computes it at once (:func:`after_project_change`). Only active projects and
  projects in discovery take part (SP9);
* **bands (SP3):** green from 85%, yellow below it, red below 50%. The bell tells only the
  entry into red, once per entry, to the project's owner and the administrators (master
  included); the yellow lives on the badge only. A project with no throughput to sample
  is ``no_data``, never red;
* **where (SP4):** the badge on the project and in the project list
  (:func:`summaries`); a click opens the night's run (:func:`detail`), redrawn from the
  stored inputs with the same seed, in the reader's language;
* **plan (SP5, SP6):** the ``forecast_health`` flag, Business (the "Metrics and forecast"
  add-on to Team), on in the standalone Nagare and off in the Pampufa products; each
  project is born on, and its owner or an administrator switches it off. The bell exists
  only in the standalone Nagare: a Pampufa product that switches the flag on gets the
  badge alone.
"""

from __future__ import annotations

import asyncio
import logging
from collections import defaultdict
from collections.abc import Iterable
from datetime import UTC, date, datetime
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from . import heartbeat, texts
from .config import settings
from .db import iso, utcnow
from .deps import is_flag_effective
from .flow import forecast
from .models import (
    PRODUCT_STANDALONE,
    Board,
    Card,
    Notification,
    Project,
    ProjectForecastHealth,
    User,
    as_dict,
)
from .settings import zone
from .tenancy import current_product, set_current_product
from .texts import _

__all__ = [
    "FLAG",
    "KIND_RED",
    "after_project_change",
    "band_for",
    "can_switch",
    "detail",
    "eligible",
    "health_loop",
    "health_round",
    "refresh",
    "summaries",
]

log = logging.getLogger("nagare.forecast_health")

FLAG = "forecast_health"
KIND_RED = "project_forecast_red"
#: SP1: the throughput sampled, in weeks.
SAMPLE_WEEKS = 12
#: SP3: green from here, red below ``RED_BELOW``.
GREEN_FROM = 85.0
RED_BELOW = 50.0
#: SP9: the project statuses that take part.
STATUSES = ("active", "discovery")
MANAGER_ROLES = ("master", "administrator")
_NOT_PEOPLE = ("system", "simulator")


def band_for(chance: float | None) -> str:
    """SP3: ``green`` from 85%, ``yellow`` below it, ``red`` below 50%."""
    if chance is None:
        return "no_data"
    if chance >= GREEN_FROM:
        return "green"
    return "yellow" if chance >= RED_BELOW else "red"


def eligible(project: dict[str, Any]) -> bool:
    """A project the round looks at: a target date, active or in discovery, not archived."""
    return bool(
        project.get("target_date")
        and project.get("status") in STATUSES
        and not project.get("archived")
    )


def can_switch(user: dict[str, Any], project: dict[str, Any]) -> bool:
    """SP5: the project's owner or an administrator (master included)."""
    return user.get("role") in MANAGER_ROLES or (
        bool(project.get("owner_id")) and user.get("id") == project.get("owner_id")
    )


# ---------------------------------------------------------------------------
# the inputs (SP1)
# ---------------------------------------------------------------------------


def _operational() -> list[Any]:
    return [Board.kind == "operational", Board.archived.is_(False)]


async def _open_count(s: AsyncSession, project_id: str) -> int:
    count = await s.scalar(
        select(func.count())
        .select_from(Card)
        .join(Board, Board.id == Card.board_id)
        .where(
            Card.project_id == project_id,
            Card.archived.is_(False),
            Card.delivered_at.is_(None),
            *_operational(),
        )
    )
    return int(count or 0)


async def _board_ids(s: AsyncSession, project_id: str) -> list[str]:
    """The boards the project's cards live on (open or delivered)."""
    rows = await s.scalars(
        select(Card.board_id)
        .join(Board, Board.id == Card.board_id)
        .where(Card.project_id == project_id, Card.archived.is_(False), *_operational())
        .distinct()
    )
    return sorted(str(b) for b in rows)


async def _samples(s: AsyncSession, board_ids: list[str], moment: datetime) -> list[int]:
    """Delivered per week on those boards, the last 12 whole weeks up to ``moment``.

    The whole history is read, as the board's forecast does: the first delivery ever says
    whether an empty week at the start of the window is a sample (KAWA-D8).
    """
    if not board_ids:
        return []
    delivered = (
        await s.scalars(
            select(Card.delivered_at).where(
                Card.board_id.in_(board_ids),
                Card.delivered_at.is_not(None),
                Card.archived.is_(False),
            )
        )
    ).all()
    return forecast.weekly_throughput_from_deliveries(
        iter(delivered), zone=await s.run_sync(zone), weeks=SAMPLE_WEEKS, end=moment
    )


def _run(samples: list[int], open_count: int, start: str, target: str) -> dict[str, Any] | None:
    """The Monte Carlo of the project, or ``None`` without throughput to sample."""
    try:
        return forecast.monte_carlo_when(samples, open_count, start_date=start, target_date=target)
    except ValueError:
        return None


# ---------------------------------------------------------------------------
# one project
# ---------------------------------------------------------------------------


async def _local_day(s: AsyncSession, moment: datetime) -> tuple[date, int]:
    tz = await s.run_sync(zone)
    local = moment.astimezone(tz)
    return local.date(), local.hour


async def _row(s: AsyncSession, project: dict[str, Any]) -> ProjectForecastHealth:
    row = await s.get(ProjectForecastHealth, project["id"])
    if row is None:
        row = ProjectForecastHealth(
            project_id=project["id"],
            product_id=str(project.get("product_id") or PRODUCT_STANDALONE),
            enabled=True,
            updated_at=utcnow(),
        )
        s.add(row)
    return row


async def refresh(
    s: AsyncSession,
    project: dict[str, Any],
    *,
    moment: datetime | None = None,
    by: str | None = None,
) -> ProjectForecastHealth:
    """Compute the project's health now and tell the bell if it just turned red.

    The caller commits. ``moment`` exists for the tests.
    """
    at = moment or datetime.now(UTC)
    today, _hour = await _local_day(s, at)
    row = await _row(s, project)
    previous = row.band
    open_count = await _open_count(s, project["id"])
    samples = await _samples(s, await _board_ids(s, project["id"]), at)
    target = str(project["target_date"])
    if open_count == 0:
        chance: float | None = 100.0
        p85 = None
    else:
        result = _run(samples, open_count, today.isoformat(), target)
        chance = result["target"]["chance"] if result else None
        p85 = result["dates"].get("p85") if result else None
    row.band = band_for(chance)
    row.chance = chance
    row.p85_date = p85
    row.target_date = target
    row.open_count = open_count
    row.samples = samples
    row.start_date = today.isoformat()
    row.computed_at = iso(at)
    row.updated_at = utcnow()
    if by:
        row.updated_by = by
    if row.band == "red" and previous != "red":
        await _tell_red(s, project, row)
        row.red_notified_at = iso(at)
    return row


def _clear(row: ProjectForecastHealth) -> None:
    for field in (
        "band",
        "chance",
        "p85_date",
        "target_date",
        "open_count",
        "samples",
        "start_date",
        "computed_at",
    ):
        setattr(row, field, None)


async def switch(
    s: AsyncSession, project: dict[str, Any], enabled: bool, by: str | None
) -> ProjectForecastHealth:
    """SP5: on or off. Off clears the numbers; on computes at once (when it is eligible)."""
    row = await _row(s, project)
    row.enabled = enabled
    row.updated_by = by
    row.updated_at = utcnow()
    if not enabled:
        _clear(row)
    elif eligible(project) and await is_flag_effective(s, FLAG):
        await refresh(s, project, by=by)
    return row


async def after_project_change(
    s: AsyncSession, project: dict[str, Any], by: str | None = None
) -> None:
    """SP7: the target date (or the status) changed: compute at once, then commit."""
    if not eligible(project) or not await is_flag_effective(s, FLAG):
        return
    row = await s.get(ProjectForecastHealth, project["id"])
    if row is not None and not row.enabled:
        return
    await refresh(s, project, by=by)
    await s.commit()


# ---------------------------------------------------------------------------
# the bell (SP3)
# ---------------------------------------------------------------------------


def _link(project: dict[str, Any]) -> str:
    return f"/projects/{project['id']}?saude=1"


async def _recipients(s: AsyncSession, owner_id: str | None) -> list[dict[str, Any]]:
    rows = await s.scalars(
        select(User)
        .where(
            User.is_active.is_(True),
            User.role.not_in(_NOT_PEOPLE),
            (User.role.in_(MANAGER_ROLES)) | (User.id == (owner_id or "-")),
        )
        .order_by(User.name, User.email)
    )
    return [as_dict(u) or {} for u in rows]


async def _tell_red(s: AsyncSession, project: dict[str, Any], row: ProjectForecastHealth) -> int:
    """The project just turned red: its owner and the administrators hear it, once."""
    if str(project.get("product_id") or PRODUCT_STANDALONE) != PRODUCT_STANDALONE:
        return 0  # the bell exists only in the standalone Nagare
    sent = 0
    target = date.fromisoformat(str(row.target_date))
    for person in await _recipients(s, project.get("owner_id")):
        token = texts.set_locale(texts.effective_locale(person.get("locale"), "local"))
        try:
            title = _(
                "{key}: the forecast turned red ({chance}% by {date})",
                key=project.get("key") or "",
                chance=texts.num(round(row.chance or 0)),
                date=texts.date_label(target),
            )
            if row.p85_date:
                body = _(
                    "{name} — {open} open cards; 85% likely by {p85}.",
                    name=project.get("name") or "",
                    open=row.open_count or 0,
                    p85=texts.date_label(date.fromisoformat(str(row.p85_date))),
                )
            else:
                body = str(project.get("name") or "")
        finally:
            texts.current_locale.reset(token)
        s.add(
            Notification(
                user_id=person["id"],
                product_id=PRODUCT_STANDALONE,
                kind=KIND_RED,
                title=title[:300],
                body=body[:500],
                link=_link(project),
                created_at=utcnow(),
            )
        )
        sent += 1
    return sent


# ---------------------------------------------------------------------------
# what the screens read (SP4)
# ---------------------------------------------------------------------------


def _summary(project: dict[str, Any], row: ProjectForecastHealth | None) -> dict[str, Any]:
    enabled = True if row is None else bool(row.enabled)
    fresh = row is not None and enabled and row.band is not None
    return {
        "enabled": enabled,
        "band": row.band if fresh and row else None,
        "chance": row.chance if fresh and row else None,
        "p85_date": row.p85_date if fresh and row else None,
        "target_date": row.target_date if fresh and row else project.get("target_date"),
        "open_count": row.open_count if fresh and row else None,
        "start_date": row.start_date if fresh and row else None,
        "computed_at": row.computed_at if fresh and row else None,
    }


async def summaries(
    s: AsyncSession, projects: Iterable[dict[str, Any]]
) -> dict[str, dict[str, Any] | None]:
    """The badge of each project: ``None`` when the flag is off or the project not eligible."""
    wanted = list(projects)
    if not wanted or not await is_flag_effective(s, FLAG):
        return {p["id"]: None for p in wanted}
    ids = [p["id"] for p in wanted if eligible(p)]
    rows = (
        {
            r.project_id: r
            for r in await s.scalars(
                select(ProjectForecastHealth).where(ProjectForecastHealth.project_id.in_(ids))
            )
        }
        if ids
        else {}
    )
    return {p["id"]: (_summary(p, rows.get(p["id"])) if eligible(p) else None) for p in wanted}


async def detail(s: AsyncSession, project: dict[str, Any]) -> dict[str, Any]:
    """The badge plus the night's run, redrawn from its inputs in the reader's language."""
    row = await s.get(ProjectForecastHealth, project["id"])
    out = {
        "project_id": project["id"],
        "eligible": eligible(project),
        **_summary(project, row),
        "samples": None,
        "forecast": None,
    }
    if row is not None and row.enabled and row.band is not None:
        out["samples"] = list(row.samples or [])
        if row.open_count and row.band != "no_data":
            out["forecast"] = _run(
                list(row.samples or []),
                int(row.open_count),
                str(row.start_date),
                str(row.target_date),
            )
    return out


# ---------------------------------------------------------------------------
# the night's round (SP2)
# ---------------------------------------------------------------------------


async def health_round(
    sessions: async_sessionmaker[AsyncSession], now: str | None = None
) -> dict[str, int]:
    """One round: each eligible project not yet computed on its product's local day.

    Returns how many projects were computed and how many turned red. ``now`` exists for
    the tests.
    """
    moment = datetime.fromisoformat(now.replace("Z", "+00:00")) if now else datetime.now(UTC)
    done = {"computed": 0, "red": 0}
    previous = current_product()
    try:
        async with sessions() as s:
            rows = await s.scalars(
                select(Project)
                .where(
                    Project.archived.is_(False),
                    Project.target_date.is_not(None),
                    Project.status.in_(STATUSES),
                )
                .order_by(Project.product_id, Project.key)
            )
            by_product: dict[str, list[dict[str, Any]]] = defaultdict(list)
            for project in rows:
                data = as_dict(project) or {}
                by_product[str(data.get("product_id") or PRODUCT_STANDALONE)].append(data)
            for product, projects in by_product.items():
                set_current_product(product)
                if not await is_flag_effective(s, FLAG):
                    continue
                today, hour = await _local_day(s, moment)
                if hour < settings.forecast_health_hour:
                    continue
                for project in projects:
                    row = await s.get(ProjectForecastHealth, project["id"])
                    if row is not None and not row.enabled:
                        continue
                    if (
                        row is not None
                        and row.start_date == today.isoformat()
                        and row.target_date == project["target_date"]
                    ):
                        continue
                    before = row.band if row is not None else None
                    after = await refresh(s, project, moment=moment)
                    done["computed"] += 1
                    if after.band == "red" and before != "red":
                        done["red"] += 1
                await s.commit()
    finally:
        set_current_product(previous)
    return done


async def health_loop(sessions: async_sessionmaker[AsyncSession], interval_s: float) -> None:
    """Background task: one round every ``interval_s`` seconds until the app stops."""
    while True:
        try:
            done = await health_round(sessions)
            if done["computed"]:
                log.info("forecast_health.round computed=%s red=%s", done["computed"], done["red"])
            heartbeat.beat("forecast_health")
        except asyncio.CancelledError:
            raise
        except Exception as exc:  # pragma: no cover - one bad round must not kill the loop
            log.exception("forecast_health.round_failed")
            heartbeat.fail("forecast_health", exc)
        await asyncio.sleep(interval_s)
