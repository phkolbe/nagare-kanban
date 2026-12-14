"""Agenda dos relatorios (NGK-121, Reports onda 3, decisoes R25, R32 e R33 de 29/11/2026).

Uma agenda emite sozinha um relatorio semanal (num dia da semana) ou mensal (num dia de 1 a
28), numa hora do fuso do produto. Cada rodada emite o **periodo fechado anterior** (a semana
de segunda a domingo, ou o mes inteiro) e avisa o dono no sino (``report_scheduled``).

Se o Nagare estava fora do ar na hora, a agenda emite **uma vez** quando ele volta, so a mais
recente das perdidas, com o periodo dela (R32). A rodada reserva a agenda antes de emitir
(``next_run_at`` vai para a proxima data numa atualizacao condicional), entao duas rodadas nunca
emitem a mesma vez.

A emissao roda como o dono: com o produto, o papel e a lingua dele, como numa requisicao. Se o
dono perdeu a permissao de emitir, ou o produto desligou os Reports, a vez e pulada e o motivo
fica em ``last_error`` (a agenda segue ativa; a proxima vez tenta de novo).
"""

from __future__ import annotations

import asyncio
import logging
from datetime import UTC, date, datetime, time, timedelta
from typing import Any
from zoneinfo import ZoneInfo

from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from .. import heartbeat, texts
from ..db import iso, parse_iso, utcnow
from ..deps import CurrentUser, check_flag
from ..errors import ApiError
from ..models import Notification, ReportSchedule, User, as_dict
from ..settings import zone
from ..tenancy import local_product, set_current_product
from ..texts import _
from .catalogo import check_reader, template_or_400
from .documento import resolve_period
from .emitidos import new_issue
from .modelos import ReportRequest

#: Under ``nagare``: the console format and the OTLP export to the collector (NGK-147).
log = logging.getLogger("nagare.reports.agenda")

__all__ = [
    "CADENCES",
    "KIND_SCHEDULED",
    "latest_run",
    "next_run",
    "owner_as_user",
    "run_due",
    "schedule_loop",
]

CADENCES = ("weekly", "monthly")
KIND_SCHEDULED = "report_scheduled"
#: o periodo que cada cadencia emite
_PERIOD = {"weekly": "week", "monthly": "month"}


# ---------------------------------------------------------------------------
# datas
# ---------------------------------------------------------------------------


def _at(day: date, hour: int, tz: ZoneInfo) -> datetime:
    return datetime.combine(day, time(hour, 0), tzinfo=tz).astimezone(UTC)


def _month_day(year: int, month: int, day: int) -> date:
    return date(year + (month - 1) // 12, (month - 1) % 12 + 1, day)


def next_run(
    cadence: str, weekday: int | None, day: int | None, hour: int, tz: ZoneInfo, after: datetime
) -> datetime:
    """A primeira vez da agenda estritamente depois de ``after`` (em UTC)."""
    local = after.astimezone(tz).date()
    if cadence == "weekly":
        candidate = local + timedelta(days=(int(weekday or 0) - local.weekday()) % 7)
        moment = _at(candidate, hour, tz)
        return moment if moment > after else _at(candidate + timedelta(days=7), hour, tz)
    candidate = _month_day(local.year, local.month, int(day or 1))
    moment = _at(candidate, hour, tz)
    if moment > after:
        return moment
    return _at(_month_day(local.year, local.month + 1, int(day or 1)), hour, tz)


def latest_run(
    cadence: str, weekday: int | None, day: int | None, hour: int, tz: ZoneInfo, moment: datetime
) -> datetime:
    """A vez mais recente da agenda ate ``moment`` inclusive (R32: so a ultima perdida sai)."""
    local = moment.astimezone(tz).date()
    if cadence == "weekly":
        candidate = local - timedelta(days=(local.weekday() - int(weekday or 0)) % 7)
        at = _at(candidate, hour, tz)
        return at if at <= moment else _at(candidate - timedelta(days=7), hour, tz)
    candidate = _month_day(local.year, local.month, int(day or 1))
    at = _at(candidate, hour, tz)
    if at <= moment:
        return at
    return _at(_month_day(local.year, local.month - 1, int(day or 1)), hour, tz)


# ---------------------------------------------------------------------------
# o dono, como numa requisicao
# ---------------------------------------------------------------------------


async def owner_as_user(s: AsyncSession, owner_id: str, product_id: str) -> CurrentUser:
    """O dono da agenda com o produto, o papel e a lingua dele, como o ``get_current_user``.

    Levanta :class:`ApiError` quando ele nao existe mais, foi desativado ou perdeu o produto.
    """
    row = await s.get(User, owner_id)
    if row is None or not row.is_active:
        raise ApiError("schedule_owner_inactive", "The schedule's owner is no longer active.", 409)
    data = as_dict(row) or {}
    user = CurrentUser(
        {k: data.get(k) for k in ("id", "email", "name", "role", "locale", "preferences")}
    )
    user["home_role"] = user["role"]
    user["product_id"], user["role"] = local_product(str(user["role"]), product_id)
    user["via"] = "local"
    return user


# ---------------------------------------------------------------------------
# a rodada
# ---------------------------------------------------------------------------


async def _claim(sessions: async_sessionmaker[AsyncSession], now: datetime) -> list[dict[str, Any]]:
    """As agendas vencidas, ja reservadas: ``next_run_at`` passa para a proxima vez."""
    claimed: list[dict[str, Any]] = []
    async with sessions() as s:
        due = (
            await s.scalars(
                select(ReportSchedule).where(
                    ReportSchedule.active.is_(True), ReportSchedule.next_run_at <= iso(now)
                )
            )
        ).all()
        for row in due:
            data = as_dict(row) or {}
            set_current_product(data["product_id"])
            tz = await s.run_sync(zone)
            args = (data["cadence"], data["weekday"], data["day"], int(data["hour"]), tz)
            run_at = latest_run(*args, now)
            following = next_run(*args, now)
            # Reserva: so quem ainda a ve vencida a leva (a outra rodada ja ve a proxima vez, no
            # futuro). Sem igualdade com o valor lido: o banco pode guardar fracao de segundo.
            result = await s.execute(
                update(ReportSchedule)
                .where(
                    ReportSchedule.id == data["id"],
                    ReportSchedule.active.is_(True),
                    ReportSchedule.next_run_at <= iso(now),
                )
                .values(next_run_at=iso(following))
            )
            if result.rowcount:
                claimed.append({**data, "run_at": run_at, "zone": tz})
        await s.commit()
    set_current_product(None)
    return claimed


async def _issue_one(s: AsyncSession, schedule: dict[str, Any]) -> str:
    """Emite a vez reservada; devolve o id do emitido."""
    user = await owner_as_user(s, schedule["owner_id"], schedule["product_id"])
    set_current_product(user["product_id"])
    texts.set_locale(texts.effective_locale(user.get("locale"), "local"))
    texts.set_via("local")
    if not user.has("issue_reports"):
        raise ApiError("schedule_owner_cannot_issue", "The owner can no longer issue reports.", 403)
    await check_flag(s, "reports")
    template = template_or_400(schedule["template"])
    check_reader(template, user)
    if template.flag != "reports":
        await check_flag(s, template.flag)
    run_day = schedule["run_at"].astimezone(schedule["zone"]).date()
    period = resolve_period(_PERIOD[schedule["cadence"]], today=run_day, zone=schedule["zone"])
    params = schedule.get("params") or {}
    request = ReportRequest(
        period=period,
        user=user,
        board_id=params.get("board_id"),
        project_id=params.get("project_id"),
        project_ids=list(params.get("project_ids") or []),
        column_id=params.get("column_id"),
    )
    document = await template.build(s, request)
    row = new_issue(document, issued_by=user["id"], schedule_id=schedule["id"])
    s.add(row)
    await s.flush()
    title = _("{code} {title} was issued", code=document["code"], title=document["title"])
    label = (document.get("period") or {}).get("label") or ""
    s.add(
        Notification(
            user_id=user["id"],
            product_id=user["product_id"],
            kind=KIND_SCHEDULED,
            title=title[:300],
            body=_("Scheduled report · {period}", period=label)[:500],
            link=f"/reports/issued/{row.id}",
            created_at=utcnow(),
        )
    )
    return str(row.id)


async def run_due(sessions: async_sessionmaker[AsyncSession], now: str | None = None) -> int:
    """Uma rodada: emite cada agenda vencida uma vez. Devolve quantas emitiram."""
    moment = parse_iso(now) if now else datetime.now(UTC)
    assert moment is not None
    issued = 0
    for schedule in await _claim(sessions, moment):
        locale_token = texts.current_locale.set(texts.current_locale.get())
        via_token = texts.current_via.set(texts.current_via.get())
        try:
            async with sessions() as s:
                try:
                    issue_id = await _issue_one(s, schedule)
                    values: dict[str, Any] = {"last_issue_id": issue_id, "last_error": None}
                    issued += 1
                except ApiError as exc:
                    await s.rollback()
                    issue_id = None
                    values = {"last_error": f"{exc.code}: {exc.message}"[:300]}
                values["last_run_at"] = iso(moment)
                await s.execute(
                    update(ReportSchedule)
                    .where(ReportSchedule.id == schedule["id"])
                    .values(**values)
                )
                await s.commit()
        finally:
            texts.current_locale.reset(locale_token)
            texts.current_via.reset(via_token)
            set_current_product(None)
    return issued


async def schedule_loop(sessions: async_sessionmaker[AsyncSession], interval_s: float) -> None:
    """Tarefa de fundo: confere as agendas a cada ``interval_s`` segundos."""
    while True:
        try:
            issued = await run_due(sessions)
            if issued:
                log.info("agenda.round issued=%s", issued)
            heartbeat.beat("report_schedules")
        except asyncio.CancelledError:
            raise
        except Exception as exc:  # pragma: no cover - uma rodada ruim nao pode matar o laco
            log.exception("agenda.round_failed")
            heartbeat.fail("report_schedules", exc)
        await asyncio.sleep(interval_s)
