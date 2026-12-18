"""The AI's automatic round (IA14, IA16, IA18): the week's summary and the flow anomaly.

Every ``NAGARE_IA_INTERVALO`` seconds (15 minutes by default) the round looks at each
operational board whose product has the ``ai`` flag, a provider set up and the function on
(both automatic functions are born off):

* **the week's summary** (NGK-194) — on the day and hour of the settings (Monday 8h by
  default, in the product's time zone), once a week per board;
* **the flow anomaly** (NGK-198) — the same signals as the flow degradation alert
  (:mod:`..flow.xmr`: throughput, WIP age, net flow) and a card type whose cards in flight
  are older than the SLE. Each signal is an **episode**, told once: the AI explains it in the
  bell (what changed, what held the flow back, what to look at first) and keeps the note.
  When the AI cannot answer (cap, provider down), the plain notice goes out instead, so no
  signal is lost. With the AI anomaly on, the plain degradation alert of
  ``devops_flow_insights`` leaves the bell to it (IA18); its channel event stays.

The automatic calls have no person, so no daily limit; the month's caps still apply.
"""

from __future__ import annotations

import asyncio
import logging
import statistics
from collections import defaultdict
from datetime import UTC, datetime, timedelta
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from .. import heartbeat, texts
from ..db import iso, utcnow
from ..deps import is_flag_effective
from ..devops import degraded
from ..errors import ApiError
from ..flow.metrics import MetricsContext
from ..flow.xmr import xmr
from ..models import PRODUCT_STANDALONE, AiNote, Board, Notification, User, as_dict
from ..settings import zone
from ..tenancy import current_product, set_current_product
from ..texts import _
from . import boards as ai_boards
from . import service

__all__ = ["KIND_ANOMALY", "ai_loop", "ai_round", "anomaly_takes_over", "type_aging"]

log = logging.getLogger("nagare.ai.rounds")

KIND_ANOMALY = "ai_flow_anomaly"
#: Episodes remembered per board, read back from the notes.
_REMEMBER = 200
#: A card type needs this many cards in flight before its age counts.
_TYPE_MIN_CARDS = 3


def _episode(alert: dict[str, Any]) -> str:
    return f"{alert['series']}:{alert['rule']}:{alert['episode_week']}"


async def anomaly_takes_over(s: AsyncSession) -> bool:
    """IA18: the AI anomaly is on for the current product (the plain bell notice steps back)."""
    if not await is_flag_effective(s, service.FLAG):
        return False
    cfg = await service.config(s)
    return service.configured(cfg) and service.function_on(cfg, "anomaly")


def type_aging(ctx: MetricsContext) -> list[dict[str, Any]]:
    """A card type whose cards in flight have a median age above the board's SLE."""
    sle = ctx.board.get("sle_days")
    if not sle:
        return []
    moment = ctx.as_of
    groups: dict[str, list[Any]] = defaultdict(list)
    for record in ctx.in_flight_at(moment):
        groups[str(record.card.get("value_area") or "-")].append(record)
    month = moment.strftime("%Y-%m")
    out = []
    for kind, records in sorted(groups.items()):
        if len(records) < _TYPE_MIN_CARDS:
            continue
        ages = [r.age_days(moment) or 0.0 for r in records]
        median = statistics.median(ages)
        if median <= float(sle):
            continue
        oldest = sorted(records, key=lambda r: -(r.age_days(moment) or 0.0))[:5]
        out.append(
            {
                "series": "type_aging",
                "rule": "median_over_sle",
                "week": moment.date().isoformat(),
                "episode_week": month,
                "value": round(median, 1),
                "centre": float(sle),
                "limit": float(sle),
                "provisional": False,
                "why": {
                    "type": kind,
                    "column": None,
                    "cards": [
                        {
                            "id": r.id,
                            "key": r.card.get("key"),
                            "title": r.card.get("title"),
                            "assignee_id": r.card.get("assignee_id"),
                            "age_days": round(r.age_days(moment) or 0.0, 1),
                        }
                        for r in oldest
                    ],
                },
            }
        )
    return out


def _plain(alert: dict[str, Any], board: dict[str, Any]) -> tuple[str, str]:
    """The notice without the AI (the same as the degradation alert's)."""
    if alert["series"] != "type_aging":
        return degraded.describe(alert, board)
    why = alert["why"]
    title = _(
        "{board}: cards of type {type} are getting old", board=board["name"], type=why["type"]
    )
    body = _(
        "Median age {value} days, above the SLE of {sle} days. Cards: {cards}.",
        value=texts.num(alert["value"]),
        sle=texts.num(alert["centre"]),
        cards=", ".join(str(c["key"]) for c in why["cards"]),
    )
    return title, body


def _link(board: dict[str, Any], series: str) -> str:
    product = board.get("product_id")
    prefix = f"/{product}" if product and product != PRODUCT_STANDALONE else ""
    return (
        f"{prefix}/metrics/{board['id']}?painel={ai_boards.ANOMALY_PANEL.get(series, 'principais')}"
    )


async def _seen(s: AsyncSession, board_id: str) -> set[str]:
    rows = await s.scalars(
        select(AiNote.data)
        .where(AiNote.board_id == board_id, AiNote.function == "anomaly")
        .order_by(AiNote.created_at.desc())
        .limit(_REMEMBER)
    )
    return {str((data or {}).get("episode")) for data in rows}


async def _tell_anomaly(
    s: AsyncSession, board: dict[str, Any], ctx: MetricsContext, alert: dict[str, Any]
) -> bool:
    """Explain one episode (or the plain text), keep the note, ring the bell. True: by the AI."""
    try:
        text = await ai_boards.explain_anomaly(s, board, ctx, alert)
    except ApiError as exc:
        log.info("ai.anomaly_without_ai reason=%s", exc.code)
        await s.rollback()
        text = None
    plain_title, plain_body = _plain(alert, board)
    title = (text or {}).get("headline") or plain_title
    if text:
        body = "\n\n".join(
            part for part in (text["explanation"], text["held_back"], text["look_first"]) if part
        )
    else:
        body = plain_body
    s.add(
        AiNote(
            product_id=board["product_id"],
            board_id=board["id"],
            function="anomaly",
            title=title[:300],
            body=body,
            data={
                "episode": _episode(alert),
                "signal": {k: v for k, v in alert.items() if k != "why"},
                "why": alert.get("why"),
                "ai": text is not None,
                **(
                    {k: text[k] for k in ("explanation", "held_back", "look_first")} if text else {}
                ),
            },
            model=(text or {}).get("model"),
            created_by=None,
            created_at=utcnow(),
        )
    )
    if board["product_id"] == PRODUCT_STANDALONE:
        for person in await degraded._recipients(s, alert):
            s.add(
                Notification(
                    user_id=person["id"],
                    product_id=PRODUCT_STANDALONE,
                    kind=KIND_ANOMALY,
                    title=title[:300],
                    body=body[:500],
                    link=_link(board, alert["series"]),
                    created_at=utcnow(),
                )
            )
    return text is not None


async def _anomalies(s: AsyncSession, board: dict[str, Any], now: str | None) -> int:
    ctx = await s.run_sync(lambda db: MetricsContext(db, board, now=now))
    alerts = [*xmr(ctx)["alerts"], *type_aging(ctx)]
    if not alerts:
        return 0
    seen = await _seen(s, board["id"])
    told = 0
    for alert in alerts:
        if _episode(alert) in seen:
            continue
        await _tell_anomaly(s, board, ctx, alert)
        seen.add(_episode(alert))
        told += 1
    await s.commit()
    return told


async def _weekly_due(s: AsyncSession, cfg: dict[str, Any], board_id: str, now: datetime) -> bool:
    tz = await s.run_sync(zone)
    local = now.astimezone(tz)
    weekly = cfg["weekly"]
    if local.weekday() != int(weekly.get("weekday", 0)) or local.hour < int(weekly.get("hour", 8)):
        return False
    last = await s.scalar(
        select(AiNote.created_at)
        .where(AiNote.board_id == board_id, AiNote.function == "weekly_summary")
        .order_by(AiNote.created_at.desc())
        .limit(1)
    )
    return last is None or str(last) < iso(now - timedelta(days=6))


async def _reader_locale(s: AsyncSession) -> str:
    """The automatic notes speak the language of the product's first master."""
    master = await s.scalar(
        select(User)
        .where(User.role == "master", User.is_active.is_(True))
        .order_by(User.created_at)
    )
    return texts.effective_locale((as_dict(master) or {}).get("locale"), "local")


async def ai_round(
    sessions: async_sessionmaker[AsyncSession], now: str | None = None
) -> dict[str, int]:
    """One round over every board. ``now`` exists for the tests."""
    told = {"weekly": 0, "anomaly": 0}
    moment = datetime.fromisoformat(now.replace("Z", "+00:00")) if now else datetime.now(UTC)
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
                set_current_product(str(board.get("product_id") or PRODUCT_STANDALONE))
                if not await is_flag_effective(s, service.FLAG):
                    continue
                cfg = await service.config(s)
                if not service.configured(cfg):
                    continue
                token = texts.set_locale(await _reader_locale(s))
                try:
                    if service.function_on(cfg, "weekly_summary") and await _weekly_due(
                        s, cfg, board["id"], moment
                    ):
                        try:
                            await ai_boards.weekly_summary(s, None, board)
                            told["weekly"] += 1
                        except ApiError as exc:
                            log.info("ai.weekly_skipped reason=%s", exc.code)
                            await s.rollback()
                    if service.function_on(cfg, "anomaly"):
                        told["anomaly"] += await _anomalies(s, board, now)
                finally:
                    texts.current_locale.reset(token)
    finally:
        set_current_product(previous)
    return told


async def ai_loop(sessions: async_sessionmaker[AsyncSession], interval_s: float) -> None:
    """Background task: one round every ``interval_s`` seconds until the app stops."""
    while True:
        try:
            told = await ai_round(sessions)
            if any(told.values()):
                log.info("ai.round weekly=%s anomaly=%s", told["weekly"], told["anomaly"])
            heartbeat.beat("ai_rounds")
        except asyncio.CancelledError:
            raise
        except Exception as exc:  # pragma: no cover - one bad round must not kill the loop
            log.exception("ai.round_failed")
            heartbeat.fail("ai_rounds", exc)
        await asyncio.sleep(interval_s)
