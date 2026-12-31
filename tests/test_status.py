"""The status page of the standalone Nagare (NGK-146, 13/12/2026).

* ``GET /versao``: the platform's common version contract, open, at the service's root;
* one source for the version (``pyproject.toml``), checked against ``web/package.json``
  and the image's tag (``tools/conferir_versao.py``);
* the background loops' heartbeat (``backend.app.heartbeat``), fed by the loops;
* ``GET /api/v1/status``: master and administrators only, every other role gets 403;
* incidents and maintenance recorded on the screen, and the overall band.
"""

from __future__ import annotations

import asyncio
import json
import sys
import time
import tomllib
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest
from backend.app import __version__, heartbeat
from backend.app import status as status_module

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))
import conferir_versao  # noqa: E402

API = "/api/v1"
CONTRACT = {"servico", "versao", "commit", "data_build", "no_ar_desde", "ambiente"}
APP_VARS = ("APP_VERSAO", "APP_COMMIT", "APP_DATA_BUILD", "APP_NO_AR_DESDE", "APP_AMBIENTE")


@pytest.fixture()
def no_app_vars(monkeypatch: pytest.MonkeyPatch) -> None:
    for name in APP_VARS:
        monkeypatch.delenv(name, raising=False)


# ---------------------------------------------------------------------------
# /versao
# ---------------------------------------------------------------------------


def test_versao_in_development_is_local(client, no_app_vars) -> None:
    response = client.get("/versao")
    assert response.status_code == 200
    body = response.json()
    assert set(body) == CONTRACT
    assert body["servico"] == "nagare"
    assert body["versao"] == "local"
    assert body["commit"] is None and body["data_build"] is None and body["no_ar_desde"] is None
    assert body["ambiente"]


def test_versao_reads_the_build_and_deploy_variables(client, monkeypatch) -> None:
    values = {
        "APP_VERSAO": "v2.0.0-rc.10",
        "APP_COMMIT": "4fcbb04d1e2a",
        "APP_DATA_BUILD": "2026-12-13T15:00:00.000Z",
        "APP_NO_AR_DESDE": "2026-12-13T16:30:00Z",
        "APP_AMBIENTE": "hml",
    }
    for name, value in values.items():
        monkeypatch.setenv(name, value)
    body = client.get("/versao").json()
    assert body == {
        "servico": "nagare",
        "versao": "v2.0.0-rc.10",
        "commit": "4fcbb04d1e2a",
        "data_build": "2026-12-13T15:00:00.000Z",
        "no_ar_desde": "2026-12-13T16:30:00Z",
        "ambiente": "hml",
    }


def test_versao_needs_no_sign_in_and_is_served_under_the_standalone_prefix(
    client, no_app_vars
) -> None:
    # the Pampufa calls :8770/versao straight (no proxy): it is not a screen, no redirect
    direct = client.get("/versao", follow_redirects=False)
    assert direct.status_code == 200
    prefixed = client.get("/nagare/kanban/versao", follow_redirects=False)
    assert prefixed.status_code == 200
    assert prefixed.json()["servico"] == "nagare"


def test_an_empty_variable_counts_as_missing(client, monkeypatch) -> None:
    monkeypatch.setenv("APP_VERSAO", "  ")
    monkeypatch.setenv("APP_NO_AR_DESDE", "")
    body = client.get("/versao").json()
    assert body["versao"] == "local"
    assert body["no_ar_desde"] is None


# ---------------------------------------------------------------------------
# one source for the version
# ---------------------------------------------------------------------------


def test_the_code_version_is_the_pyproject_one() -> None:
    pyproject = tomllib.loads((ROOT / "pyproject.toml").read_text("utf-8"))
    assert __version__ == pyproject["project"]["version"]


def test_web_package_follows_the_pyproject() -> None:
    assert conferir_versao.divergencias() == []


def test_health_reports_the_same_version(client) -> None:
    assert client.get(f"{API}/health").json()["version"] == __version__


@pytest.mark.parametrize(
    "semver,pep440",
    [("2.0.0", "2.0.0"), ("2.0.0-rc.10", "2.0.0rc10"), ("1.4.2-beta.3", "1.4.2b3")],
)
def test_semver_to_pep440(semver: str, pep440: str) -> None:
    assert conferir_versao.pep440(semver) == pep440


def test_a_tag_that_does_not_match_is_refused() -> None:
    fonte = conferir_versao.versao_pyproject()
    assert not [p for p in conferir_versao.divergencias(tag=None) if "tag" in p]
    problems = conferir_versao.divergencias(tag="v9.9.9")
    assert problems and "v9.9.9" in problems[0] and fonte in problems[0]
    assert conferir_versao.divergencias(tag="v2.0") != []


# ---------------------------------------------------------------------------
# the heartbeat
# ---------------------------------------------------------------------------


@pytest.fixture()
def clean_registry() -> Iterator[None]:
    heartbeat.reset()
    yield
    heartbeat.reset()


def test_a_loop_not_started_is_off(clean_registry) -> None:
    states = {b["key"]: b["state"] for b in heartbeat.snapshot()}
    assert list(states) == list(heartbeat.LOOPS)
    assert set(states.values()) == {"off"}


def test_heartbeat_states_follow_the_rounds(clean_registry) -> None:
    heartbeat.register("sle_notices", None, 600)
    entry = heartbeat.get("sle_notices")
    now = time.time()
    assert entry.state(now) == "starting"
    # no round for longer than three intervals and a minute
    assert entry.state(now + 600 * 3 + 61) == "degraded"

    heartbeat.beat("sle_notices")
    assert entry.state(time.time()) == "operational"
    assert entry.runs == 1 and entry.failures == 0

    heartbeat.fail("sle_notices", RuntimeError("database is locked"))
    assert entry.state(time.time()) == "degraded"
    assert entry.last_error == "RuntimeError: database is locked"
    assert entry.runs == 2 and entry.failures == 1

    heartbeat.beat("sle_notices")
    assert entry.state(time.time()) == "operational"
    # a good round long ago is late
    assert entry.state(time.time() + 600 * 3 + 61) == "degraded"


def test_a_loop_whose_task_ended_is_down(clean_registry) -> None:
    async def scenario() -> str:
        task = asyncio.create_task(asyncio.sleep(0))
        heartbeat.register("report_schedules", task, 60)
        await task
        return heartbeat.get("report_schedules").state(time.time())

    assert asyncio.run(scenario()) == "down"


def test_a_long_error_is_cut(clean_registry) -> None:
    heartbeat.register("audit_seal", None, 30)
    heartbeat.fail("audit_seal", ValueError("x" * 1000))
    assert len(heartbeat.get("audit_seal").last_error or "") == heartbeat.ERROR_MAX


def test_the_real_loops_beat_and_fail(clean_registry, monkeypatch) -> None:
    """The SLE loop records its good rounds and its bad ones, and keeps going."""
    from backend.app import avisos

    calls = {"n": 0}

    async def round_(_sessions: Any) -> int:
        calls["n"] += 1
        if calls["n"] == 2:
            raise RuntimeError("bad round")
        return 0

    monkeypatch.setattr(avisos, "check_sle", round_)

    async def scenario() -> heartbeat.Beat:
        task = asyncio.create_task(avisos.sle_loop(None, 0.001))  # type: ignore[arg-type]
        heartbeat.register("sle_notices", task, 0.001)
        for _ in range(500):
            if calls["n"] >= 3:
                break
            await asyncio.sleep(0.002)
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task
        return heartbeat.get("sle_notices")

    entry = asyncio.run(scenario())
    assert entry.runs >= 3
    assert entry.failures == 1
    assert entry.last_error == "RuntimeError: bad round"
    assert entry.last_ok_at is not None and entry.last_ok_at > (entry.last_error_at or 0)


def test_the_lifespan_registers_the_loops_it_starts(database_url: str, monkeypatch) -> None:
    from backend.app import avisos
    from backend.app.main import create_app
    from fastapi.testclient import TestClient

    async def no_round(_sessions: Any) -> int:
        return 0

    # the loop itself runs; its round does not touch the database
    monkeypatch.setattr(avisos, "check_sle", no_round)

    app = create_app(
        database_url=database_url,
        sle_checks_enabled=True,
        schedules_enabled=False,
        notice_purge_enabled=False,
        devops_outbound_enabled=False,
        devops_waits_enabled=False,
        ai_rounds_enabled=False,
        forecast_health_enabled=False,
    )
    try:
        with TestClient(app):
            states = {b["key"]: b for b in heartbeat.snapshot()}
            assert states["sle_notices"]["enabled"] is True
            assert states["sle_notices"]["state"] in {"starting", "operational"}
            assert states["report_schedules"]["state"] == "off"
            assert states["pampufa_webhooks"]["state"] == "off"
    finally:
        heartbeat.reset()


# ---------------------------------------------------------------------------
# GET /status: access and content
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    "role,expected",
    [
        ("master", 200),
        ("administrator", 200),
        ("editor", 403),
        ("viewer", 403),
        ("simulator", 403),
        ("system", 403),
    ],
)
def test_only_master_and_administrators_see_the_status(client, auth, role, expected) -> None:
    response = client.get(f"{API}/status", headers=auth(role))
    assert response.status_code == expected, response.text
    if expected == 403:
        assert response.json()["error"]["code"] == "insufficient_role"


@pytest.mark.parametrize("role", ["editor", "viewer"])
def test_other_roles_cannot_record_incidents(client, auth, role) -> None:
    response = client.post(
        f"{API}/status/incidents",
        json={"kind": "incident", "title": "x", "body": "y"},
        headers=auth(role),
    )
    assert response.status_code == 403


def test_the_status_needs_a_sign_in(client) -> None:
    assert client.get(f"{API}/status").status_code == 401


def test_status_lists_services_loops_and_version(client, auth, no_app_vars) -> None:
    body = client.get(f"{API}/status", headers=auth("master")).json()
    assert body["overall"] in {"operational", "degraded", "outage"}
    assert body["version"]["servico"] == "nagare"
    assert body["version"]["versao"] == "local"
    assert body["version"]["code_version"] == __version__
    services = {s["key"]: s for s in body["services"]}
    assert services["api"]["state"] == "operational"
    assert services["database"]["state"] == "operational"
    assert services["database"]["latency_ms"] is not None
    for key in heartbeat.LOOPS:
        assert services[key]["group"] == "loop"
        assert "last_run_at" in services[key]["detail"]
    # the test app has no Pampufa: its JWKS and webhooks are off
    assert services["pampufa_jwks"]["state"] == "off"
    assert services["pampufa_outbox"]["state"] == "off"
    assert {"devops_integrations", "devops_subscriptions"} <= set(services)
    assert all(s["checked_at"] for s in body["services"])
    assert set(body["incidents"]) == {"active", "maintenance", "recent"}
    # decision of 13/12/2026: no 90-day availability without a history
    assert "uptime_history" not in body


# ---------------------------------------------------------------------------
# incidents and maintenance
# ---------------------------------------------------------------------------


@pytest.fixture()
def cleanup(client, auth) -> Iterator[list[str]]:
    created: list[str] = []
    yield created
    for incident_id in created:
        client.delete(f"{API}/status/incidents/{incident_id}", headers=auth("master"))


def _status(client, auth) -> dict[str, Any]:
    return client.get(f"{API}/status", headers=auth("administrator")).json()


def test_an_incident_from_open_to_resolved(client, auth, cleanup) -> None:
    created = client.post(
        f"{API}/status/incidents",
        json={
            "kind": "incident",
            "title": "Slow board",
            "impact": "major",
            "components": ["database"],
            "body": "The board takes 10 s to open.",
        },
        headers=auth("administrator"),
    )
    assert created.status_code == 201, created.text
    incident = created.json()
    cleanup.append(incident["id"])
    assert incident["state"] == "investigating"
    assert incident["ends_at"] is None
    assert [u["state"] for u in incident["updates"]] == ["investigating"]

    page = _status(client, auth)
    assert incident["id"] in [i["id"] for i in page["incidents"]["active"]]
    assert page["overall"] in {"degraded", "outage"}

    resolved = client.post(
        f"{API}/status/incidents/{incident['id']}/updates",
        json={"state": "resolved", "body": "Index rebuilt."},
        headers=auth("master"),
    )
    assert resolved.status_code == 201
    assert resolved.json()["state"] == "resolved"
    assert resolved.json()["ends_at"] is not None
    assert [u["state"] for u in resolved.json()["updates"]] == ["resolved", "investigating"]

    page = _status(client, auth)
    assert incident["id"] not in [i["id"] for i in page["incidents"]["active"]]
    assert incident["id"] in [i["id"] for i in page["incidents"]["recent"]]


def test_a_critical_incident_is_an_outage(client, auth, cleanup) -> None:
    created = client.post(
        f"{API}/status/incidents",
        json={"kind": "incident", "title": "Down", "impact": "critical", "body": "502"},
        headers=auth("master"),
    ).json()
    cleanup.append(created["id"])
    assert _status(client, auth)["overall"] == "outage"


def test_a_maintenance_needs_its_window_and_its_own_states(client, auth, cleanup) -> None:
    missing = client.post(
        f"{API}/status/incidents",
        json={"kind": "maintenance", "title": "Postgres upgrade", "body": "Planned."},
        headers=auth("master"),
    )
    assert missing.status_code == 422

    created = client.post(
        f"{API}/status/incidents",
        json={
            "kind": "maintenance",
            "title": "Postgres upgrade",
            "starts_at": "2026-12-20T02:00:00Z",
            "ends_at": "2026-12-20T03:00:00Z",
            "body": "Planned upgrade, 1 h.",
        },
        headers=auth("master"),
    )
    assert created.status_code == 201, created.text
    maintenance = created.json()
    cleanup.append(maintenance["id"])
    assert maintenance["state"] == "scheduled"
    assert maintenance["impact"] == "none"
    assert maintenance["id"] in [m["id"] for m in _status(client, auth)["incidents"]["maintenance"]]

    wrong = client.post(
        f"{API}/status/incidents/{maintenance['id']}/updates",
        json={"state": "resolved", "body": "?"},
        headers=auth("master"),
    )
    assert wrong.status_code == 400
    assert wrong.json()["error"]["code"] == "status_state_mismatch"


def test_edit_and_remove_an_incident(client, auth) -> None:
    created = client.post(
        f"{API}/status/incidents",
        json={"kind": "incident", "title": "Typo", "body": "oops"},
        headers=auth("master"),
    ).json()
    edited = client.patch(
        f"{API}/status/incidents/{created['id']}",
        json={"title": "Webhooks late", "impact": "minor", "components": ["pampufa_webhooks"]},
        headers=auth("master"),
    )
    assert edited.status_code == 200
    assert edited.json()["title"] == "Webhooks late"
    assert edited.json()["components"] == ["pampufa_webhooks"]
    removed = client.delete(f"{API}/status/incidents/{created['id']}", headers=auth("master"))
    assert removed.status_code == 204
    missing = client.delete(f"{API}/status/incidents/{created['id']}", headers=auth("master"))
    assert missing.status_code == 404


# ---------------------------------------------------------------------------
# the overall band
# ---------------------------------------------------------------------------


def _svc(key: str, group: str, state: str) -> dict[str, Any]:
    return {"key": key, "group": group, "state": state}


NO_INCIDENTS: dict[str, list[dict[str, Any]]] = {"active": [], "maintenance": [], "recent": []}


def test_overall_band() -> None:
    ok = [_svc("api", "core", "operational"), _svc("database", "core", "operational")]
    assert status_module.overall(ok, NO_INCIDENTS) == "operational"
    off = [*ok, _svc("sle_notices", "loop", "off"), _svc("audit_seal", "loop", "starting")]
    assert status_module.overall(off, NO_INCIDENTS) == "operational"
    late = [*ok, _svc("sle_notices", "loop", "degraded")]
    assert status_module.overall(late, NO_INCIDENTS) == "degraded"
    dead_loop = [*ok, _svc("sle_notices", "loop", "outage")]
    assert status_module.overall(dead_loop, NO_INCIDENTS) == "degraded"
    no_db = [_svc("api", "core", "operational"), _svc("database", "core", "outage")]
    assert status_module.overall(no_db, NO_INCIDENTS) == "outage"
    working = {**NO_INCIDENTS, "maintenance": [{"state": "in_progress"}]}
    assert status_module.overall(ok, working) == "degraded"
    planned = {**NO_INCIDENTS, "maintenance": [{"state": "scheduled"}]}
    assert status_module.overall(ok, planned) == "operational"
    cosmetic = {**NO_INCIDENTS, "active": [{"impact": "none"}]}
    assert status_module.overall(ok, cosmetic) == "operational"


# ---------------------------------------------------------------------------
# release notes
# ---------------------------------------------------------------------------


def test_release_notes_come_from_the_changelog() -> None:
    """The real ``CHANGELOG.md`` has a section for the version in the code."""
    version = json.loads((ROOT / "web" / "package.json").read_text("utf-8"))["version"]
    notes = status_module.release_notes(f"v{version}")
    assert notes and all(isinstance(i, str) and i for n in notes for i in n["items"])
    released = [n for n in notes if n["version"] != "unreleased"]
    assert released and all(n["date"] for n in released)
    assert [n["version"] for n in notes if n["current"]] == [version]


def test_release_notes_mark_the_running_version(tmp_path: Path) -> None:
    changelog = tmp_path / "CHANGELOG.md"
    changelog.write_text(
        "# Notas\n\n## [Não publicado]\n\n- a\n\n"
        "## [2.0.0-rc.10] — 2026-12-11\n\n- b que continua\n  na linha seguinte\n",
        encoding="utf-8",
    )
    notes = status_module.release_notes("v2.0.0-rc.10", changelog)
    assert [(n["version"], n["current"]) for n in notes] == [
        ("unreleased", False),
        ("2.0.0-rc.10", True),
    ]
    assert notes[1]["items"] == ["b que continua na linha seguinte"]
    assert status_module.release_notes("local", tmp_path / "nada.md") == []


def test_the_status_carries_the_release_notes(client, auth, no_app_vars) -> None:
    body = client.get(f"{API}/status", headers=auth("master")).json()
    assert body["release_notes"][0]["current"] is True


def test_release_notes_skip_an_empty_unreleased_section(tmp_path) -> None:
    changelog = tmp_path / "CHANGELOG.md"
    changelog.write_text(
        "# Notas\n\n## [Não publicado]\n\n## [2.0.0-rc.11] — 2026-12-13\n\n- a\n",
        encoding="utf-8",
    )
    notes = status_module.release_notes("local", changelog)
    assert [(n["version"], n["items"], n["current"]) for n in notes] == [
        ("2.0.0-rc.11", ["a"], True)
    ]
