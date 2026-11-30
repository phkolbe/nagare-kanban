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


def relatorio(api, headers, template: str, /, **params: Any) -> dict[str, Any]:
    response = api.get(f"{API}/reports/{template}", params=params, headers=headers)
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


# ---------------------------------------------------------------------------
# REP-10 fixed dates
# ---------------------------------------------------------------------------


def test_rep10_fixed_dates_on_time_late_and_ahead(client, master, quadro, projects, db) -> None:
    ngr = projects["NGR"]
    fixa = {"service_class": "fixed_date"}
    f1 = cartao(
        client,
        master,
        quadro,
        "F1",
        due_date="2026-10-10",
        project_id=ngr["id"],
        **fixa,
    )
    f2 = cartao(
        client,
        master,
        quadro,
        "F2",
        due_date="2026-10-12",
        project_id=ngr["id"],
        **fixa,
    )
    f3 = cartao(client, master, quadro, "F3", due_date="2026-10-20", **fixa)
    f4 = cartao(client, master, quadro, "F4", due_date="2026-10-25", **fixa)
    f5 = cartao(client, master, quadro, "F5", due_date="2026-11-10", **fixa)
    f6 = cartao(client, master, quadro, "F6", due_date="2026-12-31", **fixa)
    f7 = cartao(client, master, quadro, "F7", **fixa)
    f8 = cartao(client, master, quadro, "F8", due_date="2026-09-10", **fixa)
    s1 = cartao(client, master, quadro, "S1")
    entregue = {
        f1["id"]: "2026-10-10T20:00:00Z",
        f2["id"]: "2026-10-14T12:00:00Z",
        f3["id"]: "2026-10-19T12:00:00Z",
        f7["id"]: "2026-10-16T12:00:00Z",
        f8["id"]: "2026-09-15T12:00:00Z",
        s1["id"]: "2026-10-16T12:00:00Z",
    }
    for card in (f1, f2, f3, f4, f5, f6, f7, f8, s1):
        quando = entregue.get(card["id"])
        passos = [("Backlog", "2026-09-01T09:00:00Z")]
        if card is not f5:
            passos.append(("In Progress", "2026-09-05T09:00:00Z"))
        if quando:
            passos.append(("Done", quando))
        historia(db, quadro, card, passos)

    # The client of a card comes from its SR Adv case (only inside a Pampufa product).
    for card, nome in ((f1, "Cliente A"), (f2, "Cliente A"), (f3, "Cliente B")):
        db.ex("UPDATE cards SET client_name = ? WHERE id = ?", nome, card["id"])

    doc = relatorio(client, master, "fixed_dates", board_id=quadro["id"], **OCTOBER)
    assert doc["code"] == "REP-10"
    figures = indicadores(doc, "overview")
    assert (figures["delivered"]["value"], figures["delivered"]["previous"]) == (3, 1)
    assert (figures["on_time"]["value"], figures["on_time"]["previous"]) == (2, 0)
    assert (figures["late"]["value"], figures["late"]["previous"]) == (1, 1)
    assert figures["on_time_pct"]["value"] == pytest.approx(66.7)
    assert (figures["overdue"]["value"], figures["due_soon"]["value"]) == (1, 1)
    aviso = next(b for b in secao(doc, "overview")["blocks"] if b["type"] == "note")
    assert aviso["text"].endswith(": 1.")

    by_client = {r["client"]: r for r in tabela(doc, "by_client")}
    assert by_client["Cliente A"] == {
        "client": "Cliente A",
        "delivered": 2,
        "on_time": 1,
        "late": 1,
        "pct": 50.0,
        "mean_late_days": 1.5,
    }
    assert (by_client["Cliente B"]["on_time"], by_client["Cliente B"]["late"]) == (1, 0)
    by_project = {r["project"]: r["delivered"] for r in tabela(doc, "by_project")}
    assert by_project == {ngr["name"]: 2, "No project": 1}

    late = tabela(doc, "late")
    assert [(r["card"]["key"], r["days_late"]) for r in late] == [(f2["key"], 1.5)]
    ahead = tabela(doc, "ahead")
    assert [(r["card"]["key"], r["days_left"], r["situation"], r["column"]) for r in ahead] == [
        (f4["key"], -6, "overdue", "In Progress"),
        (f5["key"], 10, "due soon", "Backlog"),
    ]


# ---------------------------------------------------------------------------
# REP-06 late cards
# ---------------------------------------------------------------------------


def test_rep06_lists_the_cards_above_the_85th_percentile(client, master, quadro, db) -> None:
    for dias in (2, 3, 4, 5, 6):
        card = cartao(client, master, quadro, f"Rapido {dias}")
        historia(
            db,
            quadro,
            card,
            [
                ("Backlog", "2026-10-01T00:00:00Z"),
                ("In Progress", "2026-10-01T12:00:00Z"),
                ("Done", _depois("2026-10-01T00:00:00Z", days=dias)),
            ],
        )
    lento = cartao(client, master, quadro, "Lento")
    historia(
        db,
        quadro,
        lento,
        [
            ("Backlog", "2026-10-01T00:00:00Z"),
            ("In Progress", "2026-10-03T00:00:00Z"),
            ("Review", "2026-10-13T00:00:00Z"),
            ("Done", "2026-10-21T00:00:00Z"),
        ],
    )
    db.ex(
        "INSERT INTO blockers (id, card_id, reason, category, started_at, ended_at) "
        "VALUES (?, ?, ?, ?, ?, ?)",
        str(uuid.uuid4()),
        lento["id"],
        "Esperando o cliente",
        "waiting_on_customer",
        "2026-10-05T00:00:00Z",
        "2026-10-08T00:00:00Z",
    )

    doc = relatorio(client, master, "late_cards", board_id=quadro["id"], **OCTOBER)
    assert doc["code"] == "REP-06"
    figures = indicadores(doc, "overview")
    assert (figures["delivered"]["value"], figures["delivered"]["previous"]) == (6, 0)
    # 85th percentile of 2, 3, 4, 5, 6 and 20 days: 6 + 0.25 × 14 = 9.5
    assert figures["threshold"]["value"] == 9.5
    assert (figures["late"]["value"], figures["late_share"]["value"]) == (1, 16.7)

    block = next(b for b in secao(doc, "cards")["blocks"] if b["type"] == "table")
    labels = {c["key"]: c["label"] for c in block["columns"]}
    [row] = block["rows"]
    per_column = {labels[k]: v for k, v in row.items() if k.startswith("column_")}
    assert row["card"]["key"] == lento["key"]
    assert row["lead_time"] == 20
    assert per_column == {"Backlog": 2, "In Progress": 10, "Review": 8}
    assert (row["blocked_days"], row["blockers"]) == (3, 1)
    bars = secao(doc, "where")["blocks"][0]["items"]
    assert {b["label"]: b["value"] for b in bars} == per_column


def test_rep06_with_few_deliveries_uses_the_sle(client, master, quadro, db) -> None:
    for dias in (10, 16):
        card = cartao(client, master, quadro, f"Cartao {dias}")
        historia(
            db,
            quadro,
            card,
            [
                ("Backlog", "2026-10-01T00:00:00Z"),
                ("Done", _depois("2026-10-01T00:00:00Z", days=dias)),
            ],
        )
    doc = relatorio(client, master, "late_cards", board_id=quadro["id"], **OCTOBER)
    figures = indicadores(doc, "overview")
    assert (figures["threshold"]["value"], figures["late"]["value"]) == (14, 1)
    assert figures["threshold"]["low_confidence"] is True
    explain = next(b for b in secao(doc, "overview")["blocks"] if b["type"] == "note")
    assert explain["tone"] == "warning" and "SLE" in explain["text"]

    sem_sle = client.patch(f"{API}/boards/{quadro['id']}", json={"sle_days": None}, headers=master)
    assert sem_sle.status_code == 200, sem_sle.text
    doc = relatorio(client, master, "late_cards", board_id=quadro["id"], **OCTOBER)
    figures = indicadores(doc, "overview")
    assert (figures["threshold"]["value"], figures["late"]["value"]) == (None, 0)
    assert tabela(doc, "cards") == []


# ---------------------------------------------------------------------------
# REP-15 people and focus
# ---------------------------------------------------------------------------


def _horas(
    db: Database, card: dict[str, Any], user: dict[str, Any], dia: str, minutos: int
) -> None:
    product = db.scalar("SELECT product_id FROM cards WHERE id = ?", card["id"])
    db.ex(
        "INSERT INTO time_entries (id, product_id, card_id, project_id, user_id, user_name, "
        "worked_on, minutes, description, created_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
        str(uuid.uuid4()),
        product,
        card["id"],
        None,
        user["id"],
        user["name"],
        dia,
        minutos,
        None,
        f"{dia}T12:00:00Z",
    )


def test_rep15_focus_per_person_for_admins_only(client, auth, master, users, quadro, db) -> None:
    editor, viewer, chefe = users["editor"], users["viewer"], users["master"]
    c1 = cartao(client, master, quadro, "C1", assignee_id=editor["id"])
    c2 = cartao(client, master, quadro, "C2", assignee_id=editor["id"])
    c3 = cartao(client, master, quadro, "C3", assignee_id=viewer["id"])
    historia(
        db,
        quadro,
        c1,
        [
            ("Backlog", "2026-09-28T09:00:00Z"),
            ("In Progress", "2026-10-01T09:00:00Z"),
            ("Done", "2026-10-08T12:00:00Z"),
        ],
    )
    historia(
        db,
        quadro,
        c2,
        [("Backlog", "2026-10-01T09:00:00Z"), ("In Progress", "2026-10-06T10:00:00Z")],
    )
    historia(
        db,
        quadro,
        c3,
        [("Backlog", "2026-10-01T09:00:00Z"), ("In Progress", "2026-10-04T10:00:00Z")],
    )
    # C3 was the editor's until 9 October at noon.
    db.ex(
        "INSERT INTO card_events (id, card_id, board_id, actor_id, event_type, field, old_value, "
        "new_value, created_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
        str(uuid.uuid4()),
        c3["id"],
        quadro["id"],
        chefe["id"],
        "updated",
        "assignee_id",
        editor["id"],
        viewer["id"],
        "2026-10-09T12:00:00Z",
    )
    _horas(db, c1, chefe, "2026-10-06", 120)
    _horas(db, c2, editor, "2026-10-07", 90)
    _horas(db, c3, viewer, "2026-09-30", 60)  # the week before

    week = {"period": "week", "date": "2026-10-07", "board_id": quadro["id"]}
    for role in ("editor", "viewer"):
        refused = client.get(f"{API}/reports/people_focus", params=week, headers=auth(role))
        assert refused.status_code == 403, (role, refused.text)
        assert refused.json()["error"]["code"] == "report_admin_only"
        catalogue = client.get(f"{API}/reports/templates", headers=auth(role)).json()["items"]
        mine = next(i for i in catalogue if i["id"] == "people_focus")
        assert (mine["available"], mine["admin_only"]) == (False, True)
    catalogue = client.get(f"{API}/reports/templates", headers=auth("administrator")).json()
    assert next(i for i in catalogue["items"] if i["id"] == "people_focus")["available"] is True

    doc = relatorio(client, auth("administrator"), "people_focus", **week)
    assert doc["code"] == "REP-15"
    figures = indicadores(doc, "overview")
    assert (figures["people"]["value"], figures["hours"]["value"]) == (3, 3.5)
    assert figures["hours"]["previous"] == 1
    rows = tabela(doc, "people")
    names = [r["person"] for r in rows]
    assert names == sorted(names, key=str.casefold), "alphabetical, never a ranking"
    per = {r["person"]: r for r in rows}
    assert per[editor["name"]] == {
        "person": editor["name"],
        "hours": 1.5,
        "cards": 3,
        "cards_with_hours": 1,
        # 3, 3, 3, 2, 1, 1, 1 at the end of each day: C2 counts from the Backlog (Paulo,
        # 30/11/2026: every card not delivered, before the commitment point too)
        "average": 2.0,
        "maximum": 3,
    }
    assert (per[viewer["name"]]["average"], per[viewer["name"]]["maximum"]) == (0.43, 1)
    assert per[viewer["name"]]["cards"] == 1
    assert (per[chefe["name"]]["hours"], per[chefe["name"]]["cards"]) == (2, 1)
    assert (per[chefe["name"]]["average"], per[chefe["name"]]["maximum"]) == (0, 0)

    issued = client.post(
        f"{API}/reports/issued", json={"template": "people_focus", **week}, headers=master
    )
    assert issued.status_code == 201, issued.text


# ---------------------------------------------------------------------------
# REP-07 the free card list
# ---------------------------------------------------------------------------


def test_rep07_lists_the_cards_of_the_filters(client, master, quadro, projects, db) -> None:
    ngr = projects["NGR"]
    l1 = cartao(client, master, quadro, "L1", project_id=ngr["id"], tags=["api"])
    l2 = cartao(client, master, quadro, "L2", service_class="expedite", tags=["API", "web"])
    l3 = cartao(client, master, quadro, "L3")
    l4 = cartao(client, master, quadro, "L4", tags=["web"])
    historia(
        db,
        quadro,
        l1,
        [
            ("Backlog", "2026-10-03T00:00:00Z"),
            ("In Progress", "2026-10-04T00:00:00Z"),
            ("Done", "2026-10-20T00:00:00Z"),
        ],
    )
    historia(
        db,
        quadro,
        l2,
        [("Backlog", "2026-10-10T00:00:00Z"), ("In Progress", "2026-10-11T00:00:00Z")],
    )
    historia(
        db,
        quadro,
        l3,
        [
            ("Backlog", "2026-09-20T00:00:00Z"),
            ("In Progress", "2026-09-22T00:00:00Z"),
            ("Done", "2026-10-05T00:00:00Z"),
        ],
    )
    historia(db, quadro, l4, [("Backlog", "2026-10-12T00:00:00Z")])
    db.ex("UPDATE cards SET client_name = ? WHERE id = ?", "Cliente Z", l4["id"])

    def chaves(**filtros: Any) -> list[str]:
        doc = relatorio(client, master, "card_list", board_id=quadro["id"], **OCTOBER, **filtros)
        return [row["card"]["key"] for row in tabela(doc, "cards")]

    doc = relatorio(client, master, "card_list", board_id=quadro["id"], **OCTOBER)
    assert doc["code"] == "REP-07"
    block = next(b for b in secao(doc, "cards")["blocks"] if b["type"] == "table")
    assert [c["key"] for c in block["columns"]] == [
        "card",
        "column",
        "project",
        "service_class",
        "assignee",
        "created",
        "delivered",
    ]
    assert [r["card"]["key"] for r in block["rows"]] == [l1["key"], l2["key"], l4["key"]]
    figures = indicadores(doc, "cards")
    assert [figures[k]["value"] for k in ("cards", "delivered", "open")] == [3, 1, 2]

    assert chaves(date_field="delivered") == [l3["key"], l1["key"]]
    assert chaves(tag="api") == [l1["key"], l2["key"]]
    assert chaves(service_class="expedite") == [l2["key"]]
    assert chaves(project_id=ngr["id"]) == [l1["key"]]
    assert chaves(column_id=coluna(quadro, "In Progress")["id"]) == [l2["key"]]
    assert chaves(client="cliente z") == [l4["key"]]

    chosen = relatorio(
        client,
        master,
        "card_list",
        board_id=quadro["id"],
        fields="lead_time,card,tags,nothing",
        project_id=ngr["id"],
        **OCTOBER,
    )
    block = next(b for b in secao(chosen, "cards")["blocks"] if b["type"] == "table")
    assert [c["key"] for c in block["columns"]] == ["card", "tags", "lead_time"]
    assert block["rows"] == [
        {"card": {"key": l1["key"], "title": "L1"}, "tags": "api", "lead_time": 17}
    ]
    assert chosen["params"]["fields"] == "lead_time,card,tags,nothing"

    every = relatorio(client, master, "card_list", **OCTOBER)
    assert every["subtitle"] == "Every board"
    assert l1["key"] in [row["card"]["key"] for row in tabela(every, "cards")]

    bad = client.get(
        f"{API}/reports/card_list",
        params={**OCTOBER, "service_class": "urgent"},
        headers=master,
    )
    assert bad.status_code == 400
    assert bad.json()["error"]["code"] == "report_bad_filter"


def test_rep07_is_never_issued_nor_scheduled(client, master, quadro) -> None:
    catalogue = client.get(f"{API}/reports/templates", headers=master).json()["items"]
    entry = next(i for i in catalogue if i["id"] == "card_list")
    assert (entry["scope"], entry["issuable"]) == ("cards", False)
    issued = client.post(
        f"{API}/reports/issued",
        json={"template": "card_list", "board_id": quadro["id"], **OCTOBER},
        headers=master,
    )
    assert issued.status_code == 400
    assert issued.json()["error"]["code"] == "report_not_issuable"
    scheduled = client.post(
        f"{API}/reports/schedules",
        json={"template": "card_list", "board_id": quadro["id"]},
        headers=master,
    )
    assert scheduled.status_code == 400
    assert scheduled.json()["error"]["code"] == "report_not_issuable"


def test_rep07_saved_filters_live_in_the_persons_preferences(client, auth) -> None:
    viewer = auth("viewer")
    lists = [
        {"name": "Atrasados da API", "params": {"tag": "api", "fields": "card,lead_time"}},
        {"name": "Entregues", "params": {"date_field": "delivered", "period": "month"}},
    ]
    try:
        saved = client.patch(
            f"{API}/auth/me", json={"preferences": {"saved_card_lists": lists}}, headers=viewer
        )
        assert saved.status_code == 200, saved.text
        me = client.get(f"{API}/auth/me", headers=viewer).json()
        assert me["preferences"]["saved_card_lists"] == lists
        assert me["preferences"]["board_toolbar"] == "bar", "the other preferences stay"

        for wrong in (
            [{"name": f"Lista {n}", "params": {}} for n in range(21)],
            [{"name": "Igual", "params": {}}, {"name": "igual", "params": {}}],
            [{"name": "Estranha", "params": {"password": "x"}}],
            [{"name": "  ", "params": {}}],
        ):
            refused = client.patch(
                f"{API}/auth/me", json={"preferences": {"saved_card_lists": wrong}}, headers=viewer
            )
            assert refused.status_code == 422, wrong
        assert (
            client.get(f"{API}/auth/me", headers=viewer).json()["preferences"]["saved_card_lists"]
            == lists
        )
    finally:
        client.patch(
            f"{API}/auth/me", json={"preferences": {"saved_card_lists": []}}, headers=viewer
        )
    assert (
        client.get(f"{API}/auth/me", headers=viewer).json()["preferences"]["saved_card_lists"] == []
    )


# ---------------------------------------------------------------------------
# REP-12 maturity over time (KMM)
# ---------------------------------------------------------------------------


def test_rep12_recalculates_the_kmm_month_by_month(client, master, quadro, db) -> None:
    for dia in range(1, 29, 3):
        for mes in ("09", "10"):
            card = cartao(client, master, quadro, f"K {mes}-{dia}")
            inicio = f"2026-{mes}-{dia:02d}T09:00:00Z"
            historia(
                db,
                quadro,
                card,
                [
                    ("Backlog", inicio),
                    ("In Progress", _depois(inicio, days=1)),
                    ("Review", _depois(inicio, days=2)),
                    ("Done", _depois(inicio, days=2 + dia % 4)),
                ],
            )

    doc = relatorio(client, master, "kmm_evolution", board_id=quadro["id"], **OCTOBER)
    assert doc["code"] == "REP-12"
    rows = tabela(doc, "months")
    assert len(rows) == 12
    assert [r["month"] for r in rows][-1] == "Oct 2026"
    # The board's history starts in September: the ten months before it did not exist.
    assert [r["level"] for r in rows[:10]] == ["The board did not exist yet"] * 10
    september, october = rows[10], rows[11]
    assert september["gained"] == "—", "nothing to compare the first month with"

    kmm = client.get(
        f"{API}/boards/{quadro['id']}/metrics/kmm",
        params={"from": "2026-08-03", "to": "2026-10-31"},
        headers=master,
    ).json()
    assert october["level"] == f"{kmm['current_level']} · {kmm['current_level_name']}"
    assert october["readiness"] == kmm["overall_readiness_pct"]
    met = sum(1 for level in kmm["levels"] for metric in level["metrics"] if metric["available"])
    assert october["practices"] == met

    gained = [g for g in october["gained"].split("; ") if g]
    lost = [g for g in october["lost"].split("; ") if g]
    assert october["practices"] - september["practices"] == len(gained) - len(lost)

    figures = indicadores(doc, "now")
    assert figures["level"]["value"] == int(kmm["current_level"].removeprefix("ML"))
    assert figures["level"]["previous"] == int(september["level"].split(" ")[0][2:])
    assert figures["practices"]["previous"] == september["practices"]


# ---------------------------------------------------------------------------
# REP-14 acceptance in homologation
# ---------------------------------------------------------------------------


def test_rep14_accepted_returned_and_waiting(client, master, quadro, db) -> None:
    def passou(titulo: str, *passos: tuple[str, str]) -> dict[str, Any]:
        card = cartao(client, master, quadro, titulo)
        historia(db, quadro, card, [("Backlog", "2026-08-20T00:00:00Z"), *passos])
        return card

    h1 = passou(
        "H1",
        ("In Progress", "2026-10-01T00:00:00Z"),
        ("Review", "2026-10-05T00:00:00Z"),
        ("Done", "2026-10-08T00:00:00Z"),
    )
    h2 = passou("H2", ("Review", "2026-10-10T00:00:00Z"), ("Done", "2026-10-15T00:00:00Z"))
    h3 = passou("H3", ("Review", "2026-10-20T00:00:00Z"))
    h4 = passou("H4", ("Review", "2026-10-25T00:00:00Z"), ("In Progress", "2026-10-27T00:00:00Z"))
    passou("H5", ("Review", "2026-09-10T00:00:00Z"), ("Done", "2026-09-12T00:00:00Z"))
    h6 = passou("H6", ("Review", "2026-10-28T00:00:00Z"), ("Done", "2026-11-03T00:00:00Z"))
    passou("H7", ("Review", "2026-09-01T00:00:00Z"), ("Done", "2026-09-03T00:00:00Z"))
    # Rejecting creates a retest card tagged with the original's key (the acceptance kit).
    r2 = cartao(client, master, quadro, "Reteste H2", tags=[f"reteste:{h2['key']}"])
    r3 = cartao(client, master, quadro, "Reteste H3", tags=[f"RETESTE:{h3['key'].lower()}"])
    historia(db, quadro, r2, [("Backlog", "2026-10-12T00:00:00Z")])
    historia(db, quadro, r3, [("Backlog", "2026-10-22T00:00:00Z")])

    doc = relatorio(client, master, "homologation_acceptance", board_id=quadro["id"], **OCTOBER)
    assert doc["code"] == "REP-14"
    assert doc["scope"]["column"]["name"] == "Review", "by default the column before the delivery"
    assert doc["params"]["column_id"] is None
    figures = indicadores(doc, "overview")
    assert {k: (v["value"], v["previous"]) for k, v in figures.items()} == {
        "cards": (5, 2),
        "accepted": (2, 2),
        "returned": (2, 0),
        "waiting": (2, 0),
        "median_days_to_accept": (4, 2),
    }
    rows = tabela(doc, "cards")
    assert [(r["card"]["key"], r["situation"], r["retests"]) for r in rows] == [
        (h1["key"], "accepted", ""),
        (h2["key"], "accepted", r2["key"]),
        (h3["key"], "returned", r3["key"]),
        (h4["key"], "moved to In Progress", ""),
        (h6["key"], "waiting", ""),
    ]
    assert [r["days"] for r in rows] == [3, 5, 12, 2, 4]
    assert [r["accepted"] for r in rows] == ["2026-10-08", "2026-10-15", None, None, None]

    em_andamento = coluna(quadro, "In Progress")["id"]
    chosen = relatorio(
        client,
        master,
        "homologation_acceptance",
        board_id=quadro["id"],
        column_id=em_andamento,
        **OCTOBER,
    )
    assert chosen["scope"]["column"]["name"] == "In Progress"
    assert chosen["params"]["column_id"] == em_andamento
    assert {r["card"]["key"] for r in tabela(chosen, "cards")} == {h1["key"], h4["key"]}

    other = client.get(
        f"{API}/reports/homologation_acceptance",
        params={**OCTOBER, "board_id": quadro["id"], "column_id": str(uuid.uuid4())},
        headers=master,
    )
    assert other.status_code == 404
    assert other.json()["error"]["code"] == "column_not_found"


def test_rep14_column_goes_into_issued_reports_and_schedules(
    client, app, master, quadro, db
) -> None:
    review = coluna(quadro, "Review")["id"]
    body = {"template": "homologation_acceptance", "board_id": quadro["id"], "column_id": review}
    issued = client.post(f"{API}/reports/issued", json={**body, **OCTOBER}, headers=master)
    assert issued.status_code == 201, issued.text
    assert issued.json()["params"]["column_id"] == review
    assert issued.json()["document"]["scope"]["column"]["id"] == review

    scheduled = client.post(f"{API}/reports/schedules", json=body, headers=master)
    assert scheduled.status_code == 201, scheduled.text
    try:
        assert scheduled.json()["params"]["column_id"] == review
        # The round issues it with the same column.
        from test_agenda_de_relatorios import rodada

        proxima = _instante(scheduled.json()["next_run_at"])
        assert rodada(app, proxima + timedelta(minutes=5)) >= 1
        issue_id = db.scalar(
            "SELECT id FROM report_issues WHERE schedule_id = ?", scheduled.json()["id"]
        )
        run = client.get(f"{API}/reports/issued/{issue_id}", headers=master).json()
        assert run["document"]["scope"]["column"]["id"] == review
    finally:
        client.delete(f"{API}/reports/schedules/{scheduled.json()['id']}", headers=master)
