"""Cancel a card with a reason and open a new one from it (PPLAT-568, 24/12/2026).

Paulo's rules (decisoes-nagare §34):

* **A card never goes back.** A cancelled card stays cancelled, with who, when and why;
  "opening it again" creates **another** card, linked to it and carrying everything needed
  to understand it alone (:func:`reopen_card`).
* **The reason comes from a list**; the text is asked with ``other`` and for every card with
  a court deadline (:func:`is_judicial`), which also needs an explicit confirmation.
* **A providência and its card are one thing**: cancelling either cancels the other. The
  webhook keeps its old name (``cartao.arquivado``) and gains ``cancelado``; a Pampufa that
  does not know the field discards the providência, as before.

The exit itself (``exit_kind``, *discarded* before the commitment point and *aborted* after
it) is the NGK-150's and is the same in the standalone Nagare, where nothing else changes.
"""

from __future__ import annotations

from datetime import UTC
from typing import Any

from kawa.model import exit_kind
from pampufa_sdk.calendario import FUSO
from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession

from .db import advisory_lock, new_id, parse_iso, utcnow
from .devops import outbound
from .errors import BadRequest, Conflict
from .models import (
    PRODUCT_STANDALONE,
    Board,
    BoardColumn,
    Card,
    CardEvent,
    CardTask,
    Comment,
    ExternalRef,
    ProductLink,
    Project,
    User,
    as_dict,
)
from .pampufa import enqueue_webhook
from .settings import zone as settings_zone
from .upstream import OTHER, product_reasons, reason_label

__all__ = [
    "NOTE_MAX",
    "cancel_card",
    "cancelled_cards",
    "exit_details",
    "is_cancelled",
    "is_judicial",
    "previous_and_next",
    "refuse_archive",
    "refuse_restore",
    "reopen_card",
    "target_board",
]

#: ``cards.exit_note``.
NOTE_MAX = 500
#: How many cancelled cards the board's list brings, newest first.
LIST_LIMIT = 300

#: The providências that guard a court deadline. The Pampufa says it on the card
#: (``custom_fields.pampufa.prazo_judicial``); these are for the cards created before.
_JUDICIAL_KINDS = ("publicacao_a_analisar", "intimacao_pendente", "distribuicao_defensoria")
_JUDICIAL_PREFIXES = ("publicacoes_", "andamentos_", "defensoria_")

#: What a new card inherits from the cancelled one.
_INHERITED = (
    "title",
    "service_class",
    "assignee_id",
    "requester",
    "size",
    "value_area",
    "demand_type",
    "due_date",
    "tags",
    "case_id",
    "case_label",
    "case_url",
    "client_id",
    "client_name",
    "cod_value",
    "cod_urgency",
    "cod_weekly",
)
#: The tag of a providência whose cause vanished: the new card is about it being back.
_TAG_RESOLVED = "resolvido-na-origem"


def _pampufa(card: dict[str, Any]) -> dict[str, Any]:
    fields = card.get("custom_fields") or {}
    return dict(fields.get("pampufa") or {}) if isinstance(fields, dict) else {}


def is_judicial(card: dict[str, Any]) -> bool:
    """The card stands for a providência that guards a court deadline."""
    origin = _pampufa(card)
    if "prazo_judicial" in origin:
        return bool(origin["prazo_judicial"])
    kind = str(origin.get("tipo") or "")
    return kind in _JUDICIAL_KINDS or kind.startswith(_JUDICIAL_PREFIXES)


def is_cancelled(card: dict[str, Any]) -> bool:
    return bool(card.get("archived")) and bool(card.get("exit_kind"))


def _in_product(card: dict[str, Any]) -> bool:
    return str(card.get("product_id") or PRODUCT_STANDALONE) != PRODUCT_STANDALONE


# ---------------------------------------------------------------------------
# cancel
# ---------------------------------------------------------------------------


async def _checked_reason(s: AsyncSession, product_id: str, key: str) -> str:
    reasons = {r["key"]: r for r in await product_reasons(s, product_id)}
    reason = reasons.get(key)
    if reason is None or reason["archived"]:
        raise BadRequest(
            f"“{key}” is not a discard reason of this product.",
            code="invalid_discard_reason",
            details={
                "reason": key,
                "allowed": [k for k, r in reasons.items() if not r["archived"]],
            },
        )
    return key


async def reason_name(s: AsyncSession, product_id: str, key: str | None) -> str:
    for reason in await product_reasons(s, product_id):
        if reason["key"] == key:
            return reason_label(key, reason["name"])
    return reason_label(key)


async def cancel_card(
    s: AsyncSession,
    row: dict[str, Any],
    *,
    reason: str,
    note: str | None,
    actor_id: str | None,
    confirmed: bool = False,
    from_pampufa: bool = False,
) -> None:
    """Take ``row`` off the board with a reason (no commit).

    ``from_pampufa``: the providência was cancelled there, where the rules were already
    checked; nothing is refused and no webhook goes back.
    """
    from .integration import close_card
    from .routers.cards import record_event

    if row.get("archived"):
        raise Conflict("card_archived", "The card is already out of the board.", {"id": row["id"]})
    if row.get("delivered_at"):
        raise Conflict(
            "card_delivered",
            "A delivered card is not discarded: archive it instead.",
            {"id": row["id"]},
        )
    note = " ".join((note or "").split())[:NOTE_MAX] or None
    product_id = str(row["product_id"])
    if not from_pampufa:
        await _checked_reason(s, product_id, reason)
        if reason == OTHER and not note:
            raise BadRequest("Say why in a few words.", code="discard_note_required")
        if _in_product(row) and is_judicial(row):
            if not note:
                raise BadRequest(
                    "This card guards a court deadline: say why it is being cancelled.",
                    code="discard_note_required",
                    details={"judicial": True},
                )
            if not confirmed:
                raise Conflict(
                    "judicial_confirmation_required",
                    "This card guards a court deadline: confirm the cancellation.",
                    {"id": row["id"], "due_date": row.get("due_date")},
                )
    kind = exit_kind(committed=bool(row.get("committed_at")))
    now = utcnow()
    await s.execute(
        update(Card)
        .where(Card.id == row["id"])
        .values(
            archived=True,
            exit_kind=kind,
            exit_reason=reason,
            exit_note=note,
            exited_at=now,
            exited_by=actor_id,
        )
    )
    record_event(
        s,
        row,
        "archived",
        actor_id=actor_id,
        field=kind,
        old_value=reason,
        new_value=note,
        at=now,
    )
    await outbound.card_updated(s, row["id"], at=now)
    actor = await s.get(User, actor_id) if actor_id else None
    await close_card(
        s,
        row,
        delivered=False,
        notify=not from_pampufa,
        cancelled={
            "motivo": reason,
            "motivo_nome": await reason_name(s, product_id, reason),
            "nota": note,
            "por": (
                {"sub": actor.external_subject, "nome": actor.name} if actor is not None else None
            ),
        },
    )


def refuse_archive(row: dict[str, Any]) -> None:
    """A court deadline does not leave the board without a reason (products only)."""
    if _in_product(row) and not row.get("delivered_at") and is_judicial(row):
        raise Conflict(
            "judicial_needs_cancel",
            "This card guards a court deadline: cancel it, saying why, instead of archiving.",
            {"id": row["id"], "due_date": row.get("due_date")},
        )


def refuse_restore(row: dict[str, Any]) -> None:
    """In the products a card that left undelivered never goes back: open a new one from it."""
    if _in_product(row) and not row.get("delivered_at"):
        raise Conflict(
            "card_never_goes_back",
            "A card that left the board does not go back: open a new one from it.",
            {"id": row["id"], "cancelled": bool(row.get("exit_kind"))},
        )


# ---------------------------------------------------------------------------
# reading
# ---------------------------------------------------------------------------


def _brief(card: Card | None) -> dict[str, Any] | None:
    if card is None:
        return None
    return {
        "id": card.id,
        "key": card.key,
        "title": card.title,
        "archived": bool(card.archived),
        "exit_kind": card.exit_kind,
        "delivered_at": card.delivered_at,
    }


async def _refuse_migrated(s: AsyncSession, row: dict[str, Any]) -> None:
    """A swap of flow recreated the card on another board: that one is the open one."""
    new_key = await s.scalar(
        select(CardEvent.new_value).where(
            CardEvent.event_type == "updated",
            CardEvent.field == "migrated_from",
            CardEvent.old_value == row["key"],
        )
    )
    if new_key and not row.get("exit_kind"):
        raise Conflict(
            "card_was_recreated",
            f"This card was recreated as {new_key} when the product's flow changed.",
            {"id": row["id"], "key": new_key},
        )


async def target_board(s: AsyncSession, row: dict[str, Any]) -> dict[str, Any]:
    """Where a card opened again is born: its board, or the product's current one."""
    board = as_dict(await s.get(Board, row["board_id"])) or {}
    if board.get("read_only") or board.get("archived"):
        link = await s.get(ProductLink, row["product_id"])
        current = as_dict(await s.get(Board, link.board_id)) if link is not None else None
        return current or board
    return board


async def _next(s: AsyncSession, card_id: str) -> Card | None:
    return await s.scalar(
        select(Card)
        .where(Card.previous_card_id == card_id)
        .order_by(Card.created_at, Card.id)
        .limit(1)
    )


async def previous_and_next(s: AsyncSession, row: dict[str, Any]) -> dict[str, Any]:
    """The cancelled card this one continues, and the one opened from it."""
    previous = await s.get(Card, row["previous_card_id"]) if row.get("previous_card_id") else None
    return {
        "previous_card": _brief(previous),
        "next_card": _brief(await _next(s, row["id"])) if row.get("archived") else None,
    }


async def exit_details(s: AsyncSession, row: dict[str, Any]) -> dict[str, Any] | None:
    """Why, who and when, with the names the screens show."""
    if not row.get("exit_kind"):
        return None
    who = await s.get(User, row["exited_by"]) if row.get("exited_by") else None
    return {
        "kind": row["exit_kind"],
        "reason": row.get("exit_reason"),
        "reason_name": await reason_name(s, str(row["product_id"]), row.get("exit_reason")),
        "note": row.get("exit_note"),
        "at": row.get("exited_at"),
        "by": who.name if who is not None else None,
    }


async def cancelled_cards(s: AsyncSession, board: dict[str, Any]) -> dict[str, Any]:
    """The board's cancelled cards, newest first."""
    rows = (
        await s.execute(
            select(Card, BoardColumn.name, User.name)
            .join(BoardColumn, BoardColumn.id == Card.column_id)
            .outerjoin(User, User.id == Card.exited_by)
            .where(
                Card.board_id == board["id"],
                Card.archived.is_(True),
                Card.exit_kind.is_not(None),
            )
            .order_by(Card.exited_at.desc(), Card.id.desc())
            .limit(LIST_LIMIT)
        )
    ).all()
    names = {
        r["key"]: reason_label(r["key"], r["name"])
        for r in await product_reasons(s, str(board["product_id"]))
    }
    ids = [card.id for card, _column, _by in rows]
    after: dict[str, Card] = {}
    if ids:
        for card in await s.scalars(
            select(Card).where(Card.previous_card_id.in_(ids)).order_by(Card.created_at, Card.id)
        ):
            after.setdefault(str(card.previous_card_id), card)
    items = [
        {
            "id": card.id,
            "key": card.key,
            "title": card.title,
            "column_name": column,
            "due_date": card.due_date,
            "exit_kind": card.exit_kind,
            "reason": card.exit_reason,
            "reason_name": names.get(card.exit_reason or "") or reason_label(card.exit_reason),
            "note": card.exit_note,
            "at": card.exited_at,
            "by": by,
            "next_card": _brief(after.get(card.id)),
        }
        for card, column, by in rows
    ]
    return {"items": items, "total": len(items)}


# ---------------------------------------------------------------------------
# open a new card from a cancelled one
# ---------------------------------------------------------------------------


async def _when(s: AsyncSession, instant: str | None) -> str:
    moment = parse_iso(instant) if instant else None
    if moment is None:
        return "data não registrada"
    zone = await s.run_sync(settings_zone)
    if zone.key == "UTC":
        # Nobody configured one: the products say the time as the rest of the Pampufa does.
        zone = FUSO
    local = (moment if moment.tzinfo else moment.replace(tzinfo=UTC)).astimezone(zone)
    return f"{local:%d/%m/%Y}, às {local:%H:%M}"


def _day(value: str) -> str:
    year, month, day = str(value)[:10].split("-")
    return f"{day}/{month}/{year}"


async def _context(s: AsyncSession, row: dict[str, Any], user: dict[str, Any], now: str) -> str:
    """What the new card says about the one it continues, so nobody needs to open that one."""
    column = await s.get(BoardColumn, row["column_id"])
    assignee = await s.get(User, row["assignee_id"]) if row.get("assignee_id") else None
    who = str(user.get("name") or "")
    lines = [
        f"Aberta de novo em {await _when(s, now)}{f', por {who}' if who else ''}, "
        f"a partir da tarefa {row['key']}, que saiu do quadro."
    ]
    details = await exit_details(s, row)
    if details is not None:
        by = f", por {details['by']}" if details["by"] else ""
        lines.append(f"A {row['key']} foi cancelada em {await _when(s, details['at'])}{by}.")
        text = f": {details['note']}" if details["note"] else ""
        lines.append(f"Motivo do cancelamento: {details['reason_name']}{text}")
    where = [f"estava em “{column.name}”"] if column is not None else []
    if row.get("due_date"):
        where.append(f"prazo {_day(row['due_date'])}")
    if assignee is not None:
        where.append(f"com {assignee.name}")
    if where:
        lines.append(f"Quando saiu: {', '.join(where)}.")
    before = str(row.get("description") or "").strip()
    if before:
        lines.append(f"O que dizia a {row['key']}:\n\n{before}")
    return "\n\n".join(lines)


async def _copy_tasks(s: AsyncSession, from_id: str, to_id: str, now: str) -> None:
    """The checklist goes along, with what was already done marked."""
    for task in await s.scalars(
        select(CardTask).where(CardTask.card_id == from_id).order_by(CardTask.position, CardTask.id)
    ):
        s.add(
            CardTask(
                id=new_id(),
                card_id=to_id,
                title=task.title,
                is_done=task.is_done,
                assignee_id=task.assignee_id,
                position=task.position,
                created_at=now,
                completed_at=task.completed_at,
            )
        )


async def reopen_card(
    s: AsyncSession,
    row: dict[str, Any],
    user: dict[str, Any],
) -> tuple[dict[str, Any], bool]:
    """``(card, created)``: the new card opened from one that left the board (no commit).

    Asking twice answers the same new card. A providência gets a new one too, with the id
    created here: the Pampufa records it when the webhook arrives. A card mirrored from
    another service (the steps of an SR Adv folder) hands its reference to the new one.
    """
    from .integration import _insert_card, card_url
    from .routers.boards import canonical_columns
    from .routers.cards import record_event

    if not _in_product(row):
        raise Conflict(
            "restore_instead", "Restore the card: it goes back to its column.", {"id": row["id"]}
        )
    if not row.get("archived") or row.get("delivered_at"):
        raise Conflict(
            "card_not_cancelled",
            "Only a card that left the board undelivered is opened again.",
            {"id": row["id"]},
        )
    await advisory_lock(s, "reopen-card", row["id"])
    after = await _next(s, row["id"])
    if after is not None:
        return as_dict(after) or {}, False
    await _refuse_migrated(s, row)

    board = await target_board(s, row)
    columns = [c for c in await canonical_columns(s, board["id"]) if c.get("kind") != "envelope"]
    if not columns:
        raise Conflict("board_has_no_columns", "The board has no columns.", {"id": board["id"]})
    project = as_dict(await s.get(Project, row["project_id"])) if row.get("project_id") else None
    now = utcnow()
    actor_id = user.get("id")

    ref = as_dict(
        await s.scalar(
            select(ExternalRef)
            .where(ExternalRef.card_id == row["id"])
            .order_by(ExternalRef.created_at.desc())
            .limit(1)
        )
    )
    providencia = ref is not None and ref["source"] == "pampufa"
    new_ref = new_id()
    custom = dict(row.get("custom_fields") or {})
    if providencia:
        custom["pampufa"] = {**_pampufa(row), "providencia_id": new_ref}
    fields = {name: row.get(name) for name in _INHERITED}
    context = await _context(s, row, user, now)
    # The service that keeps the card owns its description: the context goes as a comment.
    mirrored = ref is not None and not providencia
    fields["tags"] = [t for t in fields["tags"] or [] if t != _TAG_RESOLVED]
    card = await _insert_card(
        s,
        board=board,
        project=project,
        key_prefix=str(row["key"]).rsplit("-", 1)[0],
        column=columns[0],
        fields={
            **fields,
            "description": row.get("description") if mirrored else context,
            "custom_fields": custom,
            "previous_card_id": row["id"],
        },
        actor_id=actor_id,
        note=f"Aberta de novo a partir de {row['key']}",
        at=now,
    )
    await _copy_tasks(s, row["id"], card["id"], now)
    if mirrored:
        s.add(
            Comment(
                id=new_id(), card_id=card["id"], author_id=actor_id, body=context, created_at=now
            )
        )
    record_event(
        s, card, "updated", actor_id=actor_id, field="opened_from", new_value=row["key"], at=now
    )
    record_event(
        s, row, "updated", actor_id=actor_id, field="opened_again", new_value=card["key"], at=now
    )
    if providencia and ref is not None:
        s.add(
            ExternalRef(
                id=new_id(),
                card_id=card["id"],
                product_id=ref["product_id"],
                source=ref["source"],
                external_id=new_ref,
                service=ref["service"],
                kind=ref["kind"],
                url=ref["url"],
                state="open",
                created_at=now,
            )
        )
        await s.flush()
        await _tell_reopened(s, ref, row, card, user, card_url(card), new_ref, now)
    elif ref is not None:
        await s.execute(
            update(ExternalRef)
            .where(ExternalRef.id == ref["id"])
            .values(card_id=card["id"], state="open", closed_at=None)
        )
    await s.flush()
    return card, True


async def _tell_reopened(
    s: AsyncSession,
    ref: dict[str, Any],
    row: dict[str, Any],
    card: dict[str, Any],
    user: dict[str, Any],
    url: str,
    providencia_id: str,
    now: str,
) -> None:
    from .pampufa import EVENT_REOPENED

    who = await s.get(User, user["id"]) if user.get("id") else None
    await enqueue_webhook(
        s,
        EVENT_REOPENED,
        ref["product_id"],
        {
            "providencia_id": ref["external_id"],
            "nova_providencia_id": providencia_id,
            "cartao_id": card["id"],
            "cartao_chave": card["key"],
            "cartao_url": url,
            "cartao_anterior_chave": row["key"],
            "contexto": card.get("description"),
            "por": {"sub": who.external_subject, "nome": who.name} if who is not None else None,
            "em": now,
        },
    )
