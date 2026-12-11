"""Delivery and DORA (NGK-135, F3 of the DevOps plan, DVO-09 to DVO-13).

Pure arithmetic over a :class:`~backend.app.flow.metrics.MetricsContext` plus what the
delivery tools told the Nagare (deploys, merges, commits and feature flags), read once by
:func:`load`. Nothing new is stored: every number comes from ``deployments``,
``devops_events`` and ``card_movements``.

Paulo's decisions of 09/12/2026 (``decisoes-nagare`` §13):

* **Production** is every environment with the production mark (DV35).
* **Change lead time** runs from the card's first commit to the first good production
  deploy that carried it; without the commit time, from the PR opening; without a PR, from
  the merge (DV36).
* **A failed change** is a production deploy that failed, was rolled back, or was followed
  by a rework (a move back) of one of its cards before the card's next production deploy.
  **Deployment rework** is a production deploy that carries a defect, a failure demand or an
  expedite card. **Recovery** runs from the failure to the next good deploy of the same
  environment and service (the rollback itself, when there is one) (DV37).
* **End to end** is cut by the events, with the columns as the fallback (DV38)::

      discovery   created            -> committed
      build       committed          -> first merge          | entering the publication wait
      wait        merge              -> first good deploy outside production
                                                             | entering the check column
      validation  that deploy        -> first good production deploy | delivery
      release     production deploy  -> flag released to the customers (or zero)

  A boundary the card never crossed collapses its phase into the next one, and every
  boundary is at least the one before, so the phases always add up to the total.
* **Released** means a flag served on to everyone or to a targeted audience in production
  (DV40); a partial rollout only shows on the card.

Every block says how many observations it stands on and flags ``low_confidence`` below
eight, like the rest of the metrics (§11 of the plan: "metric wrong becomes decision wrong").
"""

from __future__ import annotations

import math
import random
from collections import defaultdict
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from datetime import datetime, tzinfo
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from ..db import parse_iso
from ..models import (
    Card,
    CardMovement,
    CardType,
    Deployment,
    DevopsEvent,
    DevopsEventCard,
    Environment,
    EventRule,
    Incident,
    IncidentChange,
    Project,
)
from ..texts import N_, _
from .intervals import ACTIVITY, DAY, QUEUE
from .metrics import LOW_CONFIDENCE_SAMPLE, CardRecord, MetricsContext, percentile

__all__ = [
    "PHASES",
    "DeliveryData",
    "card_dates",
    "delivery",
    "load",
    "publication_delays",
    "release_notes",
]

FLAG = "devops_delivery_metrics"

#: The five phases of the customer lead time, in order (DVO-09).
PHASES: tuple[str, ...] = ("discovery", "build", "wait", "validation", "release")
_PHASE_LABEL = {
    "discovery": N_("Discovery"),
    "build": N_("Build"),
    "wait": N_("Waiting for publication"),
    "validation": N_("Validation"),
    "release": N_("Release"),
}
_LEVEL_LABEL = {
    "elite": N_("Elite"),
    "high": N_("High"),
    "medium": N_("Medium"),
    "low": N_("Low"),
}
_VALUE_AREA_LABEL = {
    "feature": N_("Feature"),
    "defect": N_("Defect"),
    "risk": N_("Risk"),
    "debt": N_("Debt"),
    "compliance": N_("Compliance"),
}
_SERVICE_CLASS_LABEL = {
    "expedite": N_("Expedite"),
    "standard": N_("Standard"),
    "fixed_date": N_("Fixed date"),
    "intangible": N_("Intangible"),
}
#: A deploy that carries one of these is a deployment rework (DV37).
_REWORK_TYPES = frozenset({"defect", "bug", "falha", "defeito"})
_HOUR = 3600.0


# ---------------------------------------------------------------------------
# loading
# ---------------------------------------------------------------------------


@dataclass
class DeliveryData:
    """What the delivery tools told about a board's cards, read once."""

    production: set[str]
    environments: list[dict[str, Any]]
    #: every deploy of the product, oldest first
    deployments: list[dict[str, Any]]
    #: per card: the change and flag events naming it, oldest first
    events: dict[str, list[dict[str, Any]]] = field(default_factory=dict)
    #: per card: the moves back recorded as rework (DV6), oldest first
    reworks: dict[str, list[datetime]] = field(default_factory=dict)
    #: the product's card type names (``card_types``), by key
    type_names: dict[str, str] = field(default_factory=dict)
    projects: dict[str, dict[str, Any]] = field(default_factory=dict)
    #: the board's publication wait column (where the merge rule puts the card), if any
    wait_column_id: str | None = None
    #: NGK-136 (DVO-14): the product's incidents, oldest first, with the deploy active when
    #: each was detected, when it recovered (resolved, or the failure card delivered first)
    #: and whether it counts as that deploy failing (not every recent change dismissed)
    incidents: list[dict[str, Any]] = field(default_factory=list)

    def is_production(self, environment: str | None) -> bool:
        return bool(environment) and environment in self.production


def _chunks(values: Sequence[str], size: int = 500) -> Iterable[Sequence[str]]:
    for start in range(0, len(values), size):
        yield values[start : start + size]


def load(db: Session, ctx: MetricsContext) -> DeliveryData:
    """Read the product's environments and deploys and the board cards' change and flag
    events, in a handful of queries (the metrics context already holds the cards)."""
    product = str(ctx.board.get("product_id") or "nagare")
    environments = [
        {
            "key": row.key,
            "name": row.name,
            "is_production": bool(row.is_production),
            "position": row.position,
        }
        for row in db.scalars(
            select(Environment)
            .where(Environment.product_id == product)
            .order_by(Environment.position, Environment.key)
        )
    ]
    deployments = [
        {
            "id": row.id,
            "environment": row.environment_key,
            "service": row.service,
            "version": row.version,
            "commit": row.commit,
            "result": row.result,
            "at": parse_iso(row.deployed_at),
            "deployed_at": row.deployed_at,
            "actor": row.actor,
            "url": row.url,
            "card_ids": [str(c) for c in (row.card_ids or [])],
        }
        for row in db.scalars(
            select(Deployment)
            .where(Deployment.product_id == product)
            .order_by(Deployment.deployed_at, Deployment.id)
        )
    ]
    card_ids = list(ctx.records_by_id)
    events: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for chunk in _chunks(card_ids):
        rows = db.execute(
            select(
                DevopsEventCard.card_id,
                DevopsEvent.time,
                DevopsEvent.kind,
                DevopsEvent.type,
                DevopsEvent.summary,
            )
            .join(DevopsEvent, DevopsEvent.id == DevopsEventCard.event_id)
            .where(
                DevopsEventCard.card_id.in_(chunk),
                DevopsEvent.kind.in_(("change", "feature")),
            )
            .order_by(DevopsEvent.time, DevopsEvent.id)
        )
        for card_id, time_, kind, type_, summary in rows:
            events[str(card_id)].append(
                {
                    "at": parse_iso(time_),
                    "kind": kind,
                    "type": type_ or "",
                    "summary": dict(summary or {}),
                }
            )
    reworks: dict[str, list[datetime]] = defaultdict(list)
    for row in db.execute(
        select(CardMovement.card_id, CardMovement.moved_at)
        .where(
            CardMovement.board_id == ctx.board_id,
            CardMovement.rework_category.is_not(None),
        )
        .order_by(CardMovement.moved_at)
    ):
        moment = parse_iso(row.moved_at)
        if moment is not None:
            reworks[str(row.card_id)].append(moment)
    type_names = {
        row.key: row.name
        for row in db.scalars(select(CardType).where(CardType.product_id == product))
        if row.name
    }
    projects = {
        row.id: {"id": row.id, "key": row.key, "name": row.name}
        for row in db.scalars(select(Project))
    }
    merge_rule = db.scalar(
        select(EventRule.column_id)
        .where(
            EventRule.board_id == ctx.board_id,
            EventRule.trigger == "change_merged",
            EventRule.is_active.is_(True),
        )
        .order_by(EventRule.position)
        .limit(1)
    )
    return DeliveryData(
        production={env["key"] for env in environments if env["is_production"]},
        environments=environments,
        deployments=deployments,
        events=dict(events),
        reworks=dict(reworks),
        type_names=type_names,
        projects=projects,
        wait_column_id=str(merge_rule) if merge_rule else None,
        incidents=_load_incidents(db, product),
    )


def _load_incidents(db: Session, product: str) -> list[dict[str, Any]]:
    """The product's incidents (NGK-136), read only when the failure demand flag left any."""
    states: dict[str, list[str]] = defaultdict(list)
    for incident_id, state in db.execute(
        select(IncidentChange.incident_id, IncidentChange.state)
        .join(Incident, Incident.id == IncidentChange.incident_id)
        .where(Incident.product_id == product)
    ):
        states[str(incident_id)].append(str(state))
    out = []
    for row, delivered_at, service_class, value_area in db.execute(
        select(Incident, Card.delivered_at, Card.service_class, Card.value_area)
        .outerjoin(Card, Card.id == Incident.card_id)
        .where(Incident.product_id == product)
        .order_by(Incident.detected_at, Incident.id)
    ):
        detected = parse_iso(row.detected_at)
        if detected is None:
            continue
        recovered = parse_iso(row.resolved_at)
        delivered = parse_iso(delivered_at)
        if delivered is not None and (recovered is None or delivered < recovered):
            recovered = delivered
        changes = states.get(str(row.id), [])
        out.append(
            {
                "id": row.id,
                "title": row.title,
                "severity": row.severity,
                "environment": row.environment_key,
                "deployment_id": row.deployment_id,
                "card_id": row.card_id,
                "detected": detected,
                "recovered": recovered,
                "changes": len(changes),
                "confirmed": sum(1 for state in changes if state == "confirmed"),
                "dismissed_all": bool(changes) and all(state == "dismissed" for state in changes),
                "service_class": service_class,
                "value_area": value_area,
            }
        )
    return out


# ---------------------------------------------------------------------------
# per card: the milestones
# ---------------------------------------------------------------------------


def _is_merge(event: Mapping[str, Any]) -> bool:
    return ".change.merged" in event["type"]


def _is_opened(event: Mapping[str, Any]) -> bool:
    return ".change.created" in event["type"]


@dataclass
class Milestones:
    """When a card crossed each point of the delivery chain (``None``: never)."""

    first_change: datetime | None = None
    #: where ``first_change`` came from: ``commit``, ``pr`` or ``merge``
    change_source: str | None = None
    merged: datetime | None = None
    staging: datetime | None = None
    production: datetime | None = None
    production_deploy: str | None = None
    released: datetime | None = None
    #: the flag's last state in production (``released``, ``partial``, ``rolledback``)
    flag_state: str | None = None


def _milestones(
    card_id: str, data: DeliveryData, by_card: Mapping[str, list[dict[str, Any]]]
) -> Milestones:
    out = Milestones()
    commits: list[datetime] = []
    opened: list[datetime] = []
    merges: list[datetime] = []
    for event in data.events.get(card_id, []):
        at = event["at"]
        if at is None:
            continue
        summary = event["summary"]
        if event["kind"] == "change":
            for commit in summary.get("commits") or []:
                moment = parse_iso(commit.get("time")) if isinstance(commit, dict) else None
                if moment is not None:
                    commits.append(moment)
            if _is_merge(event):
                merges.append(at)
            elif _is_opened(event):
                opened.append(at)
        elif event["kind"] == "feature":
            env = summary.get("environment")
            if env and not data.is_production(env):
                continue
            outcome = summary.get("outcome")
            out.flag_state = outcome
            if outcome == "released" and out.released is None:
                out.released = at
    if commits:
        out.first_change, out.change_source = min(commits), "commit"
    elif opened:
        out.first_change, out.change_source = min(opened), "pr"
    elif merges:
        out.first_change, out.change_source = min(merges), "merge"
    out.merged = min(merges) if merges else None
    for deploy in by_card.get(card_id, []):
        if deploy["result"] != "success" or deploy["at"] is None:
            continue
        if data.is_production(deploy["environment"]):
            if out.production is None:
                out.production = deploy["at"]
                out.production_deploy = deploy["id"]
        elif out.staging is None:
            out.staging = deploy["at"]
    if out.production is not None and out.released is not None and out.released < out.production:
        # A flag switched on before the code got there releases nothing until the deploy.
        out.released = out.production
    return out


def _deploys_by_card(data: DeliveryData) -> dict[str, list[dict[str, Any]]]:
    out: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for deploy in data.deployments:
        for card_id in deploy["card_ids"]:
            out[card_id].append(deploy)
    return out


# ---------------------------------------------------------------------------
# per card: the phases
# ---------------------------------------------------------------------------


@dataclass
class _Columns:
    """The board's columns the fallback boundaries read (unified order)."""

    build: str | None
    wait: str | None
    check: str | None


def _flow_columns(ctx: MetricsContext, data: DeliveryData) -> _Columns:
    ordered = sorted(
        ctx.columns_by_id.values(),
        key=lambda c: (0 if c.get("segment") == "upstream" else 1, int(c.get("position") or 0)),
    )
    commitment = ctx.commitment_column or next(
        (c for c in ordered if c.get("segment") == "downstream"), None
    )
    start = next(
        (i for i, c in enumerate(ordered) if commitment and c["id"] == commitment["id"]), 0
    )
    after = ordered[start:]
    build = next((c for c in after if c.get("kind") == ACTIVITY), None)
    rest = after[after.index(build) + 1 :] if build else []
    wait = None
    if data.wait_column_id and data.wait_column_id in ctx.columns_by_id:
        wait = ctx.columns_by_id[data.wait_column_id]
    else:
        wait = next((c for c in rest if c.get("kind") == QUEUE), None)
    if wait is not None and wait in ordered:
        rest = ordered[ordered.index(wait) + 1 :]
    check = next((c for c in rest if c.get("kind") == ACTIVITY), None)
    return _Columns(
        build=build["id"] if build else None,
        wait=wait["id"] if wait else None,
        check=check["id"] if check and wait else None,
    )


def _first_entry(
    record: CardRecord, column_id: str | None, after: datetime | None
) -> datetime | None:
    if column_id is None:
        return None
    for interval in record.intervals:
        if interval.column_id != column_id:
            continue
        entered = parse_iso(interval.entered_at)
        if entered is not None and (after is None or entered >= after):
            return entered
    return None


@dataclass
class CardPhases:
    record: CardRecord
    milestones: Milestones
    #: the six boundaries (created ... end), each at least the one before
    bounds: list[datetime]
    #: where each phase's end came from: ``event``, ``column`` or ``none`` (collapsed)
    sources: list[str]

    @property
    def end(self) -> datetime:
        return self.bounds[-1]

    def seconds(self, phase: str) -> float:
        index = PHASES.index(phase)
        return max(0.0, (self.bounds[index + 1] - self.bounds[index]).total_seconds())

    @property
    def total_seconds(self) -> float:
        return max(0.0, (self.end - self.bounds[0]).total_seconds())


def _phases(record: CardRecord, milestones: Milestones, columns: _Columns) -> CardPhases | None:
    """The card's five phases, or ``None`` when it has not reached its end yet."""
    created = record.created_at or record.start_at
    production_end = milestones.production or record.delivered_at
    if created is None or production_end is None:
        return None
    committed = record.committed_at or created
    build_end = milestones.merged
    build_source = "event"
    if build_end is None:
        build_end = _first_entry(record, columns.wait, committed)
        build_source = "column"
    wait_end = milestones.staging
    wait_source = "event"
    if wait_end is None:
        wait_end = _first_entry(record, columns.check, build_end or committed)
        wait_source = "column"
    validation_end = production_end
    validation_source = "event" if milestones.production else "column"
    release_end = milestones.released if milestones.production else None
    release_source = "event"
    raw: list[tuple[datetime | None, str]] = [
        (created, "event"),
        (committed, "event" if record.committed_at else "none"),
        (build_end, build_source),
        (wait_end, wait_source),
        (validation_end, validation_source),
        (release_end, release_source),
    ]
    # A boundary never crossed takes the next known one (its phase collapses to zero and
    # the one before absorbs the time); every boundary is at least the one before.
    bounds: list[datetime] = []
    sources: list[str] = []
    for index, (moment, source) in enumerate(raw):
        if moment is None:
            later = next((m for m, _s in raw[index + 1 :] if m is not None), None)
            moment = later if later is not None else (bounds[-1] if bounds else created)
            source = "none"
        if bounds and moment < bounds[-1]:
            moment = bounds[-1]
        bounds.append(moment)
        sources.append(source)
    return CardPhases(record=record, milestones=milestones, bounds=bounds, sources=sources[1:])


# ---------------------------------------------------------------------------
# small helpers
# ---------------------------------------------------------------------------


def _days(seconds: float | None) -> float | None:
    return None if seconds is None else round(seconds / DAY, 2)


def _r(value: float | None, digits: int = 2) -> float | None:
    return None if value is None or math.isnan(value) else round(value, digits)


def _stats(values: Sequence[float]) -> dict[str, Any]:
    """P50/P85/mean of durations in days, with the sample size."""
    clean = [v for v in values if v is not None]
    return {
        "p50": _r(percentile(clean, 50)),
        "p85": _r(percentile(clean, 85)),
        "mean": _r(sum(clean) / len(clean)) if clean else None,
        "sample_size": len(clean),
        "low_confidence": len(clean) < LOW_CONFIDENCE_SAMPLE,
    }


def _iso(moment: datetime | None) -> str | None:
    return moment.strftime("%Y-%m-%dT%H:%M:%SZ") if moment else None


def _in(moment: datetime | None, start: datetime, end: datetime) -> bool:
    return moment is not None and start <= moment <= end


def _type_label(key: str | None, data: DeliveryData) -> str:
    key = key or "feature"
    if key in data.type_names:
        return data.type_names[key]
    label = _VALUE_AREA_LABEL.get(key)
    return _(label) if label else key.replace("_", " ").capitalize()


def _level(value: float | None, thresholds: Sequence[tuple[float, str]]) -> str | None:
    if value is None:
        return None
    for limit, name in thresholds:
        if value < limit:
            return name
    return "low"


def _kpi(
    key: str,
    label: str,
    value: float | None,
    unit: str,
    sample: int,
    level: str | None,
    previous: float | None,
    **extra: Any,
) -> dict[str, Any]:
    return {
        "key": key,
        "label": label,
        "value": _r(value, 3),
        "unit": unit,
        "sample_size": sample,
        "low_confidence": sample < LOW_CONFIDENCE_SAMPLE,
        "level": level,
        "level_label": _(_LEVEL_LABEL[level]) if level else None,
        "previous": _r(previous, 3),
        **extra,
    }


# ---------------------------------------------------------------------------
# DORA
# ---------------------------------------------------------------------------


def _board_production_deploys(
    ctx: MetricsContext, data: DeliveryData
) -> tuple[list[dict[str, Any]], int]:
    """Production deploys that carried a card of this board (filters honoured), and how
    many production deploys of the product carried no card at all."""
    board_cards = set(ctx.records_by_id)
    mine, unlinked = [], 0
    for deploy in data.deployments:
        if not data.is_production(deploy["environment"]) or deploy["at"] is None:
            continue
        if not deploy["card_ids"]:
            unlinked += 1
        elif board_cards.intersection(deploy["card_ids"]):
            mine.append(deploy)
    return mine, unlinked


def _failures(
    deploys: list[dict[str, Any]], data: DeliveryData
) -> dict[str, tuple[str, datetime, datetime | None]]:
    """``{deploy id: (why, failed at, recovered at)}`` for the production changes that failed.

    ``deploys`` are every production deploy (all results) of the scope, oldest first.
    """
    out: dict[str, tuple[str, datetime, datetime | None]] = {}
    lane: dict[tuple[str, str | None], list[dict[str, Any]]] = defaultdict(list)
    for deploy in deploys:
        lane[(deploy["environment"], deploy["service"])].append(deploy)
    for items in lane.values():
        for index, deploy in enumerate(items):
            later = items[index + 1 :]
            next_good = next((d for d in later if d["result"] == "success"), None)
            if deploy["result"] == "failure":
                out[deploy["id"]] = (
                    "failure",
                    deploy["at"],
                    next_good["at"] if next_good else None,
                )
                continue
            if deploy["result"] != "success":
                continue
            rollback = next((d for d in later if d["result"] in ("success", "rolledback")), None)
            if rollback is not None and rollback["result"] == "rolledback":
                out[deploy["id"]] = ("rolledback", deploy["at"], rollback["at"])
                continue
            # A rework of one of its cards after it, before that card's next production deploy.
            for card_id in deploy["card_ids"]:
                card_next = next(
                    (
                        d["at"]
                        for d in later
                        if card_id in d["card_ids"] and d["result"] == "success"
                    ),
                    None,
                )
                hit = next(
                    (
                        at
                        for at in data.reworks.get(card_id, [])
                        if at > deploy["at"] and (card_next is None or at < card_next)
                    ),
                    None,
                )
                if hit is not None:
                    out[deploy["id"]] = ("rework", deploy["at"], card_next)
                    break
    # NGK-136 (DVO-14, Paulo 10/12/2026): an incident tied to a production deploy makes it a
    # failed change from the detection to the recovery (resolved, or the failure card
    # delivered first), unless every recent change was dismissed. A failed or rolled back
    # deploy keeps its own reason; an incident tells more than a later rework.
    by_deploy: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for incident in data.incidents:
        if incident["deployment_id"] and not incident["dismissed_all"]:
            by_deploy[str(incident["deployment_id"])].append(incident)
    for deploy in deploys:
        found = by_deploy.get(deploy["id"])
        if not found or deploy["result"] != "success":
            continue
        if deploy["id"] in out and out[deploy["id"]][0] != "rework":
            continue
        first = min(item["detected"] for item in found)
        ends = [item["recovered"] for item in found]
        recovered = None if any(end is None for end in ends) else max(ends)
        out[deploy["id"]] = ("incident", first, recovered)
    return out


def _class_and_type_failures(
    ctx: MetricsContext,
    data: DeliveryData,
    changes: list[dict[str, Any]],
    failures: Mapping[str, tuple[str, datetime, datetime | None]],
) -> dict[str, list[dict[str, Any]]]:
    """The change failure rate and recovery per service class and card type of the cards
    the production deploys carried (DVO-14: "por classe e tipo"). A deploy carrying two
    classes counts in both."""
    out: dict[str, list[dict[str, Any]]] = {}
    for dimension in ("service_class", "value_area"):
        groups: dict[str, list[dict[str, Any]]] = defaultdict(list)
        for deploy in changes:
            seen: set[str] = set()
            for card_id in deploy["card_ids"]:
                record = ctx.records_by_id.get(card_id)
                if record is None:
                    continue
                value = str(record.card.get(dimension) or "")
                if value and value not in seen:
                    seen.add(value)
                    groups[value].append(deploy)
        rows = []
        for key, items in sorted(groups.items(), key=lambda kv: (-len(kv[1]), kv[0])):
            failed = [d for d in items if d["id"] in failures]
            hours = [
                (failures[d["id"]][2] - failures[d["id"]][1]).total_seconds() / _HOUR
                for d in failed
                if failures[d["id"]][2] is not None
            ]
            rows.append(
                {
                    "key": key,
                    "label": _(_SERVICE_CLASS_LABEL[key])
                    if dimension == "service_class" and key in _SERVICE_CLASS_LABEL
                    else _type_label(key, data)
                    if dimension == "value_area"
                    else key,
                    "changes": len(items),
                    "failed": len(failed),
                    "rate": _r(len(failed) / len(items) * 100, 1) if items else None,
                    "recovery_hours": _r(percentile(hours, 50), 3),
                }
            )
        out["by_class" if dimension == "service_class" else "by_type"] = rows
    return out


def _failure_demand(
    ctx: MetricsContext,
    data: DeliveryData,
    deploys: list[dict[str, Any]],
    start: datetime,
    end: datetime,
) -> dict[str, Any]:
    """The incidents of the window that touch the board (DVO-14): the failure card on it,
    or the deploy carried its cards. Recovery here is detection to recovery, every
    incident (the DORA recovery counts only those tied to a production deploy)."""
    board_deploys = {d["id"] for d in deploys}
    board_cards = set(ctx.records_by_id)
    rows = [
        item
        for item in data.incidents
        if _in(item["detected"], start, end)
        and (
            (item["card_id"] and item["card_id"] in board_cards)
            or (item["deployment_id"] and item["deployment_id"] in board_deploys)
        )
    ]
    hours = [
        (item["recovered"] - item["detected"]).total_seconds() / _HOUR
        for item in rows
        if item["recovered"] is not None
    ]
    severities: dict[str, int] = defaultdict(int)
    for item in rows:
        severities[item["severity"]] += 1
    keys = {cid: rec.card.get("key") for cid, rec in ctx.records_by_id.items()}
    return {
        "incidents": len(rows),
        "open": sum(1 for item in rows if item["recovered"] is None),
        "with_card": sum(1 for item in rows if item["card_id"]),
        "tied_to_deploy": sum(1 for item in rows if item["deployment_id"]),
        "confirmed_cause": sum(1 for item in rows if item["confirmed"]),
        "all_dismissed": sum(1 for item in rows if item["dismissed_all"]),
        "recovery_hours": _r(percentile(hours, 50), 3),
        "recovery_p85_hours": _r(percentile(hours, 85), 3),
        "recovered": len(hours),
        "by_severity": dict(severities),
        "items": [
            {
                "id": item["id"],
                "title": item["title"],
                "severity": item["severity"],
                "environment": item["environment"],
                "detected_at": _iso(item["detected"]),
                "recovered_at": _iso(item["recovered"]),
                "card": keys.get(item["card_id"]) if item["card_id"] else None,
                "card_id": item["card_id"],
                "confirmed": item["confirmed"],
                "changes": item["changes"],
            }
            for item in reversed(rows[-50:])
        ],
    }


def _is_rework_deploy(deploy: Mapping[str, Any], ctx: MetricsContext) -> bool:
    for card_id in deploy["card_ids"]:
        record = ctx.records_by_id.get(card_id)
        if record is None:
            continue
        card = record.card
        if (
            str(card.get("value_area") or "").lower() in _REWORK_TYPES
            or card.get("demand_type") == "failure"
            or card.get("service_class") == "expedite"
        ):
            return True
    return False


def _dora_window(
    ctx: MetricsContext,
    data: DeliveryData,
    milestones: Mapping[str, Milestones],
    deploys: list[dict[str, Any]],
    failures: Mapping[str, tuple[str, datetime, datetime | None]],
    start: datetime,
    end: datetime,
) -> dict[str, Any]:
    changes = [
        d for d in deploys if d["result"] in ("success", "failure") and _in(d["at"], start, end)
    ]
    good = [d for d in changes if d["result"] == "success"]
    days = max((end - start).total_seconds() / DAY, 1.0 / 24.0)
    per_day = len(good) / days
    failed = [d for d in changes if d["id"] in failures]
    recoveries = [
        (failures[d["id"]][2] - failures[d["id"]][1]).total_seconds() / _HOUR
        for d in failed
        if failures[d["id"]][2] is not None
    ]
    lead_hours: list[float] = []
    sources: dict[str, int] = defaultdict(int)
    without_change = 0
    for card_id, mark in milestones.items():
        if card_id not in ctx.records_by_id or not _in(mark.production, start, end):
            continue
        if mark.first_change is None or mark.production is None:
            without_change += 1
            continue
        lead_hours.append(max(0.0, (mark.production - mark.first_change).total_seconds() / _HOUR))
        sources[mark.change_source or "-"] += 1
    rework = [d for d in changes if _is_rework_deploy(d, ctx)]
    return {
        "deploys": len(good),
        "changes": len(changes),
        "days": days,
        "per_day": per_day,
        "per_week": per_day * 7,
        "deploy_days": len({d["at"].date() for d in good}),
        "failed": len(failed),
        "failure_rate": (len(failed) / len(changes) * 100) if changes else None,
        "failures_by_reason": {
            reason: sum(1 for d in failed if failures[d["id"]][0] == reason)
            for reason in ("failure", "rolledback", "rework", "incident")
        },
        **_class_and_type_failures(ctx, data, changes, failures),
        "recovery_hours": percentile(recoveries, 50),
        "recovery_p85_hours": percentile(recoveries, 85),
        "recoveries": len(recoveries),
        "unrecovered": len(failed) - len(recoveries),
        "lead_hours": percentile(lead_hours, 50),
        "lead_p85_hours": percentile(lead_hours, 85),
        "lead_sample": len(lead_hours),
        "lead_sources": dict(sources),
        "lead_without_change": without_change,
        "rework_deploys": len(rework),
        "rework_rate": (len(rework) / len(changes) * 100) if changes else None,
    }


def _dora(now: dict[str, Any], before: dict[str, Any], unlinked: int) -> dict[str, Any]:
    freq_level = None
    if now["deploys"]:
        rate = now["per_day"]
        freq_level = (
            "elite"
            if rate >= 1
            else "high"
            if rate >= 1 / 7
            else "medium"
            if rate >= 1 / 30
            else "low"
        )
    lead_days = None if now["lead_hours"] is None else now["lead_hours"] / 24
    kpis = [
        _kpi(
            "deployment_frequency",
            _("Deployment frequency"),
            now["per_week"],
            "per_week",
            now["deploys"],
            freq_level,
            before["per_week"],
            count=now["deploys"],
            previous_count=before["deploys"],
            deploy_days=now["deploy_days"],
        ),
        _kpi(
            "change_lead_time",
            _("Change lead time"),
            lead_days,
            "days",
            now["lead_sample"],
            _level(now["lead_hours"], ((24, "elite"), (24 * 7, "high"), (24 * 30, "medium"))),
            None if before["lead_hours"] is None else before["lead_hours"] / 24,
            p85=_r(None if now["lead_p85_hours"] is None else now["lead_p85_hours"] / 24, 3),
            starts=now["lead_sources"],
            without_change=now["lead_without_change"],
        ),
        _kpi(
            "change_failure_rate",
            _("Change failure rate"),
            now["failure_rate"],
            "percent",
            now["changes"],
            _level(
                now["failure_rate"], ((5.0001, "elite"), (10.0001, "high"), (15.0001, "medium"))
            ),
            before["failure_rate"],
            failed=now["failed"],
            by_reason=now["failures_by_reason"],
            by_class=now["by_class"],
            by_type=now["by_type"],
        ),
        _kpi(
            "recovery_time",
            _("Failed deployment recovery time"),
            now["recovery_hours"],
            "hours",
            now["recoveries"],
            _level(now["recovery_hours"], ((1, "elite"), (24, "high"), (24 * 7, "medium"))),
            before["recovery_hours"],
            p85=_r(now["recovery_p85_hours"], 3),
            unrecovered=now["unrecovered"],
        ),
        _kpi(
            "deployment_rework_rate",
            _("Deployment rework rate"),
            now["rework_rate"],
            "percent",
            now["changes"],
            None,
            before["rework_rate"],
            rework=now["rework_deploys"],
        ),
    ]
    return {
        "kpis": kpis,
        "unlinked_production_deploys": unlinked,
        "note": _(
            "DORA levels follow the State of DevOps report (2023/2024); deployment rework has "
            "no level yet. Below 8 observations a number is only an indication."
        ),
    }


# ---------------------------------------------------------------------------
# the whole panel
# ---------------------------------------------------------------------------


def _pearson(points: Sequence[tuple[float, float]]) -> float | None:
    if len(points) < 3:
        return None
    xs = [p[0] for p in points]
    ys = [p[1] for p in points]
    mx, my = sum(xs) / len(xs), sum(ys) / len(ys)
    sxx = sum((x - mx) ** 2 for x in xs)
    syy = sum((y - my) ** 2 for y in ys)
    if sxx == 0 or syy == 0:
        return None
    return sum((x - mx) * (y - my) for x, y in points) / math.sqrt(sxx * syy)


def _wait_seconds(record: CardRecord, column_id: str | None) -> float:
    if column_id is None:
        return 0.0
    return sum(i.seconds for i in record.intervals if i.column_id == column_id)


def card_phases(
    ctx: MetricsContext, data: DeliveryData
) -> tuple[dict[str, Milestones], dict[str, CardPhases]]:
    """Milestones of every card and the phases of those that reached their end."""
    by_card = _deploys_by_card(data)
    columns = _flow_columns(ctx, data)
    milestones = {cid: _milestones(cid, data, by_card) for cid in ctx.records_by_id}
    phases: dict[str, CardPhases] = {}
    for cid, record in ctx.records_by_id.items():
        item = _phases(record, milestones[cid], columns)
        if item is not None:
            phases[cid] = item
    return milestones, phases


def delivery(ctx: MetricsContext, data: DeliveryData) -> dict[str, Any]:
    """The Delivery panel (DVO-09 to 11) for the context's window, against the one before."""
    start, end = ctx.window_start, ctx.window_end
    prev_start, prev_end = ctx.previous_start, ctx.previous_end
    milestones, phases = card_phases(ctx, data)
    columns = _flow_columns(ctx, data)
    deploys, unlinked = _board_production_deploys(ctx, data)
    failures = _failures(deploys, data)
    now = _dora_window(ctx, data, milestones, deploys, failures, start, end)
    before = _dora_window(ctx, data, milestones, deploys, failures, prev_start, prev_end)

    # -- end to end (DVO-09) -------------------------------------------------
    done = [p for p in phases.values() if _in(p.end, start, end)]
    done_before = [p for p in phases.values() if _in(p.end, prev_start, prev_end)]
    phase_rows = []
    total_mean = sum(p.total_seconds for p in done) / len(done) if done else 0
    for phase in PHASES:
        values = [p.seconds(phase) / DAY for p in done]
        index = PHASES.index(phase)
        by_event = sum(1 for p in done if p.sources[index] == "event")
        stats = _stats(values)
        phase_rows.append(
            {
                "key": phase,
                "label": _(_PHASE_LABEL[phase]),
                **stats,
                "share_pct": _r(stats["mean"] * DAY / total_mean * 100, 1)
                if total_mean and stats["mean"] is not None
                else None,
                "from_events": by_event,
                "previous": _stats([p.seconds(phase) / DAY for p in done_before])["p50"],
            }
        )
    total = _stats([p.total_seconds / DAY for p in done])
    total["previous"] = _stats([p.total_seconds / DAY for p in done_before])["p50"]

    # -- by card type --------------------------------------------------------
    by_type: dict[str, list[CardPhases]] = defaultdict(list)
    for item in done:
        by_type[str(item.record.card.get("value_area") or "feature")].append(item)
    types = []
    for key, items in sorted(by_type.items(), key=lambda kv: (-len(kv[1]), kv[0])):
        types.append(
            {
                "key": key,
                "label": _type_label(key, data),
                "count": len(items),
                "share_pct": _r(len(items) / len(done) * 100, 1) if done else None,
                **{
                    name: value
                    for name, value in _stats([p.total_seconds / DAY for p in items]).items()
                    if name in ("p50", "p85", "mean")
                },
                "phases": {
                    phase: _r(sum(p.seconds(phase) for p in items) / len(items) / DAY)
                    for phase in PHASES
                },
            }
        )

    # -- batch and publication window (DVO-10) -------------------------------
    first_in: dict[str, list[str]] = defaultdict(list)
    for cid, mark in milestones.items():
        if mark.production_deploy:
            first_in[mark.production_deploy].append(cid)
    batch_rows = []
    points: list[tuple[float, float]] = []
    for deploy in deploys:
        if deploy["result"] != "success" or not _in(deploy["at"], start, end):
            continue
        new_cards = first_in.get(deploy["id"], [])
        leads = [phases[c].total_seconds / DAY for c in new_cards if c in phases]
        median_lead = percentile(leads, 50)
        if new_cards and median_lead is not None:
            points.append((float(len(new_cards)), median_lead))
        batch_rows.append(
            {
                "deployment_id": deploy["id"],
                "deployed_at": deploy["deployed_at"],
                "environment": deploy["environment"],
                "service": deploy["service"],
                "version": deploy["version"],
                "cards": len(new_cards),
                "carried": len([c for c in deploy["card_ids"] if c in ctx.records_by_id]),
                "lead_p50": _r(median_lead),
            }
        )
    sizes = [float(row["cards"]) for row in batch_rows]
    waits = []
    for item in done:
        seconds = _wait_seconds(item.record, columns.wait)
        waits.append(
            {
                "card_id": item.record.id,
                "key": item.record.card.get("key"),
                "title": item.record.card.get("title"),
                "days": _r(seconds / DAY),
            }
        )
    waits.sort(key=lambda row: -(row["days"] or 0))
    wait_column = ctx.columns_by_id.get(columns.wait or "")
    correlation = _pearson(points)
    batch = {
        "deploys": len(batch_rows),
        "size": _stats(sizes),
        "max": max(sizes) if sizes else None,
        "rows": batch_rows,
        "wait_column": {"id": wait_column["id"], "name": wait_column.get("name")}
        if wait_column
        else None,
        "wait": _stats([row["days"] or 0.0 for row in waits]),
        "waits": waits[:50],
        "points": [{"x": x, "y": _r(y)} for x, y in points],
        "correlation": _r(correlation, 3),
        "reading": _batch_reading(correlation, len(points)),
    }

    # -- deploy is not release (DVO-11) ---------------------------------------
    released = []
    waiting = []
    for cid, mark in milestones.items():
        record = ctx.records_by_id[cid]
        if mark.production is None:
            continue
        row = {
            "card_id": cid,
            "key": record.card.get("key"),
            "title": record.card.get("title"),
            "production_at": _iso(mark.production),
            "released_at": _iso(mark.released),
            "days": _days((mark.released - mark.production).total_seconds())
            if mark.released
            else None,
            "flag_state": mark.flag_state,
        }
        if mark.released is not None and _in(mark.released, start, end):
            released.append(row)
        elif mark.released is None and mark.flag_state in ("partial", "rolledback"):
            waiting.append(row)
    released.sort(key=lambda row: row["released_at"] or "")
    release = {
        **_stats([row["days"] for row in released if row["days"] is not None]),
        "released": released,
        "waiting": waiting,
    }

    # -- the production deploys of the window ---------------------------------
    keys = {cid: rec.card.get("key") for cid, rec in ctx.records_by_id.items()}
    window_deploys = [
        {
            "id": d["id"],
            "deployed_at": d["deployed_at"],
            "environment": d["environment"],
            "service": d["service"],
            "version": d["version"],
            "result": d["result"],
            "failed": d["id"] in failures,
            "failure_reason": failures[d["id"]][0] if d["id"] in failures else None,
            "recovered_at": _iso(failures[d["id"]][2]) if d["id"] in failures else None,
            "rework": _is_rework_deploy(d, ctx),
            "cards": [keys[c] for c in d["card_ids"] if c in keys],
        }
        for d in deploys
        if _in(d["at"], start, end)
    ]
    window_deploys.reverse()

    return {
        "board_id": ctx.board_id,
        "board_name": ctx.board.get("name"),
        "filters": ctx.filters(),
        "previous": {"from": _iso(prev_start), "to": _iso(prev_end)},
        "production_environments": sorted(data.production),
        "has_production": bool(data.production),
        "dora": _dora(now, before, unlinked),
        "end_to_end": {
            "phases": phase_rows,
            "total": total,
            "delivered": len(done),
            "in_production": sum(1 for p in done if p.milestones.production is not None),
        },
        "by_type": types,
        "batch": batch,
        "release": release,
        "deployments": window_deploys,
        # NGK-136 (DVO-14): the incidents of the window, when the failure demand left any
        "failure_demand": _failure_demand(ctx, data, deploys, start, end)
        if data.incidents
        else None,
        "low_confidence_sample": LOW_CONFIDENCE_SAMPLE,
    }


def _batch_reading(correlation: float | None, points: int) -> str:
    if correlation is None:
        return _("Too few production deploys with cards to relate batch size and lead time.")
    if correlation >= 0.5:
        return _(
            "Bigger batches came with longer lead times (r = {r}): smaller, more frequent "
            "deploys should shorten the wait.",
            r=f"{correlation:.2f}",
        )
    if correlation <= -0.5:
        return _(
            "Bigger batches came with shorter lead times (r = {r}): the batch is not what "
            "holds the work back here.",
            r=f"{correlation:.2f}",
        )
    return _(
        "Batch size and lead time barely move together (r = {r}, {n} deploys).",
        r=f"{correlation:.2f}",
        n=points,
    )


# ---------------------------------------------------------------------------
# DVO-13: the publication time the forecast adds
# ---------------------------------------------------------------------------


def publication_delays(ctx: MetricsContext, data: DeliveryData) -> dict[str, Any]:
    """Days from the board's delivery to the first good production deploy, per card (zero
    when the deploy came first), and the cards delivered still waiting for production."""
    milestones, _phases_unused = card_phases(ctx, data)
    delays: list[float] = []
    pending: list[float] = []
    for cid, record in ctx.records_by_id.items():
        if record.delivered_at is None:
            continue
        mark = milestones[cid]
        reached = mark.released or mark.production
        if reached is not None:
            delays.append(max(0.0, (reached - record.delivered_at).total_seconds()) / DAY)
        elif data.production:
            pending.append(max(0.0, (ctx.now - record.delivered_at).total_seconds()) / DAY)
    return {
        "delays": delays,
        "pending": len(pending),
        "pending_oldest_days": _r(max(pending)) if pending else None,
        "has_production": bool(data.production),
    }


# ---------------------------------------------------------------------------
# the card's Delivery tab dates (DVO-11) and the release notes (DVO-12)
# ---------------------------------------------------------------------------


def card_dates(
    card_id: str,
    production: set[str],
    deployments: Sequence[Mapping[str, Any]],
    events: Sequence[Mapping[str, Any]],
) -> dict[str, Any]:
    """In production since / released to the customers since, for one card."""
    data = DeliveryData(
        production=production,
        environments=[],
        deployments=[
            {**d, "at": parse_iso(d.get("deployed_at")), "card_ids": [card_id]} for d in deployments
        ],
        events={card_id: [{**e, "at": parse_iso(e.get("time"))} for e in events]},
    )
    mark = _milestones(card_id, data, {card_id: data.deployments})
    return {
        "production_at": _iso(mark.production),
        "released_at": _iso(mark.released),
        "flag_state": mark.flag_state,
        "deploy_to_release_days": _days((mark.released - mark.production).total_seconds())
        if mark.released and mark.production
        else None,
        "first_change_at": _iso(mark.first_change),
        "change_lead_time_days": _days((mark.production - mark.first_change).total_seconds())
        if mark.production and mark.first_change
        else None,
    }


_GROUP_ORDER = ("feature", "defect", "debt", "risk", "compliance")


def release_notes(
    deployment: Mapping[str, Any],
    cards: Sequence[Mapping[str, Any]],
    *,
    type_names: Mapping[str, str],
    projects: Mapping[str, Mapping[str, Any]],
    environment_name: str | None = None,
    zone: tzinfo | None = None,
) -> dict[str, Any]:
    """The deploy's notes in Markdown, grouped by card type and project (DVO-12).

    Each line is the card's ``release_note`` (or its title), its key, class and client.
    The Nagare writes the notes; publishing them is the pipeline's job.
    """
    data = DeliveryData(
        production=set(), environments=[], deployments=[], type_names=dict(type_names)
    )
    groups: dict[str, dict[str, list[Mapping[str, Any]]]] = defaultdict(lambda: defaultdict(list))
    for card in cards:
        project = projects.get(str(card.get("project_id") or ""))
        groups[str(card.get("value_area") or "feature")][
            str(project["name"]) if project else ""
        ].append(card)
    order = sorted(
        groups,
        key=lambda key: (_GROUP_ORDER.index(key) if key in _GROUP_ORDER else 99, key),
    )
    title_bits = [deployment.get("service") or "", deployment.get("version") or ""]
    title = " ".join(bit for bit in title_bits if bit).strip() or _("Deploy")
    # The day in the workspace time zone: a deploy at 23:00 in Sao Paulo is that day, not
    # the next one in UTC.
    moment = parse_iso(deployment.get("deployed_at"))
    when = (moment.astimezone(zone) if zone else moment).date().isoformat() if moment else ""
    lines = [
        "# " + _("Release notes — {title}", title=title),
        "",
        _(
            "{environment} · {date} · {count} cards",
            environment=environment_name or deployment.get("environment_key") or "",
            date=when,
            count=len(cards),
        ),
    ]
    out_groups = []
    for key in order:
        label = _type_label(key, data)
        lines += ["", f"## {label}"]
        projects_out = []
        for project_name in sorted(groups[key], key=lambda name: (name == "", name)):
            items = sorted(groups[key][project_name], key=lambda c: str(c.get("key") or ""))
            if project_name:
                lines += ["", f"### {project_name}"]
            lines.append("")
            entries = []
            for card in items:
                text = (card.get("release_note") or card.get("title") or "").strip()
                extras = []
                service_class = card.get("service_class")
                if service_class and service_class != "standard":
                    extras.append(_(_SERVICE_CLASS_LABEL.get(service_class, service_class)))
                if card.get("client_name"):
                    extras.append(str(card["client_name"]))
                suffix = f" ({', '.join(extras)})" if extras else ""
                lines.append(f"- **{card.get('key')}** {text}{suffix}")
                entries.append(
                    {
                        "key": card.get("key"),
                        "title": card.get("title"),
                        "note": card.get("release_note"),
                        "service_class": service_class,
                        "client": card.get("client_name"),
                    }
                )
            projects_out.append({"project": project_name or None, "cards": entries})
        out_groups.append({"type": key, "label": label, "projects": projects_out})
    if not cards:
        lines += ["", _("No card went in this deploy.")]
    return {"markdown": "\n".join(lines) + "\n", "groups": out_groups}


# ---------------------------------------------------------------------------
# DVO-13: "when does it reach production?"
# ---------------------------------------------------------------------------


def when_in_production(
    throughput: Sequence[float],
    backlog: int,
    delays: Sequence[float],
    *,
    trials: int = 10_000,
    seed: int = 20260816,
    levels: Sequence[int] = (50, 70, 85, 95),
    max_weeks: int = 520,
) -> dict[str, Any]:
    """Days until ``backlog`` items are delivered **and in production**.

    Each trial draws the weekly throughput like the board forecast (same pool and seed),
    and every item finished in week ``w`` adds a publication delay drawn from the board's
    real history (delivery -> production). The answer is when the last of them gets there.
    Without delays (no production history) it is the board forecast in days.
    """
    pool = [float(v) for v in throughput if v is not None and float(v) >= 0]
    if not pool or not any(v > 0 for v in pool):
        raise ValueError("Every throughput sample is zero — no forecast is possible.")
    waits = [max(0.0, float(v)) for v in delays] or [0.0]
    rnd = random.Random(seed)
    draw = rnd.random
    size, wsize = len(pool), len(waits)
    results: list[float] = []
    for _trial in range(max(1, int(trials))):
        done = 0.0
        week = 0
        latest = 0.0
        while done < backlog and week < max_weeks:
            week += 1
            got = pool[int(draw() * size)]
            finished = math.ceil(min(got, backlog - done))
            done += got
            # The week's items publish independently; the slowest of them counts.
            slowest = 0.0
            for _item in range(min(finished, 50)):
                slowest = max(slowest, waits[int(draw() * wsize)])
            latest = max(latest, week * 7 + slowest)
        results.append(latest)
    ordered = sorted(results)
    return {
        "levels": [
            {"confidence": int(level), "days": _r(percentile(ordered, level), 1)}
            for level in levels
        ],
        "publication": {
            **_stats(list(delays)),
            "values": [_r(v) for v in sorted(delays)][:200],
        },
    }
