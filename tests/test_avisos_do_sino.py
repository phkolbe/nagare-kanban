"""Avisos do sino sobre cartoes (NGK-126, decisoes R26-R31 do Paulo, 29/11/2026).

- cartao bloqueado avisa o responsavel; sem responsavel, o master e os administradores;
  quem bloqueou nunca e avisado;
- mencao ``@Nome`` escolhida na lista avisa a pessoa (so com o ``@Nome`` no texto);
- o cartao comprometido e nao entregue que passou do SLE avisa uma vez;
- so quadros operacionais do Nagare sozinho; o texto sai na lingua de quem recebe.
"""

from __future__ import annotations

import asyncio
import uuid
from collections.abc import Iterator
from datetime import timedelta
from typing import Any

import pytest

from sqlhelper import Database

API = "/api/v1"


@pytest.fixture()
def master(auth) -> dict[str, str]:
    return auth("master")


@pytest.fixture()
def quadro(client, master) -> Iterator[dict[str, Any]]:
    """``simple_delivery`` com SLE de 7 dias: Backlog → In Progress (compromisso) → Done."""
    body = {
        "name": f"Avisos {uuid.uuid4().hex[:8]}",
        "kind": "operational",
        "template": "simple_delivery",
    }
    response = client.post(f"{API}/boards", json=body, headers=master)
    assert response.status_code == 201, response.text
    board = response.json()
    assert (
        client.patch(
            f"{API}/boards/{board['id']}", json={"sle_days": 7}, headers=master
        ).status_code
        == 200
    )
    yield board
    client.delete(f"{API}/boards/{board['id']}?hard=true", headers=master)


def coluna(board: dict[str, Any], nome: str) -> str:
    return next(c["id"] for c in board["columns"] if c["name"] == nome)


def novo(client, headers, board, nome_coluna="Backlog", **extra) -> dict[str, Any]:
    body = {
        "board_id": board["id"],
        "column_id": coluna(board, nome_coluna),
        "title": "Cartao do aviso",
        **extra,
    }
    response = client.post(f"{API}/cards", json=body, headers=headers)
    assert response.status_code == 201, response.text
    return response.json()


#: Avisos que ja existiam antes do teste: as chaves dos quadros apagados voltam a ser usadas,
#: entao o link sozinho nao separa um teste do outro.
_ANTERIORES: set[str] = set()


@pytest.fixture(autouse=True)
def _ignorar_anteriores(client, auth) -> None:
    _ANTERIORES.clear()
    for papel in ("master", "administrator", "editor", "viewer"):
        response = client.get(f"{API}/notifications?limit=100", headers=auth(papel))
        _ANTERIORES.update(a["id"] for a in response.json()["items"])


def avisos(client, headers, card: dict[str, Any]) -> list[dict[str, Any]]:
    """Os avisos novos da pessoa sobre este cartao."""
    response = client.get(f"{API}/notifications?limit=100", headers=headers)
    assert response.status_code == 200, response.text
    return [
        a
        for a in response.json()["items"]
        if a["link"] == f"/card/{card['key']}" and a["id"] not in _ANTERIORES
    ]


def bloquear(client, headers, card, motivo="Esperando o fornecedor"):
    response = client.post(
        f"{API}/cards/{card['id']}/block",
        json={"reason": motivo, "category": "external_vendor"},
        headers=headers,
    )
    assert response.status_code == 201, response.text


# ------------------------------------------------------------------ bloqueio


def test_bloqueio_avisa_o_responsavel(client, auth, master, users, quadro) -> None:
    editor = users["editor"]
    card = novo(client, master, quadro, assignee_id=editor["id"])
    bloquear(client, master, card)

    recebidos = avisos(client, auth("editor"), card)
    assert len(recebidos) == 1
    aviso = recebidos[0]
    assert aviso["kind"] == "card_blocked"
    assert card["key"] in aviso["title"]
    assert "Esperando o fornecedor" in aviso["body"]
    assert aviso["read_at"] is None
    assert avisos(client, master, card) == [], "quem bloqueou nao e avisado"
    assert avisos(client, auth("administrator"), card) == [], "com responsavel, so ele"


def test_quem_bloqueia_o_proprio_cartao_nao_se_avisa(client, auth, users, quadro) -> None:
    editor = auth("editor")
    card = novo(client, editor, quadro, assignee_id=users["editor"]["id"])
    bloquear(client, editor, card)
    assert avisos(client, editor, card) == []


def test_sem_responsavel_avisa_quem_gerencia(client, auth, master, quadro) -> None:
    card = novo(client, master, quadro)
    bloquear(client, auth("editor"), card)
    assert [a["kind"] for a in avisos(client, master, card)] == ["card_blocked"]
    assert [a["kind"] for a in avisos(client, auth("administrator"), card)] == ["card_blocked"]
    assert avisos(client, auth("editor"), card) == [], "quem bloqueou nao e avisado"
    assert avisos(client, auth("viewer"), card) == [], "leitor nao gerencia"


def test_o_aviso_sai_na_lingua_de_quem_recebe(client, auth, master, users, quadro) -> None:
    editor = auth("editor")
    assert (
        client.patch(f"{API}/auth/me", json={"locale": "pt-BR"}, headers=editor).status_code == 200
    )
    try:
        card = novo(client, master, quadro, assignee_id=users["editor"]["id"])
        bloquear(client, master, card)
        aviso = avisos(client, editor, card)[0]
        assert aviso["title"].endswith(f"foi bloqueado por {users['master']['name']}")
        assert "motivo: Esperando o fornecedor" in aviso["body"]
    finally:
        client.patch(f"{API}/auth/me", json={"locale": None}, headers=editor)


# ------------------------------------------------------------------ mencao


def test_mencao_escolhida_na_lista_avisa_a_pessoa(client, auth, master, users, quadro) -> None:
    card = novo(client, master, quadro)
    nome = users["editor"]["name"]
    response = client.post(
        f"{API}/cards/{card['id']}/comments",
        json={"body": f"@{nome} pode olhar isto?", "mentions": [users["editor"]["id"]]},
        headers=master,
    )
    assert response.status_code == 201, response.text
    recebidos = avisos(client, auth("editor"), card)
    assert [a["kind"] for a in recebidos] == ["comment_mention"]
    assert "pode olhar isto" in recebidos[0]["body"]


def test_mencao_sem_o_nome_no_texto_ou_de_si_mesmo_nao_avisa(
    client, auth, master, users, quadro
) -> None:
    card = novo(client, master, quadro)
    corpos = [
        {"body": "sem arroba nenhum", "mentions": [users["editor"]["id"]]},
        {
            "body": f"@{users['master']['name']} lembrete para mim",
            "mentions": [users["master"]["id"]],
        },
        {"body": "@Ninguem", "mentions": ["nao-existe"]},
    ]
    for corpo in corpos:
        assert (
            client.post(
                f"{API}/cards/{card['id']}/comments", json=corpo, headers=master
            ).status_code
            == 201
        )
    assert avisos(client, auth("editor"), card) == []
    assert avisos(client, master, card) == []


def test_comentario_sem_mencoes_continua_igual(client, master, quadro) -> None:
    card = novo(client, master, quadro)
    response = client.post(
        f"{API}/cards/{card['id']}/comments", json={"body": "so um comentario"}, headers=master
    )
    assert response.status_code == 201, response.text
    assert response.json()["body"] == "so um comentario"


# ------------------------------------------------------------------ SLE


def rodada(app, now: str) -> int:
    """Uma rodada do SLE num motor proprio (como o ``deliver`` da integracao)."""
    from backend.app.avisos import check_sle
    from backend.app.db import Database as AppDatabase

    async def run() -> int:
        database = AppDatabase(app.state.database.url)
        try:
            return await check_sle(database.sessions, now=now)
        finally:
            await database.dispose()

    return asyncio.run(run())


def depois(card: dict[str, Any], dias: float) -> str:
    from backend.app.db import iso, parse_iso

    return iso(parse_iso(card["created_at"]) + timedelta(days=dias))


def test_sle_avisa_uma_vez_o_comprometido(
    client, app, auth, master, users, quadro, db: Database
) -> None:
    card = novo(client, master, quadro, assignee_id=users["editor"]["id"])
    movido = client.post(
        f"{API}/cards/{card['id']}/move",
        json={"to_column_id": coluna(quadro, "In Progress")},
        headers=master,
    )
    assert movido.status_code == 200, movido.text

    rodada(app, depois(card, 6.9))
    assert avisos(client, auth("editor"), card) == [], "ainda dentro do SLE"

    rodada(app, depois(card, 7.5))
    recebidos = avisos(client, auth("editor"), card)
    assert [a["kind"] for a in recebidos] == ["card_over_sle"]
    assert "(7 days)" in recebidos[0]["title"]
    assert db.q1("SELECT * FROM card_sle_notices WHERE card_id = ?", card["id"]) is not None

    rodada(app, depois(card, 9))
    assert len(avisos(client, auth("editor"), card)) == 1, "uma vez por cartao"


def test_sle_nao_avisa_antes_do_compromisso_nem_entregue(client, app, auth, master, quadro) -> None:
    no_backlog = novo(client, master, quadro)
    entregue = novo(client, master, quadro)
    feito = client.post(
        f"{API}/cards/{entregue['id']}/move",
        json={"to_column_id": coluna(quadro, "Done")},
        headers=master,
    )
    assert feito.status_code == 200, feito.text
    rodada(app, depois(no_backlog, 30))
    for card in (no_backlog, entregue):
        assert avisos(client, master, card) == []
        assert avisos(client, auth("administrator"), card) == []


def test_sle_sem_responsavel_avisa_quem_gerencia(client, app, auth, master, quadro) -> None:
    card = novo(client, master, quadro)
    client.post(
        f"{API}/cards/{card['id']}/move",
        json={"to_column_id": coluna(quadro, "Review")},
        headers=master,
    )
    rodada(app, depois(card, 8))
    assert [a["kind"] for a in avisos(client, master, card)] == ["card_over_sle"]
    assert [a["kind"] for a in avisos(client, auth("administrator"), card)] == ["card_over_sle"]


# ------------------------------------------------------------------ fora do sozinho


def test_quadro_de_produto_da_pampufa_nao_avisa(client, master, users) -> None:
    """R27: so os quadros do Nagare sozinho; nos produtos da Pampufa quem avisa e a plataforma."""
    from backend.app.avisos import _counts

    assert _counts({"kind": "operational"}, {"product_id": "nagare"}) is True
    assert _counts({"kind": "operational"}, {"product_id": "sr-adv"}) is False
    assert _counts({"kind": "simulator"}, {"product_id": "nagare"}) is False
