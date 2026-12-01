"""O sino so com os nao lidos e a limpeza dos lidos (NGK-130, R43-R45 do Paulo, 30/11/2026).

- ``?state=unread`` e o que o sino mostra; ler um (ou todos) tira o aviso dessa lista;
- ``?state=read`` e o "Ver lidos": so os lidos, o lido mais recente primeiro;
- sem ``state`` a lista e a de antes (lidos e nao lidos), para o MCP e o kit nao quebrarem;
- ``unread_by_kind`` conta os nao lidos por tipo, qualquer que seja a pagina ou o filtro;
- a limpeza apaga o lido ha mais de 30 dias; o nao lido nunca, por mais velho que seja.
"""

from __future__ import annotations

import asyncio
import uuid
from datetime import UTC, datetime, timedelta
from typing import Any

import pytest

from sqlhelper import Database

API = "/api/v1"


def _iso(dt: datetime) -> str:
    from backend.app.db import iso

    return iso(dt)


def _aviso(
    db: Database,
    user_id: str,
    kind: str,
    titulo: str,
    criado: datetime,
    lido: datetime | None = None,
) -> str:
    from backend.app.db import new_id

    aviso_id = new_id()
    db.ex(
        "INSERT INTO notifications (id, product_id, user_id, kind, title, created_at, read_at) "
        "VALUES (?, 'nagare', ?, ?, ?, ?, ?)",
        aviso_id,
        user_id,
        kind,
        titulo,
        _iso(criado),
        _iso(lido) if lido else None,
    )
    return aviso_id


def _lista(client, headers, kind: str, **params: Any) -> tuple[list[dict[str, Any]], dict]:
    resposta = client.get(f"{API}/notifications", params={"limit": 100, **params}, headers=headers)
    assert resposta.status_code == 200, resposta.text
    corpo = resposta.json()
    return [a for a in corpo["items"] if a["kind"] == kind], corpo


@pytest.fixture()
def tipo() -> str:
    """Um tipo so deste teste: os outros testes tambem deixam avisos no mesmo banco."""
    return f"teste_{uuid.uuid4().hex[:10]}"


def test_sino_lista_so_os_nao_lidos_e_ler_tira_da_lista(client, auth, users, db, tipo) -> None:
    viewer = auth("viewer")
    agora = datetime.now(UTC)
    uid = users["viewer"]["id"]
    novo = _aviso(db, uid, tipo, "novo", agora - timedelta(minutes=1))
    antigo = _aviso(db, uid, tipo, "antigo", agora - timedelta(days=400))
    lido = _aviso(db, uid, tipo, "lido", agora - timedelta(days=2), lido=agora - timedelta(days=1))

    nao_lidos, corpo = _lista(client, viewer, tipo, state="unread")
    assert [a["id"] for a in nao_lidos] == [novo, antigo]
    assert corpo["total"] == corpo["unread"]
    assert corpo["unread_by_kind"][tipo] == 2

    lidos, _ = _lista(client, viewer, tipo, state="read")
    assert [a["id"] for a in lidos] == [lido]

    # Sem filtro: a lista de antes, com os tres (o MCP e o kit da Sarah dependem disso).
    todos, _ = _lista(client, viewer, tipo)
    assert {a["id"] for a in todos} == {novo, antigo, lido}

    assert client.post(f"{API}/notifications/{novo}/read", headers=viewer).status_code == 200
    nao_lidos, corpo = _lista(client, viewer, tipo, state="unread")
    assert [a["id"] for a in nao_lidos] == [antigo]
    assert corpo["unread_by_kind"][tipo] == 1
    lidos, _ = _lista(client, viewer, tipo, state="read")
    assert [a["id"] for a in lidos] == [novo, lido], "o lido mais recente vem primeiro"

    assert client.post(f"{API}/notifications/read-all", headers=viewer).status_code == 200
    nao_lidos, corpo = _lista(client, viewer, tipo, state="unread")
    assert nao_lidos == [] and corpo["unread"] == 0 and tipo not in corpo["unread_by_kind"]


def test_contagem_por_tipo_nao_depende_da_pagina(client, auth, users, db) -> None:
    editor = auth("editor")
    agora = datetime.now(UTC)
    uid = users["editor"]["id"]
    relatorio = f"report_{uuid.uuid4().hex[:8]}"
    outro = f"teste_{uuid.uuid4().hex[:8]}"
    for n in range(3):
        _aviso(db, uid, relatorio, f"r{n}", agora - timedelta(days=10 + n))
    for n in range(4):
        _aviso(db, uid, outro, f"o{n}", agora - timedelta(minutes=n))
    _aviso(db, uid, relatorio, "lido", agora, lido=agora)

    corpo = client.get(
        f"{API}/notifications", params={"limit": 1, "state": "unread"}, headers=editor
    ).json()
    assert len(corpo["items"]) == 1 and corpo["has_more"] is True
    assert corpo["unread_by_kind"][relatorio] == 3
    assert corpo["unread_by_kind"][outro] == 4
    assert corpo["unread"] == sum(corpo["unread_by_kind"].values()) == corpo["total"]

    lidos = client.get(f"{API}/notifications", params={"state": "read"}, headers=editor).json()
    assert lidos["unread_by_kind"] == corpo["unread_by_kind"]
    assert all(a["read_at"] for a in lidos["items"])


def test_state_invalido(client, auth) -> None:
    resposta = client.get(f"{API}/notifications", params={"state": "all"}, headers=auth("viewer"))
    assert resposta.status_code == 422


def _limpar(app, dias: int, now: str) -> int:
    from backend.app.avisos import purge_read
    from backend.app.db import Database as AppDatabase

    async def run() -> int:
        database = AppDatabase(app.state.database.url)
        try:
            return await purge_read(database.sessions, dias, now=now)
        finally:
            await database.dispose()

    return asyncio.run(run())


def test_limpeza_apaga_so_os_lidos_ha_mais_de_30_dias(app, users, db, tipo) -> None:
    agora = datetime.now(UTC)
    uid = users["administrator"]["id"]
    velho_lido = _aviso(
        db, uid, tipo, "lido 31 dias", agora - timedelta(days=60), lido=agora - timedelta(days=31)
    )
    recente_lido = _aviso(
        db, uid, tipo, "lido 29 dias", agora - timedelta(days=60), lido=agora - timedelta(days=29)
    )
    velho_nao_lido = _aviso(db, uid, tipo, "nunca lido", agora - timedelta(days=900))

    assert _limpar(app, 30, _iso(agora)) >= 1
    restantes = {r["id"] for r in db.q("SELECT id FROM notifications WHERE kind = ?", tipo)}
    assert restantes == {recente_lido, velho_nao_lido}
    assert velho_lido not in restantes

    # Uma rodada a mais nao apaga nada deste tipo; com 28 dias, o lido ha 29 vai embora.
    _limpar(app, 30, _iso(agora))
    assert len(db.q("SELECT id FROM notifications WHERE kind = ?", tipo)) == 2
    _limpar(app, 28, _iso(agora))
    restantes = {r["id"] for r in db.q("SELECT id FROM notifications WHERE kind = ?", tipo)}
    assert restantes == {velho_nao_lido}


def test_prazo_e_intervalo_da_limpeza_vem_do_ambiente(monkeypatch) -> None:
    from backend.app.config import Settings

    assert Settings().read_notice_days == 30
    assert Settings().notice_purge_interval_s == 3600
    monkeypatch.setenv("NAGARE_AVISOS_LIDOS_DIAS", "45")
    monkeypatch.setenv("NAGARE_AVISOS_LIMPEZA_INTERVALO", "600")
    assert Settings().read_notice_days == 45
    assert Settings().notice_purge_interval_s == 600
