"""NGK-202 (EC7, EC13 to EC15): the public case page.

The administrator writes a draft from an impact report, previews it and publishes it; the
numbers freeze on publishing and never carry a card or person name or the board's own
name; the public page serves it without sign-in while the ``impact_cases`` flag (born off,
PS1) is on.
"""

from __future__ import annotations

import uuid
from collections.abc import Iterator
from contextlib import contextmanager
from typing import Any

import pytest

from sqlhelper import Database

API = "/api/v1"
SECRET_TITLE = "Cartão confidencial do cliente"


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


def _deliver(client, master, monkeypatch, board, days: tuple[str, str, str]) -> str:
    """A card created, committed and delivered on three days of January 2026."""
    created, committed, delivered = days
    with _clock(monkeypatch, f"2026-01-{created}T09:00:11Z"):
        response = client.post(
            f"{API}/cards",
            json={
                "board_id": board["id"],
                "title": SECRET_TITLE,
                "column_id": _col(board, "Backlog"),
            },
            headers=master,
        )
        assert response.status_code == 201, response.text
    card_id = response.json()["id"]
    for column, day in (("In Progress", committed), ("Done", delivered)):
        with _clock(monkeypatch, f"2026-01-{day}T09:00:13Z"):
            moved = client.post(
                f"{API}/cards/{card_id}/move",
                json={"to_column_id": _col(board, column)},
                headers=master,
            )
            assert moved.status_code == 200, moved.text
    return card_id


@pytest.fixture()
def cases_on(client, master) -> Iterator[None]:
    response = client.patch(f"{API}/flags/impact_cases", json={"is_enabled": True}, headers=master)
    assert response.status_code == 200, response.text
    yield
    client.patch(f"{API}/flags/impact_cases", json={"is_enabled": False}, headers=master)


@pytest.fixture()
def board(client, master, monkeypatch) -> Iterator[dict[str, Any]]:
    body = {
        "name": f"Plataforma secreta {uuid.uuid4().hex[:6]}",
        "kind": "operational",
        "template": "simple_delivery",
    }
    response = client.post(f"{API}/boards", json=body, headers=master)
    assert response.status_code == 201, response.text
    created = response.json()
    _deliver(client, master, monkeypatch, created, ("05", "06", "08"))
    _deliver(client, master, monkeypatch, created, ("07", "09", "12"))
    yield created
    client.delete(f"{API}/boards/{created['id']}?hard=true", headers=master)


def _draft(client, headers, board, **extra: Any):
    body = {
        "title": "Duas pessoas, quatro produtos",
        "customer_name": "Grupo SR",
        "summary": "98% das entregas em até uma semana.",
        "body": "O texto do caso.",
        "quote": "Agora eu abro o quadro.",
        "quote_author": "PO do Grupo SR",
        "boards": [{"board_id": board["id"], "label": "Plataforma de serviços"}],
        "from": "2026-01-01",
        "to": "2026-01-31",
        **extra,
    }
    return client.post(f"{API}/impact-cases", json=body, headers=headers)


def test_the_flag_is_born_off(client, master, db: Database, board) -> None:
    row = db.q("SELECT is_enabled, min_plan FROM feature_flags WHERE key = 'impact_cases'")[0]
    assert not row["is_enabled"] and row["min_plan"] == "business"
    report = db.q("SELECT is_enabled, min_plan FROM feature_flags WHERE key = 'impact_report'")[0]
    assert report["is_enabled"] and report["min_plan"] == "business"
    response = _draft(client, master, board)
    assert response.status_code == 403
    assert response.json()["error"]["code"] == "feature_disabled"


def test_draft_preview_publish_and_the_public_page(client, master, board, cases_on) -> None:
    draft = _draft(client, master, board)
    assert draft.status_code == 201, draft.text
    case = draft.json()
    assert case["status"] == "draft" and case["report"] is None
    assert case["slug"] == "duas-pessoas-quatro-produtos"
    # A draft is not public.
    assert client.get(f"{API}/public/cases/{case['slug']}").status_code == 404

    preview = client.get(f"{API}/impact-cases/{case['id']}/preview", headers=master)
    assert preview.status_code == 200, preview.text
    shown = preview.json()
    assert shown["report"]["boards"][0]["label"] == "Plataforma de serviços"
    assert shown["report"]["boards"][0]["deliveries"]["counted"] == 2
    assert shown["headline"]["deliveries"] == 2

    published = client.post(f"{API}/impact-cases/{case['id']}/publish", headers=master)
    assert published.status_code == 200, published.text
    assert published.json()["status"] == "published"
    assert published.json()["format_version"] == 1

    listing = client.get(f"{API}/public/cases")
    assert listing.status_code == 200
    assert listing.headers["cache-control"] == "public, max-age=300"
    item = next(i for i in listing.json()["items"] if i["slug"] == case["slug"])
    assert item["customer_name"] == "Grupo SR" and "report" not in item
    assert item["headline"]["sle_pct"] == 100.0

    page = client.get(f"{API}/public/cases/{case['slug']}")
    assert page.status_code == 200
    data = page.json()
    assert data["quote"] == "Agora eu abro o quadro." and data["quote_author"] == "PO do Grupo SR"
    text = page.text
    for secret in (SECRET_TITLE, board["name"], board["id"], "Master", "published_by"):
        assert secret not in text
    assert "board_id" not in text and "board_name" not in text


def test_numbers_freeze_and_texts_stay_editable(
    client, master, monkeypatch, board, cases_on
) -> None:
    case = _draft(client, master, board, title="Congelado").json()
    client.post(f"{API}/impact-cases/{case['id']}/publish", headers=master)
    before = client.get(f"{API}/public/cases/{case['slug']}").json()["report"]
    _deliver(client, master, monkeypatch, board, ("13", "14", "20"))
    after = client.get(f"{API}/public/cases/{case['slug']}").json()["report"]
    assert after == before
    assert after["boards"][0]["deliveries"]["counted"] == 2

    edited = client.patch(
        f"{API}/impact-cases/{case['id']}", json={"quote": "Nova citação"}, headers=master
    )
    assert edited.status_code == 200, edited.text
    assert client.get(f"{API}/public/cases/{case['slug']}").json()["quote"] == "Nova citação"
    frozen = client.patch(
        f"{API}/impact-cases/{case['id']}", json={"to": "2026-02-28"}, headers=master
    )
    assert frozen.status_code == 409
    assert frozen.json()["error"]["code"] == "case_numbers_frozen"


def test_withdraw_republish_and_delete(client, master, board, cases_on) -> None:
    case = _draft(client, master, board, title="Retirado").json()
    published = client.post(f"{API}/impact-cases/{case['id']}/publish", headers=master).json()
    again = client.post(f"{API}/impact-cases/{case['id']}/publish", headers=master)
    assert again.json()["error"]["code"] == "case_already_published"
    assert client.delete(f"{API}/impact-cases/{case['id']}", headers=master).status_code == 409

    withdrawn = client.post(f"{API}/impact-cases/{case['id']}/withdraw", headers=master)
    assert withdrawn.json()["status"] == "withdrawn"
    assert client.get(f"{API}/public/cases/{case['slug']}").status_code == 404
    back = client.post(f"{API}/impact-cases/{case['id']}/publish", headers=master).json()
    assert back["report"] == published["report"]
    assert back["published_at"] == published["published_at"]

    client.post(f"{API}/impact-cases/{case['id']}/withdraw", headers=master)
    assert client.delete(f"{API}/impact-cases/{case['id']}", headers=master).status_code == 204
    assert client.get(f"{API}/impact-cases/{case['id']}", headers=master).status_code == 404


def test_switching_the_flag_off_hides_the_page(client, master, board, cases_on) -> None:
    case = _draft(client, master, board, title="Escondido").json()
    client.post(f"{API}/impact-cases/{case['id']}/publish", headers=master)
    client.patch(f"{API}/flags/impact_cases", json={"is_enabled": False}, headers=master)
    try:
        assert client.get(f"{API}/public/cases/{case['slug']}").status_code == 404
        slugs = [i["slug"] for i in client.get(f"{API}/public/cases").json()["items"]]
        assert case["slug"] not in slugs
    finally:
        client.patch(f"{API}/flags/impact_cases", json={"is_enabled": True}, headers=master)
    assert client.get(f"{API}/public/cases/{case['slug']}").status_code == 200
    other = client.get(f"{API}/public/cases", params={"product": "outro-produto"}).json()
    assert other["items"] == []


def test_slugs_roles_and_validation(client, master, auth, board, cases_on) -> None:
    first = _draft(client, master, board, title="Mesmo título").json()
    second = _draft(client, master, board, title="Mesmo título").json()
    assert (first["slug"], second["slug"]) == ("mesmo-titulo", "mesmo-titulo-2")
    taken = _draft(client, master, board, slug="mesmo-titulo")
    assert taken.status_code == 409 and taken.json()["error"]["code"] == "case_slug_taken"
    assert _draft(client, master, board, slug="Com Espaço").status_code == 422
    bad = _draft(client, master, board, **{"from": "2026-02-01", "to": "2026-01-01"})
    assert bad.json()["error"]["code"] == "invalid_period"
    missing = _draft(client, master, board, boards=[{"board_id": "nao-existe", "label": "x"}])
    assert missing.status_code == 404
    assert _draft(client, auth("administrator"), board, title="Admin").status_code == 201
    denied = _draft(client, auth("editor"), board)
    assert denied.status_code == 403 and denied.json()["error"]["code"] == "insufficient_role"
    listing = client.get(f"{API}/impact-cases", params={"status": "draft"}, headers=master)
    assert {"mesmo-titulo", "mesmo-titulo-2"} <= {i["slug"] for i in listing.json()["items"]}
