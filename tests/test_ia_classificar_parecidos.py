"""NGK-192 (classify the card) and NGK-191 (similar cards and likely duplicates)."""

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


def _card(client, headers, board_id: str, title: str, **extra: Any) -> dict[str, Any]:
    column = primeira_coluna(client, headers, board_id)
    r = client.post(
        f"{API}/cards",
        json={"board_id": board_id, "column_id": column, "title": title, **extra},
        headers=headers,
    )
    assert r.status_code == 201, r.text
    return r.json()


# --------------------------------------------------------------------- NGK-192


def test_classify_a_new_card_with_the_fast_model(
    client, master, db: Database, board_id: str, roteiro
) -> None:
    with ligar_ia(client, master, db):
        roteiro.answers = [
            {
                "value_area": "defect",
                "service_class": "expedite",
                "demand_type": "failure",
                "reason": "O sistema parou.",
            }
        ]
        r = client.post(
            f"{API}/ai/classify",
            json={"board_id": board_id, "title": "Login fora do ar", "description": "Parou"},
            headers=master,
        )
        assert r.status_code == 200, r.text
        body = r.json()
        assert body["suggestion"] == {
            "value_area": "defect",
            "service_class": "expedite",
            "demand_type": "failure",
        }
        assert body["reason"] == "O sistema parou."
        call = roteiro.calls[0]
        assert call.function == "classify"
        # The fast tier: low effort and a small answer (IA3).
        assert call.effort == "low" and call.max_tokens == 4000
        assert set(call.schema["properties"]) == {
            "value_area",
            "service_class",
            "demand_type",
            "reason",
        }


def test_classify_an_existing_card_and_apply(client, master, db: Database, board_id: str) -> None:
    card = _card(client, master, board_id, "Erro ao exportar o relatório: urgente")
    with ligar_ia(client, master, db):
        r = client.post(f"{API}/ai/classify", json={"card_id": card["id"]}, headers=master)
        assert r.status_code == 200, r.text
        suggestion = r.json()["suggestion"]
        assert suggestion["demand_type"] == "failure"
        assert suggestion["service_class"] == "expedite"
        applied = client.patch(
            f"{API}/cards/{card['id']}",
            json={**suggestion, "ai_assist": "classify"},
            headers=master,
        )
        assert applied.status_code == 200, applied.text
        assert applied.json()["demand_type"] == "failure"
        events = db.q(
            "SELECT new_value FROM card_events WHERE card_id = ? AND field = 'ai_assist'",
            card["id"],
        )
        assert [e["new_value"] for e in events] == ["classify"]


def test_classify_needs_a_title_and_write_rights(
    client, master, auth, db: Database, board_id: str
) -> None:
    with ligar_ia(client, master, db):
        short = client.post(
            f"{API}/ai/classify", json={"board_id": board_id, "title": "ab"}, headers=master
        )
        assert short.status_code == 400
        viewer = client.post(
            f"{API}/ai/classify",
            json={"board_id": board_id, "title": "Um título qualquer"},
            headers=auth("viewer"),
        )
        assert viewer.status_code == 403


# --------------------------------------------------------------------- NGK-191


def test_similar_finds_the_duplicate_with_a_local_search_first(
    client, master, db: Database, board_id: str, roteiro
) -> None:
    first = _card(client, master, board_id, "Exportar o relatório de vendas para planilha Excel")
    _card(client, master, board_id, "Trocar a cor do botão de login")
    with ligar_ia(client, master, db):
        roteiro.answers = [
            {
                "matches": [
                    {"key": first["key"], "kind": "duplicate", "reason": "Mesmo pedido."},
                    {"key": "NAO-EXISTE-1", "kind": "similar", "reason": "inventado"},
                ],
                "answer": "Sim: já existe.",
            }
        ]
        r = client.post(
            f"{API}/ai/similar",
            json={"board_id": board_id, "title": "Relatório de vendas exportar Excel"},
            headers=master,
        )
        assert r.status_code == 200, r.text
        body = r.json()
        assert body["answer"] == "Sim: já existe."
        assert [m["key"] for m in body["matches"]] == [first["key"]]
        match = body["matches"][0]
        assert match["kind"] == "duplicate" and match["id"] == first["id"]
        assert match["column_name"] and match["delivered"] is False
        prompt = roteiro.calls[0].prompt
        # The local search sent the close card, not the unrelated one.
        assert first["key"] in prompt and "cor do botão" not in prompt


def test_similar_without_close_cards_makes_no_call(
    client, master, db: Database, board_id: str, roteiro
) -> None:
    with ligar_ia(client, master, db):
        r = client.post(
            f"{API}/ai/similar",
            json={"board_id": board_id, "title": "Zzqx wvyk plorf"},
            headers=master,
        )
        assert r.status_code == 200, r.text
        assert r.json() == {"matches": [], "answer": None, "searched": 0, "ai": None}
        assert roteiro.calls == []
        assert db.scalar("SELECT COUNT(*) FROM ai_usage") == 0


def test_similar_of_an_existing_card_leaves_it_out(
    client, master, db: Database, board_id: str
) -> None:
    card = _card(client, master, board_id, "Migrar o servidor de e-mail para a nuvem")
    twin = _card(client, master, board_id, "Migrar servidor de e-mail para nuvem")
    with ligar_ia(client, master, db):
        r = client.post(f"{API}/ai/similar", json={"card_id": card["id"]}, headers=master)
        assert r.status_code == 200, r.text
        keys = [m["key"] for m in r.json()["matches"]]
        assert card["key"] not in keys
        assert twin["key"] in keys


def test_similar_is_guarded_like_every_function(
    client, master, db: Database, board_id: str
) -> None:
    with ligar_ia(client, master, db):
        client.put(f"{API}/ai/settings", json={"functions": {"similar": False}}, headers=master)
        off = client.post(
            f"{API}/ai/similar",
            json={"board_id": board_id, "title": "Zzqx wvyk plorf"},
            headers=master,
        )
        assert off.status_code == 409
        assert off.json()["error"]["code"] == "ai_function_off"
