# Nagare Kanban — REST API Reference

> **Documentation status:** checked against the code on 25/11/2026 (commit `26b2e6c`):
> every route of `app.openapi()`, every router, the error codes raised in `backend/app`
> and the capability and flag catalogues in `config.py`.

This describes the API **as implemented**: it was written from the OpenAPI document the
app generates (`app.openapi()`) and checked against every router in
`backend/app/routers/` plus `deps.py`, `tenancy.py`, `settings.py`, `pampufa.py`,
`integration.py`, `reports/` and `errors.py`. The live server (`python run.py`,
`nagare.master@grupo-sr.com.br` / `teste12345`) was used to capture the examples.

- **Base path.** Every endpoint below is mounted under `/api/v1` (e.g.
  `POST /api/v1/auth/login`). Standalone: `http://127.0.0.1:8770/api/v1` (also
  `http://127.0.0.1:8770/nagare/kanban/api/v1`, where the standalone screens call it). Inside the
  Pampufa the screens reach the same API through the platform's gateway at
  `/nagare/kanban/api/v1`.
- **Discovery.** Swagger UI at `/docs`, ReDoc at `/redoc`, the raw OpenAPI document at
  `/openapi.json` (none of these under `/api/v1`). The OpenAPI document is the ground
  truth for the route table: `curl -s :8770/openapi.json | jq '.paths | keys'`.
- **Size.** 114 operations: 1 meta route (`GET /health`) and the fourteen routers of
  `ROUTER_MODULES` — `auth` (5), `users` (6), `flags` (9), `boards` (18), `projects` (7),
  `cards` (16), `card_types` (5), `movements` (4), `metrics` (12), `simulator` (8),
  `integration` (13), `horas` (4, tag `hours`), `notifications` (3), `reports` (3). Every
  one is listed below. Outside the OpenAPI document there is also the Prometheus
  `GET /metrics` (not under `/api/v1`, §17). `GET /versao`, the platform's common version
  contract, sits at the root too (§18).
- **Two modes, one API.** Most routes work in both modes. **Standalone only** (a Pampufa
  token answers `403 standalone_only`): users (§5), flags, plans and workspace (§6), the
  simulator (§12), Reports (§15), the bell (§16) and the status page (§18).
- **Lists** answer `{"items": [...], "total": n}` uniformly; ids are UUID v7 as dashed
  text, instants ISO-8601 `Z` strings.

The binding v1 contract in `docs/SPEC.md` predates the platform integration; where the
code goes beyond it (products, Pampufa roles, the flow lock, the integration API), this
document follows the code. The decisions behind that work are in the Obsidian vault,
`grupo-sr/plataforma/decisoes/integracao-nagare.md` (NG1–NG17).

---

## Table of contents

1. [Authentication, products and roles](#1-authentication-products-and-roles)
2. [Error handling](#2-error-handling)
3. [RBAC & feature flags, mechanically](#3-rbac--feature-flags-mechanically)
4. [Auth & identity (and the person's language)](#4-auth--identity-and-the-persons-language)
5. [Users (ADMIN)](#5-users-admin)
6. [Flags, plans & workspace (ADMIN)](#6-flags-plans--workspace-admin)
7. [Boards, columns, groups, WIP (BOARDS)](#7-boards-columns-groups-wip-boards)
8. [Projects & demands (BOARDS)](#8-projects--demands-boards)
9. [Cards, tasks, blockers, comments (CARDS)](#9-cards-tasks-blockers-comments-cards)
10. [Movement & history (CARDS)](#10-movement--history-cards)
11. [Metrics & KMM (METRICS)](#11-metrics--kmm-metrics)
12. [Simulator (SIM)](#12-simulator-sim)
13. [Integrating with Nagare (MCP)](#13-integrating-with-nagare-mcp)
14. [Integration with the Pampufa platform](#14-integration-with-the-pampufa-platform)
15. [Reports (standalone)](#15-reports-standalone)
16. [Notifications: the standalone bell](#16-notifications-the-standalone-bell)
17. [DevOps integration (F1)](#17-devops-integration-f1-ngk-133-06122026)
18. [Status page and version (NGK-146)](#18-status-page-and-version-ngk-146-13122026)
19. [AI with the customer's own key (NGK-189)](#19-ai-with-the-customers-own-key-ngk-189-18122026-decisoes-nagare-25)
20. [Cost of delay (CD3) and discard with a reason (NGK-150)](#20-cost-of-delay-cd3-and-discard-with-a-reason-ngk-150-18122026-decisoes-nagare-26)
21. [Explicit column policies (NGK-159)](#21-explicit-column-policies-ngk-159-18122026-decisoes-nagare-27)
22. [Project forecast health](#22-project-forecast-health-ngk-151-19122026-decisoes-nagare-28)
23. [Projects on hold (NGK-245)](#23-projects-on-hold-ngk-245-28122026-decisoes-nagare-37)
24. [Project portfolio](#24-project-portfolio-ngk-149-28122026-decisoes-nagare-38)
25. [Appendix: implementation notes](#25-appendix-implementation-notes)

---

## 1. Authentication, products and roles

Every request except `POST /auth/login` and `GET /health` carries
`Authorization: Bearer <token>`. `deps.get_current_user` accepts **two kinds of token**
(NG5) and tells them apart by the JWT header: `alg: EdDSA` is a Pampufa token, anything
else is treated as a local one.

### 1.1 Local login (standalone Nagare)

A hand-rolled **HS256 JWT** (`backend/app/security.py`, stdlib only), minted by
`POST /auth/login`:

```
POST /api/v1/auth/login
{"email": "nagare.master@grupo-sr.com.br", "password": "teste12345"}
```

```json
200
{
  "access_token": "eyJhbGciOiJIUzI1NiIsInR5cCI6IkpXVCJ9....",
  "token_type": "bearer",
  "expires_in": 43200,
  "user": {
    "id": "59888dd1-780e-44d1-958c-12e1de458f5a",
    "email": "nagare.master@grupo-sr.com.br", "name": "Yuki Tanaka", "role": "master",
    "is_active": true, "created_at": "2025-07-12T08:00:00Z",
    "last_login_at": "2026-08-16T13:04:46Z"
  }
}
```

- **Claims**: `sub` (user id), `role` (a hint only — the role is re-read from `users` on
  every request, so a role change or deactivation lands immediately), `iat`, `exp`,
  `iss: "nagare-kanban"`, `jti`.
- **Lifetime**: `NAGARE_TOKEN_TTL` seconds, default `43200` (12h). No refresh token:
  `POST /auth/refresh` re-mints from the *current* database row.
- **Signature**: only `HS256` is accepted (no `alg: none`), compared with
  `hmac.compare_digest`. `NAGARE_JWT_SECRET` must be set outside development; it falls
  back to the published `nagare-dev-secret-do-not-use-in-production`.
- **Passwords**: PBKDF2-HMAC-SHA256, 260,000 iterations, per-user salt, stored as
  `pbkdf2$<iterations>$<salt_b64>$<hash_b64>`; a weaker stored hash is re-hashed on the
  next successful login.
- **`system` cannot sign in interactively.** `POST /auth/login` answers
  `403 interactive_login_denied` *after* verifying the password, so the check cannot be
  used to enumerate accounts. Account-state failures (`account_disabled`) are likewise
  reported only after the password matched.
- **Brute-force throttle** (in memory, per email **and client address**, so someone
  typing the master's e-mail elsewhere cannot lock the master out of their own machine;
  behind a proxy that hides the client it degrades to per email): 5 failures inside 15
  minutes lock that pair for 30s, doubling per further failure up to 15 minutes →
  `429 too_many_login_attempts` with `details.retry_after_seconds`. Unknown emails, and
  accounts that sign in only through the Pampufa (no password hash), pay for one real
  PBKDF2 comparison and answer the same `401 invalid_credentials`, so timing does not
  leak which addresses exist.

### 1.2 Pampufa login (the Tarefas module of each product)

Inside the platform the screens send the person's **Pampufa access token** unchanged
(EdDSA, Ed25519). `backend/app/pampufa.py` validates it offline with the `pampufa-sdk`
validator against the platform's JWKS:

| Check | Value |
|---|---|
| JWKS | `NAGARE_PAMPUFA_JWKS_URL`, default `${NAGARE_PAMPUFA_URL}/.well-known/jwks.json` |
| Issuer | `NAGARE_PAMPUFA_EMISSOR` (default `pampufa`) |
| Audience | `nagare` (fixed) |

- With `NAGARE_PAMPUFA_URL` empty the Nagare runs standalone and refuses Pampufa tokens
  with `401 pampufa_not_configured`.
- An expired Pampufa token answers `401` with `error.code = "token_expired"` and
  `codigo = "auth.token_expirado"` — the platform's client renews the session on that
  code. Any other validation failure is `401 invalid_token`.
- **First sight of a person.** The token carries roles but no name or e-mail, so the
  Nagare calls the Pampufa's `GET /api/v1/auth/eu` with the same token and creates — or
  links by e-mail — the local user (no password: it signs in only through the Pampufa).
  Failures: `401 pampufa_profile_unavailable`, `401 pampufa_link_conflict` (the e-mail is
  linked to another Pampufa account). Service identities (`servico:<name>`) map to one
  `system` user each, without a profile call.

### 1.3 The product: `X-Produto`

The Nagare serves several products at once (NG4): `nagare` for the standalone use and
one product per Pampufa product (`pampufa`, `sr-adv`, `sr-gj`, `batoom`). The product of
a request travels in the **`X-Produto`** header (validated against
`^[a-z0-9][a-z0-9-]{1,39}$`, else `400 invalid_product`) and scopes every query that
follows (`backend/app/tenancy.py`):

| Way in | No header | Header present |
|---|---|---|
| Local token | product `nagare` | `master` works as `master`; `administrator` and `viewer` read the product as `viewer`; `editor` and `simulator` → `403 product_forbidden` (`tenancy.LOCAL_ROLES_IN_PRODUCTS`) |
| Pampufa token | `400 product_required` | the role comes from the token's roles **in that product** |

`GET /integration/products` (§14.2) lists the products the caller can open and the role
held in each — the product picker of the standalone screens.

**Pampufa roles → Nagare role in the product** (NG6, strongest first):

| Pampufa role (in `papeis[<product>]`) | Nagare role |
|---|---|
| `system` (the platform's service token, e.g. `servico:pampufa`) | `system` |
| `nagare.admin` | `administrator` |
| `nagare.editor` | `editor` |
| `nagare.leitor` | `viewer` |
| `pampufa.gestor` (in `papeis["pampufa"]`) | `viewer` in every product (the consolidated view) |
| none of these | `403 product_forbidden` |

`master` exists only through the local login. Boards, projects and cards carry a
`product_id`; human keys (board slug, project key, card key) are unique per product, and
a board, project or card of another product simply does not exist for the request
(`404`).

### 1.4 Lists and pagination (NGK-124, 30/11/2026)

Every list answers `{items: [...], total, has_more}` (some add their own keys, such as
`unread` or `total_minutes`). `total` is the size of the whole filtered list, never of the
page; `has_more` says whether a page after this one exists (`offset + len(items) < total`).

`limit` and `offset` are **optional**. Without `limit`, a list that had no limit before
still answers everything, so older clients (the screens, the MCP, the SR Adv and Financeiro
bridges, Sarah's kit) keep working unchanged. Lists that already had a default page keep it:
`GET /cards` (200, ≤ 1000), `GET /users` (200, ≤ 500), `GET /reports/issued` (50, ≤ 200),
`GET /forecasts/records` (50, ≤ 200, `offset` new) and `GET /notifications` (30, ≤ 100,
`offset` and `total` new). Optional page, everything by default:

| List | Max `limit` | Order (always ending in the id) |
|---|---|---|
| `GET /boards`, `GET /projects` | 1000 | kind, newest first / project key |
| `GET /cards/{id}/comments` | 1000 | oldest first |
| `GET /cards/{id}/movements`, `GET /cards/{id}/events` | 1000 | oldest first |
| `GET /cards/{id}/time` | 1000 | newest day first; `total_minutes` is always the whole card's sum |
| `GET /integration/time` | 5000 | oldest day first; `total_minutes` is always the period's sum |
| `GET /simulator/runs` | 500 | newest first |
| `GET /reports/schedules` | 200 | newest first |

To read a whole list in pages: ask `limit=N&offset=0`, then add `N` to `offset` while
`has_more` is true. Every paginated order ends in the row id, so the pages never repeat or
skip a row when two rows share a timestamp. The board (`GET /boards/{id}/view`), the card
detail (`GET /cards/{id}`) and the history (`GET /cards/{id}/history`) are single objects and
are not paginated (decision of 30/11/2026: the screens and the totals need them whole).

---

## 2. Error handling

Every failure — raised by a router, by FastAPI's validator, or by an unhandled
exception — is rendered by `backend/app/errors.py` in one body that is both the Nagare's
own envelope and readable as **problem+json** by the platform's client (`@pampufa/ui`):

```json
409
{
  "title": "The column WIP limit on “Build” is full: 8 of 8 — finish something before starting something.",
  "status": 409,
  "codigo": "wip_limit_exceeded",
  "error": {
    "code": "wip_limit_exceeded",
    "message": "The column WIP limit on “Build” is full: 8 of 8 — finish something before starting something.",
    "details": {"policy": "column", "name": "Build", "current": 8, "max": 8, "projected": 9,
                "column_id": "b9ee78d3-...", "service_class": "standard"}
  }
}
```

- `error.code` is the stable machine string the React screens, the MCP server and the
  tests switch on; `error.details` carries the structured context.
- `title`, `status` and `codigo` are the problem+json side. `codigo` equals `error.code`,
  except `token_expired`, which becomes `auth.token_expirado` (the platform's vocabulary).
- Messages are English; the screens translate **by code**. Error texts are never
  localised by the API (see §4.1).
- A `401` also carries `WWW-Authenticate: Bearer`.

### 2.1 Error codes raised

Found by searching every `code=` / `Conflict(...)` / `ApiError(...)` in `backend/app`.

| HTTP | Code | Where | Meaning |
|---|---|---|---|
| 400 | `invalid_product` / `product_required` | `tenancy.py`, `deps.py` | Bad `X-Produto` value; Pampufa token without `X-Produto` |
| 400 | `board_has_no_columns` | `cards.py`, `simulator.py` | Board with no column (simulator: fewer than two) |
| 400 | `board_id_required` | `projects.py` | Product has more than one operational board; name one |
| 400 | `column_board_mismatch` / `card_column_mismatch` | `boards.py`, `cards.py`, `movements.py` | A column of another board |
| 400 | `column_not_on_board` / `duplicate_column_in_order` / `incomplete_column_order` | `boards.py` | Reorder or group span names a foreign column, repeats one, or leaves one out |
| 400 | `invalid_position` | `boards.py` | Column position out of range |
| 400 | `field_not_editable` | `cards.py` | `PATCH /cards/{id}` touched a non-editable field (e.g. `column_id`) |
| 400 | `group_not_on_board` | `boards.py` | Group of another board |
| 400 | `invalid_filter` | `cards.py` | Unknown enum value in a filter |
| 400 | `invalid_wip_range` | `boards.py` | `wip_min > wip_max` |
| 400 | `no_envelope_column` / `sealed_requires_envelope_column` | `cards.py` | Sealed card without an envelope column |
| 400 | `owner_not_found` | `projects.py` | `owner_id` does not exist |
| 400 | `unknown_flag` / `plan_inactive` | `flags.py` | Plan names an unknown flag; activating a retired plan |
| 400 | `unknown_role` | `users.py` | `?role=` is not one of the six roles |
| 400 | `invalid_service_class` | `integration.py` | `classe_servico` of a providência is not a class of service |
| 400 | `refresh_through_pampufa` | `auth.py` | `POST /auth/refresh` with a Pampufa token: the Pampufa renews it |
| 400 | `not_a_simulator_board` | `simulator.py` | Write to a non-simulator board through `/simulator/*` |
| 400 | `invalid_simulation_params` / `simulation_failed` / `compare_failed` | `simulator.py` | Missing/invalid run parameter; engine refused the input; comparison impossible |
| 400 | `simulation_params_out_of_range` | `simulator.py` | A size parameter outside its range (`trials` 1–100,000, `backlog_size` 1–10,000, `days` 1–3,650, `weeks` 1–104, `sample_weeks` 1–520, …; `details.param`, `min`, `max`) |
| 400 | `forecast_failed` | `metrics.py` | The board's history cannot feed `GET /boards/{id}/metrics/forecast` |
| 400 | `invalid_card_type` / `card_type_name_required` / `card_type_order_mismatch` | `card_types.py` | Card type not active in the product; empty name; reorder without every key once (§9.1) |
| 400 | `case_link_unavailable` | `cases.py` | A card linked to an SR Adv case in the standalone Nagare (§9.2) |
| 400 | `report_unknown` / `report_bad_period` / `report_bad_date` / `report_board_required` / `report_project_required` | `reports.py`, `reports/modelos.py` | Reports: unknown template, bad period or date, missing scope (§15) |
| 401 | `missing_token` | `deps.py` | No `Authorization: Bearer` |
| 401 | `invalid_token` / `token_expired` | `security.py`, `deps.py` | Untrustworthy or expired token (local or Pampufa) |
| 401 | `unknown_subject` | `deps.py`, `auth.py` | Token's `sub` no longer exists |
| 401 | `invalid_credentials` | `auth.py` | Wrong email or password (same body for both) |
| 401 | `pampufa_not_configured` / `pampufa_profile_unavailable` / `pampufa_link_conflict` | `deps.py`, `pampufa.py` | See §1.2 |
| 401 / 403 | `metrics_token` / `metrics_local_only` | `observability.py` | Prometheus `GET /metrics`: wrong `NAGARE_METRICS_TOKEN`; no token configured and the caller is not the loopback (§17) |
| 403 | `account_disabled` | `auth.py`, `deps.py` | Deactivated account |
| 403 | `interactive_login_denied` | `auth.py` | `system` tried to sign in |
| 403 | `product_forbidden` | `tenancy.py`, `deps.py` | No Nagare role in that product, or a local `editor`/`simulator` with `X-Produto` (§1.3) |
| 403 | `insufficient_role` | `deps.py`, `boards.py`, `projects.py` | Role not allowed for this action |
| 403 | `board_write_forbidden` | `deps.py` | Role cannot write this board's content |
| 403 | `feature_disabled` / `plan_upgrade_required` | `deps.require_flag` | Flag off; active plan below the flag's `min_plan` |
| 403 | `master_account_protected` / `master_role_forbidden` | `users.py` | Non-master touching a master / granting master |
| 403 | `plan_change_forbidden` | `flags.py` | Non-master switching the active plan |
| 403 | `comment_not_yours` | `cards.py` | Editing someone else's comment (non-admin) |
| 403 | `not_yours` | `horas.py` | Removing someone else's hour entry (non-admin, §9.3) |
| 403 | `system_has_no_preferences` | `auth.py` | `PATCH /auth/me` by a service identity |
| 403 | `standalone_only` | `deps.require_standalone` | Users, flags, plans, workspace, simulator, Reports or the bell called with a Pampufa token (§5, §6, §12, §15, §16) |
| 404 | `board_not_found`, `column_not_found`, `group_not_found`, `card_not_found`, `project_not_found`, `user_not_found`, `task_not_found`, `comment_not_found`, `flag_not_found`, `plan_not_found`, `run_not_found`, `providencia_not_found`, `card_type_not_found`, `time_not_found`, `notification_not_found` | throughout | Lookups; boards, cards and projects also accept their human key (slug, `NGR-104`, `NGR`) |
| 404 | `not_found` | `main.py` catch-all | No API route for that method and path |
| 405 | `method_not_allowed` | Starlette | Wrong verb on a real path |
| 409 | `backward_move_blocked` | `movements.py` | Move against the flow without an allowed `force`, on a board without `allow_rework` (`details.allow_rework`) |
| 409 | `wip_limit_exceeded` | `cards.assert_wip_room` (moves, new cards, demands, opened envelopes, unarchiving) | Only under the product's `wip_policy: block` (DV5): column/group/flow maximum would break (`details.policy`). Under the default `signal` the write passes and is signalled (§10) |
| 400 | `rework_reason_required` | `movements.py` | A move back on a board with `allow_rework` without a valid `rework_category` or with an empty `rework_reason` (`details.categories`) |
| 400 | `nothing_to_correct` / `movement_not_on_card` / `movement_repeated` / `creation_movement_follows_created_at` | `timeline.py` | `PATCH /cards/{id}/timeline` with nothing new, a movement of another card or twice, or the creation movement (it follows `created_at`) (§10.1) |
| 400 | `timeline_out_of_order` / `timeline_in_future` / `invalid_instant` | `timeline.py` | The corrected dates are out of order (`details.previous`, `details.this`), after now, or not ISO 8601 (§10.1) |
| 403 | `timeline_forbidden` | `timeline.py` | Correcting a card's dates is for master and administrator (§10.1) |
| 400 | `board_required` / `too_many_boards` / `invalid_period` / `invalid_change_date` | `impact.py` | The impact report or a case without boards, with more than 20, a period that does not run forward or a change date outside it (§11.3, §11.4) |
| 404 | `case_not_found` | `impact.py`, `public.py` | A case of another product or unknown; on the public page also a draft, a withdrawn case or a product with `impact_cases` off (§11.4) |
| 409 | `ai_not_configured` / `ai_function_off` / `ai_key_unreadable` | `ai/service.py` | No provider key, the function switched off, or the key unreadable after a secret rotation (§19) |
| 429 | `ai_daily_limit` / `ai_monthly_cap` | `ai/service.py` | The person's requests of the day, or the month's cap in dollars or tokens (§19) |
| 422/502 | `ai_refused` / `ai_truncated` / `ai_bad_output` / `ai_auth` / `ai_rate_limit` / `ai_model_not_found` / `ai_bad_request` / `ai_unavailable` | `ai/service.py` | The provider declined, cut the answer, answered outside the schema, refused the key, limited the rate, did not know the model, refused the request or could not be reached (§19) |
| 409 | `case_numbers_frozen` / `case_slug_taken` / `case_already_published` / `case_not_published` / `case_published` | `impact.py` | The numbers of a published case never change; the address is taken; publish twice; withdraw what is not published; delete a published case (§11.4) |
| 400 | `rework_not_backward` | `movements.py` | `rework_category`/`rework_reason` on a forward move |
| 409 | `rework_after_delivery` | `movements.py` | A delivered card (or one in the delivery column) sent back as rework |
| 409 | `rework_not_allowed` | `movements.py` | `rework_category`/`rework_reason` on a board without `allow_rework` |
| 409 | `envelope_sealed` / `envelope_already_opened` / `envelope_column_missing` | `movements.py`, `projects.py` | Envelope state conflicts |
| 409 | `project_on_hold` | `on_hold.py` | The card's project is on hold: it does not move, leave the project or be created past the board's entrance (§23) |
| 409 | `card_archived` / `card_moved_elsewhere` / `same_column_move` / `reorder_neighbor_elsewhere` | `movements.py`, `boards.py`, `horas.py` | Move and reorder preconditions; hours on an archived card |
| 409 | `card_type_name_taken` / `card_type_last_active` / `card_type_in_use` | `card_types.py` | Card type guardrails (§9.1) |
| 409 | `board_linked_to_product` / `board_has_link_history` | `boards.py` | Archiving the board that receives a product's providências (link another flow first, §14.4); hard-deleting a board that ever received them (archive it instead) |
| 409 | `project_managed_elsewhere` | `projects.py` | `PATCH /projects/{id}` touching name, status, dates or `archived` of a project kept by another service (§14.2, GJ-1); `details.url` opens it there |
| 409 | `card_already_blocked` / `card_not_blocked` | `cards.py` | Blocker state |
| 409 | `flow_locked` | `boards.py` | Structural change on a product board that holds work (§7.1) |
| 409 | `board_read_only` | `deps.py` | Board swapped out of its product (§14.4): history only |
| 409 | `column_not_empty` | `boards.py` | Deleting a column that holds cards (`details.drain_endpoint`) |
| 409 | `envelope_column_exists` / `envelope_must_be_upstream` / `envelope_must_be_first` | `boards.py` | Envelope-column invariants |
| 409 | `done_must_be_downstream` / `segment_order_violation` / `group_not_contiguous` / `invalid_structure` | `boards.py` | Ordering invariants; a change that would remove the delivery point |
| 409 | `commitment_point_is_derived` / `delivery_point_is_derived` | `boards.py` | Derived flags set directly |
| 409 | `no_open_column` / `no_operational_board` / `board_has_no_columns` | `projects.py`, `integration.py` | Structural precondition missing |
| 409 | `board_not_linkable` / `already_linked` | `integration.py` | Flow swap preconditions (§14.4) |
| 409 | `providencia_in_other_product` | `integration.py` | The `providencia_id` already has a card in another product (§14.2) |
| 409 | `email_taken`, `last_master_protected`, `self_role_change_blocked`, `self_deactivation_blocked` | `users.py` | User guardrails |
| 409 | `project_key_taken` | `projects.py` | Project key in use in this product |
| 409 | `plan_slug_taken` / `active_plan_locked` | `flags.py` | Plan conflicts |
| 422 | `validation_error` | FastAPI validator | `details.fields` = `[{field, message, type}]` |
| 429 | `too_many_login_attempts` | `auth.py` | Login throttle (§1.1) |
| 500 | `internal_error` | unhandled exception | Logged with traceback; the client gets `details.type` only |

### 2.2 Examples, captured live

Shown without the three problem+json fields, which every body carries as in §2.

```json
409 {"error": {"code": "envelope_sealed",
  "message": "NGR-192 is still a sealed envelope — open it before moving it.",
  "details": {"card_id": "576147cc-...", "envelope_state": "sealed"}}}

409 {"error": {"code": "backward_move_blocked",
  "message": "Cards flow forward only: “Analysis Done” sits after “Ideas” in this value stream.",
  "details": {"card_id": "d0d15afb-...", "from_column_id": "883c0c25-...",
              "from_column": "Analysis Done", "to_column_id": "35cf42bd-...",
              "to_column": "Ideas", "from_position": 6, "to_position": 1,
              "force_allowed_for": ["administrator", "master"], "forced": false}}}

409 {"error": {"code": "flow_locked",
  "message": "This board's flow is locked: it already holds work. WIP limits, the SLE and column names and colours can still change; for a different flow, link a new project to the product.",
  "details": {"board_id": "01a14b6d-...", "product_id": "sr-adv", "change": "create_column"}}}

403 {"error": {"code": "product_forbidden",
  "message": "Your local role cannot work in a Pampufa product.",
  "details": {"product": "sr-adv"}}}

403 {"error": {"code": "plan_upgrade_required",
  "message": "“CFD, flow efficiency, aging, SLE” requires the Business plan.",
  "details": {"flag": "metrics_advanced", "min_plan": "business", "plan": "free"}}}

422 {"error": {"code": "validation_error",
  "message": "The request body or query string failed validation.",
  "details": {"fields": [{"field": "password", "message": "Field required", "type": "missing"}]}}}

400 {"error": {"code": "invalid_filter",
  "message": "Unsupported value for “service_class”: bogus.",
  "details": {"filter": "service_class", "invalid": ["bogus"],
              "allowed": ["expedite", "fixed_date", "intangible", "standard"]}}}
```

---

## 3. RBAC & feature flags, mechanically

**Roles.** The capability matrix lives once, in `config.ROLE_CAPABILITIES`, and is
consumed by the API guards, `GET /users/roles` and `GET /auth/me`:

| Capability | Roles |
|---|---|
| `manage_plans_flags` | master |
| `manage_users` | master, administrator |
| `manage_boards` | master, administrator |
| `manage_cards` | master, administrator, editor, system |
| `read_boards_metrics` | every role |
| `simulator_boards` | master, administrator, simulator |
| `api_tokens` | master, administrator, system |
| `read_reports` | every role (whoever reads metrics; decision R21, 24/11/2026) |
| `issue_reports` | master, administrator (issue reports, register forecasts; R21, 25/11/2026) |
| `share_reports` | master, administrator (client links to issued reports; R21, 25/11/2026) |
| `status_page` | master, administrator (the status page, its incidents and maintenance; NGK-146, 13/12/2026) |

Guards come in three shapes:

- `require_roles(...)` and `require_capability(...)` — FastAPI dependencies that answer
  `403 insufficient_role` before the body runs.
- **Board writes** (`require_board_write`, from the board's `kind` and the caller's
  role): `master`/`administrator` any board; `editor`/`system` operational boards only;
  `simulator` simulator boards only; `viewer` never → `403 board_write_forbidden`. A
  board swapped out of its product refuses every write with `409 board_read_only`.
- **Board structure** (`require_structure_write`): `master`/`administrator`, plus
  `simulator` on simulator boards. Column and group routes declare
  `require_roles("master", "administrator", "simulator")` and then check the board;
  `POST /boards`, `PATCH`/`DELETE /boards/{id}` and `/clone` declare the permissive
  `read_boards_metrics` and do the real check in the body — the effect for the caller is
  the same `403`, it just happens after the body was parsed.

Inside a product, the role is the one §1.3 resolved from the Pampufa token, so the same
matrix applies per product.

**Feature flags.** A flag is *effective* when `feature_flags.is_enabled` **and**
`tier(active_plan) ≥ tier(flag.min_plan)`. `require_flag(key)` answers
`403 feature_disabled` (off) or `403 plan_upgrade_required` (plan too low); an unknown
flag key never gates anything. `GET /flags/effective` returns exactly the map
`require_flag` enforces.

**Settings by product (D46, `ng_0005`, `backend/app/settings.py`).** The workspace row is
the default and the standalone Nagare's own configuration. A Pampufa product may keep its
own **active plan**, **time zone** and **flag switches** in `product_settings`; whatever it
leaves empty falls back to the workspace. A flag's `min_plan` is global: per product a flag
is only switched on or off. The effective map, `require_flag`, the time zone of the
metrics and the period of the Reports all read the product of the request. The local
master edits a product's settings through the admin routes of §6 with `X-Produto`.

---

## 4. Auth & identity (and the person's language)

| Method & path | RBAC | Notes |
|---|---|---|
| `POST /auth/login` | public | `{email, password}` → `TokenResponse` (§1.1) |
| `POST /auth/refresh` | local token | Re-mints a **local** token from the database row; refuses `system`; a Pampufa token answers `400 refresh_through_pampufa` (the platform renews its own) |
| `GET /auth/me` | any valid token | Profile, capability matrix, effective flags, locale, preferences, way in, product |
| `PATCH /auth/me` | any valid token except `system` (`403 system_has_no_preferences`) | `{locale?: "pt-BR" \| "en" \| null, preferences?: {board_toolbar?: "bar" \| "panel" \| null, class_mark?: "badge" \| "icon" \| null, saved_card_lists?: [{name, params}] \| null}}` — only the fields sent change; `locale: null` goes back to the default of the way in, a preference set to `null` goes back to its default. Stored on the user, so it follows the person to every device |
| `GET /auth/capabilities` | any valid token | `{capability: bool}` for the caller's role |

`GET /auth/me` (and the `PATCH` answer):

```json
{
  "id": "59888dd1-...", "email": "nagare.master@grupo-sr.com.br", "name": "Yuki Tanaka",
  "role": "master", "is_active": true, "created_at": "...", "last_login_at": "...",
  "role_label": "Master",
  "role_description": "Owns the workspace: billing plan, feature flags, users and every board.",
  "capabilities": {"manage_plans_flags": true, "manage_users": true, "...": true},
  "granted": ["manage_plans_flags", "manage_users", "..."],
  "flags": {"api_access": true, "card_history": true, "...": "(21 keys)"},
  "expires_in": 43200,
  "locale": "pt-BR",
  "locale_chosen": "pt-BR",
  "preferences": {"board_toolbar": "bar", "class_mark": "badge", "saved_card_lists": []},
  "via": "local",
  "product_id": "nagare"
}
```

Through the Pampufa, `role` is the role **in the product** of `X-Produto`, `via` is
`pampufa` and `product_id` that product. `preferences.board_toolbar` is where the board
tools live: `bar` (a collapsible bar above the board, the default) or `panel` (a floating
panel). `preferences.class_mark` (NGK-129) is how a card shows its class of service when the
board has no lanes: `badge` (the name, the default) or `icon` (a symbol with a tooltip);
`standard` cards carry no mark either way. `preferences.saved_card_lists` (NGK-122, decision
R39 of the Reports plan) are the person's saved filters of the free card list (REP-07, §15):
at most **20** `{name, params}`, names unique regardless of case (1–80 characters), `params`
only with the keys of that report's query (`period`, `date`, `from`, `to`, `board_id`,
`project_id`, `column_id`, `client`, `service_class`, `tag`, `date_field`, `fields`); the
`PATCH` sends the whole list and replaces the kept one (`[]` clears it); anything else is
`422 validation_error`.

### 4.1 Language

The texts the API writes for people — metric labels and interpretations, KMM `why`
sentences, Monte Carlo and simulator verdicts, run names — come in **pt-BR or English**
(`backend/app/texts.py`):

- `locale` is the person's own choice (`PATCH /auth/me`, stored in `users.locale`, the
  same on every device); `locale_chosen: null` means "follow the default".
- The default follows the way in: **Portuguese through the Pampufa, English on the local
  login**.
- Machine keys, codes, enum values and error messages are never translated. A saved
  simulator run keeps the language of whoever ran it.

---

## 5. Users (ADMIN)

**Standalone Nagare only:** with a Pampufa token every route here answers
`403 standalone_only` (inside the platform, people and roles are the Pampufa's, and the
users table is not split by product; decision N3-c). Writes need `manage_users`
(`master`, `administrator`); reads are open to every local identity because assignee
pickers resolve names.

| Method & path | Query / body | RBAC | Notes |
|---|---|---|---|
| `GET /users` | `?role=&q=&is_active=&limit=(≤500, default 200)&offset=` | any | Unknown `role` → `400 unknown_role` |
| `GET /users/roles` | — | `manage_users` + flag `rbac_advanced` | Roles with capabilities, `matrix`, `user_counts`, `protected_roles: ["master"]`, `non_interactive_roles: ["system"]` |
| `GET /users/{user_id}` | — | any | |
| `POST /users` | `{email, name, password, role, is_active}` | `manage_users` | Only a master may grant `master` |
| `PATCH /users/{user_id}` | any subset | `manage_users` | Guardrails below |
| `DELETE /users/{user_id}` | — | `manage_users` | Soft delete (`is_active = false`); history keeps its author |

Guardrails on every write: only `master` creates or edits a master; nobody changes their
own role or deactivates themselves; the last active master can never be demoted or
deactivated; e-mail uniqueness is case-insensitive.

Users are global (the `users` table has no `product_id`): people who come in through the
Pampufa are created here on first sight (§1.2), without a password.

---

## 6. Flags, plans & workspace (ADMIN)

**Standalone Nagare only**, like §5: a Pampufa token answers `403 standalone_only`. Inside
the platform the shell reads the effective flags from `GET /auth/me`.

| Method & path | Query / body | RBAC | Notes |
|---|---|---|---|
| `GET /flags` | `?category=` | master | Switchboard grouped by category, with enabled/effective counts and the active plan |
| `GET /flags/effective` | — | any | `{key: bool}` — what `require_flag` enforces |
| `GET /flags/catalogue` | — | any | The static flag table from `config.py` (name, description, `min_plan`, category) |
| `PATCH /flags/{key}` | `{is_enabled?, min_plan?}` | master | `404 flag_not_found`. With `X-Produto` of a Pampufa product, `is_enabled` is that product's own switch (§3); `min_plan` is always global |
| `GET /plans` | — | master | Cheapest tier first |
| `POST /plans` | `{name, slug, price_month, price_year, currency, tier_order, description, flags[], is_active}` | master | `409 plan_slug_taken`, `400 unknown_flag` |
| `PATCH /plans/{plan_id}` | any subset | master | Cannot deactivate the active plan (`409 active_plan_locked`) |
| `GET /workspace` | — | any | Workspace, active plan, effective flags, plan list |
| `PATCH /workspace` | `{name?, active_plan_id?, timezone?, wip_policy?}` | `manage_users`; switching `active_plan_id` is master-only (`403 plan_change_forbidden`), a retired plan → `400 plan_inactive`; `wip_policy` ∈ `signal`, `block` (else `422`) | Re-gates every flag in the same response. With `X-Produto` of a Pampufa product, the plan, the time zone and the WIP policy are stored as that product's own (§3); the name stays the workspace's. `wip_policy` (DV5, NGK-132): `signal` (default) lets a write over the WIP pass and signals it; `block` is the rule of before (`409 wip_limit_exceeded`, expedite passes a full column) |

`GET /workspace` (and the `PATCH` answer) reports the settings in force for the product of
the request: its own plan and time zone over the workspace's.

21 flags in 7 categories, 4 plans `free`(0) → `team`(1) → `business`(2) →
`enterprise`(3), each cumulative with the tier below. Since 24/11/2026: `reports`
(metrics, business) and `reports_portfolio` (metrics, enterprise), §15. The seeded
workspace runs on **Enterprise** with every flag on (NG15).

---

## 7. Boards, columns, groups, WIP (BOARDS)

| Method & path | Query / body | RBAC (effective) | Flag |
|---|---|---|---|
| `GET /boards` | `?kind=operational\|simulator&q=&archived=` | any | — |
| `GET /boards/templates` | — | any | — |
| `POST /boards` | `{name, description?, kind, template?, count_envelope_in_metrics?, confirm_moves?, allow_rework?, wip_min?, wip_max?, sle_days?, sle_percentile?}` | master/administrator; `kind=simulator` also `simulator` | `simulator` for `kind=simulator` |
| `GET /boards/{id}` | — | any | — |
| `PATCH /boards/{id}` | any subset of `{name, description, count_envelope_in_metrics, confirm_moves, allow_rework, wip_min, wip_max, sle_days, sle_percentile, archived}` | structure role | — |
| `DELETE /boards/{id}` | `?hard=true` | archive: structure role; hard delete: master only. The board that receives a product's providências cannot be archived (here or by `PATCH archived: true`) → `409 board_linked_to_product`; one that ever received them cannot be hard-deleted → `409 board_has_link_history` | — |
| `POST /boards/{id}/clone` | `{name, kind (default simulator), copy_cards}` | as `POST /boards` | `simulator` for `kind=simulator` |
| `GET /boards/{id}/view` | `?segment=upstream\|downstream\|unified` + `project_id, service_class, assignee_id, column_id, tag, q, is_blocked, demand_type, value_area, size, due_before, envelope_state, case_id, archived` | any | `unified_flow` for `segment=unified` |
| `GET /boards/{id}/wip` | — | any | — |
| `GET /boards/{id}/version` | — | any | — |
| `POST /boards/{id}/columns` | `{name, segment, kind, position?, wip_min?, wip_max?, group_id?, color?, description?}` | structure role | — |
| `PATCH /columns/{id}` | any subset | structure role | — |
| `DELETE /columns/{id}` | — | structure role | — |
| `POST /boards/{id}/columns/reorder` | `{ordered_ids: [...]}` — **every** column of the board | structure role | — |
| `POST /columns/{id}/drain` | `{to_column_id}` | structure role | — |
| `POST /boards/{id}/groups` | `{name, position?, wip_min?, wip_max?, color?, column_ids?}` | structure role | `wip_group` |
| `PATCH /groups/{id}` | any subset + `column_ids?` (replaces the span) | structure role | `wip_group` |
| `DELETE /groups/{id}` | — | structure role | `wip_group`; columns are ungrouped, not deleted |

*Structure role = `master`/`administrator`, or `simulator` on a simulator board (§3).*
A board created inside a product (`X-Produto`) belongs to that product.

`BoardOut` carries, besides the policies, `product_id`, `product_board` (an operational
board of a Pampufa product), `flow_locked` (§7.1), `read_only` (§14.4), `card_count`, and
— on `GET /boards/{id}` — its `groups` and `columns`. `GET /boards/{id}/view` returns
`{board, segment, groups, columns, cards, wip, commitment_column_id, delivery_column_id,
total_cards, projects_on_hold, generated_at}` (`projects_on_hold`: §23). `GET /boards/{id}/wip`:

```json
{"board_id": "eea60bad-...",
 "columns": {"489c731b-...": {"count": 4, "min": 5, "max": 8, "state": "under", "label": "4/8"},
             "b9ee78d3-...": {"count": 8, "min": 3, "max": 8, "state": "at_limit", "label": "8/8"}},
 "groups": {"05203746-...": {"count": 20, "min": 6, "max": 24, "state": "ok"}},
 "flow": {"count": 35, "min": 10, "max": 45, "state": "ok", "label": "Whole flow"}}
```

`GET /boards/{id}/version` returns `{version, checked_at}`: a fingerprint of everything the board
screens show (board, groups, columns, every card row, archived ones too, and the counts of events,
movements, comments, tasks, blockers and hours). The screens poll it every ~10 s while the tab is
visible and reload `/view` and the open card only when `version` changes (23/11/2026), so a move
made by someone else, another tab or an integration shows up without a page reload.

**Templates** (`GET /boards/templates`, the `template` of `POST /boards`):
`upstream_downstream` (12 columns, the seeded shape; aliases `default`, `full`,
`unified` — the default), `simple_delivery` (aliases `simple`, `delivery`),
`discovery_only` (aliases `discovery`, `upstream`), `providencias` (the board every
Pampufa product gets: Entrada → A fazer → Fazendo (WIP 3) → Aguardando terceiro →
Entregue, NG12) and `blank` (aliases `empty`, `none`).

**Structural invariants**, enforced by `normalize_structure()` on every change: exactly
one commitment point (the first `downstream` column) and one delivery point (the last
`done` column), both derived; an `envelope` column only as the first upstream column, at
most one; `done` only downstream; upstream before downstream; groups contiguous.

**Drain.** `DELETE /columns/{id}` on a column that holds cards answers
`409 column_not_empty` with `details.card_count` and `details.drain_endpoint`.
`POST /columns/{id}/drain {to_column_id}` empties it into another column of the same
board in one transaction, writing a real movement and event per card; unlike a move, it
may go backward (recorded `is_backward`), ignores WIP maxima, opens sealed demands, and
stamps `committed_at`/`delivered_at` when it crosses those points. It answers
`{ok, moved, from_column_id, to_column_id, is_backward, committed, delivered,
opened_envelopes, message}`.

### 7.1 The flow lock (product boards, NG13)

On a **product board** (operational, `product_id` other than `nagare`) the structure is
editable **only until the first card**. Once the board holds — or ever held — a card,
`flow_locked` is `true` and these answer `409 flow_locked` (`details.change` names the
attempt):

- `POST /boards/{id}/columns`, `DELETE /columns/{id}`, `POST /boards/{id}/columns/reorder`,
  `POST /columns/{id}/drain`;
- `PATCH /columns/{id}` touching `segment`, `kind`, `group_id`, `position` or the
  commitment/delivery flags;
- `POST /boards/{id}/groups`, `DELETE /groups/{id}`, `PATCH /groups/{id}` with
  `column_ids`.

Still free on a locked board: WIP limits (column, group, flow), the SLE, and column and
group names, colours and descriptions (`PATCH /boards/{id}`, `PATCH /columns/{id}`,
`PATCH /groups/{id}` restricted to those fields). A different flow is a **new project**
linked to the product (`PUT /integration/product`, §14.4). Standalone and simulator
boards are never locked.

---

## 8. Projects & demands (BOARDS)

| Method & path | Query / body | RBAC | Flag |
|---|---|---|---|
| `GET /projects` | `?status=&q=&archived=` | any | — |
| `POST /projects` | `{name, key, color?, description?, status?, on_hold_reason?, owner_id?, started_at?, target_date?}` | master/administrator | `multi_project` |
| `GET /projects/{id}` | — | any | — |
| `PATCH /projects/{id}` | any subset | master/administrator | `multi_project` |
| `DELETE /projects/{id}` | — | master/administrator | `multi_project` (archives) |
| `POST /projects/{id}/demands` | `{title, board_id?, description?, requester?, service_class?, value_area?, demand_type?, size?, due_date?, tags?, custom_fields?, sealed? (default true)}` | `manage_cards` | `envelope` |
| `POST /cards/{id}/open-envelope` | — | `manage_cards` | `envelope` |

`{id}` accepts the id or the project key (`NGR`). `GET /projects/{id}` adds a `demands`
breakdown by `envelope_state` and by flow position, plus the project's `cards[]`
(sealed first). `POST /projects/{id}/demands` without `board_id` uses the product's only
operational board (`400 board_id_required` when there are several). Opening an envelope
is a real move into the first upstream non-envelope column and returns the same
`MoveResult` as `POST /cards/{id}/move` (§10). A new demand and an opened envelope obey
the WIP maxima like a move: signalled under `wip_policy: signal`, `409 wip_limit_exceeded`
under `block`.

`ProjectOut` also carries `client_name`, `external_url` and `managed_elsewhere`: a project
kept by another service (the SR GJ's Projeto, created through
`PUT /integration/projects/{source}/{external_id}`, §14.2) keeps its name, status, dates
and archiving there, and `PATCH /projects/{id}` touching them answers
`409 project_managed_elsewhere` (`details.url` opens it); colour, description and owner
still change here.

---

## 9. Cards, tasks, blockers, comments (CARDS)

Reads need any valid token; writes go through the board-write rule (§3), and a
read-only board refuses them (`409 board_read_only`).

| Method & path | Query / body | Notes |
|---|---|---|
| `GET /cards` | `?board_id=&project_id=&service_class=&assignee_id=&segment=&column_id=&tag=&q=&is_blocked=&demand_type=&value_area=&size=&case_id=&due_before=&archived=&envelope_state=&in_flight=&sort=&order=&limit=(≤1000, default 200)&offset=` | `project_id=none`, `assignee_id=unassigned`; `service_class`, `column_id`, `tag` take comma lists; `sort ∈ {created_at, aging, due_date, title, key, position}`, `order ∈ {asc, desc}`; `total` is the filtered count |
| `POST /cards` | `{board_id, title, column_id?, project_id?, description?, service_class?, assignee_id?, requester?, size?, value_area?, demand_type?, due_date?, envelope_state?, tags?, custom_fields?, case_id?, case_label?, client_id?, client_name?}` | Writes the creation movement (`from_column_id: null`) and event; created at/after the commitment column → `committed_at` at once. Without a project the key is the product's (`SRADV-`, the key of the project that receives the providências; the product's initials before there is one); the standalone Nagare keeps the board's three letters. `value_area` empty → the product's first card type. The target column's WIP maxima apply as on a move (`409 wip_limit_exceeded`; `expedite` bypasses the column maximum only) |
| `GET /cards/{card_id}` | — | Id or key (`NGR-104`). Card + `tasks[]`, `blockers[]`, `comments[]`, `movements[]`, `intervals[]`, `flow{}` (touch/wait/efficiency), `can_edit` |
| `PATCH /cards/{card_id}` | subset of `title, description, project_id, service_class, assignee_id, requester, size, value_area, demand_type, due_date, position, tags, custom_fields, archived, case_id, case_label, client_id, client_name` | One `card_events` row per changed field (the case and its client: one `case` event; `case_id: null` unlinks); `column_id` → `400 field_not_editable` (use `/move`). `archived: true` on a providência card discards it (webhook, §14.3) |
| `DELETE /cards/{card_id}` | — | Archives (soft, idempotent); same webhook rule |
| `GET /cards/{card_id}/tasks` | — | Checklist in display order (`{items, total}`) |
| `POST /cards/{card_id}/tasks` | `{title, assignee_id?, position?, is_done?}` | |
| `PATCH /tasks/{task_id}` / `DELETE /tasks/{task_id}` | `{title?, assignee_id?, position?, is_done?}` | Completing records `task_completed` |
| `POST /cards/{card_id}/block` | `{reason, category}` | `category ∈ {dependency, external_vendor, waiting_on_customer, technical, people, compliance, environment, other}`; `409 card_already_blocked` |
| `POST /cards/{card_id}/unblock` | — | Closes every open blocker; `409 card_not_blocked` |
| `GET /cards/{card_id}/blockers` | — | History with `duration_seconds` / `is_open` |
| `GET /cards/{card_id}/comments` / `POST /cards/{card_id}/comments` | `{body, mentions?}` — `mentions`: ids of the people picked after `@` (NGK-126, §16) | |
| `PATCH /comments/{comment_id}` / `DELETE /comments/{comment_id}` | `{body}` | Author or master/administrator (`403 comment_not_yours`) |

Inside a product, assignees come from `GET /integration/people` (§14.2). Unarchiving a
card (`PATCH archived: false`) checks the WIP maxima of its column again.

**The card's own page (24/11/2026).** Every card has a page addressed by its key, which is
born with the card and never changes: `/nagare/kanban/card/<KEY>` on the standalone Nagare
(`/nagare/kanban/<product>/card/<KEY>` for a Pampufa product's card, which switches the product
picker), and `/grupo-sr/<product>/tarefas/cartao/<KEY>` in the Tarefas module. The page
reads `GET /cards/{key}` like the drawer does; the board's old drawer links
(`/board/<board id>?cartao=<card id>`) still open. This is the `card_url` the API hands out
(§14.3).

### 9.1 Card types (PPLAT-312)

`value_area` is a key of the product's list. A product without a
list of its own uses the software one (`feature, defect, risk, debt, compliance`, labelled by
the screens); SR Adv and SR GJ start with `prazo, peticao, audiencia, diligencia,
administrativo` (`ng_0007`). A new card takes an active type (`400 invalid_card_type`
otherwise); a card keeps the type it has even after it is archived.

| Method & path | Body | Notes |
|---|---|---|
| `GET /card-types` | — | `{product_id, items: [{key, name, position, archived, builtin}], can_edit}`; `name: null` → the screens' label for the key |
| `POST /card-types` | `{name}` | `manage_boards`. The key comes from the name (no accents, `_`), never changes; `409 card_type_name_taken` |
| `PATCH /card-types/{key}` | `{name?, archived?}` | `manage_boards`; `409 card_type_last_active` |
| `POST /card-types/order` | `{keys: [...]}` (every key once) | `manage_boards`; `400 card_type_order_mismatch` |
| `DELETE /card-types/{key}` | — | `manage_boards`; a type some card has → `409 card_type_in_use` (archive it instead) |

The first edit of a product on the default list copies it into the product's own rows.
`can_edit` is `true` for the roles with `manage_boards`; an unknown key answers
`404 card_type_not_found`, an empty name `400 card_type_name_required`.

### 9.2 The SR Adv case (PPLAT-310)

`case_id` is the case's id in the `sr-adv` service;
`case_label`, `client_id` and `client_name` are what the case picker showed (the client comes
from the case); `case_url` is set by the server (`<NAGARE_URL_TELAS>/<product>/processos/<id>`).
Only inside a Pampufa product (`400 case_link_unavailable` in the standalone Nagare). The
board's "Tarefas deste caso" link is `/grupo-sr/<product>/tarefas/quadro?caso=<case id>`: the
screen opens the product's board with `GET /boards/{id}/view?case_id=…`. The screens find the
cases in the `sr-adv` API through the gateway with the person's own token
(`GET /api/v1/p/<product>/sr-adv/casos?busca=&limite=20`, `GET …/casos/{id}`).

### 9.3 Hours on a card (GJ-4)

Router `backend/app/routers/horas.py` (tag `hours`), table `time_entries` (`ng_0006`). Both
modes; no feature flag. Whoever moves cards logs **their own** hours; the entry keeps the
card's project, so the hours of a project can be read without the card.

| Method & path | Body / query | RBAC | Notes |
|---|---|---|---|
| `GET /cards/{id}/time` | `limit`, `offset` (optional, §1.4) | `read_boards_metrics` | `{items: [{id, card_id, card_key, card_title, project_id, user_id, user_name, worked_on, minutes, description, created_at}], total, has_more, total_minutes}`, newest day first; `total_minutes` is the whole card's |
| `POST /cards/{id}/time` | `{worked_on: "YYYY-MM-DD", minutes: 1–1440, description?: ≤2000 chars}` | `manage_cards` + the board-write rule (§3) | `201` with the entry. A read-only board → `409 board_read_only`; an archived card → `409 card_archived` |
| `DELETE /time/{id}` | — | `manage_cards` | `{ok: true}`. Only the author, or a master/administrator (`403 not_yours`); `404 time_not_found` |

`{id}` is the card id or its key (`NGR-104`), like the other card routes; neither
found → `404 card_not_found`. The hours count in `GET /metrics/people` (§11.2), in the
billing routes of the integration (`GET /integration/time`, `/time/by-external`, §14.2),
in `GET /boards/{id}/version` (§7) and in the Hours and Project status reports (§15).

---

## 10. Movement & history (CARDS)

`POST /cards/{card_id}/move` is the endpoint every metric replays. SPEC §6 still holds:

| Rule | Behaviour |
|---|---|
| Forward only, in the unified order (all upstream before all downstream) | `409 backward_move_blocked`, unless the board has `allow_rework` (below) |
| Back as rework (DV6), boards with `allow_rework` | Anyone who can move sends the card to an earlier column with `rework_category` ∈ `defect`, `acceptance_not_met`, `requirement_changed`, `technical_impediment`, `other` and a non-empty `rework_reason` (else `400 rework_reason_required`). The movement keeps both fields and `is_backward: true`; a `moved`/`rework` event (category → reason); `is_rework: true` in the result. A delivered card does not go back (`409 rework_after_delivery`). `committed_at`/`delivered_at` are never rewritten, so lead time and age keep counting from the first commitment |
| `force: true` | Only `master`/`administrator`; records `is_backward` and a `backward_override` event |
| Entering the commitment column | Stamps `committed_at` once |
| Entering the delivery column | Stamps `delivered_at` once; a providência card queues the delivery webhook in the same transaction (§14.3) |
| Sealed envelope | `409 envelope_sealed` |
| Project on hold (NGK-245) | `409 project_on_hold`, whatever the direction and even with `force` (§23) |
| Leaving a column with exit criteria, board with `policies_active` (NGK-159) | The move **passes**; the criteria missing from `policy_checked` go to `policy_unmet` on the movement and the result, with a `moved`/`policy_exception` event and a line in REP-13 (§21) |
| Column / group / flow WIP maximum, `wip_policy: signal` (default, DV4) | The move **passes**. The card is marked `over_wip` (shown while that column, group or flow is still over), the movement keeps `wip_override: true` and `wip_breaches: [{scope, id, name, count, max}]`, the history gets an `updated`/`wip_exceeded` event per limit (`old_value` = scope, `new_value` = `Name (count/max)`), REP-13 counts it, `warnings[]` says which limit, and the bell notifies the board's masters/administrators and the assignee (`wip_exceeded`) once per episode — when the limit goes from within to over, not again while it stays over. The same applies to new cards, demands, opened envelopes and unarchiving |
| Column / group / flow WIP maximum, `wip_policy: block` | Checked inside the write transaction → `409 wip_limit_exceeded` (`details.policy`) |
| `expedite` under `block` | Bypasses the **column** maximum only; reported as `wip_override: true` |
| WIP minimum | Never blocks; `warnings: ["... is starving ..."]` |
| `seconds_in_from_column` | From the previous movement (or creation) |

| Method & path | Query / body | Flag |
|---|---|---|
| `POST /cards/{card_id}/move` | `{to_column_id, note?, force?, source?, rework_category?, rework_reason?}` → `MoveResult` (adds `wip_breaches[]` and `is_rework`) | — |
| `POST /cards/{card_id}/reorder` | `{before_card_id}` or `{after_card_id}` (exactly one, a card of the same column, id or key) → `{card, column_id, from_rank, to_rank, changed, order}` | — |
| `GET /cards/{card_id}/history` | `?order=asc\|desc` — merged movements + events, `timeline[]` with readable labels, per-column `dwell[]`, `totals` | `card_history` |
| `GET /cards/{card_id}/movements` | raw movement rows | — |
| `GET /cards/{card_id}/events` | raw audit events | `card_history` |
| `PATCH /cards/{card_id}/timeline` | `{created_at?, movements?: [{movement_id, moved_at}], reason}` → `{card, movements[], changes[], reason, event_id}` — corrects the card's real dates (§10.1) | — |

**Order inside a column (NGK-129, 29/11/2026).** `POST /cards/{id}/reorder` places the
card right before or right after a neighbour of its own column; the order (`cards.position`)
is free and shared by everyone on the board. It is **not a movement**: no `card_movements`
row, so no metric changes; one `card_events` row `updated`/`position` with the 1-based places
(`old_value` → `new_value`); the column's non-archived cards are renumbered `0..n-1`. Placing
against a visible neighbour keeps the cards a filter or a lane hides in their relative order.
Same write rights as a move (viewers `403`); a sealed envelope may be reordered (it does not
leave its column). `409 card_archived`, `409 reorder_neighbor_elsewhere` (the neighbour is not
in the card's column any more), `400 reorder_self`, `422` without exactly one neighbour.
`changed: false` means the card already sat there and nothing was written. A move to another
column still lands at the bottom of it.

### 10.1 Correcting a card's real dates (NGK-144, 18/12/2026, DT1–DT5)

The API stamps every date as "now". Loads of old cards create and move through the API and,
at the end, correct the real dates with `PATCH /cards/{card_id}/timeline` (id or key) — no
SQL on the database. There is no route to create a card with a past history (DT2).

```json
{"created_at": "2026-11-12T09:00:00-03:00",
 "movements": [{"movement_id": "01a2...", "moved_at": "2026-11-14T10:30:00-03:00"},
               {"movement_id": "01a3...", "moved_at": "2026-11-20"}],
 "reason": "Load of the old board with the real dates"}
```

| Rule | Behaviour |
|---|---|
| Who (DT3) | `master` and `administrator` only, with write rights on the board → else `403 timeline_forbidden` |
| What (DT1) | The creation date and the date of any movement of the card's history (`GET /cards/{id}` → `movements[].id`). Left out = keeps its date. The creation movement (`from_column_id: null`) is not sent: it follows `created_at` (`400 creation_movement_follows_created_at`). `400 movement_not_on_card`, `400 movement_repeated`, `400 nothing_to_correct` (nothing sent, or the card already has those dates) |
| Recalculated (DT1) | `committed_at` (the first movement at or past the commitment column), `delivered_at` (the first entry into the delivery column), `opened_at` (the movement out of the envelope, else the creation), `seconds_in_from_column` of every movement, and the history lines the creation and the moves wrote (`created`, `moved`, `opened_envelope`, `updated`/`committed_at`, `delivered_at`, `wip_exceeded`, the commitment and delivery ones with their new value). A card never committed or delivered stays so. The metrics (lead times, CFD, aging, throughput, efficiency) read as if the card had moved on those dates |
| Unchanged | Comments, blockers, tasks and field edits keep when they happened; the audit ledger's sealed `move` facts are never rewritten |
| Order (DT5) | The creation strictly before the first movement, each movement strictly after the previous one (same instant refused), in the order the movements already have → `400 timeline_out_of_order` (`details.previous`, `details.this`); nothing after now → `400 timeline_in_future`. Checked on the whole timeline after the change: a card created and moved in the same second (a load) needs all its dates |
| Dates | ISO 8601. With `Z` or an offset, as sent; without one (`2026-11-12T14:00`, `2026-11-12`), in the product's time zone (`timezone` of the product, else of the workspace) → `400 invalid_instant` |
| Reason (DT4) | `reason` mandatory (1–1000 characters, not blank → `422`) |
| Audit (DT4) | One `card_events` row `updated`/`timeline` by the person, `new_value` = `{"reason", "changes": [{what, movement_id?, from?, to?, before, after}]}` (the drawer: "Corrigiu as datas (n): reason" with each before → after); on operational boards also an audit-ledger fact `kind: timeline` with the same content |

The MCP tool is `correct_card_timeline` (§13).

`source ∈ {ui, api, mcp, seed, simulation}` labels the row (default `ui`, or `api` for
the `system` role). `MoveResult`:

```json
{"card": {"id": "0ef930cf-...", "column_id": "3913fdaf-...", "key": "PAY-146", "...": "..."},
 "movement": {"id": "b409dbf1-...", "from_column_id": "883c0c25-...", "to_column_id": "3913fdaf-...",
   "moved_at": "2026-08-16T13:06:49Z", "seconds_in_from_column": 435097, "note": "analysis complete",
   "is_backward": false, "source": "ui", "from_column_name": "Analysis Done", "to_column_name": "Build Done"},
 "wip_override": false, "warnings": [],
 "wip": {"board_id": "eea60bad-...", "columns": {"...": "..."}, "groups": {"...": "..."}, "flow": {"...": "..."}},
 "committed": false, "delivered": false,
 "from_column": {"id": "883c0c25-...", "name": "Analysis Done", "kind": "queue"},
 "to_column": {"id": "3913fdaf-...", "name": "Build Done", "kind": "queue"},
 "seconds_in_from_column": 435097, "duration_in_from_column": "5d", "is_backward": false}
```

---

## 11. Metrics & KMM (METRICS)

Read-only for every role (`read_boards_metrics`), in both modes. Every route but the last
two of the table takes the common filters
`?from=&to=&project_id=&service_class=&segment=` (`segment` defaults to `unified`),
resolved into one snapshot per request. Labels and interpretations come in the caller's
language (§4.1).

| Method & path | Extra params | Flag |
|---|---|---|
| `GET /boards/{id}/metrics/summary` | — | `metrics_basic` |
| `GET /boards/{id}/metrics/throughput` | `?period=day\|week\|month&rolling=1..26` | `metrics_basic` |
| `GET /boards/{id}/metrics/distribution` | `?metric=customer\|system\|discovery&bin_days=` | `metrics_basic` |
| `GET /boards/{id}/metrics/cfd` | `?interval=auto\|day\|week` | `metrics_advanced` |
| `GET /boards/{id}/metrics/scatter` | `?metric=customer\|system\|discovery` | `metrics_advanced` |
| `GET /boards/{id}/metrics/aging` | — | `metrics_advanced` |
| `GET /boards/{id}/metrics/flow-efficiency` | — | `metrics_advanced` |
| `GET /boards/{id}/metrics/blockers` | — | `metrics_advanced` |
| `GET /boards/{id}/metrics/demand` | — | `metrics_advanced` |
| `GET /boards/{id}/metrics/littles-law` | — | `metrics_advanced` |
| `GET /boards/{id}/metrics/rework` | — | `metrics_basic` |
| `GET /boards/{id}/metrics/kmm` | — | `kmm_dashboard` |
| `GET /boards/{id}/metrics/forecast` | `?question=when\|how_many&backlog_size=&days=&sample_weeks=` (does **not** take the common filters) | `monte_carlo` (§11.1) |
| `GET /metrics/people` | `?from=&to=` only (§11.2) | — |

`summary` returns `{board_id, from, to, metrics: {<kpi>: {value, unit, trend_pct,
sample_size, previous_value, low_confidence, label, higher_is_better}}, percentiles:
{p50, p70, p85, p95}, filters}`; any sample under 8 is flagged `low_confidence`.
`summary` also carries `rework_rate` (DV6): the share of cards delivered in the period that
were sent back at least once before delivery (lower is better). `rework` details it:
`delivered`, `delivered_with_rework`, `rate_pct`, `previous_rate_pct`, `reworks` (moves back
in the period), `by_origin` (column left), `by_category` and `cards[]` (key, times, the last
category, reason, from and to). A rework never restarts lead time, age, aging, Monte Carlo
or the SLE notice: they all anchor on the first commitment.
`littles-law` returns `avg_wip`, `throughput_per_week`, the average lead times,
`predicted_wip`, `coherence_ratio`, arrivals/departures and a plain-language `verdict`.
`demand` returns the class-of-service mix over deliveries and over arrivals, demand type
and value area mixes, `failure_demand_pct`, `lead_time_by_class`, `flow_debt`,
`per_project` and `due_date_performance`.

**KMM.** `GET /boards/{id}/metrics/kmm` returns `current_level`,
`overall_readiness_pct` and the seven levels ML0–ML6, each
`{level, name, focus, metrics: [{key, label, available, value, why}], readiness_pct}`
(SPEC §7.2). Inside the Pampufa (`via: pampufa`) the ML5 practices that rely on the
simulator — "WIP-experiment outcomes" and "capability comparison across boards" — point
to **the Nagare simulator** instead of a screen of the Tarefas module, which has none
(A9-d); they still count toward the level.

### 11.1 The Monte Carlo panel (read only)

`GET /boards/{id}/metrics/forecast` asks the simulator's two Monte Carlo questions on one
board **without saving a run**, so every role that reads metrics can ask it (in both
modes), not only the `simulator_boards` roles of §12. It samples the board's own
delivered-per-week history (non-archived cards) with the same trials (10,000) and seed
(`20260816`) as `POST /simulator/runs`, so the panel and the simulator give the same answer.

| Query | Default | Range |
|---|---|---|
| `question` | `when` | `when` ("how long for `backlog_size` items?") or `how_many` ("how many items in `days` days?") |
| `backlog_size` | `10` | 1–10,000 (`when`) |
| `days` | `28` | 1–3,650 (`how_many`) |
| `sample_weeks` | all history | 1–520 weeks to sample |

The answer is the engine's own result: `{kind: monte_carlo_when | monte_carlo_how_many,
question, trials, seed, unit (weeks | items), start_date, samples: {weeks, values, mean,
stdev, cv, min, max, median, distinct}, percentiles, levels, histogram}`, plus
`backlog_size` and `dates` for `when`, or `days`, `weeks`, `target_date` and
`target_date_label` for `how_many`. A history the engine cannot use answers
`400 forecast_failed`; a value out of range, `422 validation_error`.

### 11.2 People, projects and clients (D45)

`GET /metrics/people?from=&to=` (router `horas.py`; `read_boards_metrics`, both modes, no
flag) reads the current product in a period — `from` and `to` inclusive, in the product's
time zone; default the last 30 days ending today:

```json
{"from": "2026-10-27", "to": "2026-11-25",
 "people":   [{"user_id", "name", "delivered", "on_time", "late", "wip", "arrivals", "minutes"}],
 "projects": [{"project_id", "name", "key", "client_name", "delivered", "...": "same counters"}],
 "clients":  [{"client_name", "projects", "delivered", "...": "same counters"}],
 "total_minutes": 5400}
```

`delivered` and `arrivals` are cards delivered and created in the period; `on_time` /
`late` split the delivered **fixed-date** cards by their due day (end of day in the
product's zone); `wip` is committed and not delivered now; `minutes` are the hours logged
in the period. Rows without any of these are left out; a card without assignee, project or
client lands in a "Sem responsável" / "Sem projeto" / "Sem cliente" row (`user_id` or
`project_id` `null`). Each list is sorted by `minutes`, most first. The gestor's
cross-product version is `GET /integration/overview/metrics` (§14.2).


### 11.3 The impact report (NGK-201, 18/12/2026, EC6, EC10, EC11)

`GET /impact-report?board_id=&from=&to=&change_date=&bulk_threshold=` (router `impact.py`,
formulas in `backend/app/flow/impact.py`; `read_boards_metrics`, flag `impact_report`,
Business and Enterprise, part of the Reports add-on for the Team when add-ons exist) — the
numbers of a case study for one or more boards (`board_id` comma-separated ids or slugs, up
to 20, repeats dropped) and a period. `from`/`to`/`change_date` take an ISO date or instant;
a bare date is its day in the product's time zone (`to` is the last instant of that day);
`to` defaults to now and `from` to 90 days before it.

```json
{"format_version": 1,
 "period": {"from": "2026-12-01T03:00:00Z", "to": "2026-12-18T14:00:00Z", "days": 17.5},
 "change_date": null,
 "rules": {"bulk_threshold": 10, "sle_from": "commitment", "trusted": "..."},
 "boards": [{
   "board_id", "board_name",
   "deliveries": {"total", "counted", "left_out", "corrected_cards", "round_minutes_kept",
                  "bulk_minutes": [{"minute": "2026-12-06T03:07", "movements": 247, "deliveries": 246}]},
   "sle": {"days": 7, "percentile": 85, "within", "of", "pct", "met"},
   "lead_time": {"system":   {"n", "p50_days", "p85_days", "mean_days", "low_confidence"},
                 "customer": {"...": "same"}},
   "time_in_column": [{"column", "kind", "is_commitment_point", "cards", "mean_days", "share_pct"}],
   "throughput": {"per_week", "delivered", "change_date", "change_pct",
                  "before": {"from", "to", "days", "delivered", "per_week"}, "after": {"...": "same"}},
   "wip": {"as_of", "count", "aged", "oldest_days", "p50_age_days", "p85_age_days", "over_sle"},
   "failure_demand": {"failure", "of", "pct"}}],
 "all": {"deliveries", "sle", "lead_time", "throughput", "wip", "failure_demand"},
 "generated_at": "..."}
```

**Only deliveries with trustworthy dates count (EC11).** A delivery (a card committed and
delivered in the period, archived cards left out as in every metric) is left out when its
commitment or its delivery falls in a **bulk minute**: a minute with `bulk_threshold` (default
10; `0` turns the filter off) or more movements on the board, the mark of a load. Two
exceptions count: a minute where every movement has its seconds at zero (dates someone wrote
by hand from a record, as the loads of October and November did) and a card whose timeline
was corrected through §10.1. The minutes that left deliveries out are listed with how many,
never which cards (EC10: a bulk close stays on its date and is counted apart).

The **SLE counts from the commitment** (the system lead time), as the SLE warning does since
R31-a: `pct` is the share of counted deliveries within the board's `sle_days`, and `met`
says whether it reaches the board's percentile. `time_in_column` is the mean days each
counted delivery spent in each column before the delivery (every visit, the delivery column
left out), and `share_pct` its share of the total — where the work waits. `throughput`
counts deliveries per week in the period and, with `change_date` (inside the period), before
against after it. `wip` is read at the end of the period (or now): committed and not
delivered, aged from the commitment; a card committed in a bulk minute counts in `count`
but not in the ages. `failure_demand` is the counted deliveries of `demand_type = failure`.
`all` pools the boards (each delivery against its own board's SLE; WIP summed).

Nothing names a card or a person. Errors: no board → `400 board_required`; more than 20 →
`400 too_many_boards`; a board of another product → `404 board_not_found`; bad date →
`400 invalid_instant`; `from` not before `to` or in the future → `400 invalid_period`;
`change_date` outside → `400 invalid_change_date`; flag off or plan below Business → `403`.

The screen is the report **REP-19** in Reports (§15, NGK-206): the reader picks the boards,
the period (the last 90 days by default) and the change date, adjusts the threshold under
*Advanced*, prints, exports, issues it (never schedules it) and, with `impact_cases` on, a
master or an administrator turns what is on screen into a case draft (§11.4).

### 11.4 Case studies and the public case page (NGK-202, 18/12/2026, EC7, EC13–EC15)

Table `impact_cases` (`ng_0020`); routes in `impact.py` (admin) and `public.py` (public).
Flag `impact_cases` (Business), **born off** in every workspace and product (PS1: the
catalogue marks it `default_enabled: False` and `nagare migrar` writes its row switched off);
the administrator switches it on in the flags. Master and administrator only (`403
insufficient_role` otherwise).

| Method & path | Body / query | Answer |
|---|---|---|
| `GET /impact-cases` | `status?` (`draft`, `published`, `withdrawn`) | `{items, total}`, newest first |
| `POST /impact-cases` | `{title, boards: [{board_id, label}], from, to, change_date?, bulk_threshold?, customer_name?, summary?, body?, quote?, quote_author?, slug?, locale?}` | `201` the draft |
| `GET /impact-cases/{id}` | — | The case |
| `PATCH /impact-cases/{id}` | any of the fields above | Texts always; `boards`, `from`, `to`, `change_date` and `bulk_threshold` only in a draft (`409 case_numbers_frozen` otherwise: new numbers are a new case) |
| `GET /impact-cases/{id}/preview` | — | What the public page would show: for a draft the numbers computed now (needs `impact_report` too), for a published case its frozen ones |
| `POST /impact-cases/{id}/publish` | — | Freezes the numbers (a draft) or brings a withdrawn case back with the numbers it had; `409 case_already_published` |
| `POST /impact-cases/{id}/withdraw` | — | Off the public page; `409 case_not_published` |
| `DELETE /impact-cases/{id}` | — | `204`; a draft or a withdrawn case (`409 case_published`) |

A case: `{id, product_id, slug, status, title, customer_name, summary, body, quote,
quote_author, boards: [{board_id, label}], params: {from, to, change_date, bulk_threshold},
report, format_version, locale, created_by, created_at, updated_at, published_by,
published_at, withdrawn_at}`. `label` is what the case shows in place of the board's name
(EC1: the customer may be named, its products are not). The frozen `report` is §11.3's,
with each board's `board_id` and `board_name` replaced by its `label`. `slug` is the public
address, unique across products: given (`a-z`, `0-9`, single hyphens; `409
case_slug_taken`) or made from the title (`Mesmo título` → `mesmo-titulo`, then
`mesmo-titulo-2`).

**The public page, no sign-in:** `GET /public/cases?product=` lists the published cases of
every product whose `impact_cases` flag is on (or of one product) — `{items: [{slug, title,
customer_name, summary, published_at, locale, period, headline: {boards, deliveries, sle_pct,
system_p85_days}}], total}` — and `GET /public/cases/{slug}` serves one, with `body`,
`quote`, `quote_author` and the frozen `report`. Never an id, a board name or who
published. A draft, a withdrawn case, a product with the flag off (or without the flag row)
→ `404 case_not_found`. Meant to be found: no `X-Robots-Tag`, `Cache-Control: public,
max-age=300`, under the same per-IP limit as §15.1 (`429`). The screen comes with the site
(NGK-174, EC8).

---

## 12. Simulator (SIM)

Router `backend/app/routers/simulator.py`, the HTTP face of
`backend/app/flow/forecast.py`. **Standalone Nagare only** (decision A9-c): a Pampufa
token answers `403 standalone_only`; runs are also read only from boards of the current
product. Every route needs the `simulator` flag (business) and
the `simulator_boards` capability (`master`, `administrator`, `simulator`); the two
Monte Carlo kinds also need `monte_carlo`. The screens offer the simulator only on the
**standalone Nagare** (:8770); the Tarefas module inside the Pampufa has no simulator
screen (A9-c).

| Method & path | Body / query | Notes |
|---|---|---|
| `GET /simulator/boards` | `?q=&archived=` | Simulator boards of the product, newest first, with `card_count` |
| `POST /simulator/boards` | `{name, source_board_id?, template? (default\|blank\|simple), copy_cards?}` | With `source_board_id`: deep clone (structure, policies, optionally cards and history); else from a template. `201 BoardOut` |
| `POST /simulator/boards/{id}/reset` | — | Deletes the board's cards and their history; structure untouched |
| `POST /simulator/boards/{id}/generate` | `{weeks (1–104, default 12), arrival_rate (default 8/week), class_mix, seed (default 20260816), wip_limits, reset (default true)}` | Runs the deterministic pull simulator and writes real cards and movements (`source = simulation`), anchored so the last simulated day is now |
| `POST /simulator/runs` | `{board_id, kind, name?, params}` | Computes and stores `{params, results}`; `board_id` may be an operational board (runs never write cards). `201 SimRunOut` |
| `GET /simulator/runs` | `?board_id=&kind=` | Saved runs, newest first |
| `GET /simulator/runs/{id}` | — | One run |
| `POST /simulator/compare` | `{run_ids: [2–8 ids], baseline_run_id?}` | `{runs, metrics, rows, deltas, verdict, baseline_run_id}`; deltas are measured against `baseline_run_id` (default: the first id), which must be one of `run_ids` (`400 compare_failed` otherwise) |

Write paths verify the board is `kind = simulator` (`400 not_a_simulator_board`), so an
operational board's history is never touched.

**Run kinds and their `params`** (all deterministic given `seed`, default `20260816`):

| `kind` | Main params |
|---|---|
| `monte_carlo_when` | `backlog_size` (required), `trials` (default 10,000), `throughput_samples` or `sample_weeks` (default: the board's own weekly throughput), `start_date` |
| `monte_carlo_how_many` | `days` (required), `trials`, `throughput_samples` / `sample_weeks`, `start_date` |
| `wip_experiment` | `weeks` (16), `arrival_rate` (8), `class_mix`, `size_mix`, `configs`, `baseline_flow_wip_max` (omitted: the board's `wip_max`; `null`: no flow cap), `target_utilization` (0.85), `variability` (0.6), `warmup_weeks` |
| `class_of_service_mix` | `weeks`, `arrival_rate`, `expedite_shares`, `class_mix`, `size_mix`, `wip_limits`, `flow_wip_max`, `target_utilization`, `variability`, `warmup_weeks`, `expedite_preemption` (true) |
| `replay` | `policies`, `weeks`, `use_observed_service_times` (true), `target_utilization`, `baseline_flow_wip_max`, `class_mix`, `warmup_weeks` |

A missing required parameter answers `400 invalid_simulation_params`; a size parameter out
of range (`trials` 1–100,000, `backlog_size` 1–10,000, `days` 1–3,650, `weeks` 1–104,
`warmup_weeks` 0–104, `sample_weeks` 1–520, `arrival_rate` 0.01–200, at most 520
`throughput_samples`), `400 simulation_params_out_of_range` before any work; an input the
engine refuses, `400 simulation_failed`. The WIP experiment's verdict compares against
the "no WIP limits" row (or, without one, the row with the highest average WIP) and says
so when no limit shortens lead time without costing throughput (A9-b).

---

## 13. Integrating with Nagare (MCP)

`mcp/nagare_mcp.py` is a dependency-free (stdlib `json`/`sys`/`os`/`urllib.request`)
**Model Context Protocol** server: JSON-RPC 2.0 over stdio, protocol `2024-11-05`. It is
a client of the REST API above, so every policy (WIP, forward-only, RBAC, flags) applies
to the agent exactly as to a person. It authenticates with a static token or with an
e-mail/password it exchanges lazily (and once more, automatically, on a `401`). It sends
no `X-Produto`, so it works in the standalone product (`nagare`).

| Tool | Calls | Notes |
|---|---|---|
| `list_boards` | `GET /boards` | `kind`, `include_archived` |
| `get_board` | `GET /boards/{id}` + `GET /boards/{id}/wip` | Structure and live WIP in one object |
| `list_cards` | `GET /cards` | Full filter set; one page of `limit` (≤ 500, default 50) from `offset`, asked to the server; `truncated` and `next_offset` when more remain (NGK-124) |
| `get_card` | `GET /cards/{id}` (+ `/history` with `include_history`) | |
| `create_card` | `POST /cards` | |
| `move_card` | `POST /cards/{id}/move` | Surfaces `wip_override` / `wip_breaches` / `committed` / `delivered` / `is_rework` / `warnings`; takes `rework_category` / `rework_reason` |
| `open_envelope` | `POST /cards/{id}/open-envelope` | |
| `correct_card_timeline` | `PATCH /cards/{id}/timeline` | NGK-144: the real dates of creation and movements with a reason (master/administrator) |
| `get_impact_report` | `GET /impact-report` | NGK-201: the numbers of a case study for boards and a period (§11.3); `board_ids` a list |
| `list_impact_cases`, `create_impact_case`, `update_impact_case`, `preview_impact_case`, `publish_impact_case`, `withdraw_impact_case`, `delete_impact_case` | `/impact-cases` (§11.4) | NGK-202: case studies, from the draft to the public page; `publish_impact_case` answers the public address |
| `list_projects` | `GET /projects` | |
| `create_demand` | `POST /projects/{id}/demands` | |
| `get_metrics_summary` | `GET /boards/{id}/metrics/summary` | |
| `get_kmm_status` | `GET /boards/{id}/metrics/kmm` | |
| `run_forecast` | `POST /simulator/runs` | Works: `kind = monte_carlo_when` with `items` (sent as `backlog_size`), or `monte_carlo_how_many` with `days`, `weeks` (× 7) or `target_date` (days from `start_date`, default today), all sent as `days`. Needs a role with `simulator_boards` (master, administrator, simulator) and the `simulator` + `monte_carlo` flags. See §17 for the `weeks` / `target_date` horizons |
| `list_report_templates`, `get_report` | `GET /reports/templates`, `GET /reports/{template}` | The catalogue and one report live, trimmed for a conversation (figures, the first 15 rows of each table, notes). NGK-121, decision R34 |
| `issue_report`, `list_issued_reports`, `get_issued_report` | `POST /reports/issued`, `GET /reports/issued[/{id}]` | Freeze a report (`issue_reports`) and read the issued ones; `issue_report` answers with the screen link. `get_report` and `issue_report` take REP-19's `board_ids`, `change_date` and `bulk_threshold` (NGK-206) |
| `list_report_schedules`, `schedule_report`, `set_report_schedule_active` | `/reports/schedules` (§15.3) | Schedules: list, create and pause or resume |

Added by NGK-125 (RM-07, 30/11/2026), 36 tools — the MCP now covers the whole API except
login, the screens' own reads (board view, version) and binary exports:

| Group | Tool | Calls |
|---|---|---|
| Card day to day | `update_card` | `PATCH /cards/{id}` (only the fields passed) |
| | `archive_card` | `DELETE /cards/{id}`; `restore: true` → `PATCH {archived: false}` |
| | `list_comments`, `add_comment` | `GET`/`POST /cards/{id}/comments` (`mentions` notifies) |
| | `block_card`, `unblock_card` | `POST /cards/{id}/block`, `/unblock` |
| | `add_task`, `update_task` | `POST /cards/{id}/tasks`, `PATCH`/`DELETE /tasks/{id}` (`delete: true`) |
| | `reorder_card` | `POST /cards/{id}/reorder` (`before_card_id` or `after_card_id`) |
| Hours and types | `log_time`, `list_time`, `delete_time_entry` | `POST`/`GET /cards/{id}/time`, `DELETE /time/{id}` |
| | `get_people_hours` | `GET /metrics/people` |
| | `list_card_types`, `create_card_type`, `update_card_type`, `reorder_card_types` | `/card-types` (`update_card_type` with `delete: true` removes an unused type) |
| Reports, bell, metrics | `create_report_link`, `revoke_report_link` | `POST`/`DELETE /reports/issued/{id}/links` (REP-02 and REP-03 only) |
| | `update_report_schedule` | `PATCH /reports/schedules/{id}` (cadence, day, hour, active); `delete: true` → `DELETE` |
| | `list_notifications`, `mark_notifications_read` | `GET /notifications` (`state`: `unread`/`read`; `unread_only` is `state=unread`, filtered by the server since NGK-130), `POST /notifications/read-all` or `/{id}/read` |
| | `get_flow_metric` | `GET /boards/{id}/metrics/{throughput,aging,blockers,demand,flow-efficiency,littles-law,distribution,scatter,cfd}`; series trimmed to the last `max_points` (default 30) |
| Administration | `list_users`, `get_roles`, `create_user`, `update_user` | `/users` (standalone; `is_active: false` deactivates) |
| | `update_board`, `update_column`, `add_column`, `update_group` | `PATCH /boards/{id}`, `PATCH /columns/{id}`, `POST /boards/{id}/columns`, `PATCH /groups/{id}` |
| | `get_project`, `create_project`, `update_project` | `/projects` (`archive: true` → `DELETE`) |
| | `whoami`, `get_workspace_settings` | `GET /auth/me` + `/auth/capabilities`; `GET /flags/effective`, `/workspace`, `/plans` — read only (flags and plans are not changed through the MCP, decision of 30/11/2026) |

REST errors become tool errors prefixed with the code (`[wip_limit_exceeded] ...`) plus a
canned `Hint:` for the common ones (`_HINTS` in the file). Card writes are attributed to
the authenticated user with `card_movements.source = "mcp"`.

Start the app first, then register the server:

```bash
python run.py                          # http://127.0.0.1:8770

claude mcp add nagare \
    --env NAGARE_URL=http://127.0.0.1:8770 \
    --env NAGARE_EMAIL=nagare.master@grupo-sr.com.br \
    --env NAGARE_PASSWORD=teste12345 \
    -- python C:/MyWorkspace/claude-code/meu-kanban/mcp/nagare_mcp.py
```

Or a `.mcp.json` (the same shape works in Claude Desktop):

```json
{
  "mcpServers": {
    "nagare": {
      "command": "python",
      "args": ["C:/MyWorkspace/claude-code/meu-kanban/mcp/nagare_mcp.py"],
      "env": {
        "NAGARE_URL": "http://127.0.0.1:8770",
        "NAGARE_TOKEN": "<jwt from POST /api/v1/auth/login>"
      }
    }
  }
}
```

Environment: `NAGARE_URL` (default `http://127.0.0.1:8770`), `NAGARE_TOKEN` (wins over
e-mail/password), `NAGARE_EMAIL` / `NAGARE_PASSWORD`, `NAGARE_TIMEOUT` (seconds,
default 30).

```bash
python mcp/nagare_mcp.py --selftest       # full round trip against a running server; exit 0 on success
python mcp/nagare_mcp.py --print-tools    # dump the tool schemas, no server needed
```

`--selftest` exercises the read tools (`run_forecast` and, since NGK-125, `get_flow_metric`,
`whoami` and `list_card_types` included) and passes against the seeded demo; the writes are
covered by `tests/test_mcp_completo.py`. The `mcp_server` flag (business) describes the integration commercially; the MCP
process itself only needs a token whose role allows each call.

---

### 13.1 The remote MCP with an OAuth login (NGK-188, 18/12/2026)

The standalone Nagare also serves the same MCP over the network at **`/nagare/kanban/mcp`**
(Streamable HTTP, answered in plain JSON; protocols `2025-06-18`, `2025-03-26` and
`2024-11-05`), and is its own OAuth 2.1 authorization server, so a person adds the Nagare to
Claude (Settings › Connectors › Add custom connector) or to Claude Code (`claude mcp add
--transport http nagare https://<host>/nagare/kanban/mcp`) by pasting the address and signing in.
Nothing is published to any directory of connectors (IA12).

| Route | What |
|---|---|
| `POST /mcp` | One JSON-RPC message (or a batch). Without a valid token: `401` with `WWW-Authenticate: Bearer resource_metadata=".../.well-known/oauth-protected-resource", scope="mcp"`. A notification answers `202`. `GET` and `DELETE` answer `405` (no stream, no session) |
| `GET /.well-known/oauth-protected-resource` | RFC 9728: `resource` (the `/mcp` address), `authorization_servers` (the issuer, `https://<host>/nagare/kanban`) |
| `GET /.well-known/oauth-authorization-server`, `/.well-known/openid-configuration` | RFC 8414 / OpenID discovery: the endpoints below, `code_challenge_methods_supported: ["S256"]`, `token_endpoint_auth_methods_supported: ["none"]` |
| `POST /oauth/register` | RFC 7591 dynamic registration of a public client: `{client_name, redirect_uris (1–5, https or http on localhost)}` → `201 {client_id, ...}`. Clients nobody authorized are forgotten after 30 days; at most 500 |
| `GET /oauth/authorize` | The Nagare's own page (pt or en by `Accept-Language`): what the application wants, its return address, e-mail and password, Allow or Cancel. `response_type=code`, PKCE `S256` required; a client or return address that does not match shows the error on the page and never redirects |
| `POST /oauth/authorize` | The form: wrong password stays on the page (same throttle as `/auth/login`); allowed → `302` to the return address with `code` (ten minutes, single use), `state` and `iss`; cancelled → `error=access_denied` |
| `POST /oauth/token` | Form or JSON. `authorization_code` (with `code_verifier`) or `refresh_token` → `{access_token (1 hour), token_type: "Bearer", expires_in, refresh_token (30 days, rotated on each use), scope: "mcp"}`. A failed code exchange burns the code |

**As whom.** The access token is a Nagare token of the person who signed in, naming the
authorization (`grant`) and the audience (the `/mcp` address); `/mcp` accepts only such tokens
(a screen token gets `401`). The tools run as that person: `/mcp` hands the message to the same
`MCPServer` of `mcp/nagare_mcp.py`, whose REST calls come back into the app in-process, so the
role, the flags and every board rule apply.

**Gates.** The standalone Nagare only (IA16), the `mcp_server` flag (Business) and the Admin's
**MCP remoto** switch (Admin › IA), born off. `GET /mcp-remote` (master and administrators)
answers `{enabled, flag, url, grants[{id, client_name, user_name, user_email, created_at,
last_used_at}]}`; `PUT /mcp-remote {enabled}` switches it; `DELETE /mcp-remote/grants/{id}`
revokes one access. Off or revoked, `/mcp` and the refresh stop at once; an access token
already issued still reaches the REST API until its hour ends.

**The edge.** Behind the gateway the Nagare lives under `/nagare/kanban`, so the issuer has a path;
clients find the metadata through the `resource_metadata` address and the OpenID path
`/nagare/kanban/.well-known/openid-configuration`. The RFC 8414 root paths
(`/.well-known/oauth-authorization-server/nagare/kanban`, `/.well-known/oauth-protected-resource/nagare/kanban/mcp`)
are served too, when the edge forwards them to the Nagare.
An access proxy in front of the host (Cloudflare Access, an SSO gateway) must let `/nagare/kanban/mcp`,
`/nagare/kanban/oauth/*` and `/nagare/kanban/.well-known/*` through: the assistant's servers cannot sign in to it, and the
Nagare's own login protects these paths. Keep the edge from rewriting `Cache-Control` on `/nagare/kanban/oauth/token`
(it answers `no-store`).

## 14. Integration with the Pampufa platform

Phases N1–N3 (decisions NG1–NG17 in the vault). The Nagare is a separate system that the
platform reaches **only by API** (NG1): **the Pampufa calls, the Nagare answers back**
(NG10). Router `backend/app/routers/integration.py`, logic in
`backend/app/integration.py`, network access in `backend/app/pampufa.py`.

### 14.1 Who may call

| Routes | Caller |
|---|---|
| `POST /integration/providencias`, `GET /integration/providencias/{id}`, `POST /integration/providencias/{id}/resolved-at-origin`, `PUT /integration/projects/{source}/{external_id}`, `GET /integration/time`, `GET /integration/time/by-external` | `system` only: a platform **service token** (`sub: servico:<name>`, role `system` in the product) with `X-Produto`. Anyone else → `403 insufficient_role` |
| `GET /integration/overview`, `GET /integration/overview/metrics`, `GET /integration/people`, `GET /integration/product` | any role in the product (`read_boards_metrics`) |
| `GET /integration/products` | any valid token |
| `POST /integration/product/board` | `manage_cards` (master, administrator, editor, system) |
| `PUT /integration/product` | `master` / `administrator` (in practice `nagare.admin` of the product) |

All of them work in both modes; the product is the one of the request (§1.3).

### 14.2 Routes

| Method & path | Body | Answer |
|---|---|---|
| `POST /integration/providencias` | `{providencia_id, servico, tipo, titulo?, motivo?, url?, produto_nome?, responsavel?: {sub?, email?, nome?}, prazo?, classe_servico?, entidade?, entidade_id?}` | A `url` that is a case page of the product (`/grupo-sr/<product>/processos/<id>`), or `entidade: sa_caso` with `entidade_id`, links the card to that case. `201 {created: true, card}`; the same `providencia_id` again → `200 {created: false, card}` (idempotent, never a second card) |
| `GET /integration/providencias/{providencia_id}` | — | `{state, card}`; `state ∈ {open, resolved_at_origin, delivered, discarded}` |
| `POST /integration/providencias/{providencia_id}/resolved-at-origin` | `{em?, origem?, concluir?, comentario?}` | `{changed, state, card}` |
| `GET /integration/overview` | — | `{stages, delivered_window_days, products: [...]}` |
| `GET /integration/overview/metrics` | `?from=&to=` (days, inclusive; default the last 30 days) | `{products: [{product_id, delivered, on_time, late, wip, minutes, from, to}]}` — one row per linked product the caller can read, each the sum of its `GET /metrics/people` (§11.2) |
| `GET /integration/products` | — | `{items: [{id, role, project: {id, key, name} \| null, board: {id, name} \| null}]}` — the products the caller can open and the role held in each: on the local login `nagare` first, then every linked product the local role reaches (§1.3); through the Pampufa, the linked products where the token holds a role |
| `GET /integration/people` | — | `{source, people: [{id, name, email, sub, roles}]}` |
| `GET /integration/product` | — | `{product_id, link, history, projects_new_url}` |
| `POST /integration/product/board` | `{produto_nome?}` | Creates the product's project and `providencias` board now, without waiting for a providência (SR GJ 4.3: the team writes tasks first) — the same board the providências will land on. `201` with the `GET /integration/product` shape; `200` when it already existed (idempotent) |
| `PUT /integration/product` | `{project_id, board_id, motivo}` | `{product_id, link, history, projects_new_url, moved_cards}` |
| `PUT /integration/projects/{source}/{external_id}` | `{name, key (2–8 letters/digits), color?, status? (discovery\|active\|on_hold\|done\|cancelled), on_hold_reason?, client_name?, description?, started_at?, target_date?, url?, novo_url?}` | GJ-1: creates or updates the project another service keeps (the SR GJ's Projeto), found by `(source, external_id)` in the product; `cancelled` archives it. `url` is where a person opens it (`external_url`); `novo_url` is where "Novo projeto" goes in this product (`projects_new_url`). `{project_id, key}`; a key used by another project → `409 project_key_taken`. Retries are serialised by an advisory lock |
| `GET /integration/time` | `?from=&to=` (required) `&project_id=` and/or `&case_id=` (repeatable) `&limit=&offset=` (optional, §1.4) | GJ-4 billing: the hour entries of those projects, and (CONS-3) of the cards linked to those cases, in the period, oldest first, with the card and the person's `user_sub` (`{items: [entry as in §9.3 + user_sub], total, has_more, total_minutes}`); without `limit` every entry comes back and `total_minutes` is always the period's |
| `GET /integration/time/by-external` | `?source=` (required) `&from=&to=` | GJ-6, for the Financeiro reports: `{items: [{external_id, minutes}]}` — minutes logged on each project kept by `source`, keyed by the source's id |

`card` in the providência answers is a summary: `{id, key, title, board_id, column,
column_kind, delivered_at, archived, tags, assignee: {id, name, email, sub} | null,
url}`. A providência of another product answers `404 providencia_not_found`.

**A providência becomes a card** (NG8, NG12). The first providência of a product creates
its project (key from the product id: `sr-adv` → `SRADV`) and board (template
`providencias`) and links them to the product. The card lands in the board's first
column (Entrada) with `title` = `titulo` (else `motivo`, else `tipo`), the description
from `motivo` plus "Resolver em: `url`", tags `providencia`, `<servico>`, `<tipo>`,
`requester = servico`, `due_date = prazo`, `service_class = classe_servico` (default
`standard`), the assignee from `responsavel` (by Pampufa `sub`, then e-mail; created
without a password when new) and `custom_fields.pampufa = {providencia_id, servico,
tipo, url}`.

**Resolved at origin** (NG11). The cause vanished in the owning service: the card gets a
comment ("Resolvido na origem em <date> (<origem>). Confira e entregue o cartão...") and
the tag `resolvido-na-origem`, and the reference goes to `resolved_at_origin`. **The card
never moves by itself**: whoever owns it confirms and delivers it. Repeating the call, or
calling after the card closed, answers `changed: false`.

**A decision taken at origin** (PPLAT-593). The one exception: with `concluir: true` the card
only existed for someone to decide, and the decision was taken in the owning service. The card
gets `comentario` (what was decided, by whom and why) and is delivered from wherever it stands,
as an automatic move; `state` answers `delivered`. If the board does not let it go (project on
hold, a WIP limit that blocks), it is treated as resolved at origin, with `comentario` in the
comment. Delivered cards never come back: when the decision is undone, the Pampufa opens a new
providência with `anterior_id`, and its card is linked to the delivered one.

**Overview** — the PO's consolidated board. Every linked product's board read in five
stages — `entrada` (upstream), `a_fazer` (downstream queues before the first activity),
`fazendo` (activities), `aguardando` (queues after an activity), `entregue` (done) — one
lane per product with `counts`, `wip` per stage and its open cards plus those delivered
in the last 14 days, each card once. Sealed envelopes keep their content hidden. Read
only. `pampufa.gestor` (and the local `master`) see every product; anyone else, the
products where they hold a `nagare.*` role.

**People** — the assignee picker. In a platform product, the people with a `nagare.*`
role there, straight from the Pampufa (`GET {NAGARE_PAMPUFA_URL}/api/v1/integracao/
nagare/pessoas?produto=` with the Nagare's service credential; mirrored for 60 seconds),
each given a Nagare user so they can be assigned before ever opening the Nagare
(`source: "pampufa"`). On the standalone Nagare, its own active users
(`source: "local"`).

### 14.3 The webhook back to the Pampufa

A card that stands for a providência tells the Pampufa when it closes. The notification
is written to `webhook_outbox` **in the same transaction** as the change (it exists if
and only if the change does) and a background task posts it with the Nagare's service
credential (`NAGARE_PAMPUFA_CLIENTE_ID` / `NAGARE_PAMPUFA_CLIENTE_SEGREDO`) to:

```
POST {NAGARE_PAMPUFA_URL}/api/v1/integracao/nagare/eventos
```

| `evento` | When | Payload (besides `evento` and `product_id`) |
|---|---|---|
| `cartao.entregue` | The card enters the delivery column (`POST /cards/{id}/move`) | `providencia_id, cartao_id, cartao_chave, resolvido_na_origem, em` |
| `cartao.arquivado` | The card is archived (`DELETE /cards/{id}` or `PATCH archived: true`): the providência is discarded | same as above |
| `cartao.reaberto` | A new card was opened from a cancelled one (`POST /cards/{id}/reopen`): the Pampufa records a new providência, with the id given here | `providencia_id` (the cancelled one), `nova_providencia_id, cartao_id, cartao_chave, cartao_url, cartao_anterior_chave, contexto, por, em` |
| `cartao.movido` | A flow swap recreated the card on the new board (§14.4) | `providencia_id, cartao_id, cartao_chave, cartao_url, cartao_anterior_chave, em` |

When the card was cancelled with a reason, `cartao.arquivado` also carries `cancelado: {motivo,
motivo_nome, nota, por: {sub, nome}}` (PPLAT-568). The event keeps its name so that an older Pampufa
still discards the providência.

The other way round, `POST /integration/providencias/{id}/cancel {motivo, motivo_nome, nota, por}`
cancels the card of a providência cancelled in the Pampufa: idempotent, never refuses (`changed:
false` for a card delivered or already out) and sends no webhook back. `POST
/integration/providencias` also takes `prazo_judicial`, and `anterior_id` with `contexto` when the
providência continues a cancelled one.

Delivery rounds run every **`NAGARE_WEBHOOK_INTERVALO`** seconds (default 5), up to 50
notifications per round. A notification the Pampufa does not accept is retried with
backoff (5s, doubling, at most 10 minutes) until it is confirmed; `attempts` and
`last_error` stay on the row. The loop runs only when `NAGARE_PAMPUFA_URL` is set.
Since NGK-133 these rows belong to the product's `pampufa` outbound subscription
(§17.7); the body and the sender are the same.

**`card_url`** — the link the Pampufa shows for a card (`card.url` above, and
`cartao_url` in `cartao.movido`): the card's own page, by its key (24/11/2026, §9):

- a platform product's card, with `NAGARE_URL_TELAS` set:
  `{NAGARE_URL_TELAS}/{product}/tarefas/cartao/{key}` (the Tarefas module);
- a platform product's card without it: `{NAGARE_URL_PUBLICA}/{product}/card/{key}`;
- a standalone card: `{NAGARE_URL_PUBLICA}/card/{key}`.

Links sent before in the old form (`.../quadro/{board_id}?cartao={card_id}`,
`.../board/{board_id}?cartao={card_id}`) still open the card's drawer.

### 14.4 A new flow is a new project (NG14)

`PUT /integration/product {project_id, board_id, motivo}` links another project and
board of the same product (`404` otherwise) in place of the current ones. The board must
be an active operational board (`409 board_not_linkable`) and not the one already linked
(`409 already_linked`). Every open card (not delivered, not archived) of the old board is
**recreated in the new board's first column**, keeping its providência (and queuing a
`cartao.movido`); the old card gets a comment with the reason and is archived; the old
board becomes **read-only** (`read_only: true`, every write `409 board_read_only`) while
its history and metrics stay. Each link and unlink is kept in `history`
(`{action: linked | unlinked, reason, moved_cards, at, by}`).

### 14.5 Configuration

| Variable | Default | Purpose |
|---|---|---|
| `NAGARE_PAMPUFA_URL` | empty (standalone) | Base URL of the `pampufa` service; turns the integration on |
| `NAGARE_PAMPUFA_EMISSOR` | `pampufa` | Expected token issuer |
| `NAGARE_PAMPUFA_JWKS_URL` | `${NAGARE_PAMPUFA_URL}/.well-known/jwks.json` | Where the public keys are |
| `NAGARE_PAMPUFA_CLIENTE_ID` / `NAGARE_PAMPUFA_CLIENTE_SEGREDO` | `nagare` / empty | The Nagare's service credential at the Pampufa (webhook, people) |
| `NAGARE_WEBHOOK_INTERVALO` | `5` | Seconds between webhook rounds |
| `NAGARE_SLE_INTERVALO` | `600` | Seconds between the "passed the SLE" rounds of the bell (§16) |
| `NAGARE_AVISOS_LIDOS_DIAS` | `30` | Days a read notice is kept before the cleanup deletes it (§16, NGK-130) |
| `NAGARE_AVISOS_LIMPEZA_INTERVALO` | `3600` | Seconds between the rounds of that cleanup |
| `NAGARE_AGENDA_INTERVALO` | `60` | Seconds between the rounds of the Reports' schedules (§15.3) |
| `NAGARE_SAUDE_PREVISAO_INTERVALO` | `1800` | Seconds between the rounds of the projects' forecast health (§22, NGK-151) |
| `NAGARE_SAUDE_PREVISAO_HORA` | `2` | Hour, in the product's time zone, from which each day's forecast health runs |
| `NAGARE_URL_TELAS` | empty | The platform's screens (`.../grupo-sr`), for `card_url` |
| `NAGARE_URL_SENHAS` | empty | The suite's password vault (`/nagare/vault/`): `passwords_url` in `GET /auth/me`, only for a local sign-in that manages users, while the vault is switched on |
| `NAGARE_SUITE` | empty | The Nagare tools installed on the same origin (`ci=/nagare/ci/,decisions=/nagare/decisions/,release=/nagare/release/,home=/nagare/`), listed by `GET /suite` |
| `NAGARE_URL_PUBLICA` | `http://127.0.0.1:8770/nagare/kanban` | The standalone Nagare, `/nagare/kanban` included, for `card_url` |

`.env.example` has the development values.

---

## 15. Reports (standalone)

Router `backend/app/routers/reports.py`, templates in `backend/app/reports/modelos.py` (the
wave 4 extras in `reports/extras.py`, the catalogue joined in `reports/catalogo.py`), the
Document in `reports/documento.py`, the spreadsheet in `reports/planilha.py` (wave 1 of the
Reports plan, 24/11/2026). **Standalone Nagare only** (decision R4): a Pampufa token
answers `403 standalone_only`. Every route needs the `reports` flag (Business) and the
`read_reports` capability (every role, R21); the portfolio also needs `reports_portfolio`
(Enterprise). A local master with `X-Produto` reads that product's reports. The screen is
`/nagare/kanban/reports` (`/nagare/kanban/reports/<template>`).

| Method & path | Query | Answer |
|---|---|---|
| `GET /reports/templates` | — | `{items: [{id, code, title, description, scope, flag, admin_only, issuable, schedulable, available}]}` — the catalogue in the caller's language; `available` is whether the template's flag is effective and the caller's role opens it (`admin_only`: master and administrators only); `schedulable` is false for what can be issued but never scheduled (REP-19) |
| `GET /reports/{template}` | the common query below | The report, live, as a **Document** |
| `GET /reports/{template}/export` | `format=xlsx\|csv\|json` (default `xlsx`; `json` is the Document itself, NGK-137) + the common query | The same Document as a file, `Content-Disposition: attachment; filename="rep-01-<scope>-<first day>.xlsx"` |

**Common query.** `period` = `week` (default), `month` or `custom`; `date` = a day inside
the week or month (default: the last **complete** week or month); `from` / `to` for
`custom` (default: the 30 days ending today; at most 400 days); and the scope:
`board_id`, `project_id`, or `project_ids` (comma-separated). Wave 4 adds `column_id` (a
column of the board) and, for the free card list (REP-07) only, `client`, `service_class`,
`tag`, `date_field` and `fields`; the Document's `params` echoes `column_id` and the ones given.
The impact report (REP-19, NGK-206) takes `board_ids` (comma-separated, up to 20),
`change_date` (`YYYY-MM-DD`) and `bulk_threshold` (0 to 10000, default 10).
Weeks run Monday to Sunday and months are calendar months, in the product's time zone (R22). Every report compares
with the **previous period**: the week or month before, or an interval of the same
length.

**Templates** (`TEMPLATES`):

| `id` | Code | Scope | Flag | What it reads |
|---|---|---|---|---|
| `delivery_review` | REP-01 | `board_id` (required) | `reports` | A board's week or month against the previous one: deliveries and pace, due dates and aging, blockers, classes of service, Little's Law |
| `project_status` | REP-02 | `project_id` (required, the id) | `reports` | Delivered and remaining, risks (blocked and aging cards), hours logged |
| `hours` | REP-03 | `project_ids` (optional; none = every project) | `reports` | Hours by client and by project against the previous period — the basis for billing |
| `portfolio` | REP-04 | none | `reports_portfolio` | Every product the caller opens (`GET /integration/products`), side by side: throughput and trend, lead time, WIP, aging, blocked |
| `risks` | REP-05 | `board_id` (required) | `reports` | Blocker causes by weight, blocked time, cards blocked now, recurring causes |
| `waiting` | REP-11 | `board_id` (required) | `reports` | Time in each column, flow efficiency, the column that holds the flow most |
| `forecast_review` | REP-09 | `board_id` (required) | `reports` | Registered forecasts against the real deliveries: hit rate at 85%, the forecasts open in the period, calibration per level (§15.2) |
| `policy_exceptions` | REP-13 | `board_id` (required) | `reports` | Cards that passed a WIP limit (expedite, or any card under `wip_policy: signal`), `allow_rework` switched on or off, WIP limit changes, class-of-service changes — only what happened after `ng_0008` (R14); since NGK-159 (`ng_0024`) also the moves that left a column without ticking all its exit criteria |
| `demand_capacity` | REP-08 | `board_id` (required) | `reports` | Wave 4: arrivals (cards entering the flow) against deliveries week by week and the stock (arrived, not delivered) at the end of each week; the mix by demand type and class of service; the failure demand share; KPIs against the previous period |
| `fixed_dates` | REP-10 | `board_id` (required) | `reports` | Wave 4: fixed-date cards delivered in the period on time or late (late = delivered after the end of the due day in the product's time zone), by client (the card's SR Adv client, else its project's) and by project, the late ones, and the open fixed-date cards overdue or due in the next 14 days at the end of the period |
| `late_cards` | REP-06 | `board_id` (required) | `reports` | Wave 4, for the retrospective: the cards delivered in the period with a lead time above the 85th percentile of the period's deliveries (with fewer than 5 deliveries, above the board's SLE, said in a note; no SLE, no list), each with its lead time, the days in each column of the flow (all visits) and its blockers |
| `people_focus` | REP-15 | `board_id` (required) | `reports` | Wave 4, **master and administrators only** (R16; others get `403 report_admin_only` and the catalogue shows it `available: false`): per person, in alphabetical order, the hours logged on the board's cards, the cards worked (assigned while in progress, or with hours) and how many cards at the same time (average and maximum of the cards in progress assigned to them at the end of each day, the assignee read from the card's history). Focus and overload, never a ranking |
| `card_list` | REP-07 | scope `cards`: `board_id` optional (none = every operational board) | `reports` | Wave 4, **read live only** (never issued nor scheduled: `400 report_not_issuable`): the cards created (`date_field=created`, default) or delivered (`date_field=delivered`) in the period, filtered by `board_id`, `project_id`, `client` (the card's SR Adv client, else its project's), `service_class`, `tag` and `column_id`; `fields` chooses the table columns (`card`, `board`, `column`, `project`, `client`, `service_class`, `demand_type`, `card_type`, `assignee`, `tags`, `created`, `committed`, `delivered`, `due_date`, `lead_time`, `age`, `blocked`; unknown keys are ignored, none = the default set). At most 2000 rows (a note says how many were left out). Saved filters: `preferences.saved_card_lists` (§4) |
| `kmm_evolution` | REP-12 | `board_id` (required) | `reports` | Wave 4 (decision R38): the board's KMM level **recalculated** month by month for the 12 months ending with the month the period ends in — at the end of each month, `compute_kmm` over the 90 days before it, as the Metrics would have shown it then (the workspace counts are today's) — with the overall readiness, the practices met, and the practices met or lost from one month to the next; months before the board (or its first card) existed are marked so. About 1 s for 12 months on the 245-card seeded board |
| `homologation_acceptance` | REP-14 | `board_id` (required) + `column_id` (optional: the homologation column; default the column right before the delivery column) | `reports` | Wave 4 (decision R37): the cards that were in the homologation column during the period, as they stood at its end — time there, **accepted** (left it into the delivery column), **returned** (sent back from the homologation column as a rework, DV6, or — for older data — some card of the product carries the tag `reteste:<card key>`, case ignored, the way the acceptance kit records a rejection; the *Returns (reason)* column gives the rework categories; a card returned and later accepted, or returned and still there, counts in both), **still waiting** (still in the column), or moved to another column; KPIs against the previous period and the median days to acceptance |
| `impact` | REP-19 | scope `boards`: `board_ids` (required, up to 20) + `change_date` and `bulk_threshold` (optional) | `impact_report` | NGK-206 (decisões RI1–RI8): §11.3's impact report as a Document, for the case studies — summary (deliveries counted, SLE met from the commitment, system lead time p85, throughput after the change or in the period, WIP, failure demand), before and after the change date (cards per week; per board when there are several), how long it takes (system and customer lead time p50, p85, mean), where the work waits (mean days per column and share of the time), the WIP at the end and **what was left out** (the bulk minutes, the rule and the threshold in use). No previous period (`previous: null`), no card or person named. Issued yes, **scheduled never** (`400 report_not_schedulable`) |
| `delivery_dora` | REP-16 | `board_id` (required) | `devops_delivery_metrics` | F3 DevOps (NGK-135): the DORA metrics with their level against the previous period, the customer lead time from idea to production split by phase, the flow by card type, batch size and the wait for publication, deploy against release (flags) and the production deploys of the period (§17.15); with `devops_failure_demand` (F4), the change failure by class of service and card type and the incidents (§17.17) |

**The Document** (`FORMAT_VERSION` 1) is the one JSON the screen draws and the
spreadsheet reads, so the numbers are the same in both:

```json
{"template": "delivery_review", "code": "REP-01", "title": "...", "subtitle": "...",
 "format_version": 1, "product_id": "nagare",
 "params": {"period": "week", "from": "2026-11-16", "to": "2026-11-22",
            "board_id": "...", "project_id": null, "project_ids": null},
 "period": {"kind": "week", "from": "2026-11-16", "to": "2026-11-22", "label": "...", "timezone": "UTC"},
 "previous": {"from": "2026-11-09", "to": "2026-11-15", "label": "..."},
 "generated_at": "2026-11-25T12:00:00Z",
 "scope": {"board": {"id": "...", "name": "...", "sle_days": 14, "sle_percentile": 85}},
 "sections": [{"id": "...", "title": "...", "description": null, "blocks": ["..."]}]}
```

Blocks: `kpis` (`items: [{key, label, value, unit, previous, trend_pct, higher_is_better,
low_confidence, hint}]`), `table` (`title, columns: [{key, label, unit}], rows, empty`),
`bars` (`title, unit, items: [{label, value, note?}], empty`) and `note` (`tone, text`).
Units are machine keys: `days`, `percent`, `count`, `cards/week`, `hours`, `ratio`,
`date`, `datetime`, `text`, `card` (a `card` cell is `{key, title}`). Labels and texts come
in the caller's language (§4.1).

**Export** (decision R17, `openpyxl`): `xlsx` has one sheet per section (the header —
title, period, previous period, generation time — on top, numbers kept as numbers);
`csv` is UTF-8 with BOM and follows the caller's language — in pt-BR `;` between fields
and `,` decimals, as a Brazilian Excel expects. An unknown `format` is
`422 validation_error`.

**Errors.** Unknown template → `400 report_unknown`; bad `period` → `400 report_bad_period`
(also an interval over 400 days); a date that is not `YYYY-MM-DD` → `400 report_bad_date`;
a missing scope → `400 report_board_required` / `report_project_required`; a project of
another product → `404 project_not_found` (also when none of the `project_ids` is
known); a board of another product → `404 board_not_found`; `reports_portfolio` off for the portfolio →
`403 feature_disabled` / `plan_upgrade_required`; an `admin_only` template (REP-15) read by
anyone but a master or an administrator → `403 report_admin_only` (also when issuing or
scheduling it, and a schedule whose owner lost the role skips its run with that code);
issuing or scheduling the free card list → `400 report_not_issuable`; scheduling REP-19 →
`400 report_not_schedulable`; a REP-19 `bulk_threshold` outside 0..10000 →
`400 report_bad_bulk_threshold` and a `change_date` outside the period → `400 invalid_change_date`; a bad REP-07 filter
(`service_class`, `date_field`) → `400 report_bad_filter`; a `column_id` not on the board →
`404 column_not_found`; REP-14 on a board with no column before the delivery column and no
`column_id` → `400 report_column_required`.

### 15.1 Issued reports and client links (wave 2, 25/11/2026)

Rules in `backend/app/reports/emitidos.py`, tables `report_issues` and `report_links`
(`ng_0009`). Same router, same guards (standalone only, `reports` flag), plus two
capabilities: `issue_reports` (issue; also registers forecasts, §15.2) and `share_reports`
(client links), both for master and administrator (R21). Screens: `/nagare/kanban/reports/issued`
and `/nagare/kanban/reports/issued/<id>`; the client page is `/nagare/kanban/r/<token>`.

| Method & path | Body / query | Answer |
|---|---|---|
| `POST /reports/issued` | `{template, period, date?, from?, to?, board_id?, project_id?, project_ids?, column_id?}` (`project_ids` a list or comma-separated) — the live report's parameters | `201` the issued report **with** its frozen `document`; `issue_reports` |
| `GET /reports/issued` | `template?`, `limit` (1–200, default 50), `offset` | `{items: [...], total, has_more}` newest first, without the Document |
| `GET /reports/issued/{id}` | — | The issued report with `document` and `links` (`links` only for `share_reports`; empty otherwise) |
| `GET /reports/issued/{id}/export` | `format=xlsx\|csv\|json` | The frozen Document as a spreadsheet, labelled in the language it was issued in |
| `POST /reports/issued/{id}/links` | `{days?}` (1–90, default **7**, R19) | `201` the link with `token` and `path` (`/r/<token>`) — **the only time the token is shown**; `share_reports` |
| `DELETE /reports/issued/{id}/links/{link_id}` | — | The link with `revoked_at` set (idempotent); `share_reports` |

An issued report: `{id, product_id, template, code, title, subtitle, params, period: {kind,
from, to, label}, format_version, locale, issued_at, issued_by: {id, name}, shareable,
active_links, document?, links?}`. It keeps the whole Document (not the query): reopened
any day later it shows the same numbers. A link: `{id, issue_id, projects: [{id, name}],
expires_at, created_at, created_by, revoked_at, revoked_by, access_count, last_access_at,
state}` with `state` = `active`, `expired` or `revoked`.

**Who can be shared (R6, R18).** Only issued `project_status` (REP-02, tied to its project)
and `hours` (REP-03) **filtered by projects** (tied to those projects). Otherwise
`409 report_link_not_allowed` / `409 report_link_needs_projects`. The token is 32 random
bytes (URL-safe); the database keeps only its SHA-256.

**The public page** — `GET /public/reports/{token}`, **no sign-in, no `X-Produto`** (the
product comes from the link; the product's plan must still include `reports`):
`{document, issued_at, issued_by_name, expires_at, locale}`. Each call counts one access.
Unknown token → `404 report_link_not_found`; revoked → `410 report_link_revoked`; expired →
`410 report_link_expired`; more than 60 calls a minute from one IP → `429 too_many_requests`
(in memory, per process; behind a proxy that hides the client, as the home staging on
Docker Desktop, the limit is shared by everyone). Answers carry `X-Robots-Tag: noindex,
nofollow`, `Cache-Control: no-store` and `Referrer-Policy: no-referrer`; so does the SPA
page at `/nagare/kanban/r/<token>`.

Other errors: an issued report of another product or unknown → `404 report_issue_not_found`;
a link of another issued report → `404 report_link_not_found`; `days` out of range →
`422 validation_error`.

### 15.2 Registered forecasts and REP-09 (wave 2, 25/11/2026)

Router `backend/app/routers/forecasts.py`, table `forecast_records` (`ng_0009`), the check in
`backend/app/reports/previsoes.py`. Standalone only, `reports` flag.

| Method & path | Body / query | Answer |
|---|---|---|
| `POST /forecasts/records` | `{board_id, project_id?, question: when\|how_many, backlog_size?, days?, sample_weeks?}` — the Monte Carlo panel's question | `201 {id, board_id, project_id, question, params, percentiles, dates, start_date, target_date, low_confidence, created_by, created_at, sentence}`; `issue_reports` and the `monte_carlo` flag. The server recomputes the forecast with the panel's own function and seed, so what is kept is what the panel showed |
| `GET /forecasts/records` | `board_id?`, `project_id?`, `limit`, `offset` | `{items, total, has_more}` newest first; `read_reports` |

**REP-09 `forecast_review`** (scope `board_id`, flag `reports`) checks each record against the
deliveries made after it (the project's only, when the record names one), at every
confidence level it gave: `when` is met at a level when the N-th delivery came on or before
that level's date, missed once the date passed (product time zone); `how_many` is met when
the deliveries reach that level's quantity by the end of the target day, missed when the day
ends short. The 85% level is the promise. Sections: hit rate (registered, decided, met, hit
rate at 85% and still open, against the previous period), the forecasts open in the period,
and the calibration table (hit rate per level, every forecast up to the end of the period).

### 15.3 Schedules (wave 3, NGK-121, 29/11/2026)

Router `backend/app/routers/reports.py`, table `report_schedules` and column
`report_issues.schedule_id` (`ng_0011`), the round in `backend/app/reports/agenda.py`.
Standalone only, `reports` flag. Decisions R25, R32 and R33 of the Reports plan.

| Method & path | Body | Answer |
|---|---|---|
| `GET /reports/schedules` | — | `{items: [{id, template, code, params, cadence, weekday, day, hour, active, owner, next_run_at, last_run_at, last_issue_id, last_error, created_at}]}`; `read_reports`. Each person sees their own; masters and administrators see every schedule of the product |
| `POST /reports/schedules` | `{template, cadence: weekly\|monthly, weekday? (0 = Monday, default 0), day? (1–28, default 1), hour? (0–23, default 8), board_id?, project_id?, project_ids?, column_id?}` | `201` the schedule (`column_id` kept in `params`, wave 4); `issue_reports`. The report is built once with this scope first: a scope it cannot open (REP-02 without a project) is refused with the report's own `400` |
| `PATCH /reports/schedules/{id}` | `{active?, cadence?, weekday?, day?, hour?}` | The schedule. The owner changes anything; a master or administrator who is not the owner only pauses or resumes (`403 report_schedule_not_yours`). A new time, or resuming, sets the next run in the future (the runs missed while paused are not issued) |
| `DELETE /reports/schedules/{id}` | — | `204`; the owner only (`403 report_schedule_not_yours`). The reports it issued stay |

Someone else's schedule is `404 report_schedule_not_found` for whoever does not manage the
workspace. A background round every **`NAGARE_AGENDA_INTERVALO`** seconds (default 60)
issues each due schedule **as its owner** (their product, role and language): the previous
closed period (`week`: Monday to Sunday; `month`: the whole month) in the product's time
zone, an issued report with `schedule_id`, and a `report_scheduled` notice in the owner's
bell linking to it. A schedule missed while the Nagare was down is issued **once** when it
comes back, for the most recent missed run only. If the owner can no longer issue, or the
plan turned the report off, the run is skipped and the reason stays in `last_error`.
`next_run_at` is moved before issuing, by a conditional update, so a run is never issued
twice.

---

## 16. Notifications: the standalone bell

Router `backend/app/routers/notifications.py`, table `notifications` (`ng_0008`; decision
R23 of the Reports plan, 24/11/2026). **Standalone Nagare only**: inside the Pampufa the
platform's own bell does the job, and a Pampufa token answers `403 standalone_only`. Any
local identity reads and marks **its own** notices; no flag.

| Method & path | Query | Answer |
|---|---|---|
| `GET /notifications` | `limit` (1–100, default 30), `offset`, `state` (`unread` \| `read`, NGK-130) | `{items: [{id, product_id, kind, title, body, link, created_at, read_at}], total, has_more, unread, unread_by_kind}` — newest first; `state=unread` only the unread ones (what the bell shows), `state=read` only the read ones, the most recently read first ("Ver lidos"); without `state`, all of them as before. `total` follows the filter; `unread` and `unread_by_kind` (`{kind: n}`) count every unread notice, whatever the page or the filter; another `state` → `422` |
| `POST /notifications/{id}/read` | — | The notice, with `read_at` set (idempotent); another person's or unknown id → `404 notification_not_found` |
| `POST /notifications/read-all` | — | `{ok: true, marked}` |

**Read notices (NGK-130, decisions R43–R45 of the Reports plan, 30/11/2026).** The bell
lists only the unread notices: reading one (its link or its "mark as read") or marking all
takes them out of the list; the read ones stay reachable through "Ver lidos" (only to look
at: there is no way back to unread). A background round (every
`NAGARE_AVISOS_LIMPEZA_INTERVALO` seconds, default 3600) **deletes the notices read more than
`NAGARE_AVISOS_LIDOS_DIAS` days ago** (default 30), of every kind
(`avisos.purge_read`). An unread notice is never deleted, and there is no limit on the
number of notices per person.

Notices are written in the caller's transaction. Since NGK-126 (29/11/2026, decisions
R26–R31 of the Reports plan, module `backend/app/avisos.py`) these kinds exist, **only for
cards of operational boards of the standalone Nagare** (product `nagare`; the Pampufa
products' boards never notify):

| `kind` | When | Who gets it |
|---|---|---|
| `card_blocked` | `POST /cards/{id}/block` | The assignee; with none (or an inactive one), every active master and administrator. Never the person who blocked |
| `card_over_sle` | A background round (every `NAGARE_SLE_INTERVALO` seconds, default 600) finds a committed, undelivered, non-archived card whose age since its first commitment (`committed_at`, NGK-132) passed the board's `sle_days` | As above. Once per card (table `card_sle_notices`, `ng_0010`); the cards already past the SLE when `ng_0010` ran were marked without a notice |
| `project_resumed` | A project leaves `on_hold` with cards past the SLE (§23) | The project's owner and every active master and administrator, one notice with the list |
| `wip_exceeded` | A write passes a column, group or flow WIP maximum under `wip_policy: signal` (NGK-132) | The board's active masters and administrators plus the assignee; never the person who moved. Once per episode (the limit went from within to over) |
| `comment_mention` | `POST /cards/{id}/comments` with `mentions: [user ids]` | Each listed active person whose `@Name` is in the comment's text; never the author |
| `report_scheduled` | A report schedule issued its report (§15.3) | The schedule's owner; the menu's Reports item counts these |
| `project_forecast_red` | The project's forecast health turned red (§22, NGK-151) | The project's owner and the active masters and administrators. Once per entry into red |

`title` and `body` are written in the recipient's language (their choice, else the local
login's default); `link` is the card's page (`/card/<key>`, under `/nagare/kanban`), or the issued
report (`/reports/issued/<id>`) for `report_scheduled`.

---

## 17. DevOps integration (F1, NGK-133, 06/12/2026)

Router `backend/app/routers/devops.py`, package `backend/app/devops/` (`canonical.py`,
`adapters.py`, `core.py`, `rules.py`, `outbound.py`), migration `ng_0013`. The plan is
`plano-integracao-devops.md` (§3, §4, §7, §8) in the Obsidian vault. The Nagare only
**sees and manages the flow**: it never runs a deploy, and it keeps no credential of the
tools (what it holds was made here: the integration token and secret).

**Flags** (category `devops`, plan Team): `devops_events` — ingestion, integrations,
environments, the Delivery tab, the board badges, event rules, proposals and readiness;
`devops_outbound` — the outbound subscriptions. Both are on in the standalone Nagare and
**off in every Pampufa product** until the product switches them on (`off_in_products`,
DV11). Off → `403 feature_disabled` and no `delivery` on the cards.

**Who may.** Integrations, environments (writes), event rules, the readiness column and
subscriptions: capability `manage_boards` (master, administrator). The Delivery tab, the
badges, the environments list and the rules list: whoever reads the board. Accepting or
dismissing a proposal: whoever may move the card (the move runs through the usual
`move_card`, so every board rule holds).

### 17.1 Integrations and tokens

| Method & path | Body | Answer |
|---|---|---|
| `GET /integrations` | — | `[Integration]` (never the token or the secret) |
| `POST /integrations` | `{name, source, scopes?, env_map?}` | `201 {integration, token, secret}` — shown **once** |
| `PATCH /integrations/{id}` | `{name?, scopes?, env_map?, is_active?}` | `Integration` |
| `POST /integrations/{id}/rotate` | — | `{integration, token, secret}`; the old pair stops working |
| `DELETE /integrations/{id}` | — | `{ok: true}` (revoked: `is_active=false`, `revoked_at`) |

`source`: `github`, `gitlab`, `azure_devops`, `bitbucket`, `generic` or `cli`, and since
the F2 `jenkins`, `argocd`, `flux`, `tekton` and `spinnaker` (§17.14), and since the F3
`launchdarkly`, `unleash` and `openfeature` (§17.16), and since the F4 `pagerduty`,
`opsgenie`, `sentry`, `alertmanager` (§17.17), `dependabot`, `snyk`, `trivy` and `codeql`
(§17.18). `scopes`:
`events:write`, `readiness:read` (both by default). `env_map` translates the tool's
environment names to the product's keys (`{"production": "prod"}`). `Integration` =
`{id, product_id, name, source, scopes, env_map, token_prefix, hook_url, is_active,
created_at, last_event_at, events_total, revoked_at}`. The token (`ngi_…`) is kept only as
a SHA-256 digest; 600 requests a minute per integration (`429 rate_limited`).

### 17.2 Environments

`GET /environments` (in pipeline order) · `POST /environments` `{key, name, position?,
is_production?, url?}` → `201` · `PATCH /environments/{id}` · `DELETE /environments/{id}`.
`key` is lowercase (`hml`, `prod`), unique per product (`409 environment_key_taken`).

### 17.3 Sending events

| Method & path | Auth | Answer |
|---|---|---|
| `POST /events` | `Authorization: Bearer ngi_…` (`events:write`) | `202 {results}` |
| `POST /hooks/{integration_id}/{source}` | the tool's own signature (below) | `202 {results}` |
| `GET /events/last-deployment?environment=&service=` | token (`events:write`) | `{deployment: {id, environment, service, version, commit, result, deployed_at, actor, url, cards} \| null}` — the last good deploy, for the CLI's `--cards auto` |

A token call has no person to take the language from: `Accept-Language` decides the
language of its texts (`pt…` → Portuguese, otherwise English; the CLI sends `pt-BR`).
A change without a PR number (a commit straight to the main branch) is named by its
commit, from `content.commit` or, when it looks like a SHA, the subject id.

`POST /events` takes a CloudEvent 1.0 (structured JSON, `application/cloudevents+json` or
`application/json`), the binary mode (`ce-*` headers, the body is `data`) or a batch
(`application/cloudevents-batch+json` or a JSON list, at most 100); the body is at most
1 MB (`413 payload_too_large`). One result per event:
`{id, result: accepted|duplicate|unlinked|rejected, reason, cards, moved, proposed}`.
An event is kept once per `source` + `id` (repeating is safe). Card keys come from the
`nagarecardkeys` extension or are read in the branch, title, body and commit messages.

Types read (CDEvents, any `.x.y.z` version suffix): `branch.created`, `change.created`,
`change.merged`, `change.abandoned`, `change.reviewed`, `pipelinerun.started`,
`pipelinerun.finished`, `service.deployed`, `service.upgraded`, `service.rolledback`,
`incident.detected`, `incident.resolved`, and `dev.nagare.ext.*` (linked only).
Extensions: `nagarecardkeys`, `nagareproduct`, `nagareactor`, `nagareactorkind`
(`human` | `agent` | `bot`).

**Native webhooks** (the URL is the integration's `hook_url`; the path's `source` must be
the integration's): GitHub `X-Hub-Signature-256`, Bitbucket `X-Hub-Signature(-256)` (HMAC-SHA256
of the body with the secret); GitLab `X-Gitlab-Token` = the secret; Azure DevOps Basic auth
whose password is the secret (or `X-Nagare-Token`); `generic` (a CloudEvent) is signed
`X-Nagare-Signature-256: sha256=HMAC(secret, "<X-Nagare-Timestamp>.<body>")`, the timestamp
within 5 minutes. A wrong signature → `401 invalid_signature`.

The raw payload is cleared after **`NAGARE_DEVOPS_RETENCAO_DIAS`** days (default 90); the
summary the Nagare uses stays.

### 17.4 The card: Delivery tab, badges, proposals

- `GET /cards/{id or key}/delivery` → `{environments: [{key, name, is_production, url,
  since, version, result}], links: [{id, kind, external_id, title, url, state,
  environment, first_seen_at, last_event_at}], timeline: [{id, time, type, kind, title,
  url, actor, actor_kind, integration}], proposals: [Proposal]}`.
- `GET /boards/{id}/view` and `GET /cards/{id}` carry `delivery: {environments: [{key,
  name, since, is_production, version}], proposal: Proposal | null}` per card (only the
  environments with a good deploy; `null` without data or with the flag off).
- `GET /cards/{id}/proposals` → the open proposals. `Proposal` = `{id, card_id, card_key,
  to_column_id, to_column_name, kind: forward|rework|wait_slot, state, reason, event_type,
  created_at}`.
- `POST /proposals/{id}/accept` `{rework_category?, rework_reason?, policy_checked?}` → the move result
  (as `POST /cards/{id}/move`), under the person's name, the movement noting the event.
  `rework` needs a category and a reason (`400 rework_reason_required`); `wait_slot` is
  made by the server (`409 proposal_waits_slot`); a closed one → `409 proposal_closed`.
- `POST /proposals/{id}/dismiss` → `{ok: true}`.

### 17.5 Event rules

`GET /boards/{id}/event-rules` · `POST /boards/{id}/event-rules` `{trigger, column_id,
mode: propose|auto, environment_key?, branch?, is_active?, position?}` → `201` ·
`PATCH /event-rules/{id}` · `DELETE /event-rules/{id}` ·
`POST /boards/{id}/event-rules/suggested` (adds the plan's suggestions the board lacks;
running it again adds nothing) · `PUT /boards/{id}/ready-column` `{column_id | null}`.

Triggers: `branch_created`, `change_opened`, `change_merged`, `pipeline_succeeded`,
`pipeline_failed`, `deployment_succeeded`, `deployment_failed`. For each linked card the
**first** active matching rule of its board (by `position`) applies:

- `propose` (the default): an open proposal, the "ready to pull" badge;
- `auto`: the move, by the system identity, through `move_card` — roles, the flow lock,
  forward only and the WIP policy hold. Under `wip_policy: block` a full column turns it
  into a `wait_slot` proposal, and the server makes that move when a slot opens;
- a rule whose column is **behind** the card only ever proposes a `rework` (DV3), and only
  for a failure (`pipeline_failed`, `deployment_failed`); a progress event for a card
  already past the column — a fix merged while the card is in homologation — does nothing
  (DV19);
- moving a card past a proposal's column makes the proposal `obsolete`.

### 17.6 Readiness

`GET /readiness?cards=KEY-1,KEY-2` or `?deployment=<id>` — with a token (`readiness:read`)
or a person who reads the board → `{ready, cards: [{key, column, accepted, blocked,
open_rework, linked_incidents, sle: {age_days, sle_days, breached}}], reasons}`.
"Accepted" = the card reached (or passed) the board's `ready_column_id`, or its delivery
column when none was chosen. The Nagare only answers; the pipeline decides.

### 17.7 Outbound subscriptions (`devops_outbound`)

`GET /subscriptions` · `POST /subscriptions` `{name, url, format, event_types?, filters?}`
→ `201 {subscription, secret}` (a secret only for `cloudevents`) · `PATCH` · `DELETE` ·
`POST /subscriptions/{id}/test` → `{ok, status, error}` (sends `dev.nagare.ping`).
`format`: `cloudevents`, `slack`, `teams` (Adaptive Card), `google_chat`; `filters`:
`{board_id, project_id, service_class}`; `event_types` empty = all of them.
`Subscription` = `{id, name, url, format, event_types, filters, is_active, system,
created_at, last_delivery_at, last_error, pending}`.

Events the Nagare publishes: `dev.nagare.card.committed`, `.moved`, `.blocked`,
`.unblocked`, `.reworked`, `.accepted`, `.delivered`, `.updated`, `dev.nagare.wip.exceeded`,
`dev.nagare.sle.breached` and, from the F5, `dev.nagare.flow.degraded` (§17.19) — each written to the outbox in the same transaction as the
change, a structured CloudEvent whose `data` has `card` (with `url`), `from`, `to`,
`actor` and a human `summary`. CloudEvents deliveries carry `X-Nagare-Event`,
`X-Nagare-Delivery`, `X-Nagare-Timestamp` and
`X-Nagare-Signature-256: sha256=HMAC(secret, "<timestamp>.<body>")`. A background round
(every `NAGARE_WEBHOOK_INTERVALO` seconds, with or without the Pampufa) posts them,
retrying with backoff (at most one hour); an event nobody accepted for three days is
dropped and `last_error` says why.

`dev.nagare.card.updated` (NCI-115) says that the title, class of service, size, due date, cost of
delay, archived state or the number of cards waiting for the card changed without a move; `data` has
`card` and `column`. It goes only to subscriptions that name it: an empty `event_types` does not
include it. The `card` of every event also carries `size`, `due_date`, `committed_at`, `archived`,
`cod_value`, `cod_urgency`, `cod_weekly`, `waiting` (open dependencies on it) and `board.sle_days`;
`from`, `to` and `column` carry `wip_max`.

**The Pampufa bridge** is the product's `pampufa` subscription (`system: true`, read only):
created by `ng_0013` for every linked product and on first need; its body, credential and
retries are those of §14.3, unchanged.

### 17.8 The CLI

`devops/nagare.py` (standard library only): `event git`, `event deploy --env --version
--cards auto|KEYS --result`, `event pipeline`, `event send --file`, `readiness KEYS`
(exit 0 ready, 1 not) and, since the F2, `pr-status` (§17.11). Variables `NAGARE_URL` and
`NAGARE_TOKEN`. See [devops/README.md](../devops/README.md).

### 17.9 CI actions and the nagare-relay (F1b, NGK-141, 07/12/2026)

Nothing here adds a route: the actions and the relay only call `POST /events`,
`GET /events/last-deployment` and `GET /readiness` with an integration token
(`events:write`, `readiness:read`). The Nagare stays passive (DV8).

**CI actions** — thin wrappers of the CLI, in `devops/`, each with its README: a GitHub
Action (`devops/github`, composite), a GitLab CI component (`devops/gitlab/templates`), an
Azure Pipelines task (`NagareKanban@0`, `devops/azure/task`, Node handler with no npm
dependency) and step template (`devops/azure/nagare-step.yml`), a Bitbucket pipe (the
`nagare-devops` image) and a Jenkins shared-library step (`devops/jenkins/vars/nagare.groovy`).
Each one puts its inputs in `NAGARE_*` variables and runs `devops/nagare_ci.py`, which builds
the CLI command line: `NAGARE_COMMAND` (`git`, `deploy`, `pipeline`, `send`, `readiness`),
`NAGARE_ENV`, `NAGARE_VERSION`, `NAGARE_SERVICE`, `NAGARE_RESULT`, `NAGARE_CARDS`,
`NAGARE_SINCE`, `NAGARE_PIPELINE`, `NAGARE_STATUS`, `NAGARE_OUTCOME`, `NAGARE_RUN_ID`,
`NAGARE_BRANCH`, `NAGARE_LINK`, `NAGARE_FILE`, `NAGARE_DEPLOYMENT`, `NAGARE_REPO`,
`NAGARE_ACTOR_KIND`, `NAGARE_INSECURE`, `NAGARE_DRY_RUN`, `NAGARE_JSON`, `NAGARE_ARGS`.
Without a branch, link or run id it takes the CI's own (GitHub, GitLab, Azure, Bitbucket,
Jenkins variables). An event the Nagare did not get is a warning and the step passes
(`NAGARE_FAIL_ON_ERROR=true` to fail it); readiness "no" fails the step unless
`NAGARE_FAIL_ON_NOT_READY=false`. Outputs `ready` and `exit-code` (GitHub `GITHUB_OUTPUT`,
Azure output variables `NAGARE_READY`/`NAGARE_EXIT_CODE`, any file in `NAGARE_OUTPUT`).

**Image** `ghcr.io/phkolbe/nagare-devops:X.Y.Z` (`devops/Dockerfile`, workflow
`devops-imagem.yml` on the tag `devops-vX.Y.Z`): the CLI, `nagare_ci.py` and the relay.
Without arguments it is the actions' entry point (the Bitbucket pipe); `relay …` runs the
relay; anything else goes to the CLI. Jenkins and Azure download the two files from the
same tag (or a mirror).

**nagare-relay** (`devops/relay/nagare_relay.py`, standard library, Python 3.10+) runs
inside the integrator's network:

- **receive** (`RELAY_LISTEN`): `POST /jenkins` (Notification plugin JSON →
  `pipelinerun.started`/`.finished`), `POST /alertmanager` (webhook v4 →
  `incident.detected`/`.resolved`, cards from the `nagare_cards` label or annotation),
  `POST /events` (a CloudEvent or a batch), `POST /hooks/<source>` (F4: any tool's native
  JSON, sent as a `dev.nagare.ext.native` event that the Nagare translates, §17.18; only
  the headers the translators read go along), `GET /healthz`. Token `RELAY_INBOUND_TOKEN`
  (Bearer, `X-Relay-Token` or `?token=`), required off the loopback; body ≤ 1 MB;
  `202 {queued}`, `503 queue_full`.
- **read** (`RELAY_GITHUB_REPOS` + `GITHUB_TOKEN`, `RELAY_GITLAB_PROJECTS` +
  `GITLAB_TOKEN`): pull requests / merge requests (`change.created`, `.merged`,
  `.abandoned`), workflow runs / pipelines (`pipelinerun.started`, `.finished`) and
  deployments (`service.deployed`, with the commits since the environment's last good
  deploy, asked to `GET /events/last-deployment` when the relay has no history). One cursor
  per repository and resource; the first read starts now (`RELAY_BACKFILL_HOURS`). The
  tool's token never leaves the relay.
- **queue**: one file per event under `<RELAY_DATA>/queue`, sent in batches of ≤ 100
  (`application/cloudevents-batch+json`). Network, 408, 429 and 5xx → kept and retried with
  growing backoff (`RELAY_BACKOFF_BASE` × 2ⁿ up to `RELAY_BACKOFF_MAX`, honouring
  `Retry-After`); 401/403 → kept; any other 4xx → the batch goes one by one and only the
  event refused on its own moves to `dead/` with the reason, as does a `rejected` result.
  Every event id is fixed (`github/<repo>/pr/<n>/merged`, `jenkins/<job>#<n>/finished`,
  `alertmanager/<fingerprint>/<startsAt>/detected`), so resending is safe.
- **HTTPS only** to the Nagare (`http://` is refused except on the loopback). Secrets come
  only from the environment; a config file holding a token is refused.

Commands: `run`, `flush` (exit 1 if the queue did not empty), `poll`, `status`, `check`.

### 17.10 F2: where the developer waits (NGK-134, 07/12/2026)

Router `backend/app/routers/devops_f2.py`, modules `backend/app/devops/waits.py`,
`feedback.py` and `unlinked.py`, migration `ng_0014` (tables `devops_waits`,
`devops_work_items`, `card_dependencies`; columns `boards.wait_*_hours`,
`blockers.origin`, `devops_events.link_key`). Plan `plano-integracao-devops.md` §6
(DVO-04 to DVO-08).

**Flags** (category `devops`, `off_in_products` like the F1): `devops_dev_feedback` (Team)
— CI time, waits that block, wait limits, `pr-status`; `devops_unlinked_work` (Business) —
the No card box; `devops_dependencies` (Enterprise) — dependencies and the portfolio's
dependency map. Off → `403 feature_disabled`.

**Waits become blockers (DVO-06).** An event names a wait on the cards it links to:

| Wait | Opens on | Resolves on | Category | Default limit |
|---|---|---|---|---|
| `pipeline` | `pipelinerun.finished` with `failure`/`error` (per pipeline name and branch) | the same pipeline finishing `success` | `pipeline` | 4 h |
| `review` | `change.created` (not `draft`) | `change.reviewed`, `.merged`, `.abandoned` of the same PR | `review` | 24 h |
| `approval` | `dev.nagare.ext.approval.requested` | `.granted` or `.rejected` | `approval` | 24 h |
| `dependency` | a declared dependency (§17.13) | the PR merged, the deploy out, the card delivered | `dependency` | at once, only once the card is committed |

Rules (Paulo, 07/12/2026): limits are wall-clock hours, per board, and `null` turns a kind
off (the wait shows, never blocks). A wait past its limit becomes a blocker (`origin:
"devops"`, the category above) that **counts from the start of the wait**. One blocker at
a time: a card already blocked (by hand or by another wait) queues the wait, which takes
over when the blocker ends, counting from that end — never twice, and a manual blocker is
never touched. The resolving event closes the blocker by itself (the `unblocked` event
and the outbound `dev.nagare.card.unblocked` as usual). Unblocking an automatic blocker by
hand releases its wait: it does not block again (the next wait does). Delivered cards get
no blockers. A background round every `NAGARE_DEVOPS_ESPERAS_INTERVALO` seconds (default
300) promotes the waits whose limit passed.

| Method & path | Answer |
|---|---|
| `GET /cards/{id}/waits` | `[{id, kind, subject, title, url, state: open\|resolved\|released, started_at, resolved_at, seconds, limit_hours, blocking, blocker_id, dependency_id}]` |
| `GET /boards/{id}/wait-limits` | `{board_id, pipeline_hours, review_hours, approval_hours, defaults}` |
| `PUT /boards/{id}/wait-limits` | body `{pipeline_hours, review_hours, approval_hours}` (1–720 or `null`), `manage_boards`; the new limits apply at once |

The card's `blockers[]` carry `origin` (`"devops"` or `null`) and, for an automatic one,
`wait: {kind, subject, title, url, started_at}`. Blocker categories gain `pipeline`,
`review` and `approval`.

**CI time on the card (DVO-04).** `GET /cards/{id}/ci` → `{pipeline_seconds, red_seconds,
red_now, runs_total, reruns, flaky, runs}`: wall-clock time with a pipeline running
(the union of the runs, `pipelinerun.started` to `.finished`, or `content.started_at`),
time in the red (the union of the pipeline waits), reruns (`content.attempt` − 1, plus
further runs of the same pipeline on one commit), flaky (a pipeline that failed then
passed on one commit, plus the names a `testsuiterun` or pipeline event lists in
`content.flaky`) and the last 20 runs. `GET /boards/{id}/metrics/flow-efficiency` adds
`meta.pipeline_days`, `meta.pipeline_share_of_touch_pct` and `per_card[].pipeline_days`:
the "pipeline" slice is CI time **inside the touch time** — it stays work, so the
efficiency does not change.

### 17.11 F2: the card's flow inside the PR (DVO-05)

`GET /pr-status?cards=KEY-1,KEY-2` — with a token (`readiness:read`) or a person →
`{cards: [{key, found, title, url, board, column, service_class, committed, delivered,
age_days, sle_days, sle_percentile, sle_pct, sle_level, blocked, blocker: {reason,
category, since, automatic} | null, waits}], note}`. `sle_level`: `on_track`, `watch`,
`at_risk`, `breached`, `met`, `not_committed` or `unknown`.

The CLI step `python nagare.py pr-status` finds the CI (GitHub Actions, GitLab CI, Azure
Pipelines, Bitbucket Pipelines), the PR and its keys (branch, title, description, last
commit; or `--cards`), and writes **one comment** on the PR, updated on every run (a
`<!-- nagare:pr-status -->` marker), with each card's column, class, age, % of the SLE
and blocker. `--modo check` writes an informative status instead (a GitHub check run with
conclusion `neutral`; GitLab commit status `success`; Azure PR status `notApplicable`;
Bitbucket build status `SUCCESSFUL`); `--modo stdout` only prints. It uses the pipeline's
own token: `GITHUB_TOKEN`, `GITLAB_TOKEN`, `SYSTEM_ACCESSTOKEN` or `BITBUCKET_TOKEN`. It is
**always neutral**: it never fails the PR and exits 0 even when the Nagare or the tool
does not answer (a warning on stderr).

### 17.12 F2: work without a card (DVO-07)

Every PR, branch and deploy the tools tell about becomes a work item; the ones no card
names are the **No card** box (the last 30 days, or still open).

| Method & path | Body | Answer |
|---|---|---|
| `GET /unlinked-work?board_id=&ignored=&days=` | — | `{items, pending, by_kind, days, coverage: {with_card, total, pct}, wip}` |
| `GET /unlinked-work/count` | — | `{pending}` (the board bar's "N without a card") |
| `POST /unlinked-work/{id}/link` | `{card_id}` or `{card_key}` | `{item, events}`; the item's events join the card (links, waits) |
| `POST /unlinked-work/{id}/card` | `{board_id, title?}` | `201 {item, card, events}`; the card lands in the board's first column (Backlog) |
| `POST /unlinked-work/{id}/ignore` · `/restore` | — | the item (`manage_cards`); ignored items leave the box and the coverage |

Item = `{id, kind: pr|branch|deployment, external_id, title, url, repository, state,
environment, actor, first_seen_at, last_event_at, events, card_id, card_key, resolution:
null|linked|carded|ignored, resolved_at}`. `wip` (with `board_id`) = `{board_id,
board_name, cards_in_progress, open_prs_without_card, real, declared, over}`: the real WIP
is the cards past the commitment point plus the open PRs without a card, against the
board's limit (or the sum of its columns' limits).

### 17.13 F2: dependencies (DVO-08)

| Method & path | Body | Answer |
|---|---|---|
| `GET /cards/{id}/dependencies` | — | `{depends_on: [Dependency], blocking: [Dependency]}` |
| `POST /cards/{id}/dependencies` | `{kind: card\|pr\|deployment, card_key?, repository?, number?, environment?, service?, version?, url?, label?}` | `201 Dependency`; `409 dependency_exists`, `400 dependency_self` |
| `POST /dependencies/{id}/resolve` | — | `Dependency` (by hand) |
| `DELETE /dependencies/{id}` | — | `{ok: true}` |
| `GET /dependencies?state=open\|resolved\|all` | — | the product's dependencies |

`card` needs `card_key` (a card of any board of the product), `pr` needs `repository` and
`number`, `deployment` needs `environment` (and optionally `service`, `version`). A
dependency resolves by itself when the PR is merged (`change.merged` with that number and
repository), the deploy goes out (`service.deployed` success in that environment, of that
service and version, after the dependency was declared) or the other card is delivered.
While open on a committed card it is a `dependency` blocker; before the commitment point it
only shows. The portfolio report (REP-04) gains the section `dependencies`: the
board-to-board map (open, resolved in the period, average wait) and the open ones.

### 17.14 F2: Jenkins, Argo CD, Flux, Tekton and Spinnaker

`POST /hooks/{integration_id}/{source}` for the new sources, checked by
`X-Nagare-Token: <secret>` (Flux may sign instead: `X-Signature: sha256=HMAC(secret,
body)`, the `generic-hmac` provider). The card keys come from the branch and commit
messages, or from an explicit list:

| Source | What it sends | Becomes | Card keys |
|---|---|---|---|
| `jenkins` | the Notification plugin JSON (`{name, build: {number, phase, status, full_url, scm, parameters}}`) | `pipelinerun.started`/`.finished` (`UNSTABLE` → failure, `ABORTED` → cancel) | parameter `NAGARE_CARDS` |
| `argocd` | Argo CD Notifications: `{"app": {{toJson .app}}}` or the flat `{app, phase, revision, finishedAt, environment, version, cards, url}` | `service.deployed` on `Succeeded`, `Failed`, `Error` | annotation `nagare.dev/cards`; environment from the label `nagare.dev/environment` or the namespace |
| `flux` | notification-controller events of a `Kustomization` or `HelmRelease` | `service.deployed` (`ReconciliationSucceeded`, `Install/Upgrade/TestSucceeded`; `severity: error` → failure) | Alert `eventMetadata`: `cards`, `environment`, `version` |
| `tekton` | Tekton CloudEvents `dev.tekton.event.pipelinerun\|taskrun.started\|successful\|failed.v1`, binary or structured | `pipelinerun.started`/`.finished` | annotation `nagare.dev/cards` or param `cards` |
| `spinnaker` | Echo webhook `orca:pipeline:starting\|complete\|failed` | a deploy when the trigger parameters have `environment`, otherwise a pipeline run | parameter `cards` |

Tekton's own CDEvents (`dev.cdevents.*`) may go to `POST /events` or to the tekton hook
as they are.

### 17.15 F3: delivery and DORA (NGK-135, 09/12/2026)

Router `backend/app/routers/devops_f3.py`, engine `backend/app/flow/delivery.py`, report
`backend/app/reports/entrega.py` (REP-16), migration `ng_0015` (column
`cards.release_note`; integration sources `launchdarkly`, `unleash`, `openfeature`; rule
trigger `feature_released`). Plan `plano-integracao-devops.md` §6 (DVO-09 to DVO-13).

**Flag** `devops_delivery_metrics` (Business, category `devops`, off in the products like
the F1). Off → `403 feature_disabled`. Rules (Paulo, 09/12/2026):

- **Production** is the environment with the production mark (`environments.is_production`).
  Without one the DORA metrics stay empty and the panel says so.
- **Change lead time** runs from the card's first commit to its first good production
  deploy; without a commit, from the PR opening; without one, from the merge.
- **A failed change** is a production deploy that failed, one rolled back (a
  `rolledback` deploy, or a flag `rolledback` before the next good deploy) or one that a
  card of it came back from (a rework after the deploy, before the card's next production
  deploy). Recovery runs from the failure to the next good deploy of the same environment
  and service (or to the rollback).
- **Deployment rework rate** = deploys carrying a defect, a failure demand or an expedite
  card, over all production deploys with cards. It has no DORA level yet.
- **End to end** comes from the events, with the board's columns as fallback.
- **Released** = a flag served on to 100% or to a targeted audience in production; a
  partial rollout only shows on the card.

`GET /boards/{id}/metrics/delivery?from=&to=&project_id=&service_class=&segment=`
(`read_boards_metrics`) → the period against the one before it:

| Key | What |
|---|---|
| `dora.kpis[]` | `{key, label, value, unit, sample_size, low_confidence, level, level_label, previous, …}` for `deployment_frequency` (per week; `count`, `deploy_days`), `change_lead_time` (days; `p85`, `starts: {commit, pr, merge}`), `change_failure_rate` (%; `failed`, `by_reason: {failure, rolledback, rework}`), `recovery_time` (hours; `p85`, `unrecovered`), `deployment_rework_rate` (%; `rework`). `level`: `elite`, `high`, `medium`, `low` (State of DevOps 2023/2024) |
| `dora.unlinked_production_deploys` | production deploys of the product with no card (left out) |
| `end_to_end` | `{phases: [{key: discovery\|build\|wait\|validation\|release, label, p50, p85, mean, sample_size, share_pct, from_events, previous}], total, delivered, in_production}` |
| `by_type[]` | per card type: `{key, label, count, share_pct, p50, p85, mean, phases}` |
| `batch` | cards per production deploy (`size`, `max`, `rows`), the wait in the publication column (`wait_column`, `wait`, `waits`), batch × lead time (`points`, `correlation`, `reading`) |
| `release` | deploy → release: `{p50, p85, mean, sample_size, released: [...], waiting: [...]}` |
| `deployments[]` | the window's production deploys: `{id, deployed_at, environment, service, version, result, failed, failure_reason, recovered_at, rework, cards}` |

Below 8 observations a value carries `low_confidence: true`. The phase boundaries:
discovery = created → commitment; build → the merge (or entering the column of the active
`change_merged` rule); waiting for publication → the first deploy outside production (or
leaving that column); validation → the first good production deploy (or the delivery);
release → the flag released.

**The card's two dates (DVO-11).** `GET /cards/{id}/delivery` gains `dates:
{production_at, released_at, flag_state, deploy_to_release_days, first_change_at,
change_lead_time_days}`. A `feature_released` event rule (per environment, `propose` or
`auto`) moves the card when the flag is released — for instance to Done, so the delivery
date is the release and not the deploy. A partial rollout does not fire it.

**Deploys and release notes (DVO-12).**

| Method & path | Auth | Answer |
|---|---|---|
| `GET /deployments?environment=&service=&result=&from=&to=&limit=&offset=` | token `readiness:read` or a person; flag `devops_events` | page `{items: [{id, environment, service, version, commit, result, deployed_at, actor, url, cards}], total, limit, offset}`, newest first |
| `GET /deployments/{id}/release-notes?format=json\|markdown` | same; flag `devops_delivery_metrics` | `markdown` → `text/markdown`; `json` → `{deployment, markdown, groups}` |

The notes group the deploy's cards by card type and project, one line per card:
`- **KEY** release note or title (class, client)`. The card field `release_note` (up to
2000 characters, `PATCH /cards/{id}`) replaces the title. Nagare does not publish them.

**Forecast to production (DVO-13).** `GET /boards/{id}/metrics/forecast?question=when&
backlog_size=N&to_production=true` adds `production: {levels: [{confidence, days, date}],
publication: {p50, p85, mean, sample_size, low_confidence, values}, has_production,
pending, pending_oldest_days}`: each trial draws the weeks to finish the N items from the
weekly throughput, then a publication time for each item from the board's history
(delivery → first good production deploy, or the release; zero when the deploy came first).

### 17.16 F3: feature flags (DVO-11)

Canonical event: `dev.nagare.ext.feature.released.0.2.0` (and `.rolledback.0.2.0`) with
`subject.content = {flag, environment, outcome: released|partial|rolledback, percentage,
audience, title, description, url, card_keys, provider}`. A lower-case flag key counts
(`ngk-12-checkout` names NGK-12). The card link `feature_flag` is per environment
(`<environment>:<flag>`) with the state `released`, `partial` or `rolledback`.

| Source | What it sends | Auth | Becomes |
|---|---|---|---|
| `launchdarkly` | the audit-log webhook (`kind: "flag"`, `currentVersion`, `previousVersion`) | `X-LD-Signature`: hex HMAC-SHA256 of the body with the secret | one event per environment that changed: fallthrough on at 100% → released; a rule or target serving on → released with `audience`; a partial rollout → partial; turned off after on → rolledback |
| `unleash` | the webhook addon (`feature-environment-enabled\|disabled`, `feature-strategy-add\|update`, legacy `feature-updated`) | `Authorization: <secret>` (or `Bearer`), or `X-Nagare-Token` | enabled → released; disabled → rolledback; `flexibleRollout` < 100 → partial; constraints, segments, `userWithId` → audience |
| `openfeature` | one object or a list (up to 100): `{flag, environment, state: on\|off\|partial\|released\|rolledback, percentage, audience, provider, title, description, url, card_keys, actor, time, id}` | `X-Nagare-Token`, or the generic signature | as given; a resend of the same item is a duplicate |

The CLI sends the same: `nagare event feature --flag --env --state released|partial|rolledback
[--percentage] [--audience] [--cards]`. The relay reads flagd files or URLs
(`"read": {"flagd": [{environment, path|url}]}`) and sends only the changes (the first
read records the state). CLI `event deploy` and `event git` send the commit author time
(`content.commits[].timestamp`); `event deploy` gains `--time`, `--event-id` and
`--commit` (the deployed commit, default `HEAD`), so history reloads carry the right commit
and do not duplicate. `nagare notes --deployment <id>|--env <env> [--format markdown|json]
[--out FILE]` prints a deploy's release notes.

**MCP**: `get_delivery_metrics`, `list_deployments`, `get_release_notes`,
`forecast_to_production` (read only), and `update_card` takes `release_note`. REP-16
(`delivery_dora`) goes through the report tools.

### 17.17 F4: failure tied to its cause (NGK-136, 10/12/2026, DVO-14)

Router `backend/app/routers/devops_f4.py`, engines `backend/app/devops/failure.py`,
`security.py` and `demand.py`, migration `ng_0016` (tables `devops_project_settings`,
`incidents`, `incident_changes`, `security_findings`; integration sources `pagerduty`,
`opsgenie`, `sentry`, `alertmanager`, `dependabot`, `snyk`, `trivy`, `codeql`). Plan
`plano-integracao-devops.md` §6 and §10d; decisions `decisoes-nagare.md` §15.

**Flag** `devops_failure_demand` (Business, category `devops`, off in the products like the
F1). Off → `403 feature_disabled`; the incident events are still recorded on the timeline.
Rules (Paulo, 10/12/2026):

- An incident (`dev.cdevents.incident.detected` / `.resolved`) becomes a **failure demand
  card** (class `expedite`, type `failure`, on top of the column) once per incident (same
  source + id). A repeat updates it (the worst severity stays); a reopening after the card
  was delivered is a new occurrence with a new card.
- **What becomes a card is the project's setting** (below): by default an incident in a
  production environment or with no environment; a minimum severity is optional.
- **Project**: the one most of the active deploy's cards belong to; without cards, the
  product's default project. The card is born in the project's board (the one chosen, else
  the board with most of the project's cards) in the chosen column (default: the first,
  Backlog).
- **Active deploy**: the last good deploy at or before the detection in the incident's
  environment (no environment: the production ones), the same service preferred.
- **Recent changes** are the cards that deploy carried, plus the cards the incident names
  (`nagarecardkeys`). It is a mechanical list, not an analysis: a person confirms the cause
  (`confirmed`) or dismisses it (`dismissed`). Never "suspects".
- **Change failure**: an incident tied to a production deploy counts as that deploy failing
  as soon as it opens (`failure_reason: incident` in the Delivery panel, precedence over
  rework only); it leaves the count when every recent change is dismissed.
- **Recovery** closes at the tool's `resolved` (which proposes moving the card to the
  delivery column); if the card is delivered first, the delivery counts.

**Severity** is canonical: `critical`, `high`, `medium`, `low`, `info`. The translators map
P1–P5, SEV1–SEV5, `fatal`, `error`, `warning`, `moderate`... (unknown → `high`).

| Method & path | Auth | Answer |
|---|---|---|
| `GET /incidents?state=open\|resolved&project_id=&since=&limit=&offset=` | person | page `{items, total, has_more}`, newest first |
| `GET /incidents/{id}` | person | the incident (below) |
| `POST /incidents/{id}/changes/{card}` `{decision: confirmed\|dismissed\|recent}` | write on the failure card (or, without one, on the change) | the incident; the change's history records `incident_cause` |

The incident: `{id, source, external_id, title, url, severity, environment, service, state,
detected_at, resolved_at, recovered_at, recovery_hours, project_id, card: {id, key, title},
skipped, deployment: {id, environment, service, version, commit, deployed_at,
is_production}, changes: [{card_id, card_key, title, board_id, origin: deployment|named,
state: recent|confirmed|dismissed, decided_at, decided_by}], counts_as_failure}`. `skipped`
says why no card: `disabled`, `environment`, `severity`, `no_project`, `no_board`,
`resolved_only`. `{card}` takes the id or the key.

`GET /cards/{id}/delivery` gains `incident` (the incident of a failure card) and
`recent_change_of` (the incidents the card is a recent change of). `GET
/boards/{id}/metrics/delivery` gains `change_failure_rate.by_reason.incident`,
`change_failure_rate.by_class[]` and `.by_type[]` (`{key, label, changes, failed, rate,
recovery_hours}` per class of service and card type of the deploys' cards) and
`failure_demand` (`{incidents, open, with_card, tied_to_deploy, confirmed_cause,
all_dismissed, recovery_hours, recovery_p85_hours, recovered, by_severity, items}`, `null`
without incidents). REP-16 gains the section `change_failure`.

**Project settings** (both F4 flags; `manage_boards` to change):

| Method & path | Answer |
|---|---|
| `GET /devops/project-settings` | `{items: [setting], default_project_id, default_security_map, severities}`, one per active project |
| `PUT /devops/project-settings/{project_id}` | the setting; only the fields given change |

The setting: `{project_id, project_key, project_name, is_default, failure_enabled,
failure_board_id, failure_column_id, failure_environments (null = production ones),
failure_without_environment, failure_min_severity, security_enabled, security_board_id,
security_column_id, repositories: ["owner/repo"], security_map: {severity: {service_class,
days, card}}, configured, updated_at}`. One default project per product. An unknown
environment key → `400 environment_unknown`; a board or column of another product →
`400`.

**Incident sources** (`POST /hooks/{integration}/{source}`):

| Source | What it sends | Auth | Becomes |
|---|---|---|---|
| `pagerduty` | V3 webhook (`event.event_type` `incident.triggered\|reopened\|priority_updated\|resolved`) | `X-PagerDuty-Signature: v1=<hex HMAC-SHA256>` (one per secret while rotating) | detected / resolved; the priority (else the urgency) is the severity, the service the service |
| `opsgenie` | Webhook integration (`action` `Create\|UpdatePriority\|Close`) | `X-Nagare-Token`, `Authorization: Bearer` or Basic password | environment and service from the details or the tags `env:`/`service:` |
| `sentry` | integration webhooks (`Sentry-Hook-Resource`: `issue`, `event_alert`, `metric_alert`) | `Sentry-Hook-Signature` (HMAC-SHA256 with the client secret) | issue created/unresolved → detected, resolved/archived → resolved; the Sentry project is the service |
| `alertmanager` | Alertmanager webhook v4, also Grafana's contact point | `Authorization: Bearer <secret>`, Basic or `X-Nagare-Token` | each `firing` alert detected, `resolved` resolved; labels `environment`/`env`, `service`/`job`, `severity`, `nagare_cards` (same ids as the relay) |

### 17.18 F4: security as demand (DVO-15)

**Flag** `devops_security_demand` (Enterprise, category `devops`, off in the products).
Rules (Paulo, 10/12/2026):

- A finding (`dev.nagare.ext.vulnerability.found`) becomes a card in the Backlog of the
  project that lists the repository (`repositories` in its setting; else the default
  project), with the class and deadline of its severity, **once**: the same finding is the
  same CVE in the same package and repository, whatever tool reported it (without a CVE,
  the rule and file: a code finding).
- The **severity map** is per project; default critical = expedite in 2 days, high = fixed
  date in 7 (the card's due date), medium = standard in 30, low = standard in 90, info no
  deadline. Each severity says whether it becomes a card: by default low and info only count.
- **Fixed** (`.fixed`, or a scan that no longer lists it) or **dismissed** (`.dismissed`)
  by every tool that reported it proposes moving the card to the delivery column. Reported
  again after that: a new exposure with its own clock.
- **Fix SLA** read as the SLE: from the finding to the fix (or the card's delivery,
  whichever first) against the days of its severity.

Canonical events: `dev.nagare.ext.vulnerability.found|fixed|dismissed.0.2.0` with
`subject.content = {title, description, repository: {id}, identifier, package,
package_version, fixed_version, rule, file, severity, url, scanner, target}`; and
`dev.nagare.ext.vulnerability.scanned.0.2.0` (`{repository, target, scanner, present:
[{identifier, package, rule, file}]}`): the tool's open findings of that repository and
target that the scan did not list again are fixed.

| Method & path | Auth | Answer |
|---|---|---|
| `GET /security/findings?state=&severity=&project_id=&board_id=&limit=&offset=` | person | page `{items, total, has_more}`, newest first |
| `GET /security/findings/{id}` | person | the finding |
| `GET /boards/{id}/metrics/security?from=&to=&project_id=` | `read_boards_metrics` | the fix SLA per severity |

The finding: `{id, key, identifier, package, repository, rule, file, title, url, severity,
state: open|fixed|dismissed, tools, found_at, fixed_at, closed_at, project_id,
service_class, card, sla: {days, age_days, percent, breached, due_at}}`. The SLA:
`{from, to, by_severity: [{severity, sla_days, found, closed, in_sla, open, overdue,
in_sla_rate, p50_days, p85_days}], found, closed, in_sla, in_sla_rate, open, overdue,
open_items (top 20 nearest to or past the deadline), small_sample}`. `GET
/cards/{id}/delivery` gains `finding`. The card link is `vulnerability` (external id = the
finding key).

| Source | What it sends | Auth | Becomes |
|---|---|---|---|
| `dependabot` | `dependabot_alert` (created, reopened, reintroduced, fixed, dismissed...) | `X-Hub-Signature-256` | CVE (else GHSA) + package + repository; also through a `github` integration |
| `codeql` | `code_scanning_alert` (any SARIF tool on code scanning) | `X-Hub-Signature-256` | rule + file + repository; `security_severity_level` (else error/warning/note) is the severity |
| `snyk` | `project_snapshot` (`newIssues`, `removedIssues`; vulnerabilities only) | `X-Hub-Signature` | new → found, removed → fixed; the repository from the Snyk project name `owner/repo:manifest` |
| `trivy` | the JSON report (`trivy … --format json`) posted by a CI step | `Authorization: Bearer <secret>` or `X-Nagare-Token` | each vulnerability found, and the report is one scan of its target; repository from `X-Nagare-Repository`, `Metadata.RepoURL` or the artifact name |

**The native wrapper.** `POST /events` accepts `dev.nagare.ext.native` with the extension
`nagarenative=<source>` and `data: {headers, body}`: the Nagare translates `body` with the
same translator as the webhook. The relay (`/hooks/<source>`) and the CLI (`event native`)
use it, so the translators live in one place. An unknown source is rejected.

**CLI**: `nagare event incident --id --state detected|resolved [--env --service --severity
--title --cards --url --time]`, `nagare event vulnerability --state found|fixed|dismissed
(--id|--rule) [--package --repo-name --file --severity --scanner --cards]`, `nagare event
native --tool <source> --file report.json [--header Name:value] [--repo-name owner/repo]`.

**MCP**: `list_incidents`, `list_security_findings`, `get_security_sla` (read only) and
`decide_incident_change` (a person decides: the agent asks first); `list_card_delivery`
carries `incident`, `recent_change_of` and `finding`.
### 17.19 F5: the flow's intelligence (NGK-137, 10/12/2026)

Router `backend/app/routers/devops_f5.py`; engines `backend/app/flow/agents.py` (DVO-17),
`backend/app/flow/process.py` (DVO-18) and `backend/app/flow/xmr.py` (DVO-19); the patterns
in `backend/app/devops/agents.py`; the warnings in `backend/app/devops/degraded.py`.
Migration `ng_0017`: column `product_settings.devops_settings` (JSON) and the commits'
co-authors filled in from the raw payloads still kept. Plan `plano-integracao-devops.md` §6.
The audit trail (DVO-16) is §17.20.

**Flags** `devops_ai_agents` and `devops_flow_insights` (Business, category `devops`, off in
the products like the other DevOps flags). Off → `403 feature_disabled`. All three panels
take the Metrics filters (`from`, `to`, `project_id`, `service_class`, `segment`) and need
`read_boards_metrics`.

**AI agents in the flow (DVO-17).** Every code change of the board's cards (a PR, or a
commit merged without one) is `human`, `agent` or `bot`. The first rule that matches wins:
the actor's login matches an agent login → agent; a commit's `Co-Authored-By` matches an
agent co-author → agent; the event says `nagareactorkind: agent` → agent; the login
matches a bot login or the event says `bot` → bot; anything else → human. Reviews
(`change.reviewed`) are not authorship: they count in the review load. The ingestion keeps
each commit's co-authors (`summary.commits[].coauthors`), since the message kept is cut
at 300 characters and the trailer sits at its end. The classification happens when the
panel is read, so changing a pattern reclassifies the history.

| Method & path | Auth | Answer |
|---|---|---|
| `GET /boards/{id}/metrics/ai-agents` | `read_boards_metrics`; `devops_ai_agents` | see below |
| `GET /devops/agent-patterns` | `read_boards_metrics`; `devops_ai_agents` | `{coauthors, agent_logins, bot_logins, defaults, is_default}` |
| `PUT /devops/agent-patterns` | `manage_boards` | body `{coauthors, agent_logins, bot_logins}` (up to 50 each, 100 characters) |
| `DELETE /devops/agent-patterns` | `manage_boards` | back to the Nagare's defaults |

Defaults (Paulo, 10/12/2026): co-authors `Claude`, `Copilot`, `Cursor`, `Devin`, `Codex`,
`Aider`, `Gemini` (a whole word of the trailer's name or e-mail); agent logins
`claude[bot]`, `copilot-swe-agent[bot]`, `devin-ai-integration[bot]`, `cursor[bot]`,
`codex[bot]`; bot logins `dependabot[bot]`, `renovate[bot]`, `github-actions[bot]`, `*[bot]`
(a login matches whole; `*` is any run of characters). The standalone Nagare keeps its own
in the `product_settings` row `nagare`.

| Key | What |
|---|---|
| `changes` | the changes first seen in the period: `{total, by_kind: {human, agent, bot}, by_type: {pr, commit}, agent_share, weekly: [{week, human, agent, bot}]}` |
| `groups[]` | `agent` (only agents' code), `human` (only people's), `mixed` (both): `{key, wip, delivered, lead_time_days: {p50, p85, sample_size, low_confidence}, rework_rate, reworked}`. Bots do not decide the group |
| `delivered`, `delivered_without_code` | cards delivered in the period, and those with no code linked (or only a bot's) |
| `review_load` | `{agent: {...}, human: {...}, share_of_human_reviews, human_reviews_total}`, each block `{prs, asked_review, waiting_now, human_reviews, reviews_per_pr, wait_hours: {p50, p85, total, sample_size, low_confidence}}`. A ready PR opens a review wait (F2); the wait ends at the first review, the merge or the close |
| `patterns` | the patterns in force |

No person is named or ranked (as the REP-15): logins are only matched.

**Real flow against the drawn board (DVO-18).** `GET /boards/{id}/metrics/real-flow`
(`devops_flow_insights`). Process mining over the moves of the cards that moved in the
period and the delivery milestones of the F3 (merge, first deploy outside production,
production deploy, flag released). It **only suggests**: nothing changes the board.

| Key | What |
|---|---|
| `columns[]` | the board's columns in order: `{id, name, kind, entered, crossed_without_stopping, use_share, days_p50, cards}` |
| `graph[]` | the directly-follows graph: `{from, to, count, cards, kind: forward\|skip\|back}` |
| `variants[]` | the most common whole paths: `{columns, count, share}` |
| `suggestions[]` | `{kind, column_id, column, cards, examples: [{id, key, title}], ...}` |
| `sample_size`, `enough_sample`, `min_cards`, `min_evidence`, `only_suggests` | 8 cards that moved, 3 cards per suggestion |

Suggestion kinds: `unused_column` (no card entered, cards crossed it; `upstream` when before
the commitment point), `rarely_used` (20% or less of the cards that crossed it entered;
`of`, `share`), `hidden_step` (a milestone `after`: `merged`, `staging`, `production` or
`released`, came while the card sat in a column it was already in, and it stayed there a
median `days_p50` of 1 day or more; the end columns are left out), `early_start` (the first
commit came before the commitment point), `frequent_return` (cards go back from `column`
to `to_column` in 20% or more of those that passed it; `of`, `share`).

**Flow degradation alert (DVO-19).** `GET /boards/{id}/metrics/flow-signals`
(`devops_flow_insights`). Process behaviour charts (XmR) of three weekly series: `throughput`
(cards delivered; worse is down), `wip_age` (mean age of the WIP at the week's end, from the
first commitment; worse is up) and `net_flow` (arrivals minus departures; worse is up).
Whole weeks from Monday in the workspace's time zone, from the week of the board's first
delivery, at most 52 up to the period's end (the period's start does not cut it).

| Key | What |
|---|---|
| `charts[]` | `{series, worse: up\|down, points: [{week, value, moving_range, signals}], limits: {centre, upper, lower, mr_bar, mr_upper, provisional, baseline} \| null, enough_sample}` |
| `alerts[]` | the signals active at the last whole week: `{series, rule, week, episode_week, value, centre, limit, provisional, why: {column_id, column, cards: [{id, key, title, age_days, column, assignee_id}], count}}` |
| `weeks`, `min_points`, `baseline_points` | 6 and 20 |

Limits (Paulo, 10/12/2026): under 6 points none, and nothing warns; from 6 they are
provisional, from all the points; from 20 they are fixed on the first 20. Centre = mean;
natural limits = centre ± 2.66 × mean moving range; moving range limit = 3.268 × it. Rules,
on the worse side only: `beyond_limit`, `run_of_eight` (8 in a row on one side of the
centre), `three_of_four` (3 of 4 in a row closer to the limit than to the centre),
`moving_range` (a jump above the moving range limit, towards worse). The `why` is the column
holding the most WIP age when the week ended and its oldest cards; for `net_flow`, the
cards that arrived that week.

**The warning.** A background round every `NAGARE_FLUXO_PIORA_INTERVALO` seconds (3600)
reads the charts of every operational board whose product has the flag on. Each active
signal is an episode (series, rule and the week it began), told once: the bell (standalone
only; master, administrators and the people responsible for the cards in the `why`), and
the outbound event `dev.nagare.flow.degraded` (subject = board id; `data: {board, series,
rule, week, episode_week, value, centre, limit, provisional, why, summary, url}`; Slack,
Teams and Google Chat get the summary and the link). The told episodes are kept in
`product_settings.devops_settings.flow_degraded`. The bell's link opens the Metrics on the
panel: `/metrics/<board>?painel=piora`.

**MCP**: `get_ai_agent_metrics`, `get_real_flow`, `get_flow_signals` (read only; 73 tools
with F4).

### 17.20 F5: the change trail for audit (NGK-137, 11/12/2026, DVO-16)

Ledger `backend/app/devops/audit.py`; report `backend/app/reports/auditoria.py` (REP-17);
router `backend/app/routers/devops_audit.py`. Migration `ng_0018`: tables `audit_entries`
and `audit_heads`, column `users.is_auditor`, and the starting point (below). Plan
`plano-integracao-devops.md` §6; Paulo's answers of 11/12/2026.

**Flag** `devops_audit_trail` (Enterprise, category `devops`, off in the products). Off →
`403 feature_disabled`. **Who reads:** master, administrators and the people marked as
auditors (`is_auditor`, on top of their role; `PATCH /users/{id}` `{"is_auditor": true}`,
by whoever has `manage_users`). Anyone else → `403 audit_forbidden` (routes) or
`403 report_auditor_only` (report).

**The ledger.** Every fact of the trail is written when it happens, in the same transaction
(a `Session` `after_flush` hook, plus the board's bulk move, which inserts without the ORM):

| `kind` | When | `ref_id` | What `content` keeps |
|---|---|---|---|
| `event` | a DevOps event received | the event row | source, id, type, kind, subject, time, result, card keys, summary (commits, actor, review state, pipeline, outcome, environment, version...) |
| `move` | a card move (operational boards; not `simulation`) | the move | card, board, from, to, `accepted` (into the board's ready column, or the delivery point when it has none), `delivered`, `backward`, `rework`, source, `by {id, name, email}` |
| `deployment` | a deploy, and a later change of its cards or result (`update: true`) | the deploy | environment, service, version, commit, result, when, actor, url, cards |
| `incident` | detected, and each change of state | the incident | the incident and its card |
| `incident_change` | a recent change tied to an incident, and each decision | `incident:card` | the incident, the card, origin, state, when, `decided_by` |
| `start` | once per product, at ng_0018 | — | `facts_before`: how many facts came from before the ledger |
| `chain_broken` | a check found a new break | — | the problems |

A background round (`NAGARE_AUDITORIA_SELO_INTERVALO`, 5 s) **seals** the pending entries
of each product, in the order they were recorded: the next `seq`, `prev_hash` = the hash
before it (64 zeros for the first) and

```
hash = SHA-256(prev_hash + "\n" + JSON({v: 1, seq, product_id, kind, ref_id, occurred_at,
                                      recorded_at, card_ids, actor, content}))
```

with the keys sorted, no spaces (`separators=(",", ":")`) and UTF-8 (`ensure_ascii=False`).
`audit_heads` keeps each chain's last `seq` and hash. Editing, removing or reordering an
entry shows on the next check. Nothing in the Nagare updates or deletes an entry.

**The check** recomputes the chain from the first entry: `edited` (the hash does not match
the content), `relinked` (`prev_hash` is not the previous hash), `missing` (a gap in `seq`)
and `head` (the end does not match `audit_heads`). It runs every
`NAGARE_AUDITORIA_CONFERENCIA_INTERVALO` seconds (21600), on the "Check the chain" button
and whenever REP-17 opens. A break not told before enters the chain as a `chain_broken`
fact and warns master and administrators in the bell (standalone only; kind
`audit_chain_broken`, link `/reports/change_audit`). Nothing is fixed.

**The starting point.** ng_0018 writes the history that already exists (events still kept,
deploys, moves, incidents and decisions) once, after a `start` entry per product, in time
order, and seals it. It proves nothing changed after the migration, not before it. The raw
payloads keep their 90 days (DV17); the ledger keeps the summary for good.

| Method & path | Answer |
|---|---|
| `GET /audit/chain` | `{product_id, entries, pending, last_hash, checked_at, check_ok, broken_seq, algorithm}` |
| `POST /audit/check` | seals, recomputes: `{ok, entries, pending, last_seq, last_hash, problems: [{seq, reason, expected, found}], checked_at, algorithm}` |
| `GET /audit/entries?from=&to=&card_id=&after_seq=&limit=` | the sealed entries in chain order `{items: [{seq, kind, ref_id, occurred_at, recorded_at, card_ids, actor, content, prev_hash, hash, product_id}], next_after_seq, algorithm}`; `limit` up to 5000 |

**REP-17 Change trail for audit** (`GET /reports/change_audit?board_id=&period=` or
`&deployment_id=`). Per period, the board's cards with a fact in it; per deploy, that
deploy's cards (404 `deployment_not_found` when the ledger has no such deploy). Sections:
`chain` (the check, done when it opens), `trail` (card, step, when, who, what, where, the
entry's `seq` and hash), `deployments` and `how` (the algorithm). Steps: commits, approval
(`change.reviewed` with a state, or `approval.*`), merge, pipeline (finished), deploy (the
deploy entries), acceptance, delivery, rework (backward or with a rework reason), release
(feature flag) and incident (the incident and the decisions). Read live only: not issued
nor scheduled (`issuable: false`), and `auditor_only: true` in `/reports/templates`.
Exports: `/reports/change_audit/export?format=csv|xlsx|json`; the JSON is the document
plus `ledger: {algorithm, check, entries}`, every entry of the trail's cards, enough to
recompute each hash outside the Nagare. Print from the screen.

**MCP**: `get_change_trail` (read only) and `check_audit_chain` (75 tools).

---

## 18. Status page and version (NGK-146, 13/12/2026)

**`GET /versao`** — at the service's root, not under `/api/v1`, and open like `/health`.
It is the version contract common to every service of the Pampufa platform. The Pampufa's
own status page reads it from each service's internal port (`:8770` here). Through the
gateway it is `/nagare/kanban/versao`, and a direct call is not redirected to `/nagare/kanban`:

```json
{"servico": "nagare", "versao": "v2.0.0-rc.11", "commit": "4fcbb04…",
 "data_build": "2026-12-13T15:00:00.000Z", "no_ar_desde": "2026-12-13T16:30:00Z", "ambiente": "hml"}
```

| Field | Source |
|---|---|
| `versao` | `APP_VERSAO`: the image's tag (`docker/metadata-action` in `imagem.yml`), or `sha-<short>` on a manual build; `"local"` when unset |
| `commit` | `APP_COMMIT` (`github.sha`), build-arg of the image |
| `data_build` | `APP_DATA_BUILD` (the `org.opencontainers.image.created` label), build-arg |
| `no_ar_desde` | `APP_NO_AR_DESDE`, written by the platform's `implantar.sh` when the version changes; `null` when unset |
| `ambiente` | `APP_AMBIENTE` (`hml`, `prd`), else `NAGARE_AMBIENTE` |

One version: `pyproject.toml` holds it (PEP 440, `2.0.0rc10`). `web/package.json` holds it
too, in semver (`2.0.0-rc.10`), and the image's tag is `v` + semver. `tools/conferir_versao.py`
checks the three, and the `imagem.yml` runs it before building a `v*` tag. `GET /health`
reports the same `version`. The DevOps tools (`devops-v*`) keep their own version.

**`GET /status`** (`status_page`, standalone only) — the page of **Admin › Status**:

| Field | What |
|---|---|
| `overall` | `operational`, `degraded` or `outage`. The API or the database down, or a `critical` incident open, is an outage. Any other service degraded or down, a `minor`/`major` incident open, or a maintenance `in_progress` is degraded. Services `off` or `starting` do not count |
| `checked_at` | when the page was built |
| `version` | the `/versao` fields plus `code_version` (the `pyproject.toml` one) |
| `services[]` | `{key, group, state, latency_ms, checked_at, detail}`; `group` is `core` (`api`, `database`), `loop` (the eight background loops) or `external` (`pampufa_jwks`, `pampufa_outbox`, `devops_integrations`, `devops_subscriptions`); `state` is `operational`, `degraded`, `outage`, `off` or `starting` |
| `incidents` | `{active, maintenance, recent}`: open incidents, maintenance scheduled or in progress, and what ended in the last 30 days (20 at most), each with its `updates[]`, newest first |
| `release_notes[]` | the latest six sections of `CHANGELOG.md`, `{version, date, items, current}`; `version` is `unreleased` for the section not published yet, and `current` marks the running one (`unreleased` in development) |

The loops' heartbeat (`backend/app/heartbeat.py`): each loop records its last round, its last
error and its counts, in the process (no history). A loop is `off` when not started here,
`starting` before its first round, `degraded` when the last round failed or none came for
three intervals plus a minute, and `outage` when its task ended. There is no 90-day
availability: the Nagare keeps no history of its checks.

Incidents and maintenance (`status_page`), recorded by hand on the screen:

| Route | Body | Answer |
|---|---|---|
| `POST /status/incidents` | `{kind: incident\|maintenance, title, impact?: none\|minor\|major\|critical, state?, components?: [service key], starts_at?, ends_at?, body}`; a maintenance needs `starts_at` and `ends_at` (422) | `201` the incident with its first update; `impact` defaults to `minor` (incident) or `none` (maintenance) |
| `PATCH /status/incidents/{id}` | `{title?, impact?, components?, starts_at?, ends_at?}` | `200` |
| `POST /status/incidents/{id}/updates` | `{state, body}`; an incident moves through `investigating`, `identified`, `monitoring` and `resolved`, a maintenance through `scheduled`, `in_progress` and `completed` (else `400 status_state_mismatch`) | `201`; `resolved` sets `ends_at` now; `completed` sets it now when the window was still open |
| `DELETE /status/incidents/{id}` | — | `204` (for what was recorded by mistake; the updates go with it) |

---

## 19. AI with the customer's own key (NGK-189, 18/12/2026, decisoes-nagare §25)

The `ai` flag (Enterprise; the AI add-on for Team and Business when add-ons exist; off in every
Pampufa product until switched on there) gates it, and nothing runs without a provider set up:
no key, no AI (PR7). Each product has its own settings (`ai_settings`, ng_0021).

**Providers (IA1).** `anthropic` — Claude through the official `anthropic` SDK: adaptive
thinking with the function's effort, structured output (`output_config.format`), automatic
prompt caching and the server-side refusal fallback (`fallbacks: "default"`); `stop_reason`
`refusal` and `max_tokens` become `ai_refused` and `ai_truncated`. `openai_compatible` —
`POST {base_url}/chat/completions` of OpenAI, Gemini, Groq, OpenRouter, Ollama or LM Studio,
asking for a `json_schema` answer and falling back to `json_object`; local servers need no key.
`fake` — development and tests only (refused elsewhere with `invalid_ai_provider`).

**The key (IA2).** Write-only: `PUT /ai/settings {api_key}` stores it with AES-256-GCM under a
key derived from `NAGARE_IA_SEGREDO` (or the JWT secret); no answer, log or error carries it.
After a secret rotation the stored key cannot be read (`409 ai_key_unreadable`): paste it again.

**Functions and models (IA3, IA14).** `write_card`, `classify`, `similar`, `card_summary`,
`ask_board`, `weekly_summary`, `blocker_causes`, `refinement`, `anomaly`. On Claude the default
is `claude-haiku-5-5` for `classify` and `similar`, `claude-opus-5-5` for the rest; on the
other providers, the `default_model`. Each one may have its own model. The ones a person asks
for are born on; the automatic ones (`weekly_summary`, `anomaly`) are born off.

**What leaves (IA4).** Only what each function needs (`functions[].sends`). People become
roles (`Pessoa 2 (editor)`), their names and e-mails in any text too, and come back in the
answer; other e-mails become `[e-mail]` and anything after `senha`, `password`, `token`,
`chave` or `api key` becomes `[omitido]`. `include_comments: false` stops sending comments.

**Limits (IA5, IA6, IA19).** `daily_limit` requests per person per day (50; `429
ai_daily_limit`), in the product's time zone. Month caps in dollars (`monthly_cap_usd`,
estimated by the model's price: the Claude table or the administrator's `prices`) and in
tokens (`monthly_cap_tokens`); the bell warns the master and the administrators at 70% of a cap
(`ai_cap_warning`) and when it is reached (`ai_cap_reached`), once each a month; at the cap
every function answers `429 ai_monthly_cap` until the next month.

| Route | Who | What |
|---|---|---|
| `GET /ai/status` | anyone signed in | `{enabled, flag, configured, capped, functions[], daily_limit, used_today, remaining_today, include_comments}`: the screens show the AI buttons from it |
| `GET /ai/settings` | master, administrator | the settings without the key (`has_key`, `key_set_at`), `functions[]` with `enabled`, `model`, `default_model`, `sends` and `price_known`, and `month` (`{month, tokens, usd, calls}`) |
| `PUT /ai/settings` | master, administrator | any of `provider`, `base_url`, `api_key`, `clear_key`, `default_model`, `models{function: model}`, `functions{function: bool}`, `include_comments`, `daily_limit`, `monthly_cap_usd`, `monthly_cap_tokens`, `prices{model: {input, output}}` (US$ per million tokens), `weekly{weekday 0-6 (Monday 0), hour}`; another provider drops the per-function models |
| `POST /ai/settings/test` | master, administrator | a tiny call with the classification model: `{ok, model}` or `{ok: false, reason, message}` |
| `GET /ai/usage?days=30` | master, administrator | `by_day`, `by_function`, `by_person` (the automatic rounds as one line) with `requests`, `failed`, tokens and `cost_usd`; `month`, `caps` and `share` (the largest share of a cap used) |

Every call is a row of `ai_usage` (person, function, provider, model, tokens, estimated cost,
`ok` and the error), also when it failed.

**The functions (IA9).** Whatever is read-only or a notice goes out by itself, marked as made
by the AI (`ai: {function, model, at, ai: true}`); a change to a card is a *proposal* a person
applies with the ordinary card routes, passing `ai_assist: "<function>"` in `POST /cards` or
`PATCH /cards/{id}` — the card's history then gets an `updated` event on the field `ai_assist`
(value: the function), shown as "Applied the AI proposal". A `PATCH` that changes nothing writes
no such event. Every function answers in the caller's language and goes through the guards
above (`feature_disabled`, `ai_not_configured`, `ai_function_off`, `ai_daily_limit`,
`ai_monthly_cap`) and the provider errors (`ai_auth`, `ai_rate_limit`, `ai_unavailable`,
`ai_refused`, `ai_truncated`, `ai_bad_output`...).

| Route | Who | What |
|---|---|---|
| `POST /ai/write-card` (NGK-190) | who writes on the board | `{board_id, text}` (a rough request, an e-mail) or `{card_id, text?}` (improve the card): `{proposal: {title, description (context, what to deliver, acceptance criteria as a checklist), value_area, service_class, demand_type, size, tags[]}, questions[], ai}`; values outside the product's lists come back `null` (or the default class and demand type) |
| `POST /ai/classify` (NGK-192) | who writes on the board | `{board_id, title, description?}` or `{card_id}`: `{suggestion: {value_area, service_class, demand_type}, reason, ai}` with the fast model; apply with `PATCH /cards/{id}` and `ai_assist: "classify"` |
| `POST /ai/similar` (NGK-191) | anyone signed in | `{board_id, title, description?}` or `{card_id}`: `{matches: [{id, key, title, board_name, column_name, delivered, kind: duplicate\|similar, reason}], answer, searched, ai}` — open and delivered cards of the product's operational boards (archived ones and the card itself left out), duplicates first. A local word search picks up to 25 close cards; with none, the answer is empty and **no call is made** (`ai: null`) |
| `POST /ai/cards/{card_id}/summary` (NGK-195) | who can read the card | Where the card stands, what was decided and what is missing, from its moves, blockers and (with comments on, IA4) comments: an AI note `{where_it_stands, decided[], missing[]}` kept on the card |
| `POST /ai/ask` (NGK-193) | who can read the board | `{board_id, question}`: `{question, answer, cards[{id,key,title}], charts[] (Metrics panels: principais, cfd, idade, little, eficiencia, dispersao, distribuicao, previsao, vazao, mix, bloqueios, devolucao), wip_suggestions[{column_id, column, current, suggested, reason}], ai}`. The answer reads the board's metrics of 90 days, the weekly throughput, the open cards and the blockers; nothing is kept. A suggested WIP limit is a proposal: apply it with `PATCH /columns/{id}` |
| `POST /ai/boards/{board_id}/weekly-summary` (NGK-194) | who can read the board | The last 7 days: an AI note `{headline, delivered[], stuck[], metrics[], decisions[], from, to}` kept on the board; the bell (Nagare alone) tells the master, the administrators and who asked, with the link `/board/{id}?ia=semana`. With the function on, the automatic round writes it on the day and hour of the settings (`weekly: {weekday, hour}`, Monday 8h by default, in the product's time zone), once a week per board |
| `POST /ai/boards/{board_id}/blocker-causes` (NGK-196) | who can read the board | `{days}` (7–180, 30 by default): an AI note `{groups[{cause, cards[], action}], flow ("what held the flow back"), days, blockers}` |
| `POST /ai/boards/{board_id}/refinement` (NGK-197) | who writes on the board | `{card_id?}`: the upstream cards (up to 30) or one card get each an AI note `{questions[], missing[], size, current_size, ready, card}`; returns `{cards: [notes], ai}`. The size is a proposal: apply with `PATCH /cards/{id}` `{size, ai_assist: "refinement"}` |
| `GET /ai/notes` | who can read the board or card | `?function=&board_id=\|card_id=&limit=`: the kept notes, newest first, each `{id, function, board_id, card_id, title, body, data, model, created_by, created_by_name, automatic, created_at}` |

**The automatic round (NGK-194, NGK-198).** Every `NAGARE_IA_INTERVALO` seconds (900 by default; status
page loop `ai_rounds`) the round visits each operational board whose product has the `ai` flag, a
provider and the function on — both automatic functions are born off. The **flow anomaly** reads the
same signals as the flow degradation alert (XmR of throughput, WIP age and net flow) plus a card type
whose cards in flight have a median age above the SLE (at least 3 cards); each episode is told once:
the AI writes what changed, what held the flow back and what to look at first, kept as an
`anomaly` note and sent to the bell (`ai_flow_anomaly`, the master, the administrators and the
owners of the cards named) with a link to the Metrics panel. If the AI cannot answer (cap,
provider down) the plain notice goes out instead. With the AI anomaly on, the plain bell notice of
`devops_flow_insights` steps back for it; the channel event stays. Automatic calls have no person,
so no daily limit; the month's caps still apply.

## 20. Cost of delay (CD3) and discard with a reason (NGK-150, 18/12/2026, decisoes-nagare §26)

Flag `cost_of_delay` (Business; on in the Pampufa products since PPLAT-568). Without it every route
below answers 403 and the KMM leaves the discard rate out, except leaving the board with a reason,
which the products always have (§20.1).

**On the card.** `POST /cards` and `PATCH /cards/{id}` take `cod_value` (`low`, `medium`, `high`,
`very_high`), `cod_urgency` (`can_wait`, `decays`, `fixed_date`, `now`) and `cod_weekly` (money per
week, 0 to 1e9). Which pair counts depends on the product's mode. In the **scale** mode the cost per
week is value points {1, 3, 5, 8} × urgency points {1, 2, 3, 5}; in the **money** mode it is
`cod_weekly`. The card answers `exit_kind`, `exit_reason`, `exit_note` and `exited_at` when it left
with a reason.

**CD3** = cost per week ÷ (duration in days ÷ 7), the duration at least half a day. The duration of
a size is the board's median lead time (commitment to delivery) for cards of that size delivered in
the last 365 days, when there are five or more; otherwise the product's table.

| Method | Route | Who | Notes |
|---|---|---|---|
| `GET` | `/boards/{id}/triage` | who reads the board | `{mode, durations: {xs..xl: {days, source: history\|table, sample}}, items, with_cd3}`; `items` are the open, non-archived cards of the upstream columns, best CD3 first (`rank`), then those without CD3 with `missing` = `size` or `cost` |
| `GET` | `/boards/{id}/metrics/discard` | `read_boards_metrics` | the metric filters (`from`, `to`, `project_id`); `{discarded, committed, aborted, delivered, discard_rate_pct, abort_rate_pct, decided, low_confidence, reasons, cards}`. Discard rate = discarded ÷ (discarded + committed); abort rate = aborted ÷ (aborted + delivered); `low_confidence` under 8 decided |
| `POST` | `/cards/{id}/discard` | who edits cards | `{reason, note}`: archives the card as `discarded` (no commitment yet) or `aborted` (after the commitment point), with a history line. 409 `card_archived` or `card_delivered`; 400 `invalid_discard_reason`; 400 `discard_note_required` with the reason `other`. In the standalone Nagare, restoring the card (`PATCH archived=false`) clears the exit |
| `GET` | `/discard-reasons` | signed in | the product's list (`{items, customised}`); the default six until the first change: `no_value`, `duplicate`, `solved_elsewhere`, `too_costly`, `missed_window`, `other` |
| `POST` | `/discard-reasons` | administrator | `{name}` → 201 |
| `PATCH` | `/discard-reasons/{key}` | administrator | `{name?, archived?}` |
| `POST` | `/discard-reasons/order` | administrator | `{keys: [...]}` |
| `DELETE` | `/discard-reasons/{key}` | administrator | 409 `discard_reason_in_use` (archive it instead) or `discard_reason_last_active` |
| `GET` / `PUT` | `/cost-of-delay/settings` | read: signed in; write: administrator | `{mode: scale\|money, size_days: {xs..xl} \| null}`; `null` goes back to the default table; 400 `invalid_size_days` |

**KMM, report and MCP.** With the flag, ML4 gains the metric `upstream_discard_rate` (available from
8 decided options) in `GET /boards/{id}/metrics/kmm` and in REP-12. REP-18 `upstream_triage` gives
the rates against the previous period, the reasons, the cards that left and the top 20 of the
triage. The MCP server adds `get_triage`, `discard_card`, `list_discard_reasons` and
`get_discard_rate`, and `update_card` takes the three cost fields.

### 20.1 Cancelling in the Pampufa products (PPLAT-568, 24/12/2026, decisoes-nagare §34)

In a product a card **never goes back**. Cancelling is the discard above, whatever the plan and the
flags say, with the product's own default reasons (`not_needed`, `duplicate`, `solved_elsewhere`,
`opened_by_mistake`, `client_gave_up`, `other`). The standalone Nagare is unchanged.

| Method | Route | Who | Notes |
|---|---|---|---|
| `POST` | `/cards/{id}/discard` | who edits cards | also takes `confirm`. A card that guards a court deadline (`judicial` in `GET /cards/{id}`) needs a `note` (400 `discard_note_required`) and `confirm: true` (409 `judicial_confirmation_required`) |
| `POST` | `/cards/{id}/reopen` | who edits cards | a **new** card in the first column, from one that left undelivered: same title, assignee, class, due date, size, tags, case and checklist, and a description that says when, by whom and why the first left. 201; asking again answers the same card with 200 and `created: false`. 409 `card_not_cancelled`, `card_was_recreated` (swap of flow) or, in the standalone Nagare, `restore_instead` |
| `GET` | `/boards/{id}/cancelled` | who reads the board | `{items, total}`, newest first (up to 300): `key, title, column_name, reason, reason_name, note, at, by, next_card` |

`GET /cards/{id}` gains `judicial`, `exit` (`{kind, reason, reason_name, note, at, by}`),
`previous_card` and `next_card`. In a product, `PATCH archived=false` of an undelivered card answers
409 `card_never_goes_back`, and archiving an open card with a court deadline 409
`judicial_needs_cancel`.

## 21. Explicit column policies (NGK-159, 18/12/2026, decisoes-nagare §27)

Flag `explicit_policies` (Team). The flag only says the plan has it: each board starts with its
policies **off**, and an administrator switches them on per board (`PATCH /boards/{id}`
`{"explicit_policies": true}`; 403 `feature_disabled` without the plan; switching off always works).
`GET /boards/{id}` answers `explicit_policies` (the board switch) and `policies_active` (switch and
flag together: what the screens and the move use).

**Exit criteria.** Each column carries `exit_criteria`: up to 5 short sentences (120 characters each)
that say when a card may leave it. `POST /boards/{id}/columns` and `PATCH /columns/{id}` take the
list; the server trims it, drops blanks and repeats, and stores `null` when nothing is left.
400 `too_many_exit_criteria` or `exit_criterion_too_long`. Editing the criteria is not a structural
change: it works on a board that already has cards, for the same roles that edit the board's
policies. `description` stays as it was (free text about the column). Cloning a board copies the
switch and the criteria.

| Method | Route | Who | Notes |
|---|---|---|---|
| `GET` | `/boards/{id}/exit-criteria/suggestions` | who reads the board | `{board_id, items: [{column_id, column, criteria}]}`: ready-made criteria for the columns whose name is one of the seven standard ones (Backlog, In analysis, Next, In progress, Awaiting release, In acceptance; Done has none), in the reader's language. Nothing is written: the screen offers "Use the suggestion" on an empty column. 403 without the flag |

**At the move (PE3).** `POST /cards/{id}/move` takes `policy_checked: [criterion, ...]` (up to 20),
the criteria of the column the card is leaving that the person ticked. When the board's policies
are active, the move goes forward and the origin has criteria, every criterion not in the list is
**unmet**. The move is never refused: it goes through, the movement keeps `policy_unmet: [...]`,
the history gets a `moved`/`policy_exception` event (old value = the column, new value = the
list), `warnings[]` names what was left, and the result carries `policy_unmet`. An API call that
does not send `policy_checked` counts every criterion as unmet: declare what was done or it is an
exception. Backward moves (rework, `force`), columns without criteria, boards with the policies
off and automatic moves (DevOps event rules, the SR Adv sync, the seed and the simulator) never
ask and never count. `POST /proposals/{id}/accept` takes the same `policy_checked`.

**REP-13 and MCP.** REP-13 `policy_exceptions` opens with the count of moves that left a column
without its policy and lists them (when, card, the column, the criteria not ticked, by whom). The
MCP server adds `get_exit_criteria_suggestions`; `get_board` shows each column's `exit_criteria`
and the board's `explicit_policies` and `policies_active`; `update_board` takes
`explicit_policies`; `add_column` and `update_column` take `exit_criteria`; `move_card` takes
`policy_checked`, or `policy_all_met: true` to declare every criterion of the current column, and
returns `policy_unmet`.

## 22. Project forecast health (NGK-151, 19/12/2026, decisoes-nagare §28)

Flag `forecast_health` (Business, like the Monte Carlo; the "Metrics and forecast" add-on to Team).
On in the standalone Nagare and **off in the Pampufa products** until a product switches it on
(`off_in_products`); the bell exists only in the standalone Nagare, so a product gets the badge alone.

**What is computed (SP1).** For a project with a `target_date`, active or in discovery (SP9): every
open card of the project on an operational board (not delivered, not archived; a discarded or aborted
card is archived) against the weekly throughput of the **last 12 weeks** of the project's boards
(every delivery on the boards the project's cards live on, empty weeks kept, as the forecast panel
samples it). The Monte Carlo "when" (`flow.forecast.monte_carlo_when`, same trials and seed) now takes
`target_date` and answers `target: {date, days, chance}`, the share of trials finished on or before
that day. The bands (SP3): `green` from 85%, `yellow` below, `red` below 50%; `no_data` when the boards
delivered nothing in the window; no open card is `green` at 100%.

**When (SP2, SP7).** A background round (`forecast_health.health_round`, every
`NAGARE_SAUDE_PREVISAO_INTERVALO` seconds, 1800) computes each eligible project once per local day of
its product, from `NAGARE_SAUDE_PREVISAO_HORA` (2) in the product's time zone; it shows on the status
page as `forecast_health`. Creating a project with a target date, or changing its target date or
status, computes it at once.

**The bell (SP3).** Only the entry into red tells, once per entry (green or yellow, then red again,
tells again; switching the health off and on again counts as a new entry): the project's owner and the
administrators (master included), kind `project_forecast_red`, link `/projects/{id}?saude=1`, which
opens the day's run. Yellow lives on the badge only.

**Badge (SP4).** `GET /projects` and `GET /projects/{id}` carry `forecast_health`:
`{enabled, band, chance, p85_date, target_date, open_count, start_date, computed_at}`, or `null` when
the flag is off or the project is not eligible. `band` is empty while switched off or not computed.

| Method | Route | Who | Notes |
|---|---|---|---|
| `GET` | `/projects/{id}/forecast-health` | who reads the metrics | The badge plus `eligible`, `samples` (the 12 weekly values used), `can_switch` and `forecast`: the night's Monte Carlo redrawn from its stored inputs with the same seed, in the reader's language |
| `PATCH` | `/projects/{id}/forecast-health` | the project's owner, master, administrator | `{"enabled": bool}` (SP5). Off clears the numbers and leaves the round; on computes at once. 403 `insufficient_role` |
| `POST` | `/projects/{id}/forecast-health/refresh` | the project's owner, master, administrator | Compute now. 409 `forecast_health_not_eligible` (no target date, or not active nor in discovery) or `forecast_health_off` |

All three answer 403 `feature_disabled` without the flag. Table `project_forecast_health` (ng_0025),
one row per project; no row means "on, never computed". The MCP server adds
`get_project_forecast_health` (with `refresh`) and `set_project_forecast_health` (91 tools), and
`list_projects` returns each project's `forecast_health`.

## 23. Projects on hold (NGK-245, 28/12/2026, decisoes-nagare §37)

A project with `status: on_hold` really stops (`backend/app/on_hold.py`). It holds in the standalone
Nagare and in the Pampufa products, in every plan, with no flag. Simulator boards are out of it.

**What is refused**, with `409 project_on_hold` — `details`: `{project_id, project_key, project_name,
on_hold_since, on_hold_reason, cards?, card_count?}` — for every role and even with `force`:

- `POST /cards/{id}/move`, in any direction, and accepting a move proposal (§17);
- `POST /cards/{id}/open-envelope`;
- `POST /columns/{id}/drain` when the column holds a card of such a project (nothing is moved);
- `PATCH /cards/{id}` that takes the card **out** of the project (a card may enter one, and then it
  is still), and the flow swap `PUT /integration/product` (§14.4) with open cards of such a project;
- creating a card anywhere but the entrance of the board: the envelope columns and the first column
  after them. Work that is born by itself (a providência, a production failure, a step of another
  service) lands on that first column instead of being refused.

The lock follows the card's project, not the board: the other cards of the board keep moving. Reading,
editing, commenting, tasks, hours, blocking, the order inside a column, archiving, discarding,
cancelling and restoring stay free.

**Automatic moves do not move either.** The caller is not refused: an event is `accepted`, the step of
another service answers 200 with `warning: "project_on_hold"`, and the card's history gets one
`updated` event with `field: not_moved_on_hold`, `new_value` = the column it would have gone to and
`old_value` = what asked for it (once per cause and column in the same hold). A card waiting for a WIP
slot leaves the queue and the slot goes to the next one. Nothing moves by itself when the project
comes back.

**Time keeps counting**: SLE, age and lead time do not change (§11).

**Notices** (standalone bell, §16): during the hold no `card_over_sle` goes out for its cards. When the
status leaves `on_hold`, one `project_resumed` goes to the project's owner and to the active masters
and administrators, with the cards that passed the SLE; those cards are marked as notified, so neither
`card_over_sle` nor the `sle_breached` webhook goes out for them later. With no such card, no notice.

**Reading it.** `ProjectOut` carries `on_hold_since` and `on_hold_reason` (ng_0027; both null in any
other status). `on_hold_since` is also null for a project that was already on hold before this
version: nobody recorded the day. `GET /boards/{id}/view` adds `projects_on_hold: [{id, key, name,
since, reason}]`, the ones with cards on the board, and `GET /cards/{id}` adds `project_on_hold` (the
same object, or null). `on_hold_reason` (optional, up to 300 characters) is written by `POST /projects`,
`PATCH /projects/{id}` and `PUT /integration/projects/{source}/{external_id}`, and only counts with
`status: on_hold`; leaving the hold clears both.

## 24. Project portfolio (NGK-149, 28/12/2026, decisoes-nagare §38)

The projects themselves walk through phases (`backend/app/portfolio.py`), and one list gathers what
waits for a person. Flag `project_portfolio` (Enterprise; add-on `portfolio_dependencies`), **off by
default** and **standalone only**: in the Pampufa products it is always off, and `PUT /flags` there
answers 409 `flag_standalone_only`. Off, nothing changes in the API, the screens or the MCP, and every
route below but the first two answers 403 `feature_disabled`. Projects registered in another module
(`external_source`) and archived ones stay out.

| Method | Route | Who | What |
|---|---|---|---|
| `GET` | `/portfolio/status` | who reads the boards | `{available, enabled, can_switch, min_plan}`; works while it is off |
| `PUT` | `/portfolio/enabled` | master, administrator | `{"enabled": bool}`. Off keeps the phases, dates and history |
| `GET` | `/portfolio` | who reads the boards | `phases` (with `count`, `on_hold_count`, `over`), `projects`, `to_place` (no phase yet, with `suggested_phase_id`), `limit_policy`, `can_edit` |
| `PUT` | `/portfolio/phases` | master, administrator | The whole list, in order: `{phases: [{id?, name, status, limit_max, is_commitment, is_delivery}]}`; a phase left out is removed, `name: null` is the starting name in the reader's language |
| `PATCH` | `/portfolio/settings` | master, administrator | `{"limit_policy": "signal" \| "block"}` |
| `POST` | `/projects/{id}/position` | master, administrator | Places a project that already existed: `{phase_id, dates?: {phase id: YYYY-MM-DD}, outcome?}`. No reason asked and never blocked by the limit |
| `PUT` | `/projects/{id}/phase-dates` | master, administrator | `{dates}`: corrects the informed dates |
| `POST` | `/projects/{id}/phase` | master, administrator | Moves: `{phase_id, reason?, outcome?}` |
| `GET` | `/projects/{id}/phase-history` | who reads the boards | `{project, phase, in_portfolio, history, cards_in_progress}`, the history newest first |
| `GET` | `/portfolio/waiting` | who reads the boards | What waits for a person: `?project_id&board_id&limit&offset` |
| `GET` `PUT` | `/boards/{id}/waiting-columns` | read: who reads the boards; write: who edits the structure | `{"column_ids": [...]}`: the columns where a card waits for a person |

**Phases.** Six to start with: Idea, Validation (limit 3), Building (limit 5, commitment), Live
(delivery), Evolution and Closed; at most 12. Each gives the project a status: `discovery`, `active` or
`closed` (`done` or `cancelled`, the `outcome`), in that order. There is always one commitment phase,
one delivery phase after it, both active, and at least one closing phase, which has no limit. Anything
else is 400 `invalid_phases` with `details.why`; removing a phase with projects, or changing its status,
is 409 `phase_in_use`.

**The phase rules the status.** Moving a project changes its `status`. The other way round,
`PATCH /projects/{id}` with a `status` moves the project to the first phase of that status (nothing
changes if its phase already gives it); `phase_reason` carries the reason. `POST /projects` accepts
`phase_id` and `phase_reason`, and without them the project is born in the first phase.

**A reason** is asked (400 `phase_reason_required`, `details.why`) to go back, to close and to go over
the limit. With `limit_policy: block` going over is 409 `phase_limit_exceeded`. **Closing** needs an
`outcome` (400 `phase_outcome_required`) and is refused with 409 `project_has_cards_in_progress`
(`details.cards`, `card_count`) while a card is between the commitment and the delivery of its board;
the backlog may stay.

**On hold** (§23) the project keeps its phase, takes no slot of the limit and can only be closed;
`status: active` takes it back to the phase it kept.

**Dates.** `phase_committed_at` and `phase_delivered_at` are the first commitment and the first
delivery, and going back never erases them. Dates informed when placing are marked (`informed: true`);
a date nobody knows stays null and is never made up. They must be in the order of the phases, not in
the future and not after the current phase.

**What waits for a person** is every open card in a marked column plus every blocked one, on the
operational boards, oldest first. `waiting_since` is when the card entered the column or was blocked,
whichever came first. Cards of a project on hold stay in the list, with `project.on_hold: true`. Each
card also carries what a queue elsewhere ranks by: `assignee_id`, `column_kind`, the cost of delay as
the card has it (`cod_value`, `cod_urgency`, `cod_weekly`, null when nobody filled it) and
`dependents`, the open cards that depend on it (`card_id`, `key`, `title`, `envelope_state`). Only
the columns between the envelope and the delivery can be marked (`column_cannot_wait`).

Tables `project_phases` and `project_phase_changes`, new columns on `projects`, `board_columns` and
`product_settings` (ng_0028, additive). While the flag is on, the MCP server lists 10 more tools:
`get_portfolio`, `move_project_phase`, `place_project`, `set_project_phase_dates`,
`get_project_phase_history`, `set_portfolio_phases`, `set_portfolio_limit_policy`,
`list_waiting_cards`, `get_waiting_columns` and `set_waiting_columns`; `create_project` and
`update_project` also take `phase` and `phase_reason`.

## 25. The Nagare suite (NGK-251, 31/12/2026)

The Kanban owns the sign-in, so it tells every other Nagare which tools exist. All of them read the
same list for the switcher in the top left corner. `NAGARE_SUITE` and `NAGARE_URL_SENHAS` say what is
installed on this origin; an address is a path (`/nagare/ci/`) or `https://`, anything else is ignored.

| Route | Who | What |
|---|---|---|
| `GET /suite` | any signed-in user | `{items: [{id, name, url, mark}]}`: the suite's page (`home`) where there is one, the Kanban, then the tools installed, switched on and open to the caller. `mark` is the tool's own `marca.svg` |
| `GET /suite/integrations` | master, administrator | Every other tool, with `installed`, `enabled` and `linked` |
| `PUT /suite/integrations/{id}` | master, administrator | `{enabled}`. 404 `not_found` when it is not installed; 409 `switched_in_the_tool` for the CI |

- **Who can open each one:** CI and passwords, the master and the administrator; Decisions and Release,
  every local sign-in. A Pampufa sign-in gets the Kanban alone.
- **On or off:** the CI is on while its `Nagare CI` integration (section 17.1) is active, and only the
  CI's own API creates or removes it (`POST`/`DELETE <ci>/api/v1/integracoes/kanban`), which is what
  Admin, Integrations calls. The others are on until someone switches them off
  (`product_settings.suite_off`).
- **The page of the suite** (`home`, NGK-254) is the front door: no switch, out of `/suite/integrations`.
  After the sign-in the Kanban's screen goes to it, unless the person was heading to a given address.
- **Coming back:** every tool keeps, in the tab's `sessionStorage`, the page the person left
  (`nagare.suite.onde`, `{id: path}`); the switcher uses it when it starts with that tool's address.

## 26. Appendix: implementation notes

Things an integrator should know, found while writing this document from the code.

1. **Fixed on 17/10/2026** (found while writing this document): the dead codes
   `feature_not_available` and `interactive_login_forbidden` are gone; the catch-all
   404 carries `title`/`status`/`codigo` like every other error; MCP `run_forecast`
   turns `weeks` and `target_date` into the `days` the API reads; users, flags, plans,
   the workspace and the simulator answer `403 standalone_only` to a Pampufa token
   (those rows have no `product_id`); a `providencia_id` already carded in another
   product answers `409 providencia_in_other_product`; `POST /auth/refresh` no longer
   trades a Pampufa token for a local one.
2. **Additive routes beyond SPEC §5**: `GET /boards/templates`, `GET /auth/capabilities`,
   `PATCH /auth/me`, `GET /flags/catalogue`, `GET /cards/{id}/tasks`,
   `GET /cards/{id}/movements`, `GET /cards/{id}/events`, `PATCH`/`DELETE
   /comments/{id}`, `POST /columns/{id}/drain`, `DELETE /boards/{id}?hard=`, the
   `sort`/`order`/`in_flight`/`envelope_state` card filters, `baseline_run_id` on
   compare, `GET /boards/{id}/version`, `GET /boards/{id}/metrics/forecast`, and the
   whole `/integration/*`, `/card-types`, hours (`/cards/{id}/time`, `/time/{id}`,
   `/metrics/people`), `/reports/*` and `/notifications` routers.
3. **Observability** (`backend/app/observability.py`, outside the OpenAPI document). With
   `OTEL_EXPORTER_OTLP_ENDPOINT` set, traces (FastAPI, SQLAlchemy, httpx; the webhooks
   carry `traceparent`) and logs go to the platform's collector as `service.name=nagare`.
   `GET /metrics` (not under `/api/v1`) answers the Prometheus format — HTTP requests and
   latency by route template and product, plus the webhook outbox backlog — to
   `Authorization: Bearer $NAGARE_METRICS_TOKEN`, or, without that variable, only to the
   loopback (`401 metrics_token` / `403 metrics_local_only`).
4. **Found while checking on 25/11/2026, fixed the same day** (RM-12 and RM-13): the hour
   routes now take the card key as well as the id, and the Reports answer a project of
   another product with `404 project_not_found`, like the rest of the API.
