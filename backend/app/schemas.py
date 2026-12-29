"""Pydantic v2 request/response models — the contract every router shares.

Names and field names match SPEC §5 exactly; do not rename anything here without
changing the SPEC first. Response models that carry computed, chart-shaped data
(``SummaryOut``, ``SeriesOut``, ``SimRunOut``…) allow extra keys on purpose: the
metric owners enrich them, and the frontend reads whatever is present.
"""

from __future__ import annotations

from datetime import date, datetime
from typing import Annotated, Any, Literal, TypeVar

from pydantic import (
    BaseModel,
    BeforeValidator,
    ConfigDict,
    Field,
    StringConstraints,
    TypeAdapter,
    ValidationError,
    WithJsonSchema,
    field_validator,
    model_validator,
)
from pydantic_core import PydanticCustomError

from .sqltypes import day_of

__all__ = [
    "ApiErrorBody",
    "ApiErrorDetail",
    "BlockRequest",
    "BlockerCategory",
    "BoardCloneRequest",
    "BoardCreate",
    "BoardKind",
    # boards
    "BoardOut",
    "BoardUpdate",
    "BoardViewOut",
    "CardCreate",
    "CardDetailOut",
    "CardHistoryOut",
    # cards
    "CardOut",
    "CardSize",
    "CardUpdate",
    "ColumnCreate",
    "ColumnKind",
    "ColumnOut",
    "ColumnReorderRequest",
    "ColumnUpdate",
    "CommentCreate",
    "CommentOut",
    "DemandCreate",
    "DemandType",
    "EnvelopeState",
    "EventOut",
    "EventType",
    # commercial
    "FlagOut",
    "FlagUpdate",
    "GroupCreate",
    "GroupOut",
    "GroupUpdate",
    "HealthOut",
    "KmmLevel",
    "KmmMetric",
    "KmmOut",
    "ListResponse",
    # auth & users
    "LoginRequest",
    # metrics
    "MetricValue",
    "MoveRequest",
    "MoveResult",
    "MovementOut",
    "MovementSource",
    "OkResponse",
    "OpenSchema",
    "PlanCreate",
    "PlanOut",
    "PlanSlug",
    "PlanUpdate",
    "ProjectCreate",
    "ProjectDetailOut",
    # projects
    "ProjectOut",
    "ProjectStatus",
    "ProjectUpdate",
    "ReworkCategory",
    # enums
    "Role",
    "RoleCatalogueOut",
    "RoleInfo",
    # primitives
    "Schema",
    "Segment",
    "SegmentQuery",
    "Series",
    "SeriesOut",
    "SeriesPoint",
    "ServiceClass",
    # simulator
    "SimBoardCreate",
    "SimCompareOut",
    "SimCompareRequest",
    "SimGenerateRequest",
    "SimRunCreate",
    "SimRunOut",
    "SimulationKind",
    "SummaryOut",
    "TaskCreate",
    "TaskOut",
    "TaskUpdate",
    "TokenResponse",
    "UserCreate",
    "UserOut",
    "UserUpdate",
    "ValueArea",
    "WipCell",
    "WipPolicy",
    "WipState",
    "WipStatusOut",
    "WorkspaceOut",
    "WorkspaceUpdate",
]

T = TypeVar("T")


class Schema(BaseModel):
    """Strict base: unknown keys are dropped, ORM-ish objects are accepted."""

    model_config = ConfigDict(from_attributes=True, extra="ignore", populate_by_name=True)


class OpenSchema(BaseModel):
    """Base for computed payloads whose owners may add fields (charts, runs)."""

    model_config = ConfigDict(from_attributes=True, extra="allow", populate_by_name=True)


# ---------------------------------------------------------------------------
# shared scalar types
# ---------------------------------------------------------------------------

EmailStr = Annotated[
    str,
    StringConstraints(
        strip_whitespace=True,
        to_lower=True,
        min_length=5,
        max_length=254,
        pattern=r"^[^@\s]+@[^@\s]+\.[^@\s]+$",
    ),
]
NonEmptyStr = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=500)]
Password = Annotated[str, StringConstraints(min_length=6, max_length=200)]
HexColor = Annotated[str, StringConstraints(strip_whitespace=True, max_length=32)]
#: NGK-159 (PE1): a column's exit criteria as sent (``policies.clean_criteria`` trims them,
#: drops blanks and repeats, and keeps the limits of 5 sentences of 120 characters).
ExitCriteria = Annotated[list[Annotated[str, Field(max_length=500)]], Field(max_length=20)]

Role = Literal["master", "administrator", "editor", "viewer", "simulator", "system"]
PlanSlug = Literal["free", "team", "business", "enterprise"]
BoardKind = Literal["operational", "simulator"]
Segment = Literal["upstream", "downstream"]
SegmentQuery = Literal["upstream", "downstream", "unified"]
ColumnKind = Literal["envelope", "queue", "activity", "done"]
ProjectStatus = Literal["discovery", "active", "on_hold", "done", "cancelled"]


_DAY_INPUT: TypeAdapter[date | datetime] = TypeAdapter(date | datetime)
_INSTANT_INPUT: TypeAdapter[datetime] = TypeAdapter(datetime)


def _parsed(adapter: TypeAdapter[Any], value: Any) -> Any:
    """``value`` validated by ``adapter``; its first error re-raised as this field's own."""
    try:
        return adapter.validate_python(value)
    except ValidationError as exc:
        first = exc.errors()[0]
        raise PydanticCustomError(first["type"], first["msg"]) from None


def _day_text(value: Any) -> Any:
    return day_of(_parsed(_DAY_INPUT, value))


def _instant_text(value: Any) -> Any:
    return _parsed(_INSTANT_INPUT, value).isoformat()


#: A calendar day from the client: ``2026-11-30``, or a timestamp whose date part (in its
#: own offset) is the day. Validated as a date so a malformed value (``30/11/2026``) is a
#: 422; the field then holds the ISO day as text, as the ``Day`` columns hold it — typed
#: ``str`` so what the model holds and what it serialises agree (NGK-128).
DayText = Annotated[
    str, BeforeValidator(_day_text), WithJsonSchema({"type": "string", "format": "date"})
]
#: A moment from the client, validated as a datetime (422 when malformed) and held as ISO
#: text with the offset it came with (no offset: UTC, as ``Instant`` reads it).
InstantText = Annotated[
    str, BeforeValidator(_instant_text), WithJsonSchema({"type": "string", "format": "date-time"})
]

ServiceClass = Literal["expedite", "standard", "fixed_date", "intangible"]
#: DV5 (NGK-132): what a move over a WIP limit does in a product.
WipPolicy = Literal["signal", "block"]
#: DV6 (NGK-132): why a card was sent back (``config.REWORK_CATEGORIES``).
ReworkCategory = Literal[
    "defect", "acceptance_not_met", "requirement_changed", "technical_impediment", "other"
]
DemandType = Literal["value", "failure", "maintenance"]
#: The card type: a key of the product's list (``/card-types``, PPLAT-312). The software
#: list (feature, defect, risk, debt, compliance) is the default one.
ValueArea = Annotated[str, StringConstraints(pattern=r"^[a-z0-9_]{1,20}$")]
#: An id in another service (the SR Adv case, its client): letters, digits and dashes.
ExternalId = Annotated[str, StringConstraints(pattern=r"^[A-Za-z0-9-]{1,64}$")]
EnvelopeState = Literal["sealed", "opened"]
CardSize = Literal["xs", "s", "m", "l", "xl"]
#: The AI functions (``ai.catalog.FUNCTION_KEYS``, decisoes-nagare §25).
AiFunction = Literal[
    "write_card",
    "classify",
    "similar",
    "card_summary",
    "ask_board",
    "weekly_summary",
    "blocker_causes",
    "refinement",
    "anomaly",
]
MovementSource = Literal["ui", "api", "mcp", "seed", "simulation"]
EventType = Literal[
    "created",
    "moved",
    "updated",
    "blocked",
    "unblocked",
    "opened_envelope",
    "archived",
    "commented",
    "task_added",
    "task_completed",
]
WipState = Literal["under", "ok", "at_limit", "over"]
SimulationKind = Literal[
    "monte_carlo_when",
    "monte_carlo_how_many",
    "wip_experiment",
    "class_of_service_mix",
    "replay",
]
BlockerCategory = Literal[
    "dependency",
    "external_vendor",
    "waiting_on_customer",
    "technical",
    "people",
    "compliance",
    "environment",
    "other",
    # NGK-134 (DVO-06): the waits the delivery tools reveal; a person may pick them too.
    "pipeline",
    "review",
    "approval",
]


# ---------------------------------------------------------------------------
# envelopes
# ---------------------------------------------------------------------------


class ListResponse[T](BaseModel):
    """Every list endpoint returns ``{"items": [...], "total": n, "has_more": b}`` (SPEC §5).

    ``total`` is the size of the whole filtered list; ``has_more`` says whether a page
    after this one exists (NGK-124, see ``app/paging.py``).
    """

    model_config = ConfigDict(extra="ignore")

    items: list[T] = Field(default_factory=list)
    total: int = 0
    has_more: bool = False

    @classmethod
    def of(cls, items: list[T], total: int | None = None, offset: int = 0) -> ListResponse[T]:
        """Build a response, defaulting ``total`` to ``len(items)``."""
        whole = len(items) if total is None else total
        return cls(items=items, total=whole, has_more=offset + len(items) < whole)


class ApiErrorDetail(Schema):
    code: str
    message: str
    details: dict[str, Any] = Field(default_factory=dict)


class ApiErrorBody(Schema):
    """The exact error envelope produced by :mod:`backend.app.errors`."""

    error: ApiErrorDetail


class OkResponse(Schema):
    """Generic acknowledgement for deletes and idempotent actions."""

    ok: bool = True
    id: str | None = None
    message: str | None = None


class HealthOut(Schema):
    status: Literal["ok", "degraded"] = "ok"
    app: str
    version: str
    database: bool
    seeded: bool
    time: str


# ---------------------------------------------------------------------------
# auth & users
# ---------------------------------------------------------------------------


class LoginRequest(Schema):
    email: EmailStr
    # Deliberately NOT `Password`: the strength rule belongs on user creation. Applying
    # it here would answer a wrong-password attempt with 422 instead of 401, which both
    # breaks the documented auth contract and tells an attacker the policy for free.
    password: Annotated[str, StringConstraints(min_length=1, max_length=200)]


class UserOut(Schema):
    id: str
    email: str
    name: str
    role: Role
    is_active: bool = True
    #: NGK-137 (DVO-16): reads the audit trail, on top of the role
    is_auditor: bool = False
    created_at: str | None = None
    last_login_at: str | None = None


class TokenResponse(Schema):
    access_token: str
    token_type: str = "bearer"
    expires_in: int
    user: UserOut


class UserCreate(Schema):
    email: EmailStr
    name: NonEmptyStr
    password: Password
    role: Role = "viewer"
    is_active: bool = True


class UserUpdate(Schema):
    email: EmailStr | None = None
    name: NonEmptyStr | None = None
    password: Password | None = None
    role: Role | None = None
    is_active: bool | None = None
    #: NGK-137 (DVO-16): mark or unmark the person as an auditor (master and administrators)
    is_auditor: bool | None = None


class RoleInfo(Schema):
    """One row of the SPEC §4 capability matrix."""

    key: Role
    label: str
    description: str
    capabilities: dict[str, bool]


class RoleCatalogueOut(Schema):
    roles: list[RoleInfo] = Field(default_factory=list)
    capabilities: list[str] = Field(default_factory=list)
    capability_labels: dict[str, str] = Field(default_factory=dict)


# ---------------------------------------------------------------------------
# feature flags, plans, workspace
# ---------------------------------------------------------------------------


class FlagOut(Schema):
    key: str
    name: str
    description: str | None = None
    is_enabled: bool = True
    min_plan: PlanSlug = "free"
    category: str = "general"
    #: enabled *and* unlocked by the workspace's active plan
    effective: bool | None = None
    unlocked_by_plan: bool | None = None


class FlagUpdate(Schema):
    is_enabled: bool | None = None
    min_plan: PlanSlug | None = None


class PlanOut(Schema):
    id: str
    name: str
    slug: str
    price_month: float = 0.0
    price_year: float = 0.0
    currency: str = "USD"
    tier_order: int = 0
    description: str | None = None
    flags: list[str] = Field(default_factory=list)
    is_active: bool = True


class PlanCreate(Schema):
    name: NonEmptyStr
    slug: Annotated[
        str, StringConstraints(strip_whitespace=True, to_lower=True, min_length=2, max_length=40)
    ]
    price_month: float = 0.0
    price_year: float = 0.0
    currency: str = "USD"
    tier_order: int = 0
    description: str | None = None
    flags: list[str] = Field(default_factory=list)
    is_active: bool = True


class PlanUpdate(Schema):
    name: NonEmptyStr | None = None
    price_month: float | None = None
    price_year: float | None = None
    currency: str | None = None
    tier_order: int | None = None
    description: str | None = None
    flags: list[str] | None = None
    is_active: bool | None = None


class WorkspaceOut(Schema):
    id: str = "workspace"
    name: str
    active_plan_id: str | None = None
    timezone: str = "UTC"
    #: DV5 (NGK-132): the WIP policy in force for the product of the request
    wip_policy: WipPolicy = "signal"
    updated_at: str | None = None
    plan: PlanOut | None = None


class WorkspaceUpdate(Schema):
    name: NonEmptyStr | None = None
    active_plan_id: str | None = None
    timezone: str | None = None
    #: DV5: the product's own (the workspace's in the standalone Nagare)
    wip_policy: WipPolicy | None = None


# ---------------------------------------------------------------------------
# boards, groups, columns
# ---------------------------------------------------------------------------


class GroupOut(Schema):
    id: str
    board_id: str
    name: str
    position: int = 0
    wip_min: int | None = None
    wip_max: int | None = None
    color: str | None = None


class GroupCreate(Schema):
    name: NonEmptyStr
    position: int | None = None
    wip_min: Annotated[int, Field(ge=0)] | None = None
    wip_max: Annotated[int, Field(ge=0)] | None = None
    color: HexColor | None = None


class GroupUpdate(Schema):
    name: NonEmptyStr | None = None
    position: int | None = None
    wip_min: Annotated[int, Field(ge=0)] | None = None
    wip_max: Annotated[int, Field(ge=0)] | None = None
    color: HexColor | None = None


class ColumnOut(Schema):
    id: str
    board_id: str
    group_id: str | None = None
    name: str
    position: int = 0
    segment: Segment
    kind: ColumnKind
    wip_min: int | None = None
    wip_max: int | None = None
    is_commitment_point: bool = False
    is_delivery_point: bool = False
    color: str | None = None
    description: str | None = None
    #: NGK-159 (PE1): what must be done for a card to leave the column (up to 5)
    exit_criteria: list[str] | None = None


class ColumnCreate(Schema):
    name: NonEmptyStr
    segment: Segment = "downstream"
    kind: ColumnKind = "queue"
    position: int | None = None
    wip_min: Annotated[int, Field(ge=0)] | None = None
    wip_max: Annotated[int, Field(ge=0)] | None = None
    group_id: str | None = None
    color: HexColor | None = None
    description: str | None = None
    is_commitment_point: bool | None = None
    is_delivery_point: bool | None = None
    exit_criteria: ExitCriteria | None = None


class ColumnUpdate(Schema):
    name: NonEmptyStr | None = None
    segment: Segment | None = None
    kind: ColumnKind | None = None
    position: int | None = None
    wip_min: Annotated[int, Field(ge=0)] | None = None
    wip_max: Annotated[int, Field(ge=0)] | None = None
    group_id: str | None = None
    color: HexColor | None = None
    description: str | None = None
    is_commitment_point: bool | None = None
    is_delivery_point: bool | None = None
    #: NGK-159 (PE1): up to 5 short sentences; an empty list removes the column's policy
    exit_criteria: ExitCriteria | None = None


class ColumnReorderRequest(Schema):
    ordered_ids: list[str] = Field(min_length=1)


class BoardOut(Schema):
    id: str
    name: str
    slug: str
    description: str | None = None
    kind: BoardKind = "operational"
    source_board_id: str | None = None
    count_envelope_in_metrics: bool = False
    confirm_moves: bool = True
    #: DV6 (NGK-132): a move back is a recorded rework, by whoever can move
    allow_rework: bool = False
    #: NGK-159 (PE5): the board's switch for the columns' exit criteria (born off) and
    #: whether they are in force (the switch and the plan's flag ``explicit_policies``)
    explicit_policies: bool = False
    policies_active: bool = False
    #: DV5 (NGK-132): the WIP policy of the board's product, read only here
    wip_policy: WipPolicy = "signal"
    #: NGK-133: where a card counts as accepted for readiness (empty: the delivery column)
    ready_column_id: str | None = None
    wip_min: int | None = None
    wip_max: int | None = None
    sle_days: int | None = None
    sle_percentile: int | None = None
    created_at: str | None = None
    archived: bool = False
    product_id: str | None = None
    #: swapped out of its product (NG14): history and metrics only
    read_only: bool = False
    #: a product's board (not the standalone Nagare, not a simulator)
    product_board: bool = False
    #: the structure is locked: it already holds work (NG13)
    flow_locked: bool = False
    # Present on GET /boards/{id}; omitted from the collection listing.
    groups: list[GroupOut] | None = None
    columns: list[ColumnOut] | None = None
    card_count: int | None = None


class BoardCreate(Schema):
    name: NonEmptyStr
    description: str | None = None
    kind: BoardKind = "operational"
    #: ``default`` builds the SPEC §11 column set; ``blank`` creates no columns.
    template: Literal["default", "blank", "simple"] | None = "default"
    count_envelope_in_metrics: bool = False
    confirm_moves: bool = True
    allow_rework: bool = False
    wip_min: Annotated[int, Field(ge=0)] | None = None
    wip_max: Annotated[int, Field(ge=0)] | None = None
    sle_days: Annotated[int, Field(gt=0)] | None = None
    sle_percentile: Annotated[int, Field(gt=0, le=100)] | None = None


class BoardUpdate(Schema):
    name: NonEmptyStr | None = None
    description: str | None = None
    count_envelope_in_metrics: bool | None = None
    confirm_moves: bool | None = None
    allow_rework: bool | None = None
    explicit_policies: bool | None = None
    wip_min: Annotated[int, Field(ge=0)] | None = None
    wip_max: Annotated[int, Field(ge=0)] | None = None
    sle_days: Annotated[int, Field(gt=0)] | None = None
    sle_percentile: Annotated[int, Field(gt=0, le=100)] | None = None
    archived: bool | None = None


class BoardCloneRequest(Schema):
    name: NonEmptyStr
    kind: BoardKind = "simulator"
    copy_cards: bool = False


class WipCell(Schema):
    """WIP state for one column, one group, or the whole flow."""

    count: int = 0
    min: int | None = None
    max: int | None = None
    state: WipState = "ok"
    label: str | None = None


class WipStatusOut(Schema):
    board_id: str
    columns: dict[str, WipCell] = Field(default_factory=dict)
    groups: dict[str, WipCell] = Field(default_factory=dict)
    flow: WipCell = Field(default_factory=WipCell)


# ---------------------------------------------------------------------------
# cards
# ---------------------------------------------------------------------------


class CardOut(Schema):
    id: str
    board_id: str
    column_id: str
    project_id: str | None = None
    key: str
    title: str
    description: str | None = None
    service_class: ServiceClass = "standard"
    assignee_id: str | None = None
    requester: str | None = None
    size: CardSize | None = None
    value_area: str = "feature"
    demand_type: DemandType = "value"
    due_date: str | None = None
    position: int = 0
    envelope_state: EnvelopeState = "opened"
    is_blocked: bool = False
    tags: list[str] = Field(default_factory=list)
    custom_fields: dict[str, Any] = Field(default_factory=dict)
    created_at: str | None = None
    opened_at: str | None = None
    committed_at: str | None = None
    delivered_at: str | None = None
    archived: bool = False
    created_by: str | None = None
    #: PPLAT-310: the SR Adv case the card is about, and its client.
    case_id: str | None = None
    case_label: str | None = None
    case_url: str | None = None
    client_id: str | None = None
    client_name: str | None = None
    # denormalised helpers the board view needs to render a compact card
    project_key: str | None = None
    project_color: str | None = None
    assignee_name: str | None = None
    task_total: int | None = None
    task_done: int | None = None
    age_days: float | None = None
    blocked_since: str | None = None
    #: DV4 (NGK-132): entered its column over a WIP limit that is still exceeded
    over_wip: bool = False
    #: NGK-133: where the card is deployed and its open proposal (``devops_events`` on)
    delivery: dict[str, Any] | None = None
    #: NGK-135 (DVO-12): the card's line in the release notes (empty: the title)
    release_note: str | None = None

    @field_validator("tags", mode="before")
    @classmethod
    def _coerce_tags(cls, value: Any) -> Any:
        """Accept a JSON string straight from sqlite as well as a real list."""
        if isinstance(value, str):
            import json

            try:
                parsed = json.loads(value)
            except ValueError:
                return []
            return parsed if isinstance(parsed, list) else []
        return value or []

    @field_validator("custom_fields", mode="before")
    @classmethod
    def _coerce_custom_fields(cls, value: Any) -> Any:
        if isinstance(value, str):
            import json

            try:
                parsed = json.loads(value)
            except ValueError:
                return {}
            return parsed if isinstance(parsed, dict) else {}
        return value or {}


class CardCreate(Schema):
    board_id: str
    title: NonEmptyStr
    column_id: str | None = None
    project_id: str | None = None
    description: str | None = None
    service_class: ServiceClass = "standard"
    assignee_id: str | None = None
    requester: str | None = Field(default=None, max_length=200)
    size: CardSize | None = None
    #: Empty: the product's first card type.
    value_area: ValueArea | None = None
    demand_type: DemandType = "value"
    due_date: DayText | None = None
    envelope_state: EnvelopeState = "opened"
    tags: list[str] = Field(default_factory=list)
    custom_fields: dict[str, Any] = Field(default_factory=dict)
    #: PPLAT-310: the SR Adv case (label and client as the case picker showed them).
    case_id: ExternalId | None = None
    case_label: str | None = Field(default=None, max_length=200)
    client_id: ExternalId | None = None
    client_name: str | None = Field(default=None, max_length=200)
    #: NGK-135 (DVO-12): the card's line in the release notes
    release_note: str | None = Field(default=None, max_length=2000)
    #: NGK-150 (UP1): the cost of delay, on the scale or in money per week.
    cod_value: Literal["low", "medium", "high", "very_high"] | None = None
    cod_urgency: Literal["can_wait", "decays", "fixed_date", "now"] | None = None
    cod_weekly: float | None = Field(default=None, ge=0, le=1_000_000_000)
    #: NGK-190 (IA9): the AI function whose proposal the person applied; the history says so.
    ai_assist: AiFunction | None = None


class CardUpdate(Schema):
    title: NonEmptyStr | None = None
    description: str | None = None
    project_id: str | None = None
    service_class: ServiceClass | None = None
    assignee_id: str | None = None
    requester: str | None = Field(default=None, max_length=200)
    size: CardSize | None = None
    value_area: ValueArea | None = None
    demand_type: DemandType | None = None
    due_date: DayText | None = None
    position: int | None = None
    tags: list[str] | None = None
    custom_fields: dict[str, Any] | None = None
    archived: bool | None = None
    #: NGK-135 (DVO-12): the card's line in the release notes (null clears it)
    release_note: str | None = Field(default=None, max_length=2000)
    #: PPLAT-310: ``case_id`` null unlinks the case (and its client).
    case_id: ExternalId | None = None
    case_label: str | None = Field(default=None, max_length=200)
    client_id: ExternalId | None = None
    client_name: str | None = Field(default=None, max_length=200)
    #: NGK-150 (UP1): the cost of delay, on the scale or in money per week (null clears it).
    cod_value: Literal["low", "medium", "high", "very_high"] | None = None
    cod_urgency: Literal["can_wait", "decays", "fixed_date", "now"] | None = None
    cod_weekly: float | None = Field(default=None, ge=0, le=1_000_000_000)
    #: NGK-190 (IA9): the AI function whose proposal the person applied; the history says so.
    ai_assist: AiFunction | None = None

    @field_validator(
        "title", "service_class", "demand_type", "position", "tags", "custom_fields", "archived"
    )
    @classmethod
    def _not_null(cls, value: Any) -> Any:
        # These columns are NOT NULL: an explicit null is a client error (422), not a 500.
        if value is None:
            raise ValueError("This field cannot be null; leave it out to keep its value.")
        return value


class TaskOut(Schema):
    id: str
    card_id: str
    title: str
    is_done: bool = False
    assignee_id: str | None = None
    position: int = 0
    created_at: str | None = None
    completed_at: str | None = None


class TaskCreate(Schema):
    title: NonEmptyStr
    assignee_id: str | None = None
    position: int | None = None
    is_done: bool = False


class TaskUpdate(Schema):
    title: NonEmptyStr | None = None
    is_done: bool | None = None
    assignee_id: str | None = None
    position: int | None = None


class BlockerOut(Schema):
    id: str
    card_id: str
    reason: str
    category: str | None = None
    started_at: str
    ended_at: str | None = None
    created_by: str | None = None
    duration_seconds: float | None = None
    #: NGK-134: ``devops`` for a blocker a wait opened by itself (DVO-06, DVO-08)
    origin: str | None = None
    #: and that wait: ``{"kind", "subject", "title", "url", "state"}``
    wait: dict[str, Any] | None = None


class BlockRequest(Schema):
    reason: NonEmptyStr
    category: BlockerCategory = "other"


class CommentOut(Schema):
    id: str
    card_id: str
    author_id: str | None = None
    author_name: str | None = None
    body: str
    created_at: str


class CommentCreate(Schema):
    body: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=8000)]
    #: NGK-126: ids of the people picked after ``@`` (only those whose ``@Name`` is in the
    #: text get a notice in the bell)
    mentions: list[str] = Field(default_factory=list, max_length=50)


class MovementOut(Schema):
    id: str
    card_id: str
    board_id: str
    from_column_id: str | None = None
    to_column_id: str
    from_segment: Segment | None = None
    to_segment: Segment
    moved_at: str
    moved_by: str | None = None
    seconds_in_from_column: int | None = None
    note: str | None = None
    is_backward: bool = False
    source: MovementSource = "ui"
    from_column_name: str | None = None
    to_column_name: str | None = None
    moved_by_name: str | None = None
    #: passed over a WIP limit, and which (DV4, NGK-132)
    wip_override: bool = False
    wip_breaches: list[dict[str, Any]] | None = None
    #: a move back made as a rework (DV6, NGK-132)
    rework_category: str | None = None
    rework_reason: str | None = None
    #: NGK-159 (PE3): the exit criteria not ticked when it left the column
    policy_unmet: list[str] | None = None


class EventOut(Schema):
    id: str
    card_id: str
    board_id: str
    actor_id: str | None = None
    actor_name: str | None = None
    event_type: EventType
    field: str | None = None
    old_value: str | None = None
    new_value: str | None = None
    created_at: str


class CardDetailOut(CardOut):
    """``GET /cards/{id}`` — the card plus everything the drawer renders."""

    tasks: list[TaskOut] = Field(default_factory=list)
    blockers: list[BlockerOut] = Field(default_factory=list)
    comments: list[CommentOut] = Field(default_factory=list)
    movements: list[MovementOut] = Field(default_factory=list)
    column_name: str | None = None
    column_kind: ColumnKind | None = None


class CardHistoryOut(Schema):
    card_id: str
    movements: list[MovementOut] = Field(default_factory=list)
    events: list[EventOut] = Field(default_factory=list)


class MoveRequest(Schema):
    to_column_id: str
    note: str | None = None
    #: master/administrator only — permits a backward move (SPEC §6.2)
    force: bool = False
    #: DV6 (NGK-132): a move back on a board with ``allow_rework`` — both are required
    rework_category: ReworkCategory | None = None
    rework_reason: Annotated[str, Field(max_length=2000)] | None = None
    #: NGK-159 (PE3): the exit criteria of the column being left that were met. On a board
    #: with explicit policies, what is not named here is a policy exception (never blocks).
    policy_checked: list[Annotated[str, Field(max_length=200)]] | None = Field(
        default=None, max_length=20
    )


class MoveResult(OpenSchema):
    card: CardOut
    movement: MovementOut
    #: true when the move passed a WIP limit (signalled, or an ``expedite`` under ``block``)
    wip_override: bool = False
    #: the limits it passed, ``[{scope, id, name, count, max}]`` (DV4, NGK-132)
    wip_breaches: list[dict[str, Any]] = Field(default_factory=list)
    #: a move back recorded as a rework (DV6, NGK-132)
    is_rework: bool = False
    #: NGK-159 (PE3): the exit criteria left unmet (a policy exception); empty when none
    policy_unmet: list[str] = Field(default_factory=list)
    #: advisory messages, e.g. a ``starving`` column below its WIP min
    warnings: list[str] = Field(default_factory=list)
    wip: WipStatusOut | None = None
    committed: bool = False
    delivered: bool = False


class ReorderRequest(Schema):
    """``POST /cards/{id}/reorder`` — where the card goes inside its own column (NGK-129).

    Exactly one neighbour, a card of the same column (id or key): the card lands right
    before or right after it. Naming a visible neighbour is what lets a filtered board or a
    swimlane reorder without disturbing the cards it hides.
    """

    before_card_id: str | None = None
    after_card_id: str | None = None

    @model_validator(mode="after")
    def _exactly_one(self) -> ReorderRequest:
        if (self.before_card_id is None) == (self.after_card_id is None):
            raise ValueError("Send exactly one of before_card_id and after_card_id.")
        return self


class ReorderResult(OpenSchema):
    card: CardOut
    column_id: str
    #: 1-based place of the card among the column's cards, before and after
    from_rank: int
    to_rank: int
    #: false when the card was already there (nothing written, no history line)
    changed: bool = False
    #: the column's card ids in their new order (archived cards left out)
    order: list[str] = Field(default_factory=list)


class ProjectOnHoldOut(Schema):
    """A project on hold, for the board's strip and the card (NGK-245, OH6)."""

    id: str
    key: str
    name: str
    since: str | None = None
    reason: str | None = None


class BoardViewOut(Schema):
    """``GET /boards/{id}/view`` — everything one board render needs."""

    board: BoardOut
    segment: SegmentQuery = "unified"
    groups: list[GroupOut] = Field(default_factory=list)
    columns: list[ColumnOut] = Field(default_factory=list)
    cards: list[CardOut] = Field(default_factory=list)
    wip: WipStatusOut
    commitment_column_id: str | None = None
    delivery_column_id: str | None = None
    total_cards: int = 0
    generated_at: str | None = None
    #: NGK-245: the projects on hold with cards on this board; those cards do not move.
    projects_on_hold: list[ProjectOnHoldOut] = Field(default_factory=list)


class BoardVersionOut(Schema):
    """``GET /boards/{id}/version`` — a fingerprint of everything the board screens show.

    The screens poll it every few seconds and reload the board (and the open card) only
    when it changes, so a move made elsewhere shows up without a page reload.
    """

    version: str
    checked_at: str


# ---------------------------------------------------------------------------
# projects & demands
# ---------------------------------------------------------------------------


class ForecastHealthBadge(Schema):
    """NGK-151 (SP3, SP4): the project's badge. ``band`` is empty while switched off or
    not computed yet."""

    enabled: bool = True
    band: Literal["green", "yellow", "red", "no_data"] | None = None
    chance: float | None = None
    p85_date: str | None = None
    target_date: str | None = None
    open_count: int | None = None
    start_date: str | None = None
    computed_at: str | None = None


class ProjectOut(Schema):
    id: str
    name: str
    key: str
    color: str | None = None
    description: str | None = None
    status: ProjectStatus = "active"
    owner_id: str | None = None
    owner_name: str | None = None
    started_at: str | None = None
    target_date: str | None = None
    created_at: str | None = None
    archived: bool = False
    #: GJ-1: the client, and where to open a project kept by another service (None: kept here).
    client_name: str | None = None
    external_url: str | None = None
    managed_elsewhere: bool = False
    #: NGK-245 (OH6): since when and why it is on hold; the date is empty when nobody
    #: recorded it (on hold before ng_0027).
    on_hold_since: str | None = None
    on_hold_reason: str | None = None
    card_count: int | None = None
    sealed_count: int | None = None
    opened_count: int | None = None
    delivered_count: int | None = None
    in_flight_count: int | None = None
    #: NGK-151 (SP4): the forecast health badge; ``None`` when the flag is off or the
    #: project has no target date or is not active nor in discovery.
    forecast_health: ForecastHealthBadge | None = None


class ProjectCreate(Schema):
    name: NonEmptyStr
    key: Annotated[
        str, StringConstraints(strip_whitespace=True, to_upper=True, min_length=2, max_length=8)
    ]
    color: HexColor | None = None
    description: str | None = None
    status: ProjectStatus = "active"
    owner_id: str | None = None
    started_at: DayText | None = None
    target_date: DayText | None = None
    #: NGK-245 (OH6): optional, kept only while the project is on hold.
    on_hold_reason: str | None = Field(default=None, max_length=300)
    #: NGK-149: the phase it is born in (id or key) and why it passes the phase's limit; read
    #: only while the portfolio is on.
    phase_id: str | None = Field(default=None, max_length=40)
    phase_reason: str | None = Field(default=None, max_length=500)


class ProjectUpdate(Schema):
    name: NonEmptyStr | None = None
    color: HexColor | None = None
    description: str | None = None
    status: ProjectStatus | None = None
    owner_id: str | None = None
    started_at: DayText | None = None
    target_date: DayText | None = None
    archived: bool | None = None
    #: NGK-245 (OH6): optional, kept only while the project is on hold.
    on_hold_reason: str | None = Field(default=None, max_length=300)
    #: NGK-149: why the status changes, when the portfolio is on and the phase asks for it.
    phase_reason: str | None = Field(default=None, max_length=500)


class ProjectDetailOut(ProjectOut):
    """Project plus its demand roll-up by envelope state."""

    demands: dict[str, int] = Field(default_factory=dict)
    cards: list[CardOut] = Field(default_factory=list)


class DemandCreate(Schema):
    """A sealed-envelope demand (SPEC §5, ``POST /projects/{id}/demands``)."""

    title: NonEmptyStr
    board_id: str | None = None
    description: str | None = None
    requester: str | None = Field(default=None, max_length=200)
    service_class: ServiceClass = "standard"
    #: Empty: the product's first card type.
    value_area: ValueArea | None = None
    demand_type: DemandType = "value"
    size: CardSize | None = None
    due_date: DayText | None = None
    tags: list[str] = Field(default_factory=list)
    custom_fields: dict[str, Any] = Field(default_factory=dict)
    sealed: bool = True


# ---------------------------------------------------------------------------
# metrics
# ---------------------------------------------------------------------------


class MetricValue(OpenSchema):
    """The uniform KPI envelope required by SPEC §7.1."""

    value: float | int | None = None
    unit: str = "count"
    trend_pct: float | None = None
    sample_size: int = 0
    previous_value: float | int | None = None
    low_confidence: bool = False
    label: str | None = None
    description: str | None = None


class SummaryOut(OpenSchema):
    """``/metrics/summary`` — a named bag of :class:`MetricValue` plus context."""

    board_id: str
    from_: str | None = Field(default=None, alias="from")
    to: str | None = None
    metrics: dict[str, MetricValue] = Field(default_factory=dict)
    percentiles: dict[str, float] = Field(default_factory=dict)
    filters: dict[str, Any] = Field(default_factory=dict)
    generated_at: str | None = None


class SeriesPoint(OpenSchema):
    x: Any = None
    y: Any = None
    label: str | None = None


class Series(OpenSchema):
    key: str
    label: str | None = None
    color: str | None = None
    points: list[SeriesPoint] = Field(default_factory=list)


class SeriesOut(OpenSchema):
    """Generic chart payload: CFD, scatter, throughput, aging, histogram…"""

    board_id: str
    kind: str
    series: list[Series] = Field(default_factory=list)
    categories: list[Any] = Field(default_factory=list)
    percentiles: dict[str, float] = Field(default_factory=dict)
    x_label: str | None = None
    y_label: str | None = None
    unit: str | None = None
    sample_size: int = 0
    low_confidence: bool = False
    meta: dict[str, Any] = Field(default_factory=dict)
    generated_at: str | None = None


class KmmMetric(OpenSchema):
    key: str
    label: str
    available: bool = False
    value: Any = None
    why: str | None = None


class KmmLevel(OpenSchema):
    level: str
    name: str
    focus: str
    metrics: list[KmmMetric] = Field(default_factory=list)
    readiness_pct: float = 0.0


class KmmOut(OpenSchema):
    board_id: str
    levels: list[KmmLevel] = Field(default_factory=list)
    current_level: str | None = None
    overall_readiness_pct: float = 0.0
    generated_at: str | None = None


# ---------------------------------------------------------------------------
# simulator
# ---------------------------------------------------------------------------


class SimBoardCreate(Schema):
    name: NonEmptyStr
    source_board_id: str | None = None
    template: Literal["default", "blank", "simple"] | None = None
    copy_cards: bool = False


class SimGenerateRequest(Schema):
    """Synthetic demand generation (SPEC §8.2) — deterministic given ``seed``."""

    weeks: Annotated[int, Field(ge=1, le=104)] = 12
    #: mean arrivals per week
    arrival_rate: Annotated[float, Field(gt=0, le=200)] = 8.0
    class_mix: dict[str, float] = Field(
        default_factory=lambda: {
            "expedite": 0.08,
            "standard": 0.70,
            "fixed_date": 0.12,
            "intangible": 0.10,
        }
    )
    seed: int = 20260816
    #: optional per-column WIP maxima applied before the replay
    wip_limits: dict[str, int] = Field(default_factory=dict)
    reset: bool = True


class SimRunCreate(Schema):
    board_id: str
    kind: SimulationKind
    name: str | None = None
    params: dict[str, Any] = Field(default_factory=dict)


class SimRunOut(OpenSchema):
    id: str
    board_id: str
    name: str
    kind: SimulationKind
    params: dict[str, Any] = Field(default_factory=dict)
    results: dict[str, Any] = Field(default_factory=dict)
    created_at: str | None = None
    created_by: str | None = None
    created_by_name: str | None = None


class SimCompareRequest(Schema):
    run_ids: list[str] = Field(min_length=2, max_length=8)
    #: The run every delta is measured against (default: the first of ``run_ids``).
    baseline_run_id: str | None = None


class SimCompareOut(OpenSchema):
    runs: list[SimRunOut] = Field(default_factory=list)
    metrics: list[str] = Field(default_factory=list)
    rows: list[dict[str, Any]] = Field(default_factory=list)
    deltas: dict[str, Any] = Field(default_factory=dict)
    verdict: str | None = None
    baseline_run_id: str | None = None
