"""The AI base (NGK-189): settings, guards, the call and its bookkeeping (IA1 to IA8).

Every AI function goes through :func:`run`, which:

1. checks the ``ai`` flag of the product (Enterprise; add-on for Team and Business), that
   the provider is set up (no key, no AI: PR7) and that the function is switched on;
2. checks the person's requests today (IA5, 50 by default, in the product's time zone) and
   the month's caps in dollars and in tokens (IA6, IA19);
3. calls the provider with the function's model (IA3) and records the call in ``ai_usage``
   (who, function, model, tokens, estimated cost), also when it fails;
4. warns the master and the administrators in the bell at 70% of a cap and when a cap is
   reached (once each a month); at the cap the AI is off until the next month.
"""

from __future__ import annotations

from collections.abc import Callable
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from .. import texts
from ..config import settings
from ..db import iso, utcnow
from ..deps import check_flag
from ..errors import ApiError, BadRequest, Conflict
from ..models import PRODUCT_STANDALONE, AiSettings, AiUsage, Notification, User, as_dict
from ..settings import zone
from ..tenancy import current_product
from ..texts import _
from .catalog import (
    DEFAULT_DAILY_LIMIT,
    DEFAULT_WEEKLY,
    FUNCTION_BY_KEY,
    FUNCTION_KEYS,
    FUNCTIONS,
    PROVIDERS,
    default_model,
    price_of,
)
from .keys import KeyUnreadable, open_key, seal_key
from .providers import AiCall, AiProviderError, AiReply, Provider, build_provider

__all__ = [
    "ADMIN_ROLES",
    "FLAG",
    "WARN_AT",
    "config",
    "function_on",
    "model_for",
    "month_totals",
    "provider_factory",
    "ready",
    "run",
    "save",
    "status",
    "test_connection",
    "view",
]

FLAG = "ai"
ADMIN_ROLES = ("master", "administrator")
#: IA6: the bell warns at 70% of a cap.
WARN_AT = 0.7
KIND_WARN = "ai_cap_warning"
KIND_CAP = "ai_cap_reached"

#: Builds the provider; tests swap it for a double.
provider_factory: Callable[[str, str | None, str | None], Provider] = build_provider

#: The HTTP status of each provider failure.
_STATUS = {"refused": 422, "truncated": 422, "bad_output": 502}


def _product() -> str:
    return current_product() or PRODUCT_STANDALONE


async def _row(s: AsyncSession, product: str | None = None) -> AiSettings | None:
    return await s.get(AiSettings, product or _product())


async def config(s: AsyncSession, product: str | None = None) -> dict[str, Any]:
    """The product's settings with the defaults filled in (the key still ciphered)."""
    row = as_dict(await _row(s, product)) or {}
    return {
        "product_id": product or _product(),
        "provider": row.get("provider") or "anthropic",
        "base_url": row.get("base_url"),
        "api_key_cipher": row.get("api_key_cipher"),
        "api_key_set_at": row.get("api_key_set_at"),
        "default_model": row.get("default_model"),
        "models": dict(row.get("models") or {}),
        "functions": dict(row.get("functions") or {}),
        "include_comments": row.get("include_comments", True) is not False,
        "daily_limit": int(row.get("daily_limit") or DEFAULT_DAILY_LIMIT),
        "monthly_cap_usd": row.get("monthly_cap_usd"),
        "monthly_cap_tokens": row.get("monthly_cap_tokens"),
        "prices": dict(row.get("prices") or {}),
        "weekly": {**DEFAULT_WEEKLY, **(row.get("weekly") or {})},
        "notices": dict(row.get("notices") or {}),
        "updated_at": row.get("updated_at"),
    }


def function_on(cfg: dict[str, Any], key: str) -> bool:
    """IA14: the ones a person asks for are born on; the automatic ones, off."""
    own = cfg["functions"].get(key)
    if own is None:
        return not FUNCTION_BY_KEY[key]["automatic"]
    return bool(own)


def model_for(cfg: dict[str, Any], key: str) -> str:
    return cfg["models"].get(key) or default_model(cfg["provider"], key, cfg["default_model"])


def configured(cfg: dict[str, Any]) -> bool:
    """No key, no AI (PR7). A local server (Ollama, LM Studio) needs no key, but an address
    and a model."""
    if cfg["provider"] == "fake":
        return settings.is_dev
    if cfg["provider"] == "anthropic":
        return bool(cfg["api_key_cipher"])
    return bool(cfg["base_url"]) and all(model_for(cfg, k) for k in FUNCTION_KEYS)


def view(cfg: dict[str, Any]) -> dict[str, Any]:
    """What the settings screen sees: never the key (IA2), only whether there is one."""
    return {
        "product_id": cfg["product_id"],
        "provider": cfg["provider"],
        "providers": [p for p in PROVIDERS if p != "fake" or settings.is_dev],
        "base_url": cfg["base_url"],
        "has_key": bool(cfg["api_key_cipher"]),
        "key_set_at": cfg["api_key_set_at"],
        "configured": configured(cfg),
        "default_model": cfg["default_model"],
        "include_comments": cfg["include_comments"],
        "daily_limit": cfg["daily_limit"],
        "monthly_cap_usd": cfg["monthly_cap_usd"],
        "monthly_cap_tokens": cfg["monthly_cap_tokens"],
        "prices": cfg["prices"],
        "weekly": cfg["weekly"],
        "functions": [
            {
                "key": f["key"],
                "card": f["card"],
                "automatic": f["automatic"],
                "enabled": function_on(cfg, f["key"]),
                "model": model_for(cfg, f["key"]),
                "own_model": cfg["models"].get(f["key"]),
                "default_model": default_model(cfg["provider"], f["key"], cfg["default_model"]),
                "sends": [
                    item
                    for item in f["sends"]
                    if item != "card_comments" or cfg["include_comments"]
                ],
                "price_known": price_of(model_for(cfg, f["key"]), cfg["prices"]) is not None,
            }
            for f in FUNCTIONS
        ],
        "updated_at": cfg["updated_at"],
    }


def _number(value: Any, field: str, *, integer: bool = False, minimum: float = 0) -> Any:
    if value is None or value == "":
        return None
    try:
        number = int(value) if integer else float(value)
    except (TypeError, ValueError) as exc:
        raise BadRequest(f"{field} must be a number.", code="invalid_field") from exc
    if number < minimum:
        raise BadRequest(f"{field} must be at least {minimum}.", code="invalid_field")
    return number


async def save(s: AsyncSession, user: dict[str, Any], patch: dict[str, Any]) -> dict[str, Any]:
    """Apply what the administrator changed. ``api_key`` is write-only; an empty
    ``api_key`` keeps the stored one and ``clear_key`` drops it."""
    product = _product()
    row = await _row(s, product)
    if row is None:
        row = AiSettings(
            product_id=product,
            provider="anthropic",
            models={},
            functions={},
            prices={},
            weekly={},
            notices={},
            include_comments=True,
            daily_limit=DEFAULT_DAILY_LIMIT,
            updated_at=utcnow(),
        )
        s.add(row)
    if "provider" in patch and patch["provider"] is not None:
        provider = str(patch["provider"])
        if provider not in PROVIDERS or (provider == "fake" and not settings.is_dev):
            raise BadRequest("Unknown AI provider.", code="invalid_ai_provider")
        if provider != row.provider:
            # Another provider: the models of the old one make no sense there.
            row.models = {}
        row.provider = provider
    if "base_url" in patch:
        url = (patch["base_url"] or "").strip() or None
        if url and not url.startswith(("http://", "https://")):
            raise BadRequest(
                "The address must start with http:// or https://.", code="invalid_field"
            )
        row.base_url = url
    if patch.get("clear_key"):
        row.api_key_cipher = None
        row.api_key_set_at = None
    key = (patch.get("api_key") or "").strip()
    if key:
        row.api_key_cipher = seal_key(key)
        row.api_key_set_at = utcnow()
    if "default_model" in patch:
        row.default_model = (patch["default_model"] or "").strip() or None
    if patch.get("models") is not None:
        models = dict(row.models or {})
        for name, model in dict(patch["models"]).items():
            if name not in FUNCTION_BY_KEY:
                raise BadRequest(f"Unknown AI function {name}.", code="invalid_ai_function")
            if model and str(model).strip():
                models[name] = str(model).strip()[:120]
            else:
                models.pop(name, None)
        row.models = models
    if patch.get("functions") is not None:
        switches = dict(row.functions or {})
        for name, on in dict(patch["functions"]).items():
            if name not in FUNCTION_BY_KEY:
                raise BadRequest(f"Unknown AI function {name}.", code="invalid_ai_function")
            switches[name] = bool(on)
        row.functions = switches
    if "include_comments" in patch and patch["include_comments"] is not None:
        row.include_comments = bool(patch["include_comments"])
    if "daily_limit" in patch and patch["daily_limit"] is not None:
        row.daily_limit = int(_number(patch["daily_limit"], "daily_limit", integer=True, minimum=1))
    if "monthly_cap_usd" in patch:
        row.monthly_cap_usd = _number(patch["monthly_cap_usd"], "monthly_cap_usd")
    if "monthly_cap_tokens" in patch:
        row.monthly_cap_tokens = _number(
            patch["monthly_cap_tokens"], "monthly_cap_tokens", integer=True
        )
    if patch.get("prices") is not None:
        prices: dict[str, Any] = {}
        for model, price in dict(patch["prices"]).items():
            if not isinstance(price, dict):
                continue
            prices[str(model)[:120]] = {
                "input": _number(price.get("input"), "price") or 0.0,
                "output": _number(price.get("output"), "price") or 0.0,
            }
        row.prices = prices
    if patch.get("weekly") is not None:
        weekly = dict(patch["weekly"])
        weekday = _number(weekly.get("weekday", 0), "weekday", integer=True)
        hour = _number(weekly.get("hour", 8), "hour", integer=True)
        if not (0 <= (weekday or 0) <= 6 and 0 <= (hour or 0) <= 23):
            raise BadRequest("Weekday 0 to 6 and hour 0 to 23.", code="invalid_field")
        row.weekly = {"weekday": weekday or 0, "hour": hour or 0}
    if any(k in patch for k in ("monthly_cap_usd", "monthly_cap_tokens")):
        # A new cap: this month may warn again against it.
        row.notices = {
            k: v for k, v in (row.notices or {}).items() if k not in ("warned", "capped")
        }
    row.updated_at = utcnow()
    row.updated_by = user.get("id")
    await s.flush()
    return await config(s, product)


# --- windows and totals ------------------------------------------------------


async def _bounds(s: AsyncSession) -> tuple[str, str, str]:
    """(start of today, start of the month, ``YYYY-MM``) in the product's time zone."""
    tz = await s.run_sync(zone)
    now = datetime.now(tz)
    day = now.replace(hour=0, minute=0, second=0, microsecond=0)
    month = day.replace(day=1)
    return iso(day.astimezone(UTC)), iso(month.astimezone(UTC)), now.strftime("%Y-%m")


async def used_today(s: AsyncSession, user_id: str) -> int:
    day, _month, _label = await _bounds(s)
    return int(
        await s.scalar(
            select(func.count(AiUsage.id)).where(
                AiUsage.product_id == _product(),
                AiUsage.user_id == user_id,
                AiUsage.created_at >= day,
            )
        )
        or 0
    )


async def month_totals(s: AsyncSession, product: str | None = None) -> dict[str, Any]:
    _day, month, label = await _bounds(s)
    row = (
        await s.execute(
            select(
                func.coalesce(func.sum(AiUsage.input_tokens + AiUsage.output_tokens), 0),
                func.coalesce(func.sum(AiUsage.cost_usd), 0.0),
                func.count(AiUsage.id),
            ).where(AiUsage.product_id == (product or _product()), AiUsage.created_at >= month)
        )
    ).one()
    return {
        "month": label,
        "tokens": int(row[0]),
        "usd": round(float(row[1]), 4),
        "calls": int(row[2]),
    }


def _share(cfg: dict[str, Any], totals: dict[str, Any]) -> float:
    """The largest share of a cap already used (0 without caps)."""
    shares = [0.0]
    if cfg["monthly_cap_usd"]:
        shares.append(totals["usd"] / float(cfg["monthly_cap_usd"]))
    if cfg["monthly_cap_tokens"]:
        shares.append(totals["tokens"] / float(cfg["monthly_cap_tokens"]))
    return max(shares)


def _cost(
    model: str, reply_tokens: tuple[int, int, int, int], prices: dict[str, Any]
) -> float | None:
    price = price_of(model, prices)
    if price is None:
        return None
    plain, output, read, write = reply_tokens
    per_in, per_out = price
    # Cache reads cost a tenth, cache writes a quarter more (Anthropic's prompt caching).
    return round(
        (plain * per_in + read * per_in * 0.1 + write * per_in * 1.25 + output * per_out) / 1e6, 6
    )


async def status(s: AsyncSession, user: dict[str, Any]) -> dict[str, Any]:
    """What the screens need to show or hide the AI buttons (any signed-in person)."""
    try:
        await check_flag(s, FLAG)
        flag = True
    except ApiError:
        flag = False
    cfg = await config(s)
    totals = await month_totals(s)
    capped = _share(cfg, totals) >= 1
    ready = flag and configured(cfg) and not capped
    used = await used_today(s, user["id"]) if flag else 0
    return {
        "enabled": ready,
        "flag": flag,
        "configured": configured(cfg),
        "capped": capped,
        "functions": [k for k in FUNCTION_KEYS if ready and function_on(cfg, k)],
        "daily_limit": cfg["daily_limit"],
        "used_today": used,
        "remaining_today": max(0, cfg["daily_limit"] - used),
        "include_comments": cfg["include_comments"],
    }


# --- the call ------------------------------------------------------------------


async def _managers(s: AsyncSession) -> list[dict[str, Any]]:
    rows = await s.scalars(select(User).where(User.is_active.is_(True), User.role.in_(ADMIN_ROLES)))
    return [as_dict(u) or {} for u in rows]


async def _warn(s: AsyncSession, cfg: dict[str, Any], totals: dict[str, Any]) -> None:
    """IA6: the bell at 70% and at the cap, once each a month (the standalone Nagare's bell)."""
    share = _share(cfg, totals)
    notices = dict(cfg["notices"])
    month = totals["month"]
    kind = None
    if share >= 1 and notices.get("capped") != month:
        kind, notices["capped"] = KIND_CAP, month
        notices["warned"] = month
    elif share >= WARN_AT and notices.get("warned") != month:
        kind, notices["warned"] = KIND_WARN, month
    if kind is None:
        return
    row = await _row(s, cfg["product_id"])
    if row is not None:
        row.notices = notices
    if cfg["product_id"] != PRODUCT_STANDALONE:
        return
    used = texts.num(round(share * 100))
    usd = texts.num(totals["usd"], 2)
    for person in await _managers(s):
        token = texts.set_locale(texts.effective_locale(person.get("locale"), "local"))
        try:
            if kind == KIND_CAP:
                title = _("The AI reached this month's cap and is off until next month")
            else:
                title = _("The AI used {pct}% of this month's cap", pct=used)
            body = _(
                "Spent this month: US$ {usd} and {tokens} tokens.",
                usd=usd,
                tokens=texts.num(totals["tokens"]),
            )
        finally:
            texts.current_locale.reset(token)
        s.add(
            Notification(
                user_id=person["id"],
                product_id=PRODUCT_STANDALONE,
                kind=kind,
                title=title[:300],
                body=body[:500],
                link="/admin?aba=ia",
                created_at=utcnow(),
            )
        )


async def _record(
    s: AsyncSession,
    cfg: dict[str, Any],
    user_id: str | None,
    function: str,
    model: str,
    tokens: tuple[int, int, int, int],
    *,
    error: str | None = None,
) -> None:
    s.add(
        AiUsage(
            product_id=cfg["product_id"],
            user_id=user_id,
            function=function,
            provider=cfg["provider"],
            model=model,
            input_tokens=tokens[0] + tokens[2] + tokens[3],
            output_tokens=tokens[1],
            cost_usd=_cost(model, tokens, cfg["prices"]),
            ok=error is None,
            error=error,
            created_at=utcnow(),
        )
    )
    await s.flush()
    await _warn(s, cfg, await month_totals(s, cfg["product_id"]))
    await s.commit()


async def ready(s: AsyncSession, function: str, user_id: str | None) -> dict[str, Any]:
    """The guards of :func:`run` without the call (for a function that may skip the call)."""
    await check_flag(s, FLAG)
    cfg = await config(s)
    if not configured(cfg):
        raise Conflict("ai_not_configured", "The AI has no provider key yet.")
    if not function_on(cfg, function):
        raise Conflict(
            "ai_function_off", "This AI function is switched off.", {"function": function}
        )
    if _share(cfg, await month_totals(s)) >= 1:
        raise ApiError("ai_monthly_cap", "The AI reached this month's cap.", status=429)
    if user_id and await used_today(s, user_id) >= cfg["daily_limit"]:
        raise ApiError(
            "ai_daily_limit",
            "You reached today's AI requests; they come back tomorrow.",
            status=429,
            details={"daily_limit": cfg["daily_limit"]},
        )
    return cfg


async def run(
    s: AsyncSession,
    *,
    user: dict[str, Any] | None,
    function: str,
    system: str,
    prompt: str,
    schema: dict[str, Any],
    fake: Callable[[], dict[str, Any]],
    effort: str | None = None,
    max_tokens: int | None = None,
) -> AiReply:
    """Call the provider for ``function`` on behalf of ``user`` (``None``: the automatic
    rounds, which have no daily limit). Commits the usage row."""
    user_id = user.get("id") if user else None
    cfg = await ready(s, function, user_id)
    model = model_for(cfg, function)
    fast = FUNCTION_BY_KEY[function]["tier"] == "fast"
    call = AiCall(
        function=function,
        model=model,
        system=system,
        prompt=prompt,
        schema=schema,
        effort=effort or ("low" if fast else "medium"),
        max_tokens=max_tokens or (4000 if fast else 16000),
        fake=fake,
    )
    try:
        key = open_key(cfg["api_key_cipher"])
    except KeyUnreadable as exc:
        raise Conflict(
            "ai_key_unreadable", "Paste the AI key again: the server secret changed."
        ) from exc
    provider = provider_factory(cfg["provider"], key, cfg["base_url"])
    try:
        reply = await provider.complete(call)
    except AiProviderError as exc:
        await _record(s, cfg, user_id, function, model, (*exc.tokens, 0, 0), error=exc.reason)
        raise ApiError(
            f"ai_{exc.reason}",
            exc.message,
            status=_STATUS.get(exc.reason, 502),
            details={"reason": exc.reason},
        ) from exc
    await _record(
        s,
        cfg,
        user_id,
        function,
        reply.model,
        (
            reply.input_tokens,
            reply.output_tokens,
            reply.cache_read_tokens,
            reply.cache_write_tokens,
        ),
    )
    return reply


async def test_connection(s: AsyncSession, user: dict[str, Any]) -> dict[str, Any]:
    """A tiny call with the classification model, to see that the key and the model work."""
    await check_flag(s, FLAG)
    cfg = await config(s)
    if not configured(cfg):
        raise Conflict("ai_not_configured", "The AI has no provider key yet.")
    try:
        key = open_key(cfg["api_key_cipher"])
    except KeyUnreadable as exc:
        raise Conflict(
            "ai_key_unreadable", "Paste the AI key again: the server secret changed."
        ) from exc
    model = model_for(cfg, "classify")
    call = AiCall(
        function="test",
        model=model,
        system="You check that a connection works.",
        prompt='Answer {"ok": true}.',
        schema={
            "type": "object",
            "properties": {"ok": {"type": "boolean"}},
            "required": ["ok"],
            "additionalProperties": False,
        },
        effort="low",
        max_tokens=1000,
        fake=lambda: {"ok": True},
    )
    provider = provider_factory(cfg["provider"], key, cfg["base_url"])
    try:
        reply = await provider.complete(call)
    except AiProviderError as exc:
        await _record(s, cfg, user.get("id"), "test", model, (*exc.tokens, 0, 0), error=exc.reason)
        return {"ok": False, "reason": exc.reason, "message": exc.message, "model": model}
    await _record(
        s,
        cfg,
        user.get("id"),
        "test",
        reply.model,
        (
            reply.input_tokens,
            reply.output_tokens,
            reply.cache_read_tokens,
            reply.cache_write_tokens,
        ),
    )
    return {"ok": True, "model": reply.model}
