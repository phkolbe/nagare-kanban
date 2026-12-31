"""The remote MCP with an OAuth login (NGK-188, 18/12/2026; decisoes-nagare §25, IA12 and IA16).

The standalone Nagare serves its MCP over the network at ``/nagare/kanban/mcp`` (MCP "Streamable
HTTP", answered in plain JSON) and is its own authorization server, so a person adds the
Nagare to Claude (or any MCP client) by pasting one address and signing in:

1. the client calls ``/mcp`` with no token and gets ``401`` with ``WWW-Authenticate:
   Bearer resource_metadata=".../.well-known/oauth-protected-resource"`` (RFC 9728);
2. it reads the authorization server's metadata (RFC 8414 and the OpenID discovery path),
   registers itself (dynamic client registration, RFC 7591: a public client, no secret);
3. it opens ``/oauth/authorize`` in the browser: the Nagare's own page asks for the e-mail
   and password and for the person's consent; the answer is a one-time code (ten minutes)
   bound to the client, the return address and the PKCE challenge (S256 only);
4. ``/oauth/token`` trades the code (and later the refresh token, rotated on every use) for
   a one-hour access token: a Nagare token of that person that names the authorization.

Every tool call runs as that person: ``/mcp`` hands the JSON-RPC message to the same
``MCPServer`` as the stdio server (``mcp/nagare_mcp.py``), whose REST calls come back into
this app in-process (no network). The role decides what each tool may do.

Gates: the standalone Nagare only (IA16), the ``mcp_server`` flag (Business) and the
Admin's "MCP remoto" switch, born off. Switching it off or revoking an authorization stops
``/mcp`` and the refresh at once; an access token already issued still reaches the REST API
until it expires (one hour). Nothing is published to any directory of connectors (IA12).
"""

from __future__ import annotations

import base64
import hashlib
import html
import importlib.util
import json
import logging
import secrets
import sys
import urllib.parse
from datetime import UTC, datetime, timedelta
from functools import lru_cache
from pathlib import Path
from types import ModuleType
from typing import Any

import anyio.from_thread
import httpx
from fastapi import APIRouter, Request
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import HTMLResponse, JSONResponse, RedirectResponse, Response
from sqlalchemy import delete, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from . import texts
from .config import settings
from .db import iso, parse_iso, utcnow
from .deps import is_flag_effective
from .errors import ApiError
from .models import PRODUCT_STANDALONE, OAuthClient, OAuthGrant, ProductSettings, User, as_dict
from .security import TokenError, decode_token, encode_token, verify_password
from .tenancy import set_current_product
from .texts import _

__all__ = [
    "ACCESS_TTL_S",
    "FLAG",
    "remote_enabled",
    "router",
]

log = logging.getLogger("nagare.mcp_remote")

FLAG = "mcp_server"
SCOPE = "mcp"
ACCESS_TTL_S = 3600
CODE_TTL = timedelta(minutes=10)
REFRESH_TTL = timedelta(days=30)
#: Registered clients kept at most (the oldest unused ones go first).
MAX_CLIENTS = 500
#: A client nobody authorized is forgotten after this.
IDLE_CLIENT = timedelta(days=30)

router = APIRouter(include_in_schema=False)


# ---------------------------------------------------------------------------
# addresses and gates
# ---------------------------------------------------------------------------


def base_url() -> str:
    """The standalone Nagare's public address, ``/nagare/kanban`` included (the OAuth issuer)."""
    return settings.public_url


def mcp_url() -> str:
    return f"{base_url()}/mcp"


def _metadata_url() -> str:
    return f"{base_url()}/.well-known/oauth-protected-resource"


async def remote_enabled(s: AsyncSession) -> bool:
    """The flag and the Admin's switch, for the standalone Nagare."""
    set_current_product(PRODUCT_STANDALONE)
    if not await is_flag_effective(s, FLAG):
        return False
    row = await s.get(ProductSettings, PRODUCT_STANDALONE)
    return bool(row is not None and row.mcp_remote)


def _sessions(request: Request) -> Any:
    return request.app.state.database.sessions


def _hash(value: str) -> str:
    return hashlib.sha256(value.encode("utf-8")).hexdigest()


def _oauth_error(code: str, description: str, status: int = 400) -> JSONResponse:
    return JSONResponse(
        {"error": code, "error_description": description},
        status_code=status,
        headers={"Cache-Control": "no-store"},
    )


def _off() -> JSONResponse:
    return _oauth_error(
        "temporarily_unavailable",
        "The remote MCP of this Nagare is switched off (Admin › IA › MCP remoto).",
        403,
    )


# ---------------------------------------------------------------------------
# metadata (RFC 9728, RFC 8414, OpenID discovery)
# ---------------------------------------------------------------------------


def _resource_metadata() -> dict[str, Any]:
    return {
        "resource": mcp_url(),
        "authorization_servers": [base_url()],
        "scopes_supported": [SCOPE],
        "bearer_methods_supported": ["header"],
        "resource_name": "Nagare Kanban",
    }


def _server_metadata() -> dict[str, Any]:
    base = base_url()
    return {
        "issuer": base,
        "authorization_endpoint": f"{base}/oauth/authorize",
        "token_endpoint": f"{base}/oauth/token",
        "registration_endpoint": f"{base}/oauth/register",
        "scopes_supported": [SCOPE],
        "response_types_supported": ["code"],
        "grant_types_supported": ["authorization_code", "refresh_token"],
        "code_challenge_methods_supported": ["S256"],
        "token_endpoint_auth_methods_supported": ["none"],
        "authorization_response_iss_parameter_supported": True,
        # OpenID discovery readers want these; there is no ID token.
        "subject_types_supported": ["public"],
        "id_token_signing_alg_values_supported": ["HS256"],
    }


@router.get("/.well-known/oauth-protected-resource")
@router.get("/.well-known/oauth-protected-resource/mcp")
@router.get("/.well-known/oauth-protected-resource/nagare/kanban/mcp")
async def protected_resource() -> JSONResponse:
    return JSONResponse(_resource_metadata())


@router.get("/.well-known/oauth-authorization-server")
@router.get("/.well-known/oauth-authorization-server/nagare/kanban")
@router.get("/.well-known/openid-configuration")
@router.get("/.well-known/openid-configuration/nagare/kanban")
async def authorization_server() -> JSONResponse:
    return JSONResponse(_server_metadata())


# ---------------------------------------------------------------------------
# dynamic client registration (RFC 7591)
# ---------------------------------------------------------------------------

_LOOPBACK = {"localhost", "127.0.0.1", "[::1]", "::1"}


def _valid_redirect(uri: Any) -> bool:
    if not isinstance(uri, str) or len(uri) > 500 or "#" in uri:
        return False
    parts = urllib.parse.urlsplit(uri)
    if parts.scheme == "https":
        return bool(parts.hostname)
    return parts.scheme == "http" and (parts.hostname or "") in _LOOPBACK


@router.post("/oauth/register")
async def register(request: Request) -> JSONResponse:
    try:
        body = await request.json()
    except ValueError:
        return _oauth_error("invalid_client_metadata", "The body must be JSON.")
    if not isinstance(body, dict):
        return _oauth_error("invalid_client_metadata", "The body must be a JSON object.")
    uris = body.get("redirect_uris")
    if not isinstance(uris, list) or not 1 <= len(uris) <= 5:
        return _oauth_error("invalid_redirect_uri", "Give one to five redirect_uris.")
    if not all(_valid_redirect(u) for u in uris):
        return _oauth_error(
            "invalid_redirect_uri",
            "A redirect URI must be https, or http on localhost, with no fragment.",
        )
    method = body.get("token_endpoint_auth_method", "none")
    if method != "none":
        return _oauth_error(
            "invalid_client_metadata", "Only public clients (token_endpoint_auth_method none)."
        )
    for kind in body.get("grant_types") or []:
        if kind not in ("authorization_code", "refresh_token"):
            return _oauth_error("invalid_client_metadata", f"Unsupported grant type {kind}.")
    name = str(body.get("client_name") or "MCP client").strip()[:200] or "MCP client"
    async with _sessions(request)() as s:
        if not await remote_enabled(s):
            return _off()
        # Forget the old clients nobody authorized, then keep the total in check.
        cutoff = iso(datetime.now(UTC) - IDLE_CLIENT)
        used = select(OAuthGrant.client_id)
        await s.execute(
            delete(OAuthClient).where(OAuthClient.created_at < cutoff, OAuthClient.id.not_in(used))
        )
        total = await s.scalar(select(func.count()).select_from(OAuthClient)) or 0
        if total >= MAX_CLIENTS:
            return _oauth_error(
                "invalid_client_metadata", "Too many registered clients; try again later.", 429
            )
        now = utcnow()
        client = OAuthClient(
            id=f"ngk_{secrets.token_urlsafe(24)}",
            product_id=PRODUCT_STANDALONE,
            name=name,
            redirect_uris=list(uris),
            created_at=now,
        )
        s.add(client)
        await s.commit()
    issued = int(datetime.now(UTC).timestamp())
    return JSONResponse(
        {
            "client_id": client.id,
            "client_id_issued_at": issued,
            "client_name": name,
            "redirect_uris": list(uris),
            "grant_types": ["authorization_code", "refresh_token"],
            "response_types": ["code"],
            "token_endpoint_auth_method": "none",
            "scope": SCOPE,
        },
        status_code=201,
        headers={"Cache-Control": "no-store"},
    )


# ---------------------------------------------------------------------------
# the login and consent page
# ---------------------------------------------------------------------------

_AUTH_PARAMS = (
    "response_type",
    "client_id",
    "redirect_uri",
    "state",
    "scope",
    "code_challenge",
    "code_challenge_method",
    "resource",
)

_PAGE = """<!doctype html>
<html lang="{lang}">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<meta name="robots" content="noindex">
<title>{title}</title>
<style>
  body {{ font-family: system-ui, -apple-system, "Segoe UI", sans-serif; background: #f4f5f7;
         color: #1f2328; margin: 0; display: grid; place-items: center; min-height: 100vh; }}
  main {{ background: #fff; border: 1px solid #d0d7de; border-radius: 12px; padding: 28px;
          width: min(420px, 92vw); box-shadow: 0 4px 18px rgba(0,0,0,.06); }}
  h1 {{ font-size: 1.25rem; margin: 0 0 6px; }}
  p {{ line-height: 1.45; }}
  .mini {{ color: #57606a; font-size: .85rem; }}
  label {{ display: grid; gap: 4px; margin: 12px 0; font-size: .9rem; }}
  input {{ font: inherit; padding: 8px 10px; border: 1px solid #d0d7de; border-radius: 6px; }}
  .acoes {{ display: flex; gap: 8px; margin-top: 18px; }}
  button {{ font: inherit; padding: 8px 14px; border-radius: 6px; border: 1px solid #1f6feb;
            background: #1f6feb; color: #fff; cursor: pointer; }}
  button.sec {{ background: #fff; color: #1f2328; border-color: #d0d7de; }}
  .erro {{ background: #ffebe9; border: 1px solid #ff8182; border-radius: 6px; padding: 8px 10px; }}
  ul {{ padding-left: 18px; }}
</style>
</head>
<body>
<main>
{content}
</main>
</body>
</html>"""


def _page_locale(request: Request) -> str:
    accept = (request.headers.get("accept-language") or "").lower()
    return texts.EN if accept.startswith("en") else texts.PT_BR


def _page(request: Request, content: str, status: int = 200) -> HTMLResponse:
    lang = "en" if texts.locale() == texts.EN else "pt-BR"
    body = _PAGE.format(lang=lang, title=html.escape(_("Connect to the Nagare")), content=content)
    return HTMLResponse(
        body,
        status_code=status,
        headers={
            "X-Frame-Options": "DENY",
            "Content-Security-Policy": (
                "default-src 'none'; style-src 'unsafe-inline'; form-action 'self' https: "
                "http://localhost:* http://127.0.0.1:*; frame-ancestors 'none'"
            ),
            "Cache-Control": "no-store",
            "Referrer-Policy": "no-referrer",
        },
    )


def _error_page(request: Request, message: str, status: int = 400) -> HTMLResponse:
    return _page(
        request,
        f"<h1>{html.escape(_('Connect to the Nagare'))}</h1>"
        f'<p class="erro" role="alert">{html.escape(message)}</p>',
        status,
    )


def _consent_page(
    request: Request, params: dict[str, str], client: OAuthClient, error: str | None = None
) -> HTMLResponse:
    host = urllib.parse.urlsplit(params["redirect_uri"]).netloc
    hidden = "".join(
        f'<input type="hidden" name="{k}" value="{html.escape(params.get(k, ""))}">'
        for k in _AUTH_PARAMS
        if params.get(k)
    )
    alert = f'<p class="erro" role="alert">{html.escape(error)}</p>' if error else ""
    content = f"""
<h1>{html.escape(_("Connect to the Nagare"))}</h1>
<p>{html.escape(_("{client} wants to use the Nagare as you.", client=client.name))}</p>
<ul class="mini">
  <li>{html.escape(_("It will read and change the boards with your role's permissions."))}</li>
  <li>{html.escape(_("Return address: {host}", host=host))}</li>
  <li>{html.escape(_("You can revoke this access in Admin › IA › MCP remoto."))}</li>
</ul>
{alert}
<form method="post" action="{html.escape(base_url())}/oauth/authorize">
  {hidden}
  <label>{html.escape(_("E-mail"))}
    <input type="email" name="email" autocomplete="username" required autofocus></label>
  <label>{html.escape(_("Password"))}
    <input type="password" name="password" autocomplete="current-password" required></label>
  <div class="acoes">
    <button type="submit" name="action" value="allow">{html.escape(_("Allow"))}</button>
    <button type="submit" name="action" value="deny" class="sec" formnovalidate>
      {html.escape(_("Cancel"))}</button>
  </div>
</form>"""
    return _page(request, content)


def _redirect(uri: str, **params: str | None) -> RedirectResponse:
    clean = {k: v for k, v in params.items() if v}
    sep = "&" if urllib.parse.urlsplit(uri).query else "?"
    return RedirectResponse(f"{uri}{sep}{urllib.parse.urlencode(clean)}", status_code=302)


async def _check_request(
    s: AsyncSession, params: dict[str, str]
) -> tuple[OAuthClient | None, str | None, str | None]:
    """The client, and either an error for the page (bad client or address) or one for the
    return address (the rest)."""
    client = await s.get(OAuthClient, params.get("client_id") or "-")
    if client is None:
        return None, _("This application is not registered with the Nagare."), None
    uri = params.get("redirect_uri") or ""
    if not uri and len(client.redirect_uris) == 1:
        uri = client.redirect_uris[0]
        params["redirect_uri"] = uri
    if uri not in client.redirect_uris:
        return client, _("The return address is not the one this application registered."), None
    if params.get("response_type") != "code":
        return client, None, "unsupported_response_type"
    if not params.get("code_challenge") or params.get("code_challenge_method") != "S256":
        return client, None, "invalid_request"
    scope = params.get("scope") or SCOPE
    if any(part not in (SCOPE, "openid", "offline_access") for part in scope.split()):
        return client, None, "invalid_scope"
    return client, None, None


@router.get("/oauth/authorize")
async def authorize_page(request: Request) -> Response:
    token = texts.set_locale(_page_locale(request))
    try:
        params = {k: str(v) for k, v in request.query_params.items() if k in _AUTH_PARAMS}
        async with _sessions(request)() as s:
            if not await remote_enabled(s):
                return _error_page(
                    request, _("The remote MCP of this Nagare is switched off."), 403
                )
            client, page_error, redirect_error = await _check_request(s, params)
        if page_error or client is None:
            return _error_page(request, page_error or "")
        if redirect_error:
            return _redirect(
                params["redirect_uri"],
                error=redirect_error,
                state=params.get("state"),
                iss=base_url(),
            )
        return _consent_page(request, params, client)
    finally:
        texts.current_locale.reset(token)


@router.post("/oauth/authorize")
async def authorize_submit(request: Request) -> Response:
    from .routers.auth import (
        _assert_not_locked,
        _clear_failures,
        _dummy_hash,
        _register_failure,
        throttle_key,
    )

    token = texts.set_locale(_page_locale(request))
    try:
        form = {
            k: v[0]
            for k, v in urllib.parse.parse_qs(
                (await request.body()).decode("utf-8", "replace"), keep_blank_values=True
            ).items()
        }
        params = {k: form[k] for k in _AUTH_PARAMS if form.get(k)}
        async with _sessions(request)() as s:
            if not await remote_enabled(s):
                return _error_page(
                    request, _("The remote MCP of this Nagare is switched off."), 403
                )
            client, page_error, redirect_error = await _check_request(s, params)
            if page_error or client is None:
                return _error_page(request, page_error or "")
            back = params["redirect_uri"]
            if redirect_error:
                return _redirect(
                    back, error=redirect_error, state=params.get("state"), iss=base_url()
                )
            if form.get("action") != "allow":
                return _redirect(
                    back, error="access_denied", state=params.get("state"), iss=base_url()
                )
            email = (form.get("email") or "").strip().lower()
            key = throttle_key(email, request.client.host if request.client else None)
            try:
                _assert_not_locked(key)
            except ApiError as exc:
                return _consent_page(request, params, client, exc.message)
            row = as_dict(await s.scalar(select(User).where(func.lower(User.email) == email)))
            hashed = row["password_hash"] if row else None
            if (
                not verify_password(form.get("password") or "", hashed or _dummy_hash())
                or not hashed
            ):
                _register_failure(key)
                return _consent_page(request, params, client, _("Email or password is incorrect."))
            _clear_failures(key)
            if row is None or not row["is_active"] or row["role"] in ("system", "simulator"):
                return _consent_page(
                    request, params, client, _("This account cannot authorize applications.")
                )
            code = secrets.token_urlsafe(32)
            now = datetime.now(UTC)
            s.add(
                OAuthGrant(
                    product_id=PRODUCT_STANDALONE,
                    client_id=client.id,
                    user_id=row["id"],
                    redirect_uri=back,
                    scope=SCOPE,
                    code_hash=_hash(code),
                    code_challenge=params["code_challenge"],
                    code_expires_at=iso(now + CODE_TTL),
                    created_at=iso(now),
                )
            )
            client.last_used_at = iso(now)
            await s.commit()
            log.info("mcp_remote.authorized client=%s user=%s", client.id, row["id"])
        return _redirect(back, code=code, state=params.get("state"), iss=base_url())
    finally:
        texts.current_locale.reset(token)


# ---------------------------------------------------------------------------
# tokens
# ---------------------------------------------------------------------------


def _access_token(user: dict[str, Any], grant: OAuthGrant) -> str:
    return encode_token(
        sub=user["id"],
        role=user["role"],
        ttl_seconds=ACCESS_TTL_S,
        extra_claims={"grant": grant.id, "aud": mcp_url(), "scope": SCOPE},
    )


def _pkce_ok(verifier: str, challenge: str | None) -> bool:
    if not challenge or not 43 <= len(verifier) <= 128:
        return False
    digest = hashlib.sha256(verifier.encode("ascii", "replace")).digest()
    expected = base64.urlsafe_b64encode(digest).rstrip(b"=").decode("ascii")
    return secrets.compare_digest(expected, challenge)


async def _tokens(s: AsyncSession, grant: OAuthGrant) -> JSONResponse:
    user = as_dict(await s.get(User, grant.user_id))
    if user is None or not user["is_active"]:
        await s.delete(grant)
        await s.commit()
        return _oauth_error("invalid_grant", "The account behind this access is gone or off.")
    refresh = secrets.token_urlsafe(40)
    now = datetime.now(UTC)
    grant.refresh_hash = _hash(refresh)
    grant.refresh_expires_at = iso(now + REFRESH_TTL)
    grant.last_used_at = iso(now)
    access = _access_token(user, grant)
    await s.commit()
    return JSONResponse(
        {
            "access_token": access,
            "token_type": "Bearer",
            "expires_in": ACCESS_TTL_S,
            "refresh_token": refresh,
            "scope": grant.scope,
        },
        headers={"Cache-Control": "no-store", "Pragma": "no-cache"},
    )


@router.post("/oauth/token")
async def token_endpoint(request: Request) -> JSONResponse:
    raw = (await request.body()).decode("utf-8", "replace")
    if "json" in (request.headers.get("content-type") or ""):
        try:
            loaded = json.loads(raw or "{}")
        except ValueError:
            return _oauth_error("invalid_request", "The body must be form-encoded or JSON.")
        form = {k: str(v) for k, v in (loaded if isinstance(loaded, dict) else {}).items()}
    else:
        form = {k: v[0] for k, v in urllib.parse.parse_qs(raw, keep_blank_values=True).items()}
    kind = form.get("grant_type")
    client_id = form.get("client_id") or ""
    async with _sessions(request)() as s:
        if not await remote_enabled(s):
            return _off()
        now = utcnow()
        if kind == "authorization_code":
            code = form.get("code") or ""
            grant = await s.scalar(select(OAuthGrant).where(OAuthGrant.code_hash == _hash(code)))
            if grant is None or not code:
                return _oauth_error("invalid_grant", "The code is unknown or was already used.")
            expired = (parse_iso(grant.code_expires_at) or datetime.min.replace(tzinfo=UTC)) < (
                parse_iso(now) or datetime.now(UTC)
            )
            # single use: the code dies here, whatever happens next
            grant.code_hash = None
            if (
                expired
                or grant.client_id != client_id
                or (form.get("redirect_uri") or grant.redirect_uri) != grant.redirect_uri
                or not _pkce_ok(form.get("code_verifier") or "", grant.code_challenge)
            ):
                await s.delete(grant)
                await s.commit()
                return _oauth_error(
                    "invalid_grant",
                    "The code, the client, the address or the verifier do not match.",
                )
            grant.code_challenge = None
            return await _tokens(s, grant)
        if kind == "refresh_token":
            refresh = form.get("refresh_token") or ""
            grant = await s.scalar(
                select(OAuthGrant).where(OAuthGrant.refresh_hash == _hash(refresh))
            )
            if grant is None or not refresh or (client_id and grant.client_id != client_id):
                return _oauth_error("invalid_grant", "The refresh token is unknown or was revoked.")
            if (parse_iso(grant.refresh_expires_at) or datetime.min.replace(tzinfo=UTC)) < (
                parse_iso(now) or datetime.now(UTC)
            ):
                await s.delete(grant)
                await s.commit()
                return _oauth_error("invalid_grant", "The refresh token expired; sign in again.")
            return await _tokens(s, grant)
    return _oauth_error("unsupported_grant_type", "Use authorization_code or refresh_token.")


# ---------------------------------------------------------------------------
# /mcp: the Streamable HTTP endpoint
# ---------------------------------------------------------------------------


@lru_cache(maxsize=1)
def _mcp_module() -> ModuleType:
    """``mcp/nagare_mcp.py``, the same server the stdio clients run."""
    path = Path(__file__).resolve().parents[2] / "mcp" / "nagare_mcp.py"
    spec = importlib.util.spec_from_file_location("nagare_mcp_remote", path)
    if spec is None or spec.loader is None:  # pragma: no cover - the file ships with the app
        raise RuntimeError(f"MCP server not found at {path}")
    module = importlib.util.module_from_spec(spec)
    sys.modules.setdefault("nagare_mcp_remote", module)
    spec.loader.exec_module(module)
    return module


class LoopbackClient:
    """The ``NagareClient`` of the MCP, answered by this very app (in-process, no network).

    It runs in a worker thread (the tools are synchronous); each call goes back to the event
    loop and through the whole ASGI app, so every rule of the REST API applies.
    """

    def __init__(self, app: Any, token: str) -> None:
        self.app = app
        self.token = token
        self.base_url = base_url()
        self.identity: dict[str, Any] | None = None

    def ensure_token(self) -> str:
        return self.token

    def whoami(self) -> dict[str, Any]:
        if self.identity is None:
            self.identity = self.get("/auth/me")
        return self.identity

    async def _call(
        self, method: str, path: str, params: dict[str, Any] | None, body: Any
    ) -> httpx.Response:
        clean = {}
        for key, value in (params or {}).items():
            if value is None or value == "":
                continue
            clean[key] = ("true" if value else "false") if isinstance(value, bool) else str(value)
        transport = httpx.ASGITransport(app=self.app)
        async with httpx.AsyncClient(transport=transport, base_url="http://nagare.mcp") as http:
            return await http.request(
                method,
                f"/api/v1{path}",
                params=clean or None,
                json=body,
                headers={
                    "Authorization": f"Bearer {self.token}",
                    "Accept": "application/json",
                    "User-Agent": "nagare-kanban-mcp-remote/1.0",
                },
                timeout=60,
            )

    def _request(
        self, method: str, path: str, params: dict[str, Any] | None = None, body: Any = None
    ) -> Any:
        mcp = _mcp_module()
        response = anyio.from_thread.run(self._call, method, path, params, body)
        raw = response.content
        if response.status_code >= 400:
            raise mcp._api_error(response.status_code, method, path, mcp._decode_json(raw))
        if not raw:
            return {}
        parsed = mcp._decode_json(raw)
        if parsed is None:
            raise mcp.ToolError(f"The API returned a non-JSON body for {method} {path}.")
        return parsed

    def get(self, path: str, params: dict[str, Any] | None = None) -> Any:
        return self._request("GET", path, params=params)

    def post(self, path: str, body: Any = None, params: dict[str, Any] | None = None) -> Any:
        return self._request("POST", path, params=params, body=body if body is not None else {})

    def patch(self, path: str, body: Any = None) -> Any:
        return self._request("PATCH", path, body=body if body is not None else {})

    def put(self, path: str, body: Any = None) -> Any:
        return self._request("PUT", path, body=body if body is not None else {})

    def delete(self, path: str, params: dict[str, Any] | None = None) -> Any:
        return self._request("DELETE", path, params=params)


def _unauthorized(description: str) -> JSONResponse:
    challenge = f'Bearer resource_metadata="{_metadata_url()}", scope="{SCOPE}"' + (
        f', error="invalid_token", error_description="{description}"' if description else ""
    )
    return JSONResponse(
        {"error": "invalid_token", "error_description": description or "Sign in first."},
        status_code=401,
        headers={"WWW-Authenticate": challenge},
    )


def _origin_ok(request: Request) -> bool:
    """A browser may only call from the Nagare itself (DNS rebinding)."""
    origin = request.headers.get("origin")
    if not origin:
        return True
    ours = urllib.parse.urlsplit(base_url())
    theirs = urllib.parse.urlsplit(origin)
    return (theirs.scheme, theirs.netloc) == (ours.scheme, ours.netloc)


@router.post("/mcp")
async def mcp_endpoint(request: Request) -> Response:
    if not _origin_ok(request):
        return JSONResponse({"error": "forbidden_origin"}, status_code=403)
    header = request.headers.get("authorization") or ""
    bearer = header[7:].strip() if header.lower().startswith("bearer ") else ""
    if not bearer:
        return _unauthorized("")
    try:
        claims = decode_token(bearer)
    except TokenError:
        return _unauthorized("The token is invalid or expired.")
    if claims.get("aud") != mcp_url() or not claims.get("grant"):
        return _unauthorized("This token was not issued for the Nagare's MCP.")
    async with _sessions(request)() as s:
        if not await remote_enabled(s):
            return _off()
        grant = await s.get(OAuthGrant, str(claims["grant"]))
        if grant is None or grant.user_id != claims.get("sub"):
            return _unauthorized("This access was revoked.")
        grant.last_used_at = utcnow()
        await s.commit()
    try:
        message = json.loads(await request.body())
    except ValueError:
        return JSONResponse(
            {"jsonrpc": "2.0", "id": None, "error": {"code": -32700, "message": "Invalid JSON."}},
            status_code=400,
        )
    mcp = _mcp_module()
    server = mcp.MCPServer(LoopbackClient(request.app, bearer))
    answer = await run_in_threadpool(server.handle, message)
    if answer is None:
        return Response(status_code=202)
    return JSONResponse(answer, headers={"Cache-Control": "no-store"})


@router.get("/mcp")
@router.delete("/mcp")
async def mcp_other() -> Response:
    """No server-sent stream and no sessions: only POST."""
    return Response(status_code=405, headers={"Allow": "POST"})
