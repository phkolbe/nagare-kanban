"""The flow got worse: the bell and the channel hear of it (NGK-137, F5 DevOps, DVO-19).

A background round (:func:`degraded_loop`, every ``NAGARE_FLUXO_PIORA_INTERVALO`` seconds,
one hour by default) reads the process behaviour charts (:mod:`..flow.xmr`) of every
operational board whose product has ``devops_flow_insights`` on. Each signal active at the
last whole week is an **episode**, keyed by the series, the rule and the week it began; the
product remembers the episodes it already told about (``product_settings.devops_settings``,
ng_0017), so each one is told once, and again only when the signal goes away and comes back.

Who hears it (Paulo, 10/12/2026):

- **the bell** (the standalone Nagare only, where it exists): the master, the
  administrators and the people responsible for the cards the reason names;
- **the channel**: every outbound subscription that wants ``dev.nagare.flow.degraded``
  (CloudEvents, Slack, Teams, Google Chat), with ``devops_outbound`` on.

The text says what got worse, the rule and why (the column and its cards); the link opens
the board's Metrics on the panel.
"""

from __future__ import annotations

import asyncio
import logging
from collections.abc import Mapping
from datetime import date
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from .. import heartbeat, texts
from ..config import settings
from ..db import utcnow
from ..deps import is_flag_effective
from ..flow.metrics import MetricsContext
from ..flow.xmr import FLAG, xmr
from ..models import PRODUCT_STANDALONE, Board, Notification, ProductSettings, User, as_dict
from ..tenancy import current_product, set_current_product
from ..texts import N_, _
from . import outbound

__all__ = ["KIND", "TYPE", "check_degraded", "degraded_loop", "describe", "metrics_link"]

log = logging.getLogger("nagare.devops.degraded")

KIND = "flow_degraded"
TYPE = "dev.nagare.flow.degraded"
MANAGER_ROLES = ("master", "administrator")
#: Episodes remembered per board (the oldest go first).
_REMEMBER = 100

SERIES_LABEL = {
    "throughput": N_("Weekly throughput dropped"),
    "wip_age": N_("The age of the work in progress rose"),
    "net_flow": N_("More work is arriving than leaving"),
}
RULE_LABEL = {
    "beyond_limit": N_("a point beyond the natural limit"),
    "run_of_eight": N_("eight weeks in a row on the worse side"),
    "three_of_four": N_("three of four weeks near the limit"),
    "moving_range": N_("a jump from one week to the next above the limit"),
}


def metrics_link(board: Mapping[str, Any], *, absolute: bool = False) -> str:
    """The board's Metrics opened on the panel (the address of MT5)."""
    product = board.get("product_id")
    prefix = f"/{product}" if product and product != PRODUCT_STANDALONE else ""
    path = f"{prefix}/metrics/{board['id']}?painel=piora"
    return f"{settings.public_url}{path}" if absolute else path


def describe(alert: Mapping[str, Any], board: Mapping[str, Any]) -> tuple[str, str]:
    """Title and body of the notice, in the current language."""
    title = _(
        "{board}: {what}", board=board.get("name") or "", what=_(SERIES_LABEL[alert["series"]])
    )
    why = alert.get("why") or {}
    cards = ", ".join(str(c.get("key")) for c in why.get("cards") or [] if c.get("key"))
    body = _(
        "Week of {week}: {value} ({rule}; centre {centre}).",
        week=texts.date_label(date.fromisoformat(alert["week"])),
        value=texts.num(alert["value"]),
        rule=_(RULE_LABEL[alert["rule"]]),
        centre=texts.num(alert["centre"]),
    )
    if why.get("column"):
        body += " " + _("Where: {column}.", column=why["column"])
    if cards:
        body += " " + _("Cards: {cards}.", cards=cards)
    return title, body


def _episode(alert: Mapping[str, Any]) -> str:
    return f"{alert['series']}:{alert['rule']}:{alert['episode_week']}"


async def _recipients(s: AsyncSession, alert: Mapping[str, Any]) -> list[dict[str, Any]]:
    owners = [
        str(c["assignee_id"])
        for c in (alert.get("why") or {}).get("cards") or []
        if c.get("assignee_id")
    ]
    rows = await s.scalars(
        select(User).where(
            User.is_active.is_(True),
            (User.role.in_(MANAGER_ROLES)) | (User.id.in_(owners or ["-"])),
            User.role.not_in(("system", "simulator")),
        )
    )
    return [as_dict(u) or {} for u in rows]


async def _notify(s: AsyncSession, board: dict[str, Any], alert: Mapping[str, Any]) -> int:
    sent = 0
    for person in await _recipients(s, alert):
        token = texts.set_locale(texts.effective_locale(person.get("locale"), "local"))
        try:
            title, body = describe(alert, board)
        finally:
            texts.current_locale.reset(token)
        s.add(
            Notification(
                user_id=person["id"],
                product_id=PRODUCT_STANDALONE,
                kind=KIND,
                title=title[:300],
                body=body[:500],
                link=metrics_link(board),
                created_at=utcnow(),
            )
        )
        sent += 1
    return sent


async def _emit(s: AsyncSession, board: dict[str, Any], alert: Mapping[str, Any], at: str) -> None:
    title, body = describe(alert, board)
    await outbound.emit(
        s,
        product_id=str(board.get("product_id") or PRODUCT_STANDALONE),
        type_=TYPE,
        subject=str(board["id"]),
        data={
            "board": {"id": board["id"], "name": board.get("name")},
            "series": alert["series"],
            "rule": alert["rule"],
            "week": alert["week"],
            "episode_week": alert["episode_week"],
            "value": alert["value"],
            "centre": alert["centre"],
            "limit": alert["limit"],
            "provisional": alert["provisional"],
            "why": alert.get("why"),
            "summary": f"{title} — {body}",
            "url": metrics_link(board, absolute=True),
        },
        scope={"board_id": board["id"]},
        at=at,
    )


async def _remembered(s: AsyncSession, product: str) -> ProductSettings:
    row = await s.get(ProductSettings, product)
    if row is None:
        row = ProductSettings(product_id=product, flags={}, updated_at=utcnow())
        s.add(row)
        await s.flush()
    return row


async def check_degraded(sessions: async_sessionmaker[AsyncSession], now: str | None = None) -> int:
    """One round: tell each new episode of every board once. Returns how many were told.

    ``now`` exists for the tests (the last whole week is the one before it).
    """
    told = 0
    previous = current_product()
    try:
        async with sessions() as s:
            boards = [
                as_dict(b) or {}
                for b in await s.scalars(
                    select(Board).where(Board.kind == "operational", Board.archived.is_(False))
                )
            ]
            for board in boards:
                product = str(board.get("product_id") or PRODUCT_STANDALONE)
                set_current_product(product)
                if not await is_flag_effective(s, FLAG):
                    continue
                ctx = await s.run_sync(lambda db, b=board: MetricsContext(db, b, now=now))
                alerts = xmr(ctx)["alerts"]
                if not alerts:
                    continue
                row = await _remembered(s, product)
                state = dict(row.devops_settings or {})
                memory = dict(state.get("flow_degraded") or {})
                seen: list[str] = list(memory.get(str(board["id"])) or [])
                new = [a for a in alerts if _episode(a) not in seen]
                if not new:
                    continue
                moment = now or utcnow()
                # IA18 (NGK-198): with the AI anomaly on, the AI's round tells the bell.
                from ..ai.rounds import anomaly_takes_over

                ai_tells = await anomaly_takes_over(s)
                for alert in new:
                    if product == PRODUCT_STANDALONE and not ai_tells:
                        await _notify(s, board, alert)
                    await _emit(s, board, alert, moment)
                    seen.append(_episode(alert))
                    told += 1
                memory[str(board["id"])] = seen[-_REMEMBER:]
                state["flow_degraded"] = memory
                row.devops_settings = state
                row.updated_at = utcnow()
            await s.commit()
    finally:
        set_current_product(previous)
    return told


async def degraded_loop(sessions: async_sessionmaker[AsyncSession], interval_s: float) -> None:
    """Background task: one round every ``interval_s`` seconds until the app stops."""
    while True:
        try:
            told = await check_degraded(sessions)
            if told:
                log.info("devops.flow_degraded told=%s", told)
            heartbeat.beat("flow_degraded")
        except asyncio.CancelledError:
            raise
        except Exception as exc:  # pragma: no cover - one bad round must not kill the loop
            log.exception("devops.flow_degraded_failed")
            heartbeat.fail("flow_degraded", exc)
        await asyncio.sleep(interval_s)
