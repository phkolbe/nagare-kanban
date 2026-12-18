"""The AI functions, their default models and what each one sends (IA3, IA4, IA14).

Each function is one card of the AI wave (decisoes-nagare §25). ``tier`` picks the default
Claude model (IA3): ``fast`` is Haiku 5.5 (classify and find similar cards), ``deep`` is
Opus 5.5 (the rest). ``automatic`` functions run by themselves (they spend tokens without
anyone asking) and are born off (IA14); the others run when a person clicks. ``sends`` lists
what goes to the provider, shown on the settings screen; ``comments`` marks the ones that
stop sending comments when the administrator switches them off.
"""

from __future__ import annotations

from typing import Any

__all__ = [
    "CLAUDE_MODELS",
    "CLAUDE_PRICES",
    "DEFAULT_DAILY_LIMIT",
    "DEFAULT_WEEKLY",
    "FUNCTIONS",
    "FUNCTION_BY_KEY",
    "FUNCTION_KEYS",
    "PROVIDERS",
    "default_model",
    "price_of",
]

PROVIDERS: tuple[str, ...] = ("anthropic", "openai_compatible", "fake")

#: IA5: requests per person per day.
DEFAULT_DAILY_LIMIT = 50
#: IA16: the weekly summary leaves on Monday at 8 (the product's time zone).
DEFAULT_WEEKLY: dict[str, int] = {"weekday": 0, "hour": 8}

#: IA3: the default Claude model of each tier.
CLAUDE_MODELS: dict[str, str] = {"fast": "claude-haiku-5-5", "deep": "claude-opus-5-5"}

#: US$ per million tokens (input, output) of the Claude models, from the Anthropic price
#: list of 03/11/2026; other providers' prices come from the settings (IA19).
CLAUDE_PRICES: dict[str, tuple[float, float]] = {
    "claude-fable-5-2": (8.0, 40.0),
    "claude-opus-5-5": (4.0, 20.0),
    "claude-opus-5": (5.0, 25.0),
    "claude-opus-4-8": (5.0, 25.0),
    "claude-sonnet-5-5": (2.0, 10.0),
    "claude-sonnet-5": (2.0, 10.0),
    "claude-haiku-5-5": (0.10, 0.50),
    "claude-haiku-4-5": (1.0, 5.0),
}

FUNCTIONS: list[dict[str, Any]] = [
    {
        "key": "write_card",
        "card": "NGK-190",
        "tier": "deep",
        "automatic": False,
        "sends": ["pasted_text", "types_and_classes"],
    },
    {
        "key": "classify",
        "card": "NGK-192",
        "tier": "fast",
        "automatic": False,
        "sends": ["card_title", "card_description", "types_and_classes"],
    },
    {
        "key": "similar",
        "card": "NGK-191",
        "tier": "fast",
        "automatic": False,
        "sends": ["card_title", "card_description", "other_titles"],
    },
    {
        "key": "card_summary",
        "card": "NGK-195",
        "tier": "deep",
        "automatic": False,
        "sends": ["card_title", "card_description", "card_comments", "card_history"],
        "comments": True,
    },
    {
        "key": "ask_board",
        "card": "NGK-193",
        "tier": "deep",
        "automatic": False,
        "sends": ["question", "board_columns", "board_cards", "flow_metrics"],
    },
    {
        "key": "weekly_summary",
        "card": "NGK-194",
        "tier": "deep",
        "automatic": True,
        "sends": ["week_cards", "period_blockers", "flow_metrics"],
    },
    {
        "key": "blocker_causes",
        "card": "NGK-196",
        "tier": "deep",
        "automatic": False,
        "sends": ["period_blockers", "flow_metrics"],
    },
    {
        "key": "refinement",
        "card": "NGK-197",
        "tier": "deep",
        "automatic": False,
        "sends": ["card_title", "card_description", "card_comments"],
        "comments": True,
    },
    {
        "key": "anomaly",
        "card": "NGK-198",
        "tier": "deep",
        "automatic": True,
        "sends": ["flow_signal", "board_cards", "period_blockers"],
    },
]

FUNCTION_KEYS: tuple[str, ...] = tuple(f["key"] for f in FUNCTIONS)
FUNCTION_BY_KEY: dict[str, dict[str, Any]] = {f["key"]: f for f in FUNCTIONS}


def default_model(provider: str, function: str, configured_default: str | None) -> str:
    """IA3: Haiku or Opus on the Claude; the administrator's model on the others."""
    if provider == "anthropic":
        return CLAUDE_MODELS[FUNCTION_BY_KEY[function]["tier"]]
    if provider == "fake":
        return "fake-model"
    return configured_default or ""


def price_of(model: str, prices: dict[str, Any] | None) -> tuple[float, float] | None:
    """(input, output) US$ per million tokens: the administrator's price first, then the
    Claude table. ``None`` when nobody knows (the dollar cap does not count the call)."""
    own = (prices or {}).get(model)
    if isinstance(own, dict):
        try:
            return float(own.get("input") or 0), float(own.get("output") or 0)
        except (TypeError, ValueError):
            return None
    if model in CLAUDE_PRICES:
        return CLAUDE_PRICES[model]
    if model == "fake-model":
        return (0.0, 0.0)
    return None
