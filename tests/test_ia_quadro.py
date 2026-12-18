"""NGK-195, 193, 194, 196 and 197: the AI reading a card's story and a board (IA9).

Read-only answers go out by themselves and the ones that stay are ``ai_notes``; nothing here
changes a card.
"""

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


# --------------------------------------------------------------------- NGK-195


def test_card_summary_is_kept_as_a_note(
    client, master, db: Database, board_id: str, users, roteiro
) -> None:
    card = _card(client, master, board_id, "Cartão longo com conversa")
    client.post(
        f"{API}/cards/{card['id']}/comments",
        json={"body": f"Combinado com {users['editor']['name']}: senha: abc123 fica fora."},
        headers=master,
    )
    with ligar_ia(client, master, db):
        roteiro.answers = [
            {"where_it_stands": "Em análise.", "decided": ["Fica fora"], "missing": ["Teste"]}
        ]
        r = client.post(f"{API}/ai/cards/{card['id']}/summary", headers=master)
        assert r.status_code == 200, r.text
        note = r.json()
        assert note["function"] == "card_summary" and note["card_id"] == card["id"]
        assert note["data"]["decided"] == ["Fica fora"]
        assert note["automatic"] is False
        prompt = roteiro.calls[0].prompt
        assert "Comments" in prompt
        assert users["editor"]["name"] not in prompt and "abc123" not in prompt

        listed = client.get(
            f"{API}/ai/notes",
            params={"function": "card_summary", "card_id": card["id"]},
            headers=master,
        )
        assert listed.status_code == 200, listed.text
        assert [n["id"] for n in listed.json()["items"]] == [note["id"]]

        # IA4: without comments the function does not send them.
        client.put(f"{API}/ai/settings", json={"include_comments": False}, headers=master)
        roteiro.answers = [{"where_it_stands": "x", "decided": [], "missing": []}]
        client.post(f"{API}/ai/cards/{card['id']}/summary", headers=master)
        assert "Comments" not in roteiro.calls[1].prompt


# --------------------------------------------------------------------- NGK-193


def test_ask_board_points_to_cards_charts_and_wip(
    client, master, db: Database, board_id: str, roteiro
) -> None:
    card = _card(client, master, board_id, "Cartão para a pergunta")
    aging = client.get(f"{API}/boards/{board_id}/metrics/aging", headers=master).json()
    # A column of the flow (the envelope and the done columns take no WIP limit).
    name = aging["categories"][0]["name"]
    with ligar_ia(client, master, db):
        roteiro.answers = [
            {
                "answer": "O mais antigo é este.",
                "card_keys": [card["key"], "INEXISTENTE-9"],
                "charts": ["idade", "nao-existe"],
                "wip_suggestions": [
                    {"column": name, "limit": 4, "reason": "Lei de Little."},
                    {"column": "Coluna inventada", "limit": 2, "reason": "x"},
                    {"column": name, "limit": 0, "reason": "zero"},
                ],
            }
        ]
        r = client.post(
            f"{API}/ai/ask",
            json={"board_id": board_id, "question": "O que está travado há mais tempo?"},
            headers=master,
        )
        assert r.status_code == 200, r.text
        body = r.json()
        assert body["answer"] == "O mais antigo é este."
        assert [c["key"] for c in body["cards"]] == [card["key"]]
        assert body["charts"] == ["idade"]
        assert [(w["column"], w["suggested"]) for w in body["wip_suggestions"]] == [(name, 4)]
        call = roteiro.calls[0]
        assert "Question: O que está travado há mais tempo?" in call.prompt
        assert "Flow metrics from" in call.prompt and "Delivered per week" in call.prompt
        assert card["key"] in call.prompt
        # Nothing is stored for a question.
        assert db.scalar("SELECT COUNT(*) FROM ai_notes") == 0


# --------------------------------------------------------------------- NGK-194


def test_weekly_summary_note_and_bell(client, master, db: Database, board_id: str) -> None:
    with ligar_ia(client, master, db):
        r = client.post(f"{API}/ai/boards/{board_id}/weekly-summary", headers=master)
        assert r.status_code == 200, r.text
        note = r.json()
        assert note["function"] == "weekly_summary" and note["board_id"] == board_id
        assert note["data"]["headline"]
        bells = db.q("SELECT * FROM notifications WHERE kind = 'ai_weekly_summary'")
        assert bells, "the bell tells the master and the administrators"
        assert all(b["link"].endswith("?ia=semana") for b in bells)
        history = client.get(
            f"{API}/ai/notes",
            params={"function": "weekly_summary", "board_id": board_id},
            headers=master,
        ).json()["items"]
        assert history[0]["id"] == note["id"]
    db.ex("DELETE FROM notifications WHERE kind = 'ai_weekly_summary'")


# --------------------------------------------------------------------- NGK-196


def test_blocker_causes_group_the_blockers(
    client, master, db: Database, board_id: str, roteiro
) -> None:
    card = _card(client, master, board_id, "Cartão bloqueado pelo fornecedor")
    blocked = client.post(
        f"{API}/cards/{card['id']}/block",
        json={"reason": "Esperando o fornecedor responder"},
        headers=master,
    )
    assert blocked.status_code in (200, 201), blocked.text
    with ligar_ia(client, master, db):
        roteiro.answers = [
            {
                "groups": [
                    {
                        "cause": "Espera de terceiro",
                        "card_keys": [card["key"]],
                        "action": "Combinar prazo com o fornecedor.",
                    }
                ],
                "flow": "A espera de terceiros segurou o fluxo.",
            }
        ]
        r = client.post(
            f"{API}/ai/boards/{board_id}/blocker-causes", json={"days": 30}, headers=master
        )
        assert r.status_code == 200, r.text
        data = r.json()["data"]
        assert data["flow"].startswith("A espera")
        assert data["groups"][0]["cards"][0]["key"] == card["key"]
        assert "Esperando o fornecedor" in roteiro.calls[0].prompt
    client.post(f"{API}/cards/{card['id']}/unblock", json={}, headers=master)


# --------------------------------------------------------------------- NGK-197


def test_refinement_leaves_a_note_on_each_upstream_card(
    client, master, auth, db: Database, board_id: str
) -> None:
    card = _card(client, master, board_id, "Cartão ainda sem refinamento")
    with ligar_ia(client, master, db):
        one = client.post(
            f"{API}/ai/boards/{board_id}/refinement",
            json={"card_id": card["id"]},
            headers=master,
        )
        assert one.status_code == 200, one.text
        notes = one.json()["cards"]
        assert [n["card_id"] for n in notes] == [card["id"]]
        assert notes[0]["data"]["size"] == "m"
        assert notes[0]["data"]["questions"]
        # The size is a proposal: the card keeps its own.
        assert db.q1("SELECT size FROM cards WHERE id = ?", card["id"])["size"] is None

        every = client.post(f"{API}/ai/boards/{board_id}/refinement", headers=master)
        assert every.status_code == 200, every.text

        viewer = client.post(f"{API}/ai/boards/{board_id}/refinement", headers=auth("viewer"))
        assert viewer.status_code == 403
