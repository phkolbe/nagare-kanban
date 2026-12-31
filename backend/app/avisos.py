"""Avisos do sino sobre cartoes (NGK-126, decisoes R26-R31 do Paulo, 29/11/2026).

Tres tipos, todos so para cartoes dos quadros operacionais do Nagare sozinho (R27), onde o
sino existe; os quadros dos produtos da Pampufa (modulo Tarefas) nao geram aviso:

``card_blocked``
    Alguem bloqueou o cartao: avisa o responsavel; sem responsavel (ou com um inativo), o
    master e os administradores (R28). Quem bloqueou nunca e avisado do proprio bloqueio.
``card_over_sle``
    O cartao comprometido e nao entregue passou do SLE do quadro, contando a idade desde o
    primeiro compromisso, como o selo e o SLE do quadro (NGK-132, 06/12/2026; ate entao, desde a
    criacao, R31). Uma vez por cartao (``card_sle_notices``); os que ja tinham
    passado quando o aviso entrou no ar ficaram marcados sem aviso pela migracao (R30). Quem
    recebe: como no bloqueio. A conferencia e um laco no ``lifespan`` (:func:`sle_loop`).
``comment_mention``
    ``@Nome`` num comentario, escolhido na lista da tela (R29): a tela manda os ids escolhidos
    e so e avisado quem tem o ``@Nome`` no texto. Quem escreveu nao se avisa.
``wip_exceeded``
    Um cartao entrou acima de um limite de WIP (coluna, grupo ou fluxo) com ``wip_policy =
    signal`` (DV4, NGK-132): avisa o master, os administradores e o responsavel pelo cartao,
    nunca quem moveu (Paulo, 06/12/2026). Um aviso por episodio: so o movimento que tira o
    limite do normal avisa; os seguintes, com o limite ainda estourado, nao.
``project_resumed``
    O projeto saiu da espera (NGK-245, OH5, 28/12/2026). Durante a espera os cartoes dele nao
    geram ``card_over_sle``; na volta sai um aviso so, com os que passaram do SLE nesse tempo,
    para o dono do projeto, o master e os administradores. Eles ficam marcados como avisados e
    nao geram depois o aviso individual (nem o ``sle_breached`` das assinaturas). Sem nenhum
    atrasado, nao ha aviso. O link e a pagina do projeto.

O titulo e o texto saem na lingua de quem recebe (a escolhida, senao o padrao do login local).
O link e a pagina do cartao no Nagare sozinho (``/card/<chave>``, sob ``/nagare/kanban``).

Limpeza dos lidos (NGK-130, R44 e R45 do Paulo, 30/11/2026), para todos os tipos de aviso: o
lido ha mais de ``NAGARE_AVISOS_LIDOS_DIAS`` dias (30) e apagado por :func:`purge_read`, num
laco proprio (:func:`purge_loop`, a cada ``NAGARE_AVISOS_LIMPEZA_INTERVALO`` segundos, 1 hora);
o nao lido nunca e apagado e nao ha limite de avisos por pessoa.
"""

from __future__ import annotations

import asyncio
import logging
from collections.abc import Callable, Iterable
from datetime import timedelta
from typing import Any

from sqlalchemy import Select, delete, or_, select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from . import heartbeat, texts
from .db import iso, parse_iso, seconds_between, utcnow
from .devops import outbound
from .models import (
    PRODUCT_STANDALONE,
    Board,
    Card,
    CardSleNotice,
    Notification,
    Project,
    User,
    as_dict,
)
from .on_hold import ON_HOLD
from .texts import _, _n

#: Under ``nagare``: the console format and the OTLP export to the collector (NGK-147).
log = logging.getLogger("nagare.avisos")

__all__ = [
    "KIND_BLOCKED",
    "KIND_MENTION",
    "KIND_OVER_SLE",
    "KIND_PROJECT_RESUMED",
    "KIND_WIP_EXCEEDED",
    "check_sle",
    "notify_blocked",
    "notify_mentions",
    "notify_project_resumed",
    "notify_wip_exceeded",
    "purge_loop",
    "purge_read",
    "sle_loop",
]

KIND_BLOCKED = "card_blocked"
KIND_OVER_SLE = "card_over_sle"
KIND_MENTION = "comment_mention"
KIND_WIP_EXCEEDED = "wip_exceeded"
KIND_PROJECT_RESUMED = "project_resumed"

#: Quantas chaves de cartao cabem no texto do aviso da volta; o resto vira "e mais N".
RESUMED_KEYS = 12

#: Quem gerencia o quadro do Nagare sozinho e recebe o aviso do cartao sem responsavel (R28).
MANAGER_ROLES = ("master", "administrator")
#: Papeis que nao sao pessoas lendo o quadro: nunca recebem aviso.
_NOT_PEOPLE = ("system", "simulator")


def _counts(board: dict[str, Any] | None, card: dict[str, Any]) -> bool:
    """O cartao e de um quadro operacional do Nagare sozinho (R27)?"""
    if card.get("product_id", PRODUCT_STANDALONE) != PRODUCT_STANDALONE:
        return False
    return board is None or board.get("kind", "operational") == "operational"


def _link(card: dict[str, Any]) -> str:
    return f"/card/{card['key']}"


async def _people(s: AsyncSession, ids: Iterable[str]) -> list[dict[str, Any]]:
    wanted = [i for i in dict.fromkeys(ids) if i]
    if not wanted:
        return []
    rows = await s.scalars(
        select(User).where(
            User.id.in_(wanted), User.is_active.is_(True), User.role.not_in(_NOT_PEOPLE)
        )
    )
    return [as_dict(u) or {} for u in rows]


async def _managers(s: AsyncSession) -> list[dict[str, Any]]:
    rows = await s.scalars(
        select(User)
        .where(User.is_active.is_(True), User.role.in_(MANAGER_ROLES))
        .order_by(User.name, User.email)
    )
    return [as_dict(u) or {} for u in rows]


async def _owner_or_managers(s: AsyncSession, assignee_id: str | None) -> list[dict[str, Any]]:
    """O responsavel ativo; sem ele, quem gerencia (R28)."""
    owner = await _people(s, [assignee_id] if assignee_id else [])
    return owner or await _managers(s)


def _in_locale(person: dict[str, Any], build: Callable[[], str]) -> str:
    """``build()`` na lingua da pessoa que recebe o aviso."""
    token = texts.set_locale(texts.effective_locale(person.get("locale"), "local"))
    try:
        return build()
    finally:
        texts.current_locale.reset(token)


def _send(
    s: AsyncSession,
    recipients: Iterable[dict[str, Any]],
    *,
    kind: str,
    card: dict[str, Any] | None = None,
    title: Callable[[], str],
    body: Callable[[], str] | None = None,
    skip: str | None = None,
    link: str | None = None,
) -> int:
    sent: set[str] = set()
    for person in recipients:
        pid = person.get("id")
        if not pid or pid == skip or pid in sent:
            continue
        sent.add(pid)
        s.add(
            Notification(
                user_id=pid,
                product_id=PRODUCT_STANDALONE,
                kind=kind,
                title=_in_locale(person, title)[:300],
                body=_in_locale(person, body)[:500] if body else None,
                link=link or (_link(card) if card else None),
                created_at=utcnow(),
            )
        )
    return len(sent)


async def notify_blocked(
    s: AsyncSession,
    card: dict[str, Any],
    board: dict[str, Any] | None,
    actor: dict[str, Any],
    reason: str,
) -> int:
    """Aviso de cartao bloqueado, na transacao de quem bloqueou."""
    if not _counts(board, card):
        return 0
    recipients = await _owner_or_managers(s, card.get("assignee_id"))
    who = actor.get("name") or actor.get("email") or "?"
    return _send(
        s,
        recipients,
        kind=KIND_BLOCKED,
        card=card,
        title=lambda: _("{key} was blocked by {name}", key=card["key"], name=who),
        body=lambda: _("{title} — reason: {reason}", title=card["title"], reason=reason),
        skip=actor.get("id"),
    )


async def notify_mentions(
    s: AsyncSession,
    card: dict[str, Any],
    board: dict[str, Any] | None,
    actor: dict[str, Any],
    comment: str,
    mention_ids: Iterable[str],
) -> int:
    """Aviso de mencao: so quem a tela mandou e tem o ``@Nome`` no texto (R29)."""
    if not _counts(board, card):
        return 0
    people = [
        p for p in await _people(s, mention_ids) if p.get("name") and f"@{p['name']}" in comment
    ]
    who = actor.get("name") or actor.get("email") or "?"
    return _send(
        s,
        people,
        kind=KIND_MENTION,
        card=card,
        title=lambda: _("{name} mentioned you on {key}", name=who, key=card["key"]),
        body=lambda: comment[:300],
        skip=actor.get("id"),
    )


async def notify_wip_exceeded(
    s: AsyncSession,
    card: dict[str, Any],
    board: dict[str, Any] | None,
    actor: dict[str, Any],
    breach: dict[str, Any],
) -> int:
    """Aviso de WIP estourado (DV4): master, administradores e o responsavel, menos quem moveu."""
    if not _counts(board, card):
        return 0
    recipients = await _managers(s) + await _people(
        s, [card["assignee_id"]] if card.get("assignee_id") else []
    )
    who = actor.get("name") or actor.get("email") or "?"
    scope = breach.get("scope")
    name, count, maximum = breach.get("name") or "?", breach.get("count"), breach.get("max")

    def title() -> str:
        if scope == "group":
            return _(
                "Group {name} is over its WIP limit ({count}/{max})",
                name=name,
                count=count,
                max=maximum,
            )
        if scope == "flow":
            return _(
                "The flow of {name} is over its WIP limit ({count}/{max})",
                name=name,
                count=count,
                max=maximum,
            )
        return _(
            "{name} is over its WIP limit ({count}/{max})", name=name, count=count, max=maximum
        )

    return _send(
        s,
        recipients,
        kind=KIND_WIP_EXCEEDED,
        card=card,
        title=title,
        body=lambda: _(
            "{key} entered over the limit, moved by {name} — {title}",
            key=card["key"],
            name=who,
            title=card.get("title") or "",
        ),
        skip=actor.get("id"),
    )


def _unnoticed() -> Select[Any]:
    """Os cartoes comprometidos e abertos que ainda nao tiveram aviso de SLE."""
    return (
        select(
            Card.id,
            Card.key,
            Card.title,
            Card.committed_at,
            Card.assignee_id,
            Card.board_id,
            Card.project_id,
            Card.product_id,
            Card.service_class,
            Board.name.label("board_name"),
            Board.sle_days,
        )
        .join(Board, Board.id == Card.board_id)
        .outerjoin(CardSleNotice, CardSleNotice.card_id == Card.id)
        .where(
            Card.product_id == PRODUCT_STANDALONE,
            Board.kind == "operational",
            Board.archived.is_(False),
            Card.archived.is_(False),
            Card.committed_at.is_not(None),
            Card.delivered_at.is_(None),
            Board.sle_days.is_not(None),
            CardSleNotice.card_id.is_(None),
        )
    )


def _over_sle(row: Any, moment: str) -> bool:
    # NGK-132: from the first commitment (never rewritten), like the badge.
    age = seconds_between(row.committed_at, moment)
    return age is not None and age > int(row.sle_days) * 86_400


async def notify_project_resumed(s: AsyncSession, project: dict[str, Any], moment: str) -> int:
    """O projeto saiu da espera (OH5): um aviso com os que passaram do SLE nela. Na transacao
    de quem mudou a situacao; devolve quantos cartoes entraram no resumo."""
    if project.get("product_id", PRODUCT_STANDALONE) != PRODUCT_STANDALONE:
        return 0
    rows = (
        await s.execute(
            _unnoticed()
            .where(Card.project_id == project["id"])
            .order_by(Card.committed_at, Card.key)
        )
    ).all()
    late = [row for row in rows if _over_sle(row, moment)]
    if not late:
        return 0
    for row in late:
        s.add(CardSleNotice(card_id=row.id, notified_at=moment))
    owner_id = project.get("owner_id")
    recipients = await _people(s, [owner_id] if owner_id else []) + await _managers(s)
    keys = ", ".join(row.key for row in late[:RESUMED_KEYS])
    rest = len(late) - RESUMED_KEYS

    def body() -> str:
        return _("{keys} and {n} more", keys=keys, n=rest) if rest > 0 else keys

    _send(
        s,
        recipients,
        kind=KIND_PROJECT_RESUMED,
        title=lambda: _n(
            "{name} is off hold: {n} card passed the board's SLE meanwhile",
            "{name} is off hold: {n} cards passed the board's SLE meanwhile",
            len(late),
        ).format(name=project["name"], n=len(late)),
        body=body,
        link=f"/projects/{project['id']}",
    )
    return len(late)


async def check_sle(sessions: async_sessionmaker[AsyncSession], now: str | None = None) -> int:
    """Uma rodada: avisa cada cartao que passou do SLE desde a ultima (R26, R30, R31).

    Os de projeto em espera ficam de fora ate ele voltar (:func:`notify_project_resumed`).
    Devolve quantos cartoes foram avisados. ``now`` existe para os testes.
    """
    moment = now or utcnow()
    async with sessions() as s:
        rows = (
            await s.execute(
                _unnoticed()
                .outerjoin(Project, Project.id == Card.project_id)
                .where(or_(Card.project_id.is_(None), Project.status != ON_HOLD))
            )
        ).all()
        noticed = 0
        managers: list[dict[str, Any]] | None = None
        for row in rows:
            if not _over_sle(row, moment):
                continue
            s.add(CardSleNotice(card_id=row.id, notified_at=moment))
            card = {"key": row.key, "title": row.title}
            owner = await _people(s, [row.assignee_id] if row.assignee_id else [])
            if not owner:
                if managers is None:
                    managers = await _managers(s)
                owner = managers
            days = int(row.sle_days)
            _send(
                s,
                owner,
                kind=KIND_OVER_SLE,
                card=card,
                title=lambda key=row.key, d=days: _(
                    "{key} passed the board's SLE ({days} days)", key=key, days=d
                ),
                body=lambda t=row.title: t,
            )
            # NGK-133: the subscriptions hear it too (devops_outbound).
            await outbound.sle_breached(
                s,
                {
                    "id": row.id,
                    "key": row.key,
                    "title": row.title,
                    "board_id": row.board_id,
                    "project_id": row.project_id,
                    "product_id": row.product_id,
                    "service_class": row.service_class,
                },
                {"id": row.board_id, "name": row.board_name},
                days,
                moment,
            )
            noticed += 1
        await s.commit()
    return noticed


async def sle_loop(sessions: async_sessionmaker[AsyncSession], interval_s: float) -> None:
    """Tarefa de fundo: confere o SLE a cada ``interval_s`` segundos ate o app parar."""
    while True:
        try:
            noticed = await check_sle(sessions)
            if noticed:
                log.info("avisos.sle_round noticed=%s", noticed)
            heartbeat.beat("sle_notices")
        except asyncio.CancelledError:
            raise
        except Exception as exc:  # pragma: no cover - uma rodada ruim nao pode matar o laco
            log.exception("avisos.sle_round_failed")
            heartbeat.fail("sle_notices", exc)
        await asyncio.sleep(interval_s)


async def purge_read(
    sessions: async_sessionmaker[AsyncSession], days: int, now: str | None = None
) -> int:
    """Apaga os avisos lidos ha mais de ``days`` dias (R44); devolve quantos.

    So olha o ``read_at``: o nao lido fica para sempre e nao ha limite por pessoa (R45).
    ``now`` existe para os testes.
    """
    moment = parse_iso(now or utcnow())
    assert moment is not None
    cutoff = iso(moment - timedelta(days=days))
    async with sessions() as s:
        result = await s.execute(
            delete(Notification).where(
                Notification.read_at.is_not(None), Notification.read_at < cutoff
            )
        )
        await s.commit()
    return int(getattr(result, "rowcount", 0) or 0)


async def purge_loop(
    sessions: async_sessionmaker[AsyncSession], days: int, interval_s: float
) -> None:
    """Tarefa de fundo: apaga os avisos lidos antigos a cada ``interval_s`` segundos."""
    while True:
        try:
            purged = await purge_read(sessions, days)
            if purged:
                log.info("avisos.purge_round purged=%s days=%s", purged, days)
            heartbeat.beat("notice_purge")
        except asyncio.CancelledError:
            raise
        except Exception as exc:  # pragma: no cover - uma rodada ruim nao pode matar o laco
            log.exception("avisos.purge_round_failed")
            heartbeat.fail("notice_purge", exc)
        await asyncio.sleep(interval_s)
