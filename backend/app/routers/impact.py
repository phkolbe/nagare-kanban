"""The impact report (NGK-201) and the case studies built from it (NGK-202).

* ``GET /impact-report`` — the numbers of a case study for the boards and period asked
  (:mod:`backend.app.flow.impact`), behind the ``impact_report`` flag (Business and
  Enterprise; part of the Reports add-on for the Team when add-ons exist, EC12). Anyone who
  reads the boards' metrics reads it.
* ``/impact-cases`` — the case studies (EC7, EC13 to EC15), behind ``impact_cases``
  (Business, born off: PS1), for the master and the administrators. A draft holds the
  boards (each with the label it shows in public), the period, the change date, the text
  and the quote; ``GET …/preview`` shows what would be published; ``POST …/publish``
  freezes the numbers, already anonymised; texts may change afterwards, numbers never
  (new numbers are a new case); ``POST …/withdraw`` takes it off the public page, and
  publishing again puts back the same numbers. The public page is
  ``GET /public/cases`` (:mod:`backend.app.routers.public`).

Dates without an offset are read in the product's time zone, as the reports and the
real-dates route read them (DT6): ``from=2026-12-01`` starts at midnight in Brasília and
``to=2026-12-31`` ends at the last instant of that day.
"""

from __future__ import annotations

import re
import unicodedata
from datetime import UTC, date, datetime, time, timedelta
from typing import Any
from zoneinfo import ZoneInfo

from fastapi import APIRouter, Depends, Query, Response
from pydantic import BaseModel, ConfigDict, Field, field_validator
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from ..db import utcnow
from ..deps import (
    CurrentUser,
    check_flag,
    get_board_or_404,
    get_session,
    require_capability,
    require_flag,
    require_roles,
)
from ..errors import BadRequest, Conflict, NotFound
from ..flow.impact import DEFAULT_BULK_THRESHOLD, FORMAT_VERSION, anonymise, impact_report
from ..models import ImpactCase, as_dict
from ..settings import zone
from ..tenancy import in_product

router = APIRouter(tags=["impact"])

__all__ = [
    "CASE_ROLES",
    "MAX_BOARDS",
    "case_public",
    "compute_report",
    "parse_bound",
    "router",
]

#: How many boards one report pools.
MAX_BOARDS = 20
#: The window when no ``from`` is given.
DEFAULT_DAYS = 90
#: Who writes, publishes and withdraws the case studies (EC7: the administrator).
CASE_ROLES = ("master", "administrator")


def parse_bound(
    value: str | None, tz: ZoneInfo, field: str, *, end: bool = False
) -> datetime | None:
    """An ISO date or instant; a bare date is its day in ``tz`` (its last instant if ``end``)."""
    if value is None or not str(value).strip():
        return None
    text = str(value).strip()
    try:
        if len(text) == 10 and text.count("-") == 2:
            day = date.fromisoformat(text)
            if end:
                following = datetime.combine(day + timedelta(days=1), time(0, 0), tzinfo=tz)
                return (following - timedelta(microseconds=1)).astimezone(UTC)
            return datetime.combine(day, time(0, 0), tzinfo=tz).astimezone(UTC)
        if text.endswith(("Z", "z")):
            text = text[:-1] + "+00:00"
        moment = datetime.fromisoformat(text)
    except ValueError:
        raise BadRequest(
            f"{field}: {value!r} is not an ISO-8601 date or instant.",
            code="invalid_instant",
            details={"field": field, "value": value},
        ) from None
    return (moment if moment.tzinfo else moment.replace(tzinfo=tz)).astimezone(UTC)


def board_ids(raw: str | list[str] | None) -> list[str]:
    """``a,b`` or a list, without repeats, at most :data:`MAX_BOARDS`."""
    items = raw if isinstance(raw, list) else str(raw or "").split(",")
    ids = list(dict.fromkeys(part.strip() for part in items if part and part.strip()))
    if not ids:
        raise BadRequest("board_id: at least one board.", code="board_required")
    if len(ids) > MAX_BOARDS:
        raise BadRequest(
            f"board_id: at most {MAX_BOARDS} boards in one report.",
            code="too_many_boards",
            details={"max": MAX_BOARDS},
        )
    return ids


async def compute_report(
    s: AsyncSession,
    ids: list[str],
    frm: str | None,
    to: str | None,
    change_date: str | None,
    bulk_threshold: int,
) -> dict[str, Any]:
    """Resolve the boards (404 for one the product does not have) and compute the report."""
    boards = [await get_board_or_404(s, board_id) for board_id in ids]
    tz = await s.run_sync(zone)
    now = datetime.now(UTC)
    end = parse_bound(to, tz, "to", end=True) or now
    start = parse_bound(frm, tz, "from") or (end - timedelta(days=DEFAULT_DAYS))
    change = parse_bound(change_date, tz, "change_date")
    if start >= end:
        raise BadRequest(
            "from must come before to.", code="invalid_period", details={"from": frm, "to": to}
        )
    if start > now:
        raise BadRequest("The period has not started yet.", code="invalid_period")
    if change is not None and not (start < change < min(end, now)):
        raise BadRequest(
            "change_date must fall inside the period.",
            code="invalid_change_date",
            details={"change_date": change_date},
        )
    return await s.run_sync(
        lambda db: impact_report(
            db, boards, start=start, end=end, change=change, bulk_threshold=bulk_threshold, now=now
        )
    )


@router.get(
    "/impact-report",
    summary="The numbers of a case study for boards and a period (NGK-201)",
    dependencies=[Depends(require_flag("impact_report"))],
)
async def get_impact_report(
    board_id: str = Query(..., description="Comma-separated board ids or slugs (up to 20)."),
    frm: str | None = Query(None, alias="from", description="Start (date or instant)."),
    to: str | None = Query(None, description="End (date or instant); defaults to now."),
    change_date: str | None = Query(
        None, description="A change to measure: throughput before against after it."
    ),
    bulk_threshold: int = Query(
        DEFAULT_BULK_THRESHOLD,
        ge=0,
        le=10000,
        description="Movements in one minute that mark a load (0 turns the filter off).",
    ),
    s: AsyncSession = Depends(get_session),
    user: CurrentUser = Depends(require_capability("read_boards_metrics")),
) -> dict[str, Any]:
    """SLE met, customer and system lead time, where work waits, throughput before and after
    a change, WIP age and failure demand — only from deliveries with trustworthy dates."""
    return await compute_report(s, board_ids(board_id), frm, to, change_date, bulk_threshold)


# ---------------------------------------------------------------------------
# the case studies (NGK-202)
# ---------------------------------------------------------------------------

_SLUG = re.compile(r"^[a-z0-9]+(?:-[a-z0-9]+)*$")
_TEXTS = ("title", "customer_name", "summary", "body", "quote", "quote_author")


class CaseBoard(BaseModel):
    model_config = ConfigDict(extra="forbid")

    board_id: str = Field(min_length=1, max_length=120)
    #: What the case shows in place of the board's name (EC1: products stay anonymous).
    label: str = Field(min_length=1, max_length=120)


class _CaseTexts(BaseModel):
    model_config = ConfigDict(extra="forbid", populate_by_name=True)

    customer_name: str | None = Field(default=None, max_length=120)
    summary: str | None = Field(default=None, max_length=500)
    body: str | None = Field(default=None, max_length=20000)
    quote: str | None = Field(default=None, max_length=2000)
    quote_author: str | None = Field(default=None, max_length=200)
    slug: str | None = Field(default=None, max_length=80)
    change_date: str | None = Field(default=None, max_length=40)
    bulk_threshold: int | None = Field(default=None, ge=0, le=10000)
    locale: str | None = Field(default=None, max_length=10)

    @field_validator("slug")
    @classmethod
    def _slug(cls, value: str | None) -> str | None:
        if value is not None and not _SLUG.match(value):
            raise ValueError("lowercase letters, digits and single hyphens only")
        return value


class CaseCreate(_CaseTexts):
    """``POST /impact-cases``: a draft."""

    title: str = Field(min_length=1, max_length=200)
    boards: list[CaseBoard] = Field(min_length=1, max_length=MAX_BOARDS)
    frm: str = Field(alias="from", min_length=1, max_length=40)
    to: str = Field(min_length=1, max_length=40)


class CaseUpdate(_CaseTexts):
    """``PATCH /impact-cases/{id}``: texts always; boards, period and rules only in a draft."""

    title: str | None = Field(default=None, min_length=1, max_length=200)
    boards: list[CaseBoard] | None = Field(default=None, min_length=1, max_length=MAX_BOARDS)
    frm: str | None = Field(default=None, alias="from", max_length=40)
    to: str | None = Field(default=None, max_length=40)


def _slugify(value: str) -> str:
    plain = unicodedata.normalize("NFKD", value).encode("ascii", "ignore").decode("ascii")
    return re.sub(r"[^a-z0-9]+", "-", plain.lower()).strip("-")[:70].strip("-") or "caso"


async def _free_slug(s: AsyncSession, wanted: str, own_id: str | None = None) -> str:
    """``wanted`` if no other case uses it; a generated slug gets ``-2``, ``-3``…"""
    candidate, suffix = wanted, 2
    while True:
        taken = await s.scalar(select(ImpactCase.id).where(ImpactCase.slug == candidate))
        if taken is None or taken == own_id:
            return candidate
        candidate = f"{wanted}-{suffix}"
        suffix += 1


async def _check_boards(s: AsyncSession, boards: list[CaseBoard]) -> list[dict[str, str]]:
    """The boards exist in this product (404 otherwise), once each, by id."""
    out: dict[str, dict[str, str]] = {}
    for item in boards:
        board = await get_board_or_404(s, item.board_id)
        out.setdefault(board["id"], {"board_id": board["id"], "label": item.label.strip()})
    return list(out.values())


async def _check_period(s: AsyncSession, params: dict[str, Any]) -> None:
    tz = await s.run_sync(zone)
    start = parse_bound(params.get("from"), tz, "from")
    end = parse_bound(params.get("to"), tz, "to", end=True)
    if start is None or end is None or start >= end:
        raise BadRequest("from must come before to.", code="invalid_period")
    change = parse_bound(params.get("change_date"), tz, "change_date")
    if change is not None and not (start < change < end):
        raise BadRequest("change_date must fall inside the period.", code="invalid_change_date")


async def _case(s: AsyncSession, case_id: str) -> ImpactCase:
    row = await s.scalar(
        select(ImpactCase).where(ImpactCase.id == case_id, *in_product(ImpactCase))
    )
    if row is None:
        raise NotFound("Case", case_id, code="case_not_found")
    return row


def _out(row: ImpactCase) -> dict[str, Any]:
    return as_dict(row) or {}


async def _frozen(s: AsyncSession, row: ImpactCase) -> dict[str, Any]:
    """The report the case would freeze now, already anonymised."""
    await check_flag(s, "impact_report")
    params = row.params or {}
    boards = list(row.boards or [])
    report = await compute_report(
        s,
        [b["board_id"] for b in boards],
        params.get("from"),
        params.get("to"),
        params.get("change_date"),
        int(params.get("bulk_threshold", DEFAULT_BULK_THRESHOLD)),
    )
    return anonymise(report, {b["board_id"]: b["label"] for b in boards})


def case_public(row: ImpactCase | dict[str, Any], *, full: bool = True) -> dict[str, Any]:
    """What the public page shows of a published case (never ids, boards or authors)."""
    data = row if isinstance(row, dict) else (as_dict(row) or {})
    report = data.get("report") or {}
    overall = report.get("all") or {}
    out: dict[str, Any] = {
        "slug": data.get("slug"),
        "title": data.get("title"),
        "customer_name": data.get("customer_name"),
        "summary": data.get("summary"),
        "published_at": data.get("published_at"),
        "locale": data.get("locale"),
        "period": report.get("period"),
        "headline": {
            "boards": len(report.get("boards") or []),
            "deliveries": (overall.get("deliveries") or {}).get("counted"),
            "sle_pct": (overall.get("sle") or {}).get("pct"),
            "system_p85_days": ((overall.get("lead_time") or {}).get("system") or {}).get(
                "p85_days"
            ),
        },
    }
    if full:
        out.update(
            {
                "body": data.get("body"),
                "quote": data.get("quote"),
                "quote_author": data.get("quote_author"),
                "report": report,
            }
        )
    return out


_CASES = [Depends(require_flag("impact_cases"))]


@router.get("/impact-cases", summary="The case studies of this product", dependencies=_CASES)
async def list_cases(
    status: str | None = Query(None, pattern="^(draft|published|withdrawn)$"),
    s: AsyncSession = Depends(get_session),
    user: CurrentUser = Depends(require_roles(*CASE_ROLES)),
) -> dict[str, Any]:
    query = select(ImpactCase).where(*in_product(ImpactCase))
    if status:
        query = query.where(ImpactCase.status == status)
    rows = (await s.scalars(query.order_by(ImpactCase.created_at.desc()))).all()
    return {"items": [_out(row) for row in rows], "total": len(rows)}


@router.post(
    "/impact-cases", status_code=201, summary="Write a case study draft", dependencies=_CASES
)
async def create_case(
    body: CaseCreate,
    s: AsyncSession = Depends(get_session),
    user: CurrentUser = Depends(require_roles(*CASE_ROLES)),
) -> dict[str, Any]:
    boards = await _check_boards(s, body.boards)
    params = {
        "from": body.frm,
        "to": body.to,
        "change_date": body.change_date,
        "bulk_threshold": DEFAULT_BULK_THRESHOLD
        if body.bulk_threshold is None
        else body.bulk_threshold,
    }
    await _check_period(s, params)
    if body.slug and await s.scalar(select(ImpactCase.id).where(ImpactCase.slug == body.slug)):
        raise Conflict("case_slug_taken", "Another case already uses this address.")
    now = utcnow()
    row = ImpactCase(
        product_id=user["product_id"],
        slug=body.slug or await _free_slug(s, _slugify(body.title)),
        status="draft",
        title=body.title.strip(),
        customer_name=body.customer_name,
        summary=body.summary,
        body=body.body,
        quote=body.quote,
        quote_author=body.quote_author,
        boards=boards,
        params=params,
        locale=body.locale or "pt-BR",
        created_by=user["id"],
        created_at=now,
        updated_at=now,
    )
    s.add(row)
    await s.commit()
    return _out(row)


@router.get("/impact-cases/{id}", summary="One case study", dependencies=_CASES)
async def get_case(
    id: str,
    s: AsyncSession = Depends(get_session),
    user: CurrentUser = Depends(require_roles(*CASE_ROLES)),
) -> dict[str, Any]:
    return _out(await _case(s, id))


@router.patch("/impact-cases/{id}", summary="Change a case study's texts", dependencies=_CASES)
async def update_case(
    id: str,
    body: CaseUpdate,
    s: AsyncSession = Depends(get_session),
    user: CurrentUser = Depends(require_roles(*CASE_ROLES)),
) -> dict[str, Any]:
    row = await _case(s, id)
    sent = body.model_dump(exclude_unset=True, by_alias=True)
    numbers = {"boards", "from", "to", "change_date", "bulk_threshold"} & set(sent)
    if numbers and row.status != "draft":
        raise Conflict(
            "case_numbers_frozen",
            "The numbers of a published case never change: write a new case.",
            details={"fields": sorted(numbers)},
        )
    for field in _TEXTS:
        if field in sent:
            value = sent[field]
            setattr(row, field, value.strip() if field == "title" and value else value)
    if sent.get("locale"):
        row.locale = sent["locale"]
    if "slug" in sent and sent["slug"] and sent["slug"] != row.slug:
        if await _free_slug(s, sent["slug"], row.id) != sent["slug"]:
            raise Conflict("case_slug_taken", "Another case already uses this address.")
        row.slug = sent["slug"]
    if body.boards is not None:
        row.boards = await _check_boards(s, body.boards)
    if numbers - {"boards"}:
        params = dict(row.params or {})
        for key in ("from", "to", "change_date", "bulk_threshold"):
            if key in sent:
                params[key] = (
                    sent[key]
                    if key != "bulk_threshold" or sent[key] is not None
                    else DEFAULT_BULK_THRESHOLD
                )
        await _check_period(s, params)
        row.params = params
    row.updated_at = utcnow()
    await s.commit()
    return _out(row)


@router.get(
    "/impact-cases/{id}/preview",
    summary="What publishing would show, computed now",
    dependencies=_CASES,
)
async def preview_case(
    id: str,
    s: AsyncSession = Depends(get_session),
    user: CurrentUser = Depends(require_roles(*CASE_ROLES)),
) -> dict[str, Any]:
    row = await _case(s, id)
    data = _out(row)
    if row.status == "draft":
        data["report"] = await _frozen(s, row)
    return case_public(data)


@router.post(
    "/impact-cases/{id}/publish",
    summary="Publish: the numbers freeze (a withdrawn case comes back as it was)",
    dependencies=_CASES,
)
async def publish_case(
    id: str,
    s: AsyncSession = Depends(get_session),
    user: CurrentUser = Depends(require_roles(*CASE_ROLES)),
) -> dict[str, Any]:
    row = await _case(s, id)
    if row.status == "published":
        raise Conflict("case_already_published", "This case is already published.")
    now = utcnow()
    if row.status == "draft":
        row.report = await _frozen(s, row)
        row.format_version = FORMAT_VERSION
        row.published_at = now
        row.published_by = user["id"]
    row.status = "published"
    row.withdrawn_at = None
    row.updated_at = now
    await s.commit()
    return _out(row)


@router.post(
    "/impact-cases/{id}/withdraw", summary="Take a case off the public page", dependencies=_CASES
)
async def withdraw_case(
    id: str,
    s: AsyncSession = Depends(get_session),
    user: CurrentUser = Depends(require_roles(*CASE_ROLES)),
) -> dict[str, Any]:
    row = await _case(s, id)
    if row.status != "published":
        raise Conflict("case_not_published", "Only a published case can be withdrawn.")
    now = utcnow()
    row.status = "withdrawn"
    row.withdrawn_at = now
    row.updated_at = now
    await s.commit()
    return _out(row)


@router.delete(
    "/impact-cases/{id}",
    status_code=204,
    summary="Delete a draft or a withdrawn case",
    dependencies=_CASES,
)
async def delete_case(
    id: str,
    s: AsyncSession = Depends(get_session),
    user: CurrentUser = Depends(require_roles(*CASE_ROLES)),
) -> Response:
    row = await _case(s, id)
    if row.status == "published":
        raise Conflict("case_published", "Withdraw the case before deleting it.")
    await s.delete(row)
    await s.commit()
    return Response(status_code=204)
