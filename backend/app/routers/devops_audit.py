"""DevOps integration, F5: the change trail for audit (NGK-137, DVO-16, 11/12/2026): HTTP.

Behind ``devops_audit_trail`` (Enterprise), for master, administrators and the people
marked as auditors (``users.is_auditor``, Paulo, 11/12/2026):

- ``GET /audit/chain``: the product's chain (entries, still to seal, last hash, last check);
- ``POST /audit/check``: seal what is pending and recompute the whole chain ("Conferir a
  cadeia"). A break is listed where it is, becomes an entry of its own and warns master and
  administrators in the bell; nothing is fixed;
- ``GET /audit/entries``: the sealed entries with their hashes, by period or card, in chain
  order, enough to recompute every hash outside the Nagare.

The trail itself, per period or per deploy, is the REP-17 report (``/reports/change_audit``,
CSV, Excel, JSON and print).
"""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any

from fastapi import APIRouter, Depends, Query
from sqlalchemy.ext.asyncio import AsyncSession

from ..deps import CurrentUser, get_current_user, get_session, require_flag
from ..devops import audit
from ..errors import BadRequest, Forbidden
from ..models import PRODUCT_STANDALONE
from ..tenancy import current_product

router = APIRouter(tags=["devops"], dependencies=[Depends(require_flag(audit.FLAG))])


async def auditor(user: CurrentUser = Depends(get_current_user)) -> CurrentUser:
    if not audit.can_audit(user):
        raise Forbidden(
            "Only master, administrators and auditors read the change trail.",
            code="audit_forbidden",
        )
    return user


def _product() -> str:
    return current_product() or PRODUCT_STANDALONE


def _instant(value: str | None, name: str, end: bool = False) -> str | None:
    if not value:
        return None
    try:
        if len(value) == 10:
            day = datetime.fromisoformat(value).replace(tzinfo=UTC)
            moment = day.replace(hour=23, minute=59, second=59) if end else day
        else:
            moment = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError as exc:
        raise BadRequest(
            f"“{name}” is not a date.", code="audit_bad_date", details={name: value}
        ) from exc
    from ..db import iso

    return iso(moment.astimezone(UTC))


@router.get("/audit/chain", summary="The product's audit chain: size, last hash, last check")
async def get_chain(
    s: AsyncSession = Depends(get_session), user: CurrentUser = Depends(auditor)
) -> dict[str, Any]:
    product = _product()
    return await s.run_sync(lambda ss: audit.status(ss.connection(), product))


@router.post("/audit/check", summary="Seal what is pending and recompute the whole chain")
async def check_chain(
    s: AsyncSession = Depends(get_session), user: CurrentUser = Depends(auditor)
) -> dict[str, Any]:
    result = await audit.check_product(s, _product())
    await s.commit()
    return result


@router.get("/audit/entries", summary="The sealed ledger entries, with their hashes")
async def list_entries(
    frm: str | None = Query(None, alias="from", description="Facts from (date or instant)."),
    to: str | None = Query(None, description="Facts up to (date or instant)."),
    card_id: str | None = Query(None, description="Only the entries of one card."),
    after_seq: int = Query(0, ge=0, description="Entries after this sequence number."),
    limit: int = Query(500, ge=1, le=5000),
    s: AsyncSession = Depends(get_session),
    user: CurrentUser = Depends(auditor),
) -> dict[str, Any]:
    product = _product()
    start, end = _instant(frm, "from"), _instant(to, "to", end=True)
    items = await s.run_sync(
        lambda ss: audit.entries(
            ss.connection(),
            product,
            frm=start,
            to=end,
            card_ids=[card_id] if card_id else None,
            after_seq=after_seq,
            limit=limit + 1,
        )
    )
    more = len(items) > limit
    items = items[:limit]
    return {
        "items": items,
        "next_after_seq": items[-1]["seq"] if more and items else None,
        "algorithm": audit.ALGORITHM,
    }
