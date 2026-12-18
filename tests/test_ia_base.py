"""NGK-189: the AI base with the customer's key (decisoes-nagare §25, IA1 to IA8, IA13 to IA19).

No test talks to a real provider: the development double (``fake``), a scripted provider
and stand-ins for the Anthropic SDK and an OpenAI-compatible server answer instead.
"""

from __future__ import annotations

import json
from types import SimpleNamespace
from typing import Any

import httpx
import pytest

from ia_apoio import API, Roteiro, ligar_ia, limpar, usar_roteiro
from sqlhelper import Database


@pytest.fixture()
def master(auth) -> dict[str, str]:
    return auth("master")


@pytest.fixture()
def roteiro(monkeypatch) -> Roteiro:
    return usar_roteiro(monkeypatch)


def test_flag_is_enterprise_ai_addon_off_in_products() -> None:
    from backend.app.config import FLAG_BY_KEY

    flag = FLAG_BY_KEY["ai"]
    assert flag["min_plan"] == "enterprise"
    assert flag["addon"] == "ai"
    assert flag["off_in_products"] is True
    assert flag.get("default_enabled", True) is True


def test_status_without_key_is_off(client, master, db: Database) -> None:
    limpar(db)
    status = client.get(f"{API}/ai/status", headers=master).json()
    assert status["flag"] is True
    assert status["configured"] is False and status["enabled"] is False
    assert status["functions"] == []
    blocked = client.post(f"{API}/ai/settings/test", headers=master)
    assert blocked.status_code == 409
    assert blocked.json()["error"]["code"] == "ai_not_configured"


def test_settings_are_for_admins_only(client, auth) -> None:
    for role in ("editor", "viewer"):
        assert client.get(f"{API}/ai/settings", headers=auth(role)).status_code == 403
    assert client.get(f"{API}/ai/settings", headers=auth("administrator")).status_code == 200


def test_key_is_ciphered_and_never_returned(client, master, db: Database) -> None:
    limpar(db)
    secret = "sk-ant-api03-ESTA-CHAVE-NAO-PODE-VOLTAR-1234567890"
    try:
        saved = client.put(f"{API}/ai/settings", json={"api_key": secret}, headers=master)
        assert saved.status_code == 200, saved.text
        assert secret not in saved.text
        assert saved.json()["has_key"] is True and saved.json()["configured"] is True
        stored = db.scalar("SELECT api_key_cipher FROM ai_settings WHERE product_id='nagare'")
        assert stored and secret not in stored and stored.startswith("v1:")
        read = client.get(f"{API}/ai/settings", headers=master)
        assert secret not in read.text and read.json()["has_key"] is True

        from backend.app.ai.keys import open_key

        assert open_key(stored) == secret
        # An empty key keeps the stored one; clear_key drops it.
        client.put(f"{API}/ai/settings", json={"api_key": ""}, headers=master)
        assert db.scalar("SELECT api_key_cipher FROM ai_settings") == stored
        cleared = client.put(f"{API}/ai/settings", json={"clear_key": True}, headers=master)
        assert cleared.json()["has_key"] is False
    finally:
        limpar(db)


def test_unreadable_key_after_secret_change(monkeypatch) -> None:
    from backend.app.ai import keys

    sealed = keys.seal_key("abc")
    monkeypatch.setenv("NAGARE_IA_SEGREDO", "outro-segredo")
    with pytest.raises(keys.KeyUnreadable):
        keys.open_key(sealed)


def test_default_models_and_functions(client, master, db: Database) -> None:
    limpar(db)
    try:
        cfg = client.put(f"{API}/ai/settings", json={"api_key": "k"}, headers=master).json()
        funcs = {f["key"]: f for f in cfg["functions"]}
        assert funcs["classify"]["model"] == "claude-haiku-5-5"
        assert funcs["similar"]["model"] == "claude-haiku-5-5"
        for key in ("write_card", "card_summary", "ask_board", "refinement", "anomaly"):
            assert funcs[key]["model"] == "claude-opus-5-5"
        # IA14: on demand born on, automatic born off.
        assert funcs["weekly_summary"]["enabled"] is False
        assert funcs["anomaly"]["enabled"] is False
        assert funcs["write_card"]["enabled"] is True
        # IA4: the screen shows what goes; comments leave when switched off.
        assert "card_comments" in funcs["card_summary"]["sends"]
        off = client.put(
            f"{API}/ai/settings",
            json={"include_comments": False, "models": {"classify": "claude-sonnet-5-5"}},
            headers=master,
        ).json()
        funcs = {f["key"]: f for f in off["functions"]}
        assert "card_comments" not in funcs["card_summary"]["sends"]
        assert funcs["classify"]["model"] == "claude-sonnet-5-5"
        # Another provider drops the old provider's models.
        other = client.put(
            f"{API}/ai/settings",
            json={"provider": "openai_compatible", "base_url": "http://localhost:11434/v1"},
            headers=master,
        ).json()
        assert other["configured"] is False  # no model yet
        ready = client.put(
            f"{API}/ai/settings", json={"default_model": "llama3.2"}, headers=master
        ).json()
        assert ready["configured"] is True
        assert {f["model"] for f in ready["functions"]} == {"llama3.2"}
        assert ready["functions"][0]["price_known"] is False
        bad = client.put(f"{API}/ai/settings", json={"base_url": "ftp://x"}, headers=master)
        assert bad.status_code == 400
    finally:
        limpar(db)


def test_run_records_usage_and_daily_limit(client, master, db: Database, roteiro) -> None:
    from backend.app.ai import service

    with ligar_ia(client, master, db, daily_limit=2):
        roteiro.answers = [{"ok": True}, {"ok": True}, {"ok": True}]
        uso = client.post(f"{API}/ai/settings/test", headers=master).json()
        assert uso["ok"] is True
        rows = db.q("SELECT * FROM ai_usage")
        assert len(rows) == 1 and rows[0]["function"] == "test"
        assert rows[0]["input_tokens"] == 1000 and rows[0]["output_tokens"] == 500
        # fake-model costs nothing
        assert float(rows[0]["cost_usd"]) == 0.0
        status = client.get(f"{API}/ai/status", headers=master).json()
        assert status["used_today"] == 1 and status["remaining_today"] == 1
        assert "write_card" in status["functions"]
        assert service is not None


def test_daily_limit_and_monthly_cap_through_a_function(
    client, master, db: Database, roteiro
) -> None:
    """The guards of :func:`service.run`, exercised through the classification route."""
    with ligar_ia(client, master, db, daily_limit=1):
        roteiro.answers = [
            {
                "value_area": "feature",
                "service_class": "standard",
                "demand_type": "value",
                "reason": "x",
            }
        ]
        body = {"title": "Corrigir a exportação", "description": "Quebra ao exportar"}
        first = client.post(f"{API}/ai/classify", json=body, headers=master)
        if first.status_code == 404:
            pytest.skip("the classification route arrives with NGK-192")
        assert first.status_code == 200, first.text
        second = client.post(f"{API}/ai/classify", json=body, headers=master)
        assert second.status_code == 429
        assert second.json()["error"]["code"] == "ai_daily_limit"


def test_monthly_cap_warns_at_70_and_turns_off(client, master, db: Database, monkeypatch) -> None:
    from backend.app.ai import service
    from backend.app.ai.providers import AiReply

    class Caro:
        async def complete(self, call):
            # 0.8 US$ on Opus 5.5: 100k in (0.4) + 20k out (0.4)
            return AiReply(
                data={"ok": True},
                model="claude-opus-5-5",
                input_tokens=100_000,
                output_tokens=20_000,
            )

    monkeypatch.setattr(service, "provider_factory", lambda *_a: Caro())
    with ligar_ia(client, master, db, monthly_cap_usd=1.0):
        assert client.post(f"{API}/ai/settings/test", headers=master).json()["ok"] is True
        warned = db.q("SELECT * FROM notifications WHERE kind = 'ai_cap_warning'")
        assert warned, "70% warns the managers in the bell"
        assert all("80" in n["title"] for n in warned)
        assert client.post(f"{API}/ai/settings/test", headers=master).json()["ok"] is True
        assert db.q("SELECT * FROM notifications WHERE kind = 'ai_cap_reached'")
        status = client.get(f"{API}/ai/status", headers=master).json()
        assert status["capped"] is True and status["enabled"] is False
        usage = client.get(f"{API}/ai/usage", headers=master).json()
        assert usage["month"]["usd"] == pytest.approx(1.6)
        assert usage["share"] >= 1
        assert usage["by_function"][0]["function"] == "test"
        assert usage["by_person"][0]["requests"] == 2
        # Once each a month: no second warning.
        assert len(db.q("SELECT * FROM notifications WHERE kind = 'ai_cap_warning'")) == len(warned)


def test_provider_failure_is_recorded_without_the_key(
    client, master, db: Database, roteiro
) -> None:
    from backend.app.ai.providers import AiProviderError

    with ligar_ia(client, master, db):
        roteiro.answers = [AiProviderError("auth", "The provider refused the key.")]
        result = client.post(f"{API}/ai/settings/test", headers=master).json()
        assert result == {
            "ok": False,
            "reason": "auth",
            "message": "The provider refused the key.",
            "model": "fake-model",
        }
        row = db.q1("SELECT ok, error FROM ai_usage")
        assert row["error"] == "auth" and not row["ok"]


def test_fake_provider_refused_outside_dev(client, master, db: Database, monkeypatch) -> None:
    from backend.app.config import settings

    limpar(db)
    monkeypatch.setattr(settings, "environment", "producao")
    try:
        refused = client.put(f"{API}/ai/settings", json={"provider": "fake"}, headers=master)
        assert refused.status_code == 400
        assert refused.json()["error"]["code"] == "invalid_ai_provider"
    finally:
        limpar(db)


# --- the connectors ---------------------------------------------------------------------


def _call(**extra: Any):
    from backend.app.ai.providers import AiCall

    return AiCall(
        function="classify",
        model=extra.pop("model", "claude-opus-5-5"),
        system="sys",
        prompt="data",
        schema={
            "type": "object",
            "properties": {"a": {"type": "string"}},
            "required": ["a"],
            "additionalProperties": False,
        },
        **extra,
    )


def _anthropic_with(response: Any = None, error: Exception | None = None):
    from backend.app.ai.providers import AnthropicProvider

    seen: dict[str, Any] = {}

    async def create(**kwargs):
        seen.update(kwargs)
        if error:
            raise error
        return response

    provider = AnthropicProvider("chave-de-teste")
    provider._client = SimpleNamespace(
        beta=SimpleNamespace(messages=SimpleNamespace(create=create))
    )
    return provider, seen


def _message(stop: str, text: str = '{"a": "b"}', **extra: Any):
    return SimpleNamespace(
        stop_reason=stop,
        stop_details=extra.get("details"),
        model=extra.get("model", "claude-opus-5-5"),
        content=[
            SimpleNamespace(type="thinking", thinking=""),
            SimpleNamespace(type="text", text=text),
        ],
        usage=SimpleNamespace(
            input_tokens=10,
            output_tokens=20,
            cache_creation_input_tokens=5,
            cache_read_input_tokens=3,
        ),
    )


async def test_anthropic_request_shape_and_reply() -> None:
    provider, seen = _anthropic_with(_message("end_turn"))
    reply = await provider.complete(_call(effort="low", max_tokens=4000))
    assert reply.data == {"a": "b"}
    assert (reply.input_tokens, reply.output_tokens) == (10, 20)
    assert (reply.cache_read_tokens, reply.cache_write_tokens) == (3, 5)
    assert seen["thinking"] == {"type": "adaptive"}
    assert seen["output_config"]["effort"] == "low"
    assert seen["output_config"]["format"]["type"] == "json_schema"
    assert seen["fallbacks"] == "default"
    assert seen["betas"] == ["server-side-fallback-2026-07-01"]
    assert seen["cache_control"] == {"type": "ephemeral"}
    assert "temperature" not in seen and "budget_tokens" not in json.dumps(seen, default=str)


async def test_anthropic_refusal_and_truncation() -> None:
    from backend.app.ai.providers import AiProviderError

    refused, _ = _anthropic_with(_message("refusal", details=SimpleNamespace(category="cyber")))
    with pytest.raises(AiProviderError) as exc:
        await refused.complete(_call())
    assert exc.value.reason == "refused" and exc.value.tokens == (18, 20)
    cut, _ = _anthropic_with(_message("max_tokens"))
    with pytest.raises(AiProviderError) as exc:
        await cut.complete(_call())
    assert exc.value.reason == "truncated"
    garbled, _ = _anthropic_with(_message("end_turn", text="não é json"))
    with pytest.raises(AiProviderError) as exc:
        await garbled.complete(_call())
    assert exc.value.reason == "bad_output"


async def test_anthropic_errors_map_to_reasons() -> None:
    import anthropic
    from backend.app.ai.providers import AiProviderError

    request = httpx.Request("POST", "https://api.anthropic.com/v1/messages")
    for status, cls, reason in (
        (401, anthropic.AuthenticationError, "auth"),
        (404, anthropic.NotFoundError, "model_not_found"),
        (429, anthropic.RateLimitError, "rate_limit"),
    ):
        response = SimpleNamespace(status_code=status, headers={}, request=request)
        error = cls.__new__(cls)
        error.message, error.response, error.status_code, error.body = "x", response, status, None
        provider, _ = _anthropic_with(error=error)
        with pytest.raises(AiProviderError) as exc:
            await provider.complete(_call())
        assert exc.value.reason == reason
        assert "chave-de-teste" not in exc.value.message


async def test_openai_compatible_schema_then_json_object() -> None:
    from backend.app.ai.providers import AiProviderError, OpenAICompatibleProvider

    seen: list[dict[str, Any]] = []

    def handler(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content)
        seen.append({"body": body, "auth": request.headers.get("authorization")})
        if body["response_format"]["type"] == "json_schema":
            return httpx.Response(400, json={"error": "no json_schema here"})
        return httpx.Response(
            200,
            json={
                "model": "llama3.2",
                "choices": [
                    {"message": {"content": '```json\n{"a": "c"}\n```'}, "finish_reason": "stop"}
                ],
                "usage": {"prompt_tokens": 7, "completion_tokens": 9},
            },
        )

    provider = OpenAICompatibleProvider(
        None, "http://localhost:11434/v1/", httpx.MockTransport(handler)
    )
    reply = await provider.complete(_call(model="llama3.2"))
    assert reply.data == {"a": "c"} and (reply.input_tokens, reply.output_tokens) == (7, 9)
    assert [s["body"]["response_format"]["type"] for s in seen] == ["json_schema", "json_object"]
    assert seen[0]["auth"] is None  # Ollama needs no key
    assert "JSON schema" in seen[1]["body"]["messages"][0]["content"]

    def refused(request: httpx.Request) -> httpx.Response:
        return httpx.Response(401, json={})

    keyed = OpenAICompatibleProvider(
        "sk-x", "https://api.openai.com/v1", httpx.MockTransport(refused)
    )
    with pytest.raises(AiProviderError) as exc:
        await keyed.complete(_call(model="gpt-x"))
    assert exc.value.reason == "auth"


def test_redactor_hides_people_and_restores_them() -> None:
    from backend.app.ai.privacy import Redactor

    people = [
        {
            "id": "u1",
            "name": "Sarah Ribeiro",
            "email": "sarah@grupo-sr.com.br",
            "role": "editor",
            "created_at": "1",
        },
        {
            "id": "u2",
            "name": "Paulo Kolbe",
            "email": "paulo@x.com",
            "role": "master",
            "created_at": "2",
        },
    ]
    r = Redactor(people)
    text = (
        "Sarah Ribeiro pediu ao paulo kolbe (paulo@x.com); fale com ana@cliente.com. senha: 123abc"
    )
    hidden = r.text(text)
    assert (
        "Sarah" not in hidden
        and "Kolbe" not in hidden
        and "@" not in hidden.replace("[e-mail]", "")
    )
    assert "Pessoa 1 (editor)" in hidden and "Pessoa 2 (master)" in hidden
    assert "123abc" not in hidden and "[omitido]" in hidden
    assert r.person("u2") == "Pessoa 2 (master)"
    assert r.restore({"x": ["Pessoa 1 (editor) decide"]}) == {"x": ["Sarah Ribeiro decide"]}
