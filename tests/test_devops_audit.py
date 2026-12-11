"""Integracao DevOps, F5: a trilha de mudanca para auditoria (NGK-137, DVO-16, 11/12/2026).

Respostas do Paulo (11/12/2026): livro so de acrescimo com hash encadeado por produto,
gravado na hora e selado segundos depois; o relatorio REP-17 por periodo ou por deploy,
com CSV, Excel, JSON e impressao, e a conferencia da cadeia; quem le e master,
administradores e quem tem a marca de auditor; a cadeia quebrada aparece, entra na propria
cadeia e avisa no sino, sem corrigir nada.
"""

from __future__ import annotations

import asyncio
import hashlib
import json
import uuid
from collections.abc import Iterator
from datetime import UTC, datetime
from typing import Any

import pytest
from backend.app.devops import audit

from test_devops_f1 import coluna, enviar, evento, mover

API = "/api/v1"


@pytest.fixture()
def master(auth) -> dict[str, str]:
    return auth("master")


@pytest.fixture()
def quadro(client, master) -> Iterator[dict[str, Any]]:
    """``simple``: Backlog -> In Progress -> Review -> Done (ponto de entrega)."""
    body = {"name": f"Aud {uuid.uuid4().hex[:8]}", "kind": "operational", "template": "simple"}
    response = client.post(f"{API}/boards", json=body, headers=master)
    assert response.status_code == 201, response.text
    board = response.json()
    yield board
    client.delete(f"{API}/boards/{board['id']}?hard=true", headers=master)


@pytest.fixture()
def integracao(client, master) -> Iterator[dict[str, Any]]:
    body = {"name": f"aud {uuid.uuid4().hex[:8]}", "source": "generic"}
    response = client.post(f"{API}/integrations", json=body, headers=master)
    assert response.status_code == 201, response.text
    created = response.json()
    yield created
    client.delete(f"{API}/integrations/{created['integration']['id']}", headers=master)


@pytest.fixture()
def ambiente(client, master) -> Iterator[str]:
    chave = f"prod-{uuid.uuid4().hex[:6]}"
    body = {"key": chave, "name": "Prod", "position": 200, "is_production": True}
    response = client.post(f"{API}/environments", json=body, headers=master)
    assert response.status_code == 201, response.text
    yield chave
    client.delete(f"{API}/environments/{response.json()['id']}", headers=master)


def cartao(client, headers, board, titulo: str) -> dict[str, Any]:
    body = {"board_id": board["id"], "column_id": coluna(board, "Backlog"), "title": titulo}
    response = client.post(f"{API}/cards", json=body, headers=headers)
    assert response.status_code == 201, response.text
    return response.json()


def mudanca(client, master, integracao, quadro, ambiente, titulo: str) -> tuple[dict, dict]:
    """Uma mudanca inteira: commit, aprovacao, merge, pipeline, deploy e aceite."""
    card = cartao(client, master, quadro, titulo)
    key = card["key"]
    for nome in ("In Progress", "Review"):
        assert mover(client, master, card, quadro, nome).status_code == 200
    eventos = [
        evento(
            "dev.nagare.ext.branch.pushed.0.2.0",
            {
                "_id": f"feature/{key}",
                "branch": f"feature/{key}",
                "repository": "org/app",
                "commits": [{"id": "a1b2c3d", "message": f"{key} faz a coisa"}],
            },
            nagareactor="dev@example.com",
        ),
        evento(
            "dev.cdevents.change.reviewed.0.2.0",
            {"_id": "77", "number": "77", "title": f"{key} pronto", "state": "approved"},
            nagareactor="revisora@example.com",
        ),
        evento(
            "dev.cdevents.change.merged.0.2.0",
            {"_id": "77", "number": "77", "title": f"{key} pronto", "target_branch": "main"},
        ),
        evento(
            "dev.cdevents.pipelinerun.finished.0.2.0",
            {"_id": "ci-9", "pipelineName": "ci", "outcome": "success"},
            nagarecardkeys=key,
        ),
        evento(
            "dev.cdevents.service.deployed.0.2.0",
            {
                "_id": "app",
                "environment": {"id": ambiente},
                "artifactId": "2.0.0",
                "commit": "a1b2c3d",
                "outcome": "success",
            },
            nagarecardkeys=key,
            nagareactor="esteira@example.com",
        ),
    ]
    response = enviar(client, integracao, *eventos)
    assert response.status_code in (200, 202), response.text
    assert mover(client, master, card, quadro, "Done").status_code == 200
    return card, eventos[-1]


def conferir(client, headers) -> dict[str, Any]:
    response = client.post(f"{API}/audit/check", headers=headers)
    assert response.status_code == 200, response.text
    return response.json()


def relatorio(client, headers, quadro, **extra: str) -> dict[str, Any]:
    hoje = datetime.now(UTC).date().isoformat()
    params = {"period": "custom", "from": hoje, "to": hoje, "board_id": quadro["id"], **extra}
    response = client.get(f"{API}/reports/change_audit", params=params, headers=headers)
    assert response.status_code == 200, response.text
    return response.json()


def linhas(documento: dict[str, Any]) -> list[dict[str, Any]]:
    secao = next(s for s in documento["sections"] if s["id"] == "trail")
    return secao["blocks"][0]["rows"]


# ---------------------------------------------------------------------------


def test_o_hash_e_o_do_algoritmo_publicado() -> None:
    entry = {
        "product_id": "nagare",
        "kind": "move",
        "ref_id": "m1",
        "occurred_at": "2026-12-11T10:00:00Z",
        "recorded_at": "2026-12-11T10:00:01Z",
        "card_ids": ["c1"],
        "actor": "Ana <ana@example.com>",
        "content": {"b": 1, "a": "ç"},
    }
    corpo = json.dumps(
        {"v": 1, "seq": 1, **entry}, sort_keys=True, ensure_ascii=False, separators=(",", ":")
    )
    esperado = hashlib.sha256(("0" * 64 + "\n" + corpo).encode()).hexdigest()
    assert audit.entry_hash(audit.GENESIS, entry, 1) == esperado
    # qualquer mudanca no conteudo muda o hash
    assert audit.entry_hash(audit.GENESIS, {**entry, "actor": "Bia"}, 1) != esperado


def test_a_trilha_de_uma_mudanca_do_commit_ao_aceite(
    client, master, integracao, quadro, ambiente
) -> None:
    card, _deploy = mudanca(client, master, integracao, quadro, ambiente, "Trilha inteira")
    check = conferir(client, master)
    assert check["ok"] is True, check["problems"]
    assert check["pending"] == 0

    doc = relatorio(client, master, quadro)
    assert doc["code"] == "REP-17"
    passos = [r["step"] for r in linhas(doc) if r["card"]["key"] == card["key"]]
    for passo in ("Commits", "Approval", "Merge", "Pipeline", "Deploy", "Acceptance"):
        assert passo in passos, passos
    aprovacao = next(r for r in linhas(doc) if r["step"] == "Approval")
    assert aprovacao["who"] == "revisora@example.com"
    deploy = next(r for r in linhas(doc) if r["step"] == "Deploy")
    assert deploy["who"] == "esteira@example.com"
    assert ambiente in deploy["where"]
    aceite = next(r for r in linhas(doc) if r["step"] == "Acceptance")
    assert "Done" in aceite["what"]

    # o JSON traz as entradas do livro: da para refazer cada hash fora do Nagare
    response = client.get(
        f"{API}/reports/change_audit/export",
        params={
            "format": "json",
            "period": "custom",
            "board_id": quadro["id"],
            "from": datetime.now(UTC).date().isoformat(),
            "to": datetime.now(UTC).date().isoformat(),
        },
        headers=master,
    )
    assert response.status_code == 200, response.text
    assert response.headers["content-type"].startswith("application/json")
    exportado = response.json()
    entradas = exportado["ledger"]["entries"]
    assert entradas
    for e in entradas:
        assert audit.entry_hash(e["prev_hash"], e, e["seq"]) == e["hash"]

    # as entradas pela API, em ordem da cadeia, cada uma seguindo a anterior
    response = client.get(f"{API}/audit/entries", params={"limit": 5000}, headers=master)
    itens = response.json()["items"]
    anterior = audit.GENESIS
    for e in itens:
        assert e["prev_hash"] == anterior
        anterior = e["hash"]


def test_por_deploy_so_os_cartoes_dele(client, master, integracao, quadro, ambiente) -> None:
    um, _ = mudanca(client, master, integracao, quadro, ambiente, "Primeiro")
    outro, _ = mudanca(client, master, integracao, quadro, ambiente, "Segundo")
    conferir(client, master)
    entradas = client.get(
        f"{API}/audit/entries", params={"card_id": um["id"]}, headers=master
    ).json()["items"]
    deploy_id = next(e["ref_id"] for e in entradas if e["kind"] == "deployment")
    doc = relatorio(client, master, quadro, deployment_id=deploy_id)
    chaves = {r["card"]["key"] for r in linhas(doc)}
    assert um["key"] in chaves and outro["key"] not in chaves
    response = client.get(
        f"{API}/reports/change_audit",
        params={"period": "week", "board_id": quadro["id"], "deployment_id": "nao-existe"},
        headers=master,
    )
    assert response.status_code == 404


def test_cadeia_adulterada_aparece_entra_na_cadeia_e_avisa(
    client, master, integracao, quadro, ambiente, db
) -> None:
    mudanca(client, master, integracao, quadro, ambiente, "Vai ser adulterado")
    assert conferir(client, master)["ok"] is True
    alvo = db.q1(
        "SELECT seq, content FROM audit_entries WHERE product_id = 'nagare' AND kind = 'move' "
        "ORDER BY seq DESC LIMIT 1"
    )
    seq, original = alvo["seq"], alvo["content"]
    contar = "SELECT COUNT(*) FROM notifications WHERE kind = 'audit_chain_broken'"
    avisos_antes = db.scalar(contar)
    try:
        adulterado = json.loads(original) if isinstance(original, str) else dict(original)
        adulterado["accepted"] = not adulterado.get("accepted")
        db.ex(
            "UPDATE audit_entries SET content = ? WHERE product_id = 'nagare' AND seq = ?",
            json.dumps(adulterado),
            seq,
        )
        check = conferir(client, master)
        assert check["ok"] is False
        assert {"seq": seq, "reason": "edited"}.items() <= check["problems"][0].items()
        quebras = db.q(
            "SELECT content FROM audit_entries WHERE kind = 'chain_broken' AND seq IS NOT NULL"
        )
        assert quebras
        avisos = db.scalar(contar)
        assert avisos > avisos_antes
        # a mesma quebra nao vira outro fato nem outro aviso
        conferir(client, master)
        assert db.scalar(contar) == avisos
        doc = relatorio(client, master, quadro)
        notas = [b["text"] for b in doc["sections"][0]["blocks"] if b["type"] == "note"]
        assert any(str(seq) in n for n in notas)
        estado = client.get(f"{API}/audit/chain", headers=master).json()
        assert estado["check_ok"] is False and estado["broken_seq"] == seq
    finally:
        db.ex(
            "UPDATE audit_entries SET content = ? WHERE product_id = 'nagare' AND seq = ?",
            original if isinstance(original, str) else json.dumps(original),
            seq,
        )
    assert conferir(client, master)["ok"] is True


def test_entrada_apagada_aparece_como_faltando(client, master, db) -> None:
    assert conferir(client, master)["ok"] is True
    colunas = (
        "id, product_id, seq, kind, ref_id, occurred_at, recorded_at, card_ids, actor, "
        "content, prev_hash, hash"
    )
    linha = db.q1(
        f"SELECT {colunas} FROM audit_entries WHERE product_id = 'nagare' "
        "AND seq IS NOT NULL ORDER BY seq DESC LIMIT 1 OFFSET 2"
    )
    db.ex("DELETE FROM audit_entries WHERE id = ?", linha["id"])
    try:
        check = conferir(client, master)
        motivos = {p["reason"] for p in check["problems"]}
        assert "missing" in motivos
    finally:
        db.ex(
            f"INSERT INTO audit_entries ({colunas}) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            *linha.values(),
        )
    assert conferir(client, master)["ok"] is True


def test_quem_le_a_trilha(client, auth) -> None:
    master, viewer, editor = auth("master"), auth("viewer"), auth("editor")
    assert client.get(f"{API}/audit/chain", headers=viewer).status_code == 403
    modelos = client.get(f"{API}/reports/templates", headers=viewer).json()["items"]
    rep17 = next(m for m in modelos if m["id"] == "change_audit")
    assert rep17["available"] is False and rep17["auditor_only"] is True
    eu = client.get(f"{API}/auth/me", headers=viewer).json()
    pessoa = eu.get("user", eu)
    # o editor nao marca ninguem; master e administradores marcam
    response = client.patch(
        f"{API}/users/{pessoa['id']}", json={"is_auditor": True}, headers=editor
    )
    assert response.status_code == 403
    response = client.patch(
        f"{API}/users/{pessoa['id']}", json={"is_auditor": True}, headers=master
    )
    assert response.status_code == 200 and response.json()["is_auditor"] is True
    try:
        assert client.get(f"{API}/audit/chain", headers=viewer).status_code == 200
        modelos = client.get(f"{API}/reports/templates", headers=viewer).json()["items"]
        assert next(m for m in modelos if m["id"] == "change_audit")["available"] is True
    finally:
        client.patch(f"{API}/users/{pessoa['id']}", json={"is_auditor": False}, headers=master)
    assert client.get(f"{API}/audit/chain", headers=viewer).status_code == 403
    # a trilha e lida ao vivo: nao se emite nem se agenda
    response = client.post(
        f"{API}/reports/issued",
        json={"template": "change_audit", "period": "week"},
        headers=master,
    )
    assert response.status_code == 400


def test_ponto_de_partida_da_migracao(tmp_path) -> None:
    """O historico de antes da ng_0018 entra uma vez, depois de um ``start``, e selado."""
    from backend.app.db import Database, downgrade_sync, migrate_sync
    from backend.app.seed import seed
    from sqlalchemy import create_engine, text

    arquivo = tmp_path / "partida.db"
    url = f"sqlite+aiosqlite:///{arquivo.as_posix()}"

    async def semear() -> None:
        database = Database(url)
        try:
            async with database.sessions() as session:
                await seed(session)
        finally:
            await database.dispose()

    migrate_sync(url)
    asyncio.run(semear())
    downgrade_sync(url, "ng_0017")
    migrate_sync(url)
    engine = create_engine(f"sqlite:///{arquivo.as_posix()}")
    try:
        with engine.begin() as conn:
            start = conn.execute(
                text("SELECT seq, content FROM audit_entries WHERE kind = 'start'")
            ).all()
            assert len(start) == 1 and start[0][0] == 1
            facts = json.loads(start[0][1])["facts_before"]
            movimentos = conn.execute(
                text(
                    "SELECT COUNT(*) FROM card_movements m JOIN boards b ON b.id = m.board_id "
                    "WHERE b.kind = 'operational' AND m.source != 'simulation'"
                )
            ).scalar_one()
            assert facts >= movimentos > 0
            pendentes = conn.execute(
                text("SELECT COUNT(*) FROM audit_entries WHERE seq IS NULL")
            ).scalar_one()
            assert pendentes == 0
            result = audit.verify(conn, "nagare")
            assert result["ok"] is True and result["entries"] == facts + 1
    finally:
        engine.dispose()
