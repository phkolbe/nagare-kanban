"""Agenda dos relatorios (NGK-121, Reports onda 3; decisoes R25, R32 e R33 de 29/11/2026).

- a agenda emite o periodo fechado anterior (semana seg-dom ou mes inteiro) e avisa o dono;
- perdeu varias vezes (Nagare fora do ar): emite so a mais recente, uma vez;
- cada um mexe nas proprias agendas; master e administradores veem e pausam as dos outros.
"""

from __future__ import annotations

import asyncio
from collections.abc import Iterator
from datetime import UTC, date, datetime, timedelta
from typing import Any
from zoneinfo import ZoneInfo

import pytest

from sqlhelper import Database

API = "/api/v1"
SP = ZoneInfo("America/Sao_Paulo")


# ------------------------------------------------------------------ datas (funcoes puras)


def test_proxima_vez_semanal_e_mensal() -> None:
    from backend.app.reports.agenda import next_run

    domingo_22h_sp = datetime(2026, 11, 29, 22, 0, tzinfo=SP).astimezone(UTC)
    segunda_8h = next_run("weekly", 0, None, 8, SP, domingo_22h_sp)
    assert segunda_8h == datetime(2026, 11, 30, 8, 0, tzinfo=SP).astimezone(UTC)
    # Exatamente na hora: a proxima e a da semana seguinte.
    assert next_run("weekly", 0, None, 8, SP, segunda_8h) == segunda_8h + timedelta(days=7)
    dia_1 = next_run("monthly", None, 1, 8, SP, domingo_22h_sp)
    assert dia_1 == datetime(2026, 12, 1, 8, 0, tzinfo=SP).astimezone(UTC)
    dezembro = datetime(2026, 12, 15, tzinfo=UTC)
    assert next_run("monthly", None, 10, 8, SP, dezembro) == datetime(
        2027, 1, 10, 8, 0, tzinfo=SP
    ).astimezone(UTC)


def test_a_vez_mais_recente_perdida() -> None:
    from backend.app.reports.agenda import latest_run

    quinta = datetime(2026, 12, 17, 12, 0, tzinfo=SP).astimezone(UTC)
    assert latest_run("weekly", 0, None, 8, SP, quinta) == datetime(
        2026, 12, 14, 8, 0, tzinfo=SP
    ).astimezone(UTC)
    segunda_7h = datetime(2026, 12, 14, 7, 0, tzinfo=SP).astimezone(UTC)
    assert latest_run("weekly", 0, None, 8, SP, segunda_7h) == datetime(
        2026, 12, 7, 8, 0, tzinfo=SP
    ).astimezone(UTC)
    assert latest_run("monthly", None, 1, 8, SP, quinta) == datetime(
        2026, 12, 1, 8, 0, tzinfo=SP
    ).astimezone(UTC)
    janeiro = datetime(2027, 1, 1, 7, 0, tzinfo=SP).astimezone(UTC)
    assert latest_run("monthly", None, 1, 8, SP, janeiro) == datetime(
        2026, 12, 1, 8, 0, tzinfo=SP
    ).astimezone(UTC)


# ------------------------------------------------------------------ API


@pytest.fixture()
def master(auth) -> dict[str, str]:
    return auth("master")


@pytest.fixture()
def agenda(client, master, board) -> Iterator[dict[str, Any]]:
    body = {"template": "delivery_review", "cadence": "weekly", "hour": 8, "board_id": board["id"]}
    response = client.post(f"{API}/reports/schedules", json=body, headers=master)
    assert response.status_code == 201, response.text
    row = response.json()
    yield row
    client.delete(f"{API}/reports/schedules/{row['id']}", headers=master)


def test_criar_agenda_marca_a_proxima_segunda(agenda, users) -> None:
    assert agenda["cadence"] == "weekly"
    assert agenda["weekday"] == 0 and agenda["day"] is None and agenda["hour"] == 8
    assert agenda["active"] is True
    assert agenda["owner"]["id"] == users["master"]["id"]
    proxima = datetime.fromisoformat(agenda["next_run_at"].replace("Z", "+00:00"))
    assert proxima > datetime.now(UTC)
    assert proxima.weekday() == 0 and proxima.hour == 8, "o workspace semeado esta em UTC"


def test_so_quem_emite_agenda(client, auth, board) -> None:
    body = {"template": "delivery_review", "board_id": board["id"]}
    for papel in ("editor", "viewer"):
        assert (
            client.post(f"{API}/reports/schedules", json=body, headers=auth(papel)).status_code
            == 403
        )


def test_agenda_com_escopo_invalido_e_recusada(client, master) -> None:
    """REP-02 sem projeto nao abre: a agenda falharia toda semana."""
    response = client.post(
        f"{API}/reports/schedules", json={"template": "project_status"}, headers=master
    )
    assert response.status_code == 400, response.text


def test_cada_um_as_suas_admin_ve_e_pausa(client, auth, master, agenda) -> None:
    admin = auth("administrator")
    assert agenda["id"] in [
        a["id"] for a in client.get(f"{API}/reports/schedules", headers=admin).json()["items"]
    ]
    assert agenda["id"] not in [
        a["id"]
        for a in client.get(f"{API}/reports/schedules", headers=auth("editor")).json()["items"]
    ]
    pausa = client.patch(
        f"{API}/reports/schedules/{agenda['id']}", json={"active": False}, headers=admin
    )
    assert pausa.status_code == 200, pausa.text
    assert pausa.json()["active"] is False
    hora = client.patch(f"{API}/reports/schedules/{agenda['id']}", json={"hour": 9}, headers=admin)
    assert hora.status_code == 403
    assert hora.json()["error"]["code"] == "report_schedule_not_yours"
    assert (
        client.delete(f"{API}/reports/schedules/{agenda['id']}", headers=admin).status_code == 403
    )

    volta = client.patch(
        f"{API}/reports/schedules/{agenda['id']}", json={"active": True, "hour": 9}, headers=master
    )
    assert volta.status_code == 200, volta.text
    assert volta.json()["active"] is True
    proxima = datetime.fromisoformat(volta.json()["next_run_at"].replace("Z", "+00:00"))
    assert proxima.hour == 9 and proxima > datetime.now(UTC)


def test_mensal_no_dia_escolhido(client, master, board) -> None:
    response = client.post(
        f"{API}/reports/schedules",
        json={
            "template": "delivery_review",
            "cadence": "monthly",
            "day": 5,
            "board_id": board["id"],
        },
        headers=master,
    )
    assert response.status_code == 201, response.text
    row = response.json()
    try:
        assert row["weekday"] is None and row["day"] == 5
        assert datetime.fromisoformat(row["next_run_at"].replace("Z", "+00:00")).day == 5
    finally:
        client.delete(f"{API}/reports/schedules/{row['id']}", headers=master)


# ------------------------------------------------------------------ a rodada


def rodada(app, now: datetime) -> int:
    from backend.app.db import Database as AppDatabase
    from backend.app.reports.agenda import run_due

    async def run() -> int:
        database = AppDatabase(app.state.database.url)
        try:
            return await run_due(database.sessions, now=now.isoformat().replace("+00:00", "Z"))
        finally:
            await database.dispose()

    return asyncio.run(run())


def test_a_rodada_emite_o_periodo_fechado_e_avisa_o_dono(
    client, app, master, agenda, db: Database
) -> None:
    proxima = datetime.fromisoformat(agenda["next_run_at"].replace("Z", "+00:00"))
    assert rodada(app, proxima - timedelta(minutes=1)) == 0, "ainda nao venceu"

    assert rodada(app, proxima + timedelta(minutes=5)) == 1
    emitidos = db.q("SELECT * FROM report_issues WHERE schedule_id = ?", agenda["id"])
    assert len(emitidos) == 1
    emitido = emitidos[0]
    segunda = proxima.date()
    assert str(emitido["period_from"])[:10] == (segunda - timedelta(days=7)).isoformat()
    assert str(emitido["period_to"])[:10] == (segunda - timedelta(days=1)).isoformat()

    sino = client.get(f"{API}/notifications?limit=100", headers=master).json()["items"]
    aviso = next(a for a in sino if a["link"] == f"/reports/issued/{emitido['id']}")
    assert aviso["kind"] == "report_scheduled"
    assert "REP-01" in aviso["title"]

    lista = client.get(f"{API}/reports/schedules", headers=master).json()["items"]
    depois = next(a for a in lista if a["id"] == agenda["id"])
    assert depois["last_issue_id"] == emitido["id"] and depois["last_error"] is None
    assert datetime.fromisoformat(
        depois["next_run_at"].replace("Z", "+00:00")
    ) == proxima + timedelta(days=7)
    issued = client.get(f"{API}/reports/issued/{emitido['id']}", headers=master).json()
    assert issued["schedule_id"] == agenda["id"]

    assert rodada(app, proxima + timedelta(minutes=10)) == 0, "a mesma vez nao sai duas vezes"


def test_perdidas_saem_uma_vez_so_a_mais_recente(client, app, master, agenda, db: Database) -> None:
    proxima = datetime.fromisoformat(agenda["next_run_at"].replace("Z", "+00:00"))
    tres_semanas = proxima + timedelta(days=15, hours=3)
    assert rodada(app, tres_semanas) == 1
    emitidos = db.q("SELECT * FROM report_issues WHERE schedule_id = ?", agenda["id"])
    assert len(emitidos) == 1
    ultima_segunda: date = (proxima + timedelta(days=14)).date()
    assert str(emitidos[0]["period_from"])[:10] == (ultima_segunda - timedelta(days=7)).isoformat()
    lista = client.get(f"{API}/reports/schedules", headers=master).json()["items"]
    depois = next(a for a in lista if a["id"] == agenda["id"])
    assert datetime.fromisoformat(
        depois["next_run_at"].replace("Z", "+00:00")
    ) == proxima + timedelta(days=21)


def test_agenda_pausada_nao_emite(client, app, master, agenda, db: Database) -> None:
    client.patch(f"{API}/reports/schedules/{agenda['id']}", json={"active": False}, headers=master)
    proxima = datetime.fromisoformat(agenda["next_run_at"].replace("Z", "+00:00"))
    assert rodada(app, proxima + timedelta(days=1)) == 0
    assert db.q("SELECT id FROM report_issues WHERE schedule_id = ?", agenda["id"]) == []
