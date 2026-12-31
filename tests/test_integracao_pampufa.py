"""Pampufa integration (NG1-NG17): login, product isolation, providências as cards.

The Pampufa is replaced by an in-memory double: a real Ed25519 key signs the
tokens and the ``pampufa-sdk`` validator checks them against a static JWKS, the
``/auth/eu`` profiles come from a dict and the webhook endpoint records what it
receives (and can be told to fail). Webhooks are delivered by hand with
``deliver_pending`` so every assertion is deterministic.
"""

from __future__ import annotations

import asyncio
import json
import time
import uuid
from collections.abc import Iterator
from typing import Any

import jwt
import pytest
from backend.app.pampufa import PampufaProfile, deliver_pending
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from pampufa_sdk.auth.token import ValidadorDeToken, jwk_publico

from sqlhelper import Database

API = "/api/v1"
PRODUCT = "sr-adv"
OTHER = "sr-gj"
KID = "chave-de-teste"


class FakePampufa:
    """What the Nagare needs from the Pampufa, without a network."""

    def __init__(self) -> None:
        self.key = Ed25519PrivateKey.generate()
        self.validator = ValidadorDeToken(
            servico="nagare", emissor="pampufa", jwks={"keys": [jwk_publico(self.key, KID)]}
        )
        self.profiles: dict[str, PampufaProfile] = {}
        self.events: list[tuple[str, dict[str, Any]]] = []
        self.fail_webhooks = False
        #: product -> the people with ``nagare.*`` there, as the Pampufa lists them
        self.directory: dict[str, list[dict[str, Any]]] = {}

    def token(self, sub: str, papeis: dict[str, list[str]], **extra: Any) -> str:
        now = int(time.time())
        claims = {
            "sub": sub,
            "sid": None if sub.startswith("servico:") else str(uuid.uuid4()),
            "iss": "pampufa",
            "aud": ["pampufa", "nagare"],
            "iat": now,
            "exp": now + 900,
            "typ": "access",
            "papeis": papeis,
            **extra,
        }
        return jwt.encode(claims, self.key, algorithm="EdDSA", headers={"kid": KID})

    def person(self, papeis: dict[str, list[str]], *, email: str | None = None) -> str:
        sub = str(uuid.uuid4())
        address = email or f"pessoa-{sub[:8]}@grupo-sr.test"
        self.profiles[sub] = PampufaProfile(sub=sub, email=address, name=f"Pessoa {sub[:4]}")
        return self.token(sub, papeis)

    def service(self) -> str:
        return self.token("servico:pampufa", {PRODUCT: ["system"], OTHER: ["system"]})

    # -- the gateway interface -------------------------------------------------

    async def validate(self, token: str):
        return await self.validator.validar(token)

    async def profile(self, token: str) -> PampufaProfile:
        claims = jwt.decode(token, options={"verify_signature": False})
        return self.profiles[claims["sub"]]

    async def people(self, product_id: str) -> list[dict[str, Any]]:
        return list(self.directory.get(product_id, []))

    async def post_event(self, event: str, payload: dict[str, Any]) -> None:
        if self.fail_webhooks:
            import httpx

            raise httpx.ConnectError("pampufa fora do ar")
        self.events.append((event, payload))


@pytest.fixture(scope="module")
def pampufa(app, database_url: str) -> Iterator[FakePampufa]:
    """The double plugged into the session app; product data removed afterwards."""
    fake = FakePampufa()
    previous = app.state.pampufa
    app.state.pampufa = fake
    yield fake
    app.state.pampufa = previous
    _remove_products(database_url, (PRODUCT, OTHER))


def _remove_products(url: str, products: tuple[str, ...]) -> None:
    """Leave the shared session database as the seed made it."""
    from sqlhelper import connect

    db = connect(url)
    try:
        for product in products:
            db.ex("DELETE FROM time_entries WHERE product_id = ?", product)
            db.ex("DELETE FROM product_settings WHERE product_id = ?", product)
            db.ex("DELETE FROM product_links WHERE product_id = ?", product)
            db.ex("DELETE FROM product_link_history WHERE product_id = ?", product)
            db.ex("DELETE FROM webhook_outbox WHERE product_id = ?", product)
            db.ex("DELETE FROM boards WHERE product_id = ?", product)
            db.ex("DELETE FROM projects WHERE product_id = ?", product)
    finally:
        db.close()


def headers(token: str, product: str | None = PRODUCT) -> dict[str, str]:
    out = {"Authorization": f"Bearer {token}"}
    if product:
        out["X-Produto"] = product
    return out


def providencia(**overrides: Any) -> dict[str, Any]:
    body = {
        "providencia_id": str(uuid.uuid4()),
        "servico": "financeiro",
        "tipo": "extrato_atrasado",
        "titulo": "Extrato do Nubank atrasado",
        "motivo": "O último extrato importado tem mais de 7 dias.",
        "url": "http://127.0.0.1:8080/grupo-sr/sr-adv/financeiro/conciliacao",
        "produto_nome": "SR Adv",
        "prazo": "2026-11-30",
        "classe_servico": "fixed_date",
    }
    body.update(overrides)
    return body


def deliver(app) -> int:
    """One delivery round, on an engine of its own.

    The app's pool lives on the TestClient's event loop; asyncpg connections cannot
    be shared with ``asyncio.run``'s loop, so the round opens and closes its own
    engine — exactly what the background task does inside the app's loop.
    """
    from backend.app.db import Database as AppDatabase

    async def run() -> int:
        database = AppDatabase(app.state.database.url)
        try:
            return await deliver_pending(database.sessions, app.state.pampufa)
        finally:
            await database.dispose()

    return asyncio.run(run())


def columns_of(client, token: str, board_id: str) -> dict[str, dict[str, Any]]:
    board = client.get(f"{API}/boards/{board_id}", headers=headers(token)).json()
    return {column["name"]: column for column in board["columns"]}


# ---------------------------------------------------------------------------
# identity and product
# ---------------------------------------------------------------------------


def test_a_pampufa_token_needs_the_product_header(client, pampufa) -> None:
    token = pampufa.person({PRODUCT: ["nagare.editor"]})
    response = client.get(f"{API}/boards", headers=headers(token, product=None))
    assert response.status_code == 400
    assert response.json()["error"]["code"] == "product_required"


def test_no_nagare_role_in_the_product_is_forbidden(client, pampufa) -> None:
    token = pampufa.person({PRODUCT: ["financeiro.admin"]})
    response = client.get(f"{API}/boards", headers=headers(token))
    assert response.status_code == 403
    assert response.json()["error"]["code"] == "product_forbidden"


def test_first_sign_in_creates_the_user_and_maps_the_role(client, pampufa, db: Database) -> None:
    token = pampufa.person({PRODUCT: ["nagare.editor"]})
    me = client.get(f"{API}/auth/me", headers=headers(token))
    assert me.status_code == 200, me.text
    assert me.json()["role"] == "editor"
    sub = jwt.decode(token, options={"verify_signature": False})["sub"]
    row = db.q1("SELECT email, password_hash FROM users WHERE external_subject = ?", sub)
    assert row is not None and row["password_hash"] is None
    assert row["email"] == pampufa.profiles[sub].email


def test_same_email_links_the_local_user(client, auth, pampufa, db: Database) -> None:
    email = f"vinculo-{uuid.uuid4().hex[:6]}@grupo-sr.test"
    created = client.post(
        f"{API}/users",
        json={
            "email": email,
            "name": "Pessoa local",
            "password": "senha-local-123",
            "role": "editor",
        },
        headers=auth("master"),
    )
    assert created.status_code == 201, created.text
    token = pampufa.person({PRODUCT: ["nagare.leitor"]}, email=email)
    me = client.get(f"{API}/auth/me", headers=headers(token))
    assert me.status_code == 200, me.text
    assert me.json()["id"] == created.json()["id"], "same person, same Nagare user"
    assert me.json()["role"] == "viewer", "inside the product the Pampufa role rules"
    sub = jwt.decode(token, options={"verify_signature": False})["sub"]
    assert db.scalar("SELECT external_subject FROM users WHERE id = ?", created.json()["id"]) == sub


def test_local_login_stays_in_nagare_unless_master(client, auth) -> None:
    for role in ("editor", "simulator"):
        local = auth(role)
        assert client.get(f"{API}/boards", headers=local).status_code == 200
        denied = client.get(f"{API}/boards", headers={**local, "X-Produto": PRODUCT})
        assert denied.status_code == 403, role
        assert denied.json()["error"]["code"] == "product_forbidden"
    master = client.get(f"{API}/auth/me", headers={**auth("master"), "X-Produto": PRODUCT})
    assert master.status_code == 200, master.text
    assert master.json()["role"] == "master"


def test_local_administrator_and_viewer_only_read_a_pampufa_product(client, auth) -> None:
    """18/10/2026: in a Pampufa product the local administrator and viewer are viewers."""
    for role in ("administrator", "viewer"):
        inside = {**auth(role), "X-Produto": PRODUCT}
        me = client.get(f"{API}/auth/me", headers=inside)
        assert me.status_code == 200, me.text
        assert me.json()["role"] == "viewer"
        assert me.json()["product_id"] == PRODUCT
        assert client.get(f"{API}/boards", headers=inside).status_code == 200
        write = client.post(
            f"{API}/projects", json={"key": "NAOPODE", "name": "Não pode"}, headers=inside
        )
        assert write.status_code == 403, write.text
    home = client.get(f"{API}/auth/me", headers=auth("administrator"))
    assert home.json()["role"] == "administrator", "in the standalone Nagare nothing changes"


def test_the_product_picker_lists_what_each_local_role_opens(client, auth, pampufa) -> None:
    service = pampufa.service()
    client.post(f"{API}/integration/providencias", json=providencia(), headers=headers(service))
    master = client.get(f"{API}/integration/products", headers=auth("master"))
    assert master.status_code == 200, master.text
    items = {p["id"]: p for p in master.json()["items"]}
    assert master.json()["items"][0]["id"] == "nagare"
    assert items["nagare"]["role"] == "master"
    assert items[PRODUCT]["role"] == "master"
    assert items[PRODUCT]["project"]["key"] == "SRADV"
    assert items[PRODUCT]["board"]["id"]
    admin = {
        p["id"]: p["role"]
        for p in client.get(f"{API}/integration/products", headers=auth("administrator")).json()[
            "items"
        ]
    }
    assert admin["nagare"] == "administrator" and admin[PRODUCT] == "viewer"
    editor = [
        p["id"]
        for p in client.get(f"{API}/integration/products", headers=auth("editor")).json()["items"]
    ]
    assert editor == ["nagare"]
    leitor = pampufa.person({PRODUCT: ["nagare.leitor"]})
    own = client.get(f"{API}/integration/products", headers=headers(leitor)).json()["items"]
    assert [(p["id"], p["role"]) for p in own] == [(PRODUCT, "viewer")]


def test_products_do_not_see_each_other(client, auth, pampufa) -> None:
    standalone = client.get(f"{API}/boards", headers=auth("master")).json()["items"]
    assert any(board["slug"] == "nagare-flow" for board in standalone)
    token = pampufa.person({PRODUCT: ["nagare.admin"]})
    inside = client.get(f"{API}/boards", headers=headers(token)).json()["items"]
    assert all(board["product_id"] == PRODUCT for board in inside)
    nagare_flow = next(board for board in standalone if board["slug"] == "nagare-flow")
    hidden = client.get(f"{API}/boards/{nagare_flow['id']}", headers=headers(token))
    assert hidden.status_code == 404


# ---------------------------------------------------------------------------
# providências become cards
# ---------------------------------------------------------------------------


def test_a_providencia_becomes_one_card_on_the_product_board(client, pampufa, db: Database) -> None:
    service = pampufa.service()
    person = {"sub": str(uuid.uuid4()), "email": "responsavel@grupo-sr.test", "nome": "Responsável"}
    body = providencia(responsavel=person)
    created = client.post(f"{API}/integration/providencias", json=body, headers=headers(service))
    assert created.status_code == 201, created.text
    card = created.json()["card"]
    assert card["key"].startswith("SRADV-")
    assert card["column"] == "Entrada"
    assert {"providencia", "financeiro", "extrato_atrasado"} <= set(card["tags"])
    assert card["assignee"]["email"] == "responsavel@grupo-sr.test"
    assert card["assignee"]["sub"] == person["sub"]

    again = client.post(f"{API}/integration/providencias", json=body, headers=headers(service))
    assert again.status_code == 200, "a retry returns the same card"
    assert again.json()["card"]["id"] == card["id"]

    link = client.get(f"{API}/integration/product", headers=headers(service)).json()["link"]
    assert link["project"]["key"] == "SRADV"
    names = [
        row["name"]
        for row in db.q(
            "SELECT name FROM columns WHERE board_id = ? ORDER BY position", link["board"]["id"]
        )
    ]
    assert names == ["Entrada", "A fazer", "Fazendo", "Aguardando terceiro", "Entregue"]
    stored = db.q1("SELECT due_date, service_class FROM cards WHERE id = ?", card["id"])
    assert stored["service_class"] == "fixed_date"
    assert stored["due_date"].startswith("2026-11-30")


def test_only_the_service_identity_creates_providencia_cards(client, pampufa) -> None:
    token = pampufa.person({PRODUCT: ["nagare.admin"]})
    response = client.post(
        f"{API}/integration/providencias", json=providencia(), headers=headers(token)
    )
    assert response.status_code == 403


def test_delivering_the_card_concludes_the_providencia(client, app, pampufa, db: Database) -> None:
    service = pampufa.service()
    body = providencia()
    card = client.post(
        f"{API}/integration/providencias", json=body, headers=headers(service)
    ).json()["card"]
    editor = pampufa.person({PRODUCT: ["nagare.editor"]})
    columns = columns_of(client, editor, card["board_id"])
    for name in ("A fazer", "Entregue"):
        moved = client.post(
            f"{API}/cards/{card['id']}/move",
            json={"to_column_id": columns[name]["id"]},
            headers=headers(editor),
        )
        assert moved.status_code == 200, moved.text

    pending = db.q1(
        "SELECT event, payload FROM webhook_outbox WHERE delivered_at IS NULL AND product_id = ? "
        "ORDER BY created_at DESC",
        PRODUCT,
    )
    assert pending is not None and pending["event"] == "cartao.entregue"

    pampufa.events.clear()
    assert deliver(app) >= 1
    sent = [payload for event, payload in pampufa.events if event == "cartao.entregue"]
    assert any(payload["providencia_id"] == body["providencia_id"] for payload in sent)
    state = client.get(
        f"{API}/integration/providencias/{body['providencia_id']}", headers=headers(service)
    ).json()["state"]
    assert state == "delivered"


def test_cause_resolved_at_origin_comments_and_tags_but_never_moves(client, pampufa) -> None:
    service = pampufa.service()
    body = providencia()
    card = client.post(
        f"{API}/integration/providencias", json=body, headers=headers(service)
    ).json()["card"]
    resolved = client.post(
        f"{API}/integration/providencias/{body['providencia_id']}/resolved-at-origin",
        json={"em": "2026-10-16T10:00:00Z", "origem": "Financeiro"},
        headers=headers(service),
    )
    assert resolved.status_code == 200, resolved.text
    out = resolved.json()
    assert out["changed"] is True and out["state"] == "resolved_at_origin"
    assert "resolvido-na-origem" in out["card"]["tags"]
    assert out["card"]["column"] == "Entrada", "the card never moves by itself (NG11)"
    comments = client.get(f"{API}/cards/{card['id']}/comments", headers=headers(service)).json()
    assert any("Resolvido na origem em 2026-10-16" in c["body"] for c in comments["items"])

    again = client.post(
        f"{API}/integration/providencias/{body['providencia_id']}/resolved-at-origin",
        json={},
        headers=headers(service),
    )
    assert again.json()["changed"] is False


DECIDED = {
    "em": "2026-12-30T10:00:00Z",
    "origem": "batoom",
    "concluir": True,
    "comentario": "Decidido: Textos aprovados.\nQuem decidiu: Pessoa de Teste.",
}


def _decision_card(client, service: str, **overrides: Any) -> tuple[dict[str, Any], dict[str, Any]]:
    body = providencia(servico="batoom", tipo="decisao_textos_produto", **overrides)
    card = client.post(
        f"{API}/integration/providencias", json=body, headers=headers(service)
    ).json()["card"]
    return body, card


def _resolve(client, service: str, body: dict[str, Any], payload: dict[str, Any]):
    return client.post(
        f"{API}/integration/providencias/{body['providencia_id']}/resolved-at-origin",
        json=payload,
        headers=headers(service),
    )


def test_a_decision_taken_at_origin_delivers_its_card(client, app, pampufa) -> None:
    """PPLAT-593: the card only existed for the decision; from Entrada straight to Entregue."""
    service = pampufa.service()
    body, card = _decision_card(client, service)
    resolved = _resolve(client, service, body, DECIDED)
    assert resolved.status_code == 200, resolved.text
    out = resolved.json()
    assert out["changed"] is True and out["state"] == "delivered"
    assert out["card"]["column"] == "Entregue" and out["card"]["delivered_at"]
    assert "resolvido-na-origem" not in out["card"]["tags"]
    comments = client.get(f"{API}/cards/{card['id']}/comments", headers=headers(service)).json()
    assert [c["body"] for c in comments["items"]] == [DECIDED["comentario"]]
    history = client.get(f"{API}/cards/{card['id']}/history", headers=headers(service)).json()
    assert history["movements"][-1]["note"] == "Concluído sozinho: a decisão foi tomada"

    pampufa.events.clear()
    deliver(app)
    sent = [p for event, p in pampufa.events if event == "cartao.entregue"]
    mine = [p for p in sent if p["providencia_id"] == body["providencia_id"]]
    assert len(mine) == 1 and mine[0]["resolvido_na_origem"] is True

    again = _resolve(client, service, body, DECIDED).json()
    assert again["changed"] is False and again["state"] == "delivered"
    comments = client.get(f"{API}/cards/{card['id']}/comments", headers=headers(service)).json()
    assert len(comments["items"]) == 1


def test_a_decided_card_that_cannot_move_is_only_marked(client, pampufa, db: Database) -> None:
    """PPLAT-593: with the project on hold nothing moves; what was decided is still written."""
    service = pampufa.service()
    body, card = _decision_card(client, service)
    project_id = db.q1("SELECT project_id FROM cards WHERE id = ?", card["id"])["project_id"]
    before = db.q1("SELECT status FROM projects WHERE id = ?", project_id)["status"]
    db.ex("UPDATE projects SET status = 'on_hold' WHERE id = ?", project_id)
    try:
        out = _resolve(client, service, body, DECIDED).json()
    finally:
        db.ex("UPDATE projects SET status = ? WHERE id = ?", before, project_id)
    assert out["changed"] is True and out["state"] == "resolved_at_origin"
    assert out["card"]["column"] == "Entrada" and "resolvido-na-origem" in out["card"]["tags"]
    comments = client.get(f"{API}/cards/{card['id']}/comments", headers=headers(service)).json()
    [text] = [c["body"] for c in comments["items"]]
    assert text.startswith("Decidido: Textos aprovados.") and "Confira e entregue" in text


def test_an_undone_decision_opens_a_card_linked_to_the_delivered_one(client, pampufa) -> None:
    """PPLAT-593: a delivered card never comes back; the new one says what it continues."""
    service = pampufa.service()
    body, card = _decision_card(client, service)
    _resolve(client, service, body, DECIDED)
    _, new = _decision_card(
        client,
        service,
        anterior_id=body["providencia_id"],
        contexto="A decisão anterior foi desfeita, e o caso espera de novo.",
    )
    assert new["id"] != card["id"] and new["column"] == "Entrada"
    full = client.get(f"{API}/cards/{new['id']}", headers=headers(service)).json()
    full = full.get("card", full)
    assert full["previous_card_id"] == card["id"]
    assert full["description"].startswith("A decisão anterior foi desfeita")


def test_archiving_the_card_discards_the_providencia(client, app, pampufa) -> None:
    service = pampufa.service()
    body = providencia()
    card = client.post(
        f"{API}/integration/providencias", json=body, headers=headers(service)
    ).json()["card"]
    admin = pampufa.person({PRODUCT: ["nagare.admin"]})
    archived = client.delete(f"{API}/cards/{card['id']}", headers=headers(admin))
    assert archived.status_code == 200, archived.text
    pampufa.events.clear()
    deliver(app)
    assert any(
        event == "cartao.arquivado" and payload["providencia_id"] == body["providencia_id"]
        for event, payload in pampufa.events
    )


def test_a_failed_webhook_is_retried_later(client, app, pampufa, db: Database) -> None:
    service = pampufa.service()
    card = client.post(
        f"{API}/integration/providencias", json=providencia(), headers=headers(service)
    ).json()["card"]
    admin = pampufa.person({PRODUCT: ["nagare.admin"]})
    client.delete(f"{API}/cards/{card['id']}", headers=headers(admin))

    pampufa.fail_webhooks = True
    try:
        assert deliver(app) == 0
    finally:
        pampufa.fail_webhooks = False
    row = db.q1(
        "SELECT id, attempts, last_error FROM webhook_outbox WHERE delivered_at IS NULL "
        "AND product_id = ? ORDER BY created_at DESC",
        PRODUCT,
    )
    assert row["attempts"] == 1 and "fora do ar" in row["last_error"]
    assert deliver(app) == 0, "not due yet: the backoff holds it"
    db.ex(
        "UPDATE webhook_outbox SET next_attempt_at = ? WHERE id = ?",
        "2020-01-01T00:00:00Z",
        row["id"],
    )
    assert deliver(app) >= 1
    assert db.scalar("SELECT delivered_at FROM webhook_outbox WHERE id = ?", row["id"]) is not None


# ---------------------------------------------------------------------------
# the flow lock (NG13) and the swap (NG14)
# ---------------------------------------------------------------------------


def test_product_board_flow_is_editable_until_the_first_card(client, pampufa) -> None:
    admin = pampufa.person({PRODUCT: ["nagare.admin"]})
    board = client.post(
        f"{API}/boards",
        json={"name": f"Fluxo {uuid.uuid4().hex[:6]}", "template": "providencias"},
        headers=headers(admin),
    )
    assert board.status_code == 201, board.text
    board_id = board.json()["id"]
    added = client.post(
        f"{API}/boards/{board_id}/columns",
        json={"name": "Revisão", "segment": "downstream", "kind": "queue"},
        headers=headers(admin),
    )
    assert added.status_code == 201, added.text

    columns = columns_of(client, admin, board_id)
    card = client.post(
        f"{API}/cards",
        json={"board_id": board_id, "title": "Primeira demanda"},
        headers=headers(admin),
    )
    assert card.status_code == 201, card.text

    locked = client.post(
        f"{API}/boards/{board_id}/columns",
        json={"name": "Outra", "segment": "downstream", "kind": "queue"},
        headers=headers(admin),
    )
    assert locked.status_code == 409
    assert locked.json()["error"]["code"] == "flow_locked"
    rekind = client.patch(
        f"{API}/columns/{columns['Revisão']['id']}",
        json={"kind": "activity"},
        headers=headers(admin),
    )
    assert rekind.status_code == 409 and rekind.json()["error"]["code"] == "flow_locked"
    delete = client.delete(f"{API}/columns/{columns['Revisão']['id']}", headers=headers(admin))
    assert delete.status_code == 409

    policy = client.patch(
        f"{API}/columns/{columns['Fazendo']['id']}",
        json={"wip_max": 4, "name": "Em andamento", "color": "#3b7ea1"},
        headers=headers(admin),
    )
    assert policy.status_code == 200, policy.text
    assert policy.json()["wip_max"] == 4 and policy.json()["name"] == "Em andamento"
    sle = client.patch(f"{API}/boards/{board_id}", json={"sle_days": 10}, headers=headers(admin))
    assert sle.status_code == 200, sle.text


def test_standalone_boards_keep_free_structure(client, auth, board_id: str) -> None:
    master = auth("master")
    added = client.post(
        f"{API}/boards",
        json={"name": f"Livre {uuid.uuid4().hex[:6]}", "template": "simple_delivery"},
        headers=master,
    ).json()
    client.post(f"{API}/cards", json={"board_id": added["id"], "title": "Um"}, headers=master)
    column = client.post(
        f"{API}/boards/{added['id']}/columns",
        json={"name": "Extra", "segment": "downstream", "kind": "queue"},
        headers=master,
    )
    assert column.status_code == 201, "the lock is for product boards only"
    client.delete(f"{API}/boards/{added['id']}?hard=true", headers=master)


def _payload(raw: Any) -> dict[str, Any]:
    """JSONB comes back decoded on Postgres, as text on SQLite."""
    return raw if isinstance(raw, dict) else json.loads(raw)


def test_a_new_flow_is_a_new_project_and_open_cards_move(client, pampufa, db: Database) -> None:
    service = pampufa.service()
    body = providencia()
    open_card = client.post(
        f"{API}/integration/providencias", json=body, headers=headers(service)
    ).json()["card"]
    old_link = client.get(f"{API}/integration/product", headers=headers(service)).json()["link"]

    admin = pampufa.person({PRODUCT: ["nagare.admin"]})
    project = client.post(
        f"{API}/projects",
        json={"name": "Providências · SR Adv v2", "key": f"SRA{uuid.uuid4().hex[:3].upper()}"},
        headers=headers(admin),
    )
    assert project.status_code == 201, project.text
    board = client.post(
        f"{API}/boards",
        json={"name": f"Providências v2 {uuid.uuid4().hex[:4]}", "template": "providencias"},
        headers=headers(admin),
    )
    swap = client.put(
        f"{API}/integration/product",
        json={
            "project_id": project.json()["id"],
            "board_id": board.json()["id"],
            "motivo": "Fluxo com etapa de revisão",
        },
        headers=headers(admin),
    )
    assert swap.status_code == 200, swap.text
    assert swap.json()["moved_cards"] >= 1
    assert swap.json()["link"]["board"]["id"] == board.json()["id"]

    moved = client.get(
        f"{API}/integration/providencias/{body['providencia_id']}", headers=headers(service)
    ).json()["card"]
    assert moved["board_id"] == board.json()["id"], "the providência follows the new card"
    assert moved["id"] != open_card["id"]
    assert db.scalar("SELECT archived FROM cards WHERE id = ?", open_card["id"])
    assert db.scalar("SELECT read_only FROM boards WHERE id = ?", old_link["board"]["id"])
    # The Pampufa learns the new key and link; archiving the old card discards nothing.
    rows = db.q(
        "SELECT event, payload FROM webhook_outbox WHERE product_id = ? ORDER BY created_at",
        PRODUCT,
    )
    decoded = [(r["event"], _payload(r["payload"])) for r in rows]
    [(event, payload)] = [
        (e, p) for e, p in decoded if p["providencia_id"] == body["providencia_id"]
    ]
    assert event == "cartao.movido"
    assert payload["cartao_id"] == moved["id"] and payload["cartao_chave"] == moved["key"]
    assert payload["cartao_url"].endswith(f"/card/{moved['key']}"), "the new card's page"
    assert payload["cartao_anterior_chave"] == open_card["key"]

    old_columns = db.q(
        "SELECT id FROM columns WHERE board_id = ? ORDER BY position", old_link["board"]["id"]
    )
    refused = client.post(
        f"{API}/cards",
        json={"board_id": old_link["board"]["id"], "title": "Tarde demais"},
        headers=headers(admin),
    )
    assert refused.status_code == 409
    assert refused.json()["error"]["code"] == "board_read_only"
    assert old_columns, "the old board keeps its structure and history"

    next_one = client.post(
        f"{API}/integration/providencias", json=providencia(), headers=headers(service)
    ).json()["card"]
    assert next_one["board_id"] == board.json()["id"], "new providências go to the new flow"


def test_gestor_reads_every_product_but_does_not_write(client, pampufa) -> None:
    gestor = pampufa.person({"pampufa": ["pampufa.gestor"]})
    boards = client.get(f"{API}/boards", headers=headers(gestor, product=OTHER))
    assert boards.status_code == 200
    me = client.get(f"{API}/auth/me", headers=headers(gestor, product=OTHER)).json()
    assert me["role"] == "viewer"
    write = client.post(
        f"{API}/boards", json={"name": "Não pode", "template": "blank"}, headers=headers(gestor)
    )
    assert write.status_code == 403


def test_another_product_cannot_reach_this_products_card(client, pampufa) -> None:
    service = pampufa.service()
    card = client.post(
        f"{API}/integration/providencias", json=providencia(), headers=headers(service)
    ).json()["card"]
    other = pampufa.person({OTHER: ["nagare.admin"]})
    assert client.get(f"{API}/cards/{card['id']}", headers=headers(other, OTHER)).status_code == 404
    assert (
        client.get(
            f"{API}/integration/providencias/{card['id']}", headers=headers(service, OTHER)
        ).status_code
        == 404
    )


# ---------------------------------------------------------------------------
# what the React screens need (N2)
# ---------------------------------------------------------------------------


def test_people_of_the_product_come_from_the_pampufa(client, pampufa, db: Database) -> None:
    """17/10/2026: the assignee picker lists the product's nagare.* people, even
    those who never opened the Nagare. Since the audit of 09/11/2026 listing them
    writes nothing: the user is created when a card is assigned to them."""
    from backend.app.integration import forget_people

    newcomer = str(uuid.uuid4())
    pampufa.directory[PRODUCT] = [
        {
            "sub": newcomer,
            "email": "Nova@Grupo-SR.test",
            "nome": "Nova Pessoa",
            "papeis": ["nagare.editor"],
        },
    ]
    forget_people()
    editor = pampufa.person({PRODUCT: ["nagare.editor"]})
    out = client.get(f"{API}/integration/people", headers=headers(editor))
    assert out.status_code == 200, out.text
    body = out.json()
    assert body["source"] == "pampufa"
    [person] = body["people"]
    assert (person["email"], person["sub"], person["roles"]) == (
        "nova@grupo-sr.test",
        newcomer,
        ["nagare.editor"],
    )
    assert db.scalar("SELECT count(*) FROM users WHERE external_subject = ?", newcomer) == 0

    service = pampufa.service()
    card = client.post(
        f"{API}/integration/providencias", json=providencia(), headers=headers(service)
    ).json()["card"]
    assigned = client.patch(
        f"{API}/cards/{card['id']}", json={"assignee_id": person["id"]}, headers=headers(editor)
    )
    assert assigned.status_code == 200, assigned.text
    assert assigned.json()["assignee_id"] == person["id"]
    created = db.q1("SELECT role, email FROM users WHERE id = ?", person["id"])
    assert (created["role"], created["email"]) == ("viewer", "nova@grupo-sr.test")
    forget_people()
    again = client.get(f"{API}/integration/people", headers=headers(editor)).json()["people"]
    assert [p["id"] for p in again] == [person["id"]], "the id does not change"

    pampufa.directory[OTHER] = []
    other = pampufa.person({OTHER: ["nagare.leitor"]})
    assert (
        client.get(f"{API}/integration/people", headers=headers(other, OTHER)).json()["people"]
        == []
    )


def test_the_standalone_nagare_lists_its_own_users(client, auth) -> None:
    out = client.get(f"{API}/integration/people", headers=auth("master")).json()
    assert out["source"] == "local"
    assert out["people"] and all(p["roles"] != ["system"] for p in out["people"])


def test_language_defaults_by_the_way_in_and_follows_the_choice(client, auth, pampufa) -> None:
    """Portuguese through the Pampufa, English on the local login. The person's choice is
    kept on the user (every device) and only applies to the standalone Nagare: inside the
    Pampufa everything is Portuguese (SR GJ 4.7, 04/11/2026)."""
    person = pampufa.person({PRODUCT: ["nagare.leitor"]})
    me = client.get(f"{API}/auth/me", headers=headers(person)).json()
    assert (me["locale"], me["locale_chosen"], me["via"], me["product_id"]) == (
        "pt-BR",
        None,
        "pampufa",
        PRODUCT,
    )
    assert client.get(f"{API}/auth/me", headers=auth("master")).json()["locale"] == "en"

    chosen = client.patch(f"{API}/auth/me", json={"locale": "en"}, headers=headers(person))
    assert chosen.status_code == 200, chosen.text
    me = client.get(f"{API}/auth/me", headers=headers(person)).json()
    assert (me["locale"], me["locale_chosen"]) == ("pt-BR", "en")
    master = auth("master")
    assert (
        client.patch(f"{API}/auth/me", json={"locale": "pt-BR"}, headers=master).status_code == 200
    )
    assert client.get(f"{API}/auth/me", headers=master).json()["locale"] == "pt-BR"
    client.patch(f"{API}/auth/me", json={"locale": None}, headers=master)
    back = client.patch(f"{API}/auth/me", json={"locale": None}, headers=headers(person)).json()
    assert (back["locale"], back["locale_chosen"]) == ("pt-BR", None)
    refused = client.patch(f"{API}/auth/me", json={"locale": "fr"}, headers=headers(person))
    assert refused.status_code == 422


def test_errors_are_also_problem_json_for_the_platform(client, pampufa) -> None:
    """``@pampufa/ui`` reads title/status/codigo and renews on auth.token_expirado."""
    person = pampufa.person({PRODUCT: ["nagare.leitor"]})
    missing = client.get(f"{API}/cards/{uuid.uuid4()}", headers=headers(person))
    body = missing.json()
    assert missing.status_code == 404
    assert body["status"] == 404 and body["codigo"] == body["error"]["code"] and body["title"]

    expired = pampufa.token(
        str(uuid.uuid4()), {PRODUCT: ["nagare.leitor"]}, exp=int(time.time()) - 60
    )
    out = client.get(f"{API}/boards", headers=headers(expired))
    assert out.status_code == 401
    assert (out.json()["codigo"], out.json()["error"]["code"]) == (
        "auth.token_expirado",
        "token_expired",
    )


def test_stages_read_any_flow_the_same_way() -> None:
    from backend.app.integration import stages_of

    def col(id_: str, segment: str, kind: str) -> dict[str, Any]:
        return {"id": id_, "segment": segment, "kind": kind}

    flow = [
        col("in", "upstream", "queue"),
        col("todo", "downstream", "queue"),
        col("doing", "downstream", "activity"),
        col("wait", "downstream", "queue"),
        col("review", "downstream", "activity"),
        col("done", "downstream", "done"),
    ]
    assert stages_of(flow) == {
        "in": "entrada",
        "todo": "a_fazer",
        "doing": "fazendo",
        "wait": "aguardando",
        "review": "fazendo",
        "done": "entregue",
    }


def test_the_consolidated_board_shows_each_product_once(client, pampufa) -> None:
    """The gestor sees every linked product by stage; a product person, only theirs."""
    service = pampufa.service()
    mine = client.post(
        f"{API}/integration/providencias", json=providencia(), headers=headers(service)
    ).json()["card"]
    theirs = client.post(
        f"{API}/integration/providencias",
        json=providencia(produto_nome="SR GJ"),
        headers=headers(service, OTHER),
    ).json()["card"]

    gestor = pampufa.person({"pampufa": ["pampufa.gestor"]})
    out = client.get(f"{API}/integration/overview", headers=headers(gestor, "pampufa"))
    assert out.status_code == 200, out.text
    body = out.json()
    assert body["stages"] == ["entrada", "a_fazer", "fazendo", "aguardando", "entregue"]
    lanes = {lane["product_id"]: lane for lane in body["products"]}
    assert {PRODUCT, OTHER} <= set(lanes)
    keys = [c["key"] for lane in body["products"] for c in lane["cards"]]
    assert len(keys) == len(set(keys)), "no card twice"
    card = next(c for c in lanes[PRODUCT]["cards"] if c["id"] == mine["id"])
    assert (card["stage"], card["column"]) == ("entrada", "Entrada")
    assert lanes[PRODUCT]["counts"]["entrada"] >= 1
    assert lanes[PRODUCT]["wip"]["fazendo"] == 3

    leitor = pampufa.person({PRODUCT: ["nagare.leitor"]})
    own = client.get(f"{API}/integration/overview", headers=headers(leitor)).json()
    assert [lane["product_id"] for lane in own["products"]] == [PRODUCT]
    assert theirs["id"] not in {c["id"] for c in own["products"][0]["cards"]}


def test_the_board_says_whether_its_flow_is_locked(client, pampufa) -> None:
    """N2: the screens offer only the edits the lock allows (NG13)."""
    admin = pampufa.person({PRODUCT: ["nagare.admin"]})
    board = client.post(
        f"{API}/boards",
        json={"name": f"Trava {uuid.uuid4().hex[:6]}", "template": "providencias"},
        headers=headers(admin),
    ).json()
    before = client.get(f"{API}/boards/{board['id']}", headers=headers(admin)).json()
    assert (before["product_board"], before["flow_locked"], before["read_only"]) == (
        True,
        False,
        False,
    )
    assert before["product_id"] == PRODUCT
    client.post(
        f"{API}/cards", json={"board_id": board["id"], "title": "Um"}, headers=headers(admin)
    )
    after = client.get(f"{API}/boards/{board['id']}", headers=headers(admin)).json()
    assert after["flow_locked"] is True


def test_platform_cards_open_in_the_tarefas_module(monkeypatch) -> None:
    from backend.app.config import settings
    from backend.app.integration import card_url

    card = {"id": "c1", "key": "SRADV-101", "board_id": "b1", "product_id": PRODUCT}
    monkeypatch.setattr(settings, "screens_url", "http://gw/grupo-sr")
    monkeypatch.setattr(settings, "public_url", "http://gw/nagare/kanban")
    # 24/11/2026: the card's own page, by its key.
    assert card_url(card) == "http://gw/grupo-sr/sr-adv/tarefas/cartao/SRADV-101"
    standalone = {**card, "key": "PPLAT-404", "product_id": "nagare"}
    assert card_url(standalone) == "http://gw/nagare/kanban/card/PPLAT-404"
    monkeypatch.setattr(settings, "screens_url", "")
    assert card_url(card) == "http://gw/nagare/kanban/sr-adv/card/SRADV-101", (
        "the product goes along"
    )
    assert card_url({**card, "key": None}) == "http://gw/nagare/kanban/sr-adv/card/c1", (
        "id as fallback"
    )


def test_the_tarefas_screens_are_served_under_the_platform_path(
    client, tmp_path, monkeypatch
) -> None:
    """N2: the gateway keeps /grupo-sr/; the Nagare answers the build and the screens."""
    from backend.app.config import settings

    (tmp_path / "assets").mkdir()
    (tmp_path / "index.html").write_text("<div id=root></div>", encoding="utf-8")
    (tmp_path / "assets" / "app.js").write_text("console.log(1)", encoding="utf-8")
    monkeypatch.setattr(settings, "screens_dir", tmp_path)

    for path in (
        "/grupo-sr/sr-adv/tarefas",
        "/grupo-sr/sr-adv/tarefas/quadro/x",
        "/grupo-sr/sr-adv/tarefas/cartao/SRADV-101",
        "/grupo-sr/pampufa/tarefas",
    ):
        page = client.get(path)
        assert page.status_code == 200 and "root" in page.text, path
    asset = client.get("/grupo-sr/_nagare/assets/app.js")
    assert asset.status_code == 200 and "javascript" in asset.headers["content-type"]
    assert client.get("/grupo-sr/_nagare/../pyproject.toml").status_code == 404
    assert client.get("/grupo-sr/sr-adv/financeiro").status_code == 404


# ---------------------------------------------------------------------------
# isolation fixes of 17/10/2026 (found while rewriting docs/API.md)
# ---------------------------------------------------------------------------

STANDALONE_ONLY = (
    ("GET", "/users"),
    ("GET", "/users/roles"),
    ("GET", "/workspace"),
    ("PATCH", "/workspace"),
    ("GET", "/flags"),
    ("GET", "/plans"),
    ("GET", "/simulator/boards"),
    ("GET", "/simulator/runs"),
)


@pytest.mark.parametrize(("method", "path"), STANDALONE_ONLY)
def test_admin_and_simulator_are_not_reachable_through_the_pampufa(
    client, auth, pampufa, method: str, path: str
) -> None:
    token = pampufa.person({PRODUCT: ["nagare.admin"]})
    response = client.request(method, f"{API}{path}", headers=headers(token), json={})
    assert response.status_code == 403, response.text
    assert response.json()["error"]["code"] == "standalone_only"
    if method == "GET":
        assert client.get(f"{API}{path}", headers=auth("master")).status_code == 200


def test_a_providencia_of_another_product_is_refused(client, pampufa) -> None:
    service = pampufa.service()
    body = providencia()
    created = client.post(f"{API}/integration/providencias", json=body, headers=headers(service))
    assert created.status_code == 201, created.text
    elsewhere = client.post(
        f"{API}/integration/providencias", json=body, headers=headers(service, OTHER)
    )
    assert elsewhere.status_code == 409, elsewhere.text
    assert elsewhere.json()["error"]["code"] == "providencia_in_other_product"
    assert created.json()["card"]["id"] not in elsewhere.text


def test_a_pampufa_token_is_not_traded_for_a_local_one(client, pampufa) -> None:
    token = pampufa.person({PRODUCT: ["nagare.editor"]})
    response = client.post(f"{API}/auth/refresh", headers=headers(token))
    assert response.status_code == 400, response.text
    assert response.json()["error"]["code"] == "refresh_through_pampufa"


def test_an_unknown_api_route_is_problem_json_too(client) -> None:
    response = client.get(f"{API}/nothing-here")
    body = response.json()
    assert response.status_code == 404
    assert body["error"]["code"] == "not_found"
    assert (body["status"], body["codigo"]) == (404, "not_found") and body["title"]


def test_the_team_creates_the_product_board_without_a_providencia(
    client, pampufa, database_url: str
) -> None:
    """SR GJ 4.3: "Criar o quadro" in Tarefas makes the same board the providências use."""
    product = "sr-gj-quadro"
    try:
        leitor = pampufa.person({product: ["nagare.leitor"]})
        refused = client.post(
            f"{API}/integration/product/board", json={}, headers=headers(leitor, product)
        )
        assert refused.status_code == 403

        editor = pampufa.person({product: ["nagare.editor"]})
        body = {"produto_nome": "SR Gestão Jurídica"}
        created = client.post(
            f"{API}/integration/product/board", json=body, headers=headers(editor, product)
        )
        assert created.status_code == 201, created.text
        link = created.json()["link"]
        assert link["board"]["name"] == "Tarefas · SR Gestão Jurídica"
        assert link["project"]["key"] == "SRGJQUADRO"
        assert created.json()["history"][-1]["reason"] == "Quadro criado em Tarefas"

        again = client.post(
            f"{API}/integration/product/board", json=body, headers=headers(editor, product)
        )
        assert again.status_code == 200
        assert again.json()["link"]["board_id"] == link["board_id"]

        # The team writes a task on it straight away.
        board = client.get(
            f"{API}/boards/{link['board_id']}", headers=headers(editor, product)
        ).json()
        first = board["columns"][0]
        card = client.post(
            f"{API}/cards",
            json={
                "board_id": link["board_id"],
                "column_id": first["id"],
                "title": "Minuta do parecer",
            },
            headers=headers(editor, product),
        )
        assert card.status_code == 201, card.text
    finally:
        _remove_products(database_url, (product,))


def test_projeto_do_sr_gj_ligado_com_horas_e_metricas(client, pampufa, database_url: str) -> None:
    """GJ-1, GJ-4 e D45: o SR GJ cria o projeto ligado; a equipe lanca horas no cartao; a
    cobranca le as horas do mes; a leitura por pessoa, projeto e cliente soma tudo."""
    product = "sr-gj-horas"
    try:
        servico = pampufa.token("servico:sr-adv", {product: ["system"]})
        corpo = {
            "name": "Motiva",
            "key": "mtv",
            "status": "active",
            "client_name": "De Castro Advogados",
            "url": "/grupo-sr/sr-gj/projetos/p1",
            "novo_url": "/grupo-sr/sr-gj/projetos?novo=1",
        }
        r = client.put(
            f"{API}/integration/projects/sradv/p1", json=corpo, headers=headers(servico, product)
        )
        assert r.status_code == 200, r.text
        projeto = r.json()["project_id"]
        again = client.put(
            f"{API}/integration/projects/sradv/p1",
            json={**corpo, "status": "on_hold"},
            headers=headers(servico, product),
        )
        assert again.json()["project_id"] == projeto  # mesmo projeto, atualizado

        admin = pampufa.person({product: ["nagare.admin"]})
        editor = pampufa.person({product: ["nagare.editor"]})
        lido = client.get(f"{API}/projects/{projeto}", headers=headers(admin, product)).json()
        assert (lido["client_name"], lido["managed_elsewhere"], lido["status"]) == (
            "De Castro Advogados",
            True,
            "on_hold",
        )
        r = client.patch(
            f"{API}/projects/{projeto}", json={"name": "Outro"}, headers=headers(admin, product)
        )
        assert r.status_code == 409 and r.json()["codigo"] == "project_managed_elsewhere"

        quadro = client.post(
            f"{API}/integration/product/board", json={}, headers=headers(editor, product)
        ).json()["link"]
        coluna = client.get(
            f"{API}/boards/{quadro['board_id']}", headers=headers(editor, product)
        ).json()["columns"][0]
        cartao = client.post(
            f"{API}/cards",
            json={
                "board_id": quadro["board_id"],
                "column_id": coluna["id"],
                "title": "Relatório de produtividade",
                "project_id": projeto,
            },
            headers=headers(editor, product),
        ).json()
        for minutos in (90, 30):
            r = client.post(
                f"{API}/cards/{cartao['id']}/time",
                json={"worked_on": "2026-11-03", "minutes": minutos, "description": "levantamento"},
                headers=headers(editor, product),
            )
            assert r.status_code == 201, r.text
        horas = client.get(f"{API}/cards/{cartao['id']}/time", headers=headers(editor, product))
        assert horas.json()["total_minutes"] == 120

        cobranca = client.get(
            f"{API}/integration/time",
            params={"from": "2026-11-01", "to": "2026-11-30", "project_id": projeto},
            headers=headers(servico, product),
        ).json()
        assert cobranca["total_minutes"] == 120
        assert cobranca["items"][0]["card_title"] == "Relatório de produtividade"
        # NGK-124: sem limit vem tudo; com limit, a página e o total de minutos do período
        assert len(cobranca["items"]) == 2 and cobranca["has_more"] is False
        pagina = client.get(
            f"{API}/integration/time",
            params={"from": "2026-11-01", "to": "2026-11-30", "project_id": projeto, "limit": 1},
            headers=headers(servico, product),
        ).json()
        assert len(pagina["items"]) == 1
        assert (pagina["total"], pagina["has_more"], pagina["total_minutes"]) == (2, True, 120)
        # GJ-6: o Financeiro le as horas por projeto ligado, pelo id do SR GJ.
        por_projeto = client.get(
            f"{API}/integration/time/by-external",
            params={"source": "sradv", "from": "2026-11-01"},
            headers=headers(servico, product),
        ).json()
        assert por_projeto["items"] == [{"external_id": "p1", "minutes": 120}]
        assert (
            client.get(
                f"{API}/integration/time/by-external",
                params={"source": "sradv"},
                headers=headers(editor, product),
            ).status_code
            == 403
        )

        leitura = client.get(
            f"{API}/metrics/people",
            params={"from": "2026-11-01", "to": "2026-11-30"},
            headers=headers(editor, product),
        ).json()
        assert leitura["total_minutes"] == 120
        assert leitura["clients"][0]["client_name"] == "De Castro Advogados"
        assert leitura["projects"][0]["minutes"] == 120
    finally:
        _remove_products(database_url, (product,))


# ---------------------------------------------------------------------------
# fix-15 e fix-16 da auditoria (10/11/2026)
# ---------------------------------------------------------------------------


def test_a_flag_off_in_the_product_closes_its_routes(client, auth, board_id: str, pampufa) -> None:
    """D46: a rota com a flag no decorator le as flags do produto, nao as da conta."""
    created = client.post(
        f"{API}/integration/providencias", json=providencia(), headers=headers(pampufa.service())
    )
    assert created.status_code in (200, 201), created.text
    product_board = created.json()["card"]["board_id"]
    admin = pampufa.person({PRODUCT: ["nagare.admin"]})
    cfd = f"{API}/boards/{product_board}/metrics/cfd"
    assert client.get(cfd, headers=headers(admin)).status_code == 200

    master_adv = {**auth("master"), "X-Produto": PRODUCT}
    off = client.patch(
        f"{API}/flags/metrics_advanced", json={"is_enabled": False}, headers=master_adv
    )
    assert off.status_code == 200, off.text
    try:
        denied = client.get(cfd, headers=headers(admin))
        assert denied.status_code == 403, denied.text
        assert denied.json()["error"]["code"] == "feature_disabled"
        # A conta segue com a flag ligada, e o quadro dela continua respondendo.
        account = client.get(f"{API}/flags/effective", headers=auth("master")).json()
        assert account["metrics_advanced"] is True
        own = client.get(f"{API}/boards/{board_id}/metrics/cfd", headers=auth("master"))
        assert own.status_code == 200, own.text
    finally:
        client.patch(f"{API}/flags/metrics_advanced", json={"is_enabled": True}, headers=master_adv)


@pytest.mark.parametrize("prazo", ["30/11/2026", "2026-13-01", "amanha"])
def test_an_invalid_deadline_is_a_422_not_a_500(client, pampufa, prazo: str) -> None:
    """A Pampufa nao deve repetir para sempre uma providencia com data invalida."""
    body = providencia(prazo=prazo)
    response = client.post(
        f"{API}/integration/providencias", json=body, headers=headers(pampufa.service())
    )
    assert response.status_code == 422, response.text
    assert "prazo" in response.text
    where = client.get(
        f"{API}/integration/providencias/{body['providencia_id']}",
        headers=headers(pampufa.service()),
    )
    assert where.status_code == 404, "nada foi gravado"


def test_a_deadline_as_a_timestamp_keeps_its_day(client, pampufa, db: Database) -> None:
    created = client.post(
        f"{API}/integration/providencias",
        json=providencia(prazo="2026-11-30T23:00:00-03:00"),
        headers=headers(pampufa.service()),
    )
    assert created.status_code == 201, created.text
    stored = db.q1("SELECT due_date FROM cards WHERE id = ?", created.json()["card"]["id"])
    assert str(stored["due_date"]).startswith("2026-11-30")


def test_an_invalid_resolution_moment_is_a_422(client, pampufa) -> None:
    service = pampufa.service()
    body = providencia()
    created = client.post(f"{API}/integration/providencias", json=body, headers=headers(service))
    assert created.status_code == 201, created.text
    path = f"{API}/integration/providencias/{body['providencia_id']}/resolved-at-origin"
    bad = client.post(
        path, json={"em": "30/11/2026 10:00", "origem": "financeiro"}, headers=headers(service)
    )
    assert bad.status_code == 422, bad.text
    good = client.post(
        path,
        json={"em": "2026-11-09T22:30:00-03:00", "origem": "financeiro"},
        headers=headers(service),
    )
    assert good.status_code == 200, good.text


@pytest.mark.parametrize(
    "path",
    [
        "/integration/time?from=30/11/2026&to=2026-12-01",
        "/integration/time/by-external?source=sradv&from=2026-11-01&to=30/11/2026",
        "/integration/overview/metrics?from=30/11/2026",
    ],
)
def test_invalid_period_dates_are_a_422(client, pampufa, path: str) -> None:
    response = client.get(f"{API}{path}", headers=headers(pampufa.service()))
    assert response.status_code == 422, response.text


def test_card_dates_from_the_screens_are_validated(client, auth, board_id: str) -> None:
    master = auth("master")
    bad = client.post(
        f"{API}/cards",
        json={"board_id": board_id, "title": "Prazo torto", "due_date": "30/11/2026"},
        headers=master,
    )
    assert bad.status_code == 422, bad.text
    assert client.get(f"{API}/cards?due_before=30/11/2026", headers=master).status_code == 422
    assert client.get(f"{API}/cards?due_before=2026-11-30", headers=master).status_code == 200


# ---------------------------------------------------------------------------
# Auditoria de 09/11/2026: achados médios e baixos
# ---------------------------------------------------------------------------


def test_the_product_board_is_neither_archived_nor_deleted(client, auth, pampufa) -> None:
    service = pampufa.service()
    created = client.post(
        f"{API}/integration/providencias", json=providencia(), headers=headers(service)
    )
    assert created.status_code in (200, 201), created.text
    link = client.get(f"{API}/integration/product", headers=headers(service)).json()["link"]
    board_id = link["board"]["id"]
    admin = pampufa.person({PRODUCT: ["nagare.admin"]})

    archived = client.patch(
        f"{API}/boards/{board_id}", json={"archived": True}, headers=headers(admin)
    )
    assert archived.status_code == 409, archived.text
    assert archived.json()["error"]["code"] == "board_linked_to_product"

    soft = client.delete(f"{API}/boards/{board_id}", headers=headers(admin))
    assert soft.status_code == 409, soft.text

    master = auth("master") | {"X-Produto": PRODUCT}
    hard = client.delete(f"{API}/boards/{board_id}?hard=true", headers=master)
    assert hard.status_code == 409, hard.text
    assert hard.json()["error"]["code"] == "board_linked_to_product"

    renamed = client.patch(
        f"{API}/boards/{board_id}", json={"name": "Fluxo do SR Adv"}, headers=headers(admin)
    )
    assert renamed.status_code == 200, renamed.text


def _parallel(calls: int, fn) -> list[Any]:
    from concurrent.futures import ThreadPoolExecutor

    with ThreadPoolExecutor(max_workers=calls) as pool:
        return list(pool.map(lambda _: fn(), range(calls)))


def _postgres(client) -> bool:
    return client.app.state.database.url.startswith("postgresql")


def test_a_providencia_retried_at_once_makes_one_card(client, pampufa, db: Database) -> None:
    service = pampufa.service()
    body = providencia()
    responses = _parallel(
        6,
        lambda: client.post(f"{API}/integration/providencias", json=body, headers=headers(service)),
    )
    statuses = sorted(r.status_code for r in responses)
    texts = [r.text for r in responses]
    if _postgres(client):
        assert statuses == [200] * 5 + [201], texts
        assert len({r.json()["card"]["id"] for r in responses}) == 1
    else:
        assert set(statuses) <= {200, 201, 409}, texts
    refs = db.q("SELECT id FROM external_refs WHERE external_id = ?", body["providencia_id"])
    assert len(refs) == 1


def test_the_first_providencias_of_a_new_product_share_one_link(
    client, pampufa, database_url: str, db: Database
) -> None:
    _remove_products(database_url, (OTHER,))
    service = pampufa.service()
    responses = _parallel(
        4,
        lambda: client.post(
            f"{API}/integration/providencias",
            json=providencia(produto_nome="SR GJ"),
            headers=headers(service, OTHER),
        ),
    )
    statuses = [r.status_code for r in responses]
    if _postgres(client):
        assert statuses == [201] * 4, [r.text for r in responses]
    else:
        assert set(statuses) <= {201, 409}, [r.text for r in responses]
    assert len(db.q("SELECT * FROM product_links WHERE product_id = ?", OTHER)) == 1
    assert len(db.q("SELECT * FROM projects WHERE product_id = ?", OTHER)) == 1
    _remove_products(database_url, (OTHER,))


def test_an_unknown_assignee_is_still_a_404(client, pampufa) -> None:
    service = pampufa.service()
    card = client.post(
        f"{API}/integration/providencias", json=providencia(), headers=headers(service)
    ).json()["card"]
    editor = pampufa.person({PRODUCT: ["nagare.editor"]})
    response = client.patch(
        f"{API}/cards/{card['id']}",
        json={"assignee_id": str(uuid.uuid4())},
        headers=headers(editor),
    )
    assert response.status_code == 404, response.text
    assert response.json()["error"]["code"] == "user_not_found"


def test_the_first_requests_of_a_new_person_create_one_user(client, pampufa, db: Database) -> None:
    token = pampufa.person({PRODUCT: ["nagare.editor"]})
    responses = _parallel(6, lambda: client.get(f"{API}/auth/me", headers=headers(token)))
    assert [r.status_code for r in responses] == [200] * 6, [r.text for r in responses]
    sub = jwt.decode(token, options={"verify_signature": False})["sub"]
    assert db.scalar("SELECT count(*) FROM users WHERE external_subject = ?", sub) == 1


def _outbox_rows(db: Database, *events: str) -> list[str]:
    """Pending notifications written straight into the outbox, due now."""
    ids = []
    for event in events:
        row_id = str(uuid.uuid4())
        db.ex(
            "INSERT INTO webhook_outbox (id, event, product_id, payload, created_at, attempts, "
            "next_attempt_at) VALUES (?, ?, ?, ?, ?, 0, ?)",
            row_id,
            event,
            PRODUCT,
            json.dumps({"marca": row_id}),
            "2020-01-01T00:00:00Z",
            "2020-01-01T00:00:00Z",
        )
        ids.append(row_id)
    return ids


def _deliver_with(app, gateway, rounds: int = 1) -> list[int]:
    """``rounds`` delivery rounds at once, each on its own session, with ``gateway``."""
    from backend.app.db import Database as AppDatabase

    async def run() -> list[int]:
        database = AppDatabase(app.state.database.url)
        try:
            return list(
                await asyncio.gather(
                    *(deliver_pending(database.sessions, gateway) for _ in range(rounds))
                )
            )
        finally:
            await database.dispose()

    return asyncio.run(run())


def test_an_unexpected_webhook_error_fails_only_its_row(client, app, pampufa, db) -> None:
    deliver(app)  # nothing else pending
    broken, fine = _outbox_rows(db, "teste.quebra", "teste.ok")

    class Gateway:
        def __init__(self) -> None:
            self.sent: list[str] = []

        async def post_event(self, event: str, payload: dict[str, Any]) -> None:
            if event == "teste.quebra":
                raise RuntimeError("bug no cliente")
            self.sent.append(payload["marca"])

    gateway = Gateway()
    assert _deliver_with(app, gateway) == [1]
    assert gateway.sent == [fine]
    row = db.q1(
        "SELECT attempts, last_error, next_attempt_at FROM webhook_outbox WHERE id = ?", broken
    )
    assert row["attempts"] == 1 and "bug no cliente" in row["last_error"]
    assert str(row["next_attempt_at"]) > "2026", "backed off, not first in line again"
    assert db.scalar("SELECT delivered_at FROM webhook_outbox WHERE id = ?", fine) is not None
    db.ex("DELETE FROM webhook_outbox WHERE id IN (?, ?)", broken, fine)


def test_two_delivery_workers_never_send_the_same_notification(client, app, pampufa, db) -> None:
    if not _postgres(client):
        pytest.skip("SQLite: one process, one writer; the row lock is PostgreSQL's")
    deliver(app)
    ids = _outbox_rows(db, *(f"teste.paralelo.{n}" for n in range(6)))

    class SlowGateway:
        def __init__(self) -> None:
            self.sent: list[str] = []

        async def post_event(self, event: str, payload: dict[str, Any]) -> None:
            await asyncio.sleep(0.05)
            self.sent.append(payload["marca"])

    gateway = SlowGateway()
    counts = _deliver_with(app, gateway, rounds=3)
    assert sum(counts) == 6
    assert sorted(gateway.sent) == sorted(ids), "each one exactly once"
    db.ex(f"DELETE FROM webhook_outbox WHERE id IN ({', '.join('?' * len(ids))})", *ids)
