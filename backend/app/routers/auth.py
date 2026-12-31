"""Authentication and identity — ``/api/v1/auth``.

Three endpoints back the whole session lifecycle:

``POST /auth/login``
    Email + password against the PBKDF2 hash in ``users.password_hash``. On
    success it stamps ``users.last_login_at``, transparently upgrades a stale
    hash to the current iteration count, and returns a signed HS256 token.

``POST /auth/refresh``
    Trades a still-valid token for a fresh one so a working session never expires
    mid-flow. The database — not the old token — decides the role that is minted.

``GET /auth/me``
    The caller's user row plus the SPEC §4 capability matrix for their role and
    the currently effective feature flags, so the shell can gate its navigation
    in a single request after boot.

**Enumeration resistance.** Every credential failure — unknown email, wrong
password — answers with the same ``401 invalid_credentials`` body, and an unknown
email still pays for one PBKDF2 verification against a dummy hash so the response
time does not betray which addresses exist. Account-state failures (deactivated
account, the non-interactive ``system`` identity) are only reported *after* the
password has been verified, so they cannot be used as an oracle either.

**Brute-force resistance.** Failures are counted per email address in memory. The
fifth failure inside the sliding window locks that address for 30 seconds and
every further failure doubles the lockout up to 15 minutes; a successful login
clears the record. The state is process-local on purpose: this product ships as a
single uvicorn process against one sqlite file, and a table write per failed
password would be a free denial-of-service vector.
"""

from __future__ import annotations

import threading
import time
from dataclasses import dataclass
from typing import Annotated, Any, Literal

from fastapi import APIRouter, Depends, Request, status
from pydantic import BaseModel, ConfigDict, Field, StringConstraints, field_validator
from sqlalchemy import func, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from .. import suite, texts
from ..config import (
    NON_INTERACTIVE_ROLES,
    ROLE_CAPABILITIES,
    ROLE_DESCRIPTIONS,
    ROLE_LABELS,
)
from ..deps import (
    CurrentUser,
    effective_flags,
    get_current_user,
    get_session,
    token_ttl,
    touch_last_login,
)
from ..errors import ApiError, BadRequest, Forbidden, Unauthorized
from ..models import User, as_dict
from ..schemas import ApiErrorBody, LoginRequest, TokenResponse, UserOut
from ..security import encode_token, hash_password, needs_rehash, verify_password

__all__ = ["MeOut", "login_throttle_state", "reset_login_throttle", "router"]

router = APIRouter(prefix="/auth", tags=["auth"])

#: Public error shapes for the OpenAPI document (the frontend switches on ``code``).
_AUTH_RESPONSES: dict[int | str, dict[str, Any]] = {
    401: {"model": ApiErrorBody, "description": "Invalid or missing credentials"},
    403: {"model": ApiErrorBody, "description": "Account disabled or non-interactive"},
    429: {"model": ApiErrorBody, "description": "Too many failed attempts"},
}


# ---------------------------------------------------------------------------
# response models
# ---------------------------------------------------------------------------


#: The parameters a saved card list keeps (the query of ``GET /reports/card_list``).
SAVED_LIST_PARAMS = frozenset(
    {
        "period",
        "date",
        "from",
        "to",
        "board_id",
        "project_id",
        "column_id",
        "client",
        "service_class",
        "tag",
        "date_field",
        "fields",
    }
)
#: How many card lists a person keeps (decision R39).
MAX_SAVED_LISTS = 20
#: NGK-142 (MT8): how many metrics panels a person pins, and how many subjects they collapse
MAX_METRICS_PINS = 40
#: a panel or subject of the metrics page, as the screen names it (``cfd``, ``tempo``)
METRICS_SLUG = r"^[a-z0-9][a-z0-9-]{0,39}$"
MetricsSlug = Annotated[str, StringConstraints(pattern=METRICS_SLUG)]


class SavedCardList(BaseModel):
    """A named filter of the free card list (REP-07, R39): the filters and chosen columns."""

    model_config = ConfigDict(extra="forbid")

    name: str = Field(min_length=1, max_length=80)
    params: dict[str, str] = Field(default_factory=dict)

    @field_validator("name")
    @classmethod
    def _name(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("the name is empty")
        return value.strip()

    @field_validator("params")
    @classmethod
    def _params(cls, value: dict[str, str]) -> dict[str, str]:
        unknown = sorted(set(value) - SAVED_LIST_PARAMS)
        if unknown:
            raise ValueError(f"unknown parameters: {', '.join(unknown)}")
        if any(len(v) > 2000 for v in value.values()):
            raise ValueError("a parameter is too long")
        return value


class Preferences(BaseModel):
    """Screen preferences of the person, on every device (18/10/2026)."""

    #: the board tools: a collapsible bar above the board, or a floating panel
    board_toolbar: Literal["bar", "panel"] = "bar"
    #: the class-of-service mark on cards when the board has no lanes (NGK-129,
    #: 29/11/2026): a badge with the name, or an icon with a tooltip
    class_mark: Literal["badge", "icon"] = "badge"
    #: the saved filters of the free card list (REP-07, NGK-122, decision R39)
    saved_card_lists: list[SavedCardList] = Field(default_factory=list)
    #: the metrics panels the person pinned, in order (NGK-142, MT8): "My panels" at the
    #: top of the index, on every device
    metrics_pins: list[str] = Field(default_factory=list)
    #: the metrics subjects the person collapsed (NGK-142): the rest open
    metrics_collapsed: list[str] = Field(default_factory=list)


class PreferencesPatch(BaseModel):
    board_toolbar: Literal["bar", "panel"] | None = None
    class_mark: Literal["badge", "icon"] | None = None
    #: the whole list, replacing the one kept (``[]`` clears it)
    saved_card_lists: list[SavedCardList] | None = Field(default=None, max_length=MAX_SAVED_LISTS)
    #: NGK-142: the whole list each time (``[]`` clears it); repeated names are dropped
    metrics_pins: list[MetricsSlug] | None = Field(default=None, max_length=MAX_METRICS_PINS)
    metrics_collapsed: list[MetricsSlug] | None = Field(default=None, max_length=MAX_METRICS_PINS)

    @field_validator("metrics_pins", "metrics_collapsed")
    @classmethod
    def _no_repeats(cls, value: list[str] | None) -> list[str] | None:
        return None if value is None else list(dict.fromkeys(value))

    @field_validator("saved_card_lists")
    @classmethod
    def _unique_names(cls, value: list[SavedCardList] | None) -> list[SavedCardList] | None:
        names = [item.name.casefold() for item in value or []]
        if len(names) != len(set(names)):
            raise ValueError("two saved lists have the same name")
        return value


class MeOut(UserOut):
    """``GET /auth/me`` — the user plus everything the shell needs to render nav."""

    role_label: str
    role_description: str
    #: capability -> whether this role holds it (SPEC §4)
    capabilities: dict[str, bool]
    #: the capabilities this role actually holds, for terse checks in the UI
    granted: list[str]
    #: ``{flag_key: bool}`` — enabled *and* unlocked by the active plan (SPEC §3)
    flags: dict[str, bool]
    #: seconds until the presented token expires
    expires_in: int
    #: the language of the screens: the person's choice, else the default of the way in
    locale: str
    #: what the person chose (``None``: following the default)
    locale_chosen: str | None = None
    #: screen preferences, with the defaults filled in (18/10/2026)
    preferences: Preferences
    #: ``pampufa`` (platform sign-in) or ``local``
    via: str
    #: the product this request acts on
    product_id: str
    #: the suite's password vault, for whoever may use it (NCI-113)
    passwords_url: str | None = None


class MePatch(BaseModel):
    """``PATCH /auth/me`` — the person's own preferences; only the fields sent change."""

    #: ``None`` goes back to the default of the way in
    locale: Literal["pt-BR", "en"] | None = None
    preferences: PreferencesPatch | None = None


# ---------------------------------------------------------------------------
# brute-force throttle
# ---------------------------------------------------------------------------

#: failures tolerated before the first lockout kicks in
MAX_FAILURES = 5
#: lockout applied at ``MAX_FAILURES``; doubles per further failure
BASE_LOCKOUT_SECONDS = 30
MAX_LOCKOUT_SECONDS = 15 * 60
#: a run of failures older than this is forgotten
FAILURE_WINDOW_SECONDS = 15 * 60


@dataclass(slots=True)
class _Attempts:
    failures: int = 0
    last_failure: float = 0.0
    locked_until: float = 0.0


_attempts: dict[str, _Attempts] = {}
_attempts_lock = threading.Lock()

_DUMMY_PASSWORD = "nagare-timing-equaliser"
_dummy_hash_cache: str | None = None


def _dummy_hash() -> str:
    """A real PBKDF2 hash used to burn the same CPU for unknown addresses."""
    global _dummy_hash_cache
    if _dummy_hash_cache is None:
        _dummy_hash_cache = hash_password(_DUMMY_PASSWORD)
    return _dummy_hash_cache


def throttle_key(email: str, client_ip: str | None) -> str:
    """Failures count per address *and* client: someone typing the master's e-mail from
    elsewhere cannot lock the master out of their own machine (auditoria 09/11/2026).

    Behind a proxy that hides the client (every request from one IP), it degrades to
    the old per-address lockout.
    """
    return f"{email}|{client_ip or '-'}"


def _prune(now: float) -> None:
    """Drop records whose window has elapsed (called under the lock)."""
    stale = [
        key
        for key, record in _attempts.items()
        if record.locked_until <= now and now - record.last_failure > FAILURE_WINDOW_SECONDS
    ]
    for key in stale:
        del _attempts[key]


def _assert_not_locked(email: str) -> None:
    """Raise 429 while ``email`` (a :func:`throttle_key`) is inside a lockout window."""
    now = time.monotonic()
    with _attempts_lock:
        _prune(now)
        record = _attempts.get(email)
        if record is None or record.locked_until <= now:
            return
        retry_after = int(record.locked_until - now) + 1
    raise ApiError(
        "too_many_login_attempts",
        "Too many failed sign-in attempts. Try again shortly.",
        status=429,
        details={"retry_after_seconds": retry_after},
    )


def _register_failure(email: str) -> None:
    """Count one failed attempt and extend the lockout when the run is long enough."""
    now = time.monotonic()
    with _attempts_lock:
        record = _attempts.get(email)
        if record is None or now - record.last_failure > FAILURE_WINDOW_SECONDS:
            record = _Attempts()
            _attempts[email] = record
        record.failures += 1
        record.last_failure = now
        if record.failures >= MAX_FAILURES:
            steps = record.failures - MAX_FAILURES
            lockout = min(BASE_LOCKOUT_SECONDS * (2**steps), MAX_LOCKOUT_SECONDS)
            record.locked_until = now + lockout


def _clear_failures(email: str) -> None:
    with _attempts_lock:
        _attempts.pop(email, None)


def reset_login_throttle(email: str | None = None) -> None:
    """Forget brute-force state for one address, or for all of them.

    Exposed for tests and for an operator who needs to unlock an account without
    restarting the process.
    """
    with _attempts_lock:
        if email is None:
            _attempts.clear()
        else:
            prefix = f"{email.strip().lower()}|"
            for key in [key for key in _attempts if key.startswith(prefix)]:
                del _attempts[key]


def login_throttle_state(email: str) -> dict[str, Any]:
    """Introspect the throttle for one address, worst client first (diagnostics, tests)."""
    now = time.monotonic()
    prefix = f"{email.strip().lower()}|"
    with _attempts_lock:
        records = [record for key, record in _attempts.items() if key.startswith(prefix)]
        record = max(records, key=lambda r: (r.locked_until, r.failures), default=None)
        if record is None:
            return {"failures": 0, "locked": False, "retry_after_seconds": 0}
        return {
            "failures": record.failures,
            "locked": record.locked_until > now,
            "retry_after_seconds": max(0, int(record.locked_until - now)),
        }


# ---------------------------------------------------------------------------
# helpers
# ---------------------------------------------------------------------------


def _public_user(row: dict[str, Any]) -> dict[str, Any]:
    """A user row without its password hash, with sqlite integers coerced."""
    return {
        "id": row["id"],
        "email": row["email"],
        "name": row["name"],
        "role": row["role"],
        "is_active": bool(row["is_active"]),
        "created_at": row.get("created_at"),
        "last_login_at": row.get("last_login_at"),
    }


def _capabilities_for(role: str) -> dict[str, bool]:
    """The SPEC §4 matrix row for ``role`` as ``{capability: bool}``."""
    return {name: role in roles for name, roles in ROLE_CAPABILITIES.items()}


def _issue(row: dict[str, Any]) -> dict[str, Any]:
    """Mint a token response for an authenticated user row."""
    ttl = token_ttl()
    return {
        "access_token": encode_token(sub=row["id"], role=row["role"], ttl_seconds=ttl),
        "token_type": "bearer",
        "expires_in": ttl,
        "user": _public_user(row),
    }


def _assert_interactive(row: dict[str, Any]) -> None:
    """Enforce the two account-state rules that block a UI session.

    Deliberately called *after* the password check: an attacker must already hold
    valid credentials before the API will confirm that an address is disabled or
    belongs to the integration identity.
    """
    if row["role"] in NON_INTERACTIVE_ROLES:
        raise Forbidden(
            "The system identity is for API and MCP access only and cannot sign in.",
            code="interactive_login_denied",
            details={"role": row["role"]},
        )
    if not row["is_active"]:
        raise Forbidden(
            "This account has been deactivated. Ask an administrator to restore it.",
            code="account_disabled",
            details={"email": row["email"]},
        )


# ---------------------------------------------------------------------------
# endpoints
# ---------------------------------------------------------------------------


@router.post(
    "/login",
    response_model=TokenResponse,
    responses=_AUTH_RESPONSES,
    summary="Exchange email and password for an access token",
)
async def login(
    payload: LoginRequest,
    request: Request,
    s: AsyncSession = Depends(get_session),
) -> dict[str, Any]:
    """Authenticate a human user and return a bearer token plus their profile."""
    email = payload.email.strip().lower()
    key = throttle_key(email, request.client.host if request.client else None)
    _assert_not_locked(key)

    row = as_dict(await s.scalar(select(User).where(func.lower(User.email) == email)))
    hashed = row["password_hash"] if row else None
    # An unknown e-mail and an account that only signs in through the Pampufa (no
    # hash) burn the same PBKDF2 as a real check, so the answer time tells nothing.
    if not verify_password(payload.password, hashed or _dummy_hash()) or not hashed:
        _register_failure(key)
        raise Unauthorized(
            "Email or password is incorrect.",
            code="invalid_credentials",
            details={"email": email},
        )

    # The credentials are good; from here on failures describe account state.
    _clear_failures(key)
    _assert_interactive(row)

    # Opportunistic upgrade: raising `pbkdf2_iterations` re-hashes on next login
    # instead of forcing a password reset.
    if needs_rehash(row["password_hash"]):
        await s.execute(
            update(User)
            .where(User.id == row["id"])
            .values(password_hash=hash_password(payload.password))
        )

    row["last_login_at"] = await touch_last_login(s, row["id"])
    await s.commit()
    response = _issue(row)
    response["user"]["last_login_at"] = row["last_login_at"]
    # The client address is logged by uvicorn; keeping it out of the body avoids
    # echoing anything an attacker controls back to the browser.
    _ = request.client
    return response


@router.post(
    "/refresh",
    response_model=TokenResponse,
    responses=_AUTH_RESPONSES,
    summary="Trade a valid token for a fresh one",
)
async def refresh(
    user: CurrentUser = Depends(get_current_user),
    s: AsyncSession = Depends(get_session),
) -> dict[str, Any]:
    """Re-mint a token from the *database* row, so a role change lands at once.

    Only for the local login: a Pampufa token is renewed by the Pampufa (its roles and
    product come from there), so it is never traded for a local one.
    """
    if user.get("via") == "pampufa":
        raise BadRequest(
            "A Pampufa token is renewed by the Pampufa, not by the Nagare.",
            code="refresh_through_pampufa",
        )
    row = as_dict(await s.get(User, user["id"]))
    if row is None:  # pragma: no cover - get_current_user already loaded it
        raise Unauthorized("The account for this token no longer exists.", code="unknown_subject")
    _assert_interactive(row)
    return _issue(row)


@router.get(
    "/me",
    response_model=MeOut,
    responses={401: _AUTH_RESPONSES[401], 403: _AUTH_RESPONSES[403]},
    summary="The signed-in user, their capabilities and the effective flags",
)
async def me(
    user: CurrentUser = Depends(get_current_user),
    s: AsyncSession = Depends(get_session),
) -> dict[str, Any]:
    """Everything the shell needs to draw itself for this identity."""
    return await _me(s, user)


@router.patch(
    "/me",
    response_model=MeOut,
    summary="Change the signed-in person's preferences (language, board tools)",
)
async def update_me(
    payload: MePatch,
    user: CurrentUser = Depends(get_current_user),
    s: AsyncSession = Depends(get_session),
) -> dict[str, Any]:
    """The choice is the person's, on every device (decision of 17/10/2026)."""
    if user["role"] == "system":
        raise Forbidden("A service identity has no preferences.", code="system_has_no_preferences")
    changes: dict[str, Any] = {}
    if "locale" in payload.model_fields_set:
        changes["locale"] = payload.locale
    if payload.preferences is not None:
        current = dict(user.get("preferences") or {})
        for key, value in payload.preferences.model_dump(exclude_unset=True).items():
            if value is None:
                current.pop(key, None)
            else:
                current[key] = value
        changes["preferences"] = current
    if changes:
        await s.execute(update(User).where(User.id == user["id"]).values(**changes))
        await s.commit()
    return await _me(s, {**user, **changes})


def default_locale(via: str) -> str:
    """Portuguese through the Pampufa, English on the Nagare's own login (N2)."""
    return texts.default_locale(via)


async def _me(s: AsyncSession, user: CurrentUser) -> dict[str, Any]:
    role = str(user["role"])
    capabilities = _capabilities_for(role)
    via = str(user.get("via") or "local")
    chosen = user.get("locale")
    tools = {t["id"]: t["url"] for t in await suite.tools_for(s, {**user, "via": via})}
    return {
        **_public_user(dict(user)),
        "role_label": ROLE_LABELS.get(role, role.title()),
        "role_description": ROLE_DESCRIPTIONS.get(role, ""),
        "capabilities": capabilities,
        "granted": [name for name, held in capabilities.items() if held],
        "flags": await effective_flags(s),
        "expires_in": token_ttl(),
        "locale": texts.effective_locale(chosen, via),
        "locale_chosen": chosen,
        "preferences": Preferences(**(user.get("preferences") or {})).model_dump(),
        "via": via,
        "product_id": str(user.get("product_id") or ""),
        # The vault only takes the Nagare's own sign-in, never the platform's; switched off
        # in Admin › Integrações, the link goes with it (NGK-251).
        "passwords_url": tools.get("passwords"),
    }


@router.get(
    "/capabilities",
    response_model=dict[str, bool],
    status_code=status.HTTP_200_OK,
    summary="Capability matrix row for the signed-in role",
)
async def my_capabilities(user: CurrentUser = Depends(get_current_user)) -> dict[str, bool]:
    """The caller's own SPEC §4 matrix row — a cheap poll for optimistic UI."""
    return _capabilities_for(str(user["role"]))
