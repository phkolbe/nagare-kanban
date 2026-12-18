"""NGK-190: write the card with AI (IA9: a proposal, applied only by a person's click)."""

from __future__ import annotations

from typing import Any

import pytest

from ia_apoio import API, Roteiro, ligar_ia, primeira_coluna, usar_roteiro
from sqlhelper import Database


@pytest.fixture()
def master(auth) -> dict[str, str]:
    return auth("master")


@pytest.fixture()
def roteiro(monkeypatch) -> Roteiro:
    return usar_roteiro(monkeypatch)


def _ai_events(db: Database, card_id: str) -> list[dict[str, Any]]:
    return db.q("SELECT * FROM card_events WHERE card_id = ? AND field = 'ai_assist'", card_id)


def test_fake_writes_a_proposal_and_records_the_use(
    client, master, db: Database, board_id: str
) -> None:
    with ligar_ia(client, master, db):
        text = "Urgente: o relatório de vendas dá erro ao exportar para Excel desde ontem."
        r = client.post(
            f"{API}/ai/write-card", json={"board_id": board_id, "text": text}, headers=master
        )
        assert r.status_code == 200, r.text
        body = r.json()
        proposal = body["proposal"]
        assert proposal["title"].startswith("Urgente")
        assert "- [ ]" in proposal["description"]
        assert proposal["service_class"] == "expedite"
        assert proposal["demand_type"] == "failure"
        assert proposal["size"] is None
        assert body["questions"]
        assert body["ai"]["ai"] is True and body["ai"]["function"] == "write_card"
        usage = db.q("SELECT * FROM ai_usage WHERE function = 'write_card'")
        assert len(usage) == 1 and usage[0]["ok"] in (1, True)
        # Nothing was written: proposals never touch the board (IA9).
        assert db.scalar("SELECT COUNT(*) FROM cards WHERE title LIKE 'Urgente: o relat%'") == 0


def test_people_are_hidden_and_restored(
    client, master, db: Database, board_id: str, users, roteiro
) -> None:
    editor = users["editor"]
    with ligar_ia(client, master, db):
        roteiro.answers = [
            {
                "title": "Ajustar o filtro",
                "description": "Pedido de ALIAS.",
                "value_area": "nao-existe",
                "service_class": "urgentissimo",
                "demand_type": "value",
                "size": "xxl",
                "tags": ["a", "b", "c", "d", "e", "f"],
                "questions": ["Quando?"],
            }
        ]
        text = f"{editor['name']} ({editor['email']}) pediu: senha: 123abc ajustar o filtro."
        r = client.post(
            f"{API}/ai/write-card", json={"board_id": board_id, "text": text}, headers=master
        )
        assert r.status_code == 200, r.text
        call = roteiro.calls[0]
        assert editor["email"] not in call.prompt
        assert editor["name"] not in call.prompt
        assert "123abc" not in call.prompt and "[omitido]" in call.prompt
        alias = next(line for line in call.prompt.splitlines() if "pediu" in line).split(" pediu")[
            0
        ]
        assert "(editor)" in alias
        # The deep model writes the card (IA3) and the schema lists the product's types.
        assert call.model == "fake-model"
        assert "feature" in call.schema["properties"]["value_area"]["enum"]
        proposal = r.json()["proposal"]
        # Values outside the lists are dropped, the tags capped.
        assert proposal["value_area"] is None
        assert proposal["service_class"] == "standard"
        assert proposal["size"] is None
        assert len(proposal["tags"]) == 5


def test_alias_in_the_answer_comes_back_as_the_name(
    client, master, db: Database, board_id: str, users, roteiro
) -> None:
    editor = users["editor"]
    with ligar_ia(client, master, db):
        text = f"{editor['name']} pediu um relatório novo."
        roteiro.answers = [{}]
        client.post(
            f"{API}/ai/write-card", json={"board_id": board_id, "text": text}, headers=master
        )
        alias = roteiro.calls[0].prompt.split("The person's text:\n")[1].split(" pediu")[0]
        roteiro.answers = [
            {
                "title": "Relatório novo",
                "description": f"Quem pediu: {alias}.",
                "value_area": "feature",
                "service_class": "standard",
                "demand_type": "value",
                "size": "s",
                "tags": [],
                "questions": [],
            }
        ]
        r = client.post(
            f"{API}/ai/write-card", json={"board_id": board_id, "text": text}, headers=master
        )
        assert r.json()["proposal"]["description"] == f"Quem pediu: {editor['name']}."
        assert r.json()["proposal"]["size"] == "s"


def test_apply_marks_the_history(client, master, db: Database, board_id: str) -> None:
    column = primeira_coluna(client, master, board_id)
    created = client.post(
        f"{API}/cards",
        json={
            "board_id": board_id,
            "column_id": column,
            "title": "Cartão escrito pela IA",
            "description": "## Contexto",
            "ai_assist": "write_card",
        },
        headers=master,
    )
    assert created.status_code == 201, created.text
    card_id = created.json()["id"]
    assert [e["new_value"] for e in _ai_events(db, card_id)] == ["write_card"]

    # A change with nothing different writes no AI mark; a real change does.
    same = client.patch(
        f"{API}/cards/{card_id}",
        json={"title": "Cartão escrito pela IA", "ai_assist": "write_card"},
        headers=master,
    )
    assert same.status_code == 200, same.text
    assert len(_ai_events(db, card_id)) == 1
    changed = client.patch(
        f"{API}/cards/{card_id}",
        json={"description": "## Contexto\n\nMelhor.", "ai_assist": "write_card"},
        headers=master,
    )
    assert changed.status_code == 200, changed.text
    assert len(_ai_events(db, card_id)) == 2
    history = client.get(f"{API}/cards/{card_id}/history", headers=master).json()
    assert any(e["field"] == "ai_assist" for e in history["events"])

    wrong = client.patch(f"{API}/cards/{card_id}", json={"ai_assist": "nao_existe"}, headers=master)
    assert wrong.status_code == 422


def test_improve_a_card_and_the_guards(client, master, auth, db: Database, board_id: str) -> None:
    column = primeira_coluna(client, master, board_id)
    card = client.post(
        f"{API}/cards",
        json={"board_id": board_id, "column_id": column, "title": "Arrumar login lento"},
        headers=master,
    ).json()
    with ligar_ia(client, master, db):
        better = client.post(f"{API}/ai/write-card", json={"card_id": card["id"]}, headers=master)
        assert better.status_code == 200, better.text
        assert better.json()["proposal"]["title"].startswith("Arrumar login lento")

        nothing = client.post(f"{API}/ai/write-card", json={"board_id": board_id}, headers=master)
        assert nothing.status_code == 400
        viewer = client.post(
            f"{API}/ai/write-card",
            json={"board_id": board_id, "text": "um pedido qualquer"},
            headers=auth("viewer"),
        )
        assert viewer.status_code == 403

        client.put(f"{API}/ai/settings", json={"functions": {"write_card": False}}, headers=master)
        off = client.post(
            f"{API}/ai/write-card",
            json={"board_id": board_id, "text": "um pedido qualquer"},
            headers=master,
        )
        assert off.status_code == 409
        assert off.json()["error"]["code"] == "ai_function_off"
