"""The Reports area (24/11/2026, wave 1 of the plan in the vault: ``plano-area-de-reports``).

Only in the standalone Nagare (decision R4): a request signed by the Pampufa is refused.
Reading and exporting need ``read_reports`` (whoever reads metrics, R21) and the ``reports``
flag (Business plan, R20); the portfolio also needs ``reports_portfolio`` (Enterprise).

* ``GET /reports/templates`` — the catalogue the person can open.
* ``GET /reports/{template}`` — the report live, as the Document (see
  :mod:`backend.app.reports.documento`).
* ``GET /reports/{template}/export?format=xlsx|csv`` — the same Document as a spreadsheet.

Common query: ``period`` (``week``, ``month``, ``custom``), ``date`` (a day inside the
week or month; default the last complete one), ``from`` and ``to`` (``custom``), plus the
scope: ``board_id``, ``project_id`` or ``project_ids`` (comma separated). The impact report
(REP-19, NGK-206) takes ``board_ids`` (comma separated, up to 20), ``change_date`` and
``bulk_threshold``.

Wave 2 (25/11/2026): issued reports and client links (see :mod:`backend.app.reports.emitidos`).

* ``POST /reports/issued`` — issue a report (``issue_reports``): the Document is frozen.
* ``GET /reports/issued`` and ``GET /reports/issued/{id}`` — the history and one copy.
* ``GET /reports/issued/{id}/export`` — the frozen copy as a spreadsheet.
* ``POST /reports/issued/{id}/links`` and ``DELETE /reports/issued/{id}/links/{link_id}``
  — create (the token comes back once) and revoke a client link (``share_reports``).

The public page of a link is ``GET /public/reports/{token}`` (:mod:`.public`).
"""

from __future__ import annotations

import json
from datetime import UTC, date, datetime, timedelta
from typing import Any, Literal

from fastapi import APIRouter, Depends, Query, Response
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from ..db import iso, utcnow
from ..deps import (
    CurrentUser,
    check_flag,
    effective_flags,
    get_session,
    require_capability,
    require_flag,
    require_standalone,
)
from ..errors import ApiError, BadRequest, Forbidden, NotFound
from ..models import Project, ReportIssue, ReportLink, ReportSchedule, User, as_dict
from ..paging import Page, page_params, page_slice
from ..reports.agenda import next_run
from ..reports.catalogo import (
    TEMPLATES,
    can_read,
    check_issuable,
    check_reader,
    check_schedulable,
    template_or_400,
)
from ..reports.documento import PERIOD_KINDS, resolve_period
from ..reports.emitidos import (
    DEFAULT_LINK_DAYS,
    MAX_LINK_DAYS,
    link_projects,
    link_state,
    new_issue,
    new_token,
)
from ..reports.modelos import ReportRequest
from ..reports.planilha import file_name, to_csv, to_xlsx
from ..settings import zone
from ..tenancy import in_product, product_for_new_rows
from ..texts import set_locale

router = APIRouter(
    prefix="/reports",
    tags=["reports"],
    dependencies=[Depends(require_standalone), Depends(require_flag("reports"))],
)

__all__ = ["router"]

_CONTENT_TYPES = {
    "xlsx": "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
    "csv": "text/csv; charset=utf-8",
    "json": "application/json; charset=utf-8",
}


def _exported(document: dict[str, Any], format: str) -> bytes:
    """The document as a file: spreadsheet, CSV or (NGK-137, DVO-16) the JSON itself."""
    if format == "json":
        return json.dumps(document, ensure_ascii=False, indent=2, default=str).encode("utf-8")
    return to_xlsx(document) if format == "xlsx" else to_csv(document)


def _day(value: str | None, name: str) -> date | None:
    if not value:
        return None
    try:
        return date.fromisoformat(value[:10])
    except ValueError as exc:
        raise BadRequest(
            f"“{name}” is not a date (YYYY-MM-DD).", code="report_bad_date", details={name: value}
        ) from exc


def _text(value: Any) -> str | None:
    """A query value, or ``None`` (also for a ``Query`` default when called directly)."""
    return (value.strip() or None) if isinstance(value, str) else None


def report_query(
    period: str = Query("week", description="week, month or custom"),
    day: str | None = Query(None, alias="date", description="A day inside the week or month."),
    frm: str | None = Query(None, alias="from", description="First day (custom)."),
    to: str | None = Query(None, description="Last day (custom)."),
    board_id: str | None = Query(None),
    project_id: str | None = Query(None),
    project_ids: str | None = Query(None, description="Comma-separated project ids."),
    column_id: str | None = Query(None, description="A column of the board (REP-07)."),
    client: str | None = Query(None, description="REP-07: the client's name."),
    service_class: str | None = Query(None, description="REP-07: a class of service."),
    tag: str | None = Query(None, description="REP-07: a tag."),
    date_field: str | None = Query(None, description="REP-07: created (default) or delivered."),
    fields: str | None = Query(None, description="REP-07: comma-separated table columns."),
    deployment_id: str | None = Query(None, description="REP-17: the trail of one deploy."),
    board_ids: str | None = Query(None, description="REP-19: comma-separated board ids."),
    change_date: str | None = Query(None, description="REP-19: a change to measure (a day)."),
    bulk_threshold: str | None = Query(
        None, description="REP-19: movements in one minute that mark a load (0: off)."
    ),
) -> dict[str, Any]:
    if period not in PERIOD_KINDS:
        raise BadRequest(
            "The period is week, month or custom.",
            code="report_bad_period",
            details={"period": period},
        )
    change = _day(_text(change_date), "change_date")
    options = {
        "client": _text(client),
        "service_class": _text(service_class),
        "tag": _text(tag),
        "date_field": _text(date_field),
        "fields": _text(fields),
        "deployment_id": _text(deployment_id),
        "change_date": change.isoformat() if change else None,
        "bulk_threshold": _text(bulk_threshold),
    }
    return {
        "period": period,
        "ref": _day(day, "date"),
        "frm": _day(frm, "from"),
        "to": _day(to, "to"),
        "board_id": board_id or None,
        "project_id": project_id or None,
        "project_ids": [p for p in (project_ids or "").split(",") if p.strip()],
        "board_ids": [b.strip() for b in (_text(board_ids) or "").split(",") if b.strip()],
        "column_id": _text(column_id),
        "options": {key: value for key, value in options.items() if value},
    }


async def _build(
    s: AsyncSession, template_id: str, query: dict[str, Any], user: dict[str, Any]
) -> dict[str, Any]:
    template = template_or_400(template_id)
    check_reader(template, user)
    if template.flag != "reports":
        await check_flag(s, template.flag)
    tz = await s.run_sync(zone)
    today = datetime.now(UTC).astimezone(tz).date()
    try:
        period = resolve_period(
            query["period"],
            today=today,
            zone=tz,
            ref=query["ref"],
            frm=query["frm"],
            to=query["to"],
        )
    except ValueError as exc:
        raise BadRequest(str(exc), code="report_bad_period") from exc
    request = ReportRequest(
        period=period,
        user=user,
        board_id=query["board_id"],
        project_id=query["project_id"],
        project_ids=query["project_ids"],
        board_ids=list(query.get("board_ids") or []),
        column_id=query.get("column_id"),
        options=dict(query.get("options") or {}),
    )
    return await template.build(s, request)


@router.get("/templates", summary="The reports the person can open")
async def list_templates(
    s: AsyncSession = Depends(get_session),
    user: CurrentUser = Depends(require_capability("read_reports")),
) -> dict[str, Any]:
    flags = await effective_flags(s)
    return {
        "items": [
            {**t.card(), "available": bool(flags.get(t.flag, True)) and can_read(t, user)}
            for t in TEMPLATES.values()
        ]
    }


# ---------------------------------------------------------------------------
# issued reports and client links (wave 2, 25/11/2026)
# ---------------------------------------------------------------------------


class IssueIn(BaseModel):
    """``POST /reports/issued``: the template and the same parameters as the live report."""

    model_config = ConfigDict(populate_by_name=True, extra="forbid")

    template: str
    period: str = "week"
    date: str | None = None
    from_: str | None = Field(default=None, alias="from")
    to: str | None = None
    board_id: str | None = None
    project_id: str | None = None
    #: a list or a comma-separated string, like the query of the live report
    project_ids: list[str] | str | None = None
    #: a column of the board (wave 4: the homologation column of REP-14)
    column_id: str | None = None
    #: REP-19 (NGK-206): several boards, the change date and the load threshold
    board_ids: list[str] | str | None = None
    change_date: str | None = None
    bulk_threshold: int | None = Field(default=None, ge=0, le=10000)


class LinkIn(BaseModel):
    """``POST /reports/issued/{id}/links``: how many days the link lasts (R19)."""

    model_config = ConfigDict(extra="forbid")

    days: int = Field(default=DEFAULT_LINK_DAYS, ge=1, le=MAX_LINK_DAYS)


async def _people(s: AsyncSession, ids: set[str | None]) -> dict[str, str]:
    wanted = [i for i in ids if i]
    if not wanted:
        return {}
    return {u.id: u.name for u in await s.scalars(select(User).where(User.id.in_(wanted)))}


def _person(people: dict[str, str], user_id: str | None) -> dict[str, Any] | None:
    return {"id": user_id, "name": people.get(user_id, "—")} if user_id else None


def _shareable(template: str, document: dict[str, Any]) -> bool:
    try:
        link_projects(template, document)
    except ApiError:
        return False
    return True


def _issue_out(
    row: ReportIssue,
    people: dict[str, str],
    *,
    active_links: int | None = None,
    full: bool = False,
) -> dict[str, Any]:
    data = as_dict(row) or {}
    document = data.get("document") or {}
    period = document.get("period") or {}
    out: dict[str, Any] = {
        "id": data["id"],
        "product_id": data["product_id"],
        "template": data["template"],
        "code": data["code"],
        "title": data["title"],
        "subtitle": data.get("subtitle"),
        "params": data.get("params") or {},
        "period": {
            "kind": data["period_kind"],
            "from": data["period_from"],
            "to": data["period_to"],
            "label": period.get("label"),
        },
        "format_version": data["format_version"],
        "locale": data["locale"],
        "issued_at": data["issued_at"],
        "issued_by": _person(people, data.get("issued_by")),
        "shareable": _shareable(data["template"], document),
        "schedule_id": data.get("schedule_id"),
    }
    if active_links is not None:
        out["active_links"] = active_links
    if full:
        out["document"] = document
    return out


def _link_out(
    row: ReportLink, people: dict[str, str], projects: dict[str, str], now: datetime
) -> dict[str, Any]:
    data = as_dict(row) or {}
    return {
        "id": data["id"],
        "issue_id": data["issue_id"],
        "projects": [
            {"id": pid, "name": projects.get(str(pid), "—")} for pid in data["project_ids"] or []
        ],
        "expires_at": data["expires_at"],
        "created_at": data["created_at"],
        "created_by": _person(people, data.get("created_by")),
        "revoked_at": data.get("revoked_at"),
        "revoked_by": _person(people, data.get("revoked_by")),
        "access_count": int(data.get("access_count") or 0),
        "last_access_at": data.get("last_access_at"),
        "state": link_state(data, now),
    }


async def _issue_or_404(s: AsyncSession, issue_id: str) -> ReportIssue:
    row = await s.scalar(
        select(ReportIssue).where(ReportIssue.id == issue_id, *in_product(ReportIssue))
    )
    if row is None:
        raise NotFound("Issued report", issue_id, code="report_issue_not_found")
    return row


async def _links_of(s: AsyncSession, issue_id: str) -> list[ReportLink]:
    return list(
        (
            await s.scalars(
                select(ReportLink)
                .where(ReportLink.issue_id == issue_id, *in_product(ReportLink))
                .order_by(ReportLink.created_at.desc(), ReportLink.id.desc())
            )
        ).all()
    )


async def _project_names(s: AsyncSession) -> dict[str, str]:
    return {p.id: p.name for p in await s.scalars(select(Project).where(*in_product(Project)))}


@router.post("/issued", status_code=201, summary="Issue a report: freeze its Document")
async def issue_report(
    payload: IssueIn,
    s: AsyncSession = Depends(get_session),
    user: CurrentUser = Depends(require_capability("issue_reports")),
) -> dict[str, Any]:
    check_issuable(template_or_400(payload.template))
    project_ids = payload.project_ids
    if isinstance(project_ids, list):
        project_ids = ",".join(project_ids)
    query = report_query(
        period=payload.period,
        day=payload.date,
        frm=payload.from_,
        to=payload.to,
        board_id=payload.board_id,
        project_id=payload.project_id,
        project_ids=project_ids,
        column_id=payload.column_id,
        board_ids=",".join(_ids(payload.board_ids)),
        change_date=payload.change_date,
        bulk_threshold=None if payload.bulk_threshold is None else str(payload.bulk_threshold),
    )
    document = await _build(s, payload.template, query, user)
    row = new_issue(document, issued_by=user["id"])
    s.add(row)
    await s.commit()
    return _issue_out(row, {user["id"]: user["name"]}, active_links=0, full=True)


@router.get("/issued", summary="The issued reports, newest first")
async def list_issued(
    template: str | None = Query(None),
    limit: int = Query(50, ge=1, le=200),
    offset: int = Query(0, ge=0),
    s: AsyncSession = Depends(get_session),
    user: CurrentUser = Depends(require_capability("read_reports")),
) -> dict[str, Any]:
    conditions = [*in_product(ReportIssue)]
    if template:
        conditions.append(ReportIssue.template == template)
    total = await s.scalar(select(func.count()).select_from(ReportIssue).where(*conditions))
    rows = (
        await s.scalars(
            select(ReportIssue)
            .where(*conditions)
            .order_by(ReportIssue.issued_at.desc(), ReportIssue.id.desc())
            .limit(limit)
            .offset(offset)
        )
    ).all()
    now = iso(datetime.now(UTC))
    active: dict[str, int] = {}
    if rows:
        for issue_id, count in (
            await s.execute(
                select(ReportLink.issue_id, func.count())
                .where(
                    ReportLink.issue_id.in_([r.id for r in rows]),
                    ReportLink.revoked_at.is_(None),
                    ReportLink.expires_at > now,
                    *in_product(ReportLink),
                )
                .group_by(ReportLink.issue_id)
            )
        ).all():
            active[str(issue_id)] = int(count)
    people = await _people(s, {r.issued_by for r in rows})
    items = [_issue_out(r, people, active_links=active.get(r.id, 0)) for r in rows]
    return Page(limit, offset).envelope(items, int(total or 0))


@router.get("/issued/{id}", summary="One issued report, with its frozen Document")
async def get_issued(
    id: str,
    s: AsyncSession = Depends(get_session),
    user: CurrentUser = Depends(require_capability("read_reports")),
) -> dict[str, Any]:
    row = await _issue_or_404(s, id)
    # The links (who created them, how often they were opened) only for whoever can share.
    links = await _links_of(s, row.id) if user.has("share_reports") else []
    people = await _people(
        s, {row.issued_by} | {x.created_by for x in links} | {x.revoked_by for x in links}
    )
    now = datetime.now(UTC)
    projects = await _project_names(s) if links else {}
    out = _issue_out(
        row,
        people,
        active_links=sum(1 for x in links if link_state(as_dict(x) or {}, now) == "active"),
        full=True,
    )
    out["links"] = [_link_out(x, people, projects, now) for x in links]
    return out


@router.get("/issued/{id}/export", summary="An issued report as a spreadsheet (xlsx or csv)")
async def export_issued(
    id: str,
    format: str = Query("xlsx", pattern="^(xlsx|csv|json)$"),
    s: AsyncSession = Depends(get_session),
    user: CurrentUser = Depends(require_capability("read_reports")),
) -> Response:
    row = await _issue_or_404(s, id)
    # The sheet's own labels in the language the frozen texts were written in.
    set_locale(row.locale)
    document = row.document
    content = _exported(document, format)
    name = file_name(document, format)
    return Response(
        content=content,
        media_type=_CONTENT_TYPES[format],
        headers={"Content-Disposition": f'attachment; filename="{name}"'},
    )


@router.post("/issued/{id}/links", status_code=201, summary="Create a client link (shown once)")
async def create_link(
    id: str,
    payload: LinkIn | None = None,
    s: AsyncSession = Depends(get_session),
    user: CurrentUser = Depends(require_capability("share_reports")),
) -> dict[str, Any]:
    row = await _issue_or_404(s, id)
    project_ids = link_projects(row.template, row.document)
    days = (payload or LinkIn()).days
    token, token_hash = new_token()
    now = datetime.now(UTC)
    link = ReportLink(
        product_id=row.product_id,
        issue_id=row.id,
        token_hash=token_hash,
        project_ids=project_ids,
        expires_at=iso(now + timedelta(days=days)),
        created_by=user["id"],
        created_at=iso(now),
    )
    s.add(link)
    await s.commit()
    out = _link_out(link, {user["id"]: user["name"]}, await _project_names(s), now)
    # The token exists only in this answer: the database keeps its SHA-256.
    out["token"] = token
    out["path"] = f"/r/{token}"
    return out


@router.delete("/issued/{id}/links/{link_id}", summary="Revoke a client link")
async def revoke_link(
    id: str,
    link_id: str,
    s: AsyncSession = Depends(get_session),
    user: CurrentUser = Depends(require_capability("share_reports")),
) -> dict[str, Any]:
    row = await _issue_or_404(s, id)
    link = await s.scalar(
        select(ReportLink).where(
            ReportLink.id == link_id, ReportLink.issue_id == row.id, *in_product(ReportLink)
        )
    )
    if link is None:
        raise NotFound("Report link", link_id, code="report_link_not_found")
    if link.revoked_at is None:
        link.revoked_at = utcnow()
        link.revoked_by = user["id"]
        await s.commit()
    people = await _people(s, {link.created_by, link.revoked_by})
    return _link_out(link, people, await _project_names(s), datetime.now(UTC))


# ---------------------------------------------------------------------------
# schedules (wave 3, NGK-121, 29/11/2026; R25, R32, R33)
# ---------------------------------------------------------------------------


class ScheduleIn(BaseModel):
    """``POST /reports/schedules``: the report, its scope and when it is issued."""

    model_config = ConfigDict(extra="forbid")

    template: str
    cadence: Literal["weekly", "monthly"] = "weekly"
    #: weekly: 0 = Monday ... 6 = Sunday (default Monday)
    weekday: int | None = Field(default=None, ge=0, le=6)
    #: monthly: 1 to 28 (default 1)
    day: int | None = Field(default=None, ge=1, le=28)
    hour: int = Field(default=8, ge=0, le=23)
    board_id: str | None = None
    project_id: str | None = None
    project_ids: list[str] | str | None = None
    #: a column of the board (wave 4: the homologation column of REP-14)
    column_id: str | None = None


class SchedulePatch(BaseModel):
    """``PATCH /reports/schedules/{id}``: pause or resume, or change when it runs."""

    model_config = ConfigDict(extra="forbid")

    active: bool | None = None
    cadence: Literal["weekly", "monthly"] | None = None
    weekday: int | None = Field(default=None, ge=0, le=6)
    day: int | None = Field(default=None, ge=1, le=28)
    hour: int | None = Field(default=None, ge=0, le=23)


def _ids(value: list[str] | str | None) -> list[str]:
    if isinstance(value, str):
        value = value.split(",")
    return [v.strip() for v in value or [] if v and v.strip()]


def _schedule_out(row: ReportSchedule, people: dict[str, str]) -> dict[str, Any]:
    data = as_dict(row) or {}
    template = TEMPLATES.get(data["template"])
    return {
        "id": data["id"],
        "product_id": data["product_id"],
        "template": data["template"],
        "code": template.code if template else data["template"],
        "params": data.get("params") or {},
        "cadence": data["cadence"],
        "weekday": data.get("weekday"),
        "day": data.get("day"),
        "hour": data["hour"],
        "active": bool(data["active"]),
        "owner": _person(people, data["owner_id"]),
        "next_run_at": data["next_run_at"],
        "last_run_at": data.get("last_run_at"),
        "last_issue_id": data.get("last_issue_id"),
        "last_error": data.get("last_error"),
        "created_at": data["created_at"],
    }


async def _schedule_or_404(s: AsyncSession, schedule_id: str, user: CurrentUser) -> ReportSchedule:
    row = await s.scalar(
        select(ReportSchedule).where(ReportSchedule.id == schedule_id, *in_product(ReportSchedule))
    )
    # Someone else's schedule is invisible to whoever does not manage the workspace (R33).
    if row is None or (row.owner_id != user["id"] and not user.is_admin):
        raise NotFound("Report schedule", schedule_id, code="report_schedule_not_found")
    return row


async def _first_run(
    s: AsyncSession, cadence: str, weekday: int | None, day: int | None, hour: int
) -> str:
    tz = await s.run_sync(zone)
    return iso(next_run(cadence, weekday, day, hour, tz, datetime.now(UTC)))


@router.get("/schedules", summary="The report schedules: the person's own (all, for admins)")
async def list_schedules(
    page: Page = Depends(page_params(200)),
    s: AsyncSession = Depends(get_session),
    user: CurrentUser = Depends(require_capability("read_reports")),
) -> dict[str, Any]:
    query = select(ReportSchedule).where(*in_product(ReportSchedule))
    if not user.is_admin:
        query = query.where(ReportSchedule.owner_id == user["id"])
    rows = (
        await s.scalars(query.order_by(ReportSchedule.created_at.desc(), ReportSchedule.id.desc()))
    ).all()
    shown, total = page_slice(rows, page)
    people = await _people(s, {r.owner_id for r in shown})
    return page.envelope([_schedule_out(r, people) for r in shown], total)


@router.post("/schedules", status_code=201, summary="Schedule a report (issued by itself)")
async def create_schedule(
    payload: ScheduleIn,
    s: AsyncSession = Depends(get_session),
    user: CurrentUser = Depends(require_capability("issue_reports")),
) -> dict[str, Any]:
    weekday = (
        (payload.weekday if payload.weekday is not None else 0)
        if payload.cadence == "weekly"
        else None
    )
    day = (payload.day or 1) if payload.cadence == "monthly" else None
    check_schedulable(template_or_400(payload.template))
    project_ids = _ids(payload.project_ids)
    # The report must open with this scope now; otherwise every run would fail.
    await _build(
        s,
        payload.template,
        report_query(
            period="week" if payload.cadence == "weekly" else "month",
            day=None,
            frm=None,
            to=None,
            board_id=payload.board_id,
            project_id=payload.project_id,
            project_ids=",".join(project_ids),
            column_id=payload.column_id,
        ),
        user,
    )
    row = ReportSchedule(
        product_id=product_for_new_rows(),
        template=payload.template,
        params={
            "board_id": payload.board_id or None,
            "project_id": payload.project_id or None,
            "project_ids": project_ids,
            "column_id": payload.column_id or None,
        },
        cadence=payload.cadence,
        weekday=weekday,
        day=day,
        hour=payload.hour,
        owner_id=user["id"],
        active=True,
        next_run_at=await _first_run(s, payload.cadence, weekday, day, payload.hour),
        created_at=utcnow(),
    )
    s.add(row)
    await s.commit()
    return _schedule_out(row, {user["id"]: user["name"]})


@router.patch("/schedules/{id}", summary="Pause, resume or change a report schedule")
async def update_schedule(
    id: str,
    payload: SchedulePatch,
    s: AsyncSession = Depends(get_session),
    user: CurrentUser = Depends(require_capability("issue_reports")),
) -> dict[str, Any]:
    row = await _schedule_or_404(s, id, user)
    changes = payload.model_dump(exclude_unset=True)
    if row.owner_id != user["id"] and set(changes) - {"active"}:
        # Admins see and pause the others' schedules, nothing more (R33).
        raise Forbidden(
            "Only the owner changes when a schedule runs; you can pause or resume it.",
            code="report_schedule_not_yours",
        )
    cadence = changes.get("cadence", row.cadence)
    weekday = changes.get("weekday", row.weekday) if cadence == "weekly" else None
    day = changes.get("day", row.day) if cadence == "monthly" else None
    if cadence == "weekly" and weekday is None:
        weekday = 0
    if cadence == "monthly" and day is None:
        day = 1
    hour = changes.get("hour", row.hour)
    timing = (cadence, weekday, day, hour) != (row.cadence, row.weekday, row.day, row.hour)
    resumed = changes.get("active") is True and not row.active
    row.cadence, row.weekday, row.day, row.hour = cadence, weekday, day, hour
    if "active" in changes and changes["active"] is not None:
        row.active = bool(changes["active"])
    if timing or resumed:
        # Resuming never issues the runs missed while paused: the next one is in the future.
        row.next_run_at = await _first_run(s, cadence, weekday, day, hour)
    await s.commit()
    people = await _people(s, {row.owner_id})
    return _schedule_out(row, people)


@router.delete("/schedules/{id}", status_code=204, summary="Delete a report schedule")
async def delete_schedule(
    id: str,
    s: AsyncSession = Depends(get_session),
    user: CurrentUser = Depends(require_capability("issue_reports")),
) -> Response:
    row = await _schedule_or_404(s, id, user)
    if row.owner_id != user["id"]:
        raise Forbidden("Only the owner deletes a schedule.", code="report_schedule_not_yours")
    await s.delete(row)
    await s.commit()
    return Response(status_code=204)


@router.get("/{template}", summary="One report, live, as a Document")
async def get_report(
    template: str,
    query: dict[str, Any] = Depends(report_query),
    s: AsyncSession = Depends(get_session),
    user: CurrentUser = Depends(require_capability("read_reports")),
) -> dict[str, Any]:
    return await _build(s, template, query, user)


@router.get("/{template}/export", summary="One report as a spreadsheet (xlsx or csv) or JSON")
async def export_report(
    template: str,
    format: str = Query("xlsx", pattern="^(xlsx|csv|json)$"),
    query: dict[str, Any] = Depends(report_query),
    s: AsyncSession = Depends(get_session),
    user: CurrentUser = Depends(require_capability("read_reports")),
) -> Response:
    document = await _build(s, template, query, user)
    content = _exported(document, format)
    name = file_name(document, format)
    return Response(
        content=content,
        media_type=_CONTENT_TYPES[format],
        headers={"Content-Disposition": f'attachment; filename="{name}"'},
    )
