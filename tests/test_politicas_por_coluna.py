"""NGK-159 (PE1–PE5): explicit policies per column, simple and with no red tape.

One board per test with the 7 standard columns of the Paulo's boards (Backlog … Concluído):

* up to 5 exit criteria per column, trimmed, without blanks or repeats (PE1);
* the ready-made suggestions of the standard columns, applied by hand (PE2);
* the move never blocks: what was not ticked is a policy exception on the movement, in the
  card's history and in REP-13; a column without criteria asks nothing (PE3);
* the board's switch, born off, and the Team flag (PE5).
"""

from __future__ import annotations

import uuid
from collections.abc import Iterator
from datetime import UTC, datetime
from typing import Any

import pytest

API = "/api/v1"

PADRAO = (
    ("Backlog", "upstream", "queue"),
    ("Em análise", "upstream", "activity"),
    ("Próximos", "upstream", "queue"),
    ("Em construção", "downstream", "activity"),
    ("Aguardando publicação", "downstream", "queue"),
    ("Na homologação", "downstream", "activity"),
    ("Concluído", "downstream", "done"),
)


@pytest.fixture()
def master(auth) -> dict[str, str]:
    return auth("master")


@pytest.fixture()
def quadro(client, master) -> Iterator[dict[str, Any]]:
    body = {"name": f"Políticas {uuid.uuid4().hex[:8]}", "kind": "operational", "template": "blank"}
    response = client.post(f"{API}/boards", json=body, headers=master)
    assert response.status_code == 201, response.text
    board_id = response.json()["id"]
    for name, segment, kind in PADRAO:
        column = client.post(
            f"{API}/boards/{board_id}/columns",
            json={"name": name, "segment": segment, "kind": kind},
            headers=master,
        )
        assert column.status_code == 201, column.text
    yield _quadro(client, master, board_id)
    client.delete(f"{API}/boards/{board_id}?hard=true", headers=master)


def _quadro(client, master, board_id: str) -> dict[str, Any]:
    response = client.get(f"{API}/boards/{board_id}", headers=master)
    assert response.status_code == 200, response.text
    return response.json()


def _col(board: dict[str, Any], name: str) -> dict[str, Any]:
    return next(c for c in board["columns"] if c["name"] == name)


def _criterios(client, master, column_id: str, criteria: list[str]) -> Any:
    return client.patch(
        f"{API}/columns/{column_id}", json={"exit_criteria": criteria}, headers=master
    )


def _ligar(client, master, board: dict[str, Any], on: bool = True) -> dict[str, Any]:
    response = client.patch(
        f"{API}/boards/{board['id']}", json={"explicit_policies": on}, headers=master
    )
    assert response.status_code == 200, response.text
    return response.json()


def _cartao(client, master, board: dict[str, Any], column: str = "Em análise") -> dict[str, Any]:
    body = {
        "board_id": board["id"],
        "column_id": _col(board, column)["id"],
        "title": f"Cartão {uuid.uuid4().hex[:4]}",
    }
    response = client.post(f"{API}/cards", json=body, headers=master)
    assert response.status_code == 201, response.text
    return response.json()


def _mover(client, master, board, card_id: str, column: str, **extra: Any) -> dict[str, Any]:
    response = client.post(
        f"{API}/cards/{card_id}/move",
        json={"to_column_id": _col(board, column)["id"], **extra},
        headers=master,
    )
    assert response.status_code == 200, response.text
    return response.json()


def test_the_flag_is_on_and_each_board_is_born_off(client, master, quadro) -> None:
    me = client.get(f"{API}/auth/me", headers=master).json()
    assert me["flags"]["explicit_policies"] is True
    assert quadro["explicit_policies"] is False
    assert quadro["policies_active"] is False
    assert all(c["exit_criteria"] is None for c in quadro["columns"])
    ligado = _ligar(client, master, quadro)
    assert ligado["explicit_policies"] is True and ligado["policies_active"] is True


def test_criteria_are_trimmed_and_limited(client, master, quadro) -> None:
    analise = _col(quadro, "Em análise")["id"]
    ok = _criterios(
        client, master, analise, ["  Perguntas   respondidas ", "", "Tamanho", "Tamanho"]
    )
    assert ok.status_code == 200, ok.text
    assert ok.json()["exit_criteria"] == ["Perguntas respondidas", "Tamanho"]

    demais = _criterios(client, master, analise, [f"Critério {n}" for n in range(6)])
    assert demais.status_code == 400 and demais.json()["error"]["code"] == "too_many_exit_criteria"
    longo = _criterios(client, master, analise, ["x" * 121])
    assert longo.status_code == 400 and longo.json()["error"]["code"] == "exit_criterion_too_long"

    vazio = _criterios(client, master, analise, [])
    assert vazio.status_code == 200 and vazio.json()["exit_criteria"] is None


def test_criteria_change_even_after_the_board_holds_work(client, master, quadro) -> None:
    _cartao(client, master, quadro)
    resposta = _criterios(client, master, _col(quadro, "Em análise")["id"], ["Pronto"])
    assert resposta.status_code == 200, resposta.text


def test_suggestions_cover_the_standard_columns_but_done(client, master, quadro) -> None:
    response = client.get(f"{API}/boards/{quadro['id']}/exit-criteria/suggestions", headers=master)
    assert response.status_code == 200, response.text
    items = {item["column"]: item["criteria"] for item in response.json()["items"]}
    assert set(items) == {name for name, _, kind in PADRAO if kind != "done"}
    assert all(1 <= len(c) <= 5 for c in items.values())
    assert items["Em construção"] == ["Acceptance criteria met", "Tests passing", "Code reviewed"]
    # Nothing was written: the administrator applies them by hand.
    assert all(c["exit_criteria"] is None for c in _quadro(client, master, quadro["id"])["columns"])


def test_suggestions_follow_the_callers_language(client, master, quadro) -> None:
    client.patch(f"{API}/auth/me", json={"locale": "pt-BR"}, headers=master)
    try:
        items = client.get(
            f"{API}/boards/{quadro['id']}/exit-criteria/suggestions", headers=master
        ).json()["items"]
        proximos = next(i for i in items if i["column"] == "Próximos")
        assert proximos["criteria"] == ["Prioridade confirmada", "Nada impede começar"]
    finally:
        client.patch(f"{API}/auth/me", json={"locale": None}, headers=master)


def test_with_the_board_off_nothing_is_checked(client, master, quadro) -> None:
    _criterios(client, master, _col(quadro, "Em análise")["id"], ["Perguntas respondidas"])
    card = _cartao(client, master, quadro)
    result = _mover(client, master, quadro, card["id"], "Próximos")
    assert result["policy_unmet"] == []
    assert result["movement"]["policy_unmet"] is None


def test_a_move_without_every_tick_is_a_policy_exception(client, master, quadro) -> None:
    criterios = ["Perguntas respondidas", "Escopo escrito", "Tamanho estimado"]
    _criterios(client, master, _col(quadro, "Em análise")["id"], criterios)
    _ligar(client, master, quadro)

    tudo = _cartao(client, master, quadro)
    result = _mover(client, master, quadro, tudo["id"], "Próximos", policy_checked=criterios)
    assert result["policy_unmet"] == []
    assert result["movement"]["policy_unmet"] is None

    parcial = _cartao(client, master, quadro)
    result = _mover(
        client, master, quadro, parcial["id"], "Próximos", policy_checked=["Escopo escrito"]
    )
    # Never blocked: the card moved, and what was left unticked is on record.
    assert result["card"]["column_id"] == _col(quadro, "Próximos")["id"]
    assert result["policy_unmet"] == ["Perguntas respondidas", "Tamanho estimado"]
    assert result["movement"]["policy_unmet"] == ["Perguntas respondidas", "Tamanho estimado"]
    assert any("policy exception" in w for w in result["warnings"])

    historia = client.get(f"{API}/cards/{parcial['id']}/history", headers=master).json()
    excecao = next(e for e in historia["events"] if e["field"] == "policy_exception")
    assert excecao["old_value"] == "Em análise"
    labels = [entry.get("label", "") for entry in historia["timeline"]]
    assert any(
        label == "Left “Em análise” without: Perguntas respondidas; Tamanho estimado"
        for label in labels
    )

    # The API caller that states nothing met nothing (decision of the Paulo, 18/12/2026).
    calado = _cartao(client, master, quadro)
    result = _mover(client, master, quadro, calado["id"], "Próximos")
    assert result["policy_unmet"] == criterios

    doc = client.get(
        f"{API}/reports/policy_exceptions",
        params={
            "period": "week",
            "date": datetime.now(UTC).date().isoformat(),
            "board_id": quadro["id"],
        },
        headers=master,
    ).json()
    secao = next(s for s in doc["sections"] if s["id"] == "policy_unmet")
    rows = secao["blocks"][0]["rows"]
    assert len(rows) == 2
    assert {r["column"] for r in rows} == {"Em análise"}
    assert "Perguntas respondidas; Tamanho estimado" in {r["unmet"] for r in rows}
    resumo = next(s for s in doc["sections"] if s["id"] == "overview")["blocks"][0]
    kpi = next(k for k in resumo["items"] if k["key"] == "policy_unmet")
    assert kpi["value"] == 2


def test_a_column_without_criteria_and_a_move_back_ask_nothing(client, master, quadro) -> None:
    _criterios(client, master, _col(quadro, "Próximos")["id"], ["Prioridade confirmada"])
    _ligar(client, master, quadro)
    card = _cartao(client, master, quadro)
    # "Em análise" has no criteria: nothing to tick.
    assert _mover(client, master, quadro, card["id"], "Próximos")["policy_unmet"] == []
    # Back from "Próximos" (forced): an exit criterion is about moving forward.
    result = _mover(client, master, quadro, card["id"], "Em análise", force=True)
    assert result["policy_unmet"] == []


def test_the_flag_off_turns_the_policies_off(client, master, quadro) -> None:
    _criterios(client, master, _col(quadro, "Em análise")["id"], ["Perguntas respondidas"])
    _ligar(client, master, quadro)
    off = client.patch(f"{API}/flags/explicit_policies", json={"is_enabled": False}, headers=master)
    assert off.status_code == 200, off.text
    try:
        board = _quadro(client, master, quadro["id"])
        assert board["explicit_policies"] is True and board["policies_active"] is False
        card = _cartao(client, master, quadro)
        assert _mover(client, master, quadro, card["id"], "Próximos")["policy_unmet"] == []
        # Switching it on needs the plan; switching it off never does.
        recusado = client.patch(
            f"{API}/boards/{quadro['id']}", json={"explicit_policies": True}, headers=master
        )
        assert recusado.status_code == 403
        assert _ligar(client, master, quadro, on=False)["explicit_policies"] is False
        sugestoes = client.get(
            f"{API}/boards/{quadro['id']}/exit-criteria/suggestions", headers=master
        )
        assert sugestoes.status_code == 403
    finally:
        on = client.patch(
            f"{API}/flags/explicit_policies", json={"is_enabled": True}, headers=master
        )
        assert on.status_code == 200


def test_only_who_manages_boards_writes_criteria(client, auth, quadro) -> None:
    editor = auth("editor")
    response = _criterios(client, editor, _col(quadro, "Em análise")["id"], ["Pronto"])
    assert response.status_code == 403


def test_a_clone_keeps_the_policies(client, master, quadro) -> None:
    _criterios(client, master, _col(quadro, "Em construção")["id"], ["Testes passando"])
    _ligar(client, master, quadro)
    response = client.post(
        f"{API}/boards/{quadro['id']}/clone",
        json={"name": f"Cópia {uuid.uuid4().hex[:6]}", "kind": "simulator"},
        headers=master,
    )
    assert response.status_code == 201, response.text
    copia = response.json()
    try:
        copia = _quadro(client, master, copia["id"])
        assert copia["explicit_policies"] is True
        assert _col(copia, "Em construção")["exit_criteria"] == ["Testes passando"]
    finally:
        client.delete(f"{API}/boards/{copia['id']}?hard=true", headers=master)
