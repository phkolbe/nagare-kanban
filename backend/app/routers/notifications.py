"""The standalone Nagare's bell (24/11/2026, decision R23 of the Reports plan).

General notices for one person: the bell lists them, counts the unread ones and marks them
read. The first kind of notice (a scheduled report was issued) arrives with the Reports'
wave 3; until then the list is simply empty. Each new kind enters on request.

Only the standalone Nagare has this bell: inside the Pampufa the platform's own bell does
the job (:func:`~backend.app.deps.require_standalone`).

NGK-130 (R43-R45, Paulo, 30/11/2026): the bell shows only the unread notices
(``?state=unread``) and its "Ver lidos" the read ones (``?state=read``, the most recently
read first). Without ``state`` the list is the same as before, read and unread together.
A read notice is deleted 30 days after it was read (:func:`~backend.app.avisos.purge_read`);
an unread one is never deleted, and there is no limit per person.
"""

from __future__ import annotations

from typing import Any, Literal

from fastapi import APIRouter, Depends, Query
from sqlalchemy import func, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from ..db import utcnow
from ..deps import CurrentUser, get_session, require_standalone
from ..errors import NotFound
from ..models import Notification, as_dict
from ..paging import Page

router = APIRouter(prefix="/notifications", tags=["notifications"])

__all__ = ["create_notification", "router"]

_FIELDS = ("id", "product_id", "kind", "title", "body", "link", "created_at", "read_at")


def _out(row: Notification) -> dict[str, Any]:
    data = as_dict(row) or {}
    return {key: data.get(key) for key in _FIELDS}


def create_notification(
    s: AsyncSession,
    *,
    user_id: str,
    kind: str,
    title: str,
    body: str | None = None,
    link: str | None = None,
    product_id: str = "nagare",
) -> Notification:
    """Add one notice to a person's bell, in the caller's transaction."""
    row = Notification(
        user_id=user_id,
        product_id=product_id,
        kind=kind,
        title=title,
        body=body,
        link=link,
        created_at=utcnow(),
    )
    s.add(row)
    return row


@router.get("", summary="The person's notices, newest first, and how many are unread")
async def list_notifications(
    limit: int = Query(30, ge=1, le=100),
    offset: int = Query(0, ge=0, description="Notices to skip (NGK-124)."),
    state: Literal["unread", "read"] | None = Query(
        None,
        description=(
            "unread: only the unread notices (the bell). read: only the read ones, the most "
            "recently read first (the bell's 'Ver lidos'). Without it, all (NGK-130)."
        ),
    ),
    s: AsyncSession = Depends(get_session),
    user: CurrentUser = Depends(require_standalone),
) -> dict[str, Any]:
    mine = Notification.user_id == user["id"]
    where = [mine]
    order = [Notification.created_at.desc(), Notification.id.desc()]
    if state == "unread":
        where.append(Notification.read_at.is_(None))
    elif state == "read":
        where.append(Notification.read_at.is_not(None))
        order.insert(0, Notification.read_at.desc())
    total = await s.scalar(select(func.count()).select_from(Notification).where(*where))
    rows = (
        await s.scalars(
            select(Notification).where(*where).order_by(*order).offset(offset).limit(limit)
        )
    ).all()
    # Unread per kind, whatever page or state was asked: the Reports item of the menu counts
    # its own kind (report_*) without reading every notice (NGK-130).
    by_kind = {
        str(kind): int(n)
        for kind, n in (
            await s.execute(
                select(Notification.kind, func.count())
                .where(mine, Notification.read_at.is_(None))
                .group_by(Notification.kind)
            )
        ).all()
    }
    items = [_out(r) for r in rows]
    return Page(limit, offset).envelope(
        items,
        int(total or 0),
        unread=sum(by_kind.values()),
        unread_by_kind=dict(sorted(by_kind.items())),
    )


@router.post("/read-all", summary="Mark every notice of the person as read")
async def read_all(
    s: AsyncSession = Depends(get_session),
    user: CurrentUser = Depends(require_standalone),
) -> dict[str, Any]:
    result = await s.execute(
        update(Notification)
        .where(Notification.user_id == user["id"], Notification.read_at.is_(None))
        .values(read_at=utcnow())
    )
    await s.commit()
    return {"ok": True, "marked": int(result.rowcount or 0)}


@router.post("/{id}/read", summary="Mark one notice as read")
async def read_one(
    id: str,
    s: AsyncSession = Depends(get_session),
    user: CurrentUser = Depends(require_standalone),
) -> dict[str, Any]:
    row = await s.scalar(
        select(Notification).where(Notification.id == id, Notification.user_id == user["id"])
    )
    if row is None:
        raise NotFound("Notification", id, code="notification_not_found")
    if row.read_at is None:
        row.read_at = utcnow()
        await s.commit()
    return _out(row)
