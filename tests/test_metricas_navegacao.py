"""NGK-142 (MT8): the metrics panels a person pins and the subjects they collapse.

Both live in the person's preferences (``PATCH /auth/me``), like the board tools: they follow
the person to any device and browser. The screen sends the whole list each time.
"""

from __future__ import annotations

API = "/api/v1"


def test_metrics_pins_and_collapsed_subjects_live_in_the_preferences(client, auth) -> None:
    viewer = auth("viewer")
    try:
        saved = client.patch(
            f"{API}/auth/me",
            json={
                "preferences": {
                    "metrics_pins": ["cfd", "vazao", "cfd"],
                    "metrics_collapsed": ["pessoas"],
                }
            },
            headers=viewer,
        )
        assert saved.status_code == 200, saved.text
        preferences = client.get(f"{API}/auth/me", headers=viewer).json()["preferences"]
        assert preferences["metrics_pins"] == ["cfd", "vazao"], "a repeated panel is kept once"
        assert preferences["metrics_collapsed"] == ["pessoas"]
        assert preferences["board_toolbar"] == "bar", "the other preferences stay"

        only_pins = client.patch(
            f"{API}/auth/me", json={"preferences": {"metrics_pins": ["dora"]}}, headers=viewer
        )
        assert only_pins.status_code == 200, only_pins.text
        assert only_pins.json()["preferences"]["metrics_collapsed"] == ["pessoas"], (
            "one list at a time"
        )

        for wrong in (
            {"metrics_pins": ["CFD"]},
            {"metrics_pins": ["../x"]},
            {"metrics_pins": ["a" * 41]},
            {"metrics_pins": [f"p{n}" for n in range(41)]},
            {"metrics_collapsed": [""]},
        ):
            refused = client.patch(f"{API}/auth/me", json={"preferences": wrong}, headers=viewer)
            assert refused.status_code == 422, wrong
        assert client.get(f"{API}/auth/me", headers=viewer).json()["preferences"][
            "metrics_pins"
        ] == ["dora"]
    finally:
        client.patch(
            f"{API}/auth/me",
            json={"preferences": {"metrics_pins": [], "metrics_collapsed": []}},
            headers=viewer,
        )
    cleared = client.get(f"{API}/auth/me", headers=viewer).json()["preferences"]
    assert cleared["metrics_pins"] == [] and cleared["metrics_collapsed"] == []


def test_a_new_person_has_no_pins_and_every_subject_open(client, auth) -> None:
    preferences = client.get(f"{API}/auth/me", headers=auth("viewer")).json()["preferences"]
    assert preferences.get("metrics_pins", []) == []
    assert preferences.get("metrics_collapsed", []) == []
