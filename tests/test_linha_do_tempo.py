"""NGK-144 (RM-30, DT1 to DT5): correcting the real dates of a card through the API.

The proof that matters: a card whose dates were corrected yields the **same metrics** as a
card that really moved on those dates. Board A is driven through the API with the clock
frozen at each date (the card really moved then); board B is driven now, at full speed (a
load: everything in the same second), and corrected with ``PATCH /cards/{id}/timeline``.
Every metric of the two boards, read with the same ``now``, must be identical once the ids
of B are written as the ids of A.
"""

from __future__ import annotations

import asyncio
import json
import uuid
from collections.abc import Iterator
from contextlib import contextmanager
from typing import Any

import pytest
from backend.app.db import Database as AppDatabase
from backend.app.flow import metrics as fm
from sqlalchemy import text

from sqlhelper import Database

API = "/api/v1"
NOW = "2026-03-01T00:00:00Z"

#: card -> [(column, instant)]: the first item is the creation
PLAN: dict[str, list[tuple[str, str]]] = {
    "full": [
        ("Backlog", "2026-01-05T09:00:00Z"),
        ("In Progress", "2026-01-07T14:30:00Z"),
        ("Review", "2026-01-12T10:00:00Z"),
        ("Done", "2026-01-13T18:45:00Z"),
    ],
    "straight": [
        ("In Progress", "2026-01-20T08:00:00Z"),
        ("Done", "2026-01-26T17:00:00Z"),
    ],
    "in_flight": [
        ("Backlog", "2026-02-02T11:00:00Z"),
        ("In Progress", "2026-02-10T09:15:00Z"),
    ],
}


@pytest.fixture()
def master(auth) -> dict[str, str]:
    return auth("master")


def _board(client, master, template: str = "simple_delivery") -> dict[str, Any]:
    body = {"name": f"Timeline {uuid.uuid4().hex[:8]}", "kind": "operational", "template": template}
    response = client.post(f"{API}/boards", json=body, headers=master)
    assert response.status_code == 201, response.text
    return response.json()


@pytest.fixture()
def boards(client, master) -> Iterator[tuple[dict[str, Any], dict[str, Any]]]:
    a, b = _board(client, master), _board(client, master)
    yield a, b
    for board in (a, b):
        client.delete(f"{API}/boards/{board['id']}?hard=true", headers=master)


@pytest.fixture()
def envelope_board(client, master) -> Iterator[dict[str, Any]]:
    board = _board(client, master, "upstream_downstream")
    yield board
    client.delete(f"{API}/boards/{board['id']}?hard=true", headers=master)


def _col(board: dict[str, Any], name: str) -> str:
    return next(c["id"] for c in board["columns"] if c["name"] == name)


@contextmanager
def _clock(monkeypatch: pytest.MonkeyPatch, at: str) -> Iterator[None]:
    """The writers' clock frozen at ``at`` (the card really moves then)."""
    from backend.app.routers import cards, movements, projects

    with monkeypatch.context() as m:
        for module in (cards, movements, projects):
            m.setattr(module, "utcnow", lambda: at)
        yield


def _create(client, master, board, column: str, **extra: Any) -> dict[str, Any]:
    body = {"board_id": board["id"], "title": "Linha do tempo", "column_id": _col(board, column)}
    body.update(extra)
    response = client.post(f"{API}/cards", json=body, headers=master)
    assert response.status_code == 201, response.text
    return response.json()


def _move(client, master, card_id: str, board, column: str) -> None:
    response = client.post(
        f"{API}/cards/{card_id}/move", json={"to_column_id": _col(board, column)}, headers=master
    )
    assert response.status_code == 200, response.text


def _patch(client, headers, card_id: str, body: dict[str, Any]):
    return client.patch(f"{API}/cards/{card_id}/timeline", json=body, headers=headers)


def _moves(db: Database, card_id: str) -> list[dict[str, Any]]:
    return db.q("SELECT * FROM card_movements WHERE card_id = ? ORDER BY moved_at, id", card_id)


def _correction(db: Database, card_id: str, plan: list[tuple[str, str]]) -> dict[str, Any]:
    moves = _moves(db, card_id)
    assert len(moves) == len(plan)
    return {
        "created_at": plan[0][1],
        "movements": [
            {"movement_id": m["id"], "moved_at": at}
            for m, (_, at) in zip(moves[1:], plan[1:], strict=True)
        ],
        "reason": "Carga do quadro antigo com as datas reais",
    }


def _context(url: str, board: dict[str, Any]) -> fm.MetricsContext:
    async def build() -> fm.MetricsContext:
        database = AppDatabase(url)
        try:
            async with database.sessions() as session:
                row = await session.execute(
                    text("SELECT * FROM boards WHERE id = :id"), {"id": board["id"]}
                )
                data = dict(row.mappings().one())
                return await session.run_sync(
                    lambda sync: fm.MetricsContext(
                        sync, data, frm="2026-01-01T00:00:00Z", to=NOW, now=NOW
                    )
                )
        finally:
            await database.dispose()

    return asyncio.run(build())


METRICS = (
    ("summary", lambda c: fm.summary(c)),
    ("cfd", lambda c: fm.cfd(c, "day")),
    ("aging", lambda c: fm.aging(c)),
    ("throughput", lambda c: fm.throughput(c, "week")),
    ("distribution", lambda c: fm.distribution(c)),
    ("distribution_system", lambda c: fm.distribution(c, metric="system")),
    ("flow_efficiency", lambda c: fm.flow_efficiency(c)),
    ("scatter", lambda c: fm.scatter(c)),
    ("littles_law", lambda c: fm.littles_law(c)),
    ("demand", lambda c: fm.demand(c)),
    ("blockers", lambda c: fm.blockers(c)),
)


def _build_pair(client, master, monkeypatch, db, boards) -> tuple[dict[str, str], dict[str, str]]:
    """Board A really moved on the dates; board B is a load corrected afterwards."""
    a, b = boards
    real: dict[str, str] = {}
    for name, plan in PLAN.items():
        with _clock(monkeypatch, plan[0][1]):
            card = _create(client, master, a, plan[0][0])
        for column, at in plan[1:]:
            with _clock(monkeypatch, at):
                _move(client, master, card["id"], a, column)
        real[name] = card["id"]
    loaded: dict[str, str] = {}
    for name, plan in PLAN.items():
        card = _create(client, master, b, plan[0][0])
        for column, _ in plan[1:]:
            _move(client, master, card["id"], b, column)
        response = _patch(client, master, card["id"], _correction(db, card["id"], plan))
        assert response.status_code == 200, response.text
        loaded[name] = card["id"]
    return real, loaded


def _as_a(value: Any, mapping: dict[str, str]) -> Any:
    text = json.dumps(value, sort_keys=True, default=str)
    for old, new in mapping.items():
        text = text.replace(old, new)
    return json.loads(text)


def test_corrected_card_yields_the_metrics_of_a_card_that_moved_on_those_dates(
    client, master, monkeypatch, db: Database, boards, database_url: str
) -> None:
    a, b = boards
    real, loaded = _build_pair(client, master, monkeypatch, db, boards)

    mapping = {b["id"]: a["id"], b["name"]: a["name"], b["slug"]: a["slug"]}
    for column in b["columns"]:
        mapping[column["id"]] = _col(a, column["name"])
    for name in PLAN:
        mapping[loaded[name]] = real[name]
        key_b = db.scalar("SELECT key FROM cards WHERE id = ?", loaded[name])
        key_a = db.scalar("SELECT key FROM cards WHERE id = ?", real[name])
        mapping[key_b] = key_a

    # the rows themselves: card dates, movement dates and time in each column
    for name in PLAN:
        ra = db.q1("SELECT * FROM cards WHERE id = ?", real[name])
        rb = db.q1("SELECT * FROM cards WHERE id = ?", loaded[name])
        for field in ("created_at", "opened_at", "committed_at", "delivered_at"):
            assert rb[field] == ra[field], (name, field)
        pairs = zip(_moves(db, real[name]), _moves(db, loaded[name]), strict=True)
        for ma, mb in pairs:
            assert mb["moved_at"] == ma["moved_at"], name
            assert mb["seconds_in_from_column"] == ma["seconds_in_from_column"], name

    # every metric of the board, read with the same now
    ca, cb = _context(database_url, a), _context(database_url, b)
    for label, metric in METRICS:
        assert _as_a(metric(cb), mapping) == _as_a(metric(ca), mapping), label

    # the history lines the moves wrote carry the real instants too
    def events(card_id: str) -> list[tuple[Any, ...]]:
        rows = db.q(
            "SELECT event_type, field, old_value, new_value, created_at FROM card_events "
            "WHERE card_id = ? AND NOT (event_type = 'updated' AND field = 'timeline')",
            card_id,
        )
        return sorted(
            (r["event_type"], r["field"], r["old_value"], r["new_value"], r["created_at"])
            for r in rows
        )

    for name in PLAN:
        assert events(loaded[name]) == events(real[name]), name

    # and the drawer's figures (flow totals, intervals) are the same for a delivered card
    da = client.get(f"{API}/cards/{real['full']}", headers=master).json()
    dbb = client.get(f"{API}/cards/{loaded['full']}", headers=master).json()
    assert _as_a(dbb["flow"], mapping) == da["flow"]
    keys = ("column_id", "entered_at", "left_at", "seconds")

    def spans(detail: dict[str, Any]) -> list[dict[str, Any]]:
        # the open interval is measured against the real now of each read: left out
        return [{k: i[k] for k in keys} for i in detail["intervals"] if not i["is_open"]]

    assert _as_a(spans(dbb), mapping) == spans(da)


def test_each_correction_is_a_history_line_and_an_audit_fact(
    client, master, db: Database, boards, users
) -> None:
    _, b = boards
    plan = PLAN["full"]
    card = _create(client, master, b, plan[0][0])
    for column, _ in plan[1:]:
        _move(client, master, card["id"], b, column)
    before = db.q1("SELECT * FROM cards WHERE id = ?", card["id"])
    response = _patch(client, master, card["id"], _correction(db, card["id"], plan))
    assert response.status_code == 200, response.text
    out = response.json()

    whats = [c["what"] for c in out["changes"]]
    assert whats.count("movement") == 3
    assert {"created_at", "opened_at", "committed_at", "delivered_at"} <= set(whats)
    created = next(c for c in out["changes"] if c["what"] == "created_at")
    assert created == {"what": "created_at", "before": before["created_at"], "after": plan[0][1]}
    review = next(c for c in out["changes"] if c.get("to") == "Review")
    assert review["from"] == "In Progress" and review["after"] == plan[2][1]
    assert out["card"]["delivered_at"] == plan[-1][1]
    assert out["movements"][-1]["seconds_in_from_column"] == 117900  # 12/01 10:00 -> 13/01 18:45

    line = db.q1("SELECT * FROM card_events WHERE card_id = ? AND field = 'timeline'", card["id"])
    assert line["event_type"] == "updated"
    assert line["actor_id"] == users["master"]["id"]
    content = json.loads(line["new_value"])
    assert content["reason"] == "Carga do quadro antigo com as datas reais"
    assert content["changes"] == out["changes"]

    history = client.get(f"{API}/cards/{card['id']}/history", headers=master).json()
    labels = [e["label"] for e in history["timeline"] if e.get("field") == "timeline"]
    assert labels and labels[0].startswith("Dates corrected (")

    fact = db.q1("SELECT * FROM audit_entries WHERE kind = 'timeline' AND ref_id = ?", card["id"])
    assert fact is not None
    data = fact["content"] if isinstance(fact["content"], dict) else json.loads(fact["content"])
    assert data["reason"] == content["reason"]
    assert data["changes"] == out["changes"]
    assert data["card"]["key"] == card["key"]
    # the moves already in the ledger were not rewritten
    move_facts = [
        f
        for f in db.q("SELECT occurred_at, card_ids FROM audit_entries WHERE kind = 'move'")
        if card["id"] in json.dumps(f["card_ids"], default=str)
    ]
    assert move_facts and all(f["occurred_at"] > "2026-06-01" for f in move_facts)


def test_only_master_and_administrator_correct_dates(client, auth, master, db, boards) -> None:
    _, b = boards
    card = _create(client, master, b, "Backlog")
    body = {"created_at": "2026-01-02T10:00:00Z", "reason": "carga"}
    for role in ("editor", "viewer"):
        response = _patch(client, auth(role), card["id"], body)
        assert response.status_code == 403, role
    assert _patch(client, auth("administrator"), card["id"], body).status_code == 200


def test_the_reason_is_mandatory(client, master, boards) -> None:
    _, b = boards
    card = _create(client, master, b, "Backlog")
    for body in (
        {"created_at": "2026-01-02T10:00:00Z"},
        {"created_at": "2026-01-02T10:00:00Z", "reason": "   "},
    ):
        assert _patch(client, master, card["id"], body).status_code == 422


def test_dates_out_of_order_or_in_the_future_are_refused(client, master, db, boards) -> None:
    _, b = boards
    card = _create(client, master, b, "Backlog")
    _move(client, master, card["id"], b, "In Progress")
    _move(client, master, card["id"], b, "Review")
    moves = _moves(db, card["id"])
    first, second = moves[1]["id"], moves[2]["id"]

    def refused(body: dict[str, Any], code: str) -> dict[str, Any]:
        response = _patch(client, master, card["id"], {"reason": "teste", **body})
        assert response.status_code == 400, response.text
        error = response.json()["error"]
        assert error["code"] == code, error
        return error

    # a movement before the previous one
    error = refused(
        {
            "created_at": "2026-01-05T00:00:00Z",
            "movements": [
                {"movement_id": first, "moved_at": "2026-01-10T00:00:00Z"},
                {"movement_id": second, "moved_at": "2026-01-08T00:00:00Z"},
            ],
        },
        "timeline_out_of_order",
    )
    assert error["details"]["this"]["to"] == "Review"
    # the creation after the first movement
    refused(
        {
            "created_at": "2026-01-11T00:00:00Z",
            "movements": [
                {"movement_id": first, "moved_at": "2026-01-10T00:00:00Z"},
                {"movement_id": second, "moved_at": "2026-01-12T00:00:00Z"},
            ],
        },
        "timeline_out_of_order",
    )
    # the same instant is refused too (strictly after, Paulo 18/12/2026)
    refused(
        {
            "created_at": "2026-01-05T00:00:00Z",
            "movements": [
                {"movement_id": first, "moved_at": "2026-01-10T00:00:00Z"},
                {"movement_id": second, "moved_at": "2026-01-10T00:00:00Z"},
            ],
        },
        "timeline_out_of_order",
    )
    # only the creation sent, moved after the moves that keep their date (now)
    refused({"created_at": "2099-01-01T00:00:00Z"}, "timeline_in_future")
    # nothing changed: the card keeps its dates
    after = db.q1("SELECT created_at FROM cards WHERE id = ?", card["id"])
    assert after["created_at"] == card["created_at"]


def test_movement_checks(client, master, db, boards) -> None:
    _, b = boards
    card = _create(client, master, b, "Backlog")
    other = _create(client, master, b, "Backlog")
    _move(client, master, card["id"], b, "In Progress")
    _move(client, master, other["id"], b, "In Progress")
    mine, theirs = _moves(db, card["id"]), _moves(db, other["id"])

    def code(body: dict[str, Any]) -> str:
        response = _patch(client, master, card["id"], {"reason": "teste", **body})
        assert response.status_code == 400, response.text
        return response.json()["error"]["code"]

    at = "2026-01-10T00:00:00Z"
    assert code({"movements": [{"movement_id": theirs[1]["id"], "moved_at": at}]}) == (
        "movement_not_on_card"
    )
    assert code({"movements": [{"movement_id": mine[0]["id"], "moved_at": at}]}) == (
        "creation_movement_follows_created_at"
    )
    repeated = [{"movement_id": mine[1]["id"], "moved_at": at}] * 2
    assert code({"movements": repeated}) == "movement_repeated"
    assert code({}) == "nothing_to_correct"
    assert code({"created_at": "ontem"}) == "invalid_instant"
    assert code({"created_at": card["created_at"]}) == "nothing_to_correct"
    missing = _patch(client, master, "NAO-EXISTE", {"reason": "x", "created_at": at})
    assert missing.status_code == 404


def test_only_the_creation_recalculates_the_first_interval(client, master, db, boards) -> None:
    _, b = boards
    card = _create(client, master, b, "Backlog")
    _move(client, master, card["id"], b, "In Progress")
    moved = _moves(db, card["id"])[1]
    response = _patch(
        client, master, card["id"], {"created_at": "2026-01-01T00:00:00Z", "reason": "carga"}
    )
    assert response.status_code == 200, response.text
    first, second = _moves(db, card["id"])
    assert first["moved_at"] == "2026-01-01T00:00:00Z"
    assert second["moved_at"] == moved["moved_at"]
    expected = db.scalar("SELECT committed_at FROM cards WHERE id = ?", card["id"])
    assert expected == moved["moved_at"]
    from backend.app.db import seconds_between

    assert second["seconds_in_from_column"] == round(
        seconds_between("2026-01-01T00:00:00Z", moved["moved_at"])
    )
    row = db.q1("SELECT * FROM cards WHERE id = ?", card["id"])
    assert row["opened_at"] == "2026-01-01T00:00:00Z"


def test_dates_without_offset_are_read_in_the_product_time_zone(client, master, db, boards) -> None:
    _, b = boards
    card = _create(client, master, b, "Backlog")
    _move(client, master, card["id"], b, "In Progress")
    moved = _moves(db, card["id"])[1]
    previous = db.scalar("SELECT timezone FROM workspace")
    own = db.q("SELECT product_id, timezone FROM product_settings")
    db.ex("UPDATE workspace SET timezone = 'America/Sao_Paulo'")
    db.ex("UPDATE product_settings SET timezone = NULL")
    try:
        response = _patch(
            client,
            master,
            card["id"],
            {
                "created_at": "2026-01-02",
                "movements": [{"movement_id": moved["id"], "moved_at": "2026-01-02T10:00"}],
                "reason": "carga",
            },
        )
        assert response.status_code == 200, response.text
    finally:
        db.ex("UPDATE workspace SET timezone = ?", previous)
        for row in own:
            db.ex(
                "UPDATE product_settings SET timezone = ? WHERE product_id = ?",
                row["timezone"],
                row["product_id"],
            )
    first, second = _moves(db, card["id"])
    assert first["moved_at"] == "2026-01-02T03:00:00Z"  # midnight in Brasília
    assert second["moved_at"] == "2026-01-02T13:00:00Z"
    # with an offset, the offset wins
    response = _patch(
        client,
        master,
        card["id"],
        {
            "movements": [{"movement_id": moved["id"], "moved_at": "2026-01-03T10:00:00-03:00"}],
            "reason": "carga",
        },
    )
    assert response.status_code == 200, response.text
    assert _moves(db, card["id"])[1]["moved_at"] == "2026-01-03T13:00:00Z"


def test_the_envelope_opening_follows_its_movement(
    client, master, monkeypatch, db, envelope_board
) -> None:
    board = envelope_board
    card = _create(client, master, board, "Envelope", envelope_state="sealed")
    opened = client.post(f"{API}/cards/{card['id']}/open-envelope", headers=master)
    assert opened.status_code == 200, opened.text
    moves = _moves(db, card["id"])
    assert len(moves) == 2
    response = _patch(
        client,
        master,
        card["id"],
        {
            "created_at": "2026-01-01T08:00:00Z",
            "movements": [{"movement_id": moves[1]["id"], "moved_at": "2026-01-04T09:30:00Z"}],
            "reason": "envelope aberto no dia 4",
        },
    )
    assert response.status_code == 200, response.text
    row = db.q1("SELECT * FROM cards WHERE id = ?", card["id"])
    assert row["created_at"] == "2026-01-01T08:00:00Z"
    assert row["opened_at"] == "2026-01-04T09:30:00Z"
    event = db.q1(
        "SELECT created_at FROM card_events WHERE card_id = ? AND event_type = 'opened_envelope'",
        card["id"],
    )
    assert event["created_at"] == "2026-01-04T09:30:00Z"
    assert _moves(db, card["id"])[1]["seconds_in_from_column"] == 3 * 86400 + 5400
