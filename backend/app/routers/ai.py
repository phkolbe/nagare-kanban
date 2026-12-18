"""The AI base (NGK-189, decisoes-nagare §25): settings, connection test, usage and status.

* ``GET /ai/status`` — anyone signed in: whether the AI is on for the product, which
  functions are on and how many requests the person still has today (the screens show or
  hide the AI buttons from it).
* ``GET /ai/settings`` and ``PUT /ai/settings`` — master and administrators: the provider,
  its address, the key (write-only: never returned, IA2), the model of each function (IA3),
  what each function sends and whether comments go (IA4), the daily limit (IA5), the month's
  caps in dollars and tokens (IA6, IA19), the prices of models outside the Claude table and
  the day and hour of the weekly summary.
* ``POST /ai/settings/test`` — a tiny call to see that the key and the model answer.
* ``GET /ai/usage`` — the usage panel (IA7): requests and tokens by day, by function and by
  person, and the estimated cost, against the month's caps.

The ``ai`` flag guards everything except the status (which says it is off).
"""

from __future__ import annotations

from collections import defaultdict
from datetime import UTC, datetime, timedelta
from typing import Any

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from ..ai import service
from ..ai.catalog import FUNCTION_KEYS
from ..db import iso, parse_iso
from ..deps import CurrentUser, get_current_user, get_session, require_flag, require_roles
from ..models import AiUsage, User
from ..settings import zone
from ..tenancy import current_product

router = APIRouter(tags=["ai"])

__all__ = ["router"]

_admin = require_roles(*service.ADMIN_ROLES)


class SettingsIn(BaseModel):
    """What the administrator changes; absent fields stay as they are."""

    model_config = ConfigDict(extra="forbid")

    provider: str | None = None
    base_url: str | None = None
    #: Write-only (IA2): stored ciphered, never returned.
    api_key: str | None = Field(default=None, max_length=500)
    clear_key: bool = False
    default_model: str | None = None
    models: dict[str, str | None] | None = None
    functions: dict[str, bool] | None = None
    include_comments: bool | None = None
    daily_limit: int | None = Field(default=None, ge=1, le=10000)
    monthly_cap_usd: float | None = Field(default=None, ge=0)
    monthly_cap_tokens: int | None = Field(default=None, ge=0)
    prices: dict[str, dict[str, float | None]] | None = None
    weekly: dict[str, int] | None = None


@router.get("/ai/status", summary="Whether the AI is on for me, and which functions")
async def ai_status(
    user: CurrentUser = Depends(get_current_user), s: AsyncSession = Depends(get_session)
) -> dict[str, Any]:
    return await service.status(s, user)


@router.get(
    "/ai/settings",
    summary="The AI settings (never the key)",
    dependencies=[Depends(require_flag(service.FLAG))],
)
async def get_settings(
    _user: CurrentUser = Depends(_admin), s: AsyncSession = Depends(get_session)
) -> dict[str, Any]:
    cfg = await service.config(s)
    return {**service.view(cfg), "month": await service.month_totals(s)}


@router.put(
    "/ai/settings",
    summary="Change the AI settings",
    dependencies=[Depends(require_flag(service.FLAG))],
)
async def put_settings(
    body: SettingsIn,
    user: CurrentUser = Depends(_admin),
    s: AsyncSession = Depends(get_session),
) -> dict[str, Any]:
    patch = body.model_dump(exclude_unset=True)
    cfg = await service.save(s, user, patch)
    await s.commit()
    return {**service.view(cfg), "month": await service.month_totals(s)}


@router.post(
    "/ai/settings/test",
    summary="Check that the key and the model answer",
    dependencies=[Depends(require_flag(service.FLAG))],
)
async def test_settings(
    user: CurrentUser = Depends(_admin), s: AsyncSession = Depends(get_session)
) -> dict[str, Any]:
    return await service.test_connection(s, user)


@router.get(
    "/ai/usage",
    summary="AI usage by day, function and person, with the estimated cost",
    dependencies=[Depends(require_flag(service.FLAG))],
)
async def usage(
    days: int = Query(30, ge=1, le=366),
    _user: CurrentUser = Depends(_admin),
    s: AsyncSession = Depends(get_session),
) -> dict[str, Any]:
    tz = await s.run_sync(zone)
    start = (datetime.now(tz) - timedelta(days=days - 1)).replace(
        hour=0, minute=0, second=0, microsecond=0
    )
    rows = (
        await s.execute(
            select(AiUsage).where(
                AiUsage.product_id == (current_product() or "nagare"),
                AiUsage.created_at >= iso(start.astimezone(UTC)),
            )
        )
    ).scalars()
    names = {u.id: u.name for u in (await s.execute(select(User))).scalars()}
    by_day: dict[str, dict[str, Any]] = {}
    by_function: dict[str, dict[str, Any]] = {}
    by_person: dict[str, dict[str, Any]] = {}
    totals: dict[str, Any] = defaultdict(float)

    def _add(bucket: dict[str, Any], row: AiUsage) -> None:
        bucket["requests"] = bucket.get("requests", 0) + 1
        bucket["failed"] = bucket.get("failed", 0) + (0 if row.ok else 1)
        bucket["input_tokens"] = bucket.get("input_tokens", 0) + row.input_tokens
        bucket["output_tokens"] = bucket.get("output_tokens", 0) + row.output_tokens
        bucket["cost_usd"] = round(bucket.get("cost_usd", 0.0) + float(row.cost_usd or 0), 6)

    for row in rows:
        moment = parse_iso(row.created_at)
        day = moment.astimezone(tz).date().isoformat() if moment else "?"
        _add(by_day.setdefault(day, {"day": day}), row)
        _add(by_function.setdefault(row.function, {"function": row.function}), row)
        person = row.user_id or "automatic"
        _add(
            by_person.setdefault(
                person,
                {
                    "user_id": row.user_id,
                    "name": names.get(row.user_id) if row.user_id else None,
                    "automatic": row.user_id is None,
                },
            ),
            row,
        )
        _add(totals, row)
    cfg = await service.config(s)
    month = await service.month_totals(s)
    return {
        "days": days,
        "from": start.date().isoformat(),
        "by_day": sorted(by_day.values(), key=lambda b: b["day"]),
        "by_function": sorted(
            by_function.values(),
            key=lambda b: (
                FUNCTION_KEYS.index(b["function"]) if b["function"] in FUNCTION_KEYS else 99
            ),
        ),
        "by_person": sorted(by_person.values(), key=lambda b: -b["requests"]),
        "totals": dict(totals) or {"requests": 0},
        "month": month,
        "caps": {"usd": cfg["monthly_cap_usd"], "tokens": cfg["monthly_cap_tokens"]},
        "share": round(service._share(cfg, month), 4),
    }
