"""Shared helpers of the AI wave's tests (NGK-189 to NGK-198).

``ligar_ia`` switches the AI on with the development double (provider ``fake``) and every
function on, and leaves the settings, the usage and the notes as they were at the end. The
provider is never a real one: no test spends a token.
"""

from __future__ import annotations

from collections.abc import Iterator
from contextlib import contextmanager
from typing import Any

from sqlhelper import Database

API = "/api/v1"
TODAS = {
    "write_card": True,
    "classify": True,
    "similar": True,
    "card_summary": True,
    "ask_board": True,
    "weekly_summary": True,
    "blocker_causes": True,
    "refinement": True,
    "anomaly": True,
}


def limpar(db: Database) -> None:
    db.ex("DELETE FROM ai_usage")
    db.ex("DELETE FROM ai_notes")
    db.ex("DELETE FROM ai_settings")
    db.ex("DELETE FROM notifications WHERE kind LIKE 'ai_%'")


@contextmanager
def ligar_ia(client: Any, headers: dict[str, str], db: Database, **extra: Any) -> Iterator[dict]:
    limpar(db)
    body = {"provider": "fake", "functions": TODAS, **extra}
    resposta = client.put(f"{API}/ai/settings", json=body, headers=headers)
    assert resposta.status_code == 200, resposta.text
    try:
        yield resposta.json()
    finally:
        limpar(db)


class Roteiro:
    """A provider whose answers the test writes, recording every call."""

    def __init__(self, answers: list[Any]) -> None:
        self.answers = answers
        self.calls: list[Any] = []

    async def complete(self, call):
        from backend.app.ai.providers import AiReply

        self.calls.append(call)
        answer = self.answers.pop(0) if self.answers else {}
        if isinstance(answer, Exception):
            raise answer
        return AiReply(data=answer, model=call.model, input_tokens=1000, output_tokens=500)


def usar_roteiro(monkeypatch: Any) -> Roteiro:
    """Swap the provider for a :class:`Roteiro` (the settings still say ``fake``)."""
    from backend.app.ai import service

    script = Roteiro([])
    monkeypatch.setattr(service, "provider_factory", lambda *_a: script)
    return script


def primeira_coluna(client: Any, headers: dict[str, str], board_id: str) -> str:
    board = client.get(f"{API}/boards/{board_id}", headers=headers).json()
    return board["columns"][0]["id"]
