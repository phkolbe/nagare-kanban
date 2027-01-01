"""NGK-251: which Nagare tools the switcher offers, to whom, and the Admin's switches."""

from __future__ import annotations

import pytest
from backend.app import suite
from backend.app.config import settings

API = "/api/v1"
EVERYTHING = "ci=/nagare/ci/, decisions=/nagare/decisions/, release=/nagare/release/"


@pytest.fixture
def here(monkeypatch):
    monkeypatch.setattr(settings, "suite", EVERYTHING)
    monkeypatch.setattr(settings, "passwords_url", "/nagare/vault/")


@pytest.fixture
def ci_linked(client, auth):
    """The integration the CI creates when somebody links it."""
    master = auth("master")
    url = f"{API}/integrations"
    old = next(
        (i for i in client.get(url, headers=master).json() if i["name"] == "Nagare CI"), None
    )
    if old is None:
        body = {"name": "Nagare CI", "source": "generic", "scopes": ["events:write"]}
        old = client.post(url, json=body, headers=master).json()["integration"]
    link = f"{url}/{old['id']}"
    # Switched off and on again, it is the same row that comes back, as the CI does.
    assert client.patch(link, json={"is_active": True}, headers=master).status_code == 200
    yield link
    client.delete(link, headers=master)


def offered(client, headers) -> list[str]:
    answer = client.get(f"{API}/suite", headers=headers)
    assert answer.status_code == 200, answer.text
    return [t["id"] for t in answer.json()["items"]]


def state(client, headers) -> dict[str, tuple[bool, bool]]:
    answer = client.get(f"{API}/suite/integrations", headers=headers)
    assert answer.status_code == 200, answer.text
    return {t["id"]: (t["installed"], t["enabled"]) for t in answer.json()["items"]}


def test_alone_the_kanban_offers_only_itself(client, auth, monkeypatch) -> None:
    monkeypatch.setattr(settings, "public_url", "https://sr03:8443/nagare/kanban")
    body = client.get(f"{API}/suite", headers=auth("master")).json()
    kanban = {"id": "kanban", "name": "Kanban", "url": "/nagare/kanban/"}
    assert body == {"items": [{**kanban, "mark": "/grupo-sr/_nagare/marca.svg"}]}
    assert set(state(client, auth("master")).values()) == {(False, False)}


def test_each_role_sees_what_it_can_open(client, auth, here, ci_linked) -> None:
    for role in ("master", "administrator"):
        assert offered(client, auth(role)) == ["kanban", "ci", "decisions", "release", "passwords"]
    for role in ("editor", "viewer", "simulator"):
        assert offered(client, auth(role)) == ["kanban", "decisions", "release"]


def test_the_page_of_the_suite_comes_first_and_has_no_switch(
    client, auth, here, monkeypatch
) -> None:
    monkeypatch.setattr(settings, "suite", f"{EVERYTHING},home=/nagare/")
    for role in ("master", "viewer"):
        assert offered(client, auth(role))[:2] == ["home", "kanban"]
    first = client.get(f"{API}/suite", headers=auth("viewer")).json()["items"][0]
    assert first == {
        "id": "home",
        "name": "Início",
        "url": "/nagare/",
        "mark": "/nagare/marca.svg",
    }
    assert "home" not in state(client, auth("master"))
    url = f"{API}/suite/integrations/home"
    assert client.put(url, json={"enabled": False}, headers=auth("master")).status_code == 404


def test_the_ci_is_on_only_while_it_is_linked(client, auth, here, ci_linked) -> None:
    master = auth("master")
    assert state(client, master)["ci"] == (True, True)
    # The same row the DevOps page and the CI itself switch off.
    client.delete(ci_linked, headers=master)
    assert state(client, master)["ci"] == (True, False)
    assert "ci" not in offered(client, master)


def test_the_ci_is_not_switched_from_here(client, auth, here) -> None:
    r = client.put(f"{API}/suite/integrations/ci", json={"enabled": False}, headers=auth("master"))
    assert (r.status_code, r.json()["error"]["code"]) == (409, "switched_in_the_tool")


def test_switching_a_tool_off_takes_it_from_everybody(client, auth, here) -> None:
    master = auth("master")
    url = f"{API}/suite/integrations"
    off = client.put(f"{url}/passwords", json={"enabled": False}, headers=master)
    assert off.status_code == 200, off.text
    client.put(f"{url}/decisions", json={"enabled": False}, headers=master)
    try:
        assert offered(client, master) == offered(client, auth("editor")) == ["kanban", "release"]
        assert client.get(f"{API}/auth/me", headers=master).json()["passwords_url"] is None
        assert state(client, master)["passwords"] == (True, False)
    finally:
        for tool in ("passwords", "decisions"):
            client.put(f"{url}/{tool}", json={"enabled": True}, headers=master)
    assert offered(client, master) == ["kanban", "decisions", "release", "passwords"]


def test_only_administrators_see_and_change_the_switches(client, auth, here) -> None:
    url = f"{API}/suite/integrations"
    for role in ("editor", "viewer", "simulator"):
        assert client.get(url, headers=auth(role)).status_code == 403
        change = client.put(f"{url}/passwords", json={"enabled": False}, headers=auth(role))
        assert change.status_code == 403
    assert client.get(f"{API}/suite").status_code == 401


def test_what_is_not_installed_cannot_be_switched(client, auth) -> None:
    for tool in ("passwords", "release", "git"):
        url = f"{API}/suite/integrations/{tool}"
        assert client.put(url, json={"enabled": True}, headers=auth("master")).status_code == 404


def test_an_address_that_would_leave_for_somewhere_else_is_ignored(monkeypatch) -> None:
    bad = ("javascript:alert(1)", "//evil.test/", "/\\evil.test", "http://evil.test/", "ci", "")
    for url in bad:
        monkeypatch.setattr(settings, "suite", f"ci={url},what=/x/,,decisions=https://d.example/")
        assert suite.installed() == {"decisions": "https://d.example/"}


async def test_who_comes_from_the_pampufa_gets_only_the_kanban(here) -> None:
    """The other tools do not take the platform's sign-in."""
    items = await suite.tools_for(None, {"via": "pampufa", "role": "master"})  # type: ignore[arg-type]
    assert [t["id"] for t in items] == ["kanban"]
