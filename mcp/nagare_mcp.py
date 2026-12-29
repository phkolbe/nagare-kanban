#!/usr/bin/env python
"""Nagare Kanban — Model Context Protocol server (stdio, JSON-RPC 2.0).

Gives an AI agent first-class access to a running Nagare Kanban workspace: read
boards and their WIP state, search cards, create and move work respecting the
forward-only movement policy, open sealed-envelope demands, pull flow metrics and
Kanban Maturity Model readiness, and launch Monte Carlo forecasts.

Since NGK-125 (RM-07, 30/11/2026) it covers the rest of the API too: editing,
commenting, blocking and reordering cards and their checklist; hours and card types;
report client links, schedules, the bell and every flow metric; and administration
(users and roles, board/column/group policies and WIP, projects; flags, plans and the
workspace read only). Each tool is one REST call, so the role of the signed-in person
decides what it may do. ``python nagare_mcp.py --print-tools`` lists all of them.

Since NGK-133 (F1 DevOps, 06/12/2026) it reads the delivery side too, read only: a
card's Delivery tab (environments, links, timeline, proposals), the readiness of a set
of cards and the DevOps integrations. Sending events belongs to the CLI
(``devops/nagare.py``) and the API, not to the MCP.

Dependency-free by design: only ``json``, ``sys``, ``os`` and ``urllib.request``
from the standard library. No MCP SDK, no HTTP client library. It speaks
JSON-RPC 2.0 over newline-delimited stdio, protocol versions ``2025-06-18``,
``2025-03-26`` and ``2024-11-05`` (the one the client asks for).

Since NGK-188 (18/12/2026) the standalone Nagare also serves this same server over the
network at ``/nagare/mcp``, with its own OAuth login (``backend/app/mcp_remote.py``): the
``MCPServer`` below runs inside the app, and its REST calls come back in-process.

-------------------------------------------------------------------------------
Setup
-------------------------------------------------------------------------------

1. Start the app (it serves the API the MCP server talks to)::

       python run.py                      # http://127.0.0.1:8770

2. Register the server with Claude Code::

       claude mcp add nagare \
           --env NAGARE_URL=http://127.0.0.1:8770 \
           --env NAGARE_TOKEN=<jwt from POST /api/v1/auth/login> \
           -- python C:/MyWorkspace/claude-code/meu-kanban/mcp/nagare_mcp.py

   Or, letting the server sign in for itself with workspace credentials::

       claude mcp add nagare \
           --env NAGARE_URL=http://127.0.0.1:8770 \
           --env NAGARE_EMAIL=nagare.master@grupo-sr.com.br \
           --env NAGARE_PASSWORD=teste12345 \
           -- python C:/MyWorkspace/claude-code/meu-kanban/mcp/nagare_mcp.py

3. Or check a ``.mcp.json`` into the repository so the whole team gets it::

       {
         "mcpServers": {
           "nagare": {
             "command": "python",
             "args": ["C:/MyWorkspace/claude-code/meu-kanban/mcp/nagare_mcp.py"],
             "env": {
               "NAGARE_URL": "http://127.0.0.1:8770",
               "NAGARE_TOKEN": "eyJhbGciOiJIUzI1NiIsInR5cCI6IkpXVCJ9..."
             }
           }
         }
       }

   The same block works in Claude Desktop's ``claude_desktop_config.json``.

Environment
    ``NAGARE_URL``       base URL of the running app (default ``http://127.0.0.1:8770``)
    ``NAGARE_TOKEN``     bearer token; takes precedence over email/password
    ``NAGARE_EMAIL``     workspace login used to mint a token on demand
    ``NAGARE_PASSWORD``  password for ``NAGARE_EMAIL``
    ``NAGARE_TIMEOUT``   per-request timeout in seconds (default ``30``)

Command line
    ``--selftest``  drive a scripted initialize / tools/list / tools/call round
                    trip through the real dispatcher against a live server and
                    print every result (exit code 1 on any failure)
    ``--url``, ``--token``, ``--email``, ``--password``, ``--timeout``
                    override the environment
    ``--verbose``   echo every JSON-RPC frame to stderr

The ``mcp_server`` feature flag (Business plan) gates the integration in the
product; this process only needs a token whose role may perform the action.
Card writes are attributed to the authenticated user and recorded with
``source = "mcp"`` in ``card_movements``.
"""

from __future__ import annotations

import argparse
import json
import os
import sys
import urllib.error
import urllib.parse
import urllib.request
from collections.abc import Callable, Iterable
from datetime import date
from typing import Any

SERVER_NAME = "nagare-kanban"
SERVER_VERSION = "1.0.0"
PROTOCOL_VERSION = "2024-11-05"
#: The versions this server answers (NGK-188): the remote MCP's clients speak the newer ones.
SUPPORTED_PROTOCOL_VERSIONS = ("2025-06-18", "2025-03-26", "2024-11-05")

DEFAULT_URL = "http://127.0.0.1:8770"
API_PREFIX = "/api/v1"

# JSON-RPC 2.0 reserved codes.
PARSE_ERROR = -32700
INVALID_REQUEST = -32600
METHOD_NOT_FOUND = -32601
INVALID_PARAMS = -32602
INTERNAL_ERROR = -32603

INSTRUCTIONS = (
    "Nagare Kanban is a flow-management board split by a commitment point: an "
    "upstream (discovery) half where options are kept open, and a downstream "
    "(delivery) half that is a pull system with WIP limits. Cards move forward "
    "only; a backward move is rejected unless the board allows rework (then it "
    "needs rework_category and rework_reason) or an administrator forces it. "
    "Before creating or moving work, read the board with get_board to learn the "
    "column ids, their kind (queue = wait time, activity = touch time) and the "
    "current WIP state. WIP limits are a signal by default: a move over a limit "
    "passes, comes back with wip_breaches and is signalled to the people who run "
    "the board — prefer finishing work to starting more. Only when the product's "
    "wip_policy is block is it refused with wip_limit_exceeded. Sealed envelope demands must be "
    "opened with open_envelope before they can move. While a project is on_hold none "
    "of its cards moves, in any direction: the call is refused with project_on_hold. "
    "Do not reactivate a project on your own; ask the person. Prefer the probabilistic "
    "answers from get_metrics_summary and run_forecast over estimates."
)


# ---------------------------------------------------------------------------
# transport-level helpers
# ---------------------------------------------------------------------------


def _log(message: str) -> None:
    """Diagnostics go to stderr; stdout carries protocol frames only."""
    print(message, file=sys.stderr, flush=True)


class ToolError(Exception):
    """A tool failed in a way the model should see and can act on."""

    def __init__(self, message: str, details: dict[str, Any] | None = None) -> None:
        super().__init__(message)
        self.message = message
        self.details = details or {}


# ---------------------------------------------------------------------------
# REST client
# ---------------------------------------------------------------------------


class NagareClient:
    """Minimal JSON client for the Nagare REST API.

    Authentication is resolved lazily and re-resolved once on a 401, so a long
    running MCP session survives token expiry when credentials are configured.
    """

    def __init__(
        self,
        base_url: str = DEFAULT_URL,
        token: str | None = None,
        email: str | None = None,
        password: str | None = None,
        timeout: float = 30.0,
    ) -> None:
        self.base_url = base_url.rstrip("/")
        self.token = token or None
        self.email = email or None
        self.password = password or None
        self.timeout = timeout
        self._static_token = bool(token)
        self.identity: dict[str, Any] | None = None

    # -- auth ---------------------------------------------------------------

    def _login(self) -> str:
        """Exchange configured credentials for a bearer token."""
        if not (self.email and self.password):
            raise ToolError(
                "No Nagare credentials configured. Set NAGARE_TOKEN, or set "
                "NAGARE_EMAIL and NAGARE_PASSWORD so the MCP server can sign in.",
                {"base_url": self.base_url},
            )
        payload = self._request(
            "POST",
            "/auth/login",
            body={"email": self.email, "password": self.password},
            authenticated=False,
        )
        token = payload.get("access_token")
        if not isinstance(token, str) or not token:
            raise ToolError("The login response did not contain an access token.")
        self.token = token
        self.identity = payload.get("user")
        return token

    def ensure_token(self) -> str:
        """Return a usable bearer token, signing in if necessary."""
        if self.token:
            return self.token
        return self._login()

    def whoami(self) -> dict[str, Any]:
        """The authenticated user (``GET /auth/me``), cached for the session."""
        if self.identity is None:
            self.identity = self.get("/auth/me")
        return self.identity

    # -- plumbing -----------------------------------------------------------

    def _url(self, path: str, params: dict[str, Any] | None = None) -> str:
        url = f"{self.base_url}{API_PREFIX}{path}"
        clean = {k: v for k, v in (params or {}).items() if v is not None and v != ""}
        if clean:
            encoded = {}
            for key, value in clean.items():
                if isinstance(value, bool):
                    encoded[key] = "true" if value else "false"
                else:
                    encoded[key] = str(value)
            url = f"{url}?{urllib.parse.urlencode(encoded)}"
        return url

    def _request(
        self,
        method: str,
        path: str,
        params: dict[str, Any] | None = None,
        body: Any = None,
        authenticated: bool = True,
        _retry: bool = True,
    ) -> Any:
        url = self._url(path, params)
        data = None
        headers = {
            "Accept": "application/json",
            "User-Agent": f"{SERVER_NAME}-mcp/{SERVER_VERSION}",
        }
        if body is not None:
            data = json.dumps(body).encode("utf-8")
            headers["Content-Type"] = "application/json"
        if authenticated:
            headers["Authorization"] = f"Bearer {self.ensure_token()}"

        request = urllib.request.Request(url, data=data, headers=headers, method=method)
        try:
            with urllib.request.urlopen(request, timeout=self.timeout) as response:
                raw = response.read()
        except urllib.error.HTTPError as exc:
            raw = exc.read()
            detail = _decode_json(raw)
            if (
                exc.code == 401
                and authenticated
                and _retry
                and not self._static_token
                and self.email
                and self.password
            ):
                # The cached token expired or was revoked: mint a new one once.
                self.token = None
                self.identity = None
                return self._request(method, path, params, body, authenticated, _retry=False)
            raise _api_error(exc.code, method, url, detail) from None
        except urllib.error.URLError as exc:
            raise ToolError(
                f"Cannot reach the Nagare API at {self.base_url} ({exc.reason}). "
                "Start it with `python run.py` or set NAGARE_URL.",
                {"url": url},
            ) from None
        except TimeoutError:
            raise ToolError(
                f"The Nagare API did not answer within {self.timeout:g}s ({method} {path}).",
                {"url": url},
            ) from None

        if not raw:
            return {}
        parsed = _decode_json(raw)
        if parsed is None:
            raise ToolError(f"The API returned a non-JSON body for {method} {path}.")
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


def _decode_json(raw: bytes) -> Any:
    try:
        return json.loads(raw.decode("utf-8"))
    except (ValueError, UnicodeDecodeError):
        return None


def _api_error(status: int, method: str, url: str, detail: Any) -> ToolError:
    """Turn the Nagare error envelope into a message a model can act on."""
    code = "http_error"
    message = f"{method} {url} failed with HTTP {status}."
    details: dict[str, Any] = {}
    if isinstance(detail, dict) and isinstance(detail.get("error"), dict):
        envelope = detail["error"]
        code = str(envelope.get("code") or code)
        message = str(envelope.get("message") or message)
        details = envelope.get("details") or {}
    elif isinstance(detail, dict) and detail.get("detail"):
        message = str(detail["detail"])

    hint = _HINTS.get(code)
    text = f"[{code}] {message}" if code != "http_error" else message
    if hint:
        text = f"{text}\nHint: {hint}"
    return ToolError(
        text, {"code": code, "status": status, **({"details": details} if details else {})}
    )


#: Extra guidance attached to the error codes an agent is most likely to hit.
_HINTS: dict[str, str] = {
    "backward_move_blocked": (
        "Nagare is a pull system: cards move forward only. Re-read the board to "
        "confirm the column order, or ask an administrator to force the move."
    ),
    "wip_limit_exceeded": (
        "The product's wip_policy is block and the target column, its group or the whole "
        "flow is at its WIP maximum. Finish or unblock something already in progress "
        "instead of starting more."
    ),
    "rework_reason_required": (
        "Sending a card back on this board is a rework: pass rework_category (defect, "
        "acceptance_not_met, requirement_changed, technical_impediment, other) and a "
        "rework_reason written by the person."
    ),
    "rework_after_delivery": "A delivered card is not sent back: create a new card instead.",
    "rework_not_allowed": "This board does not allow rework; the move back is not possible.",
    "envelope_sealed": "Call open_envelope on this card before moving it.",
    "project_on_hold": (
        "The card's project is on hold, so none of its cards moves until someone sets the "
        "project back to active. Tell the person which project it is (details.project_key, "
        "on_hold_since, on_hold_reason) and let them decide; do not change its status to get "
        "the card through. New demand is still welcome in the board's first column."
    ),
    "feature_disabled": "A workspace administrator has switched this feature off.",
    "plan_upgrade_required": "This capability belongs to a higher plan tier.",
    "forbidden": "The authenticated role may not do this. Check GET /users/roles for the matrix.",
    "insufficient_role": "The authenticated role may not do this. Check GET /users/roles for the matrix.",
    "not_found": "Check the id: list_boards, list_cards and list_projects return the canonical ids.",
    "validation_error": "One or more arguments were rejected; see details.fields.",
    "unauthorized": "The token is missing or expired. Set NAGARE_TOKEN or NAGARE_EMAIL/NAGARE_PASSWORD.",
    "invalid_token": "The token is malformed or signed with a different secret.",
    "token_expired": "The token expired; restart the MCP server or supply a fresh NAGARE_TOKEN.",
    "standalone_only": "This tool needs the standalone Nagare login, not a Pampufa token.",
    "interactive_login_denied": "The system identity cannot sign in interactively; use a human account.",
}


# ---------------------------------------------------------------------------
# payload shaping — keep tool results small enough to reason about
# ---------------------------------------------------------------------------


def _pick(source: Any, *keys: str) -> dict[str, Any]:
    if not isinstance(source, dict):
        return {}
    return {k: source[k] for k in keys if k in source and source[k] is not None}


def _items(payload: Any) -> list[Any]:
    """Unwrap ``{"items": [...], "total": n}`` or accept a bare list."""
    if isinstance(payload, dict):
        value = payload.get("items")
        return list(value) if isinstance(value, list) else []
    return list(payload) if isinstance(payload, list) else []


def _compact_board(board: dict[str, Any]) -> dict[str, Any]:
    return _pick(
        board,
        "id",
        "name",
        "slug",
        "kind",
        "description",
        "wip_min",
        "wip_max",
        "sle_days",
        "sle_percentile",
        "count_envelope_in_metrics",
        "confirm_moves",
        "allow_rework",
        "explicit_policies",
        "policies_active",
        "wip_policy",
        "archived",
        "card_count",
        "source_board_id",
    )


def _compact_card(card: dict[str, Any]) -> dict[str, Any]:
    out = _pick(
        card,
        "id",
        "key",
        "title",
        "board_id",
        "column_id",
        "project_id",
        "project_key",
        "service_class",
        "demand_type",
        "value_area",
        "size",
        "assignee_id",
        "assignee_name",
        "envelope_state",
        "due_date",
        "age_days",
        "committed_at",
        "delivered_at",
        "created_at",
    )
    if card.get("is_blocked"):
        out["is_blocked"] = True
    tags = card.get("tags")
    if tags:
        out["tags"] = tags
    if card.get("task_total"):
        out["tasks"] = f"{card.get('task_done', 0)}/{card['task_total']}"
    return out


def _compact_movement(movement: dict[str, Any]) -> dict[str, Any]:
    return _pick(
        movement,
        "moved_at",
        "from_column_name",
        "to_column_name",
        "from_column_id",
        "to_column_id",
        "seconds_in_from_column",
        "moved_by_name",
        "is_backward",
        "source",
        "note",
        "rework_category",
        "rework_reason",
        "wip_breaches",
        "policy_unmet",
    )


def _wip_line(cell: dict[str, Any] | None) -> dict[str, Any]:
    if not isinstance(cell, dict):
        return {}
    return _pick(cell, "count", "min", "max", "state")


# ---------------------------------------------------------------------------
# tool implementations
# ---------------------------------------------------------------------------


def tool_list_boards(client: NagareClient, args: dict[str, Any]) -> dict[str, Any]:
    payload = client.get("/boards", {"kind": args.get("kind")})
    boards = [_compact_board(b) for b in _items(payload)]
    if not args.get("include_archived"):
        boards = [b for b in boards if not b.get("archived")]
    return {"boards": boards, "total": len(boards)}


def tool_get_board(client: NagareClient, args: dict[str, Any]) -> dict[str, Any]:
    board_id = _require(args, "board_id")
    detail = client.get(f"/boards/{urllib.parse.quote(board_id)}")
    board = detail.get("board") if isinstance(detail.get("board"), dict) else detail
    columns = detail.get("columns") or board.get("columns") or []
    groups = detail.get("groups") or board.get("groups") or []

    wip: dict[str, Any] = {}
    try:
        wip = client.get(f"/boards/{urllib.parse.quote(board_id)}/wip") or {}
    except ToolError:
        # WIP is a convenience overlay; a board is still worth returning without it.
        wip = {}
    column_wip = wip.get("columns") or {}
    group_wip = wip.get("groups") or {}

    out_columns = []
    for column in sorted(columns, key=lambda c: c.get("position", 0)):
        row = _pick(
            column,
            "id",
            "name",
            "position",
            "segment",
            "kind",
            "group_id",
            "wip_min",
            "wip_max",
            "description",
        )
        if column.get("exit_criteria"):
            # NGK-159 (PE1): what must be done to leave the column (when the board uses it).
            row["exit_criteria"] = column["exit_criteria"]
        if column.get("is_commitment_point"):
            row["is_commitment_point"] = True
        if column.get("is_delivery_point"):
            row["is_delivery_point"] = True
        cell = _wip_line(column_wip.get(column.get("id")))
        if cell:
            row["wip"] = cell
        out_columns.append(row)

    out_groups = []
    for group in sorted(groups, key=lambda g: g.get("position", 0)):
        row = _pick(group, "id", "name", "position", "wip_min", "wip_max")
        cell = _wip_line(group_wip.get(group.get("id")))
        if cell:
            row["wip"] = cell
        out_groups.append(row)

    return {
        "board": _compact_board(board),
        "groups": out_groups,
        "columns": out_columns,
        "flow_wip": _wip_line(wip.get("flow")),
        "commitment_point": next(
            (c["name"] for c in out_columns if c.get("is_commitment_point")), None
        ),
        "delivery_point": next(
            (c["name"] for c in out_columns if c.get("is_delivery_point")), None
        ),
    }


_CARD_FILTERS = (
    "board_id",
    "project_id",
    "service_class",
    "assignee_id",
    "segment",
    "column_id",
    "tag",
    "q",
    "is_blocked",
    "demand_type",
    "value_area",
    "size",
    "due_before",
    "archived",
)


def tool_list_cards(client: NagareClient, args: dict[str, Any]) -> dict[str, Any]:
    params = {key: args.get(key) for key in _CARD_FILTERS}
    # NGK-124: the server pages (limit/offset); has_more says a next page exists.
    limit = max(1, min(int(args.get("limit") or 50), 500))
    offset = max(0, int(args.get("offset") or 0))
    params.update({"limit": limit, "offset": offset})
    payload = client.get("/cards", params)
    cards = _items(payload)[:limit]
    total = payload.get("total") if isinstance(payload, dict) else None
    total = total if isinstance(total, int) else offset + len(cards)
    result: dict[str, Any] = {
        "cards": [_compact_card(c) for c in cards],
        "returned": len(cards),
        "offset": offset,
        "total": total,
    }
    if offset + len(cards) < total:
        result["truncated"] = True
        result["next_offset"] = offset + len(cards)
    return result


def tool_get_card(client: NagareClient, args: dict[str, Any]) -> dict[str, Any]:
    card_id = _require(args, "card_id")
    card = client.get(f"/cards/{urllib.parse.quote(card_id)}")
    out = dict(card)
    if not out.get("custom_fields"):
        out.pop("custom_fields", None)
    movements = out.get("movements")
    if isinstance(movements, list):
        out["movements"] = [_compact_movement(m) for m in movements]
    if args.get("include_history"):
        history = client.get(f"/cards/{urllib.parse.quote(card_id)}/history")
        out["events"] = history.get("events", [])
        if isinstance(history.get("movements"), list):
            out["movements"] = [_compact_movement(m) for m in history["movements"]]
    return out


_CARD_CREATE_FIELDS = (
    "board_id",
    "title",
    "column_id",
    "project_id",
    "description",
    "service_class",
    "assignee_id",
    "requester",
    "size",
    "value_area",
    "demand_type",
    "due_date",
    "tags",
    "custom_fields",
)


def tool_create_card(client: NagareClient, args: dict[str, Any]) -> dict[str, Any]:
    _require(args, "board_id")
    _require(args, "title")
    body = {k: args[k] for k in _CARD_CREATE_FIELDS if args.get(k) is not None}
    card = client.post("/cards", body)
    return {"created": True, "card": _compact_card(card)}


def tool_move_card(client: NagareClient, args: dict[str, Any]) -> dict[str, Any]:
    card_id = _require(args, "card_id")
    body = {"to_column_id": _require(args, "to_column_id")}
    if args.get("note"):
        body["note"] = args["note"]
    if args.get("force"):
        body["force"] = True
    for key in ("rework_category", "rework_reason"):
        if args.get(key):
            body[key] = args[key]
    checked = args.get("policy_checked")
    if args.get("policy_all_met"):
        # NGK-159 (PE3): the agent says every exit criterion of the current column is met.
        card = client.get(f"/cards/{urllib.parse.quote(card_id)}")
        board = client.get(f"/boards/{urllib.parse.quote(card.get('board_id') or '')}")
        column = next(
            (c for c in board.get("columns") or [] if c.get("id") == card.get("column_id")), {}
        )
        checked = list(column.get("exit_criteria") or [])
    if checked is not None:
        body["policy_checked"] = list(checked)
    result = client.post(f"/cards/{urllib.parse.quote(card_id)}/move", body)
    out: dict[str, Any] = {
        "moved": True,
        "card": _compact_card(result.get("card") or {}),
        "movement": _compact_movement(result.get("movement") or {}),
    }
    for key in ("wip_override", "committed", "delivered", "is_rework"):
        if result.get(key):
            out[key] = True
    if result.get("wip_breaches"):
        out["wip_breaches"] = result["wip_breaches"]
    if result.get("policy_unmet"):
        out["policy_unmet"] = result["policy_unmet"]
    if result.get("warnings"):
        out["warnings"] = result["warnings"]
    flow = (result.get("wip") or {}).get("flow") if isinstance(result.get("wip"), dict) else None
    if flow:
        out["flow_wip"] = _wip_line(flow)
    return out


def tool_open_envelope(client: NagareClient, args: dict[str, Any]) -> dict[str, Any]:
    card_id = _require(args, "card_id")
    result = client.post(f"/cards/{urllib.parse.quote(card_id)}/open-envelope")
    card = result.get("card") if isinstance(result, dict) and "card" in result else result
    return {"opened": True, "card": _compact_card(card or {})}


def tool_list_projects(client: NagareClient, args: dict[str, Any]) -> dict[str, Any]:
    payload = client.get("/projects", {"status": args.get("status"), "q": args.get("q")})
    projects = [
        _pick(
            p,
            "id",
            "key",
            "name",
            "status",
            "on_hold_since",
            "on_hold_reason",
            "description",
            "owner_name",
            "target_date",
            "card_count",
            "sealed_count",
            "opened_count",
            "delivered_count",
            "in_flight_count",
            "forecast_health",
        )
        for p in _items(payload)
    ]
    return {"projects": projects, "total": len(projects)}


_DEMAND_FIELDS = (
    "title",
    "board_id",
    "description",
    "requester",
    "service_class",
    "value_area",
    "demand_type",
    "size",
    "due_date",
    "tags",
    "sealed",
)


def tool_create_demand(client: NagareClient, args: dict[str, Any]) -> dict[str, Any]:
    project_id = _require(args, "project_id")
    _require(args, "title")
    body = {k: args[k] for k in _DEMAND_FIELDS if args.get(k) is not None}
    card = client.post(f"/projects/{urllib.parse.quote(project_id)}/demands", body)
    card = card.get("card") if isinstance(card, dict) and "card" in card else card
    return {"created": True, "demand": _compact_card(card or {})}


_METRIC_FILTERS = ("from", "to", "project_id", "service_class", "segment")


def tool_get_metrics_summary(client: NagareClient, args: dict[str, Any]) -> dict[str, Any]:
    board_id = _require(args, "board_id")
    params = {key: args.get(key) for key in _METRIC_FILTERS}
    payload = client.get(f"/boards/{urllib.parse.quote(board_id)}/metrics/summary", params)
    metrics = payload.get("metrics") if isinstance(payload, dict) else None
    if isinstance(metrics, dict):
        trimmed = {}
        for key, metric in metrics.items():
            if isinstance(metric, dict):
                trimmed[key] = _pick(
                    metric,
                    "value",
                    "unit",
                    "trend_pct",
                    "previous_value",
                    "sample_size",
                    "low_confidence",
                    "label",
                )
            else:
                trimmed[key] = metric
        payload = dict(payload)
        payload["metrics"] = trimmed
    return payload if isinstance(payload, dict) else {"summary": payload}


def tool_get_kmm_status(client: NagareClient, args: dict[str, Any]) -> dict[str, Any]:
    board_id = _require(args, "board_id")
    payload = client.get(f"/boards/{urllib.parse.quote(board_id)}/metrics/kmm")
    if not isinstance(payload, dict):
        return {"kmm": payload}
    levels = []
    for level in payload.get("levels", []):
        row = _pick(level, "level", "name", "focus", "readiness_pct")
        metrics = level.get("metrics") or []
        row["available"] = [m.get("key") for m in metrics if m.get("available")]
        row["missing"] = [
            {"key": m.get("key"), "why": m.get("why")} for m in metrics if not m.get("available")
        ]
        levels.append(row)
    return {
        "board_id": payload.get("board_id"),
        "current_level": payload.get("current_level"),
        "overall_readiness_pct": payload.get("overall_readiness_pct"),
        "levels": levels,
    }


_FORECAST_PARAM_KEYS = (
    "items",
    "target_date",
    "days",
    "weeks",
    "trials",
    "start_date",
    "throughput_weeks",
    "backlog_size",
    "split_rate",
)


def tool_run_forecast(client: NagareClient, args: dict[str, Any]) -> dict[str, Any]:
    board_id = _require(args, "board_id")
    kind = args.get("kind") or "monte_carlo_when"
    params: dict[str, Any] = {}
    extra = args.get("params")
    if isinstance(extra, dict):
        params.update(extra)
    for key in _FORECAST_PARAM_KEYS:
        if args.get(key) is not None:
            params[key] = args[key]
    if kind == "monte_carlo_when":
        # The tool exposes the friendlier `items`, but the forecast API's parameter is
        # `backlog_size` (SPEC §8). Translate here rather than leaking the engine's
        # vocabulary into the tool schema — and accept either spelling from the caller.
        if "backlog_size" not in params and "items" in params:
            params["backlog_size"] = params.pop("items")
        if "backlog_size" not in params:
            raise ToolError("monte_carlo_when needs `items`: how many work items to forecast.")
    if kind == "monte_carlo_how_many":
        if not ({"target_date", "days", "weeks"} & params.keys()):
            raise ToolError(
                "monte_carlo_how_many needs a horizon: pass `target_date`, `days` or `weeks`."
            )
        # The forecast API reads only `days`; turn the friendlier horizons into it.
        params["days"] = _horizon_days(params)
    body = {"board_id": board_id, "kind": kind, "params": params}
    if args.get("name"):
        body["name"] = args["name"]
    run = client.post("/simulator/runs", body)
    results = run.get("results") if isinstance(run, dict) else None
    out: dict[str, Any] = {
        "run_id": run.get("id") if isinstance(run, dict) else None,
        "kind": kind,
        "params": params,
    }
    if isinstance(results, dict):
        # The full trial histogram is large and rarely useful to a model; the
        # percentiles and the verdict are what a forecast conversation needs.
        out["percentiles"] = results.get("percentiles")
        for key in (
            "summary",
            "verdict",
            "unit",
            "sample_size",
            "trials",
            "forecast",
            "distribution_summary",
        ):
            if results.get(key) is not None:
                out[key] = results[key]
        if out.get("percentiles") is None:
            out["results"] = results
    elif results is not None:
        out["results"] = results
    return out


# ---------------------------------------------------------------------------
# reports (NGK-121, Reports wave 3, 29/11/2026; decision R34: read, issue, schedule)
# ---------------------------------------------------------------------------

_REPORT_SCOPE = (
    "period",
    "date",
    "from",
    "to",
    "board_id",
    "project_id",
    "project_ids",
    "column_id",
    # REP-19 (NGK-206): the impact report
    "board_ids",
    "change_date",
    "bulk_threshold",
)
#: REP-07 (card list): filters that only the live report reads (it is not issued, NGK-122)
_CARD_LIST_FILTERS = ("client", "service_class", "tag", "date_field", "fields")


def _report_params(args: dict[str, Any], keys: tuple[str, ...] = _REPORT_SCOPE) -> dict[str, Any]:
    params: dict[str, Any] = {}
    for key in keys:
        value = args.get(key)
        if isinstance(value, list):
            value = ",".join(str(v) for v in value)
        if value not in (None, ""):
            params[key] = value
    return params


def _cell(value: Any) -> Any:
    if isinstance(value, dict) and "key" in value:
        return f"{value.get('key')} {value.get('title') or ''}".strip()
    return value


def _summarize_document(document: dict[str, Any], max_rows: int = 15) -> dict[str, Any]:
    """The Document trimmed for a conversation: the figures, the tables (first rows) and notes."""
    sections = []
    for section in document.get("sections") or []:
        blocks: list[dict[str, Any]] = []
        for block in section.get("blocks") or []:
            kind = block.get("type")
            if kind == "kpis":
                blocks.append(
                    {
                        "figures": [
                            _pick(
                                item,
                                "label",
                                "value",
                                "unit",
                                "previous",
                                "trend_pct",
                                "low_confidence",
                            )
                            for item in block.get("items") or []
                        ]
                    }
                )
            elif kind == "table":
                rows = block.get("rows") or []
                keys = [c["key"] for c in block.get("columns") or []]
                labels = {c["key"]: c["label"] for c in block.get("columns") or []}
                blocks.append(
                    {
                        "table": block.get("title"),
                        "rows": [
                            {labels[k]: _cell(r.get(k)) for k in keys} for r in rows[:max_rows]
                        ],
                        "more_rows": max(0, len(rows) - max_rows),
                    }
                )
            elif kind == "bars":
                blocks.append(
                    {
                        "bars": block.get("title"),
                        "unit": block.get("unit"),
                        "items": [
                            _pick(i, "label", "value")
                            for i in (block.get("items") or [])[:max_rows]
                        ],
                    }
                )
            elif kind == "note":
                blocks.append({"note": block.get("text")})
        sections.append({"title": section.get("title"), "blocks": blocks})
    return {
        **_pick(document, "code", "title", "subtitle", "generated_at"),
        "period": (document.get("period") or {}).get("label"),
        "previous_period": (document.get("previous") or {}).get("label"),
        "sections": sections,
    }


def tool_list_report_templates(client: NagareClient, args: dict[str, Any]) -> dict[str, Any]:
    payload = client.get("/reports/templates")
    return {
        "templates": [
            _pick(t, "id", "code", "title", "description", "available") for t in _items(payload)
        ]
    }


def tool_get_report(client: NagareClient, args: dict[str, Any]) -> dict[str, Any]:
    template = _require(args, "template")
    params = _report_params(args, _REPORT_SCOPE + _CARD_LIST_FILTERS)
    document = client.get(f"/reports/{urllib.parse.quote(template)}", params)
    return _summarize_document(document if isinstance(document, dict) else {})


def tool_issue_report(client: NagareClient, args: dict[str, Any]) -> dict[str, Any]:
    template = _require(args, "template")
    body = {"template": template, **_report_params(args)}
    if isinstance(body.get("project_ids"), str):
        body["project_ids"] = [p for p in body["project_ids"].split(",") if p]
    issued = client.post("/reports/issued", body)
    out = _pick(issued, "id", "code", "title", "subtitle", "issued_at", "shareable")
    out["period"] = (issued.get("period") or {}).get("label")
    # The screens live under /nagare (NAGARE_URL is https://host/nagare on the home staging).
    screens = (
        client.base_url if client.base_url.endswith("/nagare") else f"{client.base_url}/nagare"
    )
    out["link"] = f"{screens}/reports/issued/{issued.get('id')}"
    return out


def tool_list_issued_reports(client: NagareClient, args: dict[str, Any]) -> dict[str, Any]:
    params = {"limit": args.get("limit") or 20}
    if args.get("template"):
        params["template"] = args["template"]
    payload = client.get("/reports/issued", params)
    return {
        "issued": [
            {
                **_pick(i, "id", "code", "title", "subtitle", "issued_at", "schedule_id"),
                "period": (i.get("period") or {}).get("label"),
                "issued_by": (i.get("issued_by") or {}).get("name"),
            }
            for i in _items(payload)
        ]
    }


def tool_get_issued_report(client: NagareClient, args: dict[str, Any]) -> dict[str, Any]:
    issue_id = _require(args, "issue_id")
    issued = client.get(f"/reports/issued/{urllib.parse.quote(issue_id)}")
    out = _summarize_document(issued.get("document") or {})
    out["issued_at"] = issued.get("issued_at")
    out["issued_by"] = (issued.get("issued_by") or {}).get("name")
    return out


def tool_list_report_schedules(client: NagareClient, args: dict[str, Any]) -> dict[str, Any]:
    payload = client.get("/reports/schedules")
    return {
        "schedules": [
            {
                **_pick(
                    s,
                    "id",
                    "code",
                    "template",
                    "params",
                    "cadence",
                    "weekday",
                    "day",
                    "hour",
                    "active",
                    "next_run_at",
                    "last_run_at",
                    "last_issue_id",
                    "last_error",
                ),
                "owner": (s.get("owner") or {}).get("name"),
            }
            for s in _items(payload)
        ]
    }


def tool_schedule_report(client: NagareClient, args: dict[str, Any]) -> dict[str, Any]:
    body: dict[str, Any] = {"template": _require(args, "template")}
    keys = (
        "cadence",
        "weekday",
        "day",
        "hour",
        "board_id",
        "project_id",
        "project_ids",
        "column_id",
    )
    for key in keys:
        if args.get(key) not in (None, ""):
            body[key] = args[key]
    if isinstance(body.get("project_ids"), str):
        body["project_ids"] = [p for p in body["project_ids"].split(",") if p]
    return client.post("/reports/schedules", body)


def tool_set_report_schedule_active(client: NagareClient, args: dict[str, Any]) -> dict[str, Any]:
    schedule_id = _require(args, "schedule_id")
    if "active" not in args:
        raise ToolError("active is required (true resumes, false pauses).")
    return client.patch(
        f"/reports/schedules/{urllib.parse.quote(schedule_id)}", {"active": bool(args["active"])}
    )


def _horizon_days(params: dict[str, Any]) -> int:
    """The `days` of a how-many forecast from `days`, `weeks` or `target_date`."""
    weeks = params.pop("weeks", None)
    target = params.pop("target_date", None)
    if params.get("days") is not None:
        days = int(params["days"])
    elif weeks is not None:
        days = round(float(weeks) * 7)
    else:
        try:
            start = date.fromisoformat(str(params.get("start_date") or date.today().isoformat()))
            days = (date.fromisoformat(str(target)) - start).days
        except ValueError as error:
            raise ToolError(
                "`target_date` and `start_date` must be ISO dates (YYYY-MM-DD)."
            ) from error
    if days < 1:
        raise ToolError("The forecast horizon must be at least one day after the start date.")
    return days


def _require(args: dict[str, Any], key: str) -> str:
    value = args.get(key)
    if value is None or (isinstance(value, str) and not value.strip()):
        raise ToolError(f"Missing required argument `{key}`.")
    return str(value).strip() if isinstance(value, str) else value


# ---------------------------------------------------------------------------
# tool catalogue
# ---------------------------------------------------------------------------

_SERVICE_CLASSES = ["expedite", "standard", "fixed_date", "intangible"]
_DEMAND_TYPES = ["value", "failure", "maintenance"]
#: The card type is a key of the product's list (GET /card-types, PPLAT-312); the software
#: one below is the default list, so it is a hint, not an enum.
_VALUE_AREA = {
    "type": "string",
    "description": "Card type: a key of the product's list (GET /card-types); the default "
    "list is feature, defect, risk, debt, compliance.",
}
_SIZES = ["xs", "s", "m", "l", "xl"]


def _schema(properties: dict[str, Any], required: Iterable[str] = ()) -> dict[str, Any]:
    return {
        "type": "object",
        "properties": properties,
        "required": list(required),
        "additionalProperties": False,
    }


TOOLS: list[dict[str, Any]] = [
    {
        "name": "list_boards",
        "description": (
            "List the boards in the workspace with their whole-flow WIP limits and "
            "service level expectation. Start here to discover board ids; every "
            "other board-scoped tool takes the id (or the slug) returned by this one."
        ),
        "inputSchema": _schema(
            {
                "kind": {
                    "type": "string",
                    "enum": ["operational", "simulator"],
                    "description": "Restrict to operational boards (real work) or simulator boards (experiments).",
                },
                "include_archived": {
                    "type": "boolean",
                    "default": False,
                    "description": "Include archived boards in the result.",
                },
            }
        ),
    },
    {
        "name": "get_board",
        "description": (
            "Full structure of one board: column groups, ordered columns with their "
            "segment (upstream/downstream) and kind (envelope, queue = wait time, "
            "activity = touch time, done), the commitment and delivery points, and "
            "the live WIP count/limit/state for every column, group and the flow as "
            "a whole. Read this before creating or moving a card so you use real "
            "column ids and respect the limits."
        ),
        "inputSchema": _schema(
            {
                "board_id": {
                    "type": "string",
                    "description": "Board id (UUID) or slug, e.g. 'nagare-flow'.",
                }
            },
            ["board_id"],
        ),
    },
    {
        "name": "list_cards",
        "description": (
            "Search cards with the full filter set. Combine filters freely: they are "
            "ANDed. Returns a compact card projection; call get_card for the detail "
            "of a single card."
        ),
        "inputSchema": _schema(
            {
                "board_id": {"type": "string", "description": "Restrict to one board."},
                "project_id": {"type": "string", "description": "Restrict to one project."},
                "column_id": {"type": "string", "description": "Restrict to one column."},
                "segment": {
                    "type": "string",
                    "enum": ["upstream", "downstream"],
                    "description": "Discovery half or delivery half of the value stream.",
                },
                "service_class": {
                    "type": "string",
                    "enum": _SERVICE_CLASSES,
                    "description": "Class of service policy applied to the card.",
                },
                "assignee_id": {
                    "type": "string",
                    "description": "User id the card is assigned to.",
                },
                "demand_type": {
                    "type": "string",
                    "enum": _DEMAND_TYPES,
                    "description": "value = new demand, failure = rework caused by a defect, maintenance = keeping the lights on.",
                },
                "value_area": _VALUE_AREA,
                "size": {"type": "string", "enum": _SIZES},
                "tag": {"type": "string", "description": "Cards carrying this tag."},
                "q": {
                    "type": "string",
                    "description": "Free-text search over key, title and description.",
                },
                "is_blocked": {
                    "type": "boolean",
                    "description": "Only blocked (true) or only unblocked (false) cards.",
                },
                "due_before": {
                    "type": "string",
                    "description": "ISO date/datetime; cards due strictly before it.",
                },
                "archived": {
                    "type": "boolean",
                    "default": False,
                    "description": "Include archived cards.",
                },
                "limit": {
                    "type": "integer",
                    "minimum": 1,
                    "maximum": 500,
                    "default": 50,
                    "description": "Maximum cards to return in this response (one page).",
                },
                "offset": {
                    "type": "integer",
                    "minimum": 0,
                    "default": 0,
                    "description": "Cards to skip: pass next_offset to read the next page.",
                },
            }
        ),
    },
    {
        "name": "get_card",
        "description": (
            "One card in full: fields, checklist tasks, blockers, comments and its "
            "movement trail (which column, when, and how long it sat in the previous "
            "one). Set include_history to also get the field-level audit events."
        ),
        "inputSchema": _schema(
            {
                "card_id": {"type": "string", "description": "Card id (UUID)."},
                "include_history": {
                    "type": "boolean",
                    "default": False,
                    "description": "Also return the audit event trail (created/moved/updated/blocked...).",
                },
            },
            ["card_id"],
        ),
    },
    {
        "name": "create_card",
        "description": (
            "Create a card on a board. Without column_id the card lands in the first "
            "column of the board. Choose service_class deliberately: 'expedite' "
            "bypasses column WIP limits and should stay rare, 'fixed_date' needs a "
            "due_date, 'intangible' is improvement work with no external deadline. For a "
            "project on hold only the board's entry (its first column or the envelope "
            "column) takes new cards; any other column is refused with project_on_hold."
        ),
        "inputSchema": _schema(
            {
                "board_id": {"type": "string", "description": "Target board id or slug."},
                "title": {"type": "string", "description": "Short, outcome-shaped card title."},
                "column_id": {
                    "type": "string",
                    "description": "Column to create the card in; defaults to the first column.",
                },
                "project_id": {"type": "string", "description": "Project the demand belongs to."},
                "description": {
                    "type": "string",
                    "description": "Longer description, markdown accepted.",
                },
                "service_class": {
                    "type": "string",
                    "enum": _SERVICE_CLASSES,
                    "default": "standard",
                    "description": "Class of service policy.",
                },
                "assignee_id": {"type": "string", "description": "User id to assign."},
                "requester": {"type": "string", "description": "Who asked for this work."},
                "size": {
                    "type": "string",
                    "enum": _SIZES,
                    "description": "Optional relative size.",
                },
                "value_area": _VALUE_AREA,
                "demand_type": {"type": "string", "enum": _DEMAND_TYPES, "default": "value"},
                "due_date": {
                    "type": "string",
                    "description": "ISO date; required in practice for fixed_date cards.",
                },
                "tags": {
                    "type": "array",
                    "items": {"type": "string"},
                    "description": "Free-form tags.",
                },
                "custom_fields": {
                    "type": "object",
                    "description": "Workspace-defined structured fields.",
                    "additionalProperties": True,
                },
            },
            ["board_id", "title"],
        ),
    },
    {
        "name": "move_card",
        "description": (
            "Pull a card into another column. Movement is forward only: a target "
            "earlier in the flow is rejected with backward_move_blocked, unless the "
            "board allows rework (allow_rework, from get_board) — then the move back "
            "is a recorded rework and needs rework_category and rework_reason (a "
            "delivered card never goes back) — or an administrator passes force. "
            "Moving into the commitment point stamps committed_at (once: a rework does "
            "not restart the clock), moving into the delivery point stamps "
            "delivered_at. A target over its WIP maximum passes and is signalled "
            "(wip_override, wip_breaches) under the default wip_policy signal; under "
            "block it is rejected with wip_limit_exceeded (expedite cards pass a full "
            "column). On a board with explicit policies (policies_active, from get_board) "
            "the column being left may have exit_criteria: pass the ones that are met in "
            "policy_checked, or policy_all_met when all are. The move is never refused; "
            "what is not stated is a policy exception (policy_unmet), in the card's "
            "history and in the policy exceptions report (REP-13). While the card's "
            "project is on_hold the move is refused with project_on_hold, whatever the "
            "direction and even with force."
        ),
        "inputSchema": _schema(
            {
                "card_id": {"type": "string", "description": "Card to move."},
                "to_column_id": {
                    "type": "string",
                    "description": "Destination column id, from get_board.",
                },
                "note": {
                    "type": "string",
                    "description": "Why the card moved; stored on the movement record.",
                },
                "force": {
                    "type": "boolean",
                    "default": False,
                    "description": "Master/administrator only: permit a backward move and audit it.",
                },
                "rework_category": {
                    "type": "string",
                    "enum": [
                        "defect",
                        "acceptance_not_met",
                        "requirement_changed",
                        "technical_impediment",
                        "other",
                    ],
                    "description": "Why the card goes back (boards with allow_rework).",
                },
                "rework_reason": {
                    "type": "string",
                    "description": "The person's words for the rework; required with the category.",
                },
                "policy_checked": {
                    "type": "array",
                    "items": {"type": "string"},
                    "maxItems": 20,
                    "description": (
                        "The exit criteria of the column being left that are met, as "
                        "written in get_board (exit_criteria)."
                    ),
                },
                "policy_all_met": {
                    "type": "boolean",
                    "default": False,
                    "description": "Every exit criterion of the column being left is met.",
                },
            },
            ["card_id", "to_column_id"],
        ),
    },
    {
        "name": "open_envelope",
        "description": (
            "Unseal a sealed-envelope demand: reveals it, stamps opened_at and pulls "
            "it into the first real upstream column. Sealed demands cannot be moved "
            "or worked until this is called — that is the point, it keeps unstarted "
            "demand from looking like committed work. Refused with project_on_hold "
            "while the project is on hold."
        ),
        "inputSchema": _schema(
            {"card_id": {"type": "string", "description": "Sealed demand card id."}},
            ["card_id"],
        ),
    },
    {
        "name": "list_projects",
        "description": (
            "List projects with their demand roll-up (sealed, opened, in flight, "
            "delivered) and, for a project on hold, since when and why (on_hold_since, "
            "on_hold_reason). Use the returned project id when creating demands or "
            "filtering cards and metrics."
        ),
        "inputSchema": _schema(
            {
                "status": {
                    "type": "string",
                    "enum": ["discovery", "active", "on_hold", "done", "cancelled"],
                    "description": "Restrict to one project status.",
                },
                "q": {"type": "string", "description": "Free-text search over name and key."},
            }
        ),
    },
    {
        "name": "create_demand",
        "description": (
            "Register a new demand against a project as a sealed envelope in the "
            "board's envelope column. Sealed demand is captured but deliberately not "
            "opened, so the discovery queue stays honest; call open_envelope when the "
            "team is ready to look at it. Pass sealed=false to skip the envelope."
        ),
        "inputSchema": _schema(
            {
                "project_id": {"type": "string", "description": "Project to attach the demand to."},
                "title": {"type": "string", "description": "What is being asked for."},
                "board_id": {
                    "type": "string",
                    "description": "Board to place it on; defaults to the workspace's operational board.",
                },
                "description": {"type": "string", "description": "Context, acceptance, links."},
                "requester": {"type": "string", "description": "Who raised the demand."},
                "service_class": {
                    "type": "string",
                    "enum": _SERVICE_CLASSES,
                    "default": "standard",
                },
                "value_area": _VALUE_AREA,
                "demand_type": {"type": "string", "enum": _DEMAND_TYPES, "default": "value"},
                "size": {"type": "string", "enum": _SIZES},
                "due_date": {"type": "string", "description": "ISO date for fixed-date demands."},
                "tags": {"type": "array", "items": {"type": "string"}},
                "sealed": {
                    "type": "boolean",
                    "default": True,
                    "description": "Create it sealed (default) or already opened.",
                },
            },
            ["project_id", "title"],
        ),
    },
    {
        "name": "get_metrics_summary",
        "description": (
            "Headline flow metrics for a board: lead times (customer, discovery, "
            "system), throughput, WIP, flow efficiency, aging, SLE attainment, "
            "due-date performance, failure demand share, the 50/70/85/95 percentiles "
            "and a Little's Law coherence check. Each metric carries its sample size "
            "and a low_confidence flag — quote that when you report a number."
        ),
        "inputSchema": _schema(
            {
                "board_id": {"type": "string", "description": "Board id or slug."},
                "from": {"type": "string", "description": "ISO date lower bound of the window."},
                "to": {"type": "string", "description": "ISO date upper bound of the window."},
                "project_id": {"type": "string", "description": "Restrict to one project."},
                "service_class": {"type": "string", "enum": _SERVICE_CLASSES},
                "segment": {
                    "type": "string",
                    "enum": ["upstream", "downstream", "unified"],
                    "description": "Which half of the value stream to measure.",
                },
            },
            ["board_id"],
        ),
    },
    {
        "name": "get_kmm_status",
        "description": (
            "Kanban Maturity Model readiness for a board, ML0 to ML6. For each level "
            "it reports which metrics the board can actually produce today, which are "
            "missing and why, and a readiness percentage — useful for advising a team "
            "on the next concrete practice to adopt rather than a vague 'be more mature'."
        ),
        "inputSchema": _schema(
            {"board_id": {"type": "string", "description": "Board id or slug."}},
            ["board_id"],
        ),
    },
    {
        "name": "run_forecast",
        "description": (
            "Run a Monte Carlo forecast from the board's own throughput history and "
            "return the percentile answers. kind='monte_carlo_when' answers 'how long "
            "for N items' (pass items); kind='monte_carlo_how_many' answers 'how many "
            "by a date' (pass target_date, days or weeks). Report the 85th percentile "
            "as the commitment date, never the average."
        ),
        "inputSchema": _schema(
            {
                "board_id": {"type": "string", "description": "Board to forecast from."},
                "kind": {
                    "type": "string",
                    "enum": ["monte_carlo_when", "monte_carlo_how_many"],
                    "default": "monte_carlo_when",
                    "description": "Which question to answer.",
                },
                "items": {
                    "type": "integer",
                    "minimum": 1,
                    "description": "monte_carlo_when: number of work items remaining.",
                },
                "target_date": {
                    "type": "string",
                    "description": "monte_carlo_how_many: ISO date to forecast up to.",
                },
                "days": {
                    "type": "integer",
                    "minimum": 1,
                    "description": "monte_carlo_how_many: horizon in days.",
                },
                "weeks": {
                    "type": "integer",
                    "minimum": 1,
                    "description": "monte_carlo_how_many: horizon in weeks.",
                },
                "trials": {
                    "type": "integer",
                    "minimum": 1000,
                    "maximum": 200000,
                    "description": "Number of simulation trials (default 10000).",
                },
                "name": {"type": "string", "description": "Label stored with the saved run."},
                "params": {
                    "type": "object",
                    "description": "Additional engine parameters passed through untouched.",
                    "additionalProperties": True,
                },
            },
            ["board_id"],
        ),
    },
    {
        "name": "list_report_templates",
        "description": (
            "The reports of the standalone Nagare (REP-01 delivery review, REP-02 project "
            "status, REP-03 hours, REP-04 portfolio, ...): id, code, title, what it shows and "
            "whether the plan unlocks it. Use the id with get_report, issue_report and "
            "schedule_report."
        ),
        "inputSchema": _schema({}),
    },
    {
        "name": "get_report",
        "description": (
            "One report live, for a period, against the previous period: the figures, the "
            "first rows of each table and the notes. Nothing is saved; use issue_report to "
            "freeze a copy."
        ),
        "inputSchema": _schema(
            {
                "template": {
                    "type": "string",
                    "description": "Template id from list_report_templates.",
                },
                **{
                    "period": {
                        "type": "string",
                        "enum": ["week", "month", "custom"],
                        "description": "week (Monday to Sunday), month or custom; default week.",
                    },
                    "date": {
                        "type": "string",
                        "description": "YYYY-MM-DD inside the week or month; default the last complete one.",
                    },
                    "from": {"type": "string", "description": "custom: first day, YYYY-MM-DD."},
                    "to": {"type": "string", "description": "custom: last day, YYYY-MM-DD."},
                    "board_id": {
                        "type": "string",
                        "description": "Board scope (REP-01, 05, 11, 13).",
                    },
                    "project_id": {"type": "string", "description": "Project scope (REP-02)."},
                    "project_ids": {
                        "type": "array",
                        "items": {"type": "string"},
                        "description": "Projects (REP-03 hours filtered by projects).",
                    },
                    "column_id": {
                        "type": "string",
                        "description": "REP-14: the homologation column (default: the one before delivery); REP-07: one column.",
                    },
                    "board_ids": {
                        "type": "array",
                        "items": {"type": "string"},
                        "description": "REP-19 (impact report): the boards, up to 20.",
                    },
                    "change_date": {
                        "type": "string",
                        "description": "REP-19: a change to measure, YYYY-MM-DD (throughput before and after it).",
                    },
                    "bulk_threshold": {
                        "type": "integer",
                        "description": "REP-19: movements in one minute that mark a load (default 10; 0 turns the filter off).",
                    },
                    "client": {"type": "string", "description": "REP-07: the client's name."},
                    "service_class": {
                        "type": "string",
                        "description": "REP-07: a class of service.",
                    },
                    "tag": {"type": "string", "description": "REP-07: a tag."},
                    "date_field": {
                        "type": "string",
                        "enum": ["created", "delivered"],
                        "description": "REP-07: the period filters cards created (default) or delivered in it.",
                    },
                    "fields": {
                        "type": "string",
                        "description": "REP-07: comma-separated table columns.",
                    },
                },
            },
            ["template"],
        ),
    },
    {
        "name": "issue_report",
        "description": (
            "Issue a report: freeze it as it is now (it never changes afterwards) and get its "
            "link. Needs the issue_reports permission (master or administrator)."
        ),
        "inputSchema": _schema(
            {
                "template": {
                    "type": "string",
                    "description": "Template id from list_report_templates.",
                },
                **{
                    "period": {
                        "type": "string",
                        "enum": ["week", "month", "custom"],
                        "description": "week (Monday to Sunday), month or custom; default week.",
                    },
                    "date": {
                        "type": "string",
                        "description": "YYYY-MM-DD inside the week or month; default the last complete one.",
                    },
                    "from": {"type": "string", "description": "custom: first day, YYYY-MM-DD."},
                    "to": {"type": "string", "description": "custom: last day, YYYY-MM-DD."},
                    "board_id": {
                        "type": "string",
                        "description": "Board scope (REP-01, 05, 11, 13).",
                    },
                    "project_id": {"type": "string", "description": "Project scope (REP-02)."},
                    "project_ids": {
                        "type": "array",
                        "items": {"type": "string"},
                        "description": "Projects (REP-03 hours filtered by projects).",
                    },
                    "column_id": {
                        "type": "string",
                        "description": "REP-14: the homologation column (default: the one before delivery); REP-07: one column.",
                    },
                    "board_ids": {
                        "type": "array",
                        "items": {"type": "string"},
                        "description": "REP-19 (impact report): the boards, up to 20.",
                    },
                    "change_date": {
                        "type": "string",
                        "description": "REP-19: a change to measure, YYYY-MM-DD (throughput before and after it).",
                    },
                    "bulk_threshold": {
                        "type": "integer",
                        "description": "REP-19: movements in one minute that mark a load (default 10; 0 turns the filter off).",
                    },
                },
            },
            ["template"],
        ),
    },
    {
        "name": "list_issued_reports",
        "description": "The issued reports, newest first (also the ones a schedule issued: schedule_id).",
        "inputSchema": _schema(
            {
                "template": {"type": "string", "description": "Only this template."},
                "limit": {"type": "integer", "minimum": 1, "maximum": 200, "default": 20},
            }
        ),
    },
    {
        "name": "get_issued_report",
        "description": "One issued report as it was frozen: the figures, tables and notes.",
        "inputSchema": _schema(
            {
                "issue_id": {
                    "type": "string",
                    "description": "Id from list_issued_reports or issue_report.",
                }
            },
            ["issue_id"],
        ),
    },
    {
        "name": "list_report_schedules",
        "description": (
            "The report schedules: yours (masters and administrators see everyone's), with "
            "when they run, the next and the last run, the last issued report and any error."
        ),
        "inputSchema": _schema({}),
    },
    {
        "name": "schedule_report",
        "description": (
            "Schedule a report to issue itself every week (on a weekday) or every month (on a "
            "day 1-28) at an hour of the product's time zone. Each run issues the previous "
            "closed period (the week Monday to Sunday, or the whole month) and tells you in the "
            "bell. Needs the issue_reports permission."
        ),
        "inputSchema": _schema(
            {
                "template": {
                    "type": "string",
                    "description": "Template id from list_report_templates.",
                },
                "cadence": {"type": "string", "enum": ["weekly", "monthly"], "default": "weekly"},
                "weekday": {
                    "type": "integer",
                    "minimum": 0,
                    "maximum": 6,
                    "description": "weekly: 0 = Monday ... 6 = Sunday (default Monday).",
                },
                "day": {
                    "type": "integer",
                    "minimum": 1,
                    "maximum": 28,
                    "description": "monthly: day of the month (default 1).",
                },
                "hour": {"type": "integer", "minimum": 0, "maximum": 23, "default": 8},
                "board_id": {"type": "string", "description": "Board scope."},
                "project_id": {"type": "string", "description": "Project scope (REP-02)."},
                "project_ids": {
                    "type": "array",
                    "items": {"type": "string"},
                    "description": "Projects (REP-03).",
                },
                "column_id": {"type": "string", "description": "REP-14: the homologation column."},
            },
            ["template"],
        ),
    },
    {
        "name": "set_report_schedule_active",
        "description": (
            "Pause (active false) or resume (active true) a report schedule. Resuming never "
            "issues the runs missed while paused."
        ),
        "inputSchema": _schema(
            {
                "schedule_id": {"type": "string", "description": "Id from list_report_schedules."},
                "active": {"type": "boolean"},
            },
            ["schedule_id", "active"],
        ),
    },
]

HANDLERS: dict[str, Callable[[NagareClient, dict[str, Any]], Any]] = {
    "list_boards": tool_list_boards,
    "get_board": tool_get_board,
    "list_cards": tool_list_cards,
    "get_card": tool_get_card,
    "create_card": tool_create_card,
    "move_card": tool_move_card,
    "open_envelope": tool_open_envelope,
    "list_projects": tool_list_projects,
    "create_demand": tool_create_demand,
    "get_metrics_summary": tool_get_metrics_summary,
    "get_kmm_status": tool_get_kmm_status,
    "run_forecast": tool_run_forecast,
    "list_report_templates": tool_list_report_templates,
    "get_report": tool_get_report,
    "issue_report": tool_issue_report,
    "list_issued_reports": tool_list_issued_reports,
    "get_issued_report": tool_get_issued_report,
    "list_report_schedules": tool_list_report_schedules,
    "schedule_report": tool_schedule_report,
    "set_report_schedule_active": tool_set_report_schedule_active,
}

# Every tool named in the SPEC must be catalogued and implemented; a mismatch
# here is a programming error, not a runtime condition.
assert {t["name"] for t in TOOLS} == set(HANDLERS), "tool catalogue and handlers disagree"


# ---------------------------------------------------------------------------
# NGK-125 (RM-07, 30/11/2026): the rest of the API — the card day to day, hours and
# card types, reports/bell/metrics and administration. Each tool is one REST call (or
# two), so the API's own rules (role, WIP, read-only flow) answer for it.
# ---------------------------------------------------------------------------


def _q(value: str) -> str:
    return urllib.parse.quote(str(value), safe="")


def _body(args: dict[str, Any], keys: Iterable[str]) -> dict[str, Any]:
    """The arguments that were given (``None`` left out), for a PATCH or a POST."""
    return {k: args[k] for k in keys if k in args and args[k] is not None}


def _require_some(body: dict[str, Any], what: str) -> dict[str, Any]:
    if not body:
        raise ToolError(f"Nothing to change: pass at least one field of the {what}.")
    return body


def _page(payload: Any, key: str, shape: Callable[[Any], Any] = lambda x: x) -> dict[str, Any]:
    out: dict[str, Any] = {key: [shape(i) for i in _items(payload)]}
    if isinstance(payload, dict):
        for extra in ("total", "has_more", "unread", "total_minutes"):
            if extra in payload:
                out[extra] = payload[extra]
    return out


def _page_params(args: dict[str, Any]) -> dict[str, Any]:
    return {"limit": args.get("limit"), "offset": args.get("offset")}


# -- the card day to day -----------------------------------------------------

_CARD_UPDATE_FIELDS = (
    "title",
    "description",
    "project_id",
    "service_class",
    "assignee_id",
    "requester",
    "size",
    "value_area",
    "demand_type",
    "due_date",
    "tags",
    "custom_fields",
    "release_note",
    # NGK-150 (UP1)
    "cod_value",
    "cod_urgency",
    "cod_weekly",
)


def tool_update_card(client: NagareClient, args: dict[str, Any]) -> dict[str, Any]:
    card_id = _require(args, "card_id")
    body = _require_some(_body(args, _CARD_UPDATE_FIELDS), "card")
    card = client.patch(f"/cards/{_q(card_id)}", body)
    return {"updated": True, "card": _compact_card(card)}


def tool_archive_card(client: NagareClient, args: dict[str, Any]) -> dict[str, Any]:
    card_id = _require(args, "card_id")
    if args.get("restore"):
        card = client.patch(f"/cards/{_q(card_id)}", {"archived": False})
        return {"restored": True, "card": _compact_card(card)}
    client.delete(f"/cards/{_q(card_id)}")
    return {"archived": True, "card_id": card_id}


def tool_list_comments(client: NagareClient, args: dict[str, Any]) -> dict[str, Any]:
    card_id = _require(args, "card_id")
    payload = client.get(f"/cards/{_q(card_id)}/comments", _page_params(args))
    return _page(payload, "comments", lambda c: _pick(c, "id", "author_name", "body", "created_at"))


def tool_add_comment(client: NagareClient, args: dict[str, Any]) -> dict[str, Any]:
    card_id = _require(args, "card_id")
    body: dict[str, Any] = {"body": _require(args, "body")}
    if args.get("mentions"):
        body["mentions"] = list(args["mentions"])
    comment = client.post(f"/cards/{_q(card_id)}/comments", body)
    return {"commented": True, **_pick(comment, "id", "author_name", "created_at")}


def tool_block_card(client: NagareClient, args: dict[str, Any]) -> dict[str, Any]:
    card_id = _require(args, "card_id")
    body = {"reason": _require(args, "reason"), "category": args.get("category") or "other"}
    blocker = client.post(f"/cards/{_q(card_id)}/block", body)
    return {"blocked": True, "blocker": _pick(blocker, "id", "reason", "category", "started_at")}


def tool_unblock_card(client: NagareClient, args: dict[str, Any]) -> dict[str, Any]:
    card_id = _require(args, "card_id")
    blocker = client.post(f"/cards/{_q(card_id)}/unblock")
    return {
        "unblocked": True,
        "blocker": _pick(blocker, "id", "reason", "started_at", "ended_at", "duration_seconds"),
    }


def tool_add_task(client: NagareClient, args: dict[str, Any]) -> dict[str, Any]:
    card_id = _require(args, "card_id")
    body = {"title": _require(args, "title"), **_body(args, ("assignee_id", "is_done"))}
    task = client.post(f"/cards/{_q(card_id)}/tasks", body)
    return {"created": True, "task": _pick(task, "id", "title", "is_done", "assignee_id")}


def tool_update_task(client: NagareClient, args: dict[str, Any]) -> dict[str, Any]:
    task_id = _require(args, "task_id")
    if args.get("delete"):
        client.delete(f"/tasks/{_q(task_id)}")
        return {"deleted": True, "task_id": task_id}
    body = _require_some(_body(args, ("title", "is_done", "assignee_id", "position")), "task")
    task = client.patch(f"/tasks/{_q(task_id)}", body)
    return {"updated": True, "task": _pick(task, "id", "title", "is_done", "assignee_id")}


def tool_reorder_card(client: NagareClient, args: dict[str, Any]) -> dict[str, Any]:
    card_id = _require(args, "card_id")
    body = _body(args, ("before_card_id", "after_card_id"))
    if len(body) != 1:
        raise ToolError("Pass exactly one of before_card_id or after_card_id.")
    result = client.post(f"/cards/{_q(card_id)}/reorder", body)
    return {
        "reordered": bool(result.get("changed")),
        **_pick(result, "column_id", "from_rank", "to_rank"),
        "card": _compact_card(result.get("card") or {}),
    }


# -- hours and card types ----------------------------------------------------


def _time_entry(e: dict[str, Any]) -> dict[str, Any]:
    return _pick(e, "id", "card_key", "worked_on", "minutes", "user_name", "description")


def tool_log_time(client: NagareClient, args: dict[str, Any]) -> dict[str, Any]:
    card_id = _require(args, "card_id")
    body = {
        "worked_on": args.get("worked_on") or date.today().isoformat(),
        "minutes": _require(args, "minutes"),
        **_body(args, ("description",)),
    }
    entry = client.post(f"/cards/{_q(card_id)}/time", body)
    return {"logged": True, "entry": _time_entry(entry)}


def tool_list_time(client: NagareClient, args: dict[str, Any]) -> dict[str, Any]:
    card_id = _require(args, "card_id")
    payload = client.get(f"/cards/{_q(card_id)}/time", _page_params(args))
    return _page(payload, "entries", _time_entry)


def tool_delete_time_entry(client: NagareClient, args: dict[str, Any]) -> dict[str, Any]:
    entry_id = _require(args, "entry_id")
    client.delete(f"/time/{_q(entry_id)}")
    return {"deleted": True, "entry_id": entry_id}


def tool_get_people_hours(client: NagareClient, args: dict[str, Any]) -> dict[str, Any]:
    params = {"from": args.get("from"), "to": args.get("to")}
    return client.get("/metrics/people", params)


def tool_list_card_types(client: NagareClient, args: dict[str, Any]) -> dict[str, Any]:
    payload = client.get("/card-types")
    types = [_pick(t, "key", "name", "archived", "position", "builtin") for t in _items(payload)]
    if not args.get("include_archived"):
        types = [t for t in types if not t.get("archived")]
    out: dict[str, Any] = {"card_types": types}
    if isinstance(payload, dict) and "can_edit" in payload:
        out["can_edit"] = payload["can_edit"]
    return out


def tool_create_card_type(client: NagareClient, args: dict[str, Any]) -> dict[str, Any]:
    return client.post("/card-types", {"name": _require(args, "name")})


def tool_update_card_type(client: NagareClient, args: dict[str, Any]) -> dict[str, Any]:
    key = _require(args, "key")
    if args.get("delete"):
        client.delete(f"/card-types/{_q(key)}")
        return {"deleted": True, "key": key}
    body = {k: args[k] for k in ("name", "archived") if k in args}
    return client.patch(f"/card-types/{_q(key)}", _require_some(body, "card type"))


def tool_reorder_card_types(client: NagareClient, args: dict[str, Any]) -> dict[str, Any]:
    keys = args.get("keys")
    if not isinstance(keys, list) or not keys:
        raise ToolError("keys must be the card type keys in the new order.")
    return client.post("/card-types/order", {"keys": keys})


# -- reports, the bell and metrics -------------------------------------------


def tool_create_report_link(client: NagareClient, args: dict[str, Any]) -> dict[str, Any]:
    issue_id = _require(args, "issue_id")
    body = {"days": args["days"]} if args.get("days") else {}
    return client.post(f"/reports/issued/{_q(issue_id)}/links", body)


def tool_revoke_report_link(client: NagareClient, args: dict[str, Any]) -> dict[str, Any]:
    issue_id = _require(args, "issue_id")
    link_id = _require(args, "link_id")
    client.delete(f"/reports/issued/{_q(issue_id)}/links/{_q(link_id)}")
    return {"revoked": True, "link_id": link_id}


def tool_update_report_schedule(client: NagareClient, args: dict[str, Any]) -> dict[str, Any]:
    schedule_id = _require(args, "schedule_id")
    if args.get("delete"):
        client.delete(f"/reports/schedules/{_q(schedule_id)}")
        return {"deleted": True, "schedule_id": schedule_id}
    body = _body(args, ("active", "cadence", "weekday", "day", "hour"))
    return client.patch(f"/reports/schedules/{_q(schedule_id)}", _require_some(body, "schedule"))


def tool_list_notifications(client: NagareClient, args: dict[str, Any]) -> dict[str, Any]:
    # NGK-130: the server filters (``state``), so ``total`` and the pages match the filter.
    state = args.get("state") or ("unread" if args.get("unread_only") else None)
    params = {"limit": args.get("limit") or 20, "offset": args.get("offset"), "state": state}
    payload = client.get("/notifications", params)
    notices = _page(
        payload,
        "notifications",
        lambda n: _pick(n, "id", "kind", "title", "body", "link", "created_at", "read_at"),
    )
    if isinstance(payload, dict) and "unread_by_kind" in payload:
        notices["unread_by_kind"] = payload["unread_by_kind"]
    return notices


def tool_mark_notifications_read(client: NagareClient, args: dict[str, Any]) -> dict[str, Any]:
    if args.get("notification_id"):
        client.post(f"/notifications/{_q(args['notification_id'])}/read")
        return {"marked": 1}
    return client.post("/notifications/read-all")


_FLOW_METRICS = [
    "throughput",
    "aging",
    "blockers",
    "demand",
    "flow-efficiency",
    "littles-law",
    "distribution",
    "scatter",
    "cfd",
    "rework",
]


def tool_get_flow_metric(client: NagareClient, args: dict[str, Any]) -> dict[str, Any]:
    board_id = _require(args, "board_id")
    metric = _require(args, "metric")
    if metric not in _FLOW_METRICS:
        raise ToolError(f"metric must be one of {', '.join(_FLOW_METRICS)}.")
    keys = (*_METRIC_FILTERS, "period", "rolling", "metric_kind", "interval")
    params = {k: args.get(k) for k in keys}
    params["metric"] = params.pop("metric_kind")
    payload = client.get(f"/boards/{_q(board_id)}/metrics/{metric}", params)
    if not isinstance(payload, dict):
        return {"result": payload}
    # Chart series trimmed to the last points, so the answer stays readable.
    most = max(1, min(int(args.get("max_points") or 30), 500))
    out = {k: v for k, v in payload.items() if k != "series"}
    series = []
    for line in payload.get("series") or []:
        points = line.get("points") or []
        series.append(
            {
                **_pick(line, "key", "label"),
                "points": [_pick(p, "x", "y", "label") for p in points[-most:]],
                **({"earlier_points": len(points) - most} if len(points) > most else {}),
            }
        )
    out["series"] = series
    return out


# -- administration ----------------------------------------------------------

_USER_FIELDS = ("email", "name", "password", "role", "is_active")


def _user(u: dict[str, Any]) -> dict[str, Any]:
    return _pick(u, "id", "name", "email", "role", "is_active", "last_login_at")


def tool_list_users(client: NagareClient, args: dict[str, Any]) -> dict[str, Any]:
    params = {k: args.get(k) for k in ("role", "q", "is_active", "limit", "offset")}
    return _page(client.get("/users", params), "users", _user)


def tool_get_roles(client: NagareClient, args: dict[str, Any]) -> dict[str, Any]:
    return client.get("/users/roles")


def tool_create_user(client: NagareClient, args: dict[str, Any]) -> dict[str, Any]:
    for key in ("email", "name", "password"):
        _require(args, key)
    return {"created": True, "user": _user(client.post("/users", _body(args, _USER_FIELDS)))}


def tool_update_user(client: NagareClient, args: dict[str, Any]) -> dict[str, Any]:
    user_id = _require(args, "user_id")
    body = _require_some(_body(args, _USER_FIELDS), "user")
    return {"updated": True, "user": _user(client.patch(f"/users/{_q(user_id)}", body))}


_BOARD_POLICY_FIELDS = (
    "name",
    "description",
    "confirm_moves",
    "allow_rework",
    "explicit_policies",
    "count_envelope_in_metrics",
    "wip_min",
    "wip_max",
    "sle_days",
    "sle_percentile",
)
_COLUMN_FIELDS = (
    "name",
    "segment",
    "kind",
    "position",
    "wip_min",
    "wip_max",
    "group_id",
    "description",
    "is_commitment_point",
    "is_delivery_point",
    "exit_criteria",
)


def tool_update_board(client: NagareClient, args: dict[str, Any]) -> dict[str, Any]:
    board_id = _require(args, "board_id")
    body = _require_some(_body(args, _BOARD_POLICY_FIELDS), "board")
    return {"updated": True, "board": _compact_board(client.patch(f"/boards/{_q(board_id)}", body))}


def tool_update_column(client: NagareClient, args: dict[str, Any]) -> dict[str, Any]:
    column_id = _require(args, "column_id")
    body = _require_some(_body(args, _COLUMN_FIELDS), "column")
    column = client.patch(f"/columns/{_q(column_id)}", body)
    return {"updated": True, "column": _pick(column, "id", "name", *_COLUMN_FIELDS)}


def tool_get_exit_criteria_suggestions(
    client: NagareClient, args: dict[str, Any]
) -> dict[str, Any]:
    """NGK-159 (PE2): the ready-made exit criteria of the board's standard columns."""
    board_id = _require(args, "board_id")
    payload = client.get(f"/boards/{_q(board_id)}/exit-criteria/suggestions")
    return {"suggestions": _items(payload), "total": len(_items(payload))}


def tool_add_column(client: NagareClient, args: dict[str, Any]) -> dict[str, Any]:
    board_id = _require(args, "board_id")
    _require(args, "name")
    column = client.post(f"/boards/{_q(board_id)}/columns", _body(args, _COLUMN_FIELDS))
    return {"created": True, "column": _pick(column, "id", "name", *_COLUMN_FIELDS)}


def tool_update_group(client: NagareClient, args: dict[str, Any]) -> dict[str, Any]:
    group_id = _require(args, "group_id")
    body = _require_some(_body(args, ("name", "position", "wip_min", "wip_max")), "group")
    return client.patch(f"/groups/{_q(group_id)}", body)


_PROJECT_FIELDS = (
    "name",
    "key",
    "description",
    "status",
    "on_hold_reason",
    "owner_id",
    "started_at",
    "target_date",
    "color",
)


def tool_get_project(client: NagareClient, args: dict[str, Any]) -> dict[str, Any]:
    project = client.get(f"/projects/{_q(_require(args, 'project_id'))}")
    out = dict(project)
    cards = out.pop("cards", None)
    if isinstance(cards, list):
        out["cards"] = [_compact_card(c) for c in cards[:50]]
        if len(cards) > 50:
            out["more_cards"] = len(cards) - 50
    return out


def tool_create_project(client: NagareClient, args: dict[str, Any]) -> dict[str, Any]:
    _require(args, "name")
    _require(args, "key")
    body = _body(args, (*_PROJECT_FIELDS, "phase_reason"))
    if args.get("phase"):
        body["phase_id"] = _phase_ref(client, str(args["phase"]))
    return {"created": True, "project": client.post("/projects", body)}


def tool_update_project(client: NagareClient, args: dict[str, Any]) -> dict[str, Any]:
    project_id = _require(args, "project_id")
    if args.get("archive"):
        client.delete(f"/projects/{_q(project_id)}")
        return {"archived": True, "project_id": project_id}
    fields = (*(f for f in _PROJECT_FIELDS if f != "key"), "archived", "phase_reason")
    body = _require_some(_body(args, fields), "project")
    return {"updated": True, "project": client.patch(f"/projects/{_q(project_id)}", body)}


def tool_whoami(client: NagareClient, args: dict[str, Any]) -> dict[str, Any]:
    me = client.get("/auth/me")
    out = _pick(me, "id", "name", "email", "role", "product_id", "products")
    try:
        out["capabilities"] = client.get("/auth/capabilities")
    except ToolError:
        pass
    return out


def tool_get_workspace_settings(client: NagareClient, args: dict[str, Any]) -> dict[str, Any]:
    """Read only (decision of 30/11/2026): flags in force, plans and the workspace."""
    out: dict[str, Any] = {"flags": client.get("/flags/effective")}
    for key, path in (("workspace", "/workspace"), ("plans", "/plans")):
        try:
            out[key] = client.get(path)
        except ToolError as error:
            out[key] = {"unavailable": str(error).splitlines()[0]}
    return out


# -- delivery (NGK-133, F1 DevOps; read only) ---------------------------------

#: What an integration shows; the token and the HMAC secret never come back (they are
#: shown once, at creation), but a field like them is dropped here all the same.
_INTEGRATION_FIELDS = (
    "id",
    "product_id",
    "name",
    "source",
    "scopes",
    "env_map",
    "token_prefix",
    "hook_url",
    "is_active",
    "created_at",
    "last_event_at",
    "events_total",
    "revoked_at",
)


def tool_list_card_delivery(client: NagareClient, args: dict[str, Any]) -> dict[str, Any]:
    card = _require(args, "card")
    delivery = client.get(f"/cards/{_q(card)}/delivery")
    out: dict[str, Any] = {"card": card}
    for key in ("environments", "links", "timeline", "proposals"):
        value = delivery.get(key) if isinstance(delivery, dict) else None
        out[key] = value if isinstance(value, list) else []
    # F4 (NGK-136): the incident of a failure card, the incidents a change is a recent
    # change of, and the security finding of a security card (only when switched on).
    for key in ("incident", "recent_change_of", "finding"):
        if isinstance(delivery, dict) and delivery.get(key):
            out[key] = delivery[key]
    return out


def tool_get_readiness(client: NagareClient, args: dict[str, Any]) -> dict[str, Any]:
    raw = args.get("cards")
    if isinstance(raw, str):
        raw = raw.split(",")
    keys = [str(k).strip().upper() for k in raw or [] if str(k).strip()]
    if not keys:
        raise ToolError("Pass the card keys in cards, e.g. ['NGK-1', 'NGK-2'].")
    return client.get("/readiness", {"cards": ",".join(keys)})


def tool_list_integrations(client: NagareClient, args: dict[str, Any]) -> dict[str, Any]:
    items = client.get("/integrations")
    rows = items if isinstance(items, list) else _items(items)
    return {"integrations": [_pick(i, *_INTEGRATION_FIELDS) for i in rows]}


# F2 DevOps (NGK-134): where the developer waits — read only.


def tool_get_card_ci(client: NagareClient, args: dict[str, Any]) -> dict[str, Any]:
    card = _require(args, "card")
    out: dict[str, Any] = {"card": card, "ci": client.get(f"/cards/{_q(card)}/ci")}
    waits = client.get(f"/cards/{_q(card)}/waits")
    out["waits"] = waits if isinstance(waits, list) else []
    return out


def tool_list_unlinked_work(client: NagareClient, args: dict[str, Any]) -> dict[str, Any]:
    params: dict[str, Any] = {}
    if args.get("board"):
        params["board_id"] = str(args["board"])
    if args.get("ignored"):
        params["ignored"] = "true"
    if args.get("days"):
        params["days"] = int(args["days"])
    return client.get("/unlinked-work", params or None)


def tool_list_card_dependencies(client: NagareClient, args: dict[str, Any]) -> dict[str, Any]:
    card = args.get("card")
    if card:
        found = client.get(f"/cards/{_q(str(card))}/dependencies")
        return {"card": card, **(found if isinstance(found, dict) else {})}
    state = str(args.get("state") or "open")
    if state not in ("open", "resolved", "all"):
        raise ToolError("state is open, resolved or all.")
    items = client.get("/dependencies", {"state": state})
    return {"dependencies": items if isinstance(items, list) else _items(items)}


# F3 DevOps (NGK-135): delivery and DORA, release notes — read only.


def tool_get_delivery_metrics(client: NagareClient, args: dict[str, Any]) -> dict[str, Any]:
    board_id = _require(args, "board_id")
    params = {k: args.get(k) for k in _METRIC_FILTERS if args.get(k) is not None}
    payload = client.get(f"/boards/{_q(board_id)}/metrics/delivery", params or None)
    if not isinstance(payload, dict):
        return {"result": payload}
    # the per-card rows stay out unless asked for, so the answer stays readable
    if not args.get("details"):
        batch = payload.get("batch")
        if isinstance(batch, dict):
            payload["batch"] = {
                k: v for k, v in batch.items() if k not in ("rows", "points", "waits")
            }
        deployments = payload.get("deployments")
        if isinstance(deployments, list) and len(deployments) > 20:
            payload["deployments"] = deployments[:20]
            payload["earlier_deployments"] = len(deployments) - 20
    return payload


# F5 DevOps (NGK-137): the flow's intelligence (DVO-17 to 19) — read only.


def _metric_panel(client: NagareClient, args: dict[str, Any], path: str) -> dict[str, Any]:
    board_id = _require(args, "board_id")
    params = {k: args.get(k) for k in _METRIC_FILTERS if args.get(k) is not None}
    payload = client.get(f"/boards/{_q(board_id)}/metrics/{path}", params or None)
    return payload if isinstance(payload, dict) else {"result": payload}


def tool_get_ai_agent_metrics(client: NagareClient, args: dict[str, Any]) -> dict[str, Any]:
    payload = _metric_panel(client, args, "ai-agents")
    changes = payload.get("changes")
    if isinstance(changes, dict) and not args.get("details"):
        changes.pop("weekly", None)
    return payload


def tool_get_real_flow(client: NagareClient, args: dict[str, Any]) -> dict[str, Any]:
    payload = _metric_panel(client, args, "real-flow")
    if not args.get("details"):
        for key in ("graph", "variants"):
            payload.pop(key, None)
    return payload


def tool_get_flow_signals(client: NagareClient, args: dict[str, Any]) -> dict[str, Any]:
    payload = _metric_panel(client, args, "flow-signals")
    charts = payload.get("charts")
    if isinstance(charts, list) and not args.get("details"):
        # the last 12 weeks of each chart keep the answer readable
        for chart in charts:
            if isinstance(chart, dict) and isinstance(chart.get("points"), list):
                chart["earlier_points"] = max(0, len(chart["points"]) - 12)
                chart["points"] = chart["points"][-12:]
    return payload


def tool_get_change_trail(client: NagareClient, args: dict[str, Any]) -> dict[str, Any]:
    """REP-17 (DVO-16): the change trail of a board, per period or per deploy."""
    board_id = _require(args, "board_id")
    params: dict[str, Any] = {"board_id": board_id}
    if args.get("deployment_id"):
        params["deployment_id"] = str(args["deployment_id"])
    if args.get("from") or args.get("to"):
        params["period"] = "custom"
        for key in ("from", "to"):
            if args.get(key):
                params[key] = str(args[key])
    else:
        params["period"] = str(args.get("period") or "month")
    payload = client.get("/reports/change_audit", params)
    if not isinstance(payload, dict):
        return {"result": payload}
    if not args.get("details"):
        ledger = payload.get("ledger")
        if isinstance(ledger, dict):
            ledger["entries_count"] = len(ledger.get("entries") or [])
            ledger.pop("entries", None)
    return payload


def tool_check_audit_chain(client: NagareClient, args: dict[str, Any]) -> dict[str, Any]:
    """DVO-16: seal what is pending and recompute the product's audit chain."""
    return client.post("/audit/check")


def tool_list_deployments(client: NagareClient, args: dict[str, Any]) -> dict[str, Any]:
    params: dict[str, Any] = {}
    for key in ("environment", "service", "result", "from", "to"):
        if args.get(key):
            params[key] = str(args[key])
    for key in ("limit", "offset"):
        if args.get(key) is not None:
            params[key] = int(args[key])
    return client.get("/deployments", params or None)


def tool_get_release_notes(client: NagareClient, args: dict[str, Any]) -> dict[str, Any]:
    deployment = args.get("deployment_id")
    if not deployment:
        environment = args.get("environment")
        if not environment:
            raise ToolError("Pass deployment_id, or environment for its last good deploy.")
        found = client.get(
            "/deployments", {"environment": str(environment), "result": "success", "limit": 1}
        )
        items = _items(found)
        if not items:
            raise ToolError(f"No successful deploy in {environment}.")
        deployment = items[0]["id"]
    return client.get(f"/deployments/{_q(str(deployment))}/release-notes", {"format": "json"})


# F4 DevOps (NGK-136): failure demand and security as demand.


def tool_list_incidents(client: NagareClient, args: dict[str, Any]) -> dict[str, Any]:
    incident = args.get("incident_id")
    if incident:
        return client.get(f"/incidents/{_q(str(incident))}")
    params: dict[str, Any] = {}
    for key in ("state", "project_id", "since"):
        if args.get(key):
            params[key] = str(args[key])
    for key in ("limit", "offset"):
        if args.get(key) is not None:
            params[key] = int(args[key])
    return client.get("/incidents", params or None)


def tool_decide_incident_change(client: NagareClient, args: dict[str, Any]) -> dict[str, Any]:
    incident = _require(args, "incident_id")
    card = _require(args, "card")
    decision = _require(args, "decision")
    if decision not in ("confirmed", "dismissed", "recent"):
        raise ToolError("decision is confirmed, dismissed or recent.")
    return client.post(f"/incidents/{_q(incident)}/changes/{_q(card)}", {"decision": decision})


def tool_list_security_findings(client: NagareClient, args: dict[str, Any]) -> dict[str, Any]:
    finding = args.get("finding_id")
    if finding:
        return client.get(f"/security/findings/{_q(str(finding))}")
    params: dict[str, Any] = {}
    for key in ("state", "severity", "project_id", "board_id"):
        if args.get(key):
            params[key] = str(args[key])
    for key in ("limit", "offset"):
        if args.get(key) is not None:
            params[key] = int(args[key])
    return client.get("/security/findings", params or None)


def tool_get_security_sla(client: NagareClient, args: dict[str, Any]) -> dict[str, Any]:
    board_id = _require(args, "board_id")
    params = {k: args.get(k) for k in _METRIC_FILTERS if args.get(k) is not None}
    return client.get(f"/boards/{_q(board_id)}/metrics/security", params or None)


def tool_forecast_to_production(client: NagareClient, args: dict[str, Any]) -> dict[str, Any]:
    board_id = _require(args, "board_id")
    items = int(args.get("items") or 0)
    if items < 1:
        raise ToolError("Pass items: how many work items to forecast.")
    params: dict[str, Any] = {"question": "when", "backlog_size": items, "to_production": "true"}
    if args.get("sample_weeks"):
        params["sample_weeks"] = int(args["sample_weeks"])
    payload = client.get(f"/boards/{_q(board_id)}/metrics/forecast", params)
    if not isinstance(payload, dict):
        return {"result": payload}
    samples = payload.get("samples")
    if isinstance(samples, dict):
        payload["samples"] = {k: v for k, v in samples.items() if k != "values"}
    production = payload.get("production")
    if isinstance(production, dict) and isinstance(production.get("publication"), dict):
        production["publication"].pop("values", None)
    return payload


def tool_correct_card_timeline(client: NagareClient, args: dict[str, Any]) -> dict[str, Any]:
    """NGK-144: the card's real dates (creation and movements), with the reason."""
    card_id = _require(args, "card_id")
    body: dict[str, Any] = {"reason": _require(args, "reason")}
    if args.get("created_at"):
        body["created_at"] = args["created_at"]
    if args.get("movements"):
        body["movements"] = [
            {"movement_id": m["movement_id"], "moved_at": m["moved_at"]} for m in args["movements"]
        ]
    result = client.patch(f"/cards/{urllib.parse.quote(card_id)}/timeline", body)
    return {
        "corrected": True,
        "card": _compact_card(result.get("card") or {}),
        "movements": result.get("movements") or [],
        "changes": result.get("changes") or [],
    }


# NGK-201 and 202: the impact report and the public case studies.

_CASE_TEXTS = (
    "title",
    "customer_name",
    "summary",
    "body",
    "quote",
    "quote_author",
    "slug",
    "locale",
)
_CASE_NUMBERS = ("from", "to", "change_date", "bulk_threshold")


def _board_list(value: Any) -> str:
    items = value if isinstance(value, list) else str(value or "").split(",")
    ids = [str(item).strip() for item in items if str(item).strip()]
    if not ids:
        raise ToolError("board_ids: at least one board.")
    return ",".join(ids)


def tool_get_impact_report(client: NagareClient, args: dict[str, Any]) -> dict[str, Any]:
    """NGK-201: the numbers of a case study for boards and a period."""
    params: dict[str, Any] = {"board_id": _board_list(args.get("board_ids"))}
    for key in _CASE_NUMBERS:
        if args.get(key) is not None:
            params[key] = args[key]
    return client.get("/impact-report", params=params)


def _case_body(args: dict[str, Any]) -> dict[str, Any]:
    body: dict[str, Any] = {k: args[k] for k in _CASE_TEXTS + _CASE_NUMBERS if k in args}
    if "boards" in args:
        body["boards"] = [{"board_id": b["board_id"], "label": b["label"]} for b in args["boards"]]
    return body


def _compact_case(case: dict[str, Any]) -> dict[str, Any]:
    keep = (
        "id",
        "slug",
        "status",
        "title",
        "customer_name",
        "boards",
        "params",
        "published_at",
        "withdrawn_at",
        "updated_at",
    )
    out = {k: case.get(k) for k in keep}
    out["has_frozen_numbers"] = case.get("report") is not None
    return out


def tool_list_impact_cases(client: NagareClient, args: dict[str, Any]) -> dict[str, Any]:
    """NGK-202: the product's case studies (drafts, published, withdrawn)."""
    params = {"status": args["status"]} if args.get("status") else None
    result = client.get("/impact-cases", params=params)
    return {
        "cases": [_compact_case(c) for c in result.get("items") or []],
        "total": result.get("total", 0),
    }


def tool_create_impact_case(client: NagareClient, args: dict[str, Any]) -> dict[str, Any]:
    """NGK-202: a case study draft (nothing is public until publish_impact_case)."""
    _require(args, "title")
    return {"case": _compact_case(client.post("/impact-cases", _case_body(args)))}


def tool_update_impact_case(client: NagareClient, args: dict[str, Any]) -> dict[str, Any]:
    case_id = _require(args, "case_id")
    body = _require_some(_case_body(args), "a field to change")
    return {
        "case": _compact_case(client.patch(f"/impact-cases/{urllib.parse.quote(case_id)}", body))
    }


def tool_preview_impact_case(client: NagareClient, args: dict[str, Any]) -> dict[str, Any]:
    case_id = _require(args, "case_id")
    return client.get(f"/impact-cases/{urllib.parse.quote(case_id)}/preview")


def tool_publish_impact_case(client: NagareClient, args: dict[str, Any]) -> dict[str, Any]:
    case_id = _require(args, "case_id")
    case = client.post(f"/impact-cases/{urllib.parse.quote(case_id)}/publish")
    return {
        "published": True,
        "case": _compact_case(case),
        "public_url": f"{client.base_url.rstrip('/')}{API_PREFIX}/public/cases/{case.get('slug')}",
    }


def tool_withdraw_impact_case(client: NagareClient, args: dict[str, Any]) -> dict[str, Any]:
    case_id = _require(args, "case_id")
    case = client.post(f"/impact-cases/{urllib.parse.quote(case_id)}/withdraw")
    return {"withdrawn": True, "case": _compact_case(case)}


def tool_delete_impact_case(client: NagareClient, args: dict[str, Any]) -> dict[str, Any]:
    case_id = _require(args, "case_id")
    client.delete(f"/impact-cases/{urllib.parse.quote(case_id)}")
    return {"deleted": True, "case_id": case_id}


# -- NGK-150: cost of delay, triage and discard with a reason (UP1–UP9) ---------


def tool_get_triage(client: NagareClient, args: dict[str, Any]) -> dict[str, Any]:
    board_id = _require(args, "board_id")
    data = client.get(f"/boards/{_q(board_id)}/triage")
    keep = (
        "rank",
        "key",
        "title",
        "column_name",
        "size",
        "cod",
        "duration_days",
        "duration_source",
        "cd3",
        "missing",
    )
    return {
        "mode": data.get("mode"),
        "durations": data.get("durations"),
        "options": [{k: item.get(k) for k in keep} for item in data.get("items") or []],
    }


def tool_discard_card(client: NagareClient, args: dict[str, Any]) -> dict[str, Any]:
    card_id = _require(args, "card_id")
    body = {"reason": _require(args, "reason")}
    if args.get("note"):
        body["note"] = args["note"]
    if args.get("confirm"):
        body["confirm"] = True
    card = client.post(f"/cards/{_q(card_id)}/discard", body)
    return {
        "exit": card.get("exit_kind"),
        "reason": card.get("exit_reason"),
        "card": _compact_card(card),
    }


def tool_list_discard_reasons(client: NagareClient, args: dict[str, Any]) -> dict[str, Any]:
    data = client.get("/discard-reasons")
    return {
        "reasons": [
            _pick(r, "key", "name") for r in data.get("items") or [] if not r.get("archived")
        ]
    }


def tool_get_discard_rate(client: NagareClient, args: dict[str, Any]) -> dict[str, Any]:
    board_id = _require(args, "board_id")
    params = {k: args[k] for k in ("from", "to", "project_id") if args.get(k)}
    data = client.get(f"/boards/{_q(board_id)}/metrics/discard", params or None)
    data.pop("cards", None)
    return data


_ID = {"type": "string"}
# -- NGK-151: the project's forecast health (SP1–SP9) ------------------------------


def _health_out(data: dict[str, Any]) -> dict[str, Any]:
    run = data.get("forecast") or {}
    out = _pick(
        data,
        "project_id",
        "enabled",
        "eligible",
        "band",
        "chance",
        "p85_date",
        "target_date",
        "open_count",
        "start_date",
        "computed_at",
        "samples",
        "can_switch",
    )
    if run:
        out["levels"] = [
            {"confidence": lv.get("confidence"), "date": lv.get("date"), "weeks": lv.get("weeks")}
            for lv in run.get("levels") or []
        ]
        out["verdict"] = run.get("verdict")
        out["low_confidence"] = run.get("low_confidence")
    return out


def tool_get_project_forecast_health(client: NagareClient, args: dict[str, Any]) -> dict[str, Any]:
    project_id = _require(args, "project_id")
    path = f"/projects/{_q(project_id)}/forecast-health"
    data = client.post(f"{path}/refresh", {}) if args.get("refresh") else client.get(path)
    return _health_out(data)


def tool_set_project_forecast_health(client: NagareClient, args: dict[str, Any]) -> dict[str, Any]:
    project_id = _require(args, "project_id")
    if "enabled" not in args:
        raise ToolError("Missing required argument `enabled` (true or false).")
    data = client.patch(
        f"/projects/{_q(project_id)}/forecast-health", {"enabled": bool(args["enabled"])}
    )
    return _health_out(data)


_PAGE_PROPS = {
    "limit": {"type": "integer", "minimum": 1, "maximum": 1000, "description": "Page size."},
    "offset": {"type": "integer", "minimum": 0, "description": "Rows to skip (next page)."},
}
_CARD_ID = {"type": "string", "description": "Card id or key (e.g. NGK-123)."}
_WIP = {"type": "integer", "minimum": 0}
_EXIT_CRITERIA = {
    "type": "array",
    "items": {"type": "string", "maxLength": 120},
    "maxItems": 5,
    "description": "NGK-159: what must be done for a card to leave the column.",
}

NEW_TOOLS: list[tuple[str, str, dict[str, Any], list[str], Callable[..., Any]]] = [
    (
        "update_card",
        "Edit a card's fields (title, description, project, class of service, assignee, "
        "size, type, demand type, due date, tags, custom fields). Only the fields passed "
        "change. To move it use move_card; to block it, block_card. A card does not leave "
        "a project that is on hold (project_on_hold); it may enter one, and then it stops.",
        {
            "card_id": _CARD_ID,
            "title": {"type": "string"},
            "description": {"type": "string"},
            "project_id": {"type": "string"},
            "service_class": {"type": "string", "enum": _SERVICE_CLASSES},
            "assignee_id": {"type": "string", "description": "User id (list_users)."},
            "requester": {"type": "string"},
            "size": {"type": "string", "enum": _SIZES},
            "value_area": _VALUE_AREA,
            "demand_type": {"type": "string", "enum": _DEMAND_TYPES},
            "due_date": {"type": "string", "description": "YYYY-MM-DD."},
            "tags": {"type": "array", "items": {"type": "string"}},
            "custom_fields": {"type": "object"},
            "release_note": {
                "type": "string",
                "maxLength": 2000,
                "description": "Release note: the line the release notes use instead of "
                "the title (empty clears it).",
            },
            "cod_value": {
                "type": "string",
                "enum": ["low", "medium", "high", "very_high"],
                "description": "Cost of delay on the scale: the value for the customer.",
            },
            "cod_urgency": {
                "type": "string",
                "enum": ["can_wait", "decays", "fixed_date", "now"],
                "description": "Cost of delay on the scale: how the value is lost while the "
                "card waits.",
            },
            "cod_weekly": {
                "type": "number",
                "minimum": 0,
                "description": "Cost of delay in money per week, when the product uses money.",
            },
        },
        ["card_id"],
        tool_update_card,
    ),
    (
        "archive_card",
        "Archive a card (soft delete: its history and metrics stay), or bring it back "
        "with restore true.",
        {"card_id": _CARD_ID, "restore": {"type": "boolean", "default": False}},
        ["card_id"],
        tool_archive_card,
    ),
    (
        "list_comments",
        "A card's comments in the order they were written (paged with limit/offset).",
        {"card_id": _CARD_ID, **_PAGE_PROPS},
        ["card_id"],
        tool_list_comments,
    ),
    (
        "add_comment",
        "Comment on a card. To notify someone, write @Name in the text and pass their "
        "user id in mentions.",
        {
            "card_id": _CARD_ID,
            "body": {"type": "string"},
            "mentions": {"type": "array", "items": {"type": "string"}},
        },
        ["card_id", "body"],
        tool_add_comment,
    ),
    (
        "block_card",
        "Mark a card as blocked, with the reason and the kind of blocker.",
        {
            "card_id": _CARD_ID,
            "reason": {"type": "string"},
            "category": {
                "type": "string",
                "enum": [
                    "dependency",
                    "external_vendor",
                    "waiting_on_customer",
                    "technical",
                    "people",
                    "compliance",
                    "environment",
                    "other",
                ],
                "default": "other",
            },
        },
        ["card_id", "reason"],
        tool_block_card,
    ),
    (
        "unblock_card",
        "Clear a card's open blocker (closes the blocked interval).",
        {"card_id": _CARD_ID},
        ["card_id"],
        tool_unblock_card,
    ),
    (
        "add_task",
        "Add a checklist task to a card.",
        {
            "card_id": _CARD_ID,
            "title": {"type": "string"},
            "assignee_id": {"type": "string"},
            "is_done": {"type": "boolean", "default": False},
        },
        ["card_id", "title"],
        tool_add_task,
    ),
    (
        "update_task",
        "Tick, rename, reassign or reorder a checklist task (ids come from get_card), "
        "or remove it with delete true.",
        {
            "task_id": _ID,
            "title": {"type": "string"},
            "is_done": {"type": "boolean"},
            "assignee_id": {"type": "string"},
            "position": {"type": "integer", "minimum": 0},
            "delete": {"type": "boolean", "default": False},
        },
        ["task_id"],
        tool_update_task,
    ),
    (
        "reorder_card",
        "Change a card's place inside its column: put it right before or right after "
        "another card of the same column.",
        {"card_id": _CARD_ID, "before_card_id": _ID, "after_card_id": _ID},
        ["card_id"],
        tool_reorder_card,
    ),
    (
        "log_time",
        "Log hours on a card (minutes, on a day; default today).",
        {
            "card_id": _CARD_ID,
            "minutes": {"type": "integer", "minimum": 1, "maximum": 1440},
            "worked_on": {"type": "string", "description": "YYYY-MM-DD (default today)."},
            "description": {"type": "string"},
        },
        ["card_id", "minutes"],
        tool_log_time,
    ),
    (
        "list_time",
        "The hours logged on a card, newest first, with the card's total minutes.",
        {"card_id": _CARD_ID, **_PAGE_PROPS},
        ["card_id"],
        tool_list_time,
    ),
    (
        "delete_time_entry",
        "Remove an hour entry (your own; administrators any).",
        {"entry_id": {"type": "string", "description": "Id from list_time."}},
        ["entry_id"],
        tool_delete_time_entry,
    ),
    (
        "get_people_hours",
        "People, projects and clients in a period: hours logged and cards delivered.",
        {
            "from": {"type": "string", "description": "YYYY-MM-DD."},
            "to": {"type": "string", "description": "YYYY-MM-DD."},
        },
        [],
        tool_get_people_hours,
    ),
    (
        "list_card_types",
        "The product's card types (the keys value_area takes) and whether you may edit them.",
        {"include_archived": {"type": "boolean", "default": False}},
        [],
        tool_list_card_types,
    ),
    (
        "create_card_type",
        "Add a card type to the product (master and administrators).",
        {"name": {"type": "string"}},
        ["name"],
        tool_create_card_type,
    ),
    (
        "update_card_type",
        "Rename, archive or bring back a card type, or delete one no card uses (delete true).",
        {
            "key": {"type": "string"},
            "name": {"type": ["string", "null"]},
            "archived": {"type": "boolean"},
            "delete": {"type": "boolean", "default": False},
        },
        ["key"],
        tool_update_card_type,
    ),
    (
        "reorder_card_types",
        "Put the product's card types in a new order (every key, in order).",
        {"keys": {"type": "array", "items": {"type": "string"}}},
        ["keys"],
        tool_reorder_card_types,
    ),
    (
        "create_report_link",
        "Create a client link for an issued report (read without signing in; shown once). "
        "Needs the issue_reports permission.",
        {
            "issue_id": {"type": "string"},
            "days": {"type": "integer", "minimum": 1, "description": "How long it lasts."},
        },
        ["issue_id"],
        tool_create_report_link,
    ),
    (
        "revoke_report_link",
        "Revoke a client link of an issued report.",
        {"issue_id": _ID, "link_id": _ID},
        ["issue_id", "link_id"],
        tool_revoke_report_link,
    ),
    (
        "update_report_schedule",
        "Change when a report schedule runs (cadence, weekday, day, hour), pause or resume "
        "it, or delete it (delete true).",
        {
            "schedule_id": _ID,
            "active": {"type": "boolean"},
            "cadence": {"type": "string", "enum": ["weekly", "monthly"]},
            "weekday": {"type": "integer", "minimum": 0, "maximum": 6},
            "day": {"type": "integer", "minimum": 1, "maximum": 28},
            "hour": {"type": "integer", "minimum": 0, "maximum": 23},
            "delete": {"type": "boolean", "default": False},
        },
        ["schedule_id"],
        tool_update_report_schedule,
    ),
    (
        "list_notifications",
        "Your notices in the bell, newest first, and how many are unread (standalone login). "
        "state=unread is what the bell shows; state=read the read ones, the most recently "
        "read first (kept 30 days after being read).",
        {
            "limit": {"type": "integer", "minimum": 1, "maximum": 100, "default": 20},
            "offset": {"type": "integer", "minimum": 0},
            "state": {"type": "string", "enum": ["unread", "read"]},
            "unread_only": {"type": "boolean", "default": False},
        },
        [],
        tool_list_notifications,
    ),
    (
        "mark_notifications_read",
        "Mark one notice as read (notification_id) or all of them.",
        {"notification_id": _ID},
        [],
        tool_mark_notifications_read,
    ),
    (
        "get_flow_metric",
        "One flow metric of a board: throughput (period, rolling), aging (WIP age per "
        "card), blockers, demand (per project, demand type, value area, due dates), "
        "flow-efficiency, littles-law, distribution or scatter (metric_kind: customer, "
        "system or discovery lead time), cfd (interval) or rework (rework rate: delivered "
        "items sent back at least once, by column and reason). Series come trimmed to the "
        "last max_points.",
        {
            "board_id": {"type": "string"},
            "metric": {"type": "string", "enum": _FLOW_METRICS},
            "from": {"type": "string", "description": "YYYY-MM-DD."},
            "to": {"type": "string", "description": "YYYY-MM-DD."},
            "project_id": {"type": "string"},
            "service_class": {"type": "string", "enum": _SERVICE_CLASSES},
            "segment": {"type": "string", "enum": ["upstream", "downstream", "unified"]},
            "period": {"type": "string", "enum": ["day", "week", "month"]},
            "rolling": {"type": "integer", "minimum": 1, "maximum": 26},
            "metric_kind": {"type": "string"},
            "interval": {"type": "string"},
            "max_points": {"type": "integer", "minimum": 1, "maximum": 500, "default": 30},
        },
        ["board_id", "metric"],
        tool_get_flow_metric,
    ),
    (
        "list_users",
        "The user directory (standalone): name, email, role and whether active. Use the id "
        "as assignee_id.",
        {
            "role": {"type": "string"},
            "q": {"type": "string", "description": "Part of the name or email."},
            "is_active": {"type": "boolean"},
            **_PAGE_PROPS,
        },
        [],
        tool_list_users,
    ),
    (
        "get_roles",
        "The roles and what each one may do (the permission matrix).",
        {},
        [],
        tool_get_roles,
    ),
    (
        "create_user",
        "Create a user (administrators; only a master creates a master).",
        {
            "email": {"type": "string"},
            "name": {"type": "string"},
            "password": {"type": "string", "description": "Initial password."},
            "role": {
                "type": "string",
                "enum": ["master", "administrator", "editor", "viewer", "simulator"],
                "default": "viewer",
            },
            "is_active": {"type": "boolean", "default": True},
        },
        ["email", "name", "password"],
        tool_create_user,
    ),
    (
        "update_user",
        "Change a user's name, email, role or password, or deactivate (is_active false) "
        "or reactivate them.",
        {
            "user_id": _ID,
            "email": {"type": "string"},
            "name": {"type": "string"},
            "password": {"type": "string"},
            "role": {
                "type": "string",
                "enum": ["master", "administrator", "editor", "viewer", "simulator"],
            },
            "is_active": {"type": "boolean"},
        },
        ["user_id"],
        tool_update_user,
    ),
    (
        "update_board",
        "Change a board's policies: name, description, whole-flow WIP, SLE (days and "
        "percentile), confirm_moves, allow_rework (a move back becomes a recorded "
        "rework), explicit_policies (the columns' exit criteria are shown and ticked when "
        "moving; needs the explicit_policies flag) and whether the envelope counts in the "
        "metrics.",
        {
            "board_id": _ID,
            "name": {"type": "string"},
            "description": {"type": "string"},
            "confirm_moves": {"type": "boolean"},
            "allow_rework": {"type": "boolean"},
            "explicit_policies": {"type": "boolean"},
            "count_envelope_in_metrics": {"type": "boolean"},
            "wip_min": _WIP,
            "wip_max": _WIP,
            "sle_days": {"type": "integer", "minimum": 1},
            "sle_percentile": {"type": "integer", "minimum": 1, "maximum": 99},
        },
        ["board_id"],
        tool_update_board,
    ),
    (
        "update_column",
        "Change a column: name, WIP limits, kind, segment, group, place, description, its "
        "exit criteria (up to 5 short sentences; an empty list removes them), or make it "
        "the commitment or delivery point.",
        {
            "column_id": _ID,
            "name": {"type": "string"},
            "segment": {"type": "string", "enum": ["upstream", "downstream"]},
            "kind": {"type": "string", "enum": ["envelope", "queue", "activity", "done"]},
            "position": {"type": "integer", "minimum": 0},
            "wip_min": _WIP,
            "wip_max": _WIP,
            "group_id": {"type": "string"},
            "description": {"type": "string"},
            "is_commitment_point": {"type": "boolean"},
            "is_delivery_point": {"type": "boolean"},
            "exit_criteria": _EXIT_CRITERIA,
        },
        ["column_id"],
        tool_update_column,
    ),
    (
        "get_exit_criteria_suggestions",
        "The ready-made exit criteria of the board's standard columns (Backlog, Em análise, "
        "Próximos, Em construção, Aguardando publicação, Na homologação; pt or en names). "
        "Nothing is written: apply one with update_column (exit_criteria).",
        {"board_id": _ID},
        ["board_id"],
        tool_get_exit_criteria_suggestions,
    ),
    (
        "add_column",
        "Add a column to a board.",
        {
            "board_id": _ID,
            "name": {"type": "string"},
            "segment": {"type": "string", "enum": ["upstream", "downstream"]},
            "kind": {"type": "string", "enum": ["envelope", "queue", "activity", "done"]},
            "position": {"type": "integer", "minimum": 0},
            "wip_min": _WIP,
            "wip_max": _WIP,
            "group_id": {"type": "string"},
            "description": {"type": "string"},
            "exit_criteria": _EXIT_CRITERIA,
        },
        ["board_id", "name"],
        tool_add_column,
    ),
    (
        "update_group",
        "Change a column group: name, place or WIP limits.",
        {
            "group_id": _ID,
            "name": {"type": "string"},
            "position": {"type": "integer", "minimum": 0},
            "wip_min": _WIP,
            "wip_max": _WIP,
        },
        ["group_id"],
        tool_update_group,
    ),
    (
        "get_project",
        "One project with its demand roll-up and its cards (first 50).",
        {"project_id": _ID},
        ["project_id"],
        tool_get_project,
    ),
    (
        "create_project",
        "Create a project. The key becomes the prefix of its card keys. on_hold_reason only "
        "counts with status on_hold.",
        {
            "name": {"type": "string"},
            "key": {"type": "string", "description": "2-10 capital letters or digits."},
            "description": {"type": "string"},
            "status": {
                "type": "string",
                "enum": ["discovery", "active", "on_hold", "done", "cancelled"],
            },
            "on_hold_reason": {
                "type": "string",
                "description": "Why the project is on hold (optional, up to 300 characters).",
            },
            "owner_id": {"type": "string"},
            "started_at": {"type": "string"},
            "target_date": {"type": "string"},
            "color": {"type": "string"},
        },
        ["name", "key"],
        tool_create_project,
    ),
    (
        "update_project",
        "Change a project (name, description, status, owner, dates, colour), or archive "
        "it with archive true. Status on_hold really pauses it: none of its cards moves until "
        "the status changes again, time keeps counting, and the due-date alerts are held; on "
        "the way back the owner and the administrators get one summary of what went past its "
        "SLE. Pass on_hold_reason to say why. Change the status only when the person asked.",
        {
            "project_id": _ID,
            "name": {"type": "string"},
            "description": {"type": "string"},
            "status": {
                "type": "string",
                "enum": ["discovery", "active", "on_hold", "done", "cancelled"],
            },
            "on_hold_reason": {
                "type": "string",
                "description": "Why the project is on hold (optional, up to 300 characters).",
            },
            "owner_id": {"type": "string"},
            "started_at": {"type": "string"},
            "target_date": {"type": "string"},
            "color": {"type": "string"},
            "archived": {"type": "boolean"},
            "archive": {"type": "boolean", "default": False},
        },
        ["project_id"],
        tool_update_project,
    ),
    (
        "whoami",
        "Who the MCP is signed in as (name, email, role) and what that role may do.",
        {},
        [],
        tool_whoami,
    ),
    (
        "get_workspace_settings",
        "Read only: the feature flags in force, the plans and the workspace settings.",
        {},
        [],
        tool_get_workspace_settings,
    ),
    (
        "list_card_delivery",
        "Read only: a card's Delivery tab — the environments it is deployed to (version, "
        "since when, result), its links (PRs, branches, commits, pipelines, deployments, "
        "incidents), the timeline of DevOps events and the open move proposals. Needs the "
        "devops_events feature (403 feature_disabled otherwise).",
        {"card": _CARD_ID},
        ["card"],
        tool_list_card_delivery,
    ),
    (
        "get_readiness",
        "Read only: are these cards ready to ship? Returns ready (true only when every "
        "card reached the board's readiness column), each card's column, acceptance, "
        "blocks, open rework, linked incidents and SLE age, and the reasons it is not ready.",
        {
            "cards": {
                "type": "array",
                "items": {"type": "string"},
                "minItems": 1,
                "description": "Card keys, e.g. ['NGK-1', 'NGK-2'].",
            }
        },
        ["cards"],
        tool_get_readiness,
    ),
    (
        "list_integrations",
        "Read only: the DevOps integrations of the product (name, source tool, scopes, "
        "environment map, token prefix, webhook URL, active, last event, event count). "
        "Tokens and secrets are never returned. Administrators only.",
        {},
        [],
        tool_list_integrations,
    ),
    (
        "get_card_ci",
        "Read only: a card's CI time (wall-clock time with a pipeline running), time in "
        "the red, reruns, flaky tests and its last runs, plus what it waits on (red "
        "pipeline, PR without review, pending approval, dependency) and whether that wait "
        "already blocks it. Needs the devops_dev_feedback feature.",
        {"card": _CARD_ID},
        ["card"],
        tool_get_card_ci,
    ),
    (
        "list_unlinked_work",
        "Read only: the No card box — PRs, branches and deploys the delivery tools told "
        "about that no card names — with the share of the work that has a card and, for "
        "a board, the real WIP (cards in progress plus open PRs without a card) against "
        "the declared WIP. Needs the devops_unlinked_work feature.",
        {
            "board": {"type": "string", "description": "Board id or slug, for the real WIP."},
            "ignored": {"type": "boolean", "description": "List the ignored items instead."},
            "days": {"type": "integer", "minimum": 1, "maximum": 365},
        },
        [],
        tool_list_unlinked_work,
    ),
    (
        "list_card_dependencies",
        "Read only: what a card depends on (a PR or deploy of another repository, a card "
        "of another board) and which cards depend on it; without a card, the product's "
        "dependencies (open by default). Needs the devops_dependencies feature.",
        {
            "card": _CARD_ID,
            "state": {"type": "string", "enum": ["open", "resolved", "all"]},
        },
        [],
        tool_list_card_dependencies,
    ),
    (
        "get_delivery_metrics",
        "Read only: a board's delivery panel — the five DORA metrics (deployment "
        "frequency, change lead time, change failure rate, failed deployment recovery "
        "time, deployment rework rate) with their level and the previous period, the "
        "customer lead time from idea to production split by phase (discovery, build, "
        "waiting for publication, validation, release), the flow by card type, cards per "
        "deploy and the wait for publication, deploy against release, and the production "
        "deploys. Below 8 observations a number is only an indication (low_confidence). "
        "Pass details for the per-card rows. Needs the devops_delivery_metrics feature.",
        {
            "board_id": {"type": "string", "description": "Board id or slug."},
            "from": {"type": "string", "description": "YYYY-MM-DD (default: 30 days ago)."},
            "to": {"type": "string", "description": "YYYY-MM-DD (default: today)."},
            "project_id": {"type": "string"},
            "service_class": {"type": "string", "enum": _SERVICE_CLASSES},
            "segment": {"type": "string"},
            "details": {"type": "boolean", "description": "Include the per-card rows."},
        },
        ["board_id"],
        tool_get_delivery_metrics,
    ),
    (
        "list_deployments",
        "Read only: the product's deploys, newest first (environment, service, version, "
        "commit, result, date, the cards that went). Needs the devops_events feature.",
        {
            "environment": {"type": "string", "description": "Environment name, e.g. prod."},
            "service": {"type": "string"},
            "result": {"type": "string", "enum": ["success", "failure", "rolledback"]},
            "from": {"type": "string", "description": "YYYY-MM-DD."},
            "to": {"type": "string", "description": "YYYY-MM-DD."},
            "limit": {"type": "integer", "minimum": 1, "maximum": 500},
            "offset": {"type": "integer", "minimum": 0},
        },
        [],
        tool_list_deployments,
    ),
    (
        "get_release_notes",
        "Read only: the release notes of a deploy in Markdown, grouped by card type and "
        "project (the card's release note, or its title). Pass deployment_id, or "
        "environment for its last successful deploy. Nagare does not publish them. Needs "
        "the devops_delivery_metrics feature.",
        {
            "deployment_id": {"type": "string", "description": "From list_deployments."},
            "environment": {"type": "string", "description": "Its last good deploy."},
        },
        [],
        tool_get_release_notes,
    ),
    (
        "forecast_to_production",
        "Read only: Monte Carlo 'when will N items be done' plus 'when will they be in "
        "production', adding the board's real publication time (delivery → deploy or "
        "release). Report the 85th percentile as the commitment date. Needs the "
        "monte_carlo and devops_delivery_metrics features.",
        {
            "board_id": {"type": "string", "description": "Board id or slug."},
            "items": {"type": "integer", "minimum": 1, "maximum": 10000},
            "sample_weeks": {"type": "integer", "minimum": 1, "maximum": 520},
        },
        ["board_id", "items"],
        tool_forecast_to_production,
    ),
    (
        "list_incidents",
        "Read only: the product's incidents, newest first (F4, failure demand): severity, "
        "environment, the deploy active there, the failure card, the recent changes (the "
        "cards of that deploy, each recent, confirmed or dismissed: a mechanical list, not "
        "an analysis), whether it counts as a change failure and the recovery time. Pass "
        "incident_id for one. Needs the devops_failure_demand feature.",
        {
            "incident_id": {"type": "string", "description": "One incident."},
            "state": {"type": "string", "enum": ["open", "resolved"]},
            "project_id": {"type": "string"},
            "since": {"type": "string", "description": "Detected since (ISO date)."},
            "limit": {"type": "integer", "minimum": 1, "maximum": 500},
            "offset": {"type": "integer", "minimum": 0},
        },
        [],
        tool_list_incidents,
    ),
    (
        "decide_incident_change",
        "Confirm a recent change of an incident as its cause, dismiss it, or put it back "
        "as recent. Only a person decides: ask before calling. An incident whose changes "
        "are all dismissed leaves the change failure rate. Needs the devops_failure_demand "
        "feature and write access to the failure card.",
        {
            "incident_id": {"type": "string", "description": "From list_incidents."},
            "card": _CARD_ID,
            "decision": {"type": "string", "enum": ["confirmed", "dismissed", "recent"]},
        },
        ["incident_id", "card", "decision"],
        tool_decide_incident_change,
    ),
    (
        "list_security_findings",
        "Read only: the product's security findings (F4, security as demand), newest "
        "first: CVE or rule, package, repository, severity, state (open, fixed, "
        "dismissed), the tools that reported it, the card and the fix SLA (days, age, "
        "percent, breached). Pass finding_id for one. Needs the devops_security_demand "
        "feature.",
        {
            "finding_id": {"type": "string", "description": "One finding."},
            "state": {"type": "string", "enum": ["open", "fixed", "dismissed"]},
            "severity": {
                "type": "string",
                "enum": ["critical", "high", "medium", "low", "info"],
            },
            "project_id": {"type": "string"},
            "board_id": {"type": "string", "description": "The findings of a board's projects."},
            "limit": {"type": "integer", "minimum": 1, "maximum": 500},
            "offset": {"type": "integer", "minimum": 0},
        },
        [],
        tool_list_security_findings,
    ),
    (
        "get_security_sla",
        "Read only: a board's fix SLA read as the SLE, per severity: findings found and "
        "closed in the period, how many within the deadline, P50/P85 of the days to fix, "
        "the open ones past their deadline, and the open ones nearest to it. Needs the "
        "devops_security_demand feature.",
        {
            "board_id": {"type": "string", "description": "Board id or slug."},
            "from": {"type": "string", "description": "YYYY-MM-DD (default: 30 days ago)."},
            "to": {"type": "string", "description": "YYYY-MM-DD (default: today)."},
            "project_id": {"type": "string"},
        },
        ["board_id"],
        tool_get_security_sla,
    ),
    (
        "get_ai_agent_metrics",
        "Read only: AI agents in a board's flow (DVO-17) — the code changes (PRs and "
        "commits) of the board's cards by author kind (person, AI agent, bot, by the "
        "product's patterns such as Co-Authored-By: Claude), the agents' cards against the "
        "people's and the mixed ones (WIP now, lead time P50/P85, rework rate) and the "
        "human review load the agents create (PRs that asked for review, reviews people "
        "did, review wait in hours, share of all human reviews). No person is named. "
        "Pass details for the weekly series. Needs the devops_ai_agents feature.",
        {
            "board_id": {"type": "string", "description": "Board id or slug."},
            "from": {"type": "string", "description": "YYYY-MM-DD (default: 90 days ago)."},
            "to": {"type": "string", "description": "YYYY-MM-DD (default: today)."},
            "project_id": {"type": "string"},
            "service_class": {"type": "string", "enum": _SERVICE_CLASSES},
            "details": {"type": "boolean", "description": "Include the weekly series."},
        },
        ["board_id"],
        tool_get_ai_agent_metrics,
    ),
    (
        "get_real_flow",
        "Read only: the real flow against the drawn board (DVO-18), by process mining over "
        "the moves and the delivery events — each column's use (entered, crossed without "
        "stopping) and the suggestions: unused or rarely used columns, steps the events "
        "reveal that the board does not draw (time after the merge or a deploy with the "
        "card still in the same column), work starting before the commitment, frequent "
        "returns. It only suggests; nothing changes on the board. Needs at least 8 cards "
        "that moved in the period (enough_sample). Pass details for the path graph and the "
        "variants. Needs the devops_flow_insights feature.",
        {
            "board_id": {"type": "string", "description": "Board id or slug."},
            "from": {"type": "string", "description": "YYYY-MM-DD (default: 90 days ago)."},
            "to": {"type": "string", "description": "YYYY-MM-DD (default: today)."},
            "project_id": {"type": "string"},
            "service_class": {"type": "string", "enum": _SERVICE_CLASSES},
            "details": {"type": "boolean", "description": "Include the graph and variants."},
        },
        ["board_id"],
        tool_get_real_flow,
    ),
    (
        "get_flow_signals",
        "Read only: whether a board's flow got worse (DVO-19) — process behaviour charts "
        "(XmR) of weekly throughput, mean WIP age and arrivals minus departures, their "
        "limits (provisional under 20 weeks, none under 6) and the signals active at the "
        "last whole week on the worse side (a point beyond the limit, 8 in a row on one "
        "side, 3 of 4 near the limit, a moving range jump), each with why: the column and "
        "its cards. The last 12 weeks of each chart unless details. Needs the "
        "devops_flow_insights feature.",
        {
            "board_id": {"type": "string", "description": "Board id or slug."},
            "to": {"type": "string", "description": "YYYY-MM-DD (default: today)."},
            "project_id": {"type": "string"},
            "service_class": {"type": "string", "enum": _SERVICE_CLASSES},
            "details": {"type": "boolean", "description": "Every week of the charts."},
        },
        ["board_id"],
        tool_get_flow_signals,
    ),
    (
        "get_change_trail",
        "Read only: the change trail for audit of a board (DVO-16, report REP-17) — per "
        "card, every step from the commits to the incidents: commits, approvals (who), "
        "merge, pipeline, deploy (who, when, where), acceptance, delivery, rework, incidents "
        "and the decisions on them, read from the append-only ledger chained by SHA-256, "
        "with each step's ledger entry and hash. Per period (from/to or period) or per "
        "deploy (deployment_id: only that deploy's cards). The chain is checked first and "
        "the result comes in the 'chain' section. Pass details for the ledger entries "
        "themselves (enough to recompute every hash). For master, administrators and "
        "people marked as auditors; needs the devops_audit_trail feature.",
        {
            "board_id": {"type": "string", "description": "Board id or slug."},
            "deployment_id": {"type": "string", "description": "Only this deploy's cards."},
            "period": {"type": "string", "enum": ["week", "month"]},
            "from": {"type": "string", "description": "YYYY-MM-DD."},
            "to": {"type": "string", "description": "YYYY-MM-DD."},
            "details": {"type": "boolean", "description": "Include the ledger entries."},
        },
        ["board_id"],
        tool_get_change_trail,
    ),
    (
        "check_audit_chain",
        "Check the audit ledger (DVO-16): seals the facts still pending and recomputes the "
        "product's whole SHA-256 chain. Returns ok, the number of entries, the last hash "
        "and, when broken, where and why (edited, relinked, missing, head). A new break is "
        "written into the chain as a fact of its own and warns master and administrators "
        "in the bell; nothing is fixed. For master, administrators and auditors; needs the "
        "devops_audit_trail feature.",
        {},
        [],
        tool_check_audit_chain,
    ),
    (
        "correct_card_timeline",
        "Correct the real dates of an existing card (NGK-144): its creation date and the date "
        "of movements of its history (ids from get_card's movements; the creation movement "
        "follows created_at). Commitment, delivery, envelope opening and the time in each "
        "column are recalculated, so the metrics read as if the card had moved on those "
        "dates. Dates in order (each strictly after the previous) and not in the future; "
        "without an offset they are read in the product's time zone. A reason is mandatory; "
        "the correction becomes a history line and an audit fact. Master and administrator "
        "only. For loads of old cards: create and move through the API, then correct.",
        {
            "card_id": _CARD_ID,
            "created_at": {
                "type": "string",
                "description": "New creation date, ISO (2026-11-12T14:00:00-03:00 or 2026-11-12).",
            },
            "movements": {
                "type": "array",
                "items": {
                    "type": "object",
                    "properties": {
                        "movement_id": {"type": "string"},
                        "moved_at": {"type": "string", "description": "New date, ISO."},
                    },
                    "required": ["movement_id", "moved_at"],
                    "additionalProperties": False,
                },
                "description": "Movements to re-date; the ones left out keep their date.",
            },
            "reason": {"type": "string", "description": "Why the dates change (mandatory)."},
        },
        ["card_id", "reason"],
        tool_correct_card_timeline,
    ),
    (
        "get_impact_report",
        "The impact report (NGK-201): the numbers of a case study for one or more boards and a "
        "period: SLE met (from the commitment), customer and system lead time (p50, p85), "
        "where the work waits (mean days per column), throughput before and after a change "
        "date, the age of the WIP and the failure demand. Only deliveries with trustworthy "
        "dates count: a commitment or delivery in a minute with bulk_threshold (10) or more "
        "movements is a load and is left out, unless every movement of that minute has its "
        "seconds at zero (dates written by hand) or the card's timeline was corrected. It "
        "names no card or person. Needs the impact_report flag (Business).",
        {
            "board_ids": {
                "type": "array",
                "items": {"type": "string"},
                "description": "Board ids or slugs (up to 20).",
            },
            "from": {"type": "string", "description": "Start, ISO date or instant."},
            "to": {"type": "string", "description": "End, ISO date or instant (default now)."},
            "change_date": {
                "type": "string",
                "description": "A change to measure: throughput before against after it.",
            },
            "bulk_threshold": {
                "type": "integer",
                "minimum": 0,
                "description": "Movements per minute that mark a load (0: no filter).",
            },
        },
        ["board_ids"],
        tool_get_impact_report,
    ),
    (
        "list_impact_cases",
        "The product's case studies (NGK-202): drafts, published and withdrawn. Master and "
        "administrator; needs the impact_cases flag (Business, off until switched on).",
        {"status": {"type": "string", "enum": ["draft", "published", "withdrawn"]}},
        [],
        tool_list_impact_cases,
    ),
    (
        "create_impact_case",
        "Write a case study draft (NGK-202) from an impact report: the boards, each with the "
        "label it shows in public in place of its name, the period, an optional change date, "
        "the title, the customer's name, a summary, the text and a quote. Nothing is public "
        "until publish_impact_case. The address (slug) comes from the title when not given.",
        {
            "title": {"type": "string"},
            "boards": {
                "type": "array",
                "items": {
                    "type": "object",
                    "properties": {
                        "board_id": {"type": "string"},
                        "label": {"type": "string", "description": "Shown instead of the name."},
                    },
                    "required": ["board_id", "label"],
                    "additionalProperties": False,
                },
            },
            "from": {"type": "string", "description": "Start, ISO date or instant."},
            "to": {"type": "string", "description": "End, ISO date or instant."},
            "change_date": {"type": "string"},
            "bulk_threshold": {"type": "integer", "minimum": 0},
            "customer_name": {"type": "string"},
            "summary": {"type": "string"},
            "body": {"type": "string", "description": "The case's text (markdown)."},
            "quote": {"type": "string"},
            "quote_author": {"type": "string", "description": "Who speaks, as it should show."},
            "slug": {"type": "string", "description": "Public address (a-z, 0-9, hyphens)."},
            "locale": {"type": "string"},
        },
        ["title", "boards", "from", "to"],
        tool_create_impact_case,
    ),
    (
        "update_impact_case",
        "Change a case study (NGK-202). Texts (title, customer, summary, text, quote, address) "
        "always; boards, period, change date and the bulk threshold only in a draft: the "
        "numbers of a published case never change (write a new case for new numbers).",
        {
            "case_id": _ID,
            "title": {"type": "string"},
            "customer_name": {"type": "string"},
            "summary": {"type": "string"},
            "body": {"type": "string"},
            "quote": {"type": "string"},
            "quote_author": {"type": "string"},
            "slug": {"type": "string"},
            "locale": {"type": "string"},
            "boards": {
                "type": "array",
                "items": {
                    "type": "object",
                    "properties": {"board_id": {"type": "string"}, "label": {"type": "string"}},
                    "required": ["board_id", "label"],
                    "additionalProperties": False,
                },
            },
            "from": {"type": "string"},
            "to": {"type": "string"},
            "change_date": {"type": "string"},
            "bulk_threshold": {"type": "integer", "minimum": 0},
        },
        ["case_id"],
        tool_update_impact_case,
    ),
    (
        "preview_impact_case",
        "What the public page would show for a case study (NGK-202): for a draft, the numbers "
        "computed now, already anonymised; for a published case, its frozen numbers.",
        {"case_id": _ID},
        ["case_id"],
        tool_preview_impact_case,
    ),
    (
        "publish_impact_case",
        "Publish a case study on the public page, without sign-in (NGK-202). Publishing a "
        "draft freezes its numbers; a withdrawn case comes back with the numbers it had. "
        "Outward-facing: confirm with the person first.",
        {"case_id": _ID},
        ["case_id"],
        tool_publish_impact_case,
    ),
    (
        "withdraw_impact_case",
        "Take a published case study off the public page (NGK-202); it can be published again.",
        {"case_id": _ID},
        ["case_id"],
        tool_withdraw_impact_case,
    ),
    (
        "delete_impact_case",
        "Delete a draft or a withdrawn case study (NGK-202); a published one is withdrawn first.",
        {"case_id": _ID},
        ["case_id"],
        tool_delete_impact_case,
    ),
    (
        "get_triage",
        "The upstream options of a board ranked by CD3 (NGK-150): cost of delay per week "
        "divided by the duration in weeks, the duration being the board's median lead time "
        "for the card's size (or the product's table while there is little history). Cards "
        "without a size or a cost of delay come last, saying which one is missing. Set the "
        "cost of delay with update_card (cod_value and cod_urgency, or cod_weekly).",
        {"board_id": {"type": "string", "description": "Board id."}},
        ["board_id"],
        tool_get_triage,
    ),
    (
        "discard_card",
        "Take a card off the board with a reason (NGK-150): before the commitment point it is "
        "discarded (a good, cheap decision), after it aborted. The card is archived and the "
        "reason feeds the discard and abort rates. Reasons from list_discard_reasons; "
        "'other' needs a note. Undo with archive_card restore on the standalone Nagare; in a "
        "Pampufa product a card never goes back, and one that guards a court deadline also "
        "needs a note and confirm=true, given only when the person said so.",
        {
            "card_id": _CARD_ID,
            "reason": {"type": "string", "description": "Reason key (list_discard_reasons)."},
            "note": {"type": "string", "maxLength": 500, "description": "A few words on why."},
            "confirm": {
                "type": "boolean",
                "description": "The person confirmed cancelling a card with a court deadline.",
            },
        },
        ["card_id", "reason"],
        tool_discard_card,
    ),
    (
        "list_discard_reasons",
        "The product's reasons to discard or abort a card (NGK-150), in use.",
        {},
        [],
        tool_list_discard_reasons,
    ),
    (
        "get_discard_rate",
        "Discard rate upstream (discarded ÷ (discarded + committed)) and abort rate after the "
        "commitment point (aborted ÷ (aborted + delivered)) of a board in a window, with the "
        "reasons grouped (NGK-150). Window defaults to the last 90 days.",
        {
            "board_id": {"type": "string", "description": "Board id."},
            "from": {"type": "string", "description": "YYYY-MM-DD, first day."},
            "to": {"type": "string", "description": "YYYY-MM-DD, last day."},
            "project_id": {"type": "string"},
        },
        ["board_id"],
        tool_get_discard_rate,
    ),
    (
        "get_project_forecast_health",
        "The forecast health of a project with a target date (NGK-151): the chance that all "
        "its open cards are done by the target date, from a Monte Carlo over the last 12 "
        "weeks of throughput of the project's boards, run every night. Band green from 85%, "
        "yellow below, red below 50% (no_data without throughput); the 85% date and the "
        "50/70/85/95% levels. refresh=true computes it now instead of reading the night's "
        "run (the project's owner or an administrator).",
        {
            "project_id": {"type": "string", "description": "Project id or key."},
            "refresh": {"type": "boolean", "description": "Compute now (default false)."},
        },
        ["project_id"],
        tool_get_project_forecast_health,
    ),
    (
        "set_project_forecast_health",
        "Switch a project's forecast health on or off (NGK-151; the project's owner or an "
        "administrator). Born on in projects with a target date; off hides the badge and "
        "stops the night's run and the red notice for that project.",
        {
            "project_id": {"type": "string", "description": "Project id or key."},
            "enabled": {"type": "boolean"},
        },
        ["project_id", "enabled"],
        tool_set_project_forecast_health,
    ),
]

for _name, _description, _properties, _required, _handler in NEW_TOOLS:
    TOOLS.append(
        {
            "name": _name,
            "description": _description,
            "inputSchema": _schema(_properties, _required),
        }
    )
    HANDLERS[_name] = _handler

assert {t["name"] for t in TOOLS} == set(HANDLERS), "tool catalogue and handlers disagree"


# ---------------------------------------------------------------------------
# NGK-149: the portfolio (PF1–PF15). These tools are listed only while the workspace has
# the `project_portfolio` flag on; off, the catalogue is exactly TOOLS.
# ---------------------------------------------------------------------------

PORTFOLIO_FLAG = "project_portfolio"


def _phase_line(phase: dict[str, Any]) -> dict[str, Any]:
    out = _pick(phase, "id", "key", "label", "status", "limit_max", "count", "on_hold_count")
    for mark in ("is_commitment", "is_delivery", "over"):
        if phase.get(mark):
            out[mark] = True
    return out


def _portfolio_project(project: dict[str, Any], phases: dict[str, str]) -> dict[str, Any]:
    out = _pick(
        project,
        "id",
        "key",
        "name",
        "status",
        "phase_since",
        "phase_committed_at",
        "phase_delivered_at",
        "on_hold_since",
        "on_hold_reason",
        "owner_name",
        "target_date",
        "card_count",
        "in_flight_count",
        "delivered_count",
    )
    for field, name in (("phase_id", "phase"), ("suggested_phase_id", "suggested_phase")):
        if project.get(field) in phases:
            out[name] = phases[project[field]]
    return out


def _portfolio_out(data: dict[str, Any]) -> dict[str, Any]:
    names = {p["id"]: p["label"] for p in data["phases"]}
    placed = [{k: v for k, v in p.items() if k != "suggested_phase_id"} for p in data["projects"]]
    waiting = [{k: v for k, v in p.items() if k != "phase_id"} for p in data["to_place"]]
    return {
        "phases": [_phase_line(p) for p in data["phases"]],
        "projects": [_portfolio_project(p, names) for p in placed],
        "to_place": [_portfolio_project(p, names) for p in waiting],
        "limit_policy": data["limit_policy"],
    }


def _phase_detail(data: dict[str, Any]) -> dict[str, Any]:
    phase = data.get("phase")
    return {
        "project": _portfolio_project(data["project"], {phase["id"]: phase["label"]})
        if phase
        else _portfolio_project(data["project"], {}),
        "history": [
            _pick(
                h,
                "kind",
                "from_phase",
                "to_phase",
                "status",
                "at",
                "informed",
                "recorded_at",
                "actor_name",
                "reason",
                "is_backward",
                "over_limit",
            )
            for h in data["history"]
        ],
        "cards_in_progress": [
            _pick(c, "key", "title", "board_name", "column_name", "committed_at")
            for c in data["cards_in_progress"]
        ],
    }


def _phase_ref(client: NagareClient, wanted: str) -> str:
    """A phase by id, key or the name people see."""
    phases = client.get("/portfolio")["phases"]
    text = wanted.strip().casefold()
    for phase in phases:
        if text in (phase["id"], phase["key"].casefold(), phase["label"].casefold()):
            return str(phase["id"])
    known = ", ".join(f"{p['label']} ({p['key']})" for p in phases)
    raise ToolError(f"There is no phase `{wanted}`. Phases: {known}.")


def _phase_dates(client: NagareClient, dates: Any) -> dict[str, Any]:
    if not isinstance(dates, dict):
        raise ToolError("`dates` must be an object: {phase: YYYY-MM-DD}.")
    return {_phase_ref(client, str(phase)): day for phase, day in dates.items() if day}


def tool_get_portfolio(client: NagareClient, args: dict[str, Any]) -> dict[str, Any]:
    return _portfolio_out(client.get("/portfolio"))


def tool_move_project_phase(client: NagareClient, args: dict[str, Any]) -> dict[str, Any]:
    project_id = _require(args, "project_id")
    body = {
        "phase_id": _phase_ref(client, _require(args, "phase")),
        **_body(args, ("reason", "outcome")),
    }
    return {
        "moved": True,
        **_phase_detail(client.post(f"/projects/{_q(project_id)}/phase", body)),
    }


def tool_place_project(client: NagareClient, args: dict[str, Any]) -> dict[str, Any]:
    project_id = _require(args, "project_id")
    body = {
        "phase_id": _phase_ref(client, _require(args, "phase")),
        "dates": _phase_dates(client, args.get("dates") or {}),
        **_body(args, ("outcome",)),
    }
    return {
        "placed": True,
        **_phase_detail(client.post(f"/projects/{_q(project_id)}/position", body)),
    }


def tool_set_project_phase_dates(client: NagareClient, args: dict[str, Any]) -> dict[str, Any]:
    project_id = _require(args, "project_id")
    body = {"dates": _phase_dates(client, args.get("dates"))}
    return {
        "updated": True,
        **_phase_detail(client.put(f"/projects/{_q(project_id)}/phase-dates", body)),
    }


def tool_get_project_phase_history(client: NagareClient, args: dict[str, Any]) -> dict[str, Any]:
    project_id = _require(args, "project_id")
    return _phase_detail(client.get(f"/projects/{_q(project_id)}/phase-history"))


def tool_set_portfolio_phases(client: NagareClient, args: dict[str, Any]) -> dict[str, Any]:
    phases = args.get("phases")
    if not isinstance(phases, list) or not phases:
        raise ToolError("Missing required argument `phases` (the whole list, in order).")
    known = {p["id"]: p for p in client.get("/portfolio")["phases"]}
    by_key = {p["key"]: p["id"] for p in known.values()}
    body = []
    for phase in phases:
        if not isinstance(phase, dict):
            raise ToolError("Each phase must be an object.")
        ref = phase.get("id")
        ref = by_key.get(ref, ref)
        # What is left out of a phase that exists stays as it is.
        old = _pick(known.get(ref), "name", "status", "limit_max", "is_commitment", "is_delivery")
        body.append({**old, **{k: v for k, v in phase.items() if k != "id"}, "id": ref})
    return _portfolio_out(client.put("/portfolio/phases", {"phases": body}))


def tool_set_portfolio_limit_policy(client: NagareClient, args: dict[str, Any]) -> dict[str, Any]:
    return client.patch("/portfolio/settings", {"limit_policy": _require(args, "limit_policy")})


def tool_list_waiting_cards(client: NagareClient, args: dict[str, Any]) -> dict[str, Any]:
    payload = client.get(
        "/portfolio/waiting",
        {"project_id": args.get("project_id"), "board_id": args.get("board_id")}
        | _page_params(args),
    )

    def shape(card: dict[str, Any]) -> dict[str, Any]:
        out = _pick(
            card,
            "key",
            "title",
            "board_name",
            "column_name",
            "waiting_since",
            "assignee_name",
            "service_class",
            "due_date",
            "is_blocked",
            "blocked_reason",
        )
        if card.get("envelope_state") == "sealed":
            out["title"] = "(sealed envelope)"
        project = card.get("project")
        if project:
            out["project"] = project["key"]
            if project.get("on_hold"):
                out["project_on_hold"] = True
        return out

    return {**_page(payload, "cards", shape), "marked_columns": payload.get("marked_columns", 0)}


def tool_get_waiting_columns(client: NagareClient, args: dict[str, Any]) -> dict[str, Any]:
    data = client.get(f"/boards/{_q(_require(args, 'board_id'))}/waiting-columns")
    return {"board": data["board_name"], "columns": data["items"]}


def tool_set_waiting_columns(client: NagareClient, args: dict[str, Any]) -> dict[str, Any]:
    url = f"/boards/{_q(_require(args, 'board_id'))}/waiting-columns"
    wanted = args.get("columns")
    if not isinstance(wanted, list):
        raise ToolError("Missing required argument `columns` (ids or names; [] unmarks all).")
    items = client.get(url)["items"]
    ids = []
    for ref in wanted:
        text = str(ref).strip().casefold()
        found = [c["id"] for c in items if text in (c["id"], c["name"].casefold())]
        if len(found) != 1:
            names = ", ".join(c["name"] for c in items if c["can_wait"])
            problem = "is not a column of the board" if not found else "names two columns: pass ids"
            raise ToolError(f"`{ref}` {problem}. Columns: {names}.")
        ids.append(found[0])
    data = client.put(url, {"column_ids": ids})
    return {"updated": True, "board": data["board_name"], "columns": data["items"]}


_PHASE = {"type": "string", "description": "The phase: its name, key or id."}
_PROJECT_REF = {"type": "string", "description": "Project id or key."}
_BOARD_REF = {"type": "string", "description": "Board id."}
_OUTCOME = {
    "type": "string",
    "enum": ["done", "cancelled"],
    "description": "How the project ended; required for a closing phase.",
}
_DATES = {
    "type": "object",
    "additionalProperties": {"type": "string"},
    "description": "The real day each phase started, {phase: YYYY-MM-DD}. Leave out what "
    "nobody knows; never guess a date.",
}

PORTFOLIO_TOOLS: list[tuple[str, str, dict[str, Any], list[str], Callable[..., Any]]] = [
    (
        "get_portfolio",
        "The portfolio: the phases the projects walk through (with limit, how many projects "
        "each holds and which is the commitment and the delivery), the projects with their "
        "phase and dates, and to_place, the ones that still need a phase.",
        {},
        [],
        tool_get_portfolio,
    ),
    (
        "move_project_phase",
        "Move a project to another phase; the phase decides its status. Going back, closing "
        "and passing a phase's limit need a reason. Closing also needs the outcome and is "
        "refused while the project has cards in progress (the error lists them). A project on "
        "hold keeps its phase: use update_project with status active to resume it. Move it "
        "only when the person asked, with their reason, not one of yours.",
        {
            "project_id": _PROJECT_REF,
            "phase": _PHASE,
            "reason": {"type": "string", "maxLength": 500},
            "outcome": _OUTCOME,
        },
        ["project_id", "phase"],
        tool_move_project_phase,
    ),
    (
        "place_project",
        "Say which phase a project of to_place is already in, with the real dates when they "
        "are known (kept as informed). It asks for no reason and no limit stops it.",
        {
            "project_id": _PROJECT_REF,
            "phase": _PHASE,
            "dates": _DATES,
            "outcome": _OUTCOME,
        },
        ["project_id", "phase"],
        tool_place_project,
    ),
    (
        "set_project_phase_dates",
        "Correct the informed dates of a project placed by hand: send the whole set again (a "
        "phase left out becomes unknown). What the Nagare recorded by itself does not change.",
        {"project_id": _PROJECT_REF, "dates": _DATES},
        ["project_id", "dates"],
        tool_set_project_phase_dates,
    ),
    (
        "get_project_phase_history",
        "A project's changes of phase (when, who, why, informed or recorded), the newest "
        "first, and its cards in progress, which are what closing it waits for.",
        {"project_id": _PROJECT_REF},
        ["project_id"],
        tool_get_project_phase_history,
    ),
    (
        "set_portfolio_phases",
        "Replace the list of phases, in order: rename, add, remove, reorder or change limits. "
        "Send every phase (call get_portfolio first); one without id is new. Phases in "
        "discovery come first, then the active ones, then the closing ones. Exactly one active "
        "phase is the commitment and a later one the delivery. A phase with projects cannot be "
        "removed. Master or administrator.",
        {
            "phases": {
                "type": "array",
                "items": {
                    "type": "object",
                    "properties": {
                        "id": {"type": "string", "description": "Id or key; empty for a new one."},
                        "name": {"type": "string", "maxLength": 80},
                        "status": {"type": "string", "enum": ["discovery", "active", "closed"]},
                        "limit_max": {
                            "type": ["integer", "null"],
                            "minimum": 1,
                            "description": "How many projects at once; null for no limit.",
                        },
                        "is_commitment": {"type": "boolean"},
                        "is_delivery": {"type": "boolean"},
                    },
                    "additionalProperties": False,
                },
            }
        },
        ["phases"],
        tool_set_portfolio_phases,
    ),
    (
        "set_portfolio_limit_policy",
        "What a phase over its limit does: signal (the project goes in with a reason) or block "
        "(it does not). Master or administrator.",
        {"limit_policy": {"type": "string", "enum": ["signal", "block"]}},
        ["limit_policy"],
        tool_set_portfolio_limit_policy,
    ),
    (
        "list_waiting_cards",
        "Everything that waits for a person, across the boards: the cards in the columns "
        "marked for it and the blocked ones, who waits longest first. If marked_columns is 0, "
        "no column was marked yet and only the blocked cards appear.",
        {"project_id": _PROJECT_REF, "board_id": _BOARD_REF, **_PAGE_PROPS},
        [],
        tool_list_waiting_cards,
    ),
    (
        "get_waiting_columns",
        "Which columns of a board are marked 'here the card waits for a person'.",
        {"board_id": _BOARD_REF},
        ["board_id"],
        tool_get_waiting_columns,
    ),
    (
        "set_waiting_columns",
        "Mark the columns of a board where the card waits for a person: the whole set, by name "
        "or id (one left out is unmarked). Master or administrator.",
        {"board_id": _BOARD_REF, "columns": {"type": "array", "items": {"type": "string"}}},
        ["board_id", "columns"],
        tool_set_waiting_columns,
    ),
]
PORTFOLIO_HANDLERS = {name: handler for name, _d, _p, _r, handler in PORTFOLIO_TOOLS}

#: With the portfolio on, creating and changing a project take the phase's fields too.
_PHASE_REASON = {
    "type": "string",
    "maxLength": 500,
    "description": "Why, when the phase asks for it (closing, going back, over the limit).",
}
_PROJECT_EXTRA: dict[str, dict[str, Any]] = {
    "create_project": {
        "phase": {
            "type": "string",
            "description": "The phase it is born in (name, key or id); the first one if empty.",
        },
        "phase_reason": _PHASE_REASON,
    },
    "update_project": {"phase_reason": _PHASE_REASON},
}


def _catalogue(portfolio: bool) -> list[dict[str, Any]]:
    """The tools this workspace has: TOOLS, plus the portfolio's while it is on."""
    if not portfolio:
        return TOOLS
    listed = []
    for tool in TOOLS:
        extra = _PROJECT_EXTRA.get(tool["name"])
        if extra:
            schema = tool["inputSchema"]
            tool = {
                **tool,
                "description": f"{tool['description']} The portfolio is on: the phase rules the "
                "status, so a new status moves the project to the first phase of that status.",
                "inputSchema": {**schema, "properties": {**schema["properties"], **extra}},
            }
        listed.append(tool)
    return [
        *listed,
        *(
            {
                "name": name,
                "description": description,
                "inputSchema": _schema(properties, required),
            }
            for name, description, properties, required, _handler in PORTFOLIO_TOOLS
        ),
    ]


# ---------------------------------------------------------------------------
# JSON-RPC dispatch
# ---------------------------------------------------------------------------


class MCPServer:
    """Protocol layer: turns JSON-RPC messages into REST calls and back."""

    def __init__(self, client: NagareClient, verbose: bool = False) -> None:
        self.client = client
        self.verbose = verbose
        self.initialized = False

    # -- helpers ------------------------------------------------------------

    @staticmethod
    def _result(request_id: Any, result: Any) -> dict[str, Any]:
        return {"jsonrpc": "2.0", "id": request_id, "result": result}

    @staticmethod
    def _error(request_id: Any, code: int, message: str, data: Any = None) -> dict[str, Any]:
        error: dict[str, Any] = {"code": code, "message": message}
        if data is not None:
            error["data"] = data
        return {"jsonrpc": "2.0", "id": request_id, "error": error}

    @staticmethod
    def _tool_result(payload: Any, is_error: bool = False) -> dict[str, Any]:
        if isinstance(payload, str):
            text = payload
        else:
            text = json.dumps(payload, indent=2, ensure_ascii=False, default=str)
        result: dict[str, Any] = {"content": [{"type": "text", "text": text}]}
        if is_error:
            result["isError"] = True
        elif isinstance(payload, dict):
            # Clients that understand structured output get the object as-is.
            result["structuredContent"] = payload
        return result

    # -- dispatch -----------------------------------------------------------

    def handle(self, message: Any) -> dict[str, Any] | None:
        """Handle one decoded JSON-RPC message. ``None`` means 'send nothing'."""
        if isinstance(message, list):
            # JSON-RPC batches are legal; answer each member that is a request.
            responses = [r for r in (self.handle(m) for m in message) if r is not None]
            return responses or None  # type: ignore[return-value]
        if not isinstance(message, dict):
            return self._error(None, INVALID_REQUEST, "A JSON-RPC message must be an object.")

        method = message.get("method")
        request_id = message.get("id")
        params = message.get("params") or {}
        if not isinstance(params, dict):
            return self._error(request_id, INVALID_PARAMS, "`params` must be an object.")
        if not isinstance(method, str):
            return self._error(request_id, INVALID_REQUEST, "`method` is required.")

        is_notification = "id" not in message

        try:
            if method == "initialize":
                result = self.on_initialize(params)
            elif method in {"notifications/initialized", "initialized"}:
                self.initialized = True
                return None
            elif method.startswith("notifications/"):
                return None
            elif method == "ping":
                result = {}
            elif method == "tools/list":
                result = {"tools": _catalogue(self.portfolio_on())}
            elif method == "tools/call":
                result = self.on_tools_call(params)
            elif method in {"resources/list", "prompts/list"}:
                # Declared unsupported in capabilities, but some clients probe
                # anyway; an empty list is friendlier than a protocol error.
                result = {"resources": []} if method.startswith("resources") else {"prompts": []}
            elif method == "shutdown":
                result = {}
            else:
                if is_notification:
                    return None
                return self._error(request_id, METHOD_NOT_FOUND, f"Unknown method: {method}")
        except ToolError as exc:
            if is_notification:
                return None
            return self._error(request_id, INVALID_PARAMS, exc.message, exc.details or None)
        except Exception as exc:  # pragma: no cover - last-resort guard
            if is_notification:
                return None
            return self._error(request_id, INTERNAL_ERROR, f"{type(exc).__name__}: {exc}")

        if is_notification:
            return None
        return self._result(request_id, result)

    def on_initialize(self, params: dict[str, Any]) -> dict[str, Any]:
        """Answer the handshake, echoing a protocol version we can speak."""
        requested = params.get("protocolVersion")
        if requested in SUPPORTED_PROTOCOL_VERSIONS:
            version = requested
        elif isinstance(requested, str) and requested > SUPPORTED_PROTOCOL_VERSIONS[0]:
            # Never claim a version newer than the ones this server implements.
            version = SUPPORTED_PROTOCOL_VERSIONS[0]
        else:
            version = PROTOCOL_VERSION
        return {
            "protocolVersion": version,
            "capabilities": {"tools": {"listChanged": False}},
            "serverInfo": {"name": SERVER_NAME, "version": SERVER_VERSION},
            "instructions": INSTRUCTIONS,
        }

    def portfolio_on(self) -> bool:
        """Whether this workspace has the portfolio on; when in doubt, no."""
        try:
            return bool(self.client.get("/flags/effective").get(PORTFOLIO_FLAG))
        except Exception:
            # No server, no login, an older API: the catalogue is the usual one.
            return False

    def on_tools_call(self, params: dict[str, Any]) -> dict[str, Any]:
        """Run one tool, mapping API failures onto ``isError`` tool results."""
        name = params.get("name")
        arguments = params.get("arguments") or {}
        handler = (HANDLERS.get(name) or PORTFOLIO_HANDLERS.get(name)) if name else None
        if name in PORTFOLIO_HANDLERS and not self.portfolio_on():
            handler = None
        if not isinstance(name, str) or handler is None:
            known = ", ".join(sorted(HANDLERS))
            return self._tool_result(
                f"Unknown tool `{name}`. Available tools: {known}.", is_error=True
            )
        if not isinstance(arguments, dict):
            return self._tool_result("`arguments` must be an object.", is_error=True)

        try:
            payload = handler(self.client, arguments)
        except ToolError as exc:
            if self.verbose:
                _log(f"[nagare-mcp] {name} failed: {exc.message}")
            return self._tool_result(exc.message, is_error=True)
        except Exception as exc:  # pragma: no cover - defensive
            if self.verbose:
                _log(f"[nagare-mcp] {name} crashed: {type(exc).__name__}: {exc}")
            return self._tool_result(
                f"The tool `{name}` failed unexpectedly: {type(exc).__name__}: {exc}",
                is_error=True,
            )
        return self._tool_result(payload)

    # -- stdio loop ---------------------------------------------------------

    def serve_stdio(self) -> int:
        """Read newline-delimited JSON-RPC from stdin until EOF."""
        _log(
            f"[nagare-mcp] serving {self.client.base_url} over stdio (protocol {PROTOCOL_VERSION})"
        )
        for line in sys.stdin:
            line = line.strip()
            if not line:
                continue
            if self.verbose:
                _log(f"[nagare-mcp] --> {line}")
            try:
                message = json.loads(line)
            except ValueError:
                self._write(self._error(None, PARSE_ERROR, "Invalid JSON."))
                continue
            response = self.handle(message)
            if response is not None:
                self._write(response)
        return 0

    def _write(self, payload: Any) -> None:
        text = json.dumps(payload, ensure_ascii=False, default=str)
        if self.verbose:
            _log(f"[nagare-mcp] <-- {text[:400]}")
        sys.stdout.write(text + "\n")
        sys.stdout.flush()


# ---------------------------------------------------------------------------
# self-test
# ---------------------------------------------------------------------------


def selftest(server: MCPServer) -> int:
    """Drive a scripted session through the real dispatcher against a live app.

    Returns 0 when every step passes. Everything goes through
    :meth:`MCPServer.handle`, so this exercises the same code path a client does.
    """
    failures: list[str] = []
    step = 0

    def rpc(method: str, params: dict[str, Any] | None = None, notify: bool = False) -> Any:
        nonlocal step
        step += 1
        message: dict[str, Any] = {"jsonrpc": "2.0", "method": method}
        if params is not None:
            message["params"] = params
        if not notify:
            message["id"] = step
        response = server.handle(message)
        label = method if method != "tools/call" else f"tools/call {params.get('name')}"  # type: ignore[union-attr]
        if notify:
            print(f"  {step:>2}. {label:<34} -> (notification, no response)")
            return None
        if response is None:
            failures.append(f"{label}: no response")
            print(f"  {step:>2}. {label:<34} -> FAIL (no response)")
            return None
        if "error" in response:
            failures.append(f"{label}: {response['error'].get('message')}")
            print(f"  {step:>2}. {label:<34} -> FAIL {response['error'].get('message')}")
            return None
        return response.get("result")

    print(f"Nagare MCP self-test against {server.client.base_url}")
    print("-" * 72)

    init = rpc(
        "initialize",
        {
            "protocolVersion": PROTOCOL_VERSION,
            "capabilities": {},
            "clientInfo": {"name": "nagare-selftest", "version": SERVER_VERSION},
        },
    )
    if init:
        info = init.get("serverInfo", {})
        print(
            f"      protocol={init.get('protocolVersion')} "
            f"server={info.get('name')} {info.get('version')} "
            f"tools={'tools' in init.get('capabilities', {})}"
        )
    rpc("notifications/initialized", {}, notify=True)

    listing = rpc("tools/list")
    if listing:
        names = [t["name"] for t in listing.get("tools", [])]
        print(f"      {len(names)} tools: {', '.join(names)}")
        missing = set(HANDLERS) - set(names)
        if missing:
            failures.append(f"tools/list omitted {sorted(missing)}")

    def call(name: str, arguments: dict[str, Any], expect_error: bool = False) -> Any:
        result = rpc("tools/call", {"name": name, "arguments": arguments})
        if result is None:
            return None
        is_error = bool(result.get("isError"))
        text = ""
        content = result.get("content") or []
        if content and isinstance(content[0], dict):
            text = str(content[0].get("text", ""))
        if is_error != expect_error:
            verdict = "FAIL"
            failures.append(f"{name}: {'unexpected error' if is_error else 'expected an error'}")
        else:
            verdict = "ok"
        preview = " ".join(text.split())[:150]
        print(f"      {verdict}: {preview}{'…' if len(text) > 150 else ''}")
        if is_error:
            return None
        try:
            return json.loads(text)
        except ValueError:
            return text

    boards = call("list_boards", {"kind": "operational"})
    board_id = None
    if isinstance(boards, dict) and boards.get("boards"):
        board_id = boards["boards"][0].get("id")

    if board_id:
        board = call("get_board", {"board_id": board_id})
        column_id = None
        if isinstance(board, dict) and board.get("columns"):
            column_id = board["columns"][0].get("id")
        call("list_cards", {"board_id": board_id, "limit": 3})
        if column_id:
            call("list_cards", {"column_id": column_id, "limit": 2})
        call("get_metrics_summary", {"board_id": board_id})
        call("get_kmm_status", {"board_id": board_id})
        call("get_flow_metric", {"board_id": board_id, "metric": "throughput", "max_points": 5})
        call("run_forecast", {"board_id": board_id, "kind": "monte_carlo_when", "items": 10})
    else:
        failures.append("list_boards returned no operational board to test against")

    call("list_projects", {})
    # NGK-125: a few of the reads added in RM-07 (no writes in the self-test)
    call("whoami", {})
    call("list_card_types", {})
    cards = call("list_cards", {"limit": 1})
    if isinstance(cards, dict) and cards.get("cards"):
        call("get_card", {"card_id": cards["cards"][0]["id"]})

    # Contract checks that must fail: an unknown tool and a missing argument.
    call("no_such_tool", {}, expect_error=True)
    call("get_card", {"card_id": "00000000-0000-0000-0000-000000000000"}, expect_error=True)

    print("-" * 72)
    if failures:
        print(f"FAILED — {len(failures)} problem(s):")
        for failure in failures:
            print(f"  · {failure}")
        return 1
    print("PASSED — initialize, tools/list and every tools/call round trip succeeded.")
    return 0


# ---------------------------------------------------------------------------
# entry point
# ---------------------------------------------------------------------------


def build_client(args: argparse.Namespace) -> NagareClient:
    base = args.url or os.environ.get("NAGARE_URL") or DEFAULT_URL
    timeout_raw = args.timeout or os.environ.get("NAGARE_TIMEOUT") or "30"
    try:
        timeout = float(timeout_raw)
    except (TypeError, ValueError):
        timeout = 30.0
    return NagareClient(
        base_url=base,
        token=args.token or os.environ.get("NAGARE_TOKEN"),
        email=args.email or os.environ.get("NAGARE_EMAIL"),
        password=args.password or os.environ.get("NAGARE_PASSWORD"),
        timeout=timeout,
    )


def main(argv: list[str] | None = None) -> int:
    for stream in (sys.stdin, sys.stdout, sys.stderr):
        try:
            stream.reconfigure(encoding="utf-8", errors="replace")  # type: ignore[union-attr]
        except (AttributeError, OSError, ValueError):  # pragma: no cover - exotic shells
            pass

    parser = argparse.ArgumentParser(
        prog="nagare_mcp.py",
        description="Model Context Protocol server for Nagare Kanban (stdio, JSON-RPC 2.0).",
    )
    parser.add_argument("--url", default=None, help="Nagare base URL (env NAGARE_URL)")
    parser.add_argument("--token", default=None, help="bearer token (env NAGARE_TOKEN)")
    parser.add_argument("--email", default=None, help="login email (env NAGARE_EMAIL)")
    parser.add_argument("--password", default=None, help="login password (env NAGARE_PASSWORD)")
    parser.add_argument(
        "--timeout", default=None, help="request timeout in seconds (env NAGARE_TIMEOUT)"
    )
    parser.add_argument("--verbose", action="store_true", help="log every frame to stderr")
    parser.add_argument(
        "--selftest",
        action="store_true",
        help="run a scripted initialize/tools-list/tools-call session against a live server",
    )
    parser.add_argument(
        "--print-tools",
        action="store_true",
        help="print the tool catalogue as JSON and exit (no server needed)",
    )
    args = parser.parse_args(argv)

    if args.print_tools:
        print(json.dumps({"tools": TOOLS}, indent=2))
        return 0

    server = MCPServer(build_client(args), verbose=args.verbose)

    if args.selftest:
        try:
            return selftest(server)
        except ToolError as exc:
            print(f"Self-test could not start: {exc.message}")
            return 1

    try:
        return server.serve_stdio()
    except KeyboardInterrupt:  # pragma: no cover - interactive stop
        return 0
    except BrokenPipeError:  # pragma: no cover - client went away
        return 0


if __name__ == "__main__":
    raise SystemExit(main())
