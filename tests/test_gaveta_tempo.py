"""O tempo na gaveta do cartão segue as regras das Métricas (KAWA-104).

Um cartão por teste, com os instantes gravados à mão: a conta vem deles, não dos segundos
guardados no movimento. O relógio para na entrega e no descarte; o envelope só entra na
eficiência quando o quadro o conta.
"""

from __future__ import annotations

import uuid
from collections.abc import Iterator
from datetime import UTC, datetime, timedelta
from typing import Any

import pytest

API = "/api/v1"
#: Bem antes de agora: um relógio que não parasse apareceria na conta.
INICIO = datetime.now(UTC).replace(microsecond=0) - timedelta(days=30)


@pytest.fixture()
def master(auth) -> dict[str, str]:
    return auth("master")


@pytest.fixture()
def quadro(client, master) -> Iterator[dict[str, Any]]:
    corpo = {
        "name": f"Gaveta {uuid.uuid4().hex[:8]}",
        "kind": "operational",
        "template": "upstream_downstream",
    }
    resposta = client.post(f"{API}/boards", json=corpo, headers=master)
    assert resposta.status_code == 201, resposta.text
    yield resposta.json()
    client.delete(f"{API}/boards/{resposta.json()['id']}?hard=true", headers=master)


def _iso(horas: float) -> str:
    return (INICIO + timedelta(hours=horas)).strftime("%Y-%m-%dT%H:%M:%SZ")


def _cartao(client, master, quadro: dict[str, Any], coluna: dict[str, Any]) -> str:
    resposta = client.post(
        f"{API}/cards",
        json={"board_id": quadro["id"], "title": "Tempo", "column_id": coluna["id"]},
        headers=master,
    )
    assert resposta.status_code == 201, resposta.text
    return resposta.json()["id"]


def _mover(client, master, cartao: str, coluna: dict[str, Any]) -> None:
    resposta = client.post(
        f"{API}/cards/{cartao}/move",
        json={"to_column_id": coluna["id"], "force": True},
        headers=master,
    )
    assert resposta.status_code == 200, resposta.text


def _datar(db, cartao: str, colunas: list[dict[str, Any]], horas: list[float]) -> None:
    """Grava o instante de cada entrada em coluna, na ordem do percurso."""
    for coluna, hora in zip(colunas, horas, strict=True):
        db.ex(
            "UPDATE card_movements SET moved_at = ? WHERE card_id = ? AND to_column_id = ?",
            _iso(hora),
            cartao,
            coluna["id"],
        )


def _ler(client, master, cartao: str) -> tuple[dict[str, Any], dict[str, Any]]:
    detalhe = client.get(f"{API}/cards/{cartao}", headers=master)
    historico = client.get(f"{API}/cards/{cartao}/history", headers=master)
    assert detalhe.status_code == 200, detalhe.text
    assert historico.status_code == 200, historico.text
    return detalhe.json(), historico.json()


def test_o_relogio_para_na_entrega_e_as_visitas_seguem_os_movimentos(
    client, master, quadro, db
) -> None:
    colunas = [c for c in quadro["columns"] if c["kind"] != "envelope"]
    cartao = _cartao(client, master, quadro, colunas[0])
    for coluna in colunas[1:]:
        _mover(client, master, cartao, coluna)
    horas = [float(10 * i) for i in range(len(colunas))]
    _datar(db, cartao, colunas, horas)
    db.ex(
        "UPDATE cards SET created_at = ?, opened_at = NULL, delivered_at = ? WHERE id = ?",
        _iso(0),
        _iso(horas[-1]),
        cartao,
    )

    detalhe, historico = _ler(client, master, cartao)

    visitas = detalhe["intervals"]
    assert [v["column_id"] for v in visitas] == [c["id"] for c in colunas]
    assert {v["movement_id"] for v in visitas} == {m["id"] for m in detalhe["movements"]}
    assert [v["seconds"] for v in visitas] == [36_000.0] * (len(colunas) - 1) + [0.0]
    assert [v["is_open"] for v in visitas] == [False] * (len(colunas) - 1) + [True]
    toque = sum(36_000 for c in colunas if c["kind"] == "activity")
    espera = sum(36_000 for c in colunas if c["kind"] == "queue")
    for totais in (detalhe["flow"], historico["totals"]):
        assert (totais["touch_seconds"], totais["wait_seconds"]) == (toque, espera)
        assert totais["flow_efficiency_pct"] == round(toque / (toque + espera) * 100, 2)
        assert totais["customer_lead_time_days"] == pytest.approx(horas[-1] / 24, abs=0.01)


def test_o_relogio_para_no_descarte(client, master, quadro, db) -> None:
    coluna = next(c for c in quadro["columns"] if c["kind"] != "envelope")
    cartao = _cartao(client, master, quadro, coluna)
    descarte = client.post(
        f"{API}/cards/{cartao}/discard", json={"reason": "duplicate"}, headers=master
    )
    assert descarte.status_code == 200, descarte.text
    _datar(db, cartao, [coluna], [0])
    db.ex("UPDATE cards SET created_at = ?, exited_at = ? WHERE id = ?", _iso(0), _iso(5), cartao)

    detalhe, historico = _ler(client, master, cartao)

    (visita,) = detalhe["intervals"]
    assert (visita["seconds"], visita["left_at"], visita["is_open"]) == (18_000.0, _iso(5), False)
    assert historico["totals"]["touch_seconds"] + historico["totals"]["wait_seconds"] == 18_000


def test_o_envelope_so_conta_na_eficiencia_quando_o_quadro_conta(
    client, master, quadro, db
) -> None:
    envelope = next(c for c in quadro["columns"] if c["kind"] == "envelope")
    atividade = next(c for c in quadro["columns"] if c["kind"] == "activity")
    cartao = _cartao(client, master, quadro, envelope)
    db.ex("UPDATE cards SET envelope_state = 'opened', opened_at = ? WHERE id = ?", _iso(3), cartao)
    _mover(client, master, cartao, atividade)
    _datar(db, cartao, [envelope, atividade], [0, 3])
    db.ex("UPDATE cards SET created_at = ? WHERE id = ?", _iso(0), cartao)
    # descartado uma hora depois de entrar na atividade: 3 h de envelope e 1 h de trabalho
    db.ex(
        "UPDATE cards SET exit_kind = 'discarded', exit_reason = 'duplicate', exited_at = ? "
        "WHERE id = ?",
        _iso(4),
        cartao,
    )

    lidos = {}
    for conta in (False, True):
        db.ex("UPDATE boards SET count_envelope_in_metrics = ? WHERE id = ?", conta, quadro["id"])
        lidos[conta] = _ler(client, master, cartao)[1]["totals"]

    for totais in lidos.values():
        assert (totais["touch_seconds"], totais["envelope_seconds"]) == (3_600, 10_800)
        assert totais["wait_seconds"] == 0
    assert lidos[False]["flow_efficiency_pct"] == 100.0
    assert lidos[True]["flow_efficiency_pct"] == 25.0
