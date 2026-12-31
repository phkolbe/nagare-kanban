"""NGK-188: the remote MCP with an OAuth login (registration, PKCE, consent, tokens, /mcp).

The whole flow a client like Claude follows, against the test app: discover, register, sign
in and consent on the Nagare's page, trade the code, call the tools as that person, renew,
and lose the access when the administrator revokes it or switches the remote MCP off.
"""

from __future__ import annotations

import base64
import hashlib
import secrets
import urllib.parse
from collections.abc import Iterator
from typing import Any

import pytest

API = "/api/v1"
VOLTA = "https://claude.ai/api/mcp/auth_callback"


@pytest.fixture()
def master(auth) -> dict[str, str]:
    return auth("master")


@pytest.fixture()
def ligado(client, master) -> Iterator[dict[str, Any]]:
    from backend.app.routers.auth import reset_login_throttle

    r = client.put(f"{API}/mcp-remote", json={"enabled": True}, headers=master)
    assert r.status_code == 200, r.text
    yield r.json()
    client.put(f"{API}/mcp-remote", json={"enabled": False}, headers=master)
    reset_login_throttle()


def _pkce() -> tuple[str, str]:
    verifier = secrets.token_urlsafe(48)
    digest = hashlib.sha256(verifier.encode()).digest()
    return verifier, base64.urlsafe_b64encode(digest).rstrip(b"=").decode()


def _registrar(client) -> str:
    r = client.post(
        "/oauth/register",
        json={
            "client_name": "Claude",
            "redirect_uris": [VOLTA],
            "token_endpoint_auth_method": "none",
        },
    )
    assert r.status_code == 201, r.text
    return r.json()["client_id"]


def _autorizar(client, users, client_id: str, challenge: str, **extra: str) -> Any:
    from backend.app.config import settings

    form = {
        "response_type": "code",
        "client_id": client_id,
        "redirect_uri": VOLTA,
        "state": "xyz",
        "scope": "mcp",
        "code_challenge": challenge,
        "code_challenge_method": "S256",
        "email": users["master"]["email"],
        "password": settings.demo_password,
        "action": "allow",
        **extra,
    }
    return client.post(
        "/oauth/authorize",
        content=urllib.parse.urlencode(form),
        headers={"Content-Type": "application/x-www-form-urlencoded"},
        follow_redirects=False,
    )


def _codigo(resposta) -> dict[str, str]:
    assert resposta.status_code == 302, resposta.text
    local = resposta.headers["location"]
    assert local.startswith(VOLTA)
    return {k: v[0] for k, v in urllib.parse.parse_qs(urllib.parse.urlsplit(local).query).items()}


def _tokens(client, users) -> tuple[str, dict[str, Any]]:
    client_id = _registrar(client)
    verifier, challenge = _pkce()
    volta = _codigo(_autorizar(client, users, client_id, challenge))
    r = client.post(
        "/oauth/token",
        data={
            "grant_type": "authorization_code",
            "code": volta["code"],
            "redirect_uri": VOLTA,
            "client_id": client_id,
            "code_verifier": verifier,
        },
    )
    assert r.status_code == 200, r.text
    return client_id, r.json()


def _rpc(client, token: str, method: str, params: dict[str, Any] | None = None, id_: Any = 1):
    body: dict[str, Any] = {"jsonrpc": "2.0", "method": method, "params": params or {}}
    if id_ is not None:
        body["id"] = id_
    return client.post(
        "/mcp",
        json=body,
        headers={
            "Authorization": f"Bearer {token}",
            "Accept": "application/json, text/event-stream",
        },
    )


def test_off_by_default_and_the_discovery(client) -> None:
    from backend.app.config import settings

    sem = client.post("/mcp", json={"jsonrpc": "2.0", "id": 1, "method": "ping"})
    assert sem.status_code == 401
    assert "resource_metadata=" in sem.headers["www-authenticate"]
    recurso = client.get("/.well-known/oauth-protected-resource").json()
    assert recurso["resource"] == f"{settings.public_url}/mcp"
    assert recurso["authorization_servers"] == [settings.public_url]
    for caminho in (
        "/.well-known/oauth-authorization-server",
        "/nagare/kanban/.well-known/openid-configuration",
    ):
        servidor = client.get(caminho).json()
        assert servidor["issuer"] == settings.public_url
        assert servidor["code_challenge_methods_supported"] == ["S256"]
    # off: nobody registers
    assert client.post("/oauth/register", json={"redirect_uris": [VOLTA]}).status_code == 403


def test_the_whole_flow_as_the_person(client, users, master, ligado) -> None:
    assert ligado["enabled"] is True and ligado["url"].endswith("/mcp")
    client_id, tokens = _tokens(client, users)
    assert tokens["token_type"] == "Bearer" and tokens["expires_in"] == 3600
    access = tokens["access_token"]

    ini = _rpc(client, access, "initialize", {"protocolVersion": "2025-06-18", "capabilities": {}})
    assert ini.status_code == 200, ini.text
    assert ini.json()["result"]["protocolVersion"] == "2025-06-18"
    assert _rpc(client, access, "notifications/initialized", id_=None).status_code == 202
    ferramentas = _rpc(client, access, "tools/list").json()["result"]["tools"]
    assert any(f["name"] == "list_boards" for f in ferramentas)
    quadros = _rpc(client, access, "tools/call", {"name": "list_boards", "arguments": {}}).json()
    assert not quadros["result"].get("isError"), quadros
    eu = _rpc(client, access, "tools/call", {"name": "whoami", "arguments": {}}).json()
    if not eu["result"].get("isError"):
        assert users["master"]["email"] in eu["result"]["content"][0]["text"]

    # the administrator sees the access
    estado = client.get(f"{API}/mcp-remote", headers=master).json()
    acesso = next(g for g in estado["grants"] if g["client_name"] == "Claude")
    assert acesso["user_email"] == users["master"]["email"]

    # renewing rotates the refresh token
    novo = client.post(
        "/oauth/token",
        data={
            "grant_type": "refresh_token",
            "refresh_token": tokens["refresh_token"],
            "client_id": client_id,
        },
    )
    assert novo.status_code == 200, novo.text
    velho = client.post(
        "/oauth/token",
        data={
            "grant_type": "refresh_token",
            "refresh_token": tokens["refresh_token"],
            "client_id": client_id,
        },
    )
    assert velho.status_code == 400 and velho.json()["error"] == "invalid_grant"

    # revoked: /mcp refuses at once
    client.delete(f"{API}/mcp-remote/grants/{acesso['id']}", headers=master)
    assert _rpc(client, novo.json()["access_token"], "ping").status_code == 401


def test_a_spa_token_does_not_open_the_mcp(client, master, ligado) -> None:
    token = master["Authorization"].split()[1]
    assert _rpc(client, token, "ping").status_code == 401


def test_pkce_the_code_and_the_address(client, users, ligado) -> None:
    client_id = _registrar(client)
    verifier, challenge = _pkce()
    volta = _codigo(_autorizar(client, users, client_id, challenge))
    assert volta["state"] == "xyz" and volta["iss"]
    errado = client.post(
        "/oauth/token",
        data={
            "grant_type": "authorization_code",
            "code": volta["code"],
            "redirect_uri": VOLTA,
            "client_id": client_id,
            "code_verifier": secrets.token_urlsafe(48),
        },
    )
    assert errado.status_code == 400 and errado.json()["error"] == "invalid_grant"
    # the code died with the failed attempt
    de_novo = client.post(
        "/oauth/token",
        data={
            "grant_type": "authorization_code",
            "code": volta["code"],
            "redirect_uri": VOLTA,
            "client_id": client_id,
            "code_verifier": verifier,
        },
    )
    assert de_novo.status_code == 400

    # an address the client did not register: the page, never a redirect
    pagina = client.get(
        "/oauth/authorize",
        params={
            "response_type": "code",
            "client_id": client_id,
            "redirect_uri": "https://evil.example/cb",
            "code_challenge": challenge,
            "code_challenge_method": "S256",
        },
    )
    assert pagina.status_code == 400 and "text/html" in pagina.headers["content-type"]
    # registration refuses plain http outside localhost
    ruim = client.post("/oauth/register", json={"redirect_uris": ["http://evil.example/cb"]})
    assert ruim.status_code == 400


def test_the_page_asks_and_the_wrong_password_stays(client, users, ligado) -> None:
    client_id = _registrar(client)
    _verifier, challenge = _pkce()
    pagina = client.get(
        "/oauth/authorize",
        params={
            "response_type": "code",
            "client_id": client_id,
            "redirect_uri": VOLTA,
            "state": "s1",
            "code_challenge": challenge,
            "code_challenge_method": "S256",
        },
        headers={"Accept-Language": "pt-BR"},
    )
    assert pagina.status_code == 200
    assert "Claude quer usar o Nagare como você." in pagina.text
    assert pagina.headers["x-frame-options"] == "DENY"
    errada = _autorizar(client, users, client_id, challenge, password="errada-123")
    assert errada.status_code == 200 and 'role="alert"' in errada.text
    negado = _codigo(_autorizar(client, users, client_id, challenge, action="deny"))
    assert negado["error"] == "access_denied"


def test_switched_off_the_mcp_closes(client, users, master, ligado) -> None:
    _client_id, tokens = _tokens(client, users)
    client.put(f"{API}/mcp-remote", json={"enabled": False}, headers=master)
    assert _rpc(client, tokens["access_token"], "ping").status_code == 403


def test_only_administrators_see_the_switch(client, auth) -> None:
    assert client.get(f"{API}/mcp-remote", headers=auth("viewer")).status_code == 403
