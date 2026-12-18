"""The two AI connectors and the development double (IA1, NGK-189).

* :class:`AnthropicProvider` — Claude through the official ``anthropic`` SDK: adaptive
  thinking with the effort the function asks, structured output (``output_config.format``)
  so every reply is JSON that fits the function's schema, automatic prompt caching and the
  server-side refusal fallback (``fallbacks="default"``; a model without fallbacks simply
  answers alone). ``stop_reason`` is read before the content: ``refusal`` and
  ``max_tokens`` become errors with their own code.
* :class:`OpenAICompatibleProvider` — the ``/chat/completions`` of OpenAI, Gemini, Groq,
  OpenRouter, Ollama or LM Studio, at the address the administrator gives, over ``httpx``.
  It asks for a JSON schema answer and, when the server does not know ``json_schema``,
  falls back to ``json_object`` with the schema in the instructions.
* :class:`FakeProvider` — development and tests only: answers with the function's own
  fake, never leaves the machine and costs nothing.

The key reaches the provider only in the request; it is never logged nor put in an error.
"""

from __future__ import annotations

import json
import logging
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any

import anthropic
import httpx

__all__ = [
    "AiCall",
    "AiProviderError",
    "AiReply",
    "AnthropicProvider",
    "FakeProvider",
    "OpenAICompatibleProvider",
    "Provider",
    "build_provider",
]

log = logging.getLogger("nagare.ai")

#: Seconds one call may take (the SDK retries twice on its own).
TIMEOUT_S = 120.0
#: The beta header of the server-side refusal fallback.
FALLBACK_BETA = "server-side-fallback-2026-07-01"


@dataclass(slots=True)
class AiCall:
    """One request: the function, the model, the instructions, the data and the schema of
    the JSON the answer must be."""

    function: str
    model: str
    system: str
    prompt: str
    schema: dict[str, Any]
    effort: str = "medium"
    max_tokens: int = 16000
    #: What the development double answers (``FakeProvider``).
    fake: Callable[[], dict[str, Any]] | None = None


@dataclass(slots=True)
class AiReply:
    data: dict[str, Any]
    model: str
    input_tokens: int = 0
    output_tokens: int = 0
    cache_read_tokens: int = 0
    cache_write_tokens: int = 0
    extra: dict[str, Any] = field(default_factory=dict)


class AiProviderError(Exception):
    """The provider did not give a usable answer. ``reason`` is one of ``auth``,
    ``rate_limit``, ``model_not_found``, ``bad_request``, ``unavailable``, ``refused``,
    ``truncated`` or ``bad_output``. The message never carries the key."""

    def __init__(self, reason: str, message: str, *, tokens: tuple[int, int] = (0, 0)) -> None:
        super().__init__(message)
        self.reason = reason
        self.message = message
        self.tokens = tokens


class Provider:
    name = "base"

    async def complete(self, call: AiCall) -> AiReply:  # pragma: no cover - interface
        raise NotImplementedError


def _parse(text: str, tokens: tuple[int, int]) -> dict[str, Any]:
    cleaned = text.strip()
    if cleaned.startswith("```"):
        cleaned = cleaned.strip("`")
        cleaned = cleaned[cleaned.find("{") :] if "{" in cleaned else cleaned
    start, end = cleaned.find("{"), cleaned.rfind("}")
    if start < 0 or end < start:
        raise AiProviderError("bad_output", "The answer was not JSON.", tokens=tokens)
    try:
        data = json.loads(cleaned[start : end + 1])
    except ValueError as exc:
        raise AiProviderError("bad_output", "The answer was not JSON.", tokens=tokens) from exc
    if not isinstance(data, dict):
        raise AiProviderError("bad_output", "The answer was not a JSON object.", tokens=tokens)
    return data


class AnthropicProvider(Provider):
    """Claude, by the official SDK."""

    name = "anthropic"

    def __init__(self, api_key: str, base_url: str | None = None) -> None:
        self._client = anthropic.AsyncAnthropic(
            api_key=api_key, base_url=base_url or None, timeout=TIMEOUT_S, max_retries=2
        )

    async def complete(self, call: AiCall) -> AiReply:
        try:
            response = await self._client.beta.messages.create(
                model=call.model,
                max_tokens=call.max_tokens,
                system=call.system,
                messages=[{"role": "user", "content": call.prompt}],
                thinking={"type": "adaptive"},
                output_config={
                    "effort": call.effort,
                    "format": {"type": "json_schema", "schema": call.schema},
                },
                cache_control={"type": "ephemeral"},
                betas=[FALLBACK_BETA],
                fallbacks="default",
            )
        except anthropic.AuthenticationError as exc:
            raise AiProviderError("auth", "The provider refused the key.") from exc
        except anthropic.PermissionDeniedError as exc:
            raise AiProviderError("auth", "The key may not use this model.") from exc
        except anthropic.NotFoundError as exc:
            raise AiProviderError("model_not_found", f"Unknown model {call.model}.") from exc
        except anthropic.RateLimitError as exc:
            raise AiProviderError("rate_limit", "The provider is rate limiting.") from exc
        except anthropic.BadRequestError as exc:
            raise AiProviderError("bad_request", _safe(exc.message)) from exc
        except anthropic.APIStatusError as exc:
            raise AiProviderError("unavailable", f"Provider error {exc.status_code}.") from exc
        except (anthropic.APIConnectionError, anthropic.APITimeoutError) as exc:
            raise AiProviderError("unavailable", "Could not reach the provider.") from exc

        usage = response.usage
        tokens = (
            int(usage.input_tokens or 0)
            + int(usage.cache_creation_input_tokens or 0)
            + int(usage.cache_read_input_tokens or 0),
            int(usage.output_tokens or 0),
        )
        if response.stop_reason == "refusal":
            category = getattr(response.stop_details, "category", None)
            raise AiProviderError(
                "refused", f"The model declined ({category or 'policy'}).", tokens=tokens
            )
        if response.stop_reason == "max_tokens":
            raise AiProviderError("truncated", "The answer was cut short.", tokens=tokens)
        text = "".join(block.text for block in response.content if block.type == "text")
        return AiReply(
            data=_parse(text, tokens),
            model=str(response.model or call.model),
            input_tokens=int(usage.input_tokens or 0),
            output_tokens=tokens[1],
            cache_read_tokens=int(usage.cache_read_input_tokens or 0),
            cache_write_tokens=int(usage.cache_creation_input_tokens or 0),
            extra={"request_id": getattr(response, "_request_id", None)},
        )


def _safe(message: str | None) -> str:
    """An error text with nothing that looks like a key."""
    text = str(message or "Bad request.")[:300]
    return " ".join(
        "[…]" if len(w) > 24 and any(c.isdigit() for c in w) else w for w in text.split()
    )


class OpenAICompatibleProvider(Provider):
    """``POST {base_url}/chat/completions`` with the OpenAI shape."""

    name = "openai_compatible"

    def __init__(self, api_key: str | None, base_url: str, transport: Any = None) -> None:
        self.base_url = base_url.rstrip("/")
        self.api_key = api_key
        self._transport = transport

    def _body(self, call: AiCall, mode: str) -> dict[str, Any]:
        system = call.system
        if mode == "json_schema":
            response_format: dict[str, Any] = {
                "type": "json_schema",
                "json_schema": {"name": call.function, "strict": True, "schema": call.schema},
            }
        else:
            response_format = {"type": "json_object"}
            system += (
                "\n\nAnswer with one JSON object, and nothing else, that fits this JSON "
                f"schema:\n{json.dumps(call.schema, ensure_ascii=False)}"
            )
        return {
            "model": call.model,
            "messages": [
                {"role": "system", "content": system},
                {"role": "user", "content": call.prompt},
            ],
            "response_format": response_format,
            "max_tokens": call.max_tokens,
        }

    async def complete(self, call: AiCall) -> AiReply:
        headers = {"Content-Type": "application/json"}
        if self.api_key:
            headers["Authorization"] = f"Bearer {self.api_key}"
        async with httpx.AsyncClient(timeout=TIMEOUT_S, transport=self._transport) as client:
            answer = None
            for mode in ("json_schema", "json_object"):
                try:
                    answer = await client.post(
                        f"{self.base_url}/chat/completions",
                        json=self._body(call, mode),
                        headers=headers,
                    )
                except httpx.HTTPError as exc:
                    raise AiProviderError("unavailable", "Could not reach the provider.") from exc
                if answer.status_code == 400 and mode == "json_schema":
                    continue  # the server does not know json_schema: ask for json_object
                break
        assert answer is not None
        status = answer.status_code
        if status in (401, 403):
            raise AiProviderError("auth", "The provider refused the key.")
        if status == 404:
            raise AiProviderError("model_not_found", f"Unknown model {call.model} or address.")
        if status == 429:
            raise AiProviderError("rate_limit", "The provider is rate limiting.")
        if status == 400:
            raise AiProviderError("bad_request", "The provider refused the request.")
        if status >= 400:
            raise AiProviderError("unavailable", f"Provider error {status}.")
        try:
            body = answer.json()
            choice = body["choices"][0]
            text = choice["message"]["content"] or ""
        except (ValueError, KeyError, IndexError, TypeError) as exc:
            raise AiProviderError("bad_output", "Unexpected answer from the provider.") from exc
        usage = body.get("usage") or {}
        tokens = (int(usage.get("prompt_tokens") or 0), int(usage.get("completion_tokens") or 0))
        finish = choice.get("finish_reason")
        if finish == "length":
            raise AiProviderError("truncated", "The answer was cut short.", tokens=tokens)
        if finish == "content_filter":
            raise AiProviderError("refused", "The model declined.", tokens=tokens)
        return AiReply(
            data=_parse(text, tokens),
            model=str(body.get("model") or call.model),
            input_tokens=tokens[0],
            output_tokens=tokens[1],
        )


class FakeProvider(Provider):
    """Development and tests: the function's own fake answer, nothing leaves the machine."""

    name = "fake"

    async def complete(self, call: AiCall) -> AiReply:
        data = call.fake() if call.fake else {}
        return AiReply(
            data=data,
            model=call.model,
            input_tokens=max(1, (len(call.system) + len(call.prompt)) // 4),
            output_tokens=max(1, len(json.dumps(data, ensure_ascii=False)) // 4),
        )


def build_provider(provider: str, api_key: str | None, base_url: str | None) -> Provider:
    if provider == "anthropic":
        return AnthropicProvider(api_key or "", base_url)
    if provider == "openai_compatible":
        return OpenAICompatibleProvider(api_key, base_url or "")
    return FakeProvider()
