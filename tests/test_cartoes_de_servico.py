"""Cards kept by another service (CONS-2, PPLAT-449): the steps of an SR Adv folder.

The SR Adv owns the step; the card follows it (create, title, due date, assignee, case,
stage, archived) and the SR Adv reads back where the card stands. A delivered card is
never sent back: a reopened step gets a new card. No webhook to the Pampufa leaves for
these cards.
"""

from __future__ import annotations

import uuid
from collections.abc import Iterator
from typing import Any

import pytest

from sqlhelper import Database
from test_integracao_pampufa import (
    API,
    PRODUCT,
    FakePampufa,
    _remove_products,
    columns_of,
    deliver,
    headers,
)


@pytest.fixture(scope="module")
def pampufa(app, database_url: str) -> Iterator[FakePampufa]:
    """The Pampufa double of the integration tests, plugged in for this module."""
    fake = FakePampufa()
    previous = app.state.pampufa
    app.state.pampufa = fake
    yield fake
    app.state.pampufa = previous
    _remove_products(database_url, (PRODUCT,))


CASO = "0193a0c4-1111-7222-8333-944455556666"
CLIENTE = "0193a0c4-2222-7222-8333-944455556666"


def _servico(pampufa) -> str:  # type: ignore[no-untyped-def]
    return pampufa.token("servico:sr-adv", {PRODUCT: ["system"]})


def _etapa(**extra: Any) -> dict[str, Any]:
    corpo: dict[str, Any] = {
        "titulo": "1. Reunião com o cliente",
        "descricao": "Etapa 1 de 3 da pasta Caso 07 · Abertura de empresa · Padaria Silva",
        "prazo": "2026-12-15",
        "estagio": "a_fazer",
        "etiquetas": ["etapa", "consultivo"],
        "tipo": "etapa",
        "caso_id": CASO,
        "caso_rotulo": "Caso 07 · Abertura de empresa · Padaria Silva",
        "cliente_id": CLIENTE,
        "cliente_nome": "Padaria Silva Ltda",
    }
    corpo.update(extra)
    return corpo


def _put(client, token: str, ref: str, corpo: dict[str, Any]) -> dict[str, Any]:  # type: ignore[no-untyped-def]
    r = client.put(f"{API}/integration/cards/sradv/{ref}", json=corpo, headers=headers(token))
    assert r.status_code == 200, r.text
    return r.json()


def _estado(client, token: str, *refs: str) -> dict[str, dict[str, Any]]:  # type: ignore[no-untyped-def]
    r = client.post(
        f"{API}/integration/cards/sradv/state", json={"ids": list(refs)}, headers=headers(token)
    )
    assert r.status_code == 200, r.text
    return {i["external_id"]: i for i in r.json()["itens"]}


def test_the_step_becomes_a_card_linked_to_the_case_and_client(
    client, pampufa, db: Database
) -> None:
    servico = _servico(pampufa)
    pessoa = str(uuid.uuid4())
    pampufa.directory[PRODUCT] = [
        {
            "sub": pessoa,
            "email": "ana@grupo-sr.test",
            "nome": "Ana Lima",
            "papeis": ["nagare.editor"],
        }
    ]
    ref = str(uuid.uuid4())
    out = _put(client, servico, ref, _etapa(responsavel={"sub": pessoa, "nome": "Ana Lima"}))
    assert out["created"] is True and out["reopened"] is False
    card = out["card"]
    assert card["chave"].startswith("SRADV-")
    assert (card["estagio"], card["coluna"], card["prazo"][:10]) == (
        "a_fazer",
        "A fazer",
        "2026-12-15",
    )
    assert card["responsavel"]["email"] == "ana@grupo-sr.test", "found in the product directory"
    linha = db.q1(
        "SELECT case_id, case_label, client_name, service_class, tags FROM cards WHERE id = ?",
        card["id"],
    )
    assert linha["case_id"] == CASO
    assert linha["client_name"] == "Padaria Silva Ltda"
    assert linha["service_class"] == "fixed_date"

    eventos = db.q1("SELECT COUNT(*) AS n FROM card_events WHERE card_id = ?", card["id"])["n"]
    again = _put(client, servico, ref, _etapa(responsavel={"sub": pessoa, "nome": "Ana Lima"}))
    assert again["created"] is False and again["card"]["id"] == card["id"]
    depois = db.q1("SELECT COUNT(*) AS n FROM card_events WHERE card_id = ?", card["id"])["n"]
    assert depois == eventos, "the same step writes nothing"

    mudou = _put(client, servico, ref, _etapa(titulo="1. Reunião inicial", prazo="2026-12-18"))
    assert mudou["card"]["titulo"] == "1. Reunião inicial"
    assert mudou["card"]["prazo"][:10] == "2026-12-18"
    assert mudou["card"]["responsavel"] is None


def test_the_stage_moves_the_card_both_ways_and_delivery_tells_no_one(
    client, app, pampufa, db: Database
) -> None:
    servico = _servico(pampufa)
    ref = str(uuid.uuid4())
    card = _put(client, servico, ref, _etapa())["card"]
    assert _put(client, servico, ref, _etapa(estagio="fazendo"))["card"]["coluna"] == "Fazendo"
    volta = _put(client, servico, ref, _etapa(estagio="a_fazer"))["card"]
    assert volta["coluna"] == "A fazer", "the service brings its card back with its step"
    assert _put(client, servico, ref, _etapa(estagio="aguardando"))["card"]["coluna"] == (
        "Aguardando terceiro"
    )
    entregue = _put(client, servico, ref, _etapa(estagio="entregue"))["card"]
    assert entregue["estagio"] == "entregue" and entregue["entregue_em"]

    pampufa.events.clear()
    deliver(app)
    assert not pampufa.events, "a card kept by the SR Adv sends nothing to the Pampufa"
    assert (
        db.q1("SELECT state FROM external_refs WHERE source = 'sradv' AND external_id = ?", ref)[
            "state"
        ]
        == "delivered"
    )
    assert card["id"] == entregue["id"]


def test_what_people_do_on_the_board_is_read_back(client, pampufa) -> None:
    servico = _servico(pampufa)
    ref = str(uuid.uuid4())
    card = _put(client, servico, ref, _etapa())["card"]
    editor = pampufa.person({PRODUCT: ["nagare.editor"]})
    colunas = columns_of(client, editor, _board_of(client, servico, card["id"]))
    for nome in ("Fazendo", "Entregue"):
        r = client.post(
            f"{API}/cards/{card['id']}/move",
            json={"to_column_id": colunas[nome]["id"]},
            headers=headers(editor),
        )
        assert r.status_code == 200, r.text
        esperado = {"Fazendo": "fazendo", "Entregue": "entregue"}[nome]
        assert _estado(client, servico, ref)[ref]["estagio"] == esperado
    assert _estado(client, servico, "nao-existe") == {}


def test_a_reopened_step_gets_a_new_card(client, pampufa, db: Database) -> None:
    servico = _servico(pampufa)
    ref = str(uuid.uuid4())
    primeiro = _put(client, servico, ref, _etapa(estagio="entregue"))["card"]
    assert primeiro["estagio"] == "entregue"
    out = _put(client, servico, ref, _etapa(estagio="a_fazer"))
    assert out["reopened"] is True and out["created"] is True
    assert out["card"]["id"] != primeiro["id"] and out["card"]["estagio"] == "a_fazer"
    assert _estado(client, servico, ref)[ref]["id"] == out["card"]["id"]
    antigo = db.q1("SELECT delivered_at FROM cards WHERE id = ?", primeiro["id"])
    assert antigo["delivered_at"], "the old card keeps its delivery"


def test_not_applicable_archives_and_back_restores(client, pampufa) -> None:
    servico = _servico(pampufa)
    ref = str(uuid.uuid4())
    card = _put(client, servico, ref, _etapa())["card"]
    arquivado = _put(client, servico, ref, _etapa(arquivado=True))["card"]
    assert arquivado["arquivado"] is True and arquivado["id"] == card["id"]
    volta = _put(client, servico, ref, _etapa(arquivado=False))
    assert volta["card"]["arquivado"] is False and volta["card"]["id"] == card["id"]


def test_only_a_service_keeps_cards_and_not_as_the_pampufa(client, pampufa) -> None:
    pessoa = pampufa.person({PRODUCT: ["nagare.admin"]})
    r = client.put(
        f"{API}/integration/cards/sradv/{uuid.uuid4()}", json=_etapa(), headers=headers(pessoa)
    )
    assert r.status_code == 403
    r = client.put(
        f"{API}/integration/cards/pampufa/{uuid.uuid4()}",
        json=_etapa(),
        headers=headers(_servico(pampufa)),
    )
    assert r.status_code == 400 and r.json()["codigo"] == "source_reserved"
    r = client.put(
        f"{API}/integration/cards/sradv/{uuid.uuid4()}",
        json=_etapa(estagio="voando"),
        headers=headers(_servico(pampufa)),
    )
    assert r.status_code == 400 and r.json()["codigo"] == "invalid_stage"


def _board_of(client, token: str, card_id: str) -> str:  # type: ignore[no-untyped-def]
    r = client.get(f"{API}/cards/{card_id}", headers=headers(token))
    assert r.status_code == 200, r.text
    return str(r.json()["board_id"])


def test_the_hour_logged_without_a_task_is_a_delivered_card_billed_by_case(
    client, pampufa, db: Database
) -> None:
    """CONS-3 (PPLAT-450): the hour logged in the SR Adv without a task becomes a delivered
    card carrying it; the billing read finds it by case, with the person's subject."""
    servico = _servico(pampufa)
    pessoa = str(uuid.uuid4())
    pampufa.directory[PRODUCT] = [
        {"sub": pessoa, "email": "bia@grupo-sr.test", "nome": "Bia", "papeis": ["nagare.editor"]}
    ]
    caso = str(uuid.uuid4())
    ref = f"hora-{uuid.uuid4()}"
    hora = {
        "dia": "2026-12-09",
        "minutos": 45,
        "descricao": "Ligação com o contador",
        "pessoa": {"sub": pessoa, "nome": "Bia"},
    }
    corpo = _etapa(
        titulo="Horas: Ligação com o contador",
        estagio="entregue",
        etiquetas=["Horas"],
        tipo="tarefa",
        caso_id=caso,
        responsavel={"sub": pessoa, "nome": "Bia"},
        horas=hora,
    )
    card = _put(client, servico, ref, corpo)["card"]
    assert card["estagio"] == "entregue"
    # A retry (the answer was lost) replaces the entry instead of doubling it.
    _put(client, servico, ref, corpo)
    linhas = db.q("SELECT minutes, user_name FROM time_entries WHERE card_id = ?", card["id"])
    assert [(x["minutes"], x["user_name"]) for x in linhas] == [(45, "Bia")]

    r = client.get(
        f"{API}/integration/time",
        params={"from": "2026-12-01", "to": "2026-12-31", "case_id": caso},
        headers=headers(servico),
    )
    assert r.status_code == 200, r.text
    itens = r.json()["items"]
    assert [(i["minutes"], i["user_sub"], i["card_key"]) for i in itens] == [
        (45, pessoa, card["chave"])
    ]

    ruim = client.put(
        f"{API}/integration/cards/sradv/{ref}",
        json={**corpo, "horas": {**hora, "minutos": 0}},
        headers=headers(servico),
    )
    assert ruim.status_code == 422
