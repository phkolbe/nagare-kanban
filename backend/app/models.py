"""SQLAlchemy 2 models — the schema of record (SPEC §2).

Every table keeps the name and the columns the old ``schema.sql`` had, so the API
contract, the MCP server and the movement history read exactly as before. What
changed is underneath:

* ids are UUID v7 (native ``uuid`` on PostgreSQL), ordered by creation, which is
  also the tie-breaker wherever the old code ordered by sqlite's ``rowid``;
* instants are ``timestamptz``; JSON columns are ``jsonb``; booleans are booleans;
* the product that owns the data (``product_id``) is on boards, projects and
  cards, with the human keys unique **per product** (decision NG4). ``nagare`` is
  the product of the standalone use, outside the Pampufa platform.

Python code sees plain values: ``str`` ids, ISO ``Z`` strings, ``bool``, ``list``
and ``dict`` (see :mod:`backend.app.sqltypes`). :func:`as_dict` turns an instance
into the row dict every router has always worked with.
"""

from __future__ import annotations

import json
from typing import Any

from pampufa_sdk.db.base import uuid7
from sqlalchemy import (
    Boolean,
    CheckConstraint,
    Float,
    ForeignKey,
    Index,
    Integer,
    MetaData,
    String,
    Text,
    UniqueConstraint,
    false,
)
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column

from .sqltypes import Day, Id, Instant, Json

__all__ = [
    "PRODUCT_STANDALONE",
    "AiNote",
    "AiSettings",
    "AiUsage",
    "Base",
    "Blocker",
    "Board",
    "BoardColumn",
    "Card",
    "CardEvent",
    "CardLink",
    "CardMovement",
    "CardSleNotice",
    "CardTask",
    "CardType",
    "ColumnGroup",
    "Comment",
    "Deployment",
    "DevopsEvent",
    "DevopsEventCard",
    "DiscardReason",
    "Environment",
    "EventProposal",
    "EventRule",
    "ExternalRef",
    "FeatureFlag",
    "ForecastRecord",
    "ImpactCase",
    "Integration",
    "Notification",
    "OAuthClient",
    "OAuthGrant",
    "OutboundSubscription",
    "Plan",
    "ProductLink",
    "ProductLinkHistory",
    "Project",
    "ProjectForecastHealth",
    "ProjectPhase",
    "ProjectPhaseChange",
    "ReportIssue",
    "ReportLink",
    "ReportSchedule",
    "SimulationRun",
    "StatusIncident",
    "StatusIncidentUpdate",
    "User",
    "WebhookOutbox",
    "WipLimitChange",
    "Workspace",
    "as_dict",
    "json_dumps",
    "json_loads",
    "metadata",
    "new_uuid",
    "to_bool",
    "to_int",
]

#: The product of the standalone Nagare (local login, outside the platform).
PRODUCT_STANDALONE = "nagare"

metadata = MetaData(
    naming_convention={
        "ix": "ix_%(table_name)s_%(column_0_N_name)s",
        "uq": "uq_%(table_name)s_%(column_0_N_name)s",
        "ck": "ck_%(table_name)s_%(constraint_name)s",
        "fk": "fk_%(table_name)s_%(column_0_name)s_%(referred_table_name)s",
        "pk": "pk_%(table_name)s",
    }
)


def new_uuid() -> str:
    """A fresh UUID v7 as dashed text — the id format for every table."""
    return str(uuid7())


class Base(DeclarativeBase):
    metadata = metadata


def _id() -> Mapped[str]:
    return mapped_column(Id, primary_key=True, default=new_uuid)


def _fk(target: str, ondelete: str, nullable: bool = True) -> Mapped[Any]:
    return mapped_column(Id, ForeignKey(target, ondelete=ondelete), nullable=nullable)


def _product() -> Mapped[str]:
    return mapped_column(
        String(40),
        nullable=False,
        default=PRODUCT_STANDALONE,
        server_default=PRODUCT_STANDALONE,
    )


# ---------------------------------------------------------------------------
# Identity
# ---------------------------------------------------------------------------


class User(Base):
    __tablename__ = "users"
    __table_args__ = (
        CheckConstraint(
            "role IN ('master','administrator','editor','viewer','simulator','system')",
            name="role",
        ),
        Index("idx_users_role", "role"),
        Index("idx_users_active", "is_active"),
    )

    id: Mapped[str] = _id()
    email: Mapped[str] = mapped_column(String(320), nullable=False, unique=True)
    name: Mapped[str] = mapped_column(String(200), nullable=False)
    password_hash: Mapped[str | None] = mapped_column(String(200))
    role: Mapped[str] = mapped_column(String(20), nullable=False)
    is_active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    created_at: Mapped[str] = mapped_column(Instant, nullable=False)
    last_login_at: Mapped[str | None] = mapped_column(Instant)
    #: The Pampufa ``sub`` this user signs in with (NG5). A local user with the same
    #: e-mail is linked on the first Pampufa sign-in (NG decision of 16/10/2026).
    external_subject: Mapped[str | None] = mapped_column(String(80), unique=True)
    #: The language the person chose (``pt-BR`` or ``en``). Empty: the default of the
    #: way in — Portuguese through the Pampufa, English on the local login (N2).
    locale: Mapped[str | None] = mapped_column(String(10))
    #: screen preferences of the person (18/10/2026): ``{"board_toolbar": "bar" | "panel"}``
    preferences: Mapped[dict[str, Any] | None] = mapped_column(Json)
    #: NGK-137 (DVO-16, ng_0018): reads the audit trail, on top of the role (Paulo,
    #: 11/12/2026). Master and administrators read it always and are the ones who set it.
    is_auditor: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False, server_default=false()
    )


# ---------------------------------------------------------------------------
# Boards, groups, columns
# ---------------------------------------------------------------------------


class Board(Base):
    __tablename__ = "boards"
    __table_args__ = (
        UniqueConstraint("product_id", "slug"),
        CheckConstraint("kind IN ('operational','simulator')", name="kind"),
        CheckConstraint("wip_min IS NULL OR wip_min >= 0", name="wip_min"),
        CheckConstraint("wip_max IS NULL OR wip_max >= 0", name="wip_max"),
        CheckConstraint("sle_days IS NULL OR sle_days > 0", name="sle_days"),
        CheckConstraint(
            "sle_percentile IS NULL OR (sle_percentile > 0 AND sle_percentile <= 100)",
            name="sle_percentile",
        ),
        Index("idx_boards_kind", "kind", "archived"),
        Index("idx_boards_source", "source_board_id"),
        Index("idx_boards_product", "product_id", "archived"),
    )

    id: Mapped[str] = _id()
    product_id: Mapped[str] = _product()
    name: Mapped[str] = mapped_column(String(200), nullable=False)
    slug: Mapped[str] = mapped_column(String(120), nullable=False)
    description: Mapped[str | None] = mapped_column(Text)
    kind: Mapped[str] = mapped_column(String(20), nullable=False, default="operational")
    source_board_id: Mapped[str | None] = _fk("boards.id", "SET NULL")
    count_envelope_in_metrics: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    confirm_moves: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    wip_min: Mapped[int | None] = mapped_column(Integer)
    wip_max: Mapped[int | None] = mapped_column(Integer)
    sle_days: Mapped[int | None] = mapped_column(Integer)
    sle_percentile: Mapped[int | None] = mapped_column(Integer)
    created_at: Mapped[str] = mapped_column(Instant, nullable=False)
    archived: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    #: A product board whose project was swapped out (NG14): history and metrics stay
    #: readable, nothing on it can change any more.
    read_only: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False, server_default=false()
    )
    #: DV6 (NGK-132, ng_0012): a backward move is allowed as a recorded rework (a reason and a
    #: category) by whoever can move; off, only a master/administrator ``force`` goes back.
    allow_rework: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False, server_default=false()
    )
    #: NGK-133 (ng_0013): the column a card must reach (or pass) to count as accepted in the
    #: readiness query (plano DevOps §4.6); empty means the delivery column. No foreign key:
    #: columns already point at boards, and a cycle would trouble the table ordering.
    ready_column_id: Mapped[str | None] = mapped_column(Id)
    #: NGK-134 (ng_0014, DVO-06, DV23): hours a wait may last before it becomes a blocker —
    #: a red pipeline, a PR without review, a pending approval. Empty switches that one off.
    wait_pipeline_hours: Mapped[int | None] = mapped_column(Integer, default=4, server_default="4")
    wait_review_hours: Mapped[int | None] = mapped_column(Integer, default=24, server_default="24")
    wait_approval_hours: Mapped[int | None] = mapped_column(
        Integer, default=24, server_default="24"
    )
    #: NGK-159 (ng_0024, PE5): the board shows and checks its columns' exit criteria. Born
    #: off; the administrator switches it on per board (the flag ``explicit_policies``,
    #: Team, says whether the plan offers it at all).
    explicit_policies: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False, server_default=false()
    )


class ColumnGroup(Base):
    __tablename__ = "column_groups"
    __table_args__ = (
        CheckConstraint("wip_min IS NULL OR wip_min >= 0", name="wip_min"),
        CheckConstraint("wip_max IS NULL OR wip_max >= 0", name="wip_max"),
        Index("idx_groups_board", "board_id", "position"),
    )

    id: Mapped[str] = _id()
    board_id: Mapped[str] = _fk("boards.id", "CASCADE", nullable=False)
    name: Mapped[str] = mapped_column(String(200), nullable=False)
    position: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    wip_min: Mapped[int | None] = mapped_column(Integer)
    wip_max: Mapped[int | None] = mapped_column(Integer)
    color: Mapped[str | None] = mapped_column(String(40))


class BoardColumn(Base):
    __tablename__ = "columns"
    __table_args__ = (
        CheckConstraint("segment IN ('upstream','downstream')", name="segment"),
        CheckConstraint("kind IN ('envelope','queue','activity','done')", name="kind"),
        CheckConstraint("wip_min IS NULL OR wip_min >= 0", name="wip_min"),
        CheckConstraint("wip_max IS NULL OR wip_max >= 0", name="wip_max"),
        Index("idx_columns_board", "board_id", "position"),
        Index("idx_columns_group", "group_id"),
        Index("idx_columns_segment", "board_id", "segment", "position"),
    )

    id: Mapped[str] = _id()
    board_id: Mapped[str] = _fk("boards.id", "CASCADE", nullable=False)
    group_id: Mapped[str | None] = _fk("column_groups.id", "SET NULL")
    name: Mapped[str] = mapped_column(String(200), nullable=False)
    position: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    segment: Mapped[str] = mapped_column(String(20), nullable=False)
    kind: Mapped[str] = mapped_column(String(20), nullable=False)
    wip_min: Mapped[int | None] = mapped_column(Integer)
    wip_max: Mapped[int | None] = mapped_column(Integer)
    is_commitment_point: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    is_delivery_point: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    color: Mapped[str | None] = mapped_column(String(40))
    description: Mapped[str | None] = mapped_column(Text)
    #: NGK-159 (ng_0024, PE1): up to 5 short sentences of what must be done for a card to
    #: leave the column. Empty: no policy, and moving out of it asks nothing more.
    exit_criteria: Mapped[list[Any] | None] = mapped_column(Json)
    #: NGK-149 (ng_0028, PF13): "here the card waits for a person": its cards enter the
    #: portfolio's waiting list. Read and written only by the portfolio's routes.
    waits_for_person: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False, server_default=false()
    )


# ---------------------------------------------------------------------------
# Projects
# ---------------------------------------------------------------------------


class Project(Base):
    __tablename__ = "projects"
    __table_args__ = (
        UniqueConstraint("product_id", "key"),
        CheckConstraint(
            "status IN ('discovery','active','on_hold','done','cancelled')", name="status"
        ),
        Index("idx_projects_status", "status", "archived"),
        Index("idx_projects_product", "product_id", "archived"),
    )

    id: Mapped[str] = _id()
    product_id: Mapped[str] = _product()
    name: Mapped[str] = mapped_column(String(200), nullable=False)
    key: Mapped[str] = mapped_column(String(20), nullable=False)
    color: Mapped[str | None] = mapped_column(String(40))
    description: Mapped[str | None] = mapped_column(Text)
    status: Mapped[str] = mapped_column(String(20), nullable=False, default="active")
    owner_id: Mapped[str | None] = _fk("users.id", "SET NULL")
    started_at: Mapped[str | None] = mapped_column(Day)
    target_date: Mapped[str | None] = mapped_column(Day)
    created_at: Mapped[str] = mapped_column(Instant, nullable=False)
    archived: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    #: GJ-1 (06/11/2026): the project registered elsewhere (the SR GJ's Projeto) and linked
    #: here. ``external_source`` names the service (``sradv``), ``external_id`` its id,
    #: ``external_url`` where a person opens it; name, key, status, client and dates are
    #: kept by that service (a person here can still change the colour and description).
    client_name: Mapped[str | None] = mapped_column(String(200))
    external_source: Mapped[str | None] = mapped_column(String(40))
    external_id: Mapped[str | None] = mapped_column(String(64))
    external_url: Mapped[str | None] = mapped_column(String(300))
    #: NGK-245 (ng_0027, OH6): when the project went on hold and, if the person said it, why.
    #: Empty outside ``on_hold``, and the date also for who was on hold before ng_0027.
    on_hold_since: Mapped[str | None] = mapped_column(Instant)
    on_hold_reason: Mapped[str | None] = mapped_column(String(300))
    #: NGK-149 (ng_0028): the project's phase in the portfolio (no foreign key: phases are
    #: archived, never deleted), since when (empty: nobody informed it), and its first
    #: commitment and first delivery, which nothing erases. Empty until somebody places it.
    phase_id: Mapped[str | None] = mapped_column(Id)
    phase_since: Mapped[str | None] = mapped_column(Instant)
    phase_committed_at: Mapped[str | None] = mapped_column(Instant)
    phase_delivered_at: Mapped[str | None] = mapped_column(Instant)


class ProjectPhase(Base):
    """A phase of the portfolio (NGK-149, PF5): the project itself walks through them.

    ``status`` is what the phase gives the project (PF8): ``discovery``, ``active`` or
    ``closed`` (``done`` or ``cancelled``, as the person chooses). An empty ``name`` is the
    built-in label of ``key``, translated on reading. A removed phase is archived, so the
    history keeps its name.
    """

    __tablename__ = "project_phases"
    __table_args__ = (
        UniqueConstraint("product_id", "key"),
        CheckConstraint("status IN ('discovery','active','closed')", name="status"),
        CheckConstraint("limit_max IS NULL OR limit_max > 0", name="limit_max"),
        Index("idx_project_phases_product", "product_id", "position"),
    )

    id: Mapped[str] = _id()
    product_id: Mapped[str] = mapped_column(String(40), nullable=False)
    key: Mapped[str] = mapped_column(String(40), nullable=False)
    name: Mapped[str | None] = mapped_column(String(80))
    status: Mapped[str] = mapped_column(String(20), nullable=False)
    position: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    limit_max: Mapped[int | None] = mapped_column(Integer)
    is_commitment: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False, server_default=false()
    )
    is_delivery: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False, server_default=false()
    )
    archived: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False, server_default=false()
    )
    created_at: Mapped[str] = mapped_column(Instant, nullable=False)


class ProjectPhaseChange(Base):
    """One line of a project's history in the portfolio (NGK-149): when, who and why.

    ``at`` is when it happened and ``recorded_at`` when it was written: they differ only when
    a person informed the real date of a phase (``informed``, PF11).
    """

    __tablename__ = "project_phase_changes"
    __table_args__ = (
        CheckConstraint(
            "kind IN ('created','positioned','moved','outcome','hold','resumed')", name="kind"
        ),
        Index("idx_phase_changes_project", "project_id", "at"),
    )

    id: Mapped[str] = _id()
    product_id: Mapped[str] = mapped_column(String(40), nullable=False)
    project_id: Mapped[str] = _fk("projects.id", "CASCADE", nullable=False)
    kind: Mapped[str] = mapped_column(String(12), nullable=False)
    from_phase_id: Mapped[str | None] = mapped_column(Id)
    to_phase_id: Mapped[str | None] = mapped_column(Id)
    #: The project's status after the change.
    status: Mapped[str | None] = mapped_column(String(20))
    at: Mapped[str] = mapped_column(Instant, nullable=False)
    recorded_at: Mapped[str] = mapped_column(Instant, nullable=False)
    actor_id: Mapped[str | None] = _fk("users.id", "SET NULL")
    reason: Mapped[str | None] = mapped_column(String(500))
    informed: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False, server_default=false()
    )
    is_backward: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False, server_default=false()
    )
    over_limit: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False, server_default=false()
    )


class ProjectForecastHealth(Base):
    """The project's forecast health (ng_0025, NGK-151, SP1–SP5 of 19/12/2026).

    One row per project, written by the night's round (and at once when the target date
    changes): the chance that every open card is done by the target date, its band and the
    85% date. ``samples``, ``open_count`` and ``start_date`` are the Monte Carlo's inputs,
    so the screen redraws the very same run (same seed) in the reader's language. No row
    means "on, never computed": the switch is born on (SP5); off clears the numbers, so
    switching it back on counts as a new entry.
    """

    __tablename__ = "project_forecast_health"
    __table_args__ = (
        CheckConstraint("band IS NULL OR band IN ('green','yellow','red','no_data')", name="band"),
        Index("idx_forecast_health_product", "product_id"),
    )

    project_id: Mapped[str] = mapped_column(
        Id, ForeignKey("projects.id", ondelete="CASCADE"), primary_key=True
    )
    product_id: Mapped[str] = _product()
    enabled: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    band: Mapped[str | None] = mapped_column(String(10))
    #: 0–100, one decimal; null while there is no throughput to sample.
    chance: Mapped[float | None] = mapped_column(Float)
    p85_date: Mapped[str | None] = mapped_column(Day)
    #: The target date the chance was computed for.
    target_date: Mapped[str | None] = mapped_column(Day)
    open_count: Mapped[int | None] = mapped_column(Integer)
    #: Delivered per week on the project's boards, the last 12 weeks, oldest first.
    samples: Mapped[list[Any] | None] = mapped_column(Json)
    #: The product's local day of the run (the Monte Carlo starts on it).
    start_date: Mapped[str | None] = mapped_column(Day)
    computed_at: Mapped[str | None] = mapped_column(Instant)
    #: When the bell last told that the project turned red (SP3: once per entry).
    red_notified_at: Mapped[str | None] = mapped_column(Instant)
    updated_by: Mapped[str | None] = _fk("users.id", "SET NULL")
    updated_at: Mapped[str] = mapped_column(Instant, nullable=False)


# ---------------------------------------------------------------------------
# Cards
# ---------------------------------------------------------------------------


class Card(Base):
    __tablename__ = "cards"
    __table_args__ = (
        UniqueConstraint("product_id", "key"),
        CheckConstraint(
            "service_class IN ('expedite','standard','fixed_date','intangible')",
            name="service_class",
        ),
        CheckConstraint("size IS NULL OR size IN ('xs','s','m','l','xl')", name="size"),
        # ``value_area`` is the card type, a key of the product's list (``card_types``,
        # PPLAT-312): no fixed check since ng_0007.
        CheckConstraint("demand_type IN ('value','failure','maintenance')", name="demand_type"),
        CheckConstraint("envelope_state IN ('sealed','opened')", name="envelope_state"),
        Index("idx_cards_board_column", "board_id", "column_id"),
        Index("idx_cards_project", "project_id"),
        Index("idx_cards_board_archived", "board_id", "archived"),
        Index("idx_cards_delivered", "board_id", "delivered_at"),
        Index("idx_cards_committed", "board_id", "committed_at"),
        Index("idx_cards_assignee", "assignee_id"),
        Index("idx_cards_service_class", "board_id", "service_class"),
        Index("idx_cards_envelope", "board_id", "envelope_state"),
        Index("idx_cards_case", "product_id", "case_id"),
        Index("idx_cards_exit", "board_id", "exit_kind", "exited_at"),
        Index("idx_cards_previous", "previous_card_id"),
    )

    id: Mapped[str] = _id()
    product_id: Mapped[str] = _product()
    board_id: Mapped[str] = _fk("boards.id", "CASCADE", nullable=False)
    column_id: Mapped[str] = _fk("columns.id", "CASCADE", nullable=False)
    project_id: Mapped[str | None] = _fk("projects.id", "SET NULL")
    key: Mapped[str] = mapped_column(String(40), nullable=False)
    title: Mapped[str] = mapped_column(String(500), nullable=False)
    description: Mapped[str | None] = mapped_column(Text)
    service_class: Mapped[str] = mapped_column(String(20), nullable=False, default="standard")
    assignee_id: Mapped[str | None] = _fk("users.id", "SET NULL")
    requester: Mapped[str | None] = mapped_column(String(200))
    size: Mapped[str | None] = mapped_column(String(4))
    value_area: Mapped[str] = mapped_column(String(20), nullable=False, default="feature")
    demand_type: Mapped[str] = mapped_column(String(20), nullable=False, default="value")
    due_date: Mapped[str | None] = mapped_column(Day)
    position: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    envelope_state: Mapped[str] = mapped_column(String(10), nullable=False, default="opened")
    is_blocked: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    tags: Mapped[list[Any]] = mapped_column(Json, nullable=False, default=list)
    custom_fields: Mapped[dict[str, Any]] = mapped_column(Json, nullable=False, default=dict)
    created_at: Mapped[str] = mapped_column(Instant, nullable=False)
    opened_at: Mapped[str | None] = mapped_column(Instant)
    committed_at: Mapped[str | None] = mapped_column(Instant)
    delivered_at: Mapped[str | None] = mapped_column(Instant)
    archived: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    created_by: Mapped[str | None] = _fk("users.id", "SET NULL")
    #: PPLAT-310 (12/11/2026): the SR Adv case the card is about. ``case_id`` is the case's
    #: id in the ``sr-adv`` service, ``case_url`` its page; label and client are copied
    #: from the case when it is chosen (the client comes from the case).
    case_id: Mapped[str | None] = mapped_column(String(64))
    case_label: Mapped[str | None] = mapped_column(String(200))
    case_url: Mapped[str | None] = mapped_column(String(300))
    client_id: Mapped[str | None] = mapped_column(String(64))
    client_name: Mapped[str | None] = mapped_column(String(200))
    #: DV4 (NGK-132, ng_0012): the card entered its column over a WIP limit (column, group or
    #: whole flow); the screens show the mark while that limit is still exceeded. Cleared by the
    #: card's next move.
    over_wip: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False, server_default=false()
    )
    #: NGK-135 (DVO-12, ng_0015): the line the release notes show for the card; without it
    #: the notes use the title.
    release_note: Mapped[str | None] = mapped_column(Text)
    #: NGK-150 (ng_0023, UP1): the cost of delay, on the scale (``cod_value`` ×
    #: ``cod_urgency``) or in money per week (``cod_weekly``), as the product chose.
    cod_value: Mapped[str | None] = mapped_column(String(12))
    cod_urgency: Mapped[str | None] = mapped_column(String(12))
    cod_weekly: Mapped[float | None] = mapped_column(Float)
    #: NGK-150 (UP5): the card left the board with a reason: ``discarded`` before the
    #: commitment point, ``aborted`` after it. Restoring the card clears the four.
    exit_kind: Mapped[str | None] = mapped_column(String(10))
    exit_reason: Mapped[str | None] = mapped_column(String(20))
    exit_note: Mapped[str | None] = mapped_column(String(500))
    exited_at: Mapped[str | None] = mapped_column(Instant)
    #: PPLAT-568 (ng_0026): who took it off the board, and the cancelled card this one
    #: continues (a card never goes back: opening again creates another).
    exited_by: Mapped[str | None] = mapped_column(Id)
    previous_card_id: Mapped[str | None] = mapped_column(Id)


class CardType(Base):
    """A product's card types (PPLAT-312, 12/11/2026), the keys ``cards.value_area`` takes.

    A product without rows uses the software list (``VALUE_AREAS``, labelled by the
    screens). ``name`` empty means "the screens' label for the key". A type in use is
    archived, never deleted: its cards keep it, new cards cannot pick it.
    """

    __tablename__ = "card_types"
    __table_args__ = (
        UniqueConstraint("product_id", "key"),
        Index("idx_card_types_product", "product_id", "position"),
    )

    id: Mapped[str] = _id()
    product_id: Mapped[str] = mapped_column(String(40), nullable=False)
    key: Mapped[str] = mapped_column(String(20), nullable=False)
    name: Mapped[str | None] = mapped_column(String(80))
    position: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    archived: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False, server_default=false()
    )
    created_at: Mapped[str] = mapped_column(Instant, nullable=False)


class DiscardReason(Base):
    """A product's reasons to discard or abort a card (NGK-150, UP4), keys of ``exit_reason``.

    A product without rows uses :data:`~backend.app.upstream.DEFAULT_REASONS`; the first
    edit copies them into rows. A reason in use is archived, never deleted.
    """

    __tablename__ = "discard_reasons"
    __table_args__ = (
        UniqueConstraint("product_id", "key"),
        Index("idx_discard_reasons_product", "product_id", "position"),
    )

    id: Mapped[str] = _id()
    product_id: Mapped[str] = mapped_column(String(40), nullable=False)
    key: Mapped[str] = mapped_column(String(20), nullable=False)
    name: Mapped[str | None] = mapped_column(String(80))
    position: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    archived: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False, server_default=false()
    )
    created_at: Mapped[str] = mapped_column(Instant, nullable=False)


# ---------------------------------------------------------------------------
# Movement history — the metrics backbone (SPEC §2.7)
# ---------------------------------------------------------------------------


class CardMovement(Base):
    __tablename__ = "card_movements"
    __table_args__ = (
        CheckConstraint(
            "from_segment IS NULL OR from_segment IN ('upstream','downstream')",
            name="from_segment",
        ),
        CheckConstraint("to_segment IN ('upstream','downstream')", name="to_segment"),
        CheckConstraint("source IN ('ui','api','mcp','seed','simulation')", name="source"),
        Index("idx_movements_card", "card_id", "moved_at"),
        Index("idx_movements_board_time", "board_id", "moved_at"),
        Index("idx_movements_to_column", "to_column_id", "moved_at"),
        Index("idx_movements_from_column", "from_column_id"),
    )

    id: Mapped[str] = _id()
    card_id: Mapped[str] = _fk("cards.id", "CASCADE", nullable=False)
    board_id: Mapped[str] = _fk("boards.id", "CASCADE", nullable=False)
    from_column_id: Mapped[str | None] = _fk("columns.id", "SET NULL")
    to_column_id: Mapped[str] = _fk("columns.id", "CASCADE", nullable=False)
    from_segment: Mapped[str | None] = mapped_column(String(20))
    to_segment: Mapped[str] = mapped_column(String(20), nullable=False)
    moved_at: Mapped[str] = mapped_column(Instant, nullable=False)
    moved_by: Mapped[str | None] = _fk("users.id", "SET NULL")
    seconds_in_from_column: Mapped[int | None] = mapped_column(Integer)
    note: Mapped[str | None] = mapped_column(Text)
    is_backward: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    source: Mapped[str] = mapped_column(String(20), nullable=False, default="ui")
    #: passed over a full WIP limit (expedite); read by the Reports' REP-13 (ng_0008, 24/11/2026)
    wip_override: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False, server_default=false()
    )
    #: DV4 (NGK-132, ng_0012): the limits this move passed, ``[{scope, name, count, max}]``
    #: (``count`` after the move); empty or null when it passed none.
    wip_breaches: Mapped[list[Any] | None] = mapped_column(Json)
    #: DV6 (NGK-132, ng_0012): a backward move made as a rework on a board that allows it:
    #: the category (``REWORK_CATEGORIES``) and the person's text. Null on every other move.
    rework_category: Mapped[str | None] = mapped_column(String(30))
    rework_reason: Mapped[str | None] = mapped_column(Text)
    #: NGK-133 (ng_0013): the DevOps event that moved the card (an automatic rule) or whose
    #: proposal a person accepted; the history says "moved by event ...". No foreign key
    #: (SQLite adds the column in place); the event row may be gone, the text stays.
    event_id: Mapped[str | None] = mapped_column(Id)
    #: NGK-159 (ng_0024, PE3): the exit criteria of the column it left that were not marked
    #: when it moved (a policy exception, read by REP-13). Null when the column had no
    #: policy, everything was marked or the move was automatic.
    policy_unmet: Mapped[list[Any] | None] = mapped_column(Json)


class WipLimitChange(Base):
    """One change of a WIP limit, at board, group or column scope (ng_0008, 24/11/2026).

    Since ng_0012 (NGK-132) also the board's ``allow_rework`` switch (values 0/1).

    The Reports' REP-13 (policy exceptions) lists them; only changes after the migration exist.
    """

    __tablename__ = "wip_limit_changes"
    __table_args__ = (
        CheckConstraint("scope IN ('board','group','column')", name="scope"),
        CheckConstraint("field IN ('wip_min','wip_max','allow_rework')", name="field"),
        Index("idx_wip_changes_board_time", "board_id", "changed_at"),
    )

    id: Mapped[str] = _id()
    product_id: Mapped[str] = _product()
    board_id: Mapped[str] = _fk("boards.id", "CASCADE", nullable=False)
    scope: Mapped[str] = mapped_column(String(10), nullable=False)
    target_id: Mapped[str] = mapped_column(Id, nullable=False)
    target_name: Mapped[str] = mapped_column(String(200), nullable=False)
    field: Mapped[str] = mapped_column(String(20), nullable=False)
    old_value: Mapped[int | None] = mapped_column(Integer)
    new_value: Mapped[int | None] = mapped_column(Integer)
    changed_by: Mapped[str | None] = _fk("users.id", "SET NULL")
    changed_at: Mapped[str] = mapped_column(Instant, nullable=False)


class Notification(Base):
    """A notice in the standalone Nagare's bell (ng_0008, 24/11/2026): general, one row per
    person; the first kind (a scheduled report was issued) arrives with the Reports' wave 3."""

    __tablename__ = "notifications"
    __table_args__ = (Index("idx_notifications_user", "user_id", "created_at"),)

    id: Mapped[str] = _id()
    product_id: Mapped[str] = _product()
    user_id: Mapped[str] = _fk("users.id", "CASCADE", nullable=False)
    kind: Mapped[str] = mapped_column(String(40), nullable=False)
    title: Mapped[str] = mapped_column(String(300), nullable=False)
    body: Mapped[str | None] = mapped_column(Text)
    link: Mapped[str | None] = mapped_column(String(300))
    created_at: Mapped[str] = mapped_column(Instant, nullable=False)
    read_at: Mapped[str | None] = mapped_column(Instant)


class CardSleNotice(Base):
    """A card already noticed for passing its board's SLE (ng_0010, NGK-126, 29/11/2026).

    One row per card, so the bell warns once (R26). The migration writes a row, with no
    notice, for every card already past the SLE when the warning went live (R30).
    """

    __tablename__ = "card_sle_notices"

    card_id: Mapped[str] = mapped_column(
        Id, ForeignKey("cards.id", ondelete="CASCADE"), primary_key=True
    )
    notified_at: Mapped[str] = mapped_column(Instant, nullable=False)


class ReportIssue(Base):
    """An issued report (ng_0009, 25/11/2026): the whole Document, frozen.

    Reopening it shows exactly what was issued, even after the board changed: the row keeps
    the Document (not the query), the parameters, the period, who issued it, when, the
    Document's format version and the language its texts were written in.
    """

    __tablename__ = "report_issues"
    __table_args__ = (
        CheckConstraint("period_kind IN ('week','month','custom')", name="period_kind"),
        Index("idx_report_issues_product_time", "product_id", "issued_at"),
    )

    id: Mapped[str] = _id()
    product_id: Mapped[str] = _product()
    template: Mapped[str] = mapped_column(String(40), nullable=False)
    code: Mapped[str] = mapped_column(String(10), nullable=False)
    title: Mapped[str] = mapped_column(String(200), nullable=False)
    subtitle: Mapped[str | None] = mapped_column(String(300))
    params: Mapped[dict[str, Any]] = mapped_column(Json, nullable=False, default=dict)
    period_kind: Mapped[str] = mapped_column(String(10), nullable=False)
    period_from: Mapped[str] = mapped_column(Day, nullable=False)
    period_to: Mapped[str] = mapped_column(Day, nullable=False)
    format_version: Mapped[int] = mapped_column(Integer, nullable=False)
    locale: Mapped[str] = mapped_column(String(10), nullable=False, default="en")
    document: Mapped[dict[str, Any]] = mapped_column(Json, nullable=False)
    issued_by: Mapped[str | None] = _fk("users.id", "SET NULL")
    issued_at: Mapped[str] = mapped_column(Instant, nullable=False)
    #: ng_0011 (NGK-121): the schedule that issued it (``None``: issued by hand). No foreign
    #: key, so deleting a schedule keeps its reports.
    schedule_id: Mapped[str | None] = mapped_column(Id)


class ImpactCase(Base):
    """A case study published from an impact report (ng_0020, NGK-202, EC7, EC13 to EC15).

    The administrator writes a draft (the boards with the label each one shows, the period,
    the change date, the text and the quote) and publishes it: publishing freezes the
    numbers in ``report``, already without board names (the labels replace them), and
    nothing in it names a card or a person. Texts may change afterwards, numbers never;
    withdrawing takes it off the public page. The ``slug`` is the public address, unique
    across products (the public page lists every product's cases).
    """

    __tablename__ = "impact_cases"
    __table_args__ = (
        CheckConstraint("status IN ('draft','published','withdrawn')", name="status"),
        Index("idx_impact_cases_product", "product_id", "status"),
        Index("idx_impact_cases_slug", "slug", unique=True),
    )

    id: Mapped[str] = _id()
    product_id: Mapped[str] = _product()
    slug: Mapped[str] = mapped_column(String(80), nullable=False)
    status: Mapped[str] = mapped_column(String(10), nullable=False, default="draft")
    title: Mapped[str] = mapped_column(String(200), nullable=False)
    customer_name: Mapped[str | None] = mapped_column(String(120))
    summary: Mapped[str | None] = mapped_column(String(500))
    body: Mapped[str | None] = mapped_column(Text)
    quote: Mapped[str | None] = mapped_column(Text)
    quote_author: Mapped[str | None] = mapped_column(String(200))
    #: ``[{"board_id", "label"}]``: the boards and the name each one shows in public.
    boards: Mapped[list[dict[str, Any]]] = mapped_column(Json, nullable=False, default=list)
    #: ``{"from", "to", "change_date", "bulk_threshold"}`` as the administrator gave them.
    params: Mapped[dict[str, Any]] = mapped_column(Json, nullable=False, default=dict)
    #: The frozen, anonymised impact report (``None`` until published).
    report: Mapped[dict[str, Any] | None] = mapped_column(Json)
    format_version: Mapped[int | None] = mapped_column(Integer)
    locale: Mapped[str] = mapped_column(String(10), nullable=False, default="pt-BR")
    created_by: Mapped[str | None] = _fk("users.id", "SET NULL")
    created_at: Mapped[str] = mapped_column(Instant, nullable=False)
    updated_at: Mapped[str] = mapped_column(Instant, nullable=False)
    published_by: Mapped[str | None] = _fk("users.id", "SET NULL")
    published_at: Mapped[str | None] = mapped_column(Instant)
    withdrawn_at: Mapped[str | None] = mapped_column(Instant)


class ReportSchedule(Base):
    """A report issued by itself (ng_0011, NGK-121, 29/11/2026; R25, R32, R33).

    Weekly (``weekday`` 0 = Monday) or monthly (``day`` 1-28), at ``hour`` in the product's
    time zone. Each run issues the previous closed period (the week Monday-Sunday or the
    month) and tells the owner in the bell; a run missed while the Nagare was down is issued
    once when it comes back, only the most recent one.
    """

    __tablename__ = "report_schedules"
    __table_args__ = (
        CheckConstraint("cadence IN ('weekly','monthly')", name="cadence"),
        CheckConstraint("weekday IS NULL OR (weekday >= 0 AND weekday <= 6)", name="weekday"),
        CheckConstraint("day IS NULL OR (day >= 1 AND day <= 28)", name="day"),
        CheckConstraint("hour >= 0 AND hour <= 23", name="hour"),
        Index("idx_report_schedules_due", "active", "next_run_at"),
        Index("idx_report_schedules_owner", "product_id", "owner_id"),
    )

    id: Mapped[str] = _id()
    product_id: Mapped[str] = _product()
    template: Mapped[str] = mapped_column(String(40), nullable=False)
    #: the scope of the report: ``board_id``, ``project_id``, ``project_ids``
    params: Mapped[dict[str, Any]] = mapped_column(Json, nullable=False, default=dict)
    cadence: Mapped[str] = mapped_column(String(10), nullable=False)
    weekday: Mapped[int | None] = mapped_column(Integer)
    day: Mapped[int | None] = mapped_column(Integer)
    hour: Mapped[int] = mapped_column(Integer, nullable=False, default=8)
    owner_id: Mapped[str] = _fk("users.id", "CASCADE", nullable=False)
    active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    next_run_at: Mapped[str] = mapped_column(Instant, nullable=False)
    last_run_at: Mapped[str | None] = mapped_column(Instant)
    last_issue_id: Mapped[str | None] = mapped_column(Id)
    last_error: Mapped[str | None] = mapped_column(String(300))
    created_at: Mapped[str] = mapped_column(Instant, nullable=False)


class ReportLink(Base):
    """A client link to an issued report (ng_0009, 25/11/2026; decisions R5, R18, R19).

    Only the SHA-256 of the token is kept: the token itself is shown once, when the link is
    created. Always tied to projects (REP-02's one, REP-03's chosen ones), valid until
    ``expires_at`` unless revoked, with a count of accesses and the last one.
    """

    __tablename__ = "report_links"
    __table_args__ = (
        UniqueConstraint("token_hash"),
        Index("idx_report_links_issue", "issue_id"),
    )

    id: Mapped[str] = _id()
    product_id: Mapped[str] = _product()
    issue_id: Mapped[str] = _fk("report_issues.id", "CASCADE", nullable=False)
    token_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    project_ids: Mapped[list[Any]] = mapped_column(Json, nullable=False, default=list)
    expires_at: Mapped[str] = mapped_column(Instant, nullable=False)
    created_by: Mapped[str | None] = _fk("users.id", "SET NULL")
    created_at: Mapped[str] = mapped_column(Instant, nullable=False)
    revoked_at: Mapped[str | None] = mapped_column(Instant)
    revoked_by: Mapped[str | None] = _fk("users.id", "SET NULL")
    access_count: Mapped[int] = mapped_column(
        Integer, nullable=False, default=0, server_default="0"
    )
    last_access_at: Mapped[str | None] = mapped_column(Instant)


class ForecastRecord(Base):
    """A Monte Carlo forecast someone registered (ng_0009, 25/11/2026; decision R15).

    The REP-09 report (forecast against actual) checks it later against the real deliveries:
    the question (``when``: how long for N items; ``how_many``: how many by a date), its
    parameters, the percentiles given and, for ``when``, the date of each percentile.
    """

    __tablename__ = "forecast_records"
    __table_args__ = (
        CheckConstraint("question IN ('when','how_many')", name="question"),
        Index("idx_forecast_records_board_time", "board_id", "created_at"),
    )

    id: Mapped[str] = _id()
    product_id: Mapped[str] = _product()
    board_id: Mapped[str] = _fk("boards.id", "CASCADE", nullable=False)
    project_id: Mapped[str | None] = _fk("projects.id", "SET NULL")
    question: Mapped[str] = mapped_column(String(10), nullable=False)
    params: Mapped[dict[str, Any]] = mapped_column(Json, nullable=False, default=dict)
    percentiles: Mapped[dict[str, Any]] = mapped_column(Json, nullable=False, default=dict)
    dates: Mapped[dict[str, Any]] = mapped_column(Json, nullable=False, default=dict)
    start_date: Mapped[str] = mapped_column(Day, nullable=False)
    target_date: Mapped[str | None] = mapped_column(Day)
    low_confidence: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False, server_default=false()
    )
    created_by: Mapped[str | None] = _fk("users.id", "SET NULL")
    created_at: Mapped[str] = mapped_column(Instant, nullable=False)


# ---------------------------------------------------------------------------
# Audit trail
# ---------------------------------------------------------------------------


class CardEvent(Base):
    __tablename__ = "card_events"
    __table_args__ = (
        CheckConstraint(
            "event_type IN ('created','moved','updated','blocked','unblocked',"
            "'opened_envelope','archived','commented','task_added','task_completed')",
            name="event_type",
        ),
        Index("idx_events_card", "card_id", "created_at"),
        Index("idx_events_board_time", "board_id", "created_at"),
        Index("idx_events_type", "event_type"),
    )

    id: Mapped[str] = _id()
    card_id: Mapped[str] = _fk("cards.id", "CASCADE", nullable=False)
    board_id: Mapped[str] = _fk("boards.id", "CASCADE", nullable=False)
    actor_id: Mapped[str | None] = _fk("users.id", "SET NULL")
    event_type: Mapped[str] = mapped_column(String(20), nullable=False)
    field: Mapped[str | None] = mapped_column(String(80))
    old_value: Mapped[str | None] = mapped_column(Text)
    new_value: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[str] = mapped_column(Instant, nullable=False)


# ---------------------------------------------------------------------------
# Card detail: tasks, blockers, comments
# ---------------------------------------------------------------------------


class CardTask(Base):
    __tablename__ = "card_tasks"
    __table_args__ = (Index("idx_tasks_card", "card_id", "position"),)

    id: Mapped[str] = _id()
    card_id: Mapped[str] = _fk("cards.id", "CASCADE", nullable=False)
    title: Mapped[str] = mapped_column(String(500), nullable=False)
    is_done: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    assignee_id: Mapped[str | None] = _fk("users.id", "SET NULL")
    position: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    created_at: Mapped[str] = mapped_column(Instant, nullable=False)
    completed_at: Mapped[str | None] = mapped_column(Instant)


class Blocker(Base):
    __tablename__ = "blockers"
    __table_args__ = (
        Index("idx_blockers_card", "card_id", "started_at"),
        Index("idx_blockers_open", "ended_at"),
    )

    id: Mapped[str] = _id()
    card_id: Mapped[str] = _fk("cards.id", "CASCADE", nullable=False)
    reason: Mapped[str] = mapped_column(Text, nullable=False)
    category: Mapped[str | None] = mapped_column(String(80))
    started_at: Mapped[str] = mapped_column(Instant, nullable=False)
    ended_at: Mapped[str | None] = mapped_column(Instant)
    created_by: Mapped[str | None] = _fk("users.id", "SET NULL")
    #: NGK-134 (ng_0014): ``devops`` when a wait turned into this blocker by itself (DVO-06,
    #: DVO-08); empty when a person blocked the card.
    origin: Mapped[str | None] = mapped_column(String(20))


class Comment(Base):
    __tablename__ = "comments"
    __table_args__ = (Index("idx_comments_card", "card_id", "created_at"),)

    id: Mapped[str] = _id()
    card_id: Mapped[str] = _fk("cards.id", "CASCADE", nullable=False)
    author_id: Mapped[str | None] = _fk("users.id", "SET NULL")
    body: Mapped[str] = mapped_column(Text, nullable=False)
    created_at: Mapped[str] = mapped_column(Instant, nullable=False)


# ---------------------------------------------------------------------------
# Commercial surface: flags, plans, workspace
# ---------------------------------------------------------------------------


class FeatureFlag(Base):
    __tablename__ = "feature_flags"
    __table_args__ = (
        CheckConstraint("min_plan IN ('free','team','business','enterprise')", name="min_plan"),
        Index("idx_flags_category", "category"),
    )

    key: Mapped[str] = mapped_column(String(60), primary_key=True)
    name: Mapped[str] = mapped_column(String(200), nullable=False)
    description: Mapped[str | None] = mapped_column(Text)
    is_enabled: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    min_plan: Mapped[str] = mapped_column(String(20), nullable=False, default="free")
    category: Mapped[str] = mapped_column(String(40), nullable=False, default="general")


class Plan(Base):
    __tablename__ = "plans"
    __table_args__ = (Index("idx_plans_tier", "tier_order"),)

    id: Mapped[str] = _id()
    name: Mapped[str] = mapped_column(String(100), nullable=False)
    slug: Mapped[str] = mapped_column(String(40), nullable=False, unique=True)
    price_month: Mapped[float] = mapped_column(Float, nullable=False, default=0)
    price_year: Mapped[float] = mapped_column(Float, nullable=False, default=0)
    currency: Mapped[str] = mapped_column(String(3), nullable=False, default="USD")
    tier_order: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    description: Mapped[str | None] = mapped_column(Text)
    flags: Mapped[list[Any]] = mapped_column(Json, nullable=False, default=list)
    is_active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)


class Workspace(Base):
    __tablename__ = "workspace"
    __table_args__ = (CheckConstraint("id = 'workspace'", name="singleton"),)

    id: Mapped[str] = mapped_column(String(20), primary_key=True, default="workspace")
    name: Mapped[str] = mapped_column(String(200), nullable=False)
    active_plan_id: Mapped[str | None] = _fk("plans.id", "SET NULL")
    timezone: Mapped[str] = mapped_column(String(60), nullable=False, default="UTC")
    #: DV5 (NGK-132, ng_0012): ``signal`` (a move over a WIP limit passes and is signalled) or
    #: ``block`` (refused with 409 ``wip_limit_exceeded``, the expedite passing a full column).
    wip_policy: Mapped[str] = mapped_column(
        String(10), nullable=False, default="signal", server_default="signal"
    )
    updated_at: Mapped[str] = mapped_column(Instant, nullable=False)


class ProductSettings(Base):
    """What a product sets for itself (D46, 06/11/2026): time zone, plan and flag switches.

    Anything left empty falls back to the workspace row, which stays the default (and the
    standalone Nagare's own settings). Flag overrides only switch ``is_enabled``; the plan
    gate (``min_plan``) is global.
    """

    __tablename__ = "product_settings"

    product_id: Mapped[str] = mapped_column(String(40), primary_key=True)
    active_plan_id: Mapped[str | None] = _fk("plans.id", "SET NULL")
    timezone: Mapped[str | None] = mapped_column(String(60))
    #: ``{flag key: bool}``: this product's switch for the flag.
    flags: Mapped[dict[str, Any]] = mapped_column(Json, nullable=False, default=dict)
    #: GJ-1: projects are registered elsewhere; "Novo projeto" opens this URL instead.
    projects_new_url: Mapped[str | None] = mapped_column(String(300))
    #: DV5 (NGK-132): this product's WIP policy; empty means the workspace's.
    wip_policy: Mapped[str | None] = mapped_column(String(10))
    #: NGK-137 (ng_0017, F5): what the DevOps intelligence sets for this product, today the
    #: patterns that mark an author as an AI agent or a bot (``{"agents": {...}}``, DVO-17).
    #: Empty means the Nagare's defaults. The standalone Nagare keeps its own in row ``nagare``.
    devops_settings: Mapped[dict[str, Any] | None] = mapped_column(Json)
    #: NGK-188 (ng_0022): the Admin's "MCP remoto" switch, born off (IA16).
    mcp_remote: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    #: NGK-150 (ng_0023, UP1/UP2): ``scale`` or ``money`` (empty: scale), and the days per
    #: size used while a board has too few delivered cards of that size.
    cod_mode: Mapped[str | None] = mapped_column(String(10))
    size_days: Mapped[dict[str, Any] | None] = mapped_column(Json)
    #: NGK-149 (ng_0028, PF6): what a phase over its limit does: ``signal`` (empty) passes
    #: with a reason, ``block`` refuses.
    portfolio_limit_policy: Mapped[str | None] = mapped_column(String(10))
    #: NGK-251 (ng_0029): the suite's tools switched off in Admin › Integrações (row ``nagare``).
    suite_off: Mapped[list[Any] | None] = mapped_column(Json)
    updated_at: Mapped[str] = mapped_column(Instant, nullable=False)


class TimeEntry(Base):
    """Hours worked on a card (GJ-4, 06/11/2026): who, when, how long and what.

    The card's project travels with it (``project_id`` copied at entry time): moving the
    card to another project later does not move hours already billed.
    """

    __tablename__ = "time_entries"
    __table_args__ = (
        Index("idx_time_card", "card_id"),
        Index("idx_time_project_day", "project_id", "worked_on"),
        Index("idx_time_product_day", "product_id", "worked_on"),
        CheckConstraint("minutes > 0 AND minutes <= 1440", name="minutes"),
    )

    id: Mapped[str] = _id()
    product_id: Mapped[str] = _product()
    card_id: Mapped[str] = _fk("cards.id", "CASCADE", nullable=False)
    project_id: Mapped[str | None] = _fk("projects.id", "SET NULL")
    user_id: Mapped[str | None] = _fk("users.id", "SET NULL")
    user_name: Mapped[str] = mapped_column(String(200), nullable=False)
    worked_on: Mapped[str] = mapped_column(Day, nullable=False)
    minutes: Mapped[int] = mapped_column(Integer, nullable=False)
    description: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[str] = mapped_column(Instant, nullable=False)


# ---------------------------------------------------------------------------
# Simulator
# ---------------------------------------------------------------------------


class SimulationRun(Base):
    __tablename__ = "simulation_runs"
    __table_args__ = (
        CheckConstraint(
            "kind IN ('monte_carlo_when','monte_carlo_how_many','wip_experiment',"
            "'class_of_service_mix','replay')",
            name="kind",
        ),
        Index("idx_runs_board", "board_id", "created_at"),
        Index("idx_runs_kind", "kind"),
    )

    id: Mapped[str] = _id()
    board_id: Mapped[str] = _fk("boards.id", "CASCADE", nullable=False)
    name: Mapped[str] = mapped_column(String(200), nullable=False)
    kind: Mapped[str] = mapped_column(String(40), nullable=False)
    params: Mapped[dict[str, Any]] = mapped_column(Json, nullable=False, default=dict)
    results: Mapped[dict[str, Any]] = mapped_column(Json, nullable=False, default=dict)
    created_at: Mapped[str] = mapped_column(Instant, nullable=False)
    created_by: Mapped[str | None] = _fk("users.id", "SET NULL")


# ---------------------------------------------------------------------------
# Pampufa integration (NG8-NG14)
# ---------------------------------------------------------------------------


class ProductLink(Base):
    """The project — and its board — that receives a product's providências (NG14)."""

    __tablename__ = "product_links"

    product_id: Mapped[str] = mapped_column(String(40), primary_key=True)
    project_id: Mapped[str] = _fk("projects.id", "RESTRICT", nullable=False)
    board_id: Mapped[str] = _fk("boards.id", "RESTRICT", nullable=False)
    linked_at: Mapped[str] = mapped_column(Instant, nullable=False)
    linked_by: Mapped[str | None] = _fk("users.id", "SET NULL")


class ProductLinkHistory(Base):
    """Every association and swap, append-only."""

    __tablename__ = "product_link_history"
    __table_args__ = (
        CheckConstraint("action IN ('linked','unlinked')", name="action"),
        Index("idx_link_history_product", "product_id", "at"),
    )

    id: Mapped[str] = _id()
    product_id: Mapped[str] = mapped_column(String(40), nullable=False)
    project_id: Mapped[str] = _fk("projects.id", "RESTRICT", nullable=False)
    board_id: Mapped[str] = _fk("boards.id", "RESTRICT", nullable=False)
    action: Mapped[str] = mapped_column(String(10), nullable=False)
    reason: Mapped[str | None] = mapped_column(Text)
    moved_cards: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    at: Mapped[str] = mapped_column(Instant, nullable=False)
    by: Mapped[str | None] = _fk("users.id", "SET NULL")


class ExternalRef(Base):
    """A card that stands for something in another system — a Pampufa providência.

    ``external_id`` is unique per source, which makes card creation idempotent; on a
    project swap the reference moves to the card recreated on the new board.
    """

    __tablename__ = "external_refs"
    __table_args__ = (
        UniqueConstraint("source", "external_id"),
        CheckConstraint(
            "state IN ('open','resolved_at_origin','delivered','discarded')", name="state"
        ),
        Index("idx_external_refs_card", "card_id"),
    )

    id: Mapped[str] = _id()
    card_id: Mapped[str] = _fk("cards.id", "CASCADE", nullable=False)
    product_id: Mapped[str] = mapped_column(String(40), nullable=False)
    source: Mapped[str] = mapped_column(String(20), nullable=False, default="pampufa")
    external_id: Mapped[str] = mapped_column(String(80), nullable=False)
    service: Mapped[str | None] = mapped_column(String(40))
    kind: Mapped[str | None] = mapped_column(String(80))
    url: Mapped[str | None] = mapped_column(Text)
    state: Mapped[str] = mapped_column(String(20), nullable=False, default="open")
    created_at: Mapped[str] = mapped_column(Instant, nullable=False)
    resolved_at_origin: Mapped[str | None] = mapped_column(Instant)
    closed_at: Mapped[str | None] = mapped_column(Instant)


class WebhookOutbox(Base):
    """Notifications to the Pampufa, written with the change and sent until confirmed."""

    __tablename__ = "webhook_outbox"
    __table_args__ = (Index("idx_webhook_pending", "delivered_at", "next_attempt_at"),)

    id: Mapped[str] = _id()
    event: Mapped[str] = mapped_column(String(60), nullable=False)
    product_id: Mapped[str] = mapped_column(String(40), nullable=False)
    payload: Mapped[dict[str, Any]] = mapped_column(Json, nullable=False, default=dict)
    created_at: Mapped[str] = mapped_column(Instant, nullable=False)
    attempts: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    next_attempt_at: Mapped[str] = mapped_column(Instant, nullable=False)
    delivered_at: Mapped[str | None] = mapped_column(Instant)
    last_error: Mapped[str | None] = mapped_column(Text)
    #: NGK-133 (ng_0013): the subscription this row goes to. The Pampufa bridge is the
    #: product's ``pampufa`` subscription (same body, same retries); empty means the Pampufa,
    #: as every row written before the migration.
    subscription_id: Mapped[str | None] = mapped_column(Id)


# ---------------------------------------------------------------------------
# DevOps integration, F1 (NGK-133, plano-integracao-devops §4)
# ---------------------------------------------------------------------------

INTEGRATION_SOURCES = (
    "github",
    "gitlab",
    "azure_devops",
    "bitbucket",
    "generic",
    "cli",
    # F2 (NGK-134): the independent CI/CD tools.
    "jenkins",
    "argocd",
    "flux",
    "tekton",
    "spinnaker",
    # F3 (NGK-135, DVO-11): the feature flag tools.
    "launchdarkly",
    "unleash",
    "openfeature",
    # F4 (NGK-136): incidents (DVO-14) and security findings (DVO-15).
    "pagerduty",
    "opsgenie",
    "sentry",
    "alertmanager",
    "dependabot",
    "snyk",
    "trivy",
    "codeql",
)
LINK_KINDS = (
    "branch",
    "pr",
    "commit",
    "pipeline",
    "deployment",
    "incident",
    "vulnerability",
    "feature_flag",
    "dependency",
)
RULE_TRIGGERS = (
    "branch_created",
    "change_opened",
    "change_merged",
    "pipeline_succeeded",
    "pipeline_failed",
    "deployment_succeeded",
    "deployment_failed",
    # F3 (NGK-135, DVO-11): a flag released to the customers (100% or a targeted audience)
    "feature_released",
)
SUBSCRIPTION_FORMATS = ("cloudevents", "slack", "teams", "google_chat", "pampufa")


def _in(column: str, values: tuple[str, ...]) -> str:
    return f"{column} IN ({','.join(repr(v) for v in values)})"


class Integration(Base):
    """A tool that sends events to one product, with its own token and HMAC secret (§4.3).

    The token (``ngi_...``) is shown once and kept only as a SHA-256 digest; the secret
    signs the tool's native webhooks and has to be kept as given to check them. The Nagare
    never keeps a credential **of the tool** (DV8): what it holds was made here.
    """

    __tablename__ = "integrations"
    __table_args__ = (
        UniqueConstraint("product_id", "name"),
        CheckConstraint(_in("source", INTEGRATION_SOURCES), name="source"),
        Index("idx_integrations_token", "token_hash"),
    )

    id: Mapped[str] = _id()
    product_id: Mapped[str] = _product()
    name: Mapped[str] = mapped_column(String(200), nullable=False)
    source: Mapped[str] = mapped_column(String(20), nullable=False)
    token_prefix: Mapped[str] = mapped_column(String(20), nullable=False)
    token_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    secret: Mapped[str] = mapped_column(String(200), nullable=False)
    scopes: Mapped[list[Any]] = mapped_column(Json, nullable=False, default=list)
    #: the tool's environment names to the product's keys (``{"production": "prod"}``)
    env_map: Mapped[dict[str, Any]] = mapped_column(Json, nullable=False, default=dict)
    is_active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    created_at: Mapped[str] = mapped_column(Instant, nullable=False)
    created_by: Mapped[str | None] = _fk("users.id", "SET NULL")
    last_event_at: Mapped[str | None] = mapped_column(Instant)
    revoked_at: Mapped[str | None] = mapped_column(Instant)


class Environment(Base):
    """Where a product's software runs, in pipeline order, with the production mark."""

    __tablename__ = "environments"
    __table_args__ = (UniqueConstraint("product_id", "key"),)

    id: Mapped[str] = _id()
    product_id: Mapped[str] = _product()
    key: Mapped[str] = mapped_column(String(40), nullable=False)
    name: Mapped[str] = mapped_column(String(100), nullable=False)
    position: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    is_production: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    url: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[str] = mapped_column(Instant, nullable=False)


class DevopsEvent(Base):
    """One event received, once per ``source`` + ``id`` (at least once, idempotent, §3).

    ``summary`` keeps for good what the Nagare uses; ``raw`` is the payload as it came and
    is cleared after ``NAGARE_DEVOPS_RETENCAO_DIAS`` (90, decision of 06/12/2026).
    """

    __tablename__ = "devops_events"
    __table_args__ = (
        UniqueConstraint("product_id", "source", "event_id"),
        CheckConstraint("result IN ('accepted','unlinked')", name="result"),
        Index("idx_devops_events_time", "product_id", "time"),
        Index("idx_devops_events_received", "received_at"),
        Index("idx_devops_events_link", "product_id", "link_key"),
    )

    id: Mapped[str] = _id()
    product_id: Mapped[str] = _product()
    integration_id: Mapped[str | None] = _fk("integrations.id", "SET NULL")
    source: Mapped[str] = mapped_column(String(500), nullable=False)
    event_id: Mapped[str] = mapped_column(String(300), nullable=False)
    type: Mapped[str] = mapped_column(String(200), nullable=False)
    kind: Mapped[str] = mapped_column(String(30), nullable=False)
    subject: Mapped[str | None] = mapped_column(String(500))
    time: Mapped[str] = mapped_column(Instant, nullable=False)
    received_at: Mapped[str] = mapped_column(Instant, nullable=False)
    result: Mapped[str] = mapped_column(String(20), nullable=False)
    card_keys: Mapped[list[Any]] = mapped_column(Json, nullable=False, default=list)
    summary: Mapped[dict[str, Any]] = mapped_column(Json, nullable=False, default=dict)
    raw: Mapped[dict[str, Any] | None] = mapped_column(Json)
    #: NGK-134 (ng_0014): ``<link kind>|<external id>`` of what the event is about (the PR,
    #: the branch, the deploy...), so a work item found later without a card can take its
    #: events along when someone links it (DVO-07).
    link_key: Mapped[str | None] = mapped_column(String(340))


class DevopsEventCard(Base):
    """Which cards an event names (or inherits, a deploy): the card's Delivery timeline."""

    __tablename__ = "devops_event_cards"
    __table_args__ = (Index("idx_devops_event_cards_card", "card_id"),)

    event_id: Mapped[str] = mapped_column(
        Id, ForeignKey("devops_events.id", ondelete="CASCADE"), primary_key=True
    )
    card_id: Mapped[str] = mapped_column(
        Id, ForeignKey("cards.id", ondelete="CASCADE"), primary_key=True
    )


class CardLink(Base):
    """What of the delivery chain a card is tied to: branch, PR, commit, pipeline, deploy."""

    __tablename__ = "card_links"
    __table_args__ = (
        UniqueConstraint("card_id", "kind", "external_id"),
        CheckConstraint(_in("kind", LINK_KINDS), name="kind"),
        Index("idx_card_links_card", "card_id"),
    )

    id: Mapped[str] = _id()
    product_id: Mapped[str] = _product()
    card_id: Mapped[str] = _fk("cards.id", "CASCADE", nullable=False)
    kind: Mapped[str] = mapped_column(String(20), nullable=False)
    external_id: Mapped[str] = mapped_column(String(300), nullable=False)
    title: Mapped[str | None] = mapped_column(Text)
    url: Mapped[str | None] = mapped_column(Text)
    state: Mapped[str | None] = mapped_column(String(30))
    environment: Mapped[str | None] = mapped_column(String(40))
    first_seen_at: Mapped[str] = mapped_column(Instant, nullable=False)
    last_event_at: Mapped[str] = mapped_column(Instant, nullable=False)
    last_event_id: Mapped[str | None] = _fk("devops_events.id", "SET NULL")


class Deployment(Base):
    """A deploy to an environment, with the cards it carried (DORA comes in F3)."""

    __tablename__ = "deployments"
    __table_args__ = (
        CheckConstraint("result IN ('success','failure','rolledback')", name="result"),
        Index("idx_deployments_env_time", "product_id", "environment_key", "deployed_at"),
    )

    id: Mapped[str] = _id()
    product_id: Mapped[str] = _product()
    environment_id: Mapped[str | None] = _fk("environments.id", "SET NULL")
    environment_key: Mapped[str] = mapped_column(String(40), nullable=False)
    service: Mapped[str | None] = mapped_column(String(200))
    version: Mapped[str | None] = mapped_column(String(200))
    commit: Mapped[str | None] = mapped_column(String(100))
    result: Mapped[str] = mapped_column(String(20), nullable=False, default="success")
    deployed_at: Mapped[str] = mapped_column(Instant, nullable=False)
    actor: Mapped[str | None] = mapped_column(String(200))
    url: Mapped[str | None] = mapped_column(Text)
    card_ids: Mapped[list[Any]] = mapped_column(Json, nullable=False, default=list)
    event_id: Mapped[str | None] = _fk("devops_events.id", "SET NULL")


class EventRule(Base):
    """When [event] -> [column], proposing (the default) or moving by itself (DV3)."""

    __tablename__ = "event_rules"
    __table_args__ = (
        CheckConstraint(_in("trigger", RULE_TRIGGERS), name="trigger"),
        CheckConstraint("mode IN ('propose','auto')", name="mode"),
        Index("idx_event_rules_board", "board_id", "position"),
    )

    id: Mapped[str] = _id()
    product_id: Mapped[str] = _product()
    board_id: Mapped[str] = _fk("boards.id", "CASCADE", nullable=False)
    position: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    trigger: Mapped[str] = mapped_column(String(30), nullable=False)
    environment_key: Mapped[str | None] = mapped_column(String(40))
    branch: Mapped[str | None] = mapped_column(String(200))
    column_id: Mapped[str] = _fk("columns.id", "CASCADE", nullable=False)
    mode: Mapped[str] = mapped_column(String(10), nullable=False, default="propose")
    is_active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    created_at: Mapped[str] = mapped_column(Instant, nullable=False)
    created_by: Mapped[str | None] = _fk("users.id", "SET NULL")


class EventProposal(Base):
    """Ready to pull -> column: the person moves with one click (DV3).

    ``rework`` is a move back, only ever proposed; ``wait_slot`` is an automatic move held
    by a full column under ``wip_policy = block``, made by the server when a slot opens.
    """

    __tablename__ = "event_proposals"
    __table_args__ = (
        CheckConstraint("kind IN ('forward','rework','wait_slot')", name="kind"),
        CheckConstraint("state IN ('open','accepted','dismissed','obsolete')", name="state"),
        Index("idx_event_proposals_card", "card_id", "state"),
        Index("idx_event_proposals_column", "to_column_id", "state"),
    )

    id: Mapped[str] = _id()
    product_id: Mapped[str] = _product()
    card_id: Mapped[str] = _fk("cards.id", "CASCADE", nullable=False)
    rule_id: Mapped[str | None] = _fk("event_rules.id", "SET NULL")
    event_id: Mapped[str | None] = _fk("devops_events.id", "SET NULL")
    to_column_id: Mapped[str] = _fk("columns.id", "CASCADE", nullable=False)
    kind: Mapped[str] = mapped_column(String(10), nullable=False, default="forward")
    state: Mapped[str] = mapped_column(String(10), nullable=False, default="open")
    reason: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[str] = mapped_column(Instant, nullable=False)
    resolved_at: Mapped[str | None] = mapped_column(Instant)
    resolved_by: Mapped[str | None] = _fk("users.id", "SET NULL")


class OutboundSubscription(Base):
    """Who hears the Nagare's own events (§4.7): a URL, a format and filters.

    ``format = pampufa`` is the Pampufa bridge (``system``): delivered with the Nagare's
    service token to the platform, as the outbox always did.
    """

    __tablename__ = "outbound_subscriptions"
    __table_args__ = (
        CheckConstraint(_in("format", SUBSCRIPTION_FORMATS), name="format"),
        Index("idx_subscriptions_product", "product_id", "is_active"),
    )

    id: Mapped[str] = _id()
    product_id: Mapped[str] = _product()
    name: Mapped[str] = mapped_column(String(200), nullable=False)
    url: Mapped[str | None] = mapped_column(Text)
    format: Mapped[str] = mapped_column(String(20), nullable=False, default="cloudevents")
    secret: Mapped[str | None] = mapped_column(String(200))
    event_types: Mapped[list[Any]] = mapped_column(Json, nullable=False, default=list)
    filters: Mapped[dict[str, Any]] = mapped_column(Json, nullable=False, default=dict)
    is_active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    system: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    created_at: Mapped[str] = mapped_column(Instant, nullable=False)
    created_by: Mapped[str | None] = _fk("users.id", "SET NULL")
    last_delivery_at: Mapped[str | None] = mapped_column(Instant)
    last_error: Mapped[str | None] = mapped_column(Text)


# ---------------------------------------------------------------------------
# DevOps integration, F2 (NGK-134, plano-integracao-devops §6, DVO-04 to DVO-08)
# ---------------------------------------------------------------------------

WAIT_KINDS = ("pipeline", "review", "approval", "dependency")
WORK_ITEM_KINDS = ("pr", "branch", "deployment")
DEPENDENCY_KINDS = ("card", "pr", "deployment")


class CardDependency(Base):
    """A card depends on something another team or repository delivers (DVO-08).

    ``card``: another card of the product (another board), done when it is delivered;
    ``pr``: a PR of a repository (``repository`` + ``number``), done when it is merged;
    ``deployment``: a service deployed to an environment (``environment`` + ``service``,
    optionally a ``version``), done with the first good deploy after it was declared. The
    event (or a person) resolves it, and its ``dependency`` blocker lets go by itself.
    """

    __tablename__ = "card_dependencies"
    __table_args__ = (
        CheckConstraint(_in("kind", DEPENDENCY_KINDS), name="kind"),
        CheckConstraint("state IN ('open','resolved')", name="state"),
        Index("idx_card_dependencies_card", "card_id", "state"),
        Index("idx_card_dependencies_target", "target_card_id", "state"),
        Index("idx_card_dependencies_open", "product_id", "kind", "state"),
    )

    id: Mapped[str] = _id()
    product_id: Mapped[str] = _product()
    card_id: Mapped[str] = _fk("cards.id", "CASCADE", nullable=False)
    kind: Mapped[str] = mapped_column(String(20), nullable=False)
    target_card_id: Mapped[str | None] = _fk("cards.id", "SET NULL")
    repository: Mapped[str | None] = mapped_column(String(300))
    number: Mapped[str | None] = mapped_column(String(50))
    environment: Mapped[str | None] = mapped_column(String(40))
    service: Mapped[str | None] = mapped_column(String(200))
    version: Mapped[str | None] = mapped_column(String(200))
    label: Mapped[str] = mapped_column(String(500), nullable=False)
    url: Mapped[str | None] = mapped_column(Text)
    state: Mapped[str] = mapped_column(String(10), nullable=False, default="open")
    created_at: Mapped[str] = mapped_column(Instant, nullable=False)
    created_by: Mapped[str | None] = _fk("users.id", "SET NULL")
    resolved_at: Mapped[str | None] = mapped_column(Instant)
    resolved_by: Mapped[str | None] = _fk("users.id", "SET NULL")
    resolved_event_id: Mapped[str | None] = _fk("devops_events.id", "SET NULL")


class DevopsWait(Base):
    """Invisible waiting made visible (DVO-06, DVO-08): a red pipeline, a PR without review,
    a pending approval, an open dependency.

    The event that starts it opens the row; the one that resolves it closes it. When it
    lasts longer than the board's limit (or, for a dependency, once the card is committed)
    it becomes the card's blocker, one at a time (Paulo, 07/12/2026): ``blocker_id`` is
    that blocker, which starts when the wait started. ``released`` = a person unblocked it
    by hand, and it does not block again.
    """

    __tablename__ = "devops_waits"
    __table_args__ = (
        CheckConstraint(_in("kind", WAIT_KINDS), name="kind"),
        CheckConstraint("state IN ('open','resolved','released')", name="state"),
        Index("idx_devops_waits_card", "card_id", "state"),
        Index("idx_devops_waits_open", "state", "started_at"),
    )

    id: Mapped[str] = _id()
    product_id: Mapped[str] = _product()
    card_id: Mapped[str] = _fk("cards.id", "CASCADE", nullable=False)
    kind: Mapped[str] = mapped_column(String(20), nullable=False)
    #: what is waited on: ``pipeline@branch``, the PR, the approval, the dependency id
    subject: Mapped[str] = mapped_column(String(340), nullable=False)
    title: Mapped[str | None] = mapped_column(Text)
    url: Mapped[str | None] = mapped_column(Text)
    state: Mapped[str] = mapped_column(String(10), nullable=False, default="open")
    started_at: Mapped[str] = mapped_column(Instant, nullable=False)
    resolved_at: Mapped[str | None] = mapped_column(Instant)
    blocker_id: Mapped[str | None] = _fk("blockers.id", "SET NULL")
    event_id: Mapped[str | None] = _fk("devops_events.id", "SET NULL")
    resolved_event_id: Mapped[str | None] = _fk("devops_events.id", "SET NULL")
    dependency_id: Mapped[str | None] = _fk("card_dependencies.id", "CASCADE")


class WorkItem(Base):
    """A PR, branch or deploy the tools told about, with or without a card (DVO-07).

    ``card_id`` is set once any of its events named a card (or a person linked it);
    without it the item is in the product's **No card** box until someone creates a card,
    links one or ignores it (``resolution``).
    """

    __tablename__ = "devops_work_items"
    __table_args__ = (
        UniqueConstraint("product_id", "link_key"),
        CheckConstraint(_in("kind", WORK_ITEM_KINDS), name="kind"),
        CheckConstraint(
            "resolution IS NULL OR resolution IN ('linked','carded','ignored')",
            name="resolution",
        ),
        Index("idx_work_items_box", "product_id", "card_id", "resolution", "last_event_at"),
    )

    id: Mapped[str] = _id()
    product_id: Mapped[str] = _product()
    link_key: Mapped[str] = mapped_column(String(340), nullable=False)
    kind: Mapped[str] = mapped_column(String(20), nullable=False)
    external_id: Mapped[str] = mapped_column(String(300), nullable=False)
    title: Mapped[str | None] = mapped_column(Text)
    url: Mapped[str | None] = mapped_column(Text)
    repository: Mapped[str | None] = mapped_column(String(300))
    state: Mapped[str | None] = mapped_column(String(30))
    environment: Mapped[str | None] = mapped_column(String(40))
    actor: Mapped[str | None] = mapped_column(String(200))
    first_seen_at: Mapped[str] = mapped_column(Instant, nullable=False)
    last_event_at: Mapped[str] = mapped_column(Instant, nullable=False)
    events: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    card_id: Mapped[str | None] = _fk("cards.id", "SET NULL")
    resolution: Mapped[str | None] = mapped_column(String(10))
    resolved_at: Mapped[str | None] = mapped_column(Instant)
    resolved_by: Mapped[str | None] = _fk("users.id", "SET NULL")


# ---------------------------------------------------------------------------
# DevOps F4 (NGK-136): failure demand (DVO-14) and security demand (DVO-15)
# ---------------------------------------------------------------------------

#: The canonical severity scale, worst first; every tool's own scale maps onto it.
SEVERITIES = ("critical", "high", "medium", "low", "info")
CHANGE_STATES = ("recent", "confirmed", "dismissed")
FINDING_STATES = ("open", "fixed", "dismissed")


class DevopsProjectSettings(Base):
    """Per project, what becomes a card (Paulo, 10/12/2026): incidents (which environments,
    from which severity, into which board and column) and security findings (which
    repositories are the project's, the severity map, the board and column).

    One project of the product is the default (``is_default``): it takes the incidents
    whose deploy carried no card and the findings of a repository no project lists.
    """

    __tablename__ = "devops_project_settings"
    __table_args__ = (
        CheckConstraint(
            "failure_min_severity IS NULL OR failure_min_severity IN "
            "('critical','high','medium','low','info')",
            name="failure_min_severity",
        ),
        Index("idx_devops_project_settings_product", "product_id"),
    )

    project_id: Mapped[str] = mapped_column(
        Id, ForeignKey("projects.id", ondelete="CASCADE"), primary_key=True
    )
    product_id: Mapped[str] = _product()
    is_default: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    failure_enabled: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    failure_board_id: Mapped[str | None] = _fk("boards.id", "SET NULL")
    failure_column_id: Mapped[str | None] = _fk("columns.id", "SET NULL")
    #: environment keys whose incidents become cards; ``None`` = the production ones
    failure_environments: Mapped[list[Any] | None] = mapped_column(Json)
    #: an incident that names no environment becomes a card too
    failure_without_environment: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    #: the lowest severity that becomes a card (``None`` = every one)
    failure_min_severity: Mapped[str | None] = mapped_column(String(10))
    security_enabled: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    security_board_id: Mapped[str | None] = _fk("boards.id", "SET NULL")
    security_column_id: Mapped[str | None] = _fk("columns.id", "SET NULL")
    #: the repositories (``org/name``) whose findings are this project's
    repositories: Mapped[list[Any]] = mapped_column(Json, nullable=False, default=list)
    #: per severity ``{"service_class", "days", "card"}``; ``None`` = the default map
    security_map: Mapped[dict[str, Any] | None] = mapped_column(Json)
    updated_at: Mapped[str] = mapped_column(Instant, nullable=False)
    updated_by: Mapped[str | None] = _fk("users.id", "SET NULL")


class Incident(Base):
    """An incident a tool told about (``incident.detected`` ... ``.resolved``), once per
    ``source`` + subject. ``deployment_id`` is the deploy active in that environment and
    service when it was detected; ``card_id`` the failure demand card it became."""

    __tablename__ = "incidents"
    __table_args__ = (
        UniqueConstraint("product_id", "source", "external_id"),
        CheckConstraint("state IN ('open','resolved')", name="state"),
        CheckConstraint(_in("severity", SEVERITIES), name="severity"),
        Index("idx_incidents_time", "product_id", "detected_at"),
        Index("idx_incidents_deployment", "deployment_id"),
        Index("idx_incidents_card", "card_id"),
    )

    id: Mapped[str] = _id()
    product_id: Mapped[str] = _product()
    source: Mapped[str] = mapped_column(String(500), nullable=False)
    external_id: Mapped[str] = mapped_column(String(300), nullable=False)
    title: Mapped[str | None] = mapped_column(Text)
    url: Mapped[str | None] = mapped_column(Text)
    severity: Mapped[str] = mapped_column(String(10), nullable=False, default="high")
    environment_key: Mapped[str | None] = mapped_column(String(40))
    service: Mapped[str | None] = mapped_column(String(200))
    state: Mapped[str] = mapped_column(String(10), nullable=False, default="open")
    detected_at: Mapped[str] = mapped_column(Instant, nullable=False)
    resolved_at: Mapped[str | None] = mapped_column(Instant)
    deployment_id: Mapped[str | None] = _fk("deployments.id", "SET NULL")
    project_id: Mapped[str | None] = _fk("projects.id", "SET NULL")
    card_id: Mapped[str | None] = _fk("cards.id", "SET NULL")
    #: why no card was made (``environment``, ``severity``, ``disabled``, ``no_project``)
    skipped: Mapped[str | None] = mapped_column(String(20))
    event_id: Mapped[str | None] = _fk("devops_events.id", "SET NULL")
    created_at: Mapped[str] = mapped_column(Instant, nullable=False)


class IncidentChange(Base):
    """A card the active deploy carried: a **recent change** of the incident, until a
    person confirms it as the cause or dismisses it (Paulo, 10/12/2026: no analysis is
    made by the Nagare, the list is what the deploy carried)."""

    __tablename__ = "incident_changes"
    __table_args__ = (
        CheckConstraint(_in("state", CHANGE_STATES), name="state"),
        Index("idx_incident_changes_card", "card_id"),
    )

    incident_id: Mapped[str] = mapped_column(
        Id, ForeignKey("incidents.id", ondelete="CASCADE"), primary_key=True
    )
    card_id: Mapped[str] = mapped_column(
        Id, ForeignKey("cards.id", ondelete="CASCADE"), primary_key=True
    )
    #: ``deployment`` (the deploy carried it) or ``named`` (the tool named the card)
    origin: Mapped[str] = mapped_column(String(12), nullable=False, default="deployment")
    state: Mapped[str] = mapped_column(String(10), nullable=False, default="recent")
    decided_at: Mapped[str | None] = mapped_column(Instant)
    decided_by: Mapped[str | None] = _fk("users.id", "SET NULL")


class SecurityFinding(Base):
    """A vulnerability found in a repository, once per CVE + package + repository (rule +
    file + repository without a CVE), whatever tool told it (Paulo, 10/12/2026).

    ``sources`` keeps each tool's own state (``{"dependabot": "open", "snyk": "fixed"}``):
    the finding is open while any tool still sees it. The fix clock runs from ``found_at``
    to ``fixed_at`` or the card's delivery, whichever comes first, against ``sla_days``.
    """

    __tablename__ = "security_findings"
    __table_args__ = (
        UniqueConstraint("product_id", "finding_key"),
        CheckConstraint(_in("state", FINDING_STATES), name="state"),
        CheckConstraint(_in("severity", SEVERITIES), name="severity"),
        Index("idx_security_findings_project", "product_id", "project_id", "state"),
        Index("idx_security_findings_card", "card_id"),
    )

    id: Mapped[str] = _id()
    product_id: Mapped[str] = _product()
    finding_key: Mapped[str] = mapped_column(String(600), nullable=False)
    identifier: Mapped[str | None] = mapped_column(String(200))
    package: Mapped[str | None] = mapped_column(String(300))
    repository: Mapped[str | None] = mapped_column(String(300))
    rule: Mapped[str | None] = mapped_column(String(300))
    file: Mapped[str | None] = mapped_column(String(500))
    title: Mapped[str | None] = mapped_column(Text)
    url: Mapped[str | None] = mapped_column(Text)
    severity: Mapped[str] = mapped_column(String(10), nullable=False, default="medium")
    state: Mapped[str] = mapped_column(String(10), nullable=False, default="open")
    sources: Mapped[dict[str, Any]] = mapped_column(Json, nullable=False, default=dict)
    found_at: Mapped[str] = mapped_column(Instant, nullable=False)
    fixed_at: Mapped[str | None] = mapped_column(Instant)
    sla_days: Mapped[int | None] = mapped_column(Integer)
    service_class: Mapped[str | None] = mapped_column(String(20))
    project_id: Mapped[str | None] = _fk("projects.id", "SET NULL")
    card_id: Mapped[str | None] = _fk("cards.id", "SET NULL")
    created_at: Mapped[str] = mapped_column(Instant, nullable=False)
    updated_at: Mapped[str] = mapped_column(Instant, nullable=False)


# ---------------------------------------------------------------------------
# helpers
# ---------------------------------------------------------------------------


def as_dict(obj: Base | None) -> dict[str, Any] | None:
    """The instance as the row dict the routers work with (``None`` passes through)."""
    if obj is None:
        return None
    return {attr.key: getattr(obj, attr.key) for attr in obj.__mapper__.column_attrs}


def to_bool(value: Any) -> bool:
    """Coerce ``0/1``, a JSON bool or a string to a real ``bool``."""
    if isinstance(value, bool):
        return value
    if value is None:
        return False
    if isinstance(value, int | float):
        return value != 0
    return str(value).strip().lower() in {"1", "true", "yes", "on"}


def to_int(value: Any) -> int | None:
    """Coerce to ``int`` when possible, otherwise ``None``."""
    if value is None or value == "":
        return None
    try:
        return int(value)
    except (TypeError, ValueError):
        return None


def json_loads(value: Any, default: Any) -> Any:
    """A JSON value as Python, falling back to ``default`` on anything odd."""
    if value is None or value == "":
        return default() if callable(default) else default
    if isinstance(value, list | dict):
        return value
    try:
        parsed = json.loads(value)
    except (TypeError, ValueError, json.JSONDecodeError):
        return default() if callable(default) else default
    if parsed is None:
        return default() if callable(default) else default
    return parsed


def json_dumps(value: Any) -> str:
    """Serialise a value compactly and deterministically (audit trail, comparisons)."""
    if value is None:
        return "null"
    if isinstance(value, str):
        try:
            json.loads(value)
            return value
        except (ValueError, json.JSONDecodeError):
            return json.dumps(value)
    return json.dumps(value, separators=(",", ":"), default=str)


# ---------------------------------------------------------------------------
# NGK-137 (DVO-16, ng_0018): the audit ledger, append only, hash chained
# ---------------------------------------------------------------------------


class AuditEntry(Base):
    """One fact of the change trail, written when it happened and never changed.

    ``seq``, ``prev_hash`` and ``hash`` are set when the entry is sealed into its product's
    chain (a few seconds later, :mod:`.devops.audit`); until then the entry is pending.
    ``hash`` is the SHA-256 of the previous hash and the entry's content, so editing,
    removing or reordering a sealed entry shows on the next check.
    """

    __tablename__ = "audit_entries"
    __table_args__ = (
        UniqueConstraint("product_id", "seq"),
        Index("idx_audit_entries_time", "product_id", "occurred_at"),
        Index("idx_audit_entries_pending", "product_id", "seq", "recorded_at"),
        Index("idx_audit_entries_ref", "ref_id"),
    )

    id: Mapped[str] = _id()
    product_id: Mapped[str] = _product()
    seq: Mapped[int | None] = mapped_column(Integer)
    #: ``event`` (DevOps), ``move``, ``deployment``, ``incident``, ``incident_change``,
    #: ``start`` (the history before ng_0018), ``chain_broken`` and ``timeline`` (NGK-144: a
    #: correction of a card's real dates)
    kind: Mapped[str] = mapped_column(String(20), nullable=False)
    #: the row the fact came from (event, movement, deploy, incident) or ``incident:card``
    ref_id: Mapped[str | None] = mapped_column(String(80))
    occurred_at: Mapped[str] = mapped_column(Instant, nullable=False)
    recorded_at: Mapped[str] = mapped_column(Instant, nullable=False)
    card_ids: Mapped[list[Any]] = mapped_column(Json, nullable=False, default=list)
    actor: Mapped[str | None] = mapped_column(String(320))
    content: Mapped[dict[str, Any]] = mapped_column(Json, nullable=False, default=dict)
    prev_hash: Mapped[str | None] = mapped_column(String(64))
    hash: Mapped[str | None] = mapped_column(String(64))


class AuditHead(Base):
    """The end of each product's chain, and the last check of it (DVO-16)."""

    __tablename__ = "audit_heads"

    product_id: Mapped[str] = mapped_column(String(40), primary_key=True)
    seq: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    hash: Mapped[str] = mapped_column(String(64), nullable=False)
    checked_at: Mapped[str | None] = mapped_column(Instant)
    #: ``None`` (never checked), ``True`` (whole) or ``False`` (broken at ``broken_seq``)
    check_ok: Mapped[bool | None] = mapped_column(Boolean)
    broken_seq: Mapped[int | None] = mapped_column(Integer)


# ---------------------------------------------------------------------------
# Status page (NGK-146, 13/12/2026): incidents and scheduled maintenance
# ---------------------------------------------------------------------------

STATUS_KINDS = ("incident", "maintenance")
STATUS_IMPACTS = ("none", "minor", "major", "critical")
#: an incident goes investigating -> identified -> monitoring -> resolved; a maintenance
#: scheduled -> in_progress -> completed
INCIDENT_STATES = ("investigating", "identified", "monitoring", "resolved")
MAINTENANCE_STATES = ("scheduled", "in_progress", "completed")
STATUS_STATES = INCIDENT_STATES + MAINTENANCE_STATES


class StatusIncident(Base):
    """An incident or a maintenance window on the status page (ng_0019, NGK-146).

    Recorded by hand on the screen by the master or an administrator (decision of
    13/12/2026): the whole Nagare instance, not a product. ``components`` are the keys of
    the services it touches (``database``, ``pampufa_jwks``, a loop...). ``ends_at`` is the
    resolution of an incident, or the planned end of a maintenance.
    """

    __tablename__ = "status_incidents"
    __table_args__ = (
        CheckConstraint(_in("kind", STATUS_KINDS), name="kind"),
        CheckConstraint(_in("impact", STATUS_IMPACTS), name="impact"),
        CheckConstraint(_in("state", STATUS_STATES), name="state"),
        Index("idx_status_incidents_open", "kind", "state", "starts_at"),
    )

    id: Mapped[str] = _id()
    kind: Mapped[str] = mapped_column(String(20), nullable=False)
    title: Mapped[str] = mapped_column(String(200), nullable=False)
    impact: Mapped[str] = mapped_column(String(10), nullable=False, default="minor")
    state: Mapped[str] = mapped_column(String(20), nullable=False)
    components: Mapped[list[Any]] = mapped_column(Json, nullable=False, default=list)
    starts_at: Mapped[str] = mapped_column(Instant, nullable=False)
    ends_at: Mapped[str | None] = mapped_column(Instant)
    created_at: Mapped[str] = mapped_column(Instant, nullable=False)
    created_by: Mapped[str | None] = _fk("users.id", "SET NULL")
    updated_at: Mapped[str] = mapped_column(Instant, nullable=False)


class StatusIncidentUpdate(Base):
    """One line of an incident's or maintenance's story: the state it moved to and why."""

    __tablename__ = "status_incident_updates"
    __table_args__ = (
        CheckConstraint(_in("state", STATUS_STATES), name="state"),
        Index("idx_status_updates_incident", "incident_id", "created_at"),
    )

    id: Mapped[str] = _id()
    incident_id: Mapped[str] = _fk("status_incidents.id", "CASCADE", nullable=False)
    state: Mapped[str] = mapped_column(String(20), nullable=False)
    body: Mapped[str] = mapped_column(Text, nullable=False)
    created_at: Mapped[str] = mapped_column(Instant, nullable=False)
    created_by: Mapped[str | None] = _fk("users.id", "SET NULL")


# ---------------------------------------------------------------------------
# AI with the customer's own key (ng_0021, NGK-189 and the AI wave, decisoes-nagare §25)
# ---------------------------------------------------------------------------


class AiSettings(Base):
    """What a product sets for its AI (IA1 to IA8, IA13 to IA19): one row per product.

    ``provider`` is ``anthropic`` (the official SDK), ``openai_compatible`` (OpenAI, Gemini,
    Groq, OpenRouter, Ollama, LM Studio: ``base_url`` says where) or ``fake`` (development
    and tests only). The key is kept ciphered in ``api_key_cipher`` and never leaves the
    server (IA2). ``models`` maps a function to its model (IA3), ``functions`` switches each
    function on or off (IA14); empty entries take the defaults of :mod:`backend.app.ai`.
    ``notices`` remembers what was already told this month (70% and the cap, IA6) and what
    the automatic rounds already did (weekly summaries, anomaly episodes).
    """

    __tablename__ = "ai_settings"

    product_id: Mapped[str] = mapped_column(String(40), primary_key=True)
    provider: Mapped[str] = mapped_column(String(30), nullable=False, default="anthropic")
    base_url: Mapped[str | None] = mapped_column(String(300))
    api_key_cipher: Mapped[str | None] = mapped_column(Text)
    api_key_set_at: Mapped[str | None] = mapped_column(Instant)
    default_model: Mapped[str | None] = mapped_column(String(120))
    models: Mapped[dict[str, Any]] = mapped_column(Json, nullable=False, default=dict)
    functions: Mapped[dict[str, Any]] = mapped_column(Json, nullable=False, default=dict)
    include_comments: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    daily_limit: Mapped[int] = mapped_column(Integer, nullable=False, default=50)
    monthly_cap_usd: Mapped[float | None] = mapped_column(Float)
    monthly_cap_tokens: Mapped[int | None] = mapped_column(Integer)
    #: ``{model: {"input": usd per million, "output": usd per million}}`` for models
    #: outside the built-in Claude table.
    prices: Mapped[dict[str, Any]] = mapped_column(Json, nullable=False, default=dict)
    #: ``{"weekday": 0..6 (Monday 0), "hour": 0..23}`` of the weekly summary (IA16).
    weekly: Mapped[dict[str, Any]] = mapped_column(Json, nullable=False, default=dict)
    notices: Mapped[dict[str, Any]] = mapped_column(Json, nullable=False, default=dict)
    updated_at: Mapped[str] = mapped_column(Instant, nullable=False)
    updated_by: Mapped[str | None] = _fk("users.id", "SET NULL")


class AiUsage(Base):
    """One call to the provider (IA5 to IA7): who, which function and model, the tokens and
    the estimated cost. ``user_id`` is empty for the automatic rounds. A call that failed
    is kept with ``ok`` false and its error code (it may have spent tokens)."""

    __tablename__ = "ai_usage"
    __table_args__ = (
        Index("idx_ai_usage_product_time", "product_id", "created_at"),
        Index("idx_ai_usage_user_time", "product_id", "user_id", "created_at"),
    )

    id: Mapped[str] = _id()
    product_id: Mapped[str] = _product()
    user_id: Mapped[str | None] = _fk("users.id", "SET NULL")
    function: Mapped[str] = mapped_column(String(30), nullable=False)
    provider: Mapped[str] = mapped_column(String(30), nullable=False)
    model: Mapped[str] = mapped_column(String(120), nullable=False)
    input_tokens: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    output_tokens: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    cost_usd: Mapped[float | None] = mapped_column(Float)
    ok: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    error: Mapped[str | None] = mapped_column(String(40))
    created_at: Mapped[str] = mapped_column(Instant, nullable=False)


class AiNote(Base):
    """What the AI wrote that stays (IA9): a card's summary, the refinement preparation, the
    weekly summary, the blockers' causes, an anomaly explained. Always marked as made by the
    AI; ``created_by`` is the person who asked, empty when it came out by itself."""

    __tablename__ = "ai_notes"
    __table_args__ = (
        Index("idx_ai_notes_board", "board_id", "function", "created_at"),
        Index("idx_ai_notes_card", "card_id", "function", "created_at"),
    )

    id: Mapped[str] = _id()
    product_id: Mapped[str] = _product()
    board_id: Mapped[str | None] = _fk("boards.id", "CASCADE")
    card_id: Mapped[str | None] = _fk("cards.id", "CASCADE")
    function: Mapped[str] = mapped_column(String(30), nullable=False)
    title: Mapped[str] = mapped_column(String(300), nullable=False)
    body: Mapped[str] = mapped_column(Text, nullable=False)
    data: Mapped[dict[str, Any]] = mapped_column(Json, nullable=False, default=dict)
    model: Mapped[str | None] = mapped_column(String(120))
    created_by: Mapped[str | None] = _fk("users.id", "SET NULL")
    created_at: Mapped[str] = mapped_column(Instant, nullable=False)


class OAuthClient(Base):
    """An application registered for the remote MCP (NGK-188, RFC 7591): public, no secret."""

    __tablename__ = "oauth_clients"

    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    product_id: Mapped[str] = _product()
    name: Mapped[str] = mapped_column(String(200), nullable=False)
    redirect_uris: Mapped[list[str]] = mapped_column(Json, nullable=False, default=list)
    created_at: Mapped[str] = mapped_column(Instant, nullable=False)
    last_used_at: Mapped[str | None] = mapped_column(Instant)


class OAuthGrant(Base):
    """One person's authorization of one application (NGK-188): the code's and the refresh
    token's hashes only, never the values."""

    __tablename__ = "oauth_grants"
    __table_args__ = (
        Index("idx_oauth_grants_code", "code_hash"),
        Index("idx_oauth_grants_refresh", "refresh_hash"),
        Index("idx_oauth_grants_user", "user_id"),
    )

    id: Mapped[str] = _id()
    product_id: Mapped[str] = _product()
    client_id: Mapped[str] = mapped_column(
        String(64), ForeignKey("oauth_clients.id", ondelete="CASCADE"), nullable=False
    )
    user_id: Mapped[str] = _fk("users.id", "CASCADE", nullable=False)
    redirect_uri: Mapped[str] = mapped_column(String(500), nullable=False)
    scope: Mapped[str] = mapped_column(String(200), nullable=False, default="mcp")
    code_hash: Mapped[str | None] = mapped_column(String(64))
    code_challenge: Mapped[str | None] = mapped_column(String(128))
    code_expires_at: Mapped[str | None] = mapped_column(Instant)
    refresh_hash: Mapped[str | None] = mapped_column(String(64))
    refresh_expires_at: Mapped[str | None] = mapped_column(Instant)
    created_at: Mapped[str] = mapped_column(Instant, nullable=False)
    last_used_at: Mapped[str | None] = mapped_column(Instant)
