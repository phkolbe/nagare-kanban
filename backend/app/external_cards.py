"""Cards kept by another service (CONS-2, PPLAT-449): the steps of an SR Adv folder.

The service owns the step and the card mirrors it, both ways (decision of Paulo,
10/12/2026: "totally in sync"):

* :func:`upsert_card` — ``PUT /integration/cards/{source}/{external_id}``: creates the card
  the first time, then brings it to what the service sent (title, description, due date,
  assignee, case and client, tags, the *stage* and ``archived``). The stage is read the same
  way on any flow (:func:`~backend.app.integration.stages_of`): ``a_fazer``, ``fazendo``,
  ``aguardando`` or ``entregue``; the card goes to the first column of that stage. A
  delivered or cancelled card is never sent back: when the service reopens the step, a new card is
  opened for it and the reference moves there (the old one stays delivered).
* :func:`cards_state` — ``POST /integration/cards/{source}/state``: where each card stands
  (stage, archived, due date, assignee, title), so the service brings back what people
  changed on the board.

The reference is an :class:`~backend.app.models.ExternalRef` with ``source`` = the service
(``sradv``): no webhook to the Pampufa ever leaves for it (:func:`close_card` only tells the
Pampufa about its own providências).
"""

from __future__ import annotations

from typing import Any

from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession

from . import on_hold
from .card_types import PROVIDENCIA_TYPES, default_type
from .cases import CASE_FIELDS, case_values
from .db import advisory_lock, new_id, utcnow
from .devops import outbound
from .errors import BadRequest, Conflict, NotFound
from .integration import (
    SOURCE as PAMPUFA_SOURCE,
)
from .integration import (
    _insert_card,
    ensure_product_link,
    find_person_user,
    person_user,
    stages_of,
)
from .models import Board, Card, ExternalRef, Project, as_dict

__all__ = ["STAGES_IN", "cards_state", "find_external", "upsert_card"]

#: The stages a service may ask for (``entrada`` is the board's own inbox).
STAGES_IN: tuple[str, ...] = ("a_fazer", "fazendo", "aguardando", "entregue")
#: Where a stage lands when the flow has no column of it.
_FALLBACK = {"a_fazer": ("a_fazer", "entrada"), "aguardando": ("aguardando", "fazendo")}


async def find_external(s: AsyncSession, source: str, external_id: str) -> dict[str, Any] | None:
    return as_dict(
        await s.scalar(
            select(ExternalRef).where(
                ExternalRef.source == source, ExternalRef.external_id == external_id
            )
        )
    )


async def _columns(s: AsyncSession, board_id: str) -> list[dict[str, Any]]:
    from .routers.boards import canonical_columns

    return await canonical_columns(s, board_id)


def _column_for(columns: list[dict[str, Any]], stage: str) -> dict[str, Any] | None:
    stages = stages_of(columns)
    for wanted in _FALLBACK.get(stage, (stage,)):
        for column in columns:
            if stages.get(column["id"]) == wanted:
                return column
    return None


def stage_of(columns: list[dict[str, Any]], column_id: str) -> str | None:
    return stages_of(columns).get(column_id)


async def _assignee(
    s: AsyncSession, gateway: Any, product_id: str, person: dict[str, Any] | None
) -> str | None:
    """The Nagare user of the step's person: by ``sub`` or e-mail, else from the product's
    directory in the Pampufa (someone who never opened the Nagare gets the user now)."""
    if not person or not (person.get("sub") or person.get("email")):
        return None
    user = await find_person_user(s, person)
    if user is None and not person.get("email") and person.get("sub") and gateway is not None:
        for entry in await gateway.people(product_id):
            if str(entry.get("sub") or "") == str(person["sub"]):
                person = {**entry, "nome": entry.get("nome") or person.get("nome")}
                break
    if user is None:
        user = await person_user(s, person)
    return user.id if user else None


async def _hours(
    s: AsyncSession, gateway: Any, product_id: str, card: dict[str, Any], hours: dict[str, Any]
) -> None:
    """CONS-3: the hour logged in the service without a task. The card is born from it and
    carries it: one entry per card, so sending the card again (a retry) replaces the entry
    instead of doubling it."""
    from datetime import date

    from sqlalchemy import delete

    from .models import TimeEntry, User

    try:
        worked_on = date.fromisoformat(str(hours.get("dia") or "")[:10])
        minutes = int(hours.get("minutos") or 0)
    except ValueError as erro:
        raise BadRequest("Invalid hour entry.", code="invalid_hours") from erro
    if not 0 < minutes <= 1440:
        raise BadRequest("Minutes must be 1 to 1440.", code="invalid_hours")
    person = hours.get("pessoa") or {}
    user_id = await _assignee(s, gateway, product_id, person)
    user = as_dict(await s.get(User, user_id)) if user_id else None
    name = (user or {}).get("name") or str(person.get("nome") or "") or "?"
    await s.execute(delete(TimeEntry).where(TimeEntry.card_id == card["id"]))
    s.add(
        TimeEntry(
            id=new_id(),
            product_id=product_id,
            card_id=card["id"],
            project_id=card.get("project_id"),
            user_id=user_id,
            user_name=str(name)[:200],
            worked_on=worked_on.isoformat(),
            minutes=minutes,
            description=(str(hours.get("descricao") or "").strip() or None),
            created_at=utcnow(),
        )
    )


def _event(
    s: AsyncSession,
    card: dict[str, Any],
    actor_id: str | None,
    kind: str,
    field: str,
    old: Any,
    new: Any,
    at: str,
) -> None:
    from .routers.cards import record_event

    record_event(
        s,
        card,
        kind,
        actor_id=actor_id,
        field=field,
        old_value=None if old is None else str(old),
        new_value=None if new is None else str(new),
        at=at,
    )


def _fields(payload: dict[str, Any], product_id: str) -> dict[str, Any]:
    """What the service owns on the card, as card columns."""
    out: dict[str, Any] = {
        "title": str(payload["titulo"])[:500],
        "description": payload.get("descricao") or None,
        "due_date": payload.get("prazo"),
        "tags": list(dict.fromkeys(str(t)[:40] for t in payload.get("etiquetas") or [] if t)),
    }
    if payload.get("caso_id"):
        out.update(
            case_values(
                product_id,
                {
                    "case_id": payload["caso_id"],
                    "case_label": payload.get("caso_rotulo"),
                    "client_id": payload.get("cliente_id"),
                    "client_name": payload.get("cliente_nome"),
                },
            )
        )
    return out


async def _new_card(
    s: AsyncSession,
    *,
    product_id: str,
    source: str,
    fields: dict[str, Any],
    assignee_id: str | None,
    actor_id: str | None,
) -> dict[str, Any]:
    link = await ensure_product_link(
        s, product_id, product_name=None, actor_id=actor_id, reason=f"Primeiro cartão de {source}"
    )
    board = as_dict(await s.get(Board, link["board_id"])) or {}
    project = as_dict(await s.get(Project, link["project_id"])) or {}
    columns = await _columns(s, board["id"])
    if not columns:
        raise Conflict(
            "board_has_no_columns",
            "The product's board has no columns to receive the card.",
            {"board_id": board["id"]},
        )
    # Born where it can be born: the first column of a stage before delivery; the move to
    # the stage asked (``entregue`` included) comes after, as any move.
    first = _column_for(columns, "a_fazer") or columns[0]
    if project.get("status") == on_hold.ON_HOLD:
        # NGK-245 (OH12): on hold, demand only comes in through the board's entrance.
        first = on_hold.entry_columns(columns)[-1]
    card = await _insert_card(
        s,
        board=board,
        project=project,
        column=first,
        fields={
            **dict.fromkeys(CASE_FIELDS),
            **fields,
            "service_class": "fixed_date" if fields.get("due_date") else "standard",
            "assignee_id": assignee_id,
            "requester": source,
            "size": None,
            "value_area": await default_type(s, product_id, PROVIDENCIA_TYPES),
            "demand_type": "value",
            "custom_fields": {},
        },
        actor_id=actor_id,
        note=f"Cartão mantido por {source}",
        at=utcnow(),
    )
    return card


async def _update_fields(
    s: AsyncSession,
    card: dict[str, Any],
    fields: dict[str, Any],
    assignee_id: str | None,
    actor_id: str | None,
) -> list[str]:
    """Bring the card's own fields to the service's; one event per changed field."""
    from .models import json_dumps

    now = utcnow()
    values: dict[str, Any] = {}
    changed: list[str] = []
    for field in ("title", "description", "due_date", "tags"):
        old, new = card.get(field), fields.get(field)
        same = json_dumps(old) == json_dumps(new) if field == "tags" else (old or None) == new
        if not same:
            values[field] = new
            changed.append(field)
            _event(
                s,
                card,
                actor_id,
                "updated",
                field,
                json_dumps(old) if field == "tags" else old,
                json_dumps(new) if field == "tags" else new,
                now,
            )
    if card.get("assignee_id") != assignee_id:
        values["assignee_id"] = assignee_id
        changed.append("assignee_id")
        _event(
            s, card, actor_id, "updated", "assignee_id", card.get("assignee_id"), assignee_id, now
        )
    if "case_id" in fields and any(fields[f] != card.get(f) for f in CASE_FIELDS):
        values.update({f: fields[f] for f in CASE_FIELDS})
        changed.append("case")
        _event(
            s,
            card,
            actor_id,
            "updated",
            "case",
            card.get("case_label") or card.get("case_id"),
            fields.get("case_label") or fields.get("case_id"),
            now,
        )
    if values:
        await s.execute(update(Card).where(Card.id == card["id"]).values(**values))
    if outbound.TOLD_FIELDS & values.keys():
        await outbound.card_updated(s, card["id"], at=now)
    return changed


async def _set_archived(
    s: AsyncSession, card: dict[str, Any], archived: bool, actor_id: str | None
) -> bool:
    if bool(card.get("archived")) == archived:
        return False
    await s.execute(update(Card).where(Card.id == card["id"]).values(archived=archived))
    await outbound.card_updated(s, card["id"])
    _event(
        s,
        card,
        actor_id,
        "archived" if archived else "updated",
        "archived",
        str(not archived).lower(),
        str(archived).lower(),
        utcnow(),
    )
    return True


async def _move_to(
    s: AsyncSession, user: dict[str, Any], card: dict[str, Any], stage: str
) -> tuple[bool, str | None]:
    """Move the card to ``stage``; ``(moved, warning)``. Commits (it is a move)."""
    from .errors import ApiError
    from .routers.movements import move_card

    columns = await _columns(s, card["board_id"])
    if stage_of(columns, card["column_id"]) == stage:
        return False, None
    target = _column_for(columns, stage)
    if target is None or target["id"] == card["column_id"]:
        return False, None
    try:
        await move_card(
            s,
            user,
            card["id"],
            target["id"],
            note="Situação da etapa mudou no SR Adv",
            force=True,
            source="api",
            automatic=True,
            cause="Situação da etapa mudou no SR Adv",
        )
    except ApiError as erro:  # WIP policy that blocks, a project on hold, a read-only board...
        await s.rollback()
        return False, erro.code
    return True, None


async def upsert_card(
    s: AsyncSession,
    *,
    source: str,
    external_id: str,
    payload: dict[str, Any],
    user: dict[str, Any],
    gateway: Any,
) -> dict[str, Any]:
    """Create or update the card of ``source``/``external_id`` (see the module)."""
    if source == PAMPUFA_SOURCE:
        raise BadRequest(
            "Providência cards are created by the Pampufa's own route.",
            code="source_reserved",
            details={"source": source},
        )
    stage = payload.get("estagio") or "a_fazer"
    if stage not in STAGES_IN:
        raise BadRequest(
            f"Unknown stage “{stage}”.",
            code="invalid_stage",
            details={"allowed": list(STAGES_IN)},
        )
    product_id = str(user["product_id"])
    actor_id = user.get("id")
    await advisory_lock(s, "external-card", f"{source}:{external_id}")
    fields = _fields(payload, product_id)
    assignee_id = await _assignee(s, gateway, product_id, payload.get("responsavel"))
    archived = bool(payload.get("arquivado"))

    ref = await find_external(s, source, external_id)
    if ref is not None and ref["product_id"] != product_id:
        raise Conflict(
            "external_card_in_other_product",
            "This reference already has a card in another product.",
            {"source": source, "external_id": external_id},
        )
    card = as_dict(await s.get(Card, ref["card_id"])) if ref else None
    created = False
    reopened = False
    if card is not None and card.get("delivered_at") and stage != "entregue" and not archived:
        # A delivered card never goes back: the reopened step gets a new card (the old one
        # keeps its delivery in the metrics).
        card = None
        reopened = True
    if card is not None and card.get("exit_kind") and not archived:
        # PPLAT-568: neither does a cancelled one. The new card takes the reference.
        from .cancel import reopen_card

        card, reopened = await reopen_card(s, card, user)
        created = reopened
    if card is None:
        card = await _new_card(
            s,
            product_id=product_id,
            source=source,
            fields=fields,
            assignee_id=assignee_id,
            actor_id=actor_id,
        )
        created = True
        now = utcnow()
        if ref is None:
            s.add(
                ExternalRef(
                    id=new_id(),
                    card_id=card["id"],
                    product_id=product_id,
                    source=source,
                    external_id=external_id,
                    service=source,
                    kind=str(payload.get("tipo") or "")[:80] or None,
                    url=payload.get("url"),
                    state="open",
                    created_at=now,
                )
            )
        else:
            await s.execute(
                update(ExternalRef)
                .where(ExternalRef.id == ref["id"])
                .values(card_id=card["id"], state="open", closed_at=None, url=payload.get("url"))
            )
    else:
        await _update_fields(s, card, fields, assignee_id, actor_id)
        if card.get("archived") and not archived:
            await _set_archived(s, card, False, actor_id)
            await s.execute(
                update(ExternalRef)
                .where(ExternalRef.source == source, ExternalRef.external_id == external_id)
                .values(state="open", closed_at=None)
            )
    if payload.get("horas"):
        await _hours(s, gateway, product_id, card, payload["horas"])
    await s.commit()

    warning = None
    card = as_dict(await s.get(Card, card["id"], populate_existing=True)) or card
    if not card.get("archived") and not card.get("delivered_at"):
        _, warning = await _move_to(s, user, card, stage)
        card = as_dict(await s.get(Card, card["id"], populate_existing=True)) or card
    if archived and not card.get("archived"):
        from .integration import close_card

        await _set_archived(s, card, True, actor_id)
        await close_card(s, card, delivered=False)
        await s.commit()
    return {
        "created": created,
        "reopened": reopened,
        "warning": warning,
        "card": await describe(s, external_id, card["id"]),
    }


async def describe(s: AsyncSession, external_id: str, card_id: str) -> dict[str, Any]:
    """Where one card stands, in the service's words."""
    from .integration import card_url

    card = as_dict(await s.get(Card, card_id, populate_existing=True))
    if card is None:  # pragma: no cover - cards are never deleted
        raise NotFound("Card", card_id, code="card_not_found")
    columns = await _columns(s, card["board_id"])
    column = next((c for c in columns if c["id"] == card["column_id"]), None)
    assignee = None
    if card.get("assignee_id"):
        from .models import User

        user = as_dict(await s.get(User, card["assignee_id"]))
        if user:
            assignee = {
                "id": user["id"],
                "nome": user["name"],
                "email": user["email"],
                "sub": user.get("external_subject"),
            }
    return {
        "external_id": external_id,
        "id": card["id"],
        "chave": card["key"],
        "url": card_url(card),
        "titulo": card["title"],
        "estagio": "entregue" if card.get("delivered_at") else stage_of(columns, card["column_id"]),
        "coluna": column["name"] if column else None,
        "arquivado": bool(card.get("archived")),
        "prazo": card.get("due_date"),
        "responsavel": assignee,
        "entregue_em": card.get("delivered_at"),
    }


async def cards_state(
    s: AsyncSession, *, source: str, external_ids: list[str], product_id: str
) -> list[dict[str, Any]]:
    """Where each referenced card stands (unknown ids are left out)."""
    if not external_ids:
        return []
    refs = await s.scalars(
        select(ExternalRef).where(
            ExternalRef.source == source,
            ExternalRef.external_id.in_(external_ids),
            ExternalRef.product_id == product_id,
        )
    )
    return [await describe(s, ref.external_id, ref.card_id) for ref in refs.all()]
