"""What becomes a card, per project (NGK-136, F4: DVO-14 and DVO-15).

Paulo's decisions of 10/12/2026 (``decisoes-nagare`` §15):

* The setting is **per project** (Administração › DevOps), edited by master and
  administrator: which incidents become failure demand (environments, lowest severity),
  which repositories are the project's, the security severity map, and the board and
  column each card is born in. One project of the product is the **default**: it takes
  what no other project claims.
* Without a row, a project uses the defaults below: incidents of a production
  environment (or of none) of any severity; the security map critical = expedite in 2
  days, high = fixed date in 7, medium = standard in 30, low = standard in 90, with low
  and info only counted (no card).
* The card is born in the **first column** of the board (the Backlog) unless the setting
  picks another; the board defaults to where the project's cards live.
"""

from __future__ import annotations

from collections import Counter
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from .. import on_hold
from ..db import utcnow
from ..models import (
    SEVERITIES,
    Board,
    BoardColumn,
    Card,
    DevopsProjectSettings,
    Environment,
    Project,
    as_dict,
)

__all__ = [
    "DEFAULT_SECURITY_MAP",
    "board_and_column",
    "default_project",
    "effective",
    "make_card",
    "project_for_repository",
    "settings_out",
    "severity_rank",
]

#: Paulo, 10/12/2026: 2 / 7 / 30 / 90 days; low and info only count.
DEFAULT_SECURITY_MAP: dict[str, dict[str, Any]] = {
    "critical": {"service_class": "expedite", "days": 2, "card": True},
    "high": {"service_class": "fixed_date", "days": 7, "card": True},
    "medium": {"service_class": "standard", "days": 30, "card": True},
    "low": {"service_class": "standard", "days": 90, "card": False},
    "info": {"service_class": "standard", "days": None, "card": False},
}
_CLASSES = ("expedite", "standard", "fixed_date", "intangible")


def severity_rank(value: str | None) -> int:
    """0 for critical ... 4 for info (unknown counts as medium)."""
    return SEVERITIES.index(value) if value in SEVERITIES else 2


def clean_map(value: Any) -> dict[str, dict[str, Any]]:
    """A severity map as given, completed by the default for what it leaves out."""
    out: dict[str, dict[str, Any]] = {}
    given = value if isinstance(value, dict) else {}
    for name, default in DEFAULT_SECURITY_MAP.items():
        item = given.get(name) if isinstance(given.get(name), dict) else {}
        klass = item.get("service_class", default["service_class"])
        days = item.get("days", default["days"])
        try:
            days = None if days in (None, "") else max(1, min(3650, int(days)))
        except (TypeError, ValueError):
            days = default["days"]
        out[name] = {
            "service_class": klass if klass in _CLASSES else default["service_class"],
            "days": days,
            "card": bool(item.get("card", default["card"])),
        }
    return out


def effective(row: dict[str, Any] | None, project_id: str) -> dict[str, Any]:
    """The project's setting with the defaults filled in."""
    row = row or {}
    return {
        "project_id": project_id,
        "is_default": bool(row.get("is_default")),
        "failure_enabled": bool(row.get("failure_enabled", True)),
        "failure_board_id": row.get("failure_board_id"),
        "failure_column_id": row.get("failure_column_id"),
        "failure_environments": row.get("failure_environments"),
        "failure_without_environment": bool(row.get("failure_without_environment", True)),
        "failure_min_severity": row.get("failure_min_severity"),
        "security_enabled": bool(row.get("security_enabled", True)),
        "security_board_id": row.get("security_board_id"),
        "security_column_id": row.get("security_column_id"),
        "repositories": [str(r) for r in (row.get("repositories") or [])],
        "security_map": clean_map(row.get("security_map")),
        "configured": bool(row),
        "updated_at": row.get("updated_at"),
    }


def settings_out(row: dict[str, Any] | None, project: dict[str, Any]) -> dict[str, Any]:
    out = effective(row, project["id"])
    out["project_key"] = project.get("key")
    out["project_name"] = project.get("name")
    return out


async def load(s: AsyncSession, project_id: str) -> dict[str, Any]:
    row = await s.get(DevopsProjectSettings, project_id)
    return effective(as_dict(row), project_id)


async def default_project(s: AsyncSession, product: str) -> str | None:
    """The product's default project (the one marked; none marked: none)."""
    found = await s.scalar(
        select(DevopsProjectSettings.project_id)
        .join(Project, Project.id == DevopsProjectSettings.project_id)
        .where(
            DevopsProjectSettings.product_id == product,
            DevopsProjectSettings.is_default.is_(True),
            Project.archived.is_(False),
        )
        .limit(1)
    )
    return str(found) if found else None


async def project_of_cards(s: AsyncSession, card_ids: list[str]) -> str | None:
    """The project most of the cards belong to (ties: the first card's)."""
    if not card_ids:
        return None
    rows = (
        await s.execute(select(Card.id, Card.project_id).where(Card.id.in_(card_ids[:200])))
    ).all()
    by_card = {str(cid): pid for cid, pid in rows if pid}
    counts = Counter(by_card.values())
    if not counts:
        return None
    best = max(counts.values())
    for card_id in card_ids:
        pid = by_card.get(card_id)
        if pid and counts[pid] == best:
            return str(pid)
    return None


def _norm_repo(value: str | None) -> str:
    text = (value or "").strip().lower().rstrip("/")
    for prefix in ("https://", "http://"):
        if text.startswith(prefix):
            text = text[len(prefix) :]
            text = text.split("/", 1)[1] if "/" in text else text
    return text.removesuffix(".git")


async def project_for_repository(
    s: AsyncSession, product: str, repository: str | None
) -> str | None:
    """The project listing the repository (``org/name``, or a URL of it); else the default."""
    wanted = _norm_repo(repository)
    if wanted:
        rows = (
            await s.execute(
                select(DevopsProjectSettings.project_id, DevopsProjectSettings.repositories)
                .join(Project, Project.id == DevopsProjectSettings.project_id)
                .where(
                    DevopsProjectSettings.product_id == product,
                    Project.archived.is_(False),
                )
            )
        ).all()
        for project_id, repositories in rows:
            names = {_norm_repo(r) for r in (repositories or [])}
            if wanted in names or wanted.rsplit("/", 1)[-1] in names:
                return str(project_id)
    return await default_project(s, product)


async def production_keys(s: AsyncSession, product: str) -> set[str]:
    return {
        str(key)
        for key in await s.scalars(
            select(Environment.key).where(
                Environment.product_id == product, Environment.is_production.is_(True)
            )
        )
    }


async def board_and_column(
    s: AsyncSession,
    product: str,
    project_id: str,
    board_id: str | None,
    column_id: str | None,
) -> tuple[dict[str, Any], dict[str, Any]] | None:
    """Where the card is born: the chosen board (else the board most of the project's
    cards are on, else the product's first board) and the chosen column (else the first
    one of the board, the Backlog)."""
    from ..routers.cards import board_columns

    board = as_dict(await s.get(Board, board_id)) if board_id else None
    if board is None or board.get("product_id") != product or board.get("archived"):
        found = await s.scalar(
            select(Card.board_id)
            .join(Board, Board.id == Card.board_id)
            .where(Card.project_id == project_id, Board.archived.is_(False))
            .group_by(Card.board_id)
            .order_by(func.count().desc())
            .limit(1)
        )
        if found is None:
            found = await s.scalar(
                select(Board.id)
                .where(Board.product_id == product, Board.archived.is_(False))
                .order_by(Board.created_at)
                .limit(1)
            )
        board = as_dict(await s.get(Board, found)) if found else None
    if board is None:
        return None
    columns = [c for c in await board_columns(s, board["id"]) if c["kind"] != "envelope"]
    if not columns:
        return None
    column = next((c for c in columns if c["id"] == column_id), None) or columns[0]
    return board, column


async def make_card(
    s: AsyncSession,
    product: str,
    *,
    actor_name: str,
    board: dict[str, Any],
    column: dict[str, Any],
    project_id: str | None,
    title: str,
    description: str,
    service_class: str,
    demand_type: str,
    value_area_choices: tuple[str, ...],
    due_date: str | None = None,
    tags: list[str] | None = None,
    on_top: bool = False,
) -> dict[str, Any] | None:
    """Create the card as the system, on behalf of the integration, by the same path as a
    person (key, history, WIP signal, outbound); an expedite one at the top of its column."""
    from ..card_types import product_types
    from ..errors import ApiError
    from ..routers.cards import board_columns, create_card
    from ..schemas import CardCreate
    from ..tenancy import current_product, set_current_product
    from .rules import system_user

    if await on_hold.project_on_hold(s, project_id, board) is not None:
        # NGK-245 (OH12): on hold, the demand waits at the entrance instead of being lost.
        column = on_hold.entry_columns(await board_columns(s, board["id"]))[-1]
    types = {t["key"] for t in await product_types(s, product) if not t.get("archived")}
    value_area = next((key for key in value_area_choices if key in types), None)
    previous = current_product()
    set_current_product(product)
    try:
        created = await create_card(
            CardCreate(
                board_id=board["id"],
                column_id=column["id"],
                project_id=project_id,
                title=title[:500],
                description=description[:20000],
                service_class=service_class,
                demand_type=demand_type,
                value_area=value_area,
                due_date=due_date,
                tags=list(tags or []),
            ),
            None,  # type: ignore[arg-type]  # no request: no assignee is resolved
            s,
            system_user(product, actor_name),
        )
    except ApiError:
        await s.rollback()
        return None
    finally:
        set_current_product(previous)
    if not on_top:
        return created
    # At the top of its column: the urgent work is seen first.
    top = await s.scalar(
        select(func.min(Card.position)).where(
            Card.column_id == column["id"], Card.id != created["id"]
        )
    )
    row = await s.get(Card, created["id"])
    if row is not None and top is not None:
        row.position = int(top) - 1
        await s.commit()
    return created


def stamp() -> str:
    return utcnow()


async def column_exists(s: AsyncSession, board_id: str | None, column_id: str | None) -> bool:
    if not column_id:
        return True
    row = await s.get(BoardColumn, column_id)
    return row is not None and (board_id is None or row.board_id == board_id)
