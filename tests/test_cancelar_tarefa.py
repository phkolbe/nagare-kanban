"""PPLAT-568: cancel a task or a providência with a reason, and open a new one from it.

A card never goes back (Paulo, 24/12/2026): the cancelled one stays with who, when and why,
and "opening it again" creates another card, linked and explaining itself. In the products
cancelling needs no plan nor switch; in the standalone Nagare nothing changes.
"""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import Any
from zoneinfo import ZoneInfo

import pytest

from sqlhelper import Database
from test_integracao_pampufa import (
    API,
    OTHER,
    PRODUCT,
    columns_of,
    deliver,
    headers,
    pampufa,  # noqa: F401 - the fixture
    providencia,
)

REASONS = [
    "not_needed",
    "duplicate",
    "solved_elsewhere",
    "opened_by_mistake",
    "client_gave_up",
    "other",
]


@pytest.fixture()
def nagare(client, app, pampufa):  # noqa: F811
    return Produto(client, app, pampufa)


class Produto:
    """The product's board, with a person who edits and one who only reads."""

    def __init__(self, client, app, pampufa) -> None:  # noqa: F811
        self.client, self.app, self.pampufa = client, app, pampufa
        self.service = headers(pampufa.service())
        self.editor_token = pampufa.person({PRODUCT: ["nagare.editor"]})
        self.editor = headers(self.editor_token)
        self.reader = headers(pampufa.person({PRODUCT: ["nagare.leitor"]}))
        self.client.post(f"{API}/integration/product/board", json={}, headers=self.editor)
        link = client.get(f"{API}/integration/product", headers=self.service).json()["link"]
        self.board = link["board"]["id"]
        self.columns = columns_of(client, self.editor_token, self.board)

    def providencia(self, **extra: Any) -> tuple[str, dict[str, Any]]:
        body = providencia(**extra)
        done = self.client.post(f"{API}/integration/providencias", json=body, headers=self.service)
        assert done.status_code == 201, done.text
        return body["providencia_id"], done.json()["card"]

    def task(self, **extra: Any) -> dict[str, Any]:
        body = {"board_id": self.board, "title": f"Tarefa {uuid.uuid4().hex[:6]}", **extra}
        done = self.client.post(f"{API}/cards", json=body, headers=self.editor)
        assert done.status_code == 201, done.text
        return done.json()

    def move(self, card_id: str, column: str) -> None:
        done = self.client.post(
            f"{API}/cards/{card_id}/move",
            json={"to_column_id": self.columns[column]["id"], "note": "teste"},
            headers=self.editor,
        )
        assert done.status_code == 200, done.text

    def cancel(self, card_id: str, reason: str = "not_needed", who=None, **extra: Any):
        return self.client.post(
            f"{API}/cards/{card_id}/discard",
            json={"reason": reason, **extra},
            headers=who or self.editor,
        )

    def card(self, card_id: str) -> dict[str, Any]:
        done = self.client.get(f"{API}/cards/{card_id}", headers=self.editor)
        assert done.status_code == 200, done.text
        return done.json()

    def reopen(self, card_id: str, who=None):
        return self.client.post(f"{API}/cards/{card_id}/reopen", headers=who or self.editor)

    def on_the_board(self) -> set[str]:
        view = self.client.get(f"{API}/boards/{self.board}", headers=self.editor)
        assert view.status_code == 200, view.text
        listed = self.client.get(
            f"{API}/cards", params={"board_id": self.board, "limit": 500}, headers=self.editor
        )
        return {c["id"] for c in listed.json()["items"]}

    def events(self) -> list[tuple[str, dict[str, Any]]]:
        """What the Pampufa received since the last call."""
        self.pampufa.events.clear()
        while deliver(self.app):
            pass
        return list(self.pampufa.events)


def code(response) -> str:
    return response.json()["error"]["code"]


# ---------------------------------------------------------------------------
# cancelling a task
# ---------------------------------------------------------------------------


def test_the_products_cancel_with_their_own_reasons(nagare) -> None:
    items = nagare.client.get(f"{API}/discard-reasons", headers=nagare.editor).json()["items"]
    assert [r["key"] for r in items] == REASONS


@pytest.mark.parametrize(
    ("columns", "kind"),
    [
        ([], "discarded"),
        (["A fazer", "Fazendo"], "aborted"),
        (["A fazer", "Fazendo", "Aguardando terceiro"], "aborted"),
    ],
)
def test_a_task_is_cancelled_in_any_column_before_delivery(nagare, columns, kind) -> None:
    card = nagare.task()
    for column in columns:
        nagare.move(card["id"], column)
    done = nagare.cancel(card["id"], "duplicate", note="Já está na SRADV-1")
    assert done.status_code == 200, done.text
    assert done.json()["exit_kind"] == kind
    assert card["id"] not in nagare.on_the_board()

    seen = nagare.card(card["id"])
    me = nagare.client.get(f"{API}/auth/me", headers=nagare.editor).json()
    assert seen["exit"]["reason"] == "duplicate"
    assert seen["exit"]["reason_name"] == "Duplicada"
    assert seen["exit"]["note"] == "Já está na SRADV-1"
    assert seen["exit"]["by"] == me["name"]
    assert seen["exit"]["at"]
    history = nagare.client.get(f"{API}/cards/{card['id']}/history", headers=nagare.editor).json()[
        "events"
    ]
    line = next(e for e in history if e["field"] == kind)
    assert (line["old_value"], line["new_value"]) == ("duplicate", "Já está na SRADV-1")
    assert line["actor_id"] == me["id"]


def test_a_delivered_task_is_not_cancelled(nagare) -> None:
    card = nagare.task()
    for column in ("A fazer", "Fazendo", "Entregue"):
        nagare.move(card["id"], column)
    refused = nagare.cancel(card["id"])
    assert refused.status_code == 409 and code(refused) == "card_delivered"
    assert nagare.card(card["id"])["exit"] is None


def test_other_asks_for_a_text_and_readers_do_not_cancel(nagare) -> None:
    card = nagare.task()
    assert code(nagare.cancel(card["id"], "other")) == "discard_note_required"
    assert code(nagare.cancel(card["id"], "no_value")) == "invalid_discard_reason"
    assert nagare.cancel(card["id"], who=nagare.reader).status_code == 403
    assert nagare.cancel(card["id"], "other", note="O prazo mudou").status_code == 200
    assert nagare.reopen(card["id"], who=nagare.reader).status_code == 403


def test_cancelling_works_with_the_switch_off(nagare, db: Database) -> None:
    db.ex("DELETE FROM product_settings WHERE product_id = ?", PRODUCT)
    db.ex(
        "INSERT INTO product_settings (product_id, flags, updated_at) VALUES (?, ?, ?)",
        PRODUCT,
        '{"cost_of_delay": false}',
        "2026-12-24T00:00:00Z",
    )
    try:
        card = nagare.task()
        triage = nagare.client.get(f"{API}/boards/{nagare.board}/triage", headers=nagare.editor)
        assert triage.status_code == 403
        assert nagare.cancel(card["id"]).status_code == 200
    finally:
        db.ex("DELETE FROM product_settings WHERE product_id = ?", PRODUCT)


def test_the_cancelled_do_not_count_as_delivered(nagare) -> None:
    def numbers() -> tuple[int, int]:
        rate = nagare.client.get(
            f"{API}/boards/{nagare.board}/metrics/discard", headers=nagare.editor
        ).json()
        overview = nagare.client.get(f"{API}/integration/overview", headers=nagare.editor).json()[
            "products"
        ][0]
        return rate["delivered"], overview["counts"]["entregue"]

    card = nagare.task()
    before = numbers()
    nagare.move(card["id"], "A fazer")
    assert nagare.cancel(card["id"]).status_code == 200
    assert numbers() == before
    assert nagare.card(card["id"])["delivered_at"] is None


def test_the_cancelled_stay_in_a_list_newest_first(nagare) -> None:
    first, second = nagare.task(), nagare.task()
    nagare.cancel(first["id"], "opened_by_mistake")
    nagare.cancel(second["id"], "other", note="Virou outra coisa")
    listed = nagare.client.get(
        f"{API}/boards/{nagare.board}/cancelled", headers=nagare.reader
    ).json()["items"]
    mine = [c for c in listed if c["id"] in (first["id"], second["id"])]
    assert {c["key"]: c["reason_name"] for c in mine} == {
        second["key"]: "Outro",
        first["key"]: "Aberta por engano",
    }
    assert all(c["by"] and c["at"] for c in mine)


# ---------------------------------------------------------------------------
# a card never goes back
# ---------------------------------------------------------------------------


def test_a_cancelled_task_is_not_restored(nagare) -> None:
    card = nagare.task()
    nagare.cancel(card["id"])
    refused = nagare.client.patch(
        f"{API}/cards/{card['id']}", json={"archived": False}, headers=nagare.editor
    )
    assert refused.status_code == 409 and code(refused) == "card_never_goes_back"
    assert nagare.card(card["id"])["archived"] is True


def test_opening_again_creates_another_card_that_explains_itself(nagare) -> None:
    me = nagare.client.get(f"{API}/auth/me", headers=nagare.editor).json()
    card = nagare.task(
        title="Preparar contrato",
        description="Minuta com cláusula de reajuste.",
        assignee_id=me["id"],
        due_date="2027-01-10",
        service_class="fixed_date",
        size="m",
        tags=["contrato"],
    )
    for title, done in (("Rascunho", True), ("Revisão", False)):
        task = nagare.client.post(
            f"{API}/cards/{card['id']}/tasks", json={"title": title}, headers=nagare.editor
        ).json()
        if done:
            nagare.client.patch(
                f"{API}/tasks/{task['id']}", json={"is_done": True}, headers=nagare.editor
            )
    nagare.move(card["id"], "A fazer")
    assert nagare.reopen(card["id"]).status_code == 409, "it is still open"
    nagare.cancel(card["id"], "opened_by_mistake", note="Era de outro cliente")

    opened = nagare.reopen(card["id"])
    assert opened.status_code == 201, opened.text
    new = nagare.card(opened.json()["id"])
    assert new["id"] != card["id"] and new["key"] != card["key"]
    assert new["column_name"] == "Entrada"
    assert new["previous_card"]["key"] == card["key"]
    for field in ("title", "assignee_id", "service_class", "size", "tags", "due_date"):
        assert new[field] == nagare.card(card["id"])[field], field
    assert [(t["title"], t["is_done"]) for t in new["tasks"]] == [
        ("Rascunho", True),
        ("Revisão", False),
    ]
    for text in (
        card["key"],
        "Aberta por engano: Era de outro cliente",
        f"por {me['name']}",
        "A fazer",
        "prazo 10/01/2027",
        "Minuta com cláusula de reajuste.",
    ):
        assert text in new["description"], text

    old = nagare.card(card["id"])
    assert old["archived"] is True and old["exit"]["reason"] == "opened_by_mistake"
    left = datetime.fromisoformat(old["exit"]["at"].replace("Z", "+00:00"))
    brasilia = left.astimezone(ZoneInfo("America/Sao_Paulo"))
    assert f"cancelada em {brasilia:%d/%m/%Y, às %H:%M}" in new["description"], "Brasília time"
    assert old["next_card"]["key"] == new["key"]
    again = nagare.reopen(card["id"])
    assert again.status_code == 200 and again.json()["id"] == new["id"], "never two"


def test_a_task_without_a_project_is_opened_again_with_the_same_prefix(nagare) -> None:
    card = nagare.task()
    assert card["project_id"] is None
    nagare.cancel(card["id"])
    new = nagare.reopen(card["id"]).json()
    assert new["key"].split("-")[0] == card["key"].split("-")[0]


# ---------------------------------------------------------------------------
# the providência and its card
# ---------------------------------------------------------------------------


def test_cancelling_the_card_tells_the_pampufa_why_and_who(nagare) -> None:
    provid, card = nagare.providencia()
    nagare.events()
    nagare.cancel(card["id"], "client_gave_up", note="Encerrou o contrato")
    sent = [p for e, p in nagare.events() if p["providencia_id"] == provid]
    assert len(sent) == 1
    assert sent[0]["cancelado"]["motivo"] == "client_gave_up"
    assert sent[0]["cancelado"]["motivo_nome"] == "Cliente desistiu"
    assert sent[0]["cancelado"]["nota"] == "Encerrou o contrato"
    assert sent[0]["cancelado"]["por"]["sub"]


def test_the_event_keeps_the_name_an_older_pampufa_knows(nagare) -> None:
    _, card = nagare.providencia()
    nagare.events()
    nagare.cancel(card["id"])
    assert [e for e, _ in nagare.events()] == ["cartao.arquivado"]


def test_cancelling_in_the_pampufa_cancels_the_card(nagare) -> None:
    provid, card = nagare.providencia()
    nagare.move(card["id"], "A fazer")
    nagare.events()
    person = {
        "sub": str(uuid.uuid4()),
        "email": f"{uuid.uuid4().hex[:6]}@grupo-sr.test",
        "nome": "Quem cancelou",
    }
    body = {"motivo": "not_needed", "nota": "Pagou por fora", "por": person}
    url = f"{API}/integration/providencias/{provid}/cancel"
    done = nagare.client.post(url, json=body, headers=nagare.service)
    assert done.status_code == 200, done.text
    assert done.json()["changed"] is True and done.json()["state"] == "discarded"
    seen = nagare.card(card["id"])
    assert seen["exit"]["by"] == "Quem cancelou"
    assert seen["exit"]["note"] == "Pagou por fora"
    assert nagare.events() == [], "the Pampufa already knows"

    again = nagare.client.post(url, json=body, headers=nagare.service)
    assert again.status_code == 200 and again.json()["changed"] is False
    assert nagare.client.post(url, json=body, headers=nagare.editor).status_code == 403


def test_cancelling_in_the_pampufa_never_undoes_a_delivery(nagare) -> None:
    provid, card = nagare.providencia()
    for column in ("A fazer", "Fazendo", "Entregue"):
        nagare.move(card["id"], column)
    done = nagare.client.post(
        f"{API}/integration/providencias/{provid}/cancel",
        json={"motivo": "not_needed"},
        headers=nagare.service,
    )
    assert done.status_code == 200 and done.json()["changed"] is False
    assert done.json()["state"] == "delivered"
    assert nagare.card(card["id"])["exit"] is None


def test_an_unknown_reason_from_the_pampufa_becomes_other(nagare) -> None:
    provid, card = nagare.providencia()
    nagare.client.post(
        f"{API}/integration/providencias/{provid}/cancel",
        json={"motivo": "novo_motivo", "motivo_nome": "Motivo novo", "nota": "texto"},
        headers=nagare.service,
    )
    exit_ = nagare.card(card["id"])["exit"]
    assert (exit_["reason"], exit_["note"]) == ("other", "Motivo novo: texto")


def test_opening_a_providencia_card_again_opens_another_providencia(nagare) -> None:
    provid, card = nagare.providencia()
    nagare.cancel(card["id"], "opened_by_mistake")
    nagare.events()
    new = nagare.reopen(card["id"]).json()
    sent = nagare.events()
    assert [e for e, _ in sent] == ["cartao.reaberto"]
    payload = sent[0][1]
    assert payload["providencia_id"] == provid
    assert payload["nova_providencia_id"] != provid
    assert payload["cartao_chave"] == new["key"]
    assert payload["cartao_anterior_chave"] == card["key"]
    assert card["key"] in payload["contexto"]
    # the new card answers for the new providência, and delivers it
    for column in ("A fazer", "Fazendo", "Entregue"):
        nagare.move(new["id"], column)
    closed = [p for e, p in nagare.events() if e == "cartao.entregue"]
    assert [p["providencia_id"] for p in closed] == [payload["nova_providencia_id"]]


def test_a_new_providencia_continues_the_cancelled_one(nagare) -> None:
    provid, card = nagare.providencia()
    nagare.cancel(card["id"])
    _, new = nagare.providencia(anterior_id=provid, contexto="Venceu mais um título do cliente.")
    seen = nagare.card(new["id"])
    assert seen["previous_card"]["key"] == card["key"]
    assert seen["description"].startswith("Venceu mais um título do cliente.")
    assert nagare.card(card["id"])["next_card"]["key"] == new["key"]


def test_opened_again_in_both_places_is_still_one_card(nagare) -> None:
    provid, card = nagare.providencia()
    nagare.cancel(card["id"])
    opened = nagare.reopen(card["id"]).json()
    body = providencia(anterior_id=provid)
    done = nagare.client.post(f"{API}/integration/providencias", json=body, headers=nagare.service)
    assert done.status_code == 200, done.text
    assert done.json()["card"]["id"] == opened["id"]
    state = nagare.client.get(
        f"{API}/integration/providencias/{body['providencia_id']}", headers=nagare.service
    ).json()
    assert state["state"] == "open" and state["card"]["id"] == opened["id"]


# ---------------------------------------------------------------------------
# court deadlines
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    "extra",
    [
        {"tipo": "publicacao_a_analisar"},
        {"tipo": "intimacao_pendente"},
        {"tipo": "defensoria_prazo"},
        {"tipo": "andamentos_parados"},
        {"tipo": "tipo_novo", "prazo_judicial": True},
    ],
)
def test_a_court_deadline_needs_a_text_and_a_confirmation(nagare, extra) -> None:
    _, card = nagare.providencia(servico="sradv", **extra)
    assert nagare.card(card["id"])["judicial"] is True
    assert code(nagare.cancel(card["id"], confirm=True)) == "discard_note_required"
    refused = nagare.cancel(card["id"], note="Já respondida")
    assert refused.status_code == 409 and code(refused) == "judicial_confirmation_required"
    for archive in (
        nagare.client.delete(f"{API}/cards/{card['id']}", headers=nagare.editor),
        nagare.client.patch(
            f"{API}/cards/{card['id']}", json={"archived": True}, headers=nagare.editor
        ),
    ):
        assert archive.status_code == 409 and code(archive) == "judicial_needs_cancel"
    assert card["id"] in nagare.on_the_board()
    done = nagare.cancel(card["id"], note="Já respondida", confirm=True)
    assert done.status_code == 200, done.text


# ---------------------------------------------------------------------------
# the standalone Nagare
# ---------------------------------------------------------------------------


def test_the_standalone_nagare_stays_as_it_was(client, auth, board_id: str) -> None:
    master = auth("master")
    items = client.get(f"{API}/discard-reasons", headers=master).json()["items"]
    assert "no_value" in [r["key"] for r in items]
    assert "not_needed" not in [r["key"] for r in items]
    card = client.post(
        f"{API}/cards", json={"board_id": board_id, "title": "Avulsa"}, headers=master
    ).json()
    try:
        done = client.post(
            f"{API}/cards/{card['id']}/discard", json={"reason": "no_value"}, headers=master
        )
        assert done.status_code == 200, done.text
        refused = client.post(f"{API}/cards/{card['id']}/reopen", headers=master)
        assert refused.status_code == 409 and code(refused) == "restore_instead"
        back = client.patch(f"{API}/cards/{card['id']}", json={"archived": False}, headers=master)
        assert back.status_code == 200 and back.json()["exit_kind"] is None
    finally:
        client.delete(f"{API}/cards/{card['id']}", headers=master)


def test_a_step_cancelled_on_the_board_is_opened_again_by_its_service(nagare) -> None:
    """CONS-2: the step of an SR Adv folder set back to "a fazer" gets a new card."""
    assert OTHER != PRODUCT
    step = str(uuid.uuid4())
    url = f"{API}/integration/cards/sradv/{step}"
    body = {"titulo": "1. Consulta de viabilidade", "descricao": "Do serviço", "etiquetas": []}
    card = nagare.client.put(url, json=body, headers=nagare.service).json()["card"]
    nagare.cancel(card["id"], "solved_elsewhere")
    state = nagare.client.post(
        f"{API}/integration/cards/sradv/state", json={"ids": [step]}, headers=nagare.service
    ).json()["itens"][0]
    assert state["arquivado"] is True
    back = nagare.client.put(url, json=body, headers=nagare.service)
    assert back.status_code == 200, back.text
    new = back.json()["card"]
    assert new["id"] != card["id"] and new["arquivado"] is False
    seen = nagare.card(new["id"])
    assert seen["description"] == "Do serviço"
    assert card["chave"] in seen["comments"][0]["body"]
    assert nagare.card(card["id"])["archived"] is True
