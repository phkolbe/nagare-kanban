"""NGK-150 (UP1–UP9): cost of delay, CD3 triage and discard with a reason.

One board of the ``upstream_downstream`` template per test, so the counts are the test's own:

* five cards of size ``m`` delivered at once (median lead time below half a day: 0.5 days);
* options in "Ideas" with and without size or cost, ranked by CD3;
* a discard before the commitment point and an abort after it, with the two rates.
"""

from __future__ import annotations

import uuid
from collections.abc import Iterator
from typing import Any

import pytest

API = "/api/v1"


@pytest.fixture()
def master(auth) -> dict[str, str]:
    return auth("master")


@pytest.fixture()
def quadro(client, master) -> Iterator[dict[str, Any]]:
    body = {
        "name": f"Upstream {uuid.uuid4().hex[:8]}",
        "kind": "operational",
        "template": "upstream_downstream",
    }
    response = client.post(f"{API}/boards", json=body, headers=master)
    assert response.status_code == 201, response.text
    yield response.json()
    client.delete(f"{API}/boards/{response.json()['id']}?hard=true", headers=master)


def _col(board: dict[str, Any], name: str) -> str:
    return next(c["id"] for c in board["columns"] if c["name"] == name)


def _criar(client, master, board, column: str = "Ideas", **extra: Any) -> dict[str, Any]:
    body = {"board_id": board["id"], "title": f"Opção {uuid.uuid4().hex[:4]}", **extra}
    body["column_id"] = _col(board, column)
    response = client.post(f"{API}/cards", json=body, headers=master)
    assert response.status_code == 201, response.text
    return response.json()


def _mover(client, master, board, card_id: str, column: str) -> None:
    response = client.post(
        f"{API}/cards/{card_id}/move",
        json={"to_column_id": _col(board, column), "force": True},
        headers=master,
    )
    assert response.status_code == 200, response.text


def _entregar(client, master, board, n: int, size: str) -> None:
    columns = [c["name"] for c in board["columns"]]
    after = columns[columns.index("Analysis") :]
    for _ in range(n):
        card = _criar(client, master, board, size=size)
        for column in after:
            _mover(client, master, board, card["id"], column)


def _patch(client, master, card_id: str, **body: Any) -> dict[str, Any]:
    response = client.patch(f"{API}/cards/{card_id}", json=body, headers=master)
    assert response.status_code == 200, response.text
    return response.json()


def _triagem(client, master, board) -> dict[str, Any]:
    response = client.get(f"{API}/boards/{board['id']}/triage", headers=master)
    assert response.status_code == 200, response.text
    return response.json()


def test_the_flag_is_on_in_the_standalone_nagare(client, master) -> None:
    me = client.get(f"{API}/auth/me", headers=master).json()
    assert me["flags"]["cost_of_delay"] is True


def test_triage_ranks_by_cd3_and_says_what_is_missing(client, master, quadro) -> None:
    _entregar(client, master, quadro, 5, "m")
    caro = _criar(client, master, quadro, size="m", cod_value="high", cod_urgency="now")
    barato = _criar(client, master, quadro, size="s")
    barato = _patch(client, master, barato["id"], cod_value="low", cod_urgency="can_wait")
    sem_tamanho = _criar(client, master, quadro)
    _patch(client, master, sem_tamanho["id"], cod_value="medium", cod_urgency="decays")
    sem_custo = _criar(client, master, quadro, size="l")

    triagem = _triagem(client, master, quadro)
    assert triagem["mode"] == "scale"
    assert triagem["durations"]["m"] == {"days": 0.5, "source": "history", "sample": 5}
    assert triagem["durations"]["s"]["source"] == "table"
    assert triagem["durations"]["s"]["days"] == 3
    keys = [item["key"] for item in triagem["items"]]
    assert keys[:2] == [caro["key"], barato["key"]]
    first, second = triagem["items"][0], triagem["items"][1]
    # high (5) × now (5) = 25 points a week, over half a day: 25 ÷ (0.5 ÷ 7) = 350
    assert first["cod"] == 25 and first["cd3"] == 350 and first["rank"] == 1
    # low (1) × can wait (1) over 3 days: 1 ÷ (3 ÷ 7) = 2.33
    assert second["cd3"] == 2.33 and second["duration_source"] == "table"
    missing = {item["key"]: item["missing"] for item in triagem["items"][2:]}
    assert missing == {sem_tamanho["key"]: "size", sem_custo["key"]: "cost"}
    assert all(item["rank"] is None for item in triagem["items"][2:])
    # Delivered and downstream cards are not options.
    assert len(triagem["items"]) == 4


def test_money_mode_and_the_size_table(client, master, quadro) -> None:
    try:
        changed = client.put(
            f"{API}/cost-of-delay/settings",
            json={"mode": "money", "size_days": {"s": 7}},
            headers=master,
        )
        assert changed.status_code == 200, changed.text
        assert changed.json()["mode"] == "money"
        assert changed.json()["size_days"]["s"] == 7
        assert changed.json()["size_days"]["m"] == 8
        card = _criar(client, master, quadro, size="s", cod_weekly=1400)
        assert card["cod_weekly"] == 1400
        item = _triagem(client, master, quadro)["items"][0]
        # R$ 1.400 a week over 7 days (one week): CD3 1.400
        assert item["cod"] == 1400 and item["cd3"] == 1400 and item["duration_days"] == 7

        wrong = client.put(
            f"{API}/cost-of-delay/settings", json={"size_days": {"xxl": 3}}, headers=master
        )
        assert wrong.status_code == 400
        assert wrong.json()["error"]["code"] == "invalid_size_days"
    finally:
        back = client.put(
            f"{API}/cost-of-delay/settings",
            json={"mode": "scale", "size_days": None},
            headers=master,
        )
        assert back.status_code == 200
        assert back.json()["mode"] == "scale" and back.json()["size_days"]["s"] == 3


def test_discard_before_and_abort_after_the_commitment(client, master, quadro) -> None:
    _entregar(client, master, quadro, 2, "m")
    opcao = _criar(client, master, quadro)
    compromisso = _criar(client, master, quadro)
    _mover(client, master, quadro, compromisso["id"], "Analysis")

    sem_texto = client.post(
        f"{API}/cards/{opcao['id']}/discard", json={"reason": "other"}, headers=master
    )
    assert sem_texto.status_code == 400
    assert sem_texto.json()["error"]["code"] == "discard_note_required"
    errado = client.post(
        f"{API}/cards/{opcao['id']}/discard", json={"reason": "nope"}, headers=master
    )
    assert errado.status_code == 400
    assert errado.json()["error"]["code"] == "invalid_discard_reason"

    descartado = client.post(
        f"{API}/cards/{opcao['id']}/discard",
        json={"reason": "duplicate", "note": "  igual ao   outro "},
        headers=master,
    )
    assert descartado.status_code == 200, descartado.text
    card = descartado.json()
    assert card["archived"] is True
    assert (card["exit_kind"], card["exit_reason"], card["exit_note"]) == (
        "discarded",
        "duplicate",
        "igual ao outro",
    )
    again = client.post(
        f"{API}/cards/{opcao['id']}/discard", json={"reason": "duplicate"}, headers=master
    )
    assert again.status_code == 409

    abortado = client.post(
        f"{API}/cards/{compromisso['id']}/discard", json={"reason": "too_costly"}, headers=master
    )
    assert abortado.status_code == 200, abortado.text
    assert abortado.json()["exit_kind"] == "aborted"

    taxas = client.get(f"{API}/boards/{quadro['id']}/metrics/discard", headers=master)
    assert taxas.status_code == 200, taxas.text
    t = taxas.json()
    # committed: the two delivered + the aborted one; delivered: two
    assert (t["discarded"], t["committed"], t["aborted"], t["delivered"]) == (1, 3, 1, 2)
    assert t["discard_rate_pct"] == 25.0  # 1 ÷ (1 + 3)
    assert t["abort_rate_pct"] == 33.3  # 1 ÷ (1 + 2)
    assert t["low_confidence"] is True
    assert {(r["kind"], r["reason"], r["count"]) for r in t["reasons"]} == {
        ("discarded", "duplicate", 1),
        ("aborted", "too_costly", 1),
    }
    # both left in the same second here: the order between them is not the point
    assert {c["key"] for c in t["cards"]} == {compromisso["key"], opcao["key"]}

    # A delivered card is archived, not discarded.
    columns = [c["name"] for c in quadro["columns"]]
    entregue = _criar(client, master, quadro)
    for column in columns[columns.index("Analysis") :]:
        _mover(client, master, quadro, entregue["id"], column)
    recusa = client.post(
        f"{API}/cards/{entregue['id']}/discard", json={"reason": "duplicate"}, headers=master
    )
    assert recusa.status_code == 409
    assert recusa.json()["error"]["code"] == "card_delivered"

    # Restoring the card clears the exit; the rates forget it.
    volta = _patch(client, master, opcao["id"], archived=False)
    assert volta["archived"] is False and volta["exit_kind"] is None
    assert volta["exit_reason"] is None and volta["exited_at"] is None
    t = client.get(f"{API}/boards/{quadro['id']}/metrics/discard", headers=master).json()
    assert t["discarded"] == 0

    eventos = client.get(f"{API}/cards/{compromisso['id']}/history", headers=master)
    if eventos.status_code == 200:
        items = eventos.json()["events"]
        assert any(e.get("field") == "aborted" and e["old_value"] == "too_costly" for e in items)


def test_the_kmm_has_the_discard_rate_at_ml4(client, master, quadro) -> None:
    response = client.get(f"{API}/boards/{quadro['id']}/metrics/kmm", headers=master)
    assert response.status_code == 200, response.text
    ml4 = next(level for level in response.json()["levels"] if level["level"] == "ML4")
    keys = [m["key"] for m in ml4["metrics"]]
    assert "upstream_discard_rate" in keys


def test_the_product_reasons_are_edited_like_the_card_types(client, master, auth) -> None:
    lista = client.get(f"{API}/discard-reasons", headers=master)
    assert lista.status_code == 200, lista.text
    keys = [r["key"] for r in lista.json()["items"]]
    assert keys[:2] == ["no_value", "duplicate"] and "other" in keys

    nome = f"Fora da estratégia {uuid.uuid4().hex[:4]}"
    criado = client.post(f"{API}/discard-reasons", json={"name": nome}, headers=master)
    assert criado.status_code == 201, criado.text
    novo = next(r for r in criado.json()["items"] if r["name"] == nome)
    assert novo["key"].startswith("fora_da_estrategia")
    assert all(not r["builtin"] for r in criado.json()["items"])

    repetido = client.post(f"{API}/discard-reasons", json={"name": nome.upper()}, headers=master)
    assert repetido.status_code == 409

    arquivado = client.patch(
        f"{API}/discard-reasons/{novo['key']}", json={"archived": True}, headers=master
    )
    assert arquivado.status_code == 200
    assert next(r for r in arquivado.json()["items"] if r["key"] == novo["key"])["archived"]

    keys = [r["key"] for r in arquivado.json()["items"]]
    ordem = client.post(
        f"{API}/discard-reasons/order", json={"keys": list(reversed(keys))}, headers=master
    )
    assert ordem.status_code == 200
    assert [r["key"] for r in ordem.json()["items"]] == list(reversed(keys))
    client.post(f"{API}/discard-reasons/order", json={"keys": keys}, headers=master)

    apagado = client.delete(f"{API}/discard-reasons/{novo['key']}", headers=master)
    assert apagado.status_code == 200
    assert novo["key"] not in [r["key"] for r in apagado.json()["items"]]

    viewer = auth("viewer")
    assert client.get(f"{API}/discard-reasons", headers=viewer).status_code == 200
    proibido = client.post(f"{API}/discard-reasons", json={"name": "x"}, headers=viewer)
    assert proibido.status_code == 403


def test_the_flag_off_closes_the_routes(client, master, quadro) -> None:
    off = client.patch(f"{API}/flags/cost_of_delay", json={"is_enabled": False}, headers=master)
    assert off.status_code == 200, off.text
    try:
        assert client.get(f"{API}/boards/{quadro['id']}/triage", headers=master).status_code in (
            403,
            404,
        )
        kmm = client.get(f"{API}/boards/{quadro['id']}/metrics/kmm", headers=master).json()
        ml4 = next(level for level in kmm["levels"] if level["level"] == "ML4")
        assert "upstream_discard_rate" not in [m["key"] for m in ml4["metrics"]]
    finally:
        on = client.patch(f"{API}/flags/cost_of_delay", json={"is_enabled": True}, headers=master)
        assert on.status_code == 200
