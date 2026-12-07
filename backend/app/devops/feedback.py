"""Where the developer waits, read side (plano DevOps §6; NGK-134).

- :func:`card_ci` — DVO-04: the card's CI time (wall-clock time with a pipeline running),
  time in the red, reruns and flaky tests, from the pipeline and test-suite events linked to
  the card; :func:`pipeline_seconds` gives the "pipeline" slice of the flow efficiency for
  many cards in one query.
- :func:`pr_status` — DVO-05: what ``nagare pr-status`` writes in the PR (age, % of the
  SLE, class, blocker). Always neutral: it only informs.
"""

from __future__ import annotations

from collections import defaultdict
from datetime import datetime
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from ..db import parse_iso, seconds_between, utcnow
from ..models import (
    Blocker,
    Board,
    BoardColumn,
    Card,
    DevopsEvent,
    DevopsEventCard,
    DevopsWait,
    as_dict,
)
from ..texts import _
from .canonical import base_type

__all__ = ["card_ci", "pipeline_seconds", "pr_status"]


def _union_seconds(intervals: list[tuple[datetime, datetime]]) -> float:
    """Seconds covered by the intervals, overlaps counted once."""
    total = 0.0
    current: tuple[datetime, datetime] | None = None
    for start, end in sorted(i for i in intervals if i[1] > i[0]):
        if current is None or start > current[1]:
            if current is not None:
                total += (current[1] - current[0]).total_seconds()
            current = (start, end)
        elif end > current[1]:
            current = (current[0], end)
    if current is not None:
        total += (current[1] - current[0]).total_seconds()
    return total


def _runs(events: list[tuple[DevopsEvent, str]]) -> dict[str, list[dict[str, Any]]]:
    """Pipeline runs per card from its events: start, end, outcome, attempt, commit."""
    by_card: dict[str, dict[tuple[str, str], dict[str, Any]]] = defaultdict(dict)
    for event, card_id in events:
        if event.kind != "pipeline":
            continue
        summary = dict(event.summary or {})
        name = str(summary.get("pipeline") or "pipeline")
        run_id = str(event.subject or event.id)
        runs = by_card[card_id]
        run = runs.setdefault(
            (name, run_id),
            {
                "name": name,
                "run": run_id,
                "branch": summary.get("branch"),
                "commit": summary.get("commit"),
                "started_at": None,
                "finished_at": None,
                "outcome": None,
                "attempt": None,
                "url": summary.get("url"),
            },
        )
        base = base_type(event.type)
        if base.endswith((".started", ".queued")):
            run["started_at"] = min(filter(None, (run["started_at"], event.time)))
        elif base.endswith(".finished"):
            if run["finished_at"] is None or event.time >= run["finished_at"]:
                run["finished_at"] = event.time
                run["outcome"] = summary.get("outcome")
            if summary.get("started_at"):
                run["started_at"] = min(filter(None, (run["started_at"], summary["started_at"])))
        attempt = summary.get("attempt")
        if isinstance(attempt, int):
            run["attempt"] = max(run["attempt"] or 0, attempt)
        run["commit"] = run["commit"] or summary.get("commit")
        run["branch"] = run["branch"] or summary.get("branch")
        run["url"] = summary.get("url") or run["url"]
    return {card: list(runs.values()) for card, runs in by_card.items()}


def _run_interval(run: dict[str, Any]) -> tuple[datetime, datetime] | None:
    start, end = parse_iso(run.get("started_at")), parse_iso(run.get("finished_at"))
    if start is None or end is None or end <= start:
        return None
    return start, end


async def _card_events(s: AsyncSession, card_ids: list[str]) -> list[tuple[DevopsEvent, str]]:
    if not card_ids:
        return []
    return [
        (event, card_id)
        for event, card_id in (
            await s.execute(
                select(DevopsEvent, DevopsEventCard.card_id)
                .join(DevopsEventCard, DevopsEventCard.event_id == DevopsEvent.id)
                .where(
                    DevopsEventCard.card_id.in_(card_ids),
                    DevopsEvent.kind.in_(("pipeline", "testsuite")),
                )
                .order_by(DevopsEvent.time, DevopsEvent.id)
            )
        ).all()
    ]


async def pipeline_seconds(s: AsyncSession, card_ids: list[str]) -> dict[str, float]:
    """Wall-clock seconds with a pipeline running, per card (the "pipeline" slice)."""
    out: dict[str, float] = {}
    for card_id, runs in _runs(await _card_events(s, card_ids)).items():
        out[card_id] = _union_seconds([i for i in map(_run_interval, runs) if i])
    return out


async def card_ci(s: AsyncSession, card: dict[str, Any], now: str | None = None) -> dict[str, Any]:
    """DVO-04: the card's CI time, red time, reruns and flaky tests."""
    moment = now or utcnow()
    events = await _card_events(s, [card["id"]])
    runs = _runs(events).get(card["id"], [])
    pipeline = _union_seconds([i for i in map(_run_interval, runs) if i])

    # Reruns: the same run tried again (attempt > 1), or another run of the same pipeline on
    # the same commit. Flaky: on one commit, a pipeline that failed and then passed.
    reruns = sum(max(0, (run["attempt"] or 1) - 1) for run in runs)
    by_commit: dict[tuple[str, str], list[dict[str, Any]]] = defaultdict(list)
    for run in runs:
        if run["commit"]:
            by_commit[(run["name"], str(run["commit"]))].append(run)
    flaky: dict[str, None] = {}
    for (name, _commit), group in by_commit.items():
        reruns += max(0, len(group) - 1)
        outcomes = [
            r["outcome"]
            for r in sorted(group, key=lambda r: r["finished_at"] or "")
            if r["outcome"] in ("success", "failure", "error")
        ]
        if any(
            outcomes[i] in ("failure", "error") and "success" in outcomes[i + 1 :]
            for i in range(len(outcomes))
        ):
            flaky.setdefault(name, None)
    for event, _card in events:  # the tests a suite (or the pipeline itself) calls flaky
        if event.kind in ("testsuite", "pipeline"):
            for test in (event.summary or {}).get("flaky") or []:
                flaky.setdefault(str(test), None)

    waits = (
        await s.scalars(
            select(DevopsWait).where(
                DevopsWait.card_id == card["id"], DevopsWait.kind == "pipeline"
            )
        )
    ).all()
    now_at = parse_iso(moment)
    red_intervals = []
    for wait in waits:
        start = parse_iso(wait.started_at)
        end = parse_iso(wait.resolved_at) or now_at
        if start and end:
            red_intervals.append((start, end))
    red_now = any(w.resolved_at is None and w.state != "resolved" for w in waits)

    last = sorted(runs, key=lambda r: r["finished_at"] or r["started_at"] or "", reverse=True)
    return {
        "pipeline_seconds": round(pipeline, 1),
        "red_seconds": round(_union_seconds(red_intervals), 1),
        "red_now": red_now,
        "runs_total": len(runs),
        "reruns": reruns,
        "flaky": list(flaky),
        "runs": [
            {
                **{k: run[k] for k in ("name", "run", "branch", "commit", "outcome", "url")},
                "started_at": run["started_at"],
                "finished_at": run["finished_at"],
                "attempt": run["attempt"],
                "seconds": (
                    seconds_between(run["started_at"], run["finished_at"])
                    if run["started_at"] and run["finished_at"]
                    else None
                ),
            }
            for run in last[:20]
        ],
    }


async def pr_status(s: AsyncSession, product: str, keys: list[str]) -> dict[str, Any]:
    """DVO-05: per card, what the PR shows — column, class, age and % of the SLE, blocker
    and open waits. Neutral by design: no ``ready`` and no verdict."""
    from ..integration import card_url
    from ..routers.cards import sle_risk

    keys = list(dict.fromkeys(k.strip() for k in keys if k and k.strip()))[:20]
    rows = (
        (await s.scalars(select(Card).where(Card.product_id == product, Card.key.in_(keys)))).all()
        if keys
        else []
    )
    found = {row.key: as_dict(row) or {} for row in rows}
    boards: dict[str, dict[str, Any]] = {}
    out = []
    now = utcnow()
    for key in keys:
        card = found.get(key)
        if card is None:
            out.append({"key": key, "found": False})
            continue
        if card["board_id"] not in boards:
            boards[card["board_id"]] = as_dict(await s.get(Board, card["board_id"])) or {}
        board = boards[card["board_id"]]
        risk = sle_risk(board, card, now)
        column = await s.scalar(select(BoardColumn.name).where(BoardColumn.id == card["column_id"]))
        blocker = await s.scalar(
            select(Blocker)
            .where(Blocker.card_id == card["id"], Blocker.ended_at.is_(None))
            .order_by(Blocker.started_at)
            .limit(1)
        )
        waits = (
            await s.scalars(
                select(DevopsWait).where(
                    DevopsWait.card_id == card["id"],
                    DevopsWait.state == "open",
                    DevopsWait.resolved_at.is_(None),
                )
            )
        ).all()
        committed = bool(card.get("committed_at"))
        out.append(
            {
                "key": key,
                "found": True,
                "title": card["title"],
                "url": card_url(card),
                "board": board.get("name"),
                "column": column,
                "service_class": card["service_class"],
                "committed": committed,
                "delivered": bool(card.get("delivered_at")),
                "age_days": risk["elapsed_days"] if committed else None,
                "sle_days": risk["sle_days"],
                "sle_percentile": risk["sle_percentile"],
                "sle_pct": (
                    round(risk["ratio"] * 100.0, 1)
                    if committed and risk["ratio"] is not None
                    else None
                ),
                "sle_level": risk["level"] if committed else "not_committed",
                "blocked": blocker is not None,
                "blocker": (
                    {
                        "reason": blocker.reason,
                        "category": blocker.category,
                        "since": blocker.started_at,
                        "automatic": blocker.origin == "devops",
                    }
                    if blocker is not None
                    else None
                ),
                "waits": [
                    {"kind": w.kind, "title": w.title or w.subject, "since": w.started_at}
                    for w in waits
                ],
            }
        )
    return {"cards": out, "note": _("Information only: the Nagare never fails a PR.")}
