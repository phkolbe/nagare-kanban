"""The portfolio: projects that walk through phases, and what waits for a person
(NGK-149, PF1–PF15 of 28/12/2026, decisoes-nagare §38; the spec is portfolio-nagare).

* **The phase rules the status (PF8).** While the portfolio is on, changing the status by the
  API or the MCP moves the project to the first phase of that status, with the same rules as
  moving it by hand. ``on_hold`` stays apart: the project keeps its phase, leaves its slot and
  pauses as NGK-245 made it (``on_hold``), and coming back returns it to the phase it kept.
* **Limit per phase (PF6).** Over it, the default (``signal``) lets the project in with a
  reason and marks the phase; ``block`` refuses. Projects on hold do not occupy a slot.
* **A reason** is asked to go back, to close and to pass a limit. Placing a project that
  already exists asks none: nothing is moving, somebody is telling where it already was.
* **Closing waits (PF7)** for the cards in progress; the backlog may stay.
* **The history** keeps when, who and why. The real dates of a project that already existed
  are kept as *informed* (PF11), and a date nobody informed stays empty: none is invented.
  The first commitment and the first delivery are never erased.
* **Placed** means: in a phase in use whose status is the project's. When the portfolio was
  off and the status changed meanwhile, the two disagree and the project goes back to the
  list of those to place.

Only the standalone Nagare has it (PF9); projects kept by another service
(``external_source``) are left out. Every read and write of this module happens with the flag
on; with it off, ``projects`` behaves exactly as before.
"""

from __future__ import annotations

from collections.abc import Iterable, Sequence
from datetime import date, datetime, time
from itertools import pairwise
from typing import Any
from zoneinfo import ZoneInfo

from sqlalchemy import case, delete, func, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from . import on_hold
from .db import advisory_lock, new_id, utcnow
from .deps import is_flag_effective
from .errors import BadRequest, Conflict
from .instants import from_iso, to_iso
from .models import (
    PRODUCT_STANDALONE,
    Blocker,
    Board,
    BoardColumn,
    Card,
    CardDependency,
    CardMovement,
    FeatureFlag,
    ProductSettings,
    Project,
    ProjectPhase,
    ProjectPhaseChange,
    User,
    as_dict,
)
from .settings import zone as settings_zone
from .tenancy import product_for_new_rows
from .texts import N_, _

__all__ = [
    "CLOSED",
    "FLAG",
    "LIMIT_POLICIES",
    "OUTCOMES",
    "born",
    "cards_in_progress",
    "change_phase",
    "change_status",
    "clean_reason",
    "counts",
    "history",
    "is_on",
    "kept_here",
    "label",
    "limit_policy",
    "lock",
    "phase_or_400",
    "phase_out",
    "phases",
    "place",
    "placed_phase",
    "record_birth",
    "reread",
    "rewrite_dates",
    "save_phases",
    "suggested_phase",
    "waiting",
]

FLAG = "project_portfolio"
CLOSED = "closed"
#: How a project ends: what a closing phase gives it, by the person's choice.
OUTCOMES: tuple[str, ...] = ("done", "cancelled")
LIMIT_POLICIES: tuple[str, ...] = ("signal", "block")
MAX_PHASES = 12

#: The names of the phases the product is born with (ng_0028), translated on reading.
PHASE_LABELS: dict[str, str] = {
    "idea": N_("Idea"),
    "validation": N_("Validation"),
    "building": N_("Building"),
    "live": N_("Live"),
    "evolution": N_("Evolution"),
    "closed": N_("Closed"),
}
_RANK = {"discovery": 0, "active": 1, CLOSED: 2}

Row = dict[str, Any]


# ---------------------------------------------------------------------------
# reading
# ---------------------------------------------------------------------------


async def is_on(s: AsyncSession) -> bool:
    """Whether the portfolio works here: standalone Nagare, flag row there and effective."""
    if product_for_new_rows() != PRODUCT_STANDALONE:
        return False
    # ``is_flag_effective`` says yes to a flag with no row; the portfolio is born off.
    return await s.get(FeatureFlag, FLAG) is not None and await is_flag_effective(s, FLAG)


def kept_here(project: Row) -> bool:
    """A project kept by another service (the SR GJ) keeps its own status: not ours."""
    return not project.get("external_source")


def label(phase: Row) -> str:
    if phase.get("name"):
        return str(phase["name"])
    key = str(phase["key"])
    return _(PHASE_LABELS[key]) if key in PHASE_LABELS else key


async def lock(s: AsyncSession) -> None:
    """One change of the portfolio at a time: the limit counts the other projects."""
    await advisory_lock(s, "portfolio", PRODUCT_STANDALONE)


async def reread(s: AsyncSession, project: Row) -> Row:
    """The project as it is now that the lock is held."""
    fresh = as_dict(await s.get(Project, project["id"], populate_existing=True)) or {}
    return {**project, **fresh}


async def phases(s: AsyncSession, *, archived: bool = False) -> list[Row]:
    """The phases in order; with ``archived``, the removed ones too (for the history)."""
    stmt = select(ProjectPhase).where(ProjectPhase.product_id == PRODUCT_STANDALONE)
    if not archived:
        stmt = stmt.where(ProjectPhase.archived.is_(False))
    rows = await s.scalars(stmt.order_by(ProjectPhase.position, ProjectPhase.id))
    return [as_dict(row) or {} for row in rows]


async def limit_policy(s: AsyncSession) -> str:
    value = await s.scalar(
        select(ProductSettings.portfolio_limit_policy).where(
            ProductSettings.product_id == PRODUCT_STANDALONE
        )
    )
    return str(value) if value in LIMIT_POLICIES else LIMIT_POLICIES[0]


def placed_phase(project: Row, in_use: Sequence[Row]) -> Row | None:
    """The project's phase, or ``None`` when somebody still has to place it."""
    phase = next((p for p in in_use if p["id"] == project.get("phase_id")), None)
    if phase is None:
        return None
    status = project.get("status")
    if status == on_hold.ON_HOLD:
        return phase if phase["status"] != CLOSED else None
    expected = CLOSED if status in OUTCOMES else status
    return phase if phase["status"] == expected else None


async def _projects(s: AsyncSession) -> list[Row]:
    rows = await s.scalars(
        select(Project).where(
            Project.product_id == PRODUCT_STANDALONE,
            Project.archived.is_(False),
            Project.external_source.is_(None),
        )
    )
    return [as_dict(row) or {} for row in rows]


def counts(projects: Iterable[Row], in_use: Sequence[Row]) -> dict[str, dict[str, int]]:
    """``{phase_id: {"count": occupying a slot, "on_hold": waiting}}`` (OH: no slot)."""
    out = {p["id"]: {"count": 0, "on_hold": 0} for p in in_use}
    for project in projects:
        phase = placed_phase(project, in_use)
        if phase is not None:
            key = "on_hold" if project["status"] == on_hold.ON_HOLD else "count"
            out[phase["id"]][key] += 1
    return out


def phase_out(phase: Row, held: dict[str, int] | None = None) -> Row:
    held = held or {"count": 0, "on_hold": 0}
    limit = phase["limit_max"]
    return {
        "id": phase["id"],
        "key": phase["key"],
        "name": phase["name"],
        "label": label(phase),
        "status": phase["status"],
        "position": int(phase["position"]),
        "limit_max": limit,
        "is_commitment": bool(phase["is_commitment"]),
        "is_delivery": bool(phase["is_delivery"]),
        "count": held["count"],
        "on_hold_count": held["on_hold"],
        "over": limit is not None and held["count"] > int(limit),
    }


async def cards_in_progress(s: AsyncSession, project_id: str) -> list[Row]:
    """The committed cards nobody delivered yet: what closing the project waits for (PF7)."""
    rows = await s.execute(
        select(
            Card.id,
            Card.key,
            Card.title,
            Card.board_id,
            Board.name.label("board_name"),
            BoardColumn.name.label("column_name"),
            Card.committed_at,
        )
        .join(Board, Board.id == Card.board_id)
        .join(BoardColumn, BoardColumn.id == Card.column_id)
        .where(
            Card.project_id == project_id,
            Card.archived.is_(False),
            Card.committed_at.is_not(None),
            Card.delivered_at.is_(None),
            Board.kind == "operational",
            Board.archived.is_(False),
        )
        .order_by(Card.committed_at, Card.key)
    )
    return [dict(row._mapping) for row in rows]


def suggested_phase(project: Row, in_use: Sequence[Row], delivered: int) -> Row | None:
    """Where the helper proposes to place a project, from its status and its deliveries."""
    status = project["status"]
    if status in OUTCOMES:
        return next((p for p in in_use if p["status"] == CLOSED), None)
    if status == "discovery":
        return next((p for p in in_use if p["status"] == "discovery"), None)
    wanted = "is_delivery" if delivered else "is_commitment"
    return next((p for p in in_use if p[wanted]), None)


async def _lines(s: AsyncSession, project_id: str) -> list[Row]:
    rows = await s.scalars(
        select(ProjectPhaseChange)
        .where(ProjectPhaseChange.project_id == project_id)
        .order_by(ProjectPhaseChange.at, ProjectPhaseChange.id)
    )
    return [as_dict(row) or {} for row in rows]


async def history(s: AsyncSession, project_id: str) -> list[Row]:
    """Every change of the project in the portfolio, the newest first."""
    names = {p["id"]: label(p) for p in await phases(s, archived=True)}
    rows = await s.execute(
        select(ProjectPhaseChange, User.name.label("actor_name"))
        .outerjoin(User, User.id == ProjectPhaseChange.actor_id)
        .where(ProjectPhaseChange.project_id == project_id)
        # In the same instant, being placed comes before whatever happened next.
        .order_by(
            ProjectPhaseChange.at.desc(),
            case((ProjectPhaseChange.kind == "positioned", 0), else_=1).desc(),
            ProjectPhaseChange.id.desc(),
        )
    )
    out = []
    for row in rows:
        line = as_dict(row[0]) or {}
        line.pop("product_id", None)
        out.append(
            {
                **line,
                "from_phase": names.get(line["from_phase_id"]),
                "to_phase": names.get(line["to_phase_id"]),
                "actor_name": row._mapping["actor_name"],
            }
        )
    return out


# ---------------------------------------------------------------------------
# the rules
# ---------------------------------------------------------------------------


def clean_reason(reason: str | None) -> str | None:
    return " ".join(str(reason or "").split()) or None


def _write(s: AsyncSession, project_id: str, user: Row, now: str, **values: Any) -> None:
    s.add(
        ProjectPhaseChange(
            id=new_id(),
            product_id=PRODUCT_STANDALONE,
            project_id=project_id,
            actor_id=user.get("id"),
            recorded_at=now,
            **{"at": now, **values},
        )
    )


async def _over_limit(s: AsyncSession, phase: Row, in_use: Sequence[Row], project_id: str) -> bool:
    """Whether ``project_id`` coming in passes the phase's limit; refuses when it blocks."""
    limit = phase["limit_max"]
    if limit is None:
        return False
    others = [p for p in await _projects(s) if p["id"] != project_id]
    held = counts(others, in_use)[phase["id"]]["count"]
    if held + 1 <= int(limit):
        return False
    if await limit_policy(s) == "block":
        raise Conflict(
            "phase_limit_exceeded",
            f"“{label(phase)}” is at its limit of {limit}.",
            {"phase_id": phase["id"], "phase": label(phase), "count": held, "limit": int(limit)},
        )
    return True


def _ask_reason(reason: str | None, why: list[str], phase: Row) -> None:
    if why and not reason:
        raise BadRequest(
            f"Say why: this change needs a reason ({', '.join(why)}).",
            code="phase_reason_required",
            details={"why": why, "phase_id": phase["id"], "phase": label(phase)},
        )


async def _assert_can_close(s: AsyncSession, project: Row) -> None:
    cards = await cards_in_progress(s, project["id"])
    if cards:
        shown = ", ".join(c["key"] for c in cards[:10]) + (", …" if len(cards) > 10 else "")
        raise Conflict(
            "project_has_cards_in_progress",
            f"{project['key']} still has {len(cards)} card(s) in progress ({shown}); "
            "deliver, discard or cancel them before closing it.",
            {
                "project_id": project["id"],
                "project_key": project["key"],
                "card_count": len(cards),
                "cards": cards[:50],
            },
        )


def _outcome(phase: Row, outcome: str | None) -> str:
    """The status a phase gives the project."""
    if phase["status"] != CLOSED:
        return str(phase["status"])
    if outcome not in OUTCOMES:
        raise BadRequest(
            "Say how the project ended: done or cancelled.",
            code="phase_outcome_required",
            details={"allowed": list(OUTCOMES), "phase_id": phase["id"]},
        )
    return outcome


async def _first_dates(
    s: AsyncSession, project: Row, target: Row, in_use: Sequence[Row], now: str
) -> Row:
    """The first commitment and the first delivery, when the project reaches them now.

    Only for who is known to have never reached the point: a project placed after it with no
    date informed passed there one day nobody told, and today is not that day.
    """
    if target["status"] == CLOSED:
        return {}
    known = {p["id"]: p for p in await phases(s, archived=True)}
    seen = [
        known[line["to_phase_id"]]
        for line in await _lines(s, project["id"])
        if line["to_phase_id"] in known and known[line["to_phase_id"]]["status"] != CLOSED
    ]
    out: Row = {}
    for mark, field in (
        ("is_commitment", "phase_committed_at"),
        ("is_delivery", "phase_delivered_at"),
    ):
        point = next(p for p in in_use if p[mark])
        if project.get(field) or target["position"] < point["position"]:
            continue
        before = (
            all(p["position"] < point["position"] for p in seen)
            if seen
            else project["status"] == "discovery"
        )
        if before:
            out[field] = now
    return out


async def change_phase(
    s: AsyncSession,
    user: Row,
    project: Row,
    target: Row,
    in_use: Sequence[Row],
    *,
    reason: str | None,
    outcome: str | None,
    now: str,
) -> Row:
    """Move the project to ``target`` (no commit): the fields to write on it, or ``{}``.

    The caller holds :func:`lock` and read the project after taking it.
    """
    before = placed_phase(project, in_use)
    status = _outcome(target, outcome)
    reason = clean_reason(reason)
    if before is not None and before["id"] == target["id"]:
        if status == project["status"] or project["status"] == on_hold.ON_HOLD:
            return {}
        # The same closing phase with the other outcome: finished ↔ cancelled.
        _ask_reason(reason, ["closing"], target)
        _write(
            s,
            project["id"],
            user,
            now,
            kind="outcome",
            from_phase_id=target["id"],
            to_phase_id=target["id"],
            status=status,
            reason=reason,
        )
        return {"status": status}

    closing = target["status"] == CLOSED
    if project["status"] == on_hold.ON_HOLD and not closing:
        raise on_hold.refusal(project, "it keeps its phase.")
    was_closed = project["status"] in OUTCOMES
    if closing and not was_closed:
        await _assert_can_close(s, project)
    over = await _over_limit(s, target, in_use, project["id"])
    if before is not None:
        backward = target["position"] < before["position"]
    else:
        now_rank = _RANK[CLOSED if was_closed else project["status"]] if not closing else 0
        backward = _RANK[target["status"]] < now_rank
    why = [
        name
        for name, asked in (("closing", closing), ("backward", backward), ("over_limit", over))
        if asked
    ]
    _ask_reason(reason, why, target)
    fields = {
        "status": status,
        "phase_id": target["id"],
        "phase_since": now,
        **await _first_dates(s, project, target, in_use, now),
    }
    _write(
        s,
        project["id"],
        user,
        now,
        kind="moved",
        from_phase_id=before["id"] if before else None,
        to_phase_id=target["id"],
        status=status,
        reason=reason,
        is_backward=backward,
        over_limit=over,
    )
    return fields


async def change_status(
    s: AsyncSession, user: Row, project: Row, fields: Row, *, reason: str | None, now: str
) -> Row:
    """What a new ``status`` means with the portfolio on (no commit): the fields to write.

    Same status, nothing; ``on_hold`` keeps the phase; back from it, the phase it kept
    (whatever open status was asked); any other, the first phase of that status.
    """
    wanted, current = fields.get("status"), project["status"]
    if not wanted or wanted == current:
        return {}
    in_use = await phases(s)
    before = placed_phase(project, in_use)
    here = before["id"] if before else None
    reason = clean_reason(reason)

    if wanted == on_hold.ON_HOLD:
        if current in OUTCOMES:
            raise Conflict(
                "project_closed",
                f"{project['key']} is closed; move it back to a phase before putting it on hold.",
                {"project_id": project["id"], "status": current},
            )
        _write(
            s,
            project["id"],
            user,
            now,
            kind="hold",
            from_phase_id=here,
            to_phase_id=here,
            status=wanted,
            reason=clean_reason(fields.get("on_hold_reason")),
        )
        return {}

    if current == on_hold.ON_HOLD and wanted not in OUTCOMES:
        if before is None or wanted in ("active", before["status"]):
            over = before is not None and await _over_limit(s, before, in_use, project["id"])
            if before is not None:
                _ask_reason(reason, ["over_limit"] if over else [], before)
            status = before["status"] if before else wanted
            _write(
                s,
                project["id"],
                user,
                now,
                kind="resumed",
                from_phase_id=here,
                to_phase_id=here,
                status=status,
                reason=reason,
                over_limit=over,
            )
            return {"status": status}
        # Back from the hold and back in the phases, in one request.
        _write(
            s,
            project["id"],
            user,
            now,
            kind="resumed",
            from_phase_id=here,
            to_phase_id=here,
            status=before["status"],
            reason=reason,
        )
        project = {**project, "status": before["status"]}
        await s.flush()

    closing = wanted in OUTCOMES
    if closing and before is not None and before["status"] == CLOSED:
        target: Row | None = before
    else:
        target = _first_of(in_use, CLOSED if closing else wanted)
    return await change_phase(
        s, user, project, target, in_use, reason=reason, outcome=wanted, now=now
    )


def _first_of(in_use: Sequence[Row], status: str) -> Row:
    phase = next((p for p in in_use if p["status"] == status), None)
    if phase is None:
        raise Conflict(
            "no_phase_for_status",
            f"The portfolio has no phase that leaves a project as “{status}”.",
            {"status": status},
        )
    return phase


async def born(
    s: AsyncSession,
    user: Row,
    project_id: str,
    *,
    phase_id: str | None,
    status: str | None,
    hold_reason: str | None,
    reason: str | None,
    now: str,
) -> tuple[Row, Row]:
    """A new project's phase: ``(its fields, its first history line)`` (no commit).

    ``phase_id`` when the person chose; else the first phase of the ``status`` asked; with
    neither, the first phase of all. ``status`` ``on_hold`` holds it in the first phase.
    """
    in_use = await phases(s)
    held = status == on_hold.ON_HOLD
    outcome = status if status in OUTCOMES else None
    if phase_id:
        phase = phase_or_400(in_use, phase_id)
    elif status and not held:
        phase = _first_of(in_use, CLOSED if outcome else status)
    else:
        phase = in_use[0]
    given = _outcome(phase, outcome)
    held = held and phase["status"] != CLOSED
    over = False if held else await _over_limit(s, phase, in_use, project_id)
    reason = clean_reason(reason)
    _ask_reason(reason, ["over_limit"] if over else [], phase)
    fields: Row = {
        "phase_id": phase["id"],
        "phase_since": now,
        "status": on_hold.ON_HOLD if held else given,
    }
    if phase["status"] != CLOSED:
        for mark, field in (
            ("is_commitment", "phase_committed_at"),
            ("is_delivery", "phase_delivered_at"),
        ):
            if phase["position"] >= next(p for p in in_use if p[mark])["position"]:
                fields[field] = now
    line = {
        "kind": "created",
        "from_phase_id": None,
        "to_phase_id": phase["id"],
        "status": fields["status"],
        "reason": reason or (clean_reason(hold_reason) if held else None),
        "over_limit": over,
    }
    return fields, line


def record_birth(s: AsyncSession, project_id: str, user: Row, now: str, line: Row) -> None:
    """The first history line, after the project itself reached the database."""
    _write(s, project_id, user, now, **line)


def phase_or_400(in_use: Sequence[Row], phase_id: str) -> Row:
    """A phase in use by id or by key."""
    phase = next((p for p in in_use if phase_id in (p["id"], p["key"])), None)
    if phase is None:
        raise BadRequest(
            "That phase does not exist in the portfolio.",
            code="phase_not_found",
            details={"phase_id": phase_id, "allowed": [p["key"] for p in in_use]},
        )
    return phase


# ---------------------------------------------------------------------------
# placing a project that already exists, with its real dates (PF11)
# ---------------------------------------------------------------------------


def _moments(
    dates: dict[str, str], in_use: Sequence[Row], current: Row, tz: ZoneInfo, ceiling: str
) -> list[tuple[Row, str]]:
    """``[(phase, instant)]`` in the order of the phases, checked.

    A day is kept as its noon in the workspace's time zone (now, when it is today), so it
    stays the same day on every screen.
    """
    limit = from_iso(ceiling)
    assert limit is not None
    out: list[tuple[Row, str]] = []
    given = {phase_or_400(in_use, key)["id"]: day for key, day in dates.items() if day}
    for phase in in_use:
        if phase["id"] not in given:
            continue
        if phase["position"] > current["position"]:
            raise BadRequest(
                "A date was informed for a phase after the project's own.",
                code="phase_date_after_current",
                details={"phase_id": phase["id"], "phase": label(phase)},
            )
        try:
            day = date.fromisoformat(str(given[phase["id"]]))
        except ValueError:
            raise BadRequest(
                "Send the date as YYYY-MM-DD.",
                code="invalid_date",
                details={"phase_id": phase["id"], "value": given[phase["id"]]},
            ) from None
        if day > limit.astimezone(tz).date():
            raise BadRequest(
                "The date is after today, or after the project's next change of phase.",
                code="phase_date_in_future",
                details={"phase_id": phase["id"], "phase": label(phase), "value": str(day)},
            )
        moment = min(datetime.combine(day, time(12, 0), tzinfo=tz), limit)
        out.append((phase, to_iso(moment)))
    for (_before, earlier), (phase, later) in pairwise(out):
        if later < earlier:
            raise BadRequest(
                "The dates go backwards: a phase cannot start before the one before it.",
                code="phase_dates_out_of_order",
                details={"phase_id": phase["id"], "phase": label(phase)},
            )
    return out


def _write_placement(
    s: AsyncSession,
    project_id: str,
    user: Row,
    now: str,
    current: Row,
    status: str,
    moments: Sequence[tuple[Row, str]],
    *,
    at: str,
    over: bool,
) -> None:
    """The informed lines, and one for the project's phase when nobody knew its date."""
    came_from = None
    for phase, moment in moments:
        last = phase["id"] == current["id"]
        _write(
            s,
            project_id,
            user,
            now,
            at=moment,
            kind="positioned",
            from_phase_id=came_from,
            to_phase_id=phase["id"],
            status=status if last else phase["status"] if phase["status"] != CLOSED else None,
            informed=True,
            over_limit=over and last,
        )
        came_from = phase["id"]
    if came_from != current["id"]:
        _write(
            s,
            project_id,
            user,
            now,
            at=at,
            kind="positioned",
            from_phase_id=came_from,
            to_phase_id=current["id"],
            status=status,
            over_limit=over,
        )


async def place(
    s: AsyncSession,
    user: Row,
    project: Row,
    target: Row,
    in_use: Sequence[Row],
    *,
    dates: dict[str, str],
    outcome: str | None,
    now: str,
) -> Row:
    """Say where a project that already exists is (no commit): the fields to write.

    No reason and no blocking: it was already there. The phase only shows it is over.
    """
    if placed_phase(project, in_use) is not None:
        raise Conflict(
            "project_already_placed",
            f"{project['key']} already has its phase; move it instead.",
            {"project_id": project["id"], "phase_id": project["phase_id"]},
        )
    was_closed = project["status"] in OUTCOMES
    held = project["status"] == on_hold.ON_HOLD and target["status"] != CLOSED
    status = _outcome(target, outcome or (project["status"] if was_closed else None))
    if target["status"] == CLOSED and not was_closed:
        await _assert_can_close(s, project)
    moments = _moments(dates, in_use, target, await s.run_sync(settings_zone), now)
    limit = target["limit_max"]
    over = False
    if limit is not None and not held:
        others = [p for p in await _projects(s) if p["id"] != project["id"]]
        over = counts(others, in_use)[target["id"]]["count"] + 1 > int(limit)
    if held:
        status = on_hold.ON_HOLD
    _write_placement(s, project["id"], user, now, target, status, moments, at=now, over=over)
    at = {phase["id"]: moment for phase, moment in moments}
    marks = {m: next(p for p in in_use if p[m])["id"] for m in ("is_commitment", "is_delivery")}
    return {
        "status": status,
        "phase_id": target["id"],
        "phase_since": at.get(target["id"]),
        # The first ones are never erased: an older record wins over what is informed now.
        "phase_committed_at": project.get("phase_committed_at") or at.get(marks["is_commitment"]),
        "phase_delivered_at": project.get("phase_delivered_at") or at.get(marks["is_delivery"]),
    }


async def rewrite_dates(
    s: AsyncSession, user: Row, project: Row, in_use: Sequence[Row], *, dates: dict[str, str]
) -> Row:
    """Correct the informed dates of a placed project (no commit): the fields to write.

    Only what a person informed changes; what the Nagare recorded by itself stays.
    """
    lines = await _lines(s, project["id"])
    placed = [line for line in lines if line["kind"] == "positioned"]
    if not placed or placed_phase(project, in_use) is None:
        raise Conflict(
            "no_informed_dates",
            f"{project['key']} was not placed by hand: its dates were recorded as they happened.",
            {"project_id": project["id"]},
        )
    # The last placement counts: its last line by id is the phase the person chose.
    batch = max(line["recorded_at"] for line in placed)
    mine = sorted((x for x in placed if x["recorded_at"] == batch), key=lambda x: x["id"])
    chosen = next((p for p in in_use if p["id"] == mine[-1]["to_phase_id"]), None)
    if chosen is None:
        raise Conflict(
            "phase_not_found",
            "The phase this project was placed in is no longer in the portfolio.",
            {"project_id": project["id"]},
        )
    now = utcnow()
    later = [
        line for line in lines if line["kind"] != "positioned" and line["recorded_at"] >= batch
    ]
    ceiling = min([now, *(line["at"] for line in later)])
    moments = _moments(dates, in_use, chosen, await s.run_sync(settings_zone), ceiling)
    old = {line["to_phase_id"]: line["at"] for line in mine if line["informed"]}
    new = {phase["id"]: moment for phase, moment in moments}
    await s.execute(
        delete(ProjectPhaseChange).where(ProjectPhaseChange.id.in_([line["id"] for line in mine]))
    )
    _write_placement(
        s,
        project["id"],
        user,
        now,
        chosen,
        mine[-1]["status"],
        moments,
        at=batch,
        over=bool(mine[-1]["over_limit"]),
    )
    fields: Row = {}
    if not any(line["kind"] == "moved" for line in later):
        fields["phase_since"] = new.get(chosen["id"])
    for mark, field in (
        ("is_commitment", "phase_committed_at"),
        ("is_delivery", "phase_delivered_at"),
    ):
        point = next(p for p in in_use if p[mark])["id"]
        current = project.get(field)
        if current is None or current == old.get(point):
            fields[field] = new.get(point)
    return fields


# ---------------------------------------------------------------------------
# the phases themselves (PF5)
# ---------------------------------------------------------------------------


def _bad_phases(why: str, message: str, **details: Any) -> BadRequest:
    return BadRequest(message, code="invalid_phases", details={"why": why, **details})


def _check_phases(wanted: Sequence[Row]) -> None:
    """One commitment, one delivery after it, a closing phase at the end; the open phases in
    the order of the statuses, so "the first phase of a status" always makes sense."""
    if len(wanted) > MAX_PHASES:
        raise _bad_phases("too_many", f"At most {MAX_PHASES} phases.", max=MAX_PHASES)
    ranks = [_RANK[p["status"]] for p in wanted]
    if CLOSED not in {p["status"] for p in wanted}:
        raise _bad_phases("closing", "Keep at least one closing phase.")
    if ranks != sorted(ranks):
        raise _bad_phases(
            "order", "Phases in discovery come first, then the active ones, then the closing ones."
        )
    commitment = [i for i, p in enumerate(wanted) if p["is_commitment"]]
    delivery = [i for i, p in enumerate(wanted) if p["is_delivery"]]
    if len(commitment) != 1 or wanted[commitment[0]]["status"] != "active":
        raise _bad_phases("commitment", "Exactly one active phase is the commitment.")
    if len(delivery) != 1 or wanted[delivery[0]]["status"] != "active":
        raise _bad_phases("delivery", "Exactly one active phase is the delivery.")
    if delivery[0] <= commitment[0]:
        raise _bad_phases("delivery_first", "The delivery phase comes after the commitment.")
    if any(p["status"] == CLOSED and p["limit_max"] is not None for p in wanted):
        raise _bad_phases("closed_limit", "A closing phase has no limit.")
    names = [label(p).casefold() for p in wanted]
    twice = next((label(p) for p in wanted if names.count(label(p).casefold()) > 1), None)
    if twice is not None:
        raise _bad_phases("repeated_name", f"Two phases are called “{twice}”.", name=twice)


async def save_phases(s: AsyncSession, wanted: Sequence[Row]) -> None:
    """Write the whole list of phases, in order (no commit): new ones without ``id``, and
    what is missing leaves. A phase with projects neither leaves nor changes its status."""
    known = {p["id"]: p for p in await phases(s, archived=True)}
    in_use = [p for p in known.values() if not p["archived"]]
    keys = {p["key"] for p in known.values()}
    rows: list[Row] = []
    for item in wanted:
        old = known.get(item["id"]) if item.get("id") else None
        if item.get("id") and (old is None or old["archived"]):
            raise _bad_phases("unknown", "A phase of the list does not exist.", id=item["id"])
        name = clean_reason(item.get("name"))
        if name is None and (old is None or old["key"] not in PHASE_LABELS):
            raise _bad_phases("name", "Every phase needs a name.")
        if old is None:
            identity = new_id()
            # A name says nothing about the key: any id-like text, unique, does.
            key = f"phase_{identity.replace('-', '')[-12:]}"
            while key in keys:  # pragma: no cover - 48 random bits
                key = f"phase_{new_id().replace('-', '')[-12:]}"
            keys.add(key)
        else:
            identity, key = old["id"], old["key"]
            # Sending back the built-in name in some language is not renaming the phase.
            if name is not None and old["name"] is None and name == label(old):
                name = None
        rows.append(
            {
                "id": identity,
                "key": key,
                "name": name,
                "status": item["status"],
                "position": len(rows),
                "limit_max": item.get("limit_max"),
                "is_commitment": bool(item.get("is_commitment")),
                "is_delivery": bool(item.get("is_delivery")),
                "archived": False,
            }
        )
    if len({row["id"] for row in rows}) != len(rows):
        raise _bad_phases("repeated", "The same phase appears twice in the list.")
    _check_phases(rows)

    held = counts(await _projects(s), in_use)
    kept = {row["id"]: row for row in rows}
    for phase in in_use:
        after = kept.get(phase["id"])
        if after is not None and after["status"] == phase["status"]:
            continue
        total = held[phase["id"]]["count"] + held[phase["id"]]["on_hold"]
        if total:
            raise Conflict(
                "phase_in_use",
                f"“{label(phase)}” still has {total} project(s); move them first.",
                {"phase_id": phase["id"], "phase": label(phase), "count": total},
            )
    for phase in in_use:
        if phase["id"] not in kept:
            await s.execute(
                update(ProjectPhase).where(ProjectPhase.id == phase["id"]).values(archived=True)
            )
    for row in rows:
        if row["id"] in known:
            values = {k: v for k, v in row.items() if k not in ("id", "key")}
            await s.execute(
                update(ProjectPhase).where(ProjectPhase.id == row["id"]).values(**values)
            )
        else:
            s.add(ProjectPhase(product_id=PRODUCT_STANDALONE, created_at=utcnow(), **row))


# ---------------------------------------------------------------------------
# what waits for a person (PF13)
# ---------------------------------------------------------------------------


async def _dependents(s: AsyncSession, card_ids: Sequence[str]) -> dict[str, list[Row]]:
    """The open cards that depend on each of ``card_ids``, oldest dependency first."""
    out: dict[str, list[Row]] = {}
    for start in range(0, len(card_ids), 500):
        found = await s.execute(
            select(
                CardDependency.target_card_id, Card.id, Card.key, Card.title, Card.envelope_state
            )
            .join(Card, Card.id == CardDependency.card_id)
            .where(
                CardDependency.target_card_id.in_(card_ids[start : start + 500]),
                CardDependency.state == "open",
                Card.archived.is_(False),
                Card.delivered_at.is_(None),
            )
            .order_by(CardDependency.created_at, CardDependency.id)
        )
        for target, card_id, key, title, envelope in found:
            held = out.setdefault(target, [])
            if all(one["card_id"] != card_id for one in held):
                held.append(
                    {"card_id": card_id, "key": key, "title": title, "envelope_state": envelope}
                )
    return out


async def waiting(
    s: AsyncSession, *, project_id: str | None = None, board_id: str | None = None
) -> list[Row]:
    """The open cards in a column marked "waits for a person", and the blocked ones, of every
    board: who waits longest first.

    The wait counts from entering the column or from the block, whichever started first when
    both hold. Cards of a project on hold are in the list, marked.
    Each one says what a queue elsewhere ranks by (NDEC-102): its cost of delay, as the card
    has it, and the open cards that depend on it.
    """
    entered = (
        select(CardMovement.card_id, func.max(CardMovement.moved_at).label("at"))
        .join(Card, Card.id == CardMovement.card_id)
        .where(CardMovement.to_column_id == Card.column_id)
        .where(CardMovement.from_column_id.is_distinct_from(CardMovement.to_column_id))
        .group_by(CardMovement.card_id)
        .subquery()
    )
    stmt = (
        select(
            Card.id,
            Card.key,
            Card.title,
            Card.envelope_state,
            Card.service_class,
            Card.due_date,
            Card.board_id,
            Board.name.label("board_name"),
            Card.column_id,
            BoardColumn.name.label("column_name"),
            BoardColumn.kind.label("column_kind"),
            BoardColumn.waits_for_person,
            Card.cod_value,
            Card.cod_urgency,
            Card.cod_weekly,
            Card.is_blocked,
            Card.created_at,
            Card.project_id,
            Project.key.label("project_key"),
            Project.name.label("project_name"),
            Project.color.label("project_color"),
            Project.status.label("project_status"),
            Card.assignee_id,
            User.name.label("assignee_name"),
            entered.c.at.label("entered_at"),
        )
        .join(Board, Board.id == Card.board_id)
        .join(BoardColumn, BoardColumn.id == Card.column_id)
        .outerjoin(Project, Project.id == Card.project_id)
        .outerjoin(User, User.id == Card.assignee_id)
        .outerjoin(entered, entered.c.card_id == Card.id)
        .where(
            Card.product_id == PRODUCT_STANDALONE,
            Card.archived.is_(False),
            Card.delivered_at.is_(None),
            Board.kind == "operational",
            Board.archived.is_(False),
            BoardColumn.waits_for_person.is_(True) | Card.is_blocked.is_(True),
        )
    )
    if project_id:
        stmt = stmt.where(Card.project_id == project_id)
    if board_id:
        stmt = stmt.where(Card.board_id == board_id)
    rows = [dict(row._mapping) for row in await s.execute(stmt)]
    blocks: dict[str, Row] = {}
    blocked = [row["id"] for row in rows if row["is_blocked"]]
    # Slices keep the statement under SQLite's bound-parameter ceiling.
    for start in range(0, len(blocked), 500):
        found = await s.scalars(
            select(Blocker)
            .where(Blocker.card_id.in_(blocked[start : start + 500]), Blocker.ended_at.is_(None))
            .order_by(Blocker.started_at.desc())
        )
        for item in found:
            blocks[item.card_id] = {"at": item.started_at, "reason": item.reason}
    dependents = await _dependents(s, [row["id"] for row in rows])

    out = []
    for row in rows:
        block = blocks.get(row["id"], {})
        in_column = row["entered_at"] or row["created_at"]
        starts = []
        if row["waits_for_person"]:
            starts.append(in_column)
        if row["is_blocked"]:
            starts.append(block.get("at") or in_column)
        project = None
        if row["project_id"]:
            project = {
                "id": row["project_id"],
                "key": row["project_key"],
                "name": row["project_name"],
                "color": row["project_color"],
                "on_hold": row["project_status"] == on_hold.ON_HOLD,
            }
        out.append(
            {
                "card_id": row["id"],
                "key": row["key"],
                "title": row["title"],
                "envelope_state": row["envelope_state"],
                "service_class": row["service_class"],
                "due_date": row["due_date"],
                "assignee_id": row["assignee_id"],
                "assignee_name": row["assignee_name"],
                "board_id": row["board_id"],
                "board_name": row["board_name"],
                "column_id": row["column_id"],
                "column_name": row["column_name"],
                "column_kind": row["column_kind"],
                "project": project,
                "waiting_since": min(starts),
                "in_waiting_column": bool(row["waits_for_person"]),
                "is_blocked": bool(row["is_blocked"]),
                "blocked_reason": block.get("reason"),
                "cod_value": row["cod_value"],
                "cod_urgency": row["cod_urgency"],
                "cod_weekly": row["cod_weekly"],
                "dependents": dependents.get(row["id"], []),
            }
        )
    out.sort(key=lambda item: (item["waiting_since"], item["key"], item["card_id"]))
    return out
