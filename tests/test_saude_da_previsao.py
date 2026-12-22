"""NGK-151 (SP1–SP9): the project's forecast health, a Monte Carlo every night.

One board and one project per test. The board delivers ``por_semana`` cards a week for 12
weeks (dates rewritten by SQL), and the project keeps ``abertos`` open cards on it:

* what counts: open cards (not delivered, not archived nor discarded) against the 12 weeks
  of the project's boards (SP1);
* the bands at 85% and 50%; the bell only on the entry into red, once per entry, for the
  owner and the administrators (SP3);
* the badge in the list and in the project, the night's run redrawn the same (SP4);
* the switch for the owner or an administrator, born on (SP5); the flag off in products;
* the round: once a day from the hour of the settings, active and discovery projects
  only, and at once when the target date changes (SP2, SP7, SP9).
"""

from __future__ import annotations

import asyncio
import uuid
from collections.abc import Iterator
from datetime import UTC, date, datetime, timedelta
from typing import Any
from zoneinfo import ZoneInfo

import pytest

from sqlhelper import Database

API = "/api/v1"
KIND = "project_forecast_red"


@pytest.fixture()
def master(auth) -> dict[str, str]:
    return auth("master")


@pytest.fixture()
def quadro(client, master) -> Iterator[dict[str, Any]]:
    body = {"name": f"Saúde {uuid.uuid4().hex[:8]}", "kind": "operational", "template": "blank"}
    response = client.post(f"{API}/boards", json=body, headers=master)
    assert response.status_code == 201, response.text
    board_id = response.json()["id"]
    for name, segment, kind in (
        ("Próximos", "upstream", "queue"),
        ("Em construção", "downstream", "activity"),
        ("Concluído", "downstream", "done"),
    ):
        column = client.post(
            f"{API}/boards/{board_id}/columns",
            json={"name": name, "segment": segment, "kind": kind},
            headers=master,
        )
        assert column.status_code == 201, column.text
    yield client.get(f"{API}/boards/{board_id}", headers=master).json()
    client.delete(f"{API}/boards/{board_id}?hard=true", headers=master)


@pytest.fixture()
def limpar(db: Database) -> Iterator[None]:
    yield
    db.ex("DELETE FROM notifications WHERE kind = ?", KIND)
    db.ex("DELETE FROM project_forecast_health")


def _col(board: dict[str, Any], name: str) -> str:
    return next(c["id"] for c in board["columns"] if c["name"] == name)


def _hoje() -> date:
    return datetime.now(UTC).date()


def _projeto(client, master, users, **extra: Any) -> dict[str, Any]:
    body = {
        "name": f"Projeto {uuid.uuid4().hex[:4]}",
        "key": f"S{uuid.uuid4().hex[:5].upper()}",
        "owner_id": users["editor"]["id"],
        **extra,
    }
    response = client.post(f"{API}/projects", json=body, headers=master)
    assert response.status_code == 201, response.text
    return response.json()


def _cartao(client, master, board, projeto=None, column="Próximos") -> dict[str, Any]:
    body = {"board_id": board["id"], "column_id": _col(board, column), "title": "Saúde"}
    if projeto:
        body["project_id"] = projeto["id"]
    response = client.post(f"{API}/cards", json=body, headers=master)
    assert response.status_code == 201, response.text
    return response.json()


def _historico(client, master, db: Database, board, por_semana: int | list[int]) -> None:
    """Entregas nas ultimas 12 semanas inteiras, fora do projeto: ``por_semana`` em cada
    uma, ou a lista da semana mais recente para a mais antiga. Sempre na quarta-feira ao
    meio-dia, para o teste nao depender do dia em que roda (a amostra e por semana de
    calendario, KAWA-D10)."""
    semanas = por_semana if isinstance(por_semana, list) else [por_semana] * 12
    hoje = datetime.now(ZoneInfo("America/Sao_Paulo"))
    segunda = (hoje - timedelta(days=hoje.weekday())).date()
    quarta = datetime(segunda.year, segunda.month, segunda.day, 15, tzinfo=UTC) - timedelta(days=5)
    for semana, quantas in enumerate(semanas):
        for n in range(quantas):
            card = _cartao(client, master, board)
            moved = client.post(
                f"{API}/cards/{card['id']}/move",
                json={"to_column_id": _col(board, "Concluído")},
                headers=master,
            )
            assert moved.status_code == 200, moved.text
            quando = quarta - timedelta(weeks=semana, hours=n)
            db.ex(
                "UPDATE cards SET delivered_at = ? WHERE id = ?",
                quando.strftime("%Y-%m-%dT%H:%M:%SZ"),
                card["id"],
            )


def _abertos(client, master, board, projeto, n: int) -> list[dict[str, Any]]:
    return [_cartao(client, master, board, projeto) for _ in range(n)]


def _saude(client, headers, projeto) -> dict[str, Any]:
    response = client.get(f"{API}/projects/{projeto['id']}/forecast-health", headers=headers)
    assert response.status_code == 200, response.text
    return response.json()


def _atualizar(client, headers, projeto) -> dict[str, Any]:
    response = client.post(
        f"{API}/projects/{projeto['id']}/forecast-health/refresh", headers=headers
    )
    assert response.status_code == 200, response.text
    return response.json()


def _alvo(dias: int) -> str:
    return (_hoje() + timedelta(days=dias)).isoformat()


def _avisos(db: Database, projeto) -> list[dict[str, Any]]:
    return db.q(
        "SELECT * FROM notifications WHERE kind = ? AND link = ? ORDER BY created_at",
        KIND,
        f"/projects/{projeto['id']}?saude=1",
    )


def rodada(app, now: str | None = None) -> dict[str, int]:
    from backend.app.db import Database as AppDatabase
    from backend.app.forecast_health import health_round

    async def run() -> dict[str, int]:
        database = AppDatabase(app.state.database.url)
        try:
            return await health_round(database.sessions, now=now)
        finally:
            await database.dispose()

    return asyncio.run(run())


# ------------------------------------------------------------------ the engine


def test_bands_and_the_chance_by_the_target_date() -> None:
    from backend.app.flow import forecast
    from backend.app.forecast_health import band_for

    assert [band_for(c) for c in (None, 100, 85, 84.9, 50, 49.9, 0)] == [
        "no_data",
        "green",
        "green",
        "yellow",
        "yellow",
        "red",
        "red",
    ]
    certo = forecast.monte_carlo_when(
        [5] * 12, 10, start_date="2027-01-04", target_date="2027-01-18"
    )
    assert certo["target"] == {"date": "2027-01-18", "days": 14, "chance": 100.0}
    cedo = forecast.monte_carlo_when(
        [5] * 12, 10, start_date="2027-01-04", target_date="2027-01-17"
    )
    assert cedo["target"]["chance"] == 0.0
    # without a target date the answer is the one of always
    assert "target" not in forecast.monte_carlo_when([5] * 12, 10)


def test_the_flag_is_business_and_off_in_products(client, master) -> None:
    from backend.app.config import FLAG_BY_KEY

    flag = FLAG_BY_KEY["forecast_health"]
    assert flag["min_plan"] == "business"
    assert flag["addon"] == "metrics_forecast"
    assert flag["off_in_products"] is True
    me = client.get(f"{API}/auth/me", headers=master).json()
    assert me["flags"]["forecast_health"] is True


# ------------------------------------------------------------------ SP1, SP4, SP7


def test_a_target_date_computes_at_once_and_the_badge_shows(
    client, master, users, quadro, db: Database, limpar
) -> None:
    _historico(client, master, db, quadro, por_semana=2)
    projeto = _projeto(client, master, users)
    _abertos(client, master, quadro, projeto, 6)
    # no target date: no badge
    sem_alvo = client.get(f"{API}/projects/{projeto['id']}", headers=master).json()
    assert sem_alvo["forecast_health"] is None

    alvo = _alvo(60)
    changed = client.patch(
        f"{API}/projects/{projeto['id']}", json={"target_date": alvo}, headers=master
    )
    assert changed.status_code == 200, changed.text

    detalhe = client.get(f"{API}/projects/{projeto['id']}", headers=master).json()
    selo = detalhe["forecast_health"]
    assert selo["enabled"] is True and selo["band"] == "green"
    assert selo["chance"] == 100.0 and selo["open_count"] == 6
    assert selo["target_date"] == alvo and selo["start_date"]
    assert selo["p85_date"] <= alvo

    lista = client.get(f"{API}/projects", headers=master).json()["items"]
    assert next(p for p in lista if p["id"] == projeto["id"])["forecast_health"] == selo

    noite = _saude(client, master, projeto)
    assert noite["samples"] == [2] * 12
    assert noite["forecast"]["backlog_size"] == 6
    assert noite["forecast"]["target"]["chance"] == 100.0
    assert noite["forecast"]["dates"]["p85"] == selo["p85_date"]
    # the same run, redrawn: same seed, same numbers
    assert _saude(client, master, projeto)["forecast"] == noite["forecast"]


def test_only_open_cards_of_operational_boards_count(
    client, master, users, quadro, db: Database, limpar
) -> None:
    _historico(client, master, db, quadro, por_semana=1)
    projeto = _projeto(client, master, users, target_date=_alvo(90))
    abertos = _abertos(client, master, quadro, projeto, 5)
    entregue = abertos.pop()
    client.post(
        f"{API}/cards/{entregue['id']}/move",
        json={"to_column_id": _col(quadro, "Concluído")},
        headers=master,
    )
    arquivado = abertos.pop()
    assert client.delete(f"{API}/cards/{arquivado['id']}", headers=master).status_code == 200
    assert _atualizar(client, master, projeto)["open_count"] == 3


def test_red_tells_the_owner_and_the_administrators_once_per_entry(
    client, master, users, quadro, db: Database, limpar
) -> None:
    _historico(client, master, db, quadro, por_semana=1)
    projeto = _projeto(client, master, users, target_date=_alvo(120))
    _abertos(client, master, quadro, projeto, 8)
    assert _atualizar(client, master, projeto)["band"] == "green"
    assert _avisos(db, projeto) == []

    # the target comes close: 8 cards at 1 a week do not fit in 2 weeks
    client.patch(f"{API}/projects/{projeto['id']}", json={"target_date": _alvo(14)}, headers=master)
    vermelho = _saude(client, master, projeto)
    assert vermelho["band"] == "red" and vermelho["chance"] == 0.0
    avisos = _avisos(db, projeto)
    quem = {a["user_id"] for a in avisos}
    assert users["editor"]["id"] in quem  # the owner
    assert users["administrator"]["id"] in quem and users["master"]["id"] in quem
    assert users["viewer"]["id"] not in quem
    assert all(projeto["key"] in a["title"] for a in avisos)

    # still red: no new notice
    _atualizar(client, master, projeto)
    assert len(_avisos(db, projeto)) == len(avisos)

    # green, then red again: a new entry, told again
    client.patch(
        f"{API}/projects/{projeto['id']}", json={"target_date": _alvo(150)}, headers=master
    )
    assert _saude(client, master, projeto)["band"] == "green"
    client.patch(f"{API}/projects/{projeto['id']}", json={"target_date": _alvo(14)}, headers=master)
    assert len(_avisos(db, projeto)) == 2 * len(avisos)


def test_yellow_is_only_on_the_badge(client, master, users, quadro, db: Database, limpar) -> None:
    # 0 or 2 a week, a coin each: 4 cards in 4 weeks need two good weeks of four (11/16)
    _historico(client, master, db, quadro, por_semana=[0, 2] * 6)
    projeto = _projeto(client, master, users)
    _abertos(client, master, quadro, projeto, 4)
    client.patch(f"{API}/projects/{projeto['id']}", json={"target_date": _alvo(28)}, headers=master)
    selo = _saude(client, master, projeto)
    assert selo["samples"] == [2, 0] * 6
    assert selo["band"] == "yellow" and 60 < selo["chance"] < 80
    assert _avisos(db, projeto) == []


def test_empty_weeks_at_the_start_of_the_window_are_samples(
    client, master, users, quadro, db: Database, limpar
) -> None:
    # the first delivery is 15 weeks back: the two empty weeks that open the 12-week window
    # come after it, so they count, as in the board's forecast (KAWA-D8)
    _historico(client, master, db, quadro, por_semana=[1] * 10 + [0] * 4 + [1])
    projeto = _projeto(client, master, users, target_date=_alvo(60))
    _abertos(client, master, quadro, projeto, 2)
    assert _atualizar(client, master, projeto)["samples"] == [0, 0] + [1] * 10


def test_board_forecast_needs_a_finished_week(client, master, quadro, db: Database) -> None:
    # KAWA-D10: the current week is not a sample yet. The screens read the code
    # ``forecast_failed`` to say it in the person's language (KAWA-103)
    def previsao():
        return client.get(f"{API}/boards/{quadro['id']}/metrics/forecast", headers=master)

    sem_entrega = previsao()
    assert sem_entrega.status_code == 400 and sem_entrega.json()["codigo"] == "forecast_failed"

    card = _cartao(client, master, quadro)
    moved = client.post(
        f"{API}/cards/{card['id']}/move",
        json={"to_column_id": _col(quadro, "Concluído")},
        headers=master,
    )
    assert moved.status_code == 200, moved.text
    na_semana = previsao()
    assert na_semana.status_code == 400 and na_semana.json()["codigo"] == "forecast_failed"

    _historico(client, master, db, quadro, por_semana=[1])
    com_semana_fechada = previsao()
    assert com_semana_fechada.status_code == 200, com_semana_fechada.text
    assert com_semana_fechada.json()["samples"]["values"] == [1]


def test_no_throughput_is_no_data_and_never_red(
    client, master, users, quadro, db: Database, limpar
) -> None:
    projeto = _projeto(client, master, users, target_date=_alvo(7))
    _abertos(client, master, quadro, projeto, 3)
    selo = _atualizar(client, master, projeto)
    assert selo["band"] == "no_data" and selo["chance"] is None and selo["forecast"] is None
    assert _avisos(db, projeto) == []


def test_nothing_open_is_green(client, master, users, quadro, db: Database, limpar) -> None:
    projeto = _projeto(client, master, users, target_date=_alvo(7))
    selo = _saude(client, master, projeto)
    assert selo["band"] == "green" and selo["chance"] == 100.0 and selo["open_count"] == 0


# ------------------------------------------------------------------ SP5


def test_the_owner_or_an_administrator_switches_it(
    client, auth, master, users, quadro, db: Database, limpar
) -> None:
    _historico(client, master, db, quadro, por_semana=1)
    projeto = _projeto(client, master, users, target_date=_alvo(30))
    _abertos(client, master, quadro, projeto, 2)
    url = f"{API}/projects/{projeto['id']}/forecast-health"

    assert _saude(client, auth("viewer"), projeto)["can_switch"] is False
    assert _saude(client, auth("editor"), projeto)["can_switch"] is True  # the owner
    recusa = client.patch(url, json={"enabled": False}, headers=auth("viewer"))
    assert recusa.status_code == 403
    refresh = client.post(f"{url}/refresh", headers=auth("viewer"))
    assert refresh.status_code == 403

    off = client.patch(url, json={"enabled": False}, headers=auth("editor"))
    assert off.status_code == 200, off.text
    assert off.json()["enabled"] is False and off.json()["band"] is None
    selo = client.get(f"{API}/projects/{projeto['id']}", headers=master).json()["forecast_health"]
    assert selo["enabled"] is False and selo["band"] is None
    assert client.post(f"{url}/refresh", headers=master).status_code == 409

    on = client.patch(url, json={"enabled": True}, headers=auth("administrator"))
    assert on.status_code == 200 and on.json()["band"] == "green"


def test_without_the_flag_nothing_shows(
    client, master, users, quadro, db: Database, limpar
) -> None:
    projeto = _projeto(client, master, users, target_date=_alvo(30))
    db.ex("UPDATE feature_flags SET is_enabled = ? WHERE key = 'forecast_health'", False)
    try:
        detalhe = client.get(f"{API}/projects/{projeto['id']}", headers=master).json()
        assert detalhe["forecast_health"] is None
        bloqueado = client.get(f"{API}/projects/{projeto['id']}/forecast-health", headers=master)
        assert bloqueado.status_code == 403
        assert rodada(client.app)["computed"] == 0
    finally:
        db.ex("UPDATE feature_flags SET is_enabled = ? WHERE key = 'forecast_health'", True)


# ------------------------------------------------------------------ SP2, SP9


def test_the_night_round_once_a_day_from_its_hour(
    app, client, master, users, quadro, db: Database, limpar, monkeypatch
) -> None:
    from backend.app.config import settings

    _historico(client, master, db, quadro, por_semana=1)
    ativo = _projeto(client, master, users)
    espera = _projeto(client, master, users, status="on_hold")
    for projeto in (ativo, espera):
        _abertos(client, master, quadro, projeto, 2)
    # the target dates by SQL, so nothing is computed before the round
    for projeto in (ativo, espera):
        db.ex("UPDATE projects SET target_date = ? WHERE id = ?", _alvo(60), projeto["id"])

    monkeypatch.setattr(settings, "forecast_health_hour", 24)  # never: before the hour
    rodada(app)
    assert db.q1("SELECT * FROM project_forecast_health WHERE project_id = ?", ativo["id"]) is None

    monkeypatch.setattr(settings, "forecast_health_hour", 0)
    rodada(app)
    linha = db.q1("SELECT * FROM project_forecast_health WHERE project_id = ?", ativo["id"])
    assert linha is not None and linha["band"] == "green"
    # on hold stays out (SP9)
    assert db.q1("SELECT * FROM project_forecast_health WHERE project_id = ?", espera["id"]) is None

    # once a day: the same day computes nothing for it again
    db.ex("UPDATE project_forecast_health SET open_count = 99 WHERE project_id = ?", ativo["id"])
    rodada(app)
    assert (
        db.scalar(
            "SELECT open_count FROM project_forecast_health WHERE project_id = ?", ativo["id"]
        )
        == 99
    )
    # the next day it runs again
    amanha = (datetime.now(UTC) + timedelta(days=1)).strftime("%Y-%m-%dT%H:%M:%SZ")
    rodada(app, now=amanha)
    assert (
        db.scalar(
            "SELECT open_count FROM project_forecast_health WHERE project_id = ?", ativo["id"]
        )
        == 2
    )


def test_a_switched_off_project_stays_out_of_the_round(
    app, client, auth, master, users, quadro, db: Database, limpar, monkeypatch
) -> None:
    from backend.app.config import settings

    projeto = _projeto(client, master, users)
    client.patch(
        f"{API}/projects/{projeto['id']}/forecast-health",
        json={"enabled": False},
        headers=master,
    )
    db.ex("UPDATE projects SET target_date = ? WHERE id = ?", _alvo(10), projeto["id"])
    monkeypatch.setattr(settings, "forecast_health_hour", 0)
    rodada(app)
    linha = db.q1("SELECT * FROM project_forecast_health WHERE project_id = ?", projeto["id"])
    assert linha is not None and linha["band"] is None
