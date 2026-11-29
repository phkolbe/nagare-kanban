"""Ordem dos cartões dentro da coluna (NGK-129, decisões do Paulo em 29/11/2026).

- a ordem é livre e uma só por quadro (``cards.position``), igual para todos;
- ``POST /cards/{id}/reorder`` põe o cartão logo antes ou logo depois de um vizinho da
  mesma coluna; os cartões que a tela esconde (filtro, raia) não trocam de lugar entre si;
- reordenar não é movimento: nenhuma linha em ``card_movements`` (lead time, CFD, idade e
  previsão não mudam), só uma linha ``updated``/``position`` no histórico;
- quem pode mover pode reordenar; leitor não;
- mover para outra coluna continua deixando o cartão no fim dela.
"""

from __future__ import annotations

import uuid
from collections.abc import Iterator
from typing import Any

import pytest

from sqlhelper import Database

API = "/api/v1"


@pytest.fixture()
def master(auth) -> dict[str, str]:
    return auth("master")


def _board(client, master, template: str) -> dict[str, Any]:
    body = {"name": f"Ordem {uuid.uuid4().hex[:8]}", "kind": "operational", "template": template}
    response = client.post(f"{API}/boards", json=body, headers=master)
    assert response.status_code == 201, response.text
    return response.json()


@pytest.fixture()
def quadro(client, master) -> Iterator[dict[str, Any]]:
    """``simple_delivery``: Backlog → In Progress → Review → Done."""
    board = _board(client, master, "simple_delivery")
    yield board
    client.delete(f"{API}/boards/{board['id']}?hard=true", headers=master)


def coluna(board: dict[str, Any], nome: str) -> str:
    return next(c["id"] for c in board["columns"] if c["name"] == nome)


def novo(client, headers, board: dict[str, Any], coluna_id: str, titulo: str, **extra: Any):
    body = {"board_id": board["id"], "column_id": coluna_id, "title": titulo, **extra}
    response = client.post(f"{API}/cards", json=body, headers=headers)
    assert response.status_code == 201, response.text
    return response.json()


def reordenar(client, headers, card: str, **lugar: str):
    return client.post(f"{API}/cards/{card}/reorder", json=lugar, headers=headers)


def titulos(client, headers, board: dict[str, Any], coluna_id: str) -> list[str]:
    """A ordem que o quadro mostra (``GET /boards/{id}/view``)."""
    view = client.get(f"{API}/boards/{board['id']}/view", headers=headers)
    assert view.status_code == 200, view.text
    return [c["title"] for c in view.json()["cards"] if c["column_id"] == coluna_id]


@pytest.fixture()
def quatro(client, master, quadro) -> dict[str, dict[str, Any]]:
    backlog = coluna(quadro, "Backlog")
    return {t: novo(client, master, quadro, backlog, t) for t in ("A", "B", "C", "D")}


def test_reordenar_antes_e_depois_muda_a_ordem_do_quadro(client, master, quadro, quatro) -> None:
    backlog = coluna(quadro, "Backlog")
    assert titulos(client, master, quadro, backlog) == ["A", "B", "C", "D"]

    r = reordenar(client, master, quatro["D"]["id"], before_card_id=quatro["A"]["id"])
    assert r.status_code == 200, r.text
    corpo = r.json()
    assert corpo["changed"] is True
    assert (corpo["from_rank"], corpo["to_rank"]) == (4, 1)
    assert corpo["column_id"] == backlog
    assert corpo["order"] == [quatro[t]["id"] for t in ("D", "A", "B", "C")]
    assert titulos(client, master, quadro, backlog) == ["D", "A", "B", "C"]

    r = reordenar(client, master, quatro["A"]["id"], after_card_id=quatro["C"]["id"])
    assert r.status_code == 200, r.text
    assert titulos(client, master, quadro, backlog) == ["D", "B", "C", "A"]


def test_posicoes_ficam_densas_e_a_chave_serve_de_vizinho(
    client, master, quadro, quatro, db: Database
) -> None:
    backlog = coluna(quadro, "Backlog")
    r = reordenar(client, master, quatro["C"]["key"], before_card_id=quatro["B"]["key"])
    assert r.status_code == 200, r.text
    linhas = db.q(
        "SELECT title, position FROM cards WHERE column_id = ? ORDER BY position", backlog
    )
    assert [(x["title"], x["position"]) for x in linhas] == [
        ("A", 0),
        ("C", 1),
        ("B", 2),
        ("D", 3),
    ]


def test_escondidos_nao_trocam_de_lugar_entre_si(client, master, quadro, quatro) -> None:
    """Com filtro, a tela vê A, B e D (C escondido) e põe D antes de B: C segue depois de B."""
    backlog = coluna(quadro, "Backlog")
    r = reordenar(client, master, quatro["D"]["id"], before_card_id=quatro["B"]["id"])
    assert r.status_code == 200, r.text
    assert titulos(client, master, quadro, backlog) == ["A", "D", "B", "C"]


def test_reordenar_nao_e_movimento_e_entra_no_historico(
    client, master, quadro, quatro, db: Database
) -> None:
    card = quatro["D"]
    antes = db.q("SELECT id FROM card_movements WHERE card_id = ?", card["id"])
    r = reordenar(client, master, card["id"], before_card_id=quatro["B"]["id"])
    assert r.status_code == 200, r.text

    depois = db.q("SELECT id FROM card_movements WHERE card_id = ?", card["id"])
    assert len(depois) == len(antes), "reordenar não grava movimento (métricas intactas)"
    evento = db.q1("SELECT * FROM card_events WHERE card_id = ? AND field = 'position'", card["id"])
    assert evento is not None
    assert evento["event_type"] == "updated"
    assert (evento["old_value"], evento["new_value"]) == ("4", "2")

    historico = client.get(f"{API}/cards/{card['id']}/history", headers=master).json()
    assert any(e.get("field") == "position" for e in historico["events"])
    assert len(historico["movements"]) == len(antes)
    # Os vizinhos que andaram uma casa não ganham linha no histórico.
    assert (
        db.q(
            "SELECT id FROM card_events WHERE card_id = ? AND field = 'position'", quatro["B"]["id"]
        )
        == []
    )


def test_sem_mudanca_nao_grava_nada(client, master, quadro, quatro, db: Database) -> None:
    r = reordenar(client, master, quatro["B"]["id"], after_card_id=quatro["A"]["id"])
    assert r.status_code == 200, r.text
    assert r.json()["changed"] is False
    assert (r.json()["from_rank"], r.json()["to_rank"]) == (2, 2)
    assert (
        db.q(
            "SELECT id FROM card_events WHERE field = 'position' AND card_id = ?", quatro["B"]["id"]
        )
        == []
    )


def test_reordenar_muda_a_versao_do_quadro(client, master, quadro, quatro) -> None:
    """A atualização automática das outras telas pega a ordem nova."""

    def versao() -> str:
        return client.get(f"{API}/boards/{quadro['id']}/version", headers=master).json()["version"]

    antes = versao()
    assert (
        reordenar(client, master, quatro["C"]["id"], before_card_id=quatro["A"]["id"]).status_code
        == 200
    )
    assert versao() != antes


def test_pedidos_invalidos(client, master, quadro, quatro) -> None:
    outro = novo(client, master, quadro, coluna(quadro, "In Progress"), "Fora")
    r = reordenar(client, master, quatro["A"]["id"], before_card_id=outro["id"])
    assert r.status_code == 409
    assert r.json()["error"]["code"] == "reorder_neighbor_elsewhere"

    r = reordenar(client, master, quatro["A"]["id"], before_card_id=quatro["A"]["id"])
    assert r.status_code == 400
    assert r.json()["error"]["code"] == "reorder_self"

    ambos = {"before_card_id": quatro["B"]["id"], "after_card_id": quatro["C"]["id"]}
    assert reordenar(client, master, quatro["A"]["id"], **ambos).status_code == 422
    assert reordenar(client, master, quatro["A"]["id"]).status_code == 422
    assert (
        reordenar(client, master, "nao-existe", before_card_id=quatro["A"]["id"]).status_code == 404
    )


def test_leitor_nao_reordena_editor_sim(client, auth, quadro, quatro) -> None:
    leitor = reordenar(client, auth("viewer"), quatro["D"]["id"], before_card_id=quatro["A"]["id"])
    assert leitor.status_code == 403
    editor = reordenar(client, auth("editor"), quatro["D"]["id"], before_card_id=quatro["A"]["id"])
    assert editor.status_code == 200, editor.text


def test_arquivado_nao_reordena_e_nao_conta(client, master, quadro, quatro) -> None:
    backlog = coluna(quadro, "Backlog")
    arquivar = client.patch(
        f"{API}/cards/{quatro['B']['id']}", json={"archived": True}, headers=master
    )
    assert arquivar.status_code == 200, arquivar.text

    r = reordenar(client, master, quatro["B"]["id"], before_card_id=quatro["A"]["id"])
    assert r.status_code == 409
    assert r.json()["error"]["code"] == "card_archived"
    r = reordenar(client, master, quatro["A"]["id"], before_card_id=quatro["B"]["id"])
    assert r.json()["error"]["code"] == "reorder_neighbor_elsewhere"

    r = reordenar(client, master, quatro["D"]["id"], before_card_id=quatro["A"]["id"])
    assert r.status_code == 200, r.text
    assert (r.json()["from_rank"], r.json()["to_rank"]) == (3, 1), "o arquivado não conta"
    assert titulos(client, master, quadro, backlog) == ["D", "A", "C"]


def test_mover_para_outra_coluna_continua_no_fim(client, master, quadro, quatro) -> None:
    review = coluna(quadro, "Review")
    em_revisao = [novo(client, master, quadro, review, t) for t in ("R1", "R2")]
    assert (
        reordenar(
            client, master, em_revisao[1]["id"], before_card_id=em_revisao[0]["id"]
        ).status_code
        == 200
    )

    movido = client.post(
        f"{API}/cards/{quatro['A']['id']}/move", json={"to_column_id": review}, headers=master
    )
    assert movido.status_code == 200, movido.text
    assert titulos(client, master, quadro, review) == ["R2", "R1", "A"]


def test_envelope_lacrado_pode_ser_reordenado(client, master) -> None:
    """Lacrado não sai da coluna, mas a ordem dele entre os envelopes é livre."""
    board = _board(client, master, "upstream_downstream")
    try:
        lacrados = []
        for titulo in ("E1", "E2"):
            r = client.post(
                f"{API}/cards",
                json={"board_id": board["id"], "title": titulo, "envelope_state": "sealed"},
                headers=master,
            )
            assert r.status_code == 201, r.text
            lacrados.append(r.json())
        r = reordenar(client, master, lacrados[1]["id"], before_card_id=lacrados[0]["id"])
        assert r.status_code == 200, r.text
        assert r.json()["to_rank"] == 1
    finally:
        client.delete(f"{API}/boards/{board['id']}?hard=true", headers=master)
