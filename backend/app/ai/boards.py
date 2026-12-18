"""The AI functions that read a board or a card's story: answers and notes (IA9).

* :func:`card_summary` (NGK-195) — where a long card stands, what was decided, what is missing.
* :func:`ask_board` (NGK-193) — a question about the board and its metrics, answered with the
  cards and the charts that show it, and WIP limits when the question is about load (NGK-158).
* :func:`weekly_summary` (NGK-194) — the week of a board for the replenishment and delivery
  meetings: what left, what got stuck and why, what changed in the metrics, what needs a
  decision. Kept on the board with its history; the bell tells the master, the administrators
  and whoever asked.
* :func:`blocker_causes` (NGK-196) — the period's blockers grouped by probable cause, with
  actions for the improvement meeting and "what held the flow back".
* :func:`refinement` (NGK-197) — before refinement, each card upstream (Backlog, Em análise)
  gets its open questions, what is missing and a suggested size; the size is a proposal.

Read-only results go out by themselves, marked as made by the AI; the ones that stay are rows
of ``ai_notes``. Nothing here changes a card.
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from .. import texts
from ..config import CARD_SIZES
from ..db import iso, new_id, parse_iso, utcnow
from ..flow.metrics import MetricsContext
from ..flow.metrics import aging as aging_metric
from ..flow.metrics import summary as summary_metric
from ..flow.metrics import throughput as throughput_metric
from ..models import (
    PRODUCT_STANDALONE,
    AiNote,
    Blocker,
    BoardColumn,
    CardMovement,
    Comment,
    Notification,
    User,
    as_dict,
)
from ..texts import _
from . import service
from .assist import card_lines, house_rules, mark
from .privacy import Redactor, redactor_for

__all__ = [
    "CHART_PANELS",
    "ask_board",
    "blocker_causes",
    "card_summary",
    "notes",
    "refinement",
    "weekly_summary",
]

#: The metric panels an answer may point to (the ids of the metrics page).
CHART_PANELS: tuple[str, ...] = (
    "principais",
    "cfd",
    "idade",
    "little",
    "eficiencia",
    "dispersao",
    "distribuicao",
    "previsao",
    "vazao",
    "mix",
    "bloqueios",
    "devolucao",
)
_MAX_CARDS = 150


def _english() -> bool:
    return texts.locale() != texts.PT_BR


def _strings(value: Any, limit: int = 12) -> list[str]:
    if not isinstance(value, list):
        return []
    return [str(v).strip() for v in value if str(v).strip()][:limit]


def _n(value: Any) -> str:
    if value is None:
        return "-"
    if isinstance(value, float):
        return f"{value:.1f}".rstrip("0").rstrip(".")
    return str(value)


def _days_ago(moment: str | None, now: datetime) -> str:
    when = parse_iso(moment)
    if when is None:
        return "-"
    return _n(round((now - when).total_seconds() / 86400, 1))


# ---------------------------------------------------------------------------
# the board as text
# ---------------------------------------------------------------------------


async def _metrics(s: AsyncSession, board: dict[str, Any], days: int) -> MetricsContext:
    start = (datetime.now(UTC) - timedelta(days=days)).isoformat()
    return await s.run_sync(lambda session: MetricsContext(session, board, frm=start))


def _summary_lines(ctx: MetricsContext) -> list[str]:
    data = summary_metric(ctx)
    lines = [
        f"Flow metrics from {str(data['from'])[:10]} to {str(data['to'])[:10]} "
        "(value, then the previous window of the same length):"
    ]
    for key, metric in data["metrics"].items():
        if metric.get("value") is None:
            continue
        lines.append(
            f"- {key} ({metric['label']}): {_n(metric['value'])} {metric['unit']}"
            f" (before: {_n(metric.get('previous_value'))}; sample {metric['sample_size']})"
        )
    return lines


def _throughput_line(ctx: MetricsContext) -> str:
    data = throughput_metric(ctx, "week")
    points = data["series"][0]["points"] if data["series"] else []
    weeks = ", ".join(f"{p['x']}: {p['y']}" for p in points[-12:])
    return f"Delivered per week (week start: count): {weeks or '-'}"


def _board_lines(
    ctx: MetricsContext, redactor: Redactor, *, cards: bool = True
) -> tuple[list[str], dict[str, dict[str, Any]]]:
    """The columns with WIP and the cards in flight (with their ages), and the cards by key."""
    aging = aging_metric(ctx)
    meta = aging["meta"]
    lines = [
        f"Board: {redactor.text(ctx.board.get('name'))}",
        f"Today: {datetime.now(UTC).date().isoformat()}",
        f"SLE: {_n(meta.get('sle_days'))} days at {_n(meta.get('sle_percentile'))}%",
        "Columns in flow order (name | segment | cards now | WIP limit):",
    ]
    for column in aging["categories"]:
        lines.append(
            f"- {column['name']} | {column.get('segment') or '-'} | {column['count']} | "
            f"{column.get('wip_max') if column.get('wip_max') is not None else 'none'}"
        )
    by_key: dict[str, dict[str, Any]] = {}
    points = {p["card_id"]: p for p in (aging["series"][0]["points"] if aging["series"] else [])}
    now = datetime.now(UTC)
    rows = []
    for record in ctx.records:
        card = record.card
        if record.is_delivered or card.get("archived"):
            continue
        by_key[str(card["key"])] = {"id": card["id"], "key": card["key"], "title": card["title"]}
        point = points.get(record.id) or {}
        column = ctx.columns_by_id.get(card.get("column_id")) or {}
        age = point.get("days_in_flight")
        if age is None and record.created_at is not None:
            age = (now - record.created_at).total_seconds() / 86400
        rows.append((age or 0.0, record, point, column))
    if cards:
        lines.append(
            "Open cards (key | title | column | age in days | days in column | class | "
            "blocked | over the SLE | assignee):"
        )
        rows.sort(key=lambda r: -r[0])
        for age, record, point, column in rows[:_MAX_CARDS]:
            card = record.card
            lines.append(
                f"- {card['key']} | {redactor.text(card['title'])} | {column.get('name') or '-'}"
                f" | {_n(round(age, 1))} | {_n(point.get('days_in_column'))} | "
                f"{card.get('service_class')} | {'yes' if card.get('is_blocked') else 'no'} | "
                f"{'yes' if point.get('over_sle') else 'no'} | "
                f"{redactor.person(card.get('assignee_id')) or '-'}"
            )
    return lines, by_key


def _blocker_lines(
    ctx: MetricsContext, redactor: Redactor, since: datetime
) -> tuple[list[str], dict[str, dict[str, Any]]]:
    now = datetime.now(UTC)
    lines = ["Blockers in the period (card | title | category | reason | days | still open):"]
    by_key: dict[str, dict[str, Any]] = {}
    for row in ctx.blocker_rows:
        start = parse_iso(row.get("started_at"))
        end = parse_iso(row.get("ended_at"))
        if start is None or (end is not None and end < since):
            continue
        days = ((end or now) - start).total_seconds() / 86400
        lines.append(
            f"- {row['card_key']} | {redactor.text(row['card_title'])} | "
            f"{row.get('category') or 'other'} | {redactor.text(row.get('reason')) or '-'} | "
            f"{_n(round(days, 1))} | {'yes' if end is None else 'no'}"
        )
        by_key[str(row["card_key"])] = {
            "id": row["card_id"],
            "key": row["card_key"],
            "title": row["card_title"],
        }
    if len(lines) == 1:
        lines.append("- none")
    return lines, by_key


def _delivered_lines(
    ctx: MetricsContext, redactor: Redactor, since: datetime
) -> tuple[list[str], dict[str, dict[str, Any]]]:
    lines = ["Delivered in the period (key | title | lead time days):"]
    by_key: dict[str, dict[str, Any]] = {}
    for record in ctx.delivered_between(since, ctx.now):
        card = record.card
        lead = record.lead.customer / 86400 if record.lead.customer is not None else None
        lines.append(f"- {card['key']} | {redactor.text(card['title'])} | {_n(lead)}")
        by_key[str(card["key"])] = {"id": card["id"], "key": card["key"], "title": card["title"]}
    if len(lines) == 1:
        lines.append("- none")
    return lines, by_key


def _cards_of(keys: Any, by_key: dict[str, dict[str, Any]]) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []
    for key in _strings(keys, 30):
        card = by_key.get(key)
        if card is not None and card not in out:
            out.append(card)
    return out


async def _note(
    s: AsyncSession,
    *,
    function: str,
    title: str,
    body: str,
    data: dict[str, Any],
    model: str,
    user: dict[str, Any] | None,
    board_id: str | None = None,
    card_id: str | None = None,
    product_id: str,
) -> dict[str, Any]:
    note = AiNote(
        id=new_id(),
        product_id=product_id,
        board_id=board_id,
        card_id=card_id,
        function=function,
        title=title[:300],
        body=body,
        data=data,
        model=model,
        created_by=(user or {}).get("id"),
        created_at=utcnow(),
    )
    s.add(note)
    await s.flush()
    out = as_dict(note) or {}
    out["created_by_name"] = (user or {}).get("name")
    out["automatic"] = user is None
    return out


async def notes(
    s: AsyncSession,
    *,
    function: str,
    board_id: str | None = None,
    card_id: str | None = None,
    limit: int = 20,
) -> list[dict[str, Any]]:
    """The notes of a function on a board or a card, the newest first."""
    query = (
        select(AiNote, User.name.label("created_by_name"))
        .outerjoin(User, User.id == AiNote.created_by)
        .where(AiNote.function == function)
    )
    if board_id:
        query = query.where(AiNote.board_id == board_id)
    if card_id:
        query = query.where(AiNote.card_id == card_id)
    rows = await s.execute(query.order_by(AiNote.created_at.desc()).limit(limit))
    out = []
    for row in rows:
        data = as_dict(row[0]) or {}
        data["created_by_name"] = row._mapping["created_by_name"]
        data["automatic"] = data.get("created_by") is None
        out.append(data)
    return out


def _bullets(items: list[str]) -> str:
    return "\n".join(f"- {item}" for item in items) if items else "-"


# ---------------------------------------------------------------------------
# NGK-195: the summary of a long card
# ---------------------------------------------------------------------------

_CARD_SUMMARY_TASK = (
    "Summarise one kanban card for someone who did not follow it: in two or three sentences, "
    "where it stands now; then what was decided (one line each) and what is still missing to "
    "finish it (one line each). Use the comments, the blockers and the moves; when people "
    "disagree, say so."
)


async def _card_story(
    s: AsyncSession, card: dict[str, Any], redactor: Redactor, *, comments: bool
) -> list[str]:
    lines: list[str] = []
    moves = await s.execute(
        select(CardMovement.moved_at, CardMovement.to_column_id, CardMovement.is_backward)
        .where(CardMovement.card_id == card["id"])
        .order_by(CardMovement.moved_at)
    )
    names = {
        row[0]: row[1]
        for row in await s.execute(
            select(BoardColumn.id, BoardColumn.name).where(BoardColumn.board_id == card["board_id"])
        )
    }
    lines.append("Moves (date | to column | backwards):")
    for moved_at, to_column, backward in moves:
        lines.append(
            f"- {str(moved_at)[:10]} | {names.get(to_column, '?')} | {'yes' if backward else 'no'}"
        )
    blockers = await s.execute(
        select(Blocker.started_at, Blocker.ended_at, Blocker.reason, Blocker.category)
        .where(Blocker.card_id == card["id"])
        .order_by(Blocker.started_at)
    )
    lines.append("Blockers (from | to | category | reason):")
    for started, ended, reason, category in blockers:
        lines.append(
            f"- {str(started)[:10]} | {str(ended or 'open')[:10]} | {category or 'other'} | "
            f"{redactor.text(reason) or '-'}"
        )
    if comments:
        rows = await s.execute(
            select(Comment.created_at, Comment.author_id, Comment.body)
            .where(Comment.card_id == card["id"])
            .order_by(Comment.created_at)
        )
        lines.append("Comments (oldest first):")
        for created, author, body in rows:
            lines.append(
                f"- {str(created)[:10]} {redactor.person(author) or '?'}: {redactor.text(body)}"
            )
    return lines


async def card_summary(
    s: AsyncSession, user: dict[str, Any], card: dict[str, Any], column: str | None
) -> dict[str, Any]:
    """NGK-195: a note on the card (read-only, out by itself)."""
    cfg = await service.ready(s, "card_summary", user.get("id"))
    redactor = await redactor_for(s, english=_english())
    lines = [card_lines(card, redactor, column=column), ""]
    lines += await _card_story(s, card, redactor, comments=cfg["include_comments"])
    schema = {
        "type": "object",
        "properties": {
            "where_it_stands": {"type": "string"},
            "decided": {"type": "array", "items": {"type": "string"}},
            "missing": {"type": "array", "items": {"type": "string"}},
        },
        "required": ["where_it_stands", "decided", "missing"],
        "additionalProperties": False,
    }

    def fake() -> dict[str, Any]:
        where = (
            f"The card is in {column or '?'}."
            if _english()
            else f"O cartão está em {column or '?'}."
        )
        return {"where_it_stands": where, "decided": [], "missing": []}

    reply = await service.run(
        s,
        user=user,
        function="card_summary",
        system=house_rules(_CARD_SUMMARY_TASK),
        prompt="\n".join(lines),
        schema=schema,
        fake=fake,
    )
    data = redactor.restore(reply.data)
    clean = {
        "where_it_stands": str(data.get("where_it_stands") or "").strip(),
        "decided": _strings(data.get("decided")),
        "missing": _strings(data.get("missing")),
    }
    body = "\n\n".join(
        [
            clean["where_it_stands"],
            f"**{_('Decided')}**\n{_bullets(clean['decided'])}",
            f"**{_('Missing')}**\n{_bullets(clean['missing'])}",
        ]
    )
    note = await _note(
        s,
        function="card_summary",
        title=_("Summary of {key}", key=card["key"]),
        body=body,
        data=clean,
        model=reply.model,
        user=user,
        board_id=card["board_id"],
        card_id=card["id"],
        product_id=card["product_id"],
    )
    await s.commit()
    return note


# ---------------------------------------------------------------------------
# NGK-193: ask the board (with the WIP suggestions of NGK-158)
# ---------------------------------------------------------------------------

_ASK_TASK = (
    "Answer a question about one kanban board and its flow metrics, like a kanban coach "
    "talking to the team. Be direct: the answer first, then the evidence from the data (numbers "
    "and card keys). Name the cards that matter by key, and pick from the chart list the "
    "metric panels where the person can see it. Suggest WIP limits only when the question is "
    "about load, WIP or things taking too long: base each one on the data (Little's Law: "
    "WIP = throughput x lead time; columns with cards aging beyond the SLE need a lower limit) "
    "and say why. If the data cannot answer, say what is missing."
)


async def ask_board(
    s: AsyncSession, user: dict[str, Any], board: dict[str, Any], question: str
) -> dict[str, Any]:
    """NGK-193: the answer goes out by itself; WIP limits are proposals."""
    await service.ready(s, "ask_board", user.get("id"))
    redactor = await redactor_for(s, english=_english())
    ctx = await _metrics(s, board, 90)
    since = datetime.now(UTC) - timedelta(days=30)
    board_text, by_key = _board_lines(ctx, redactor)
    blockers_text, blocked = _blocker_lines(ctx, redactor, since)
    delivered_text, delivered = _delivered_lines(ctx, redactor, since)
    known = {**delivered, **blocked, **by_key}
    prompt = "\n".join(
        [
            *board_text,
            "",
            *_summary_lines(ctx),
            _throughput_line(ctx),
            "",
            *delivered_text,
            "",
            *blockers_text,
            "",
            f"Chart panels: {', '.join(CHART_PANELS)}",
            "",
            f"Question: {redactor.text(question)}",
        ]
    )
    columns = [c["name"] for c in aging_metric(ctx)["categories"]]
    schema = {
        "type": "object",
        "properties": {
            "answer": {"type": "string"},
            "card_keys": {"type": "array", "items": {"type": "string"}},
            "charts": {"type": "array", "items": {"type": "string", "enum": list(CHART_PANELS)}},
            "wip_suggestions": {
                "type": "array",
                "items": {
                    "type": "object",
                    "properties": {
                        "column": {"type": "string", "enum": columns or ["-"]},
                        "limit": {"type": "integer"},
                        "reason": {"type": "string"},
                    },
                    "required": ["column", "limit", "reason"],
                    "additionalProperties": False,
                },
            },
        },
        "required": ["answer", "card_keys", "charts", "wip_suggestions"],
        "additionalProperties": False,
    }

    def fake() -> dict[str, Any]:
        oldest = next(iter(by_key), None)
        answer = (
            f"The board has {len(by_key)} cards in flight."
            if _english()
            else f"O quadro tem {len(by_key)} cartões em andamento."
        )
        return {
            "answer": answer,
            "card_keys": [oldest] if oldest else [],
            "charts": ["idade"],
            "wip_suggestions": [],
        }

    reply = await service.run(
        s,
        user=user,
        function="ask_board",
        system=house_rules(_ASK_TASK),
        prompt=prompt,
        schema=schema,
        fake=fake,
    )
    data = redactor.restore(reply.data)
    limits = {c["name"]: c for c in aging_metric(ctx)["categories"]}
    suggestions = []
    for item in data.get("wip_suggestions") or []:
        column = limits.get(str(item.get("column") or ""))
        try:
            limit = int(item.get("limit"))
        except (TypeError, ValueError):
            continue
        if column is None or limit < 1:
            continue
        suggestions.append(
            {
                "column_id": column["id"],
                "column": column["name"],
                "current": column.get("wip_max"),
                "suggested": limit,
                "reason": str(item.get("reason") or "").strip(),
            }
        )
    return {
        "question": question,
        "answer": str(data.get("answer") or "").strip(),
        "cards": _cards_of(data.get("card_keys"), known),
        "charts": [c for c in _strings(data.get("charts")) if c in CHART_PANELS],
        "wip_suggestions": suggestions,
        "ai": mark("ask_board", reply),
    }


# ---------------------------------------------------------------------------
# NGK-194: the week's summary
# ---------------------------------------------------------------------------

_WEEKLY_TASK = (
    "Write the summary of one kanban board's last seven days for the team's replenishment and "
    "delivery meetings, short enough to read aloud in two minutes: a one-sentence headline; "
    "what was delivered (the important ones, by key); what got stuck and why; what changed in "
    "the metrics against the window before (only what moved); and what needs a decision from "
    "the people in the meeting. No filler."
)


async def _weekly_people(s: AsyncSession, asker: str | None) -> list[dict[str, Any]]:
    rows = await s.scalars(
        select(User).where(User.is_active.is_(True), User.role.in_(service.ADMIN_ROLES))
    )
    people = [as_dict(u) or {} for u in rows]
    if asker and all(p["id"] != asker for p in people):
        person = as_dict(await s.get(User, asker))
        if person:
            people.append(person)
    return people


async def weekly_summary(
    s: AsyncSession, user: dict[str, Any] | None, board: dict[str, Any]
) -> dict[str, Any]:
    """NGK-194: a note on the board and a notice in the bell (``user`` None: the automatic run)."""
    await service.ready(s, "weekly_summary", (user or {}).get("id"))
    redactor = await redactor_for(s, english=_english())
    ctx = await _metrics(s, board, 7)
    now = datetime.now(UTC)
    since = now - timedelta(days=7)
    board_text, by_key = _board_lines(ctx, redactor)
    delivered_text, delivered = _delivered_lines(ctx, redactor, since)
    blockers_text, blocked = _blocker_lines(ctx, redactor, since)
    known = {**by_key, **blocked, **delivered}
    prompt = "\n".join(
        [
            *board_text,
            "",
            *_summary_lines(ctx),
            "",
            *delivered_text,
            "",
            *blockers_text,
        ]
    )
    item = {
        "type": "object",
        "properties": {"key": {"type": "string"}, "note": {"type": "string"}},
        "required": ["key", "note"],
        "additionalProperties": False,
    }
    schema = {
        "type": "object",
        "properties": {
            "headline": {"type": "string"},
            "delivered": {"type": "array", "items": item},
            "stuck": {"type": "array", "items": item},
            "metrics": {"type": "array", "items": {"type": "string"}},
            "decisions": {"type": "array", "items": {"type": "string"}},
        },
        "required": ["headline", "delivered", "stuck", "metrics", "decisions"],
        "additionalProperties": False,
    }

    def fake() -> dict[str, Any]:
        n = len(delivered)
        headline = (
            f"{n} cards delivered this week." if _english() else f"{n} cartões entregues na semana."
        )
        return {
            "headline": headline,
            "delivered": [{"key": k, "note": ""} for k in list(delivered)[:5]],
            "stuck": [{"key": k, "note": ""} for k in list(blocked)[:5]],
            "metrics": [],
            "decisions": [],
        }

    reply = await service.run(
        s,
        user=user,
        function="weekly_summary",
        system=house_rules(_WEEKLY_TASK),
        prompt=prompt,
        schema=schema,
        fake=fake,
    )
    data = redactor.restore(reply.data)

    def items(value: Any) -> list[dict[str, Any]]:
        out = []
        for entry in value if isinstance(value, list) else []:
            card = known.get(str((entry or {}).get("key") or "").strip())
            if card is not None:
                out.append({**card, "note": str(entry.get("note") or "").strip()})
        return out[:12]

    clean = {
        "headline": str(data.get("headline") or "").strip(),
        "delivered": items(data.get("delivered")),
        "stuck": items(data.get("stuck")),
        "metrics": _strings(data.get("metrics")),
        "decisions": _strings(data.get("decisions")),
        "from": iso(since),
        "to": iso(now),
    }

    def line(entry: dict[str, Any]) -> str:
        return f"{entry['key']} {entry['title']}" + (f" — {entry['note']}" if entry["note"] else "")

    body = "\n\n".join(
        [
            clean["headline"],
            f"**{_('Delivered')}**\n{_bullets([line(e) for e in clean['delivered']])}",
            f"**{_('Stuck')}**\n{_bullets([line(e) for e in clean['stuck']])}",
            f"**{_('Metrics')}**\n{_bullets(clean['metrics'])}",
            f"**{_('Needs a decision')}**\n{_bullets(clean['decisions'])}",
        ]
    )
    title = _(
        "Week of {board}: {start} to {end}",
        board=board["name"],
        start=texts.date_label(since.date()),
        end=texts.date_label(now.date()),
    )
    note = await _note(
        s,
        function="weekly_summary",
        title=title,
        body=body,
        data=clean,
        model=reply.model,
        user=user,
        board_id=board["id"],
        product_id=board["product_id"],
    )
    if board["product_id"] == PRODUCT_STANDALONE:
        for person in await _weekly_people(s, (user or {}).get("id")):
            token = texts.set_locale(texts.effective_locale(person.get("locale"), "local"))
            try:
                bell = _("The week's summary of {board} is ready", board=board["name"])
            finally:
                texts.current_locale.reset(token)
            s.add(
                Notification(
                    user_id=person["id"],
                    product_id=PRODUCT_STANDALONE,
                    kind="ai_weekly_summary",
                    title=bell[:300],
                    body=clean["headline"][:500],
                    link=f"/board/{board['id']}?ia=semana",
                    created_at=utcnow(),
                )
            )
    await s.commit()
    return note


# ---------------------------------------------------------------------------
# NGK-196: the probable causes of the blockers ("what held the flow back")
# ---------------------------------------------------------------------------

_BLOCKERS_TASK = (
    "Read the blockers of one kanban board in the period and group them by probable cause "
    "(for example: waiting for a third party, environment or infrastructure, a business rule "
    "nobody answered, a dependency on another team, missing information). For each group give "
    "the cards by key and one concrete action for the team's improvement meeting. Then, in two "
    "or three sentences, say what held the flow back in the period, using the metrics too."
)


async def blocker_causes(
    s: AsyncSession, user: dict[str, Any], board: dict[str, Any], days: int
) -> dict[str, Any]:
    """NGK-196: a note on the board (read-only, out by itself)."""
    await service.ready(s, "blocker_causes", user.get("id"))
    redactor = await redactor_for(s, english=_english())
    ctx = await _metrics(s, board, days)
    since = datetime.now(UTC) - timedelta(days=days)
    blockers_text, blocked = _blocker_lines(ctx, redactor, since)
    board_text, by_key = _board_lines(ctx, redactor, cards=False)
    prompt = "\n".join(
        [*board_text, "", *_summary_lines(ctx), "", f"Period: last {days} days", *blockers_text]
    )
    schema = {
        "type": "object",
        "properties": {
            "groups": {
                "type": "array",
                "items": {
                    "type": "object",
                    "properties": {
                        "cause": {"type": "string"},
                        "card_keys": {"type": "array", "items": {"type": "string"}},
                        "action": {"type": "string"},
                    },
                    "required": ["cause", "card_keys", "action"],
                    "additionalProperties": False,
                },
            },
            "flow": {"type": "string"},
        },
        "required": ["groups", "flow"],
        "additionalProperties": False,
    }

    def fake() -> dict[str, Any]:
        cause = "Waiting" if _english() else "Espera"
        action = "Talk about it." if _english() else "Conversar sobre isso."
        groups = [{"cause": cause, "card_keys": list(blocked), "action": action}] if blocked else []
        flow = "Few blockers." if _english() else "Poucos bloqueios."
        return {"groups": groups, "flow": flow}

    reply = await service.run(
        s,
        user=user,
        function="blocker_causes",
        system=house_rules(_BLOCKERS_TASK),
        prompt=prompt,
        schema=schema,
        fake=fake,
    )
    data = redactor.restore(reply.data)
    groups = []
    for g in data.get("groups") or []:
        cards = _cards_of(g.get("card_keys"), {**by_key, **blocked})
        cause = str(g.get("cause") or "").strip()
        if cause:
            groups.append(
                {"cause": cause, "cards": cards, "action": str(g.get("action") or "").strip()}
            )
    clean = {
        "groups": groups[:10],
        "flow": str(data.get("flow") or "").strip(),
        "days": days,
        "blockers": len(blocked),
    }
    body = "\n\n".join(
        [clean["flow"]]
        + [
            f"**{g['cause']}** ({', '.join(c['key'] for c in g['cards']) or '-'})\n{g['action']}"
            for g in clean["groups"]
        ]
    )
    note = await _note(
        s,
        function="blocker_causes",
        title=_("Blockers of {board}: last {days} days", board=board["name"], days=days),
        body=body,
        data=clean,
        model=reply.model,
        user=user,
        board_id=board["id"],
        product_id=board["product_id"],
    )
    await s.commit()
    return note


# ---------------------------------------------------------------------------
# NGK-197: prepare the refinement
# ---------------------------------------------------------------------------

_REFINEMENT_TASK = (
    "Prepare a refinement meeting. For each card listed (they are before the commitment "
    "point: not refined yet), list the open questions the team must answer, what is missing "
    "to start (information, a decision, a dependency) and a suggested size from the list "
    "(xs, s, m, l, xl; empty when you cannot tell). Say whether the card looks ready to "
    "commit. Be short: the people decide."
)
_REFINE_MAX = 30


def _upstream_cards(ctx: MetricsContext, only: str | None) -> list[dict[str, Any]]:
    """Cards before the commitment point (or ``only``), oldest first."""
    out = []
    for record in ctx.records_by_id.values():
        card = record.card
        if only and card["id"] != only:
            continue
        column = ctx.columns_by_id.get(card["column_id"]) or {}
        if not only and (
            column.get("segment") != "upstream" or card.get("delivered_at") or card.get("archived")
        ):
            continue
        out.append({**card, "column_name": column.get("name")})
    out.sort(key=lambda c: str(c.get("created_at") or ""))
    return out[:_REFINE_MAX]


async def refinement(
    s: AsyncSession,
    user: dict[str, Any],
    board: dict[str, Any],
    card_id: str | None = None,
) -> dict[str, Any]:
    """NGK-197: one note per card; the suggested size is a proposal."""
    cfg = await service.ready(s, "refinement", user.get("id"))
    redactor = await redactor_for(s, english=_english())
    ctx = await _metrics(s, board, 90)
    cards = _upstream_cards(ctx, card_id)
    if not cards:
        return {"cards": [], "ai": None}
    lines = [f"Sizes: {', '.join(CARD_SIZES)}", "", "Cards:"]
    for card in cards:
        comments = None
        if cfg["include_comments"]:
            rows = await s.execute(
                select(Comment.created_at, Comment.author_id, Comment.body)
                .where(Comment.card_id == card["id"])
                .order_by(Comment.created_at)
            )
            comments = [{"created_at": c, "author_id": a, "body": b} for c, a, b in rows]
        lines += ["", card_lines(card, redactor, comments=comments, column=card["column_name"])]
    by_key = {c["key"]: c for c in cards}
    schema = {
        "type": "object",
        "properties": {
            "cards": {
                "type": "array",
                "items": {
                    "type": "object",
                    "properties": {
                        "key": {"type": "string", "enum": list(by_key)},
                        "questions": {"type": "array", "items": {"type": "string"}},
                        "missing": {"type": "array", "items": {"type": "string"}},
                        "size": {"type": "string", "enum": [*CARD_SIZES, ""]},
                        "ready": {"type": "boolean"},
                    },
                    "required": ["key", "questions", "missing", "size", "ready"],
                    "additionalProperties": False,
                },
            }
        },
        "required": ["cards"],
        "additionalProperties": False,
    }

    def fake() -> dict[str, Any]:
        question = "Who asked for it?" if _english() else "Quem pediu?"
        return {
            "cards": [
                {
                    "key": c["key"],
                    "questions": [question] if not c.get("description") else [],
                    "missing": [],
                    "size": "m",
                    "ready": bool(c.get("description")),
                }
                for c in cards
            ]
        }

    reply = await service.run(
        s,
        user=user,
        function="refinement",
        system=house_rules(_REFINEMENT_TASK),
        prompt="\n".join(lines),
        schema=schema,
        fake=fake,
    )
    data = redactor.restore(reply.data)
    out = []
    for item in data.get("cards") or []:
        card = by_key.get(str(item.get("key") or ""))
        if card is None:
            continue
        clean = {
            "questions": _strings(item.get("questions"), 8),
            "missing": _strings(item.get("missing"), 8),
            "size": item.get("size") if item.get("size") in CARD_SIZES else None,
            "current_size": card.get("size"),
            "ready": bool(item.get("ready")),
            "card": {"id": card["id"], "key": card["key"], "title": card["title"]},
        }
        body = "\n\n".join(
            [
                f"**{_('Open questions')}**\n{_bullets(clean['questions'])}",
                f"**{_('Missing')}**\n{_bullets(clean['missing'])}",
                f"**{_('Suggested size')}**: {(clean['size'] or '-').upper()}",
            ]
        )
        note = await _note(
            s,
            function="refinement",
            title=_("Refinement of {key}", key=card["key"]),
            body=body,
            data=clean,
            model=reply.model,
            user=user,
            board_id=board["id"],
            card_id=card["id"],
            product_id=board["product_id"],
        )
        out.append({**note, "key": card["key"], "card_title": card["title"]})
    await s.commit()
    return {"cards": out, "ai": mark("refinement", reply)}


# ---------------------------------------------------------------------------
# NGK-198: a flow anomaly explained (the automatic round calls it)
# ---------------------------------------------------------------------------

_ANOMALY_TASK = (
    "A process behaviour chart (XmR) or the cards' ages found a signal on a kanban board. "
    "Explain it to the team in plain words: a one-line headline; what changed and how much, "
    "against the usual; what held the flow back (the columns, cards and blockers behind it); "
    "and the one thing to look at first. If the sample is small and it may be noise, say so."
)

#: The metrics panel each signal opens on.
ANOMALY_PANEL = {
    "throughput": "vazao",
    "wip_age": "idade",
    "net_flow": "cfd",
    "type_aging": "idade",
}


def _signal_lines(alert: dict[str, Any], redactor: Redactor) -> list[str]:
    why = alert.get("why") or {}
    lines = [
        "Signal:",
        f"- series: {alert['series']}",
        f"- rule: {alert['rule']}",
        f"- week: {alert['week']} (episode since {alert['episode_week']})",
        f"- value: {_n(alert.get('value'))}; usual (centre): {_n(alert.get('centre'))}; "
        f"limit: {_n(alert.get('limit'))}; provisional limits: "
        f"{'yes' if alert.get('provisional') else 'no'}",
    ]
    if why.get("type"):
        lines.append(f"- card type: {why['type']}")
    if why.get("column"):
        lines.append(f"- column: {why['column']}")
    for card in why.get("cards") or []:
        lines.append(
            f"- card {card.get('key')} | {redactor.text(card.get('title'))} | "
            f"{_n(card.get('age_days'))} days"
        )
    return lines


async def explain_anomaly(
    s: AsyncSession, board: dict[str, Any], ctx: MetricsContext, alert: dict[str, Any]
) -> dict[str, Any]:
    """The AI's text for one signal (raises the AI's errors; the round falls back)."""
    redactor = await redactor_for(s, english=_english())
    since = datetime.now(UTC) - timedelta(days=21)
    board_text, _cards = _board_lines(ctx, redactor)
    blockers_text, _blocked = _blocker_lines(ctx, redactor, since)
    prompt = "\n".join(
        [
            *_signal_lines(alert, redactor),
            "",
            *board_text,
            "",
            *_summary_lines(ctx),
            _throughput_line(ctx),
            "",
            *blockers_text,
        ]
    )
    schema = {
        "type": "object",
        "properties": {
            "headline": {"type": "string"},
            "explanation": {"type": "string"},
            "held_back": {"type": "string"},
            "look_first": {"type": "string"},
        },
        "required": ["headline", "explanation", "held_back", "look_first"],
        "additionalProperties": False,
    }

    def fake() -> dict[str, Any]:
        what = alert["series"]
        if _english():
            return {
                "headline": f"{board['name']}: {what} changed",
                "explanation": f"The value was {_n(alert.get('value'))}.",
                "held_back": "See the oldest cards.",
                "look_first": "The oldest card.",
            }
        return {
            "headline": f"{board['name']}: {what} mudou",
            "explanation": f"O valor foi {_n(alert.get('value'))}.",
            "held_back": "Veja os cartões mais antigos.",
            "look_first": "O cartão mais antigo.",
        }

    reply = await service.run(
        s,
        user=None,
        function="anomaly",
        system=house_rules(_ANOMALY_TASK),
        prompt=prompt,
        schema=schema,
        fake=fake,
    )
    data = redactor.restore(reply.data)
    return {
        "headline": str(data.get("headline") or "").strip(),
        "explanation": str(data.get("explanation") or "").strip(),
        "held_back": str(data.get("held_back") or "").strip(),
        "look_first": str(data.get("look_first") or "").strip(),
        "model": reply.model,
    }
