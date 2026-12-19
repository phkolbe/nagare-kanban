"""NGK-201 (EC6, EC10, EC11): the impact report, the numbers of a case study.

One board is built with the writers' clock frozen at each date, so every number can be
worked out by hand:

* four deliveries that really moved (seconds that are not zero), in January;
* four cards loaded in one minute (``10:00:07``, 12 movements, a bulk minute): left out;
* four cards whose real days were written by hand (``12:00:00``, 12 movements, a round
  bulk minute): kept;
* one loaded card corrected through ``PATCH /cards/{id}/timeline``: kept;
* two cards in flight (one committed in the bulk minute: counted in the WIP, not aged).
"""

from __future__ import annotations

import uuid
from collections.abc import Iterator
from contextlib import contextmanager
from typing import Any

import pytest

from sqlhelper import Database

API = "/api/v1"

#: name -> [(column, instant)], the first item is the creation; demand type
REAL: dict[str, list[tuple[str, str]]] = {
    "r1": [
        ("Backlog", "2026-01-05T09:00:11Z"),
        ("In Progress", "2026-01-06T09:00:11Z"),
        ("Review", "2026-01-07T09:00:11Z"),
        ("Done", "2026-01-08T09:00:11Z"),
    ],
    "r2": [
        ("Backlog", "2026-01-05T10:00:13Z"),
        ("In Progress", "2026-01-07T10:00:13Z"),
        ("Done", "2026-01-11T10:00:13Z"),
    ],
    "r3": [
        ("Backlog", "2026-01-12T08:00:17Z"),
        ("In Progress", "2026-01-13T08:00:17Z"),
        ("Review", "2026-01-15T08:00:17Z"),
        ("Done", "2026-01-20T08:00:17Z"),
    ],
    "r4": [
        ("Backlog", "2026-01-19T08:00:19Z"),
        ("In Progress", "2026-01-20T08:00:19Z"),
        ("Done", "2026-02-09T08:00:19Z"),  # 20 days: past the SLE of 14
    ],
}
LOAD = "2026-01-22T10:00:07Z"  # bulk minute, seconds not zero
ROUND = "2026-01-23T12:00:00Z"  # bulk minute written by hand
NOW = "2026-02-15T00:00:00Z"


@pytest.fixture()
def master(auth) -> dict[str, str]:
    return auth("master")


@contextmanager
def _clock(monkeypatch: pytest.MonkeyPatch, at: str) -> Iterator[None]:
    from backend.app.routers import cards, movements, projects

    with monkeypatch.context() as m:
        for module in (cards, movements, projects):
            m.setattr(module, "utcnow", lambda: at)
        yield


def _col(board: dict[str, Any], name: str) -> str:
    return next(c["id"] for c in board["columns"] if c["name"] == name)


def _create(client, master, board, column: str, **extra: Any) -> dict[str, Any]:
    body = {
        "board_id": board["id"],
        "title": "Cartão secreto",
        "column_id": _col(board, column),
        **extra,
    }
    response = client.post(f"{API}/cards", json=body, headers=master)
    assert response.status_code == 201, response.text
    return response.json()


def _move(client, master, card_id: str, board, column: str) -> None:
    response = client.post(
        f"{API}/cards/{card_id}/move", json={"to_column_id": _col(board, column)}, headers=master
    )
    assert response.status_code == 200, response.text


def _flow(client, master, monkeypatch, board, plan, *, at: str | None = None, **extra: Any) -> str:
    """Create and move a card, each step at its instant (or all of them at ``at``)."""
    with _clock(monkeypatch, at or plan[0][1]):
        card = _create(client, master, board, plan[0][0], **extra)
    for column, moment in plan[1:]:
        with _clock(monkeypatch, at or moment):
            _move(client, master, card["id"], board, column)
    return card["id"]


@pytest.fixture()
def built(client, master, monkeypatch, db: Database) -> Iterator[dict[str, Any]]:
    body = {
        "name": f"Impacto {uuid.uuid4().hex[:8]}",
        "kind": "operational",
        "template": "simple_delivery",
    }
    response = client.post(f"{API}/boards", json=body, headers=master)
    assert response.status_code == 201, response.text
    board = response.json()
    ids: dict[str, str] = {}
    for name, plan in REAL.items():
        extra = {"demand_type": "failure"} if name == "r2" else {}
        ids[name] = _flow(client, master, monkeypatch, board, plan, **extra)
    path = [("Backlog", ""), ("In Progress", ""), ("Done", "")]
    for n in range(4):
        ids[f"load{n}"] = _flow(client, master, monkeypatch, board, path, at=LOAD)
    for n in range(4):
        ids[f"round{n}"] = _flow(client, master, monkeypatch, board, path, at=ROUND)
    # A loaded card whose dates a person confirmed afterwards.
    with _clock(monkeypatch, LOAD):
        fixed = _create(client, master, board, "Backlog")
        _move(client, master, fixed["id"], board, "In Progress")
        _move(client, master, fixed["id"], board, "Done")
    moves = db.q(
        "SELECT id FROM card_movements WHERE card_id = ? ORDER BY moved_at, id", fixed["id"]
    )
    response = client.patch(
        f"{API}/cards/{fixed['id']}/timeline",
        json={
            "created_at": "2026-01-26T09:00:00Z",
            "movements": [
                {"movement_id": moves[1]["id"], "moved_at": "2026-01-27T09:00:00Z"},
                {"movement_id": moves[2]["id"], "moved_at": "2026-01-29T09:00:00Z"},
            ],
            "reason": "Datas reais conferidas no cofre",
        },
        headers=master,
    )
    assert response.status_code == 200, response.text
    ids["fixed"] = fixed["id"]
    # In flight on 15/02: one committed on 01/02, one committed in the bulk minute.
    ids["wip"] = _flow(
        client,
        master,
        monkeypatch,
        board,
        [("Backlog", "2026-01-30T09:00:23Z"), ("In Progress", "2026-02-01T00:00:29Z")],
    )
    with _clock(monkeypatch, LOAD):
        stale = _create(client, master, board, "In Progress")
    ids["wip_load"] = stale["id"]
    yield {"board": board, "ids": ids}
    client.delete(f"{API}/boards/{board['id']}?hard=true", headers=master)


def _report(client, headers, board_id: str, **params: Any):
    query = {"board_id": board_id, "from": "2026-01-01", "to": "2026-02-14", **params}
    return client.get(f"{API}/impact-report", params=query, headers=headers)


@pytest.fixture()
def frozen_now(monkeypatch: pytest.MonkeyPatch) -> None:
    """The report reads the WIP at ``NOW`` (the end of the period is past)."""
    from datetime import datetime

    from backend.app.routers import impact

    real = datetime

    class Frozen(real):  # type: ignore[misc, valid-type]
        @classmethod
        def now(cls, tz=None):
            return real.fromisoformat(NOW.replace("Z", "+00:00")).astimezone(tz)

    monkeypatch.setattr(impact, "datetime", Frozen)


def test_counts_only_deliveries_with_trustworthy_dates(client, master, built, frozen_now) -> None:
    response = _report(client, master, built["board"]["id"])
    assert response.status_code == 200, response.text
    data = response.json()
    board = data["boards"][0]
    deliveries = board["deliveries"]
    # 4 real + 4 loaded + 4 round + 1 corrected
    assert deliveries["total"] == 13
    assert deliveries["counted"] == 9
    assert deliveries["left_out"] == 4
    assert deliveries["corrected_cards"] == 1
    assert deliveries["bulk_minutes"] == [
        {"minute": "2026-01-22T10:00", "movements": 13, "deliveries": 4}
    ]
    assert deliveries["round_minutes_kept"] == 1
    assert data["rules"]["bulk_threshold"] == 10
    # no card key, title or person name anywhere in the report
    text = response.text
    for card_id in built["ids"].values():
        assert card_id not in text
    assert "Cartão secreto" not in text and "Master" not in text


def test_lead_times_sle_and_failure_demand(client, master, built, frozen_now) -> None:
    board = _report(client, master, built["board"]["id"]).json()["boards"][0]
    # system lead time (days): r1 2, r2 4, r3 7, r4 20, round ×4 0, fixed 2
    system = board["lead_time"]["system"]
    assert system["n"] == 9
    assert system["p50_days"] == 2.0
    assert system["p85_days"] == pytest.approx(6.4, abs=0.01)  # 4 + 0.8 × (7 − 4)
    # customer lead time: r1 3, r2 6, r3 8, r4 21, round 0, fixed 3
    customer = board["lead_time"]["customer"]
    assert customer["p50_days"] == 3.0
    sle = board["sle"]
    assert (sle["days"], sle["percentile"], sle["within"], sle["of"]) == (14, 85, 8, 9)
    assert sle["pct"] == pytest.approx(88.9, abs=0.05)
    assert sle["met"] is True
    assert board["failure_demand"] == {"failure": 1, "of": 9, "pct": pytest.approx(11.1, abs=0.05)}


def test_where_the_work_waits(client, master, built, frozen_now) -> None:
    board = _report(client, master, built["board"]["id"]).json()["boards"][0]
    by_name = {row["column"]: row for row in board["time_in_column"]}
    assert "Done" not in by_name
    # In Progress: r1 1, r2 4, r3 2, r4 20, round 0, fixed 2 → 29 days / 9 deliveries
    assert by_name["In Progress"]["mean_days"] == pytest.approx(29 / 9, abs=0.01)
    assert by_name["In Progress"]["is_commitment_point"] is True
    # Review: r1 1, r3 5 → 6 days / 9
    assert by_name["Review"]["mean_days"] == pytest.approx(6 / 9, abs=0.01)
    assert by_name["Review"]["cards"] == 2
    shares = [row["share_pct"] for row in board["time_in_column"] if row["share_pct"] is not None]
    assert sum(shares) == pytest.approx(100.0, abs=0.2)


def test_throughput_before_and_after_a_change(client, master, built, frozen_now) -> None:
    board = _report(client, master, built["board"]["id"], change_date="2026-01-15").json()[
        "boards"
    ][0]
    throughput = board["throughput"]
    # before 15/01 (Brasília): r1, r2. After: r3, round ×4, fixed, r4
    assert throughput["before"]["delivered"] == 2
    assert throughput["after"]["delivered"] == 7
    assert throughput["before"]["per_week"] == pytest.approx(1.0, abs=0.01)  # 2 in 14 days
    assert throughput["change_pct"] is not None and throughput["change_pct"] > 0
    assert throughput["delivered"] == 9


def test_wip_age_leaves_the_loaded_commitment_out(client, master, built, frozen_now) -> None:
    board = _report(client, master, built["board"]["id"], to="2026-02-20").json()["boards"][0]
    wip = board["wip"]
    assert wip["count"] == 2
    assert wip["aged"] == 1
    assert wip["oldest_days"] == pytest.approx(14.0, abs=0.05)  # committed 01/02, read 15/02
    assert wip["over_sle"] == 0


def test_pools_boards_and_turns_the_filter_off(client, master, built, frozen_now, board_id) -> None:
    data = _report(client, master, f"{built['board']['id']},{built['board']['id']}").json()
    assert len(data["boards"]) == 1  # repeats dropped
    pooled = _report(client, master, built["board"]["id"], bulk_threshold=0).json()
    assert pooled["boards"][0]["deliveries"]["left_out"] == 0
    assert pooled["all"]["deliveries"]["counted"] == 13


def test_bare_dates_are_days_in_the_product_zone(
    client, master, built, frozen_now, db: Database
) -> None:
    previous = db.scalar("SELECT timezone FROM workspace")
    own = db.q("SELECT product_id, timezone FROM product_settings")
    db.ex("UPDATE workspace SET timezone = 'America/Sao_Paulo'")
    db.ex("UPDATE product_settings SET timezone = NULL")
    try:
        data = _report(client, master, built["board"]["id"], to="2026-01-31").json()
    finally:
        db.ex("UPDATE workspace SET timezone = ?", previous)
        for row in own:
            db.ex(
                "UPDATE product_settings SET timezone = ? WHERE product_id = ?",
                row["timezone"],
                row["product_id"],
            )
    assert data["period"]["from"] == "2026-01-01T03:00:00Z"
    assert data["period"]["to"] == "2026-02-01T02:59:59Z"


def test_validation(client, master, built, frozen_now) -> None:
    board = built["board"]["id"]
    assert _report(client, master, board, **{"from": "ontem"}).status_code == 400
    response = _report(client, master, board, **{"from": "2026-02-10", "to": "2026-02-01"})
    assert response.status_code == 400
    assert response.json()["error"]["code"] == "invalid_period"
    response = _report(client, master, board, change_date="2025-12-01")
    assert response.json()["error"]["code"] == "invalid_change_date"
    response = _report(client, master, "nao-existe")
    assert response.status_code == 404
    response = client.get(f"{API}/impact-report", params={"board_id": " , "}, headers=master)
    assert response.json()["error"]["code"] == "board_required"


def test_everyone_who_reads_metrics_reads_it_and_the_flag_gates(
    client, master, auth, built, frozen_now
) -> None:
    board = built["board"]["id"]
    assert _report(client, auth("viewer"), board).status_code == 200
    assert client.get(f"{API}/impact-report", params={"board_id": board}).status_code == 401
    off = client.patch(f"{API}/flags/impact_report", json={"is_enabled": False}, headers=master)
    assert off.status_code == 200, off.text
    try:
        response = _report(client, master, board)
        assert response.status_code == 403
        assert response.json()["error"]["code"] == "feature_disabled"
    finally:
        client.patch(f"{API}/flags/impact_report", json={"is_enabled": True}, headers=master)


# ---------------------------------------------------------------------------
# NGK-206 (RI1–RI8): the same report as REP-19 in the Reports area
# ---------------------------------------------------------------------------


def _rep19(client, headers, board_ids: str, **params: Any):
    query = {
        "period": "custom",
        "from": "2026-01-01",
        "to": "2026-02-14",
        "board_ids": board_ids,
        **params,
    }
    return client.get(f"{API}/reports/impact", params=query, headers=headers)


def _kpis(doc: dict[str, Any]) -> dict[str, dict[str, Any]]:
    summary = next(s for s in doc["sections"] if s["id"] == "summary")
    return {item["key"]: item for item in summary["blocks"][0]["items"]}


def _section(doc: dict[str, Any], key: str) -> dict[str, Any]:
    return next(s for s in doc["sections"] if s["id"] == key)


def test_rep19_lays_out_the_numbers_of_the_impact_report(client, master, built, frozen_now) -> None:
    board = built["board"]["id"]
    response = _rep19(client, master, board, change_date="2026-01-15")
    assert response.status_code == 200, response.text
    doc = response.json()
    assert (doc["template"], doc["code"]) == ("impact", "REP-19")
    assert doc["previous"] is None
    assert doc["params"]["board_ids"] == [board]
    assert doc["scope"]["change_date"] == "2026-01-15"
    assert doc["scope"]["bulk_threshold"] == 10
    assert [s["id"] for s in doc["sections"]] == [
        "summary",
        "change",
        "lead_time",
        "waiting",
        "wip",
        "left_out",
    ]
    figures = _kpis(doc)
    assert figures["counted"]["value"] == 9
    assert figures["sle_pct"]["value"] == pytest.approx(88.9, abs=0.05)
    assert figures["system_p85"]["value"] == pytest.approx(6.4, abs=0.01)
    after = figures["throughput_after"]
    assert after["previous"] == pytest.approx(1.0, abs=0.01)
    assert after["trend_pct"] is not None and after["trend_pct"] > 0
    assert figures["failure_pct"]["value"] == pytest.approx(11.1, abs=0.05)
    # what was left out: the bulk minute, in UTC, with its four deliveries
    rows = next(b for b in _section(doc, "left_out")["blocks"] if b["type"] == "table")["rows"]
    assert [(r["minute"], r["movements"], r["deliveries"]) for r in rows] == [
        ("2026-01-22T10:00:00Z", 13, 4)
    ]
    # the same numbers as GET /impact-report, and still no card or person
    api = _report(client, master, board, change_date="2026-01-15").json()["all"]
    assert figures["counted"]["value"] == api["deliveries"]["counted"]
    assert "Cartão secreto" not in response.text and "Master" not in response.text
    for card_id in built["ids"].values():
        assert card_id not in response.text


def test_rep19_without_a_change_date_and_with_the_filter_off(
    client, master, built, frozen_now
) -> None:
    board = built["board"]["id"]
    doc = _rep19(client, master, board, bulk_threshold="0").json()
    assert "change" not in [s["id"] for s in doc["sections"]]
    figures = _kpis(doc)
    assert "throughput" in figures and "throughput_after" not in figures
    assert figures["counted"]["value"] == 13
    assert doc["scope"]["bulk_threshold"] == 0
    response = _rep19(client, master, board, bulk_threshold="muitos")
    assert response.status_code == 400
    assert response.json()["error"]["code"] == "report_bad_bulk_threshold"
    response = _rep19(client, master, board, change_date="2025-12-01")
    assert response.json()["error"]["code"] == "invalid_change_date"
    response = client.get(
        f"{API}/reports/impact", params={"period": "month", "board_ids": ""}, headers=master
    )
    assert response.json()["error"]["code"] == "report_board_required"


def test_rep19_pools_several_boards(client, master, built, frozen_now, board_id) -> None:
    doc = _rep19(client, master, f"{built['board']['id']},{board_id}").json()
    assert len(doc["scope"]["boards"]) == 2
    assert "boards" in [s["id"] for s in doc["sections"]]
    rows = _section(doc, "boards")["blocks"][0]["rows"]
    assert len(rows) == 2
    assert " · " in doc["subtitle"]


def test_rep19_is_issued_and_exported_but_never_scheduled(
    client, master, built, frozen_now
) -> None:
    board = built["board"]["id"]
    response = client.post(
        f"{API}/reports/issued",
        json={
            "template": "impact",
            "period": "custom",
            "from": "2026-01-01",
            "to": "2026-02-14",
            "board_ids": [board],
            "change_date": "2026-01-15",
            "bulk_threshold": 0,
        },
        headers=master,
    )
    assert response.status_code == 201, response.text
    issued = response.json()["document"]
    assert _kpis(issued)["counted"]["value"] == 13
    assert issued["params"]["bulk_threshold"] == "0"
    assert issued["params"]["change_date"] == "2026-01-15"

    export = client.get(
        f"{API}/reports/impact/export",
        params={
            "format": "csv",
            "period": "custom",
            "from": "2026-01-01",
            "to": "2026-02-14",
            "board_ids": board,
        },
        headers=master,
    )
    assert export.status_code == 200, export.text

    response = client.post(
        f"{API}/reports/schedules",
        json={"template": "impact", "cadence": "monthly"},
        headers=master,
    )
    assert response.status_code == 400
    assert response.json()["error"]["code"] == "report_not_schedulable"
    catalogue = {
        t["id"]: t for t in client.get(f"{API}/reports/templates", headers=master).json()["items"]
    }
    assert catalogue["impact"]["schedulable"] is False
    assert catalogue["impact"]["scope"] == "boards"
    assert catalogue["delivery_review"]["schedulable"] is True
    assert catalogue["card_list"]["schedulable"] is False


def test_rep19_follows_the_impact_report_flag(client, master, auth, built, frozen_now) -> None:
    board = built["board"]["id"]
    assert _rep19(client, auth("viewer"), board).status_code == 200
    off = client.patch(f"{API}/flags/impact_report", json={"is_enabled": False}, headers=master)
    assert off.status_code == 200, off.text
    try:
        response = _rep19(client, master, board)
        assert response.status_code == 403
        items = client.get(f"{API}/reports/templates", headers=master).json()["items"]
        assert next(t for t in items if t["id"] == "impact")["available"] is False
    finally:
        client.patch(f"{API}/flags/impact_report", json={"is_enabled": True}, headers=master)
