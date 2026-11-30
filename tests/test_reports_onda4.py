"""The Reports area, wave 4 (NGK-122, 30/11/2026): the seven extras of the plan (§3.3).

Each test builds its own ``simple_delivery`` board (Backlog → In Progress, the commitment
point → Review → Done, SLE 14 days), creates the cards through the API and then writes their
history (movements and timestamps) in October 2026, so every number of the report can be
checked by hand. The workspace of the test database is on UTC.
"""

from __future__ import annotations

import uuid
from collections.abc import Iterator
from datetime import UTC, datetime, timedelta
from typing import Any

import pytest

from sqlhelper import Database

API = "/api/v1"
OCTOBER = {"period": "month", "date": "2026-10-15"}


@pytest.fixture()
def master(auth) -> dict[str, str]:
    return auth("master")


@pytest.fixture()
def quadro(client, master) -> Iterator[dict[str, Any]]:
    body = {
        "name": f"Onda 4 {uuid.uuid4().hex[:8]}",
        "kind": "operational",
        "template": "simple_delivery",
    }
    response = client.post(f"{API}/boards", json=body, headers=master)
    assert response.status_code == 201, response.text
    board = response.json()
    yield board
    client.delete(f"{API}/boards/{board['id']}?hard=true", headers=master)


def coluna(board: dict[str, Any], nome: str) -> dict[str, Any]:
    return next(c for c in board["columns"] if c["name"] == nome)


def cartao(client, headers, board, titulo: str = "Cartao", **extra: Any) -> dict[str, Any]:
    body = {
        "board_id": board["id"],
        "column_id": coluna(board, "Backlog")["id"],
        "title": titulo,
        **extra,
    }
    response = client.post(f"{API}/cards", json=body, headers=headers)
    assert response.status_code == 201, response.text
    return response.json()


def _instante(texto: str) -> datetime:
    return datetime.fromisoformat(texto.replace("Z", "+00:00"))


def historia(
    db: Database, board: dict[str, Any], card: dict[str, Any], passos: list[tuple[str, str]]
) -> None:
    """Rewrite the card's history: ``passos`` = ``[(column name, ISO instant), ...]``.

    The first step is the creation; the card is committed when it first reaches
    ``In Progress`` (or a column after it) and delivered when it reaches ``Done``.
    """
    db.ex("DELETE FROM card_movements WHERE card_id = ?", card["id"])
    commitment = coluna(board, "In Progress")["position"]
    committed: str | None = None
    previous: dict[str, Any] | None = None
    previous_at: str | None = None
    for nome, quando in passos:
        column = coluna(board, nome)
        if committed is None and column["position"] >= commitment:
            committed = quando
        seconds = (
            int((_instante(quando) - _instante(previous_at)).total_seconds())
            if previous_at
            else None
        )
        db.ex(
            "INSERT INTO card_movements (id, card_id, board_id, from_column_id, to_column_id, "
            "from_segment, to_segment, moved_at, moved_by, seconds_in_from_column, note, "
            "is_backward, source, wip_override) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            str(uuid.uuid4()),
            card["id"],
            board["id"],
            previous["id"] if previous else None,
            column["id"],
            previous["segment"] if previous else None,
            column["segment"],
            quando,
            None,
            seconds,
            None,
            bool(previous and column["position"] < previous["position"]),
            "seed",
            False,
        )
        previous, previous_at = column, quando
    assert previous is not None
    delivered = passos[-1][1] if passos[-1][0] == "Done" else None
    db.ex(
        "UPDATE cards SET column_id = ?, created_at = ?, opened_at = ?, committed_at = ?, "
        "delivered_at = ? WHERE id = ?",
        previous["id"],
        passos[0][1],
        passos[0][1],
        committed,
        delivered,
        card["id"],
    )


def relatorio(client, headers, template: str, **params: Any) -> dict[str, Any]:
    response = client.get(f"{API}/reports/{template}", params=params, headers=headers)
    assert response.status_code == 200, response.text
    return response.json()


def secao(doc: dict[str, Any], key: str) -> dict[str, Any]:
    return next(s for s in doc["sections"] if s["id"] == key)


def indicadores(doc: dict[str, Any], key: str) -> dict[str, dict[str, Any]]:
    block = next(b for b in secao(doc, key)["blocks"] if b["type"] == "kpis")
    return {item["key"]: item for item in block["items"]}


def tabela(doc: dict[str, Any], key: str, index: int = 0) -> list[dict[str, Any]]:
    blocks = [b for b in secao(doc, key)["blocks"] if b["type"] == "table"]
    return blocks[index]["rows"]


def _depois(texto: str, **delta: float) -> str:
    return (_instante(texto) + timedelta(**delta)).astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")


# ---------------------------------------------------------------------------
# REP-08 demand and capacity
# ---------------------------------------------------------------------------


def test_rep08_counts_arrivals_deliveries_and_the_stock_per_week(
    client, master, quadro, db
) -> None:
    a = cartao(client, master, quadro, "A", demand_type="failure")
    b = cartao(client, master, quadro, "B")
    c = cartao(client, master, quadro, "C", service_class="expedite", demand_type="maintenance")
    d = cartao(client, master, quadro, "D")
    e = cartao(client, master, quadro, "E")
    historia(
        db,
        quadro,
        a,
        [
            ("Backlog", "2026-09-20T10:00:00Z"),
            ("In Progress", "2026-09-25T10:00:00Z"),
            ("Done", "2026-10-06T10:00:00Z"),
        ],
    )
    historia(
        db,
        quadro,
        b,
        [("Backlog", "2026-10-02T10:00:00Z"), ("In Progress", "2026-10-03T10:00:00Z")],
    )
    historia(
        db,
        quadro,
        c,
        [
            ("Backlog", "2026-10-07T10:00:00Z"),
            ("In Progress", "2026-10-08T10:00:00Z"),
            ("Done", "2026-10-14T10:00:00Z"),
        ],
    )
    historia(db, quadro, d, [("Backlog", "2026-10-20T10:00:00Z")])
    historia(
        db,
        quadro,
        e,
        [
            ("Backlog", "2026-08-30T10:00:00Z"),
            ("In Progress", "2026-09-01T10:00:00Z"),
            ("Done", "2026-09-10T10:00:00Z"),
        ],
    )

    doc = relatorio(client, master, "demand_capacity", board_id=quadro["id"], **OCTOBER)
    assert doc["code"] == "REP-08"
    figures = indicadores(doc, "balance")
    assert (figures["arrived"]["value"], figures["arrived"]["previous"]) == (3, 1)
    assert (figures["delivered"]["value"], figures["delivered"]["previous"]) == (2, 1)
    assert (figures["net"]["value"], figures["net"]["previous"]) == (1, 0)
    assert (figures["stock"]["value"], figures["stock"]["previous"]) == (2, 1)
    assert figures["failure_demand"]["value"] == 50.0
    verdict = next(b for b in secao(doc, "balance")["blocks"] if b["type"] == "note")
    assert verdict["tone"] == "warning"
    assert "from 1 to 2" in verdict["text"]

    weeks = tabela(doc, "per_week")
    assert [w["arrived"] for w in weeks] == [1, 1, 0, 1, 0]
    assert [w["delivered"] for w in weeks] == [0, 1, 1, 0, 0]
    assert [w["stock"] for w in weeks] == [2, 2, 1, 2, 2]

    types = {r["type"]: r for r in tabela(doc, "mix", 0)}
    assert (types["Failure demand"]["arrived"], types["Failure demand"]["delivered"]) == (0, 1)
    assert types["Failure demand"]["share"] == 50.0
    assert (types["Value demand"]["arrived"], types["Value demand"]["delivered"]) == (2, 0)
    classes = {r["service_class"]: r for r in tabela(doc, "mix", 1)}
    assert (classes["Expedite"]["arrived"], classes["Expedite"]["delivered"]) == (1, 1)
    assert (classes["Standard"]["arrived"], classes["Standard"]["delivered"]) == (2, 1)
