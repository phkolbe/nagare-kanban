"""Paginação opcional das listas (NGK-124, RM-06).

Sem ``limit`` toda lista devolve tudo, como antes; com ``limit``/``offset`` devolve a página,
o ``total`` da lista inteira e ``has_more``. A ordem termina no id, então as páginas juntas
dão a lista inteira, sem repetir nem pular.
"""

from __future__ import annotations

import uuid
from collections.abc import Iterator
from typing import Any

import pytest
from backend.app.paging import Page

API = "/api/v1"


@pytest.fixture()
def master(auth) -> dict[str, str]:
    return auth("master")


@pytest.fixture()
def quadro(client, master) -> Iterator[dict[str, Any]]:
    body = {"name": f"Paginação {uuid.uuid4().hex[:8]}", "kind": "operational"}
    body["template"] = "simple_delivery"
    r = client.post(f"{API}/boards", json=body, headers=master)
    assert r.status_code == 201, r.text
    board = r.json()
    yield board
    client.delete(f"{API}/boards/{board['id']}?hard=true", headers=master)


@pytest.fixture()
def cartao(client, master, quadro) -> dict[str, Any]:
    r = client.post(
        f"{API}/cards", json={"board_id": quadro["id"], "title": "Página"}, headers=master
    )
    assert r.status_code == 201, r.text
    return r.json()


def _paginas(client, headers, path: str, size: int, **params: Any) -> list[dict[str, Any]]:
    """Percorre a lista de ``size`` em ``size`` até ``has_more`` ficar falso."""
    vistos: list[dict[str, Any]] = []
    offset = 0
    while True:
        r = client.get(
            f"{API}{path}", params={**params, "limit": size, "offset": offset}, headers=headers
        )
        assert r.status_code == 200, r.text
        body = r.json()
        vistos.extend(body["items"])
        assert len(body["items"]) <= size
        if not body["has_more"]:
            assert offset + len(body["items"]) == body["total"]
            return vistos
        offset += size


def test_page_slices_and_reports_has_more() -> None:
    linhas = list(range(5))
    assert Page().envelope(linhas) == {"items": linhas, "total": 5, "has_more": False}
    page = Page(limit=2, offset=2)
    assert page.slice(linhas) == [2, 3]
    assert page.envelope(page.slice(linhas), 5, unread=1) == {
        "items": [2, 3],
        "total": 5,
        "has_more": True,
        "unread": 1,
    }
    assert Page(limit=2, offset=4).envelope([4], 5)["has_more"] is False


def test_comments_without_limit_come_all_and_pages_join_back(client, master, cartao) -> None:
    for n in range(5):
        r = client.post(
            f"{API}/cards/{cartao['id']}/comments", json={"body": f"c{n}"}, headers=master
        )
        assert r.status_code == 201, r.text
    tudo = client.get(f"{API}/cards/{cartao['id']}/comments", headers=master).json()
    assert [c["body"] for c in tudo["items"]] == [f"c{n}" for n in range(5)]
    assert (tudo["total"], tudo["has_more"]) == (5, False)
    paginas = _paginas(client, master, f"/cards/{cartao['id']}/comments", 2)
    assert [c["id"] for c in paginas] == [c["id"] for c in tudo["items"]]


def test_card_hours_keep_the_whole_sum_on_every_page(client, master, cartao) -> None:
    for minutos in (30, 45, 60):
        r = client.post(
            f"{API}/cards/{cartao['id']}/time",
            json={"worked_on": "2026-11-20", "minutes": minutos},
            headers=master,
        )
        assert r.status_code == 201, r.text
    pagina = client.get(
        f"{API}/cards/{cartao['id']}/time", params={"limit": 1}, headers=master
    ).json()
    assert len(pagina["items"]) == 1
    assert (pagina["total"], pagina["has_more"], pagina["total_minutes"]) == (3, True, 135)
    tudo = client.get(f"{API}/cards/{cartao['id']}/time", headers=master).json()
    assert len(tudo["items"]) == 3 and tudo["has_more"] is False


def test_movements_and_events_page(client, master, quadro, cartao) -> None:
    colunas = [c["id"] for c in quadro["columns"]]
    for destino in colunas[1:3]:
        r = client.post(
            f"{API}/cards/{cartao['id']}/move", json={"to_column_id": destino}, headers=master
        )
        assert r.status_code == 200, r.text
    tudo = client.get(f"{API}/cards/{cartao['id']}/movements", headers=master).json()
    assert tudo["total"] == 3 and tudo["has_more"] is False
    paginas = _paginas(client, master, f"/cards/{cartao['id']}/movements", 2)
    assert [m["id"] for m in paginas] == [m["id"] for m in tudo["items"]]
    eventos = client.get(f"{API}/cards/{cartao['id']}/events", headers=master)
    if eventos.status_code == 200:  # depende da flag card_history
        todos = eventos.json()
        juntos = _paginas(client, master, f"/cards/{cartao['id']}/events", 2)
        assert [e["id"] for e in juntos] == [e["id"] for e in todos["items"]]


def test_cards_list_has_more_follows_total(client, master, quadro) -> None:
    for n in range(3):
        client.post(
            f"{API}/cards", json={"board_id": quadro["id"], "title": f"k{n}"}, headers=master
        )
    r = client.get(
        f"{API}/cards", params={"board_id": quadro["id"], "limit": 2}, headers=master
    ).json()
    assert (len(r["items"]), r["total"], r["has_more"]) == (2, 3, True)
    juntos = _paginas(client, master, "/cards", 2, board_id=quadro["id"])
    assert len({c["id"] for c in juntos}) == 3


@pytest.mark.parametrize("path", ["/boards", "/projects", "/users", "/reports/schedules"])
def test_small_lists_page_too_and_default_is_everything(client, master, path: str) -> None:
    tudo = client.get(f"{API}{path}", headers=master).json()
    assert tudo["has_more"] is False
    assert len(tudo["items"]) == tudo["total"]
    juntos = _paginas(client, master, path, 1)
    assert [i["id"] for i in juntos] == [i["id"] for i in tudo["items"]]


def test_notifications_page_with_offset(client, auth, users, db) -> None:
    from backend.app.db import new_id

    master = auth("master")
    user_id = users["master"]["id"]
    for n in range(3):
        db.ex(
            "INSERT INTO notifications (id, product_id, user_id, kind, title, created_at) "
            "VALUES (?, ?, ?, 'mention', ?, ?)",
            new_id(),
            db.q1("SELECT product_id FROM boards WHERE slug = 'nagare-flow'")["product_id"],
            user_id,
            f"aviso {n}",
            f"2026-11-2{n}T10:00:00+00:00",
        )
    primeira = client.get(f"{API}/notifications", params={"limit": 2}, headers=master).json()
    assert "unread" in primeira and primeira["total"] >= 3
    assert primeira["has_more"] is True
    segunda = client.get(
        f"{API}/notifications", params={"limit": 2, "offset": 2}, headers=master
    ).json()
    assert not {n["id"] for n in primeira["items"]} & {n["id"] for n in segunda["items"]}
