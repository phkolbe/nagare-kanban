"""NGK-194 and NGK-198: the AI's automatic round (the week's summary and the flow anomaly).

The round runs by hand here (``ai_round``), in a database of its own, like the other
background rounds' tests.
"""

from __future__ import annotations

import functools
import uuid
from collections.abc import Iterator
from datetime import UTC, datetime, timedelta
from typing import Any

import pytest

from ia_apoio import API, ligar_ia, usar_roteiro
from sqlhelper import Database
from test_devops_f1 import rodar
from test_devops_f5 import DIA, caminho, cartao, iso


@pytest.fixture()
def master(auth) -> dict[str, str]:
    return auth("master")


@pytest.fixture()
def quadro(client, master) -> Iterator[dict[str, Any]]:
    """``simple``: Backlog -> In Progress (commitment) -> Review -> Done."""
    body = {"name": f"IA {uuid.uuid4().hex[:8]}", "kind": "operational", "template": "simple"}
    response = client.post(f"{API}/boards", json=body, headers=master)
    assert response.status_code == 201, response.text
    board = response.json()
    yield board
    client.delete(f"{API}/boards/{board['id']}?hard=true", headers=master)


def _round(app, now: datetime | None = None) -> dict[str, int]:
    from backend.app.ai.rounds import ai_round

    return rodar(app, functools.partial(ai_round, now=iso(now) if now else None))


def _old_cards(client, master, quadro, db, kind: str, count: int, days: int) -> list[str]:
    keys = []
    inicio = datetime.now(UTC) - timedelta(days=days)
    for j in range(count):
        card = cartao(client, master, quadro, f"velho {kind} {j}")
        r = client.patch(f"{API}/cards/{card['id']}", json={"value_area": kind}, headers=master)
        assert r.status_code == 200, r.text
        caminho(client, master, quadro, card, db, [("In Progress", inicio + j * DIA)])
        keys.append(card["key"])
    return keys


def test_a_card_type_aging_is_told_once_with_the_ai(
    app, client, master, quadro, db: Database
) -> None:
    client.patch(f"{API}/boards/{quadro['id']}", json={"sle_days": 5}, headers=master)
    keys = _old_cards(client, master, quadro, db, "risk", 3, 20)
    with ligar_ia(client, master, db):
        told = _round(app)
        assert told["anomaly"] >= 1
        notes = db.q(
            "SELECT title, data FROM ai_notes WHERE function = 'anomaly' AND board_id = ?",
            quadro["id"],
        )
        aging = [n for n in notes if '"type_aging"' in str(n["data"])]
        assert len(aging) == 1
        assert '"ai": true' in str(aging[0]["data"]).replace("True", "true")
        bells = db.q(
            "SELECT link FROM notifications WHERE kind = 'ai_flow_anomaly' AND link LIKE ?",
            f"%/metrics/{quadro['id']}%",
        )
        assert bells and all("painel=idade" in b["link"] for b in bells)
        quantos = len(bells)
        # the same episode is not told again
        _round(app)
        again = db.q(
            "SELECT id FROM notifications WHERE kind = 'ai_flow_anomaly' AND link LIKE ?",
            f"%/metrics/{quadro['id']}%",
        )
        assert len(again) == quantos
    assert keys


def test_without_the_ai_the_plain_notice_goes_out(
    app, client, master, quadro, db: Database, monkeypatch
) -> None:
    from backend.app.errors import ApiError

    client.patch(f"{API}/boards/{quadro['id']}", json={"sle_days": 5}, headers=master)
    _old_cards(client, master, quadro, db, "defect", 3, 20)
    script = usar_roteiro(monkeypatch)
    script.answers = [ApiError("ai_unavailable", "down", 503)] * 10
    with ligar_ia(client, master, db):
        _round(app)
        notes = db.q(
            "SELECT title FROM ai_notes WHERE function = 'anomaly' AND board_id = ?", quadro["id"]
        )
        assert any("defect" in n["title"] and "getting old" in n["title"] for n in notes), notes


def test_the_anomaly_is_off_by_default_and_the_round_does_nothing(
    app, client, master, quadro, db: Database
) -> None:
    client.patch(f"{API}/boards/{quadro['id']}", json={"sle_days": 5}, headers=master)
    _old_cards(client, master, quadro, db, "risk", 3, 20)
    with ligar_ia(client, master, db, functions={"anomaly": False, "weekly_summary": False}):
        assert _round(app) == {"weekly": 0, "anomaly": 0}
        assert db.scalar("SELECT COUNT(*) FROM ai_notes") == 0


def test_the_weekly_summary_runs_on_its_day_once(app, client, master, quadro, db: Database) -> None:
    # Monday 9h in UTC (the products' zone is UTC in the tests).
    monday = datetime(2026, 12, 14, 9, 0, tzinfo=UTC)
    with ligar_ia(
        client,
        master,
        db,
        functions={"weekly_summary": True, "anomaly": False},
        weekly={"weekday": 0, "hour": 8},
    ):
        told = _round(app, monday)
        boards = db.scalar("SELECT COUNT(*) FROM ai_notes WHERE function = 'weekly_summary'")
        assert told["weekly"] == boards >= 1
        assert _round(app, monday + timedelta(hours=2))["weekly"] == 0
        # Tuesday is not the day
        db.ex("DELETE FROM ai_notes")
        assert _round(app, monday + timedelta(days=1))["weekly"] == 0


def test_the_ai_anomaly_takes_the_bell_from_the_plain_alert(
    app, client, master, db: Database, quadro
) -> None:
    from backend.app.ai.rounds import anomaly_takes_over
    from backend.app.db import Database as AppDatabase
    from backend.app.tenancy import set_current_product

    async def check(sessions: Any) -> bool:
        async with sessions() as s:
            set_current_product("nagare")
            return await anomaly_takes_over(s)

    assert rodar(app, check) is False
    with ligar_ia(client, master, db):
        assert rodar(app, check) is True
    with ligar_ia(client, master, db, functions={"anomaly": False}):
        assert rodar(app, check) is False
    assert AppDatabase
