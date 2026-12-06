"""WIP como sinal, trava por produto e volta como retrabalho (NGK-132, F0 DevOps, 06/12/2026).

Decisoes DV4-DV6 do Paulo (plano da integracao DevOps, secao 5) e as respostas dele de 06/12:

- ``wip_policy = signal`` (padrao): passar do WIP passa e sinaliza — a marca ``over_wip`` no
  cartao, a linha no historico, ``wip_breaches``/``wip_override`` no movimento (REP-13) e o
  sino uma vez por episodio, para master, administradores e o responsavel (nunca quem moveu);
- ``block``: o 409 de antes (os testes antigos rodam com a fixture ``wip_block``);
- ``allow_rework``: a volta vira devolucao com categoria e motivo, por quem pode mover; o
  cartao entregue nao volta; desligado, a regra de antes;
- metricas sem distorcao: lead time e idade desde o primeiro compromisso, CFD sem descer, taxa
  de devolucao, REP-14 pela devolucao, aviso de SLE desde o compromisso.
"""

from __future__ import annotations

import uuid
from collections.abc import Iterator
from datetime import UTC, datetime, timedelta
from typing import Any

import pytest

from sqlhelper import Database

API = "/api/v1"


@pytest.fixture()
def master(auth) -> dict[str, str]:
    return auth("master")


@pytest.fixture()
def quadro(client, master) -> Iterator[dict[str, Any]]:
    """``simple_delivery``: Backlog → In Progress (compromisso) → Review → Done."""
    body = {"name": f"F0 {uuid.uuid4().hex[:8]}", "kind": "operational", "template": "simple"}
    response = client.post(f"{API}/boards", json=body, headers=master)
    assert response.status_code == 201, response.text
    board = response.json()
    yield board
    client.delete(f"{API}/boards/{board['id']}?hard=true", headers=master)


def coluna(board: dict[str, Any], nome: str) -> str:
    return next(c["id"] for c in board["columns"] if c["name"] == nome)


def novo(client, headers, board, nome="Backlog", **extra) -> dict[str, Any]:
    body = {"board_id": board["id"], "column_id": coluna(board, nome), "title": "F0", **extra}
    response = client.post(f"{API}/cards", json=body, headers=headers)
    assert response.status_code == 201, response.text
    return response.json()


def mover(client, headers, card, board, nome, **extra):
    return client.post(
        f"{API}/cards/{card['id']}/move",
        json={"to_column_id": coluna(board, nome), **extra},
        headers=headers,
    )


def limite(client, headers, board, nome, maximo) -> None:
    response = client.patch(
        f"{API}/columns/{coluna(board, nome)}", json={"wip_max": maximo}, headers=headers
    )
    assert response.status_code == 200, response.text


def liberar_volta(client, headers, board, ligado=True) -> None:
    response = client.patch(
        f"{API}/boards/{board['id']}", json={"allow_rework": ligado}, headers=headers
    )
    assert response.status_code == 200, response.text
    assert response.json()["allow_rework"] is ligado


_ANTERIORES: set[str] = set()


@pytest.fixture(autouse=True)
def _ignorar_anteriores(client, auth) -> None:
    _ANTERIORES.clear()
    for papel in ("master", "administrator", "editor", "viewer"):
        response = client.get(f"{API}/notifications?limit=100", headers=auth(papel))
        _ANTERIORES.update(a["id"] for a in response.json()["items"])


def avisos_wip(client, headers, board) -> list[dict[str, Any]]:
    response = client.get(f"{API}/notifications?limit=100", headers=headers)
    assert response.status_code == 200, response.text
    return [
        a
        for a in response.json()["items"]
        if a["kind"] == "wip_exceeded" and a["id"] not in _ANTERIORES
    ]


def visao(client, headers, board) -> dict[str, Any]:
    response = client.get(f"{API}/boards/{board['id']}/view", headers=headers)
    assert response.status_code == 200, response.text
    return response.json()


# ------------------------------------------------------------------ DV4: WIP como sinal


def test_o_padrao_e_signal(client, master, quadro) -> None:
    assert client.get(f"{API}/workspace", headers=master).json()["wip_policy"] == "signal"
    assert visao(client, master, quadro)["board"]["wip_policy"] == "signal"
    assert quadro["allow_rework"] is False, "a volta nasce desligada"


def test_acima_do_wip_da_coluna_passa_e_sinaliza(client, master, quadro, db: Database) -> None:
    limite(client, master, quadro, "In Progress", 1)
    a, b = novo(client, master, quadro, title="A"), novo(client, master, quadro, title="B")
    assert mover(client, master, a, quadro, "In Progress").status_code == 200

    passou = mover(client, master, b, quadro, "In Progress")
    assert passou.status_code == 200, passou.text
    body = passou.json()
    assert body["wip_override"] is True
    assert [(x["scope"], x["count"], x["max"]) for x in body["wip_breaches"]] == [("column", 2, 1)]
    assert any("let through and signalled" in w for w in body["warnings"])

    cartoes = {c["id"]: c for c in visao(client, master, quadro)["cards"]}
    assert cartoes[b["id"]]["over_wip"] is True, "a marca no cartao que entrou acima"
    assert cartoes[a["id"]]["over_wip"] is False, "quem ja estava nao ganha a marca"
    estado = visao(client, master, quadro)["wip"]["columns"][coluna(quadro, "In Progress")]
    assert estado["state"] == "over", "o cabecalho da coluna em alerta"

    linha = db.q1("SELECT * FROM card_events WHERE card_id = ? AND field = 'wip_exceeded'", b["id"])
    assert linha is not None and linha["old_value"] == "column"
    assert linha["new_value"] == "In Progress (2/1)"
    movimento = db.q1(
        "SELECT * FROM card_movements WHERE card_id = ? AND to_column_id = ?",
        b["id"],
        coluna(quadro, "In Progress"),
    )
    assert movimento["wip_override"] in (True, 1)

    # Quando a coluna volta ao limite, a marca some (o cartao continua la).
    assert mover(client, master, a, quadro, "Review").status_code == 200
    cartoes = {c["id"]: c for c in visao(client, master, quadro)["cards"]}
    assert cartoes[b["id"]]["over_wip"] is False


def test_grupo_e_fluxo_tambem_so_sinalizam(client, master, quadro) -> None:
    grupo = quadro["groups"][0]["id"]
    assert (
        client.patch(
            f"{API}/groups/{grupo}", json={"wip_min": 0, "wip_max": 1}, headers=master
        ).status_code
        == 200
    )
    assert (
        client.patch(
            f"{API}/boards/{quadro['id']}", json={"wip_min": 0, "wip_max": 1}, headers=master
        ).status_code
        == 200
    )
    a, b = novo(client, master, quadro), novo(client, master, quadro)
    assert mover(client, master, a, quadro, "In Progress").status_code == 200
    passou = mover(client, master, b, quadro, "Review")
    assert passou.status_code == 200, passou.text
    assert {x["scope"] for x in passou.json()["wip_breaches"]} == {"group", "flow"}


def test_criar_e_desarquivar_acima_do_wip_tambem_marcam(client, master, quadro) -> None:
    limite(client, master, quadro, "In Progress", 1)
    novo(client, master, quadro, "In Progress")
    criado = novo(client, master, quadro, "In Progress", title="Acima")
    assert criado["over_wip"] is True


def test_o_sino_avisa_uma_vez_por_episodio(client, auth, master, users, quadro) -> None:
    limite(client, master, quadro, "In Progress", 1)
    editor = users["editor"]
    cartoes = [novo(client, master, quadro, assignee_id=editor["id"]) for _ in range(4)]
    a, b, c, d = cartoes
    assert mover(client, master, a, quadro, "In Progress").status_code == 200
    assert avisos_wip(client, auth("administrator"), quadro) == [], "no limite nao avisa"

    assert mover(client, master, b, quadro, "In Progress").status_code == 200  # 2/1
    adm = avisos_wip(client, auth("administrator"), quadro)
    assert len(adm) == 1
    assert adm[0]["title"] == "In Progress is over its WIP limit (2/1)"
    assert adm[0]["link"] == f"/card/{b['key']}"
    assert len(avisos_wip(client, auth("editor"), quadro)) == 1, "o responsavel tambem"
    assert avisos_wip(client, master, quadro) == [], "quem moveu nao se avisa"

    assert mover(client, master, c, quadro, "In Progress").status_code == 200  # 3/1
    assert len(avisos_wip(client, auth("administrator"), quadro)) == 1, "mesmo episodio"

    for card in (b, c):
        assert mover(client, master, card, quadro, "Review").status_code == 200  # volta a 1/1
    assert mover(client, master, d, quadro, "In Progress").status_code == 200  # 2/1 de novo
    assert len(avisos_wip(client, auth("administrator"), quadro)) == 2, "episodio novo"


def test_o_aviso_sai_na_lingua_de_quem_recebe(client, auth, master, users, quadro) -> None:
    editor = auth("editor")
    assert client.patch(f"{API}/auth/me", json={"locale": "pt-BR"}, headers=editor).status_code
    try:
        limite(client, master, quadro, "In Progress", 1)
        a = novo(client, master, quadro)
        b = novo(client, master, quadro, assignee_id=users["editor"]["id"])
        mover(client, master, a, quadro, "In Progress")
        mover(client, master, b, quadro, "In Progress")
        recebido = avisos_wip(client, editor, quadro)
        assert recebido[0]["title"] == "In Progress passou do WIP (2/1)"
    finally:
        client.patch(f"{API}/auth/me", json={"locale": None}, headers=editor)


# ------------------------------------------------------------------ DV5: trava por produto


@pytest.mark.usefixtures("wip_block")
def test_block_recusa_como_antes(client, master, quadro) -> None:
    assert visao(client, master, quadro)["board"]["wip_policy"] == "block"
    limite(client, master, quadro, "In Progress", 1)
    a, b = novo(client, master, quadro), novo(client, master, quadro)
    assert mover(client, master, a, quadro, "In Progress").status_code == 200
    recusado = mover(client, master, b, quadro, "In Progress")
    assert recusado.status_code == 409
    assert recusado.json()["error"]["code"] == "wip_limit_exceeded"

    urgente = novo(client, master, quadro, service_class="expedite")
    passou = mover(client, master, urgente, quadro, "In Progress")
    assert passou.status_code == 200, "o urgente passa pela coluna cheia"
    assert passou.json()["wip_override"] is True


def test_politica_invalida_e_recusada_e_so_master_ou_admin_troca(client, auth) -> None:
    errada = client.patch(
        f"{API}/workspace", json={"wip_policy": "sometimes"}, headers=auth("master")
    )
    assert errada.status_code == 422
    editor = client.patch(f"{API}/workspace", json={"wip_policy": "block"}, headers=auth("editor"))
    assert editor.status_code == 403


def test_politica_do_produto_sobre_a_do_workspace(app, db: Database) -> None:
    """D46: o produto da Pampufa com a propria politica; sem ela, vale a do workspace."""
    import asyncio

    from backend.app.db import Database as AppDatabase
    from backend.app.settings import wip_policy

    db.ex(
        "INSERT INTO product_settings (product_id, flags, wip_policy, updated_at) "
        "VALUES ('sr-teste-f0', '{}', 'block', '2026-12-06T00:00:00Z')"
    )
    try:

        async def run() -> tuple[str, str, str]:
            database = AppDatabase(app.state.database.url)
            try:
                async with database.sessions() as s:
                    return (
                        await wip_policy(s, "sr-teste-f0"),
                        await wip_policy(s, "sr-sem-config"),
                        await wip_policy(s, "nagare"),
                    )
            finally:
                await database.dispose()

        assert asyncio.run(run()) == ("block", "signal", "signal")
    finally:
        db.ex("DELETE FROM product_settings WHERE product_id = 'sr-teste-f0'")


# ------------------------------------------------------------------ DV6: volta como retrabalho


def test_sem_liberar_a_volta_vale_a_regra_de_antes(client, auth, master, quadro) -> None:
    card = novo(client, master, quadro)
    assert mover(client, master, card, quadro, "Review").status_code == 200
    recusado = mover(client, auth("editor"), card, quadro, "In Progress")
    assert recusado.status_code == 409
    assert recusado.json()["error"]["code"] == "backward_move_blocked"
    assert recusado.json()["error"]["details"]["allow_rework"] is False
    com_motivo = mover(
        client,
        master,
        card,
        quadro,
        "In Progress",
        rework_category="defect",
        rework_reason="Quebrou",
    )
    assert com_motivo.status_code == 409
    assert com_motivo.json()["error"]["code"] == "rework_not_allowed"
    forcado = mover(client, master, card, quadro, "In Progress", force=True)
    assert forcado.status_code == 200, "o force do master continua"
    assert forcado.json()["is_rework"] is False


def test_volta_liberada_registra_a_devolucao(client, auth, master, quadro, db: Database) -> None:
    liberar_volta(client, master, quadro)
    editor = auth("editor")
    card = novo(client, master, quadro)
    assert mover(client, editor, card, quadro, "Review").status_code == 200

    sem_motivo = mover(client, editor, card, quadro, "In Progress")
    assert sem_motivo.status_code == 400
    assert sem_motivo.json()["error"]["code"] == "rework_reason_required"
    assert "defect" in sem_motivo.json()["error"]["details"]["categories"]

    devolvido = mover(
        client,
        editor,
        card,
        quadro,
        "In Progress",
        rework_category="acceptance_not_met",
        rework_reason="  O botao nao salva  ",
    )
    assert devolvido.status_code == 200, devolvido.text
    body = devolvido.json()
    assert body["is_rework"] is True and body["is_backward"] is True
    assert body["movement"]["rework_category"] == "acceptance_not_met"
    assert body["movement"]["rework_reason"] == "O botao nao salva"

    evento = db.q1("SELECT * FROM card_events WHERE card_id = ? AND field = 'rework'", card["id"])
    assert evento["old_value"] == "acceptance_not_met"
    assert evento["new_value"] == "O botao nao salva"
    assert (
        db.q1(
            "SELECT * FROM card_events WHERE card_id = ? AND field = 'backward_override'",
            card["id"],
        )
        is None
    ), "a devolucao e a politica do quadro, nao uma excecao"

    historico = client.get(f"{API}/cards/{card['id']}/history", headers=editor).json()
    assert any(m.get("rework_reason") == "O botao nao salva" for m in historico["movements"])

    para_frente = mover(
        client, editor, card, quadro, "Review", rework_category="defect", rework_reason="x"
    )
    assert para_frente.status_code == 400
    assert para_frente.json()["error"]["code"] == "rework_not_backward"


def test_cartao_entregue_nao_volta(client, master, quadro) -> None:
    liberar_volta(client, master, quadro)
    card = novo(client, master, quadro)
    assert mover(client, master, card, quadro, "Done").status_code == 200
    recusado = mover(
        client, master, card, quadro, "Review", rework_category="defect", rework_reason="Bug"
    )
    assert recusado.status_code == 409
    assert recusado.json()["error"]["code"] == "rework_after_delivery"


def test_leitor_nao_devolve(client, auth, master, quadro) -> None:
    liberar_volta(client, master, quadro)
    card = novo(client, master, quadro)
    assert mover(client, master, card, quadro, "Review").status_code == 200
    recusado = mover(
        client,
        auth("viewer"),
        card,
        quadro,
        "In Progress",
        rework_category="defect",
        rework_reason="Bug",
    )
    assert recusado.status_code == 403


def test_ligar_a_volta_vai_para_o_rep13(client, master, quadro, db: Database) -> None:
    liberar_volta(client, master, quadro)
    liberar_volta(client, master, quadro, ligado=False)
    linhas = db.q(
        "SELECT * FROM wip_limit_changes WHERE board_id = ? AND field = 'allow_rework' "
        "ORDER BY changed_at, id",
        quadro["id"],
    )
    assert [(r["old_value"], r["new_value"]) for r in linhas] == [(0, 1), (1, 0)]
    hoje = datetime.now(UTC).date().isoformat()
    doc = client.get(
        f"{API}/reports/policy_exceptions",
        params={"board_id": quadro["id"], "period": "custom", "from": hoje, "to": hoje},
        headers=master,
    )
    assert doc.status_code == 200, doc.text
    secao = next(s for s in doc.json()["sections"] if s["id"] == "wip_changes")
    tabela = next(b for b in secao["blocks"] if b["type"] == "table")
    assert {r["change"] for r in tabela["rows"]} == {"off → on", "on → off"}


# ------------------------------------------------------------------ metricas sem distorcao


def _instante(base: datetime, dias: float) -> str:
    return (base + timedelta(days=dias)).strftime("%Y-%m-%dT%H:%M:%SZ")


def _devolvido_duas_vezes(client, master, quadro, db: Database, *, entregar: bool):
    """Backlog → In Progress → Review → (devolve) In Progress → Review → (devolve) In Progress
    → Review [→ Done], com as datas reescritas em dias a partir de 20 dias atras."""
    liberar_volta(client, master, quadro)
    card = novo(client, master, quadro, title="Devolvido duas vezes")
    passos = [
        ("In Progress", {}),
        ("Review", {}),
        ("In Progress", {"rework_category": "defect", "rework_reason": "Erro no calculo"}),
        ("Review", {}),
        ("In Progress", {"rework_category": "acceptance_not_met", "rework_reason": "Falta X"}),
        ("Review", {}),
    ]
    if entregar:
        passos.append(("Done", {}))
    for nome, extra in passos:
        response = mover(client, master, card, quadro, nome, **extra)
        assert response.status_code == 200, response.text

    movimentos = db.q(
        "SELECT id, moved_at FROM card_movements WHERE card_id = ? ORDER BY moved_at, id",
        card["id"],
    )
    primeiro_compromisso = movimentos[1]["moved_at"]
    fresh = db.q1("SELECT committed_at, delivered_at FROM cards WHERE id = ?", card["id"])
    assert fresh["committed_at"] == primeiro_compromisso, "o compromisso nao e reescrito na volta"

    base = datetime.now(UTC).replace(microsecond=0) - timedelta(days=20)
    dias = [0, 1, 3, 4, 6, 7, 9, 11][: len(movimentos)]
    anterior = None
    for row, dia in zip(movimentos, dias, strict=True):
        segundos = None if anterior is None else int((dia - anterior) * 86400)
        db.ex(
            "UPDATE card_movements SET moved_at = ?, seconds_in_from_column = ? WHERE id = ?",
            _instante(base, dia),
            segundos,
            row["id"],
        )
        anterior = dia
    db.ex(
        "UPDATE cards SET created_at = ?, opened_at = ?, committed_at = ?, delivered_at = ? "
        "WHERE id = ?",
        _instante(base, 0),
        _instante(base, 0),
        _instante(base, 1),
        _instante(base, 11) if entregar else None,
        card["id"],
    )
    return card, base


def test_lead_time_tempo_por_coluna_e_cfd_com_duas_devolucoes(
    client, master, quadro, db: Database
) -> None:
    card, base = _devolvido_duas_vezes(client, master, quadro, db, entregar=True)

    detalhe = client.get(f"{API}/cards/{card['id']}", headers=master).json()
    assert detalhe["flow"]["system_lead_time_days"] == pytest.approx(10, abs=0.01), (
        "do primeiro compromisso (dia 1) a entrega (dia 11)"
    )
    por_coluna: dict[str, float] = {}
    for intervalo in detalhe["intervals"]:
        nome = intervalo.get("column_name")
        por_coluna[nome] = por_coluna.get(nome, 0.0) + float(intervalo.get("seconds") or 0)
    # Soma das passagens: In Progress 1→3, 4→6 e 7→9; Review 3→4, 6→7 e 9→11.
    assert por_coluna["In Progress"] / 86400 == pytest.approx(2 + 2 + 2, abs=0.01)
    assert por_coluna["Review"] / 86400 == pytest.approx(1 + 1 + 2, abs=0.01)

    params = {"from": _instante(base, -1)[:10], "to": datetime.now(UTC).date().isoformat()}
    cfd = client.get(f"{API}/boards/{quadro['id']}/metrics/cfd", params=params, headers=master)
    assert cfd.status_code == 200, cfd.text
    for serie in cfd.json()["series"]:
        acumulado = [p["cumulative"] for p in serie["points"]]
        assert acumulado == sorted(acumulado), f"a curva de {serie['label']} nao desce"

    taxa = client.get(
        f"{API}/boards/{quadro['id']}/metrics/rework", params=params, headers=master
    ).json()
    assert (taxa["delivered"], taxa["delivered_with_rework"], taxa["rate_pct"]) == (1, 1, 100.0)
    assert taxa["reworks"] == 2
    assert [(o["column"], o["count"]) for o in taxa["by_origin"]] == [("Review", 2)]
    assert {c["category"]: c["count"] for c in taxa["by_category"]} == {
        "defect": 1,
        "acceptance_not_met": 1,
    }
    assert taxa["cards"][0]["count"] == 2 and taxa["cards"][0]["last_reason"] == "Falta X"

    resumo = client.get(
        f"{API}/boards/{quadro['id']}/metrics/summary", params=params, headers=master
    ).json()
    assert resumo["metrics"]["rework_rate"]["value"] == 100.0
    assert resumo["metrics"]["system_lead_time"]["value"] == pytest.approx(10, abs=0.01)

    doc = client.get(
        f"{API}/reports/homologation_acceptance",
        params={"board_id": quadro["id"], "period": "custom", **params},
        headers=master,
    ).json()
    linhas = next(b for b in next(s for s in doc["sections"] if s["id"] == "cards")["blocks"])
    linha = next(r for r in linhas["rows"] if r["card"]["key"] == card["key"])
    assert linha["situation"] == "accepted"
    assert "Erro no calculo" in linha["returns"] and "Falta X" in linha["returns"]
    kpis = next(b for b in doc["sections"][0]["blocks"] if b["type"] == "kpis")
    assert next(k for k in kpis["items"] if k["key"] == "returned")["value"] == 1


def test_idade_do_cartao_devolvido_desde_o_primeiro_compromisso(
    client, master, quadro, db: Database
) -> None:
    card, base = _devolvido_duas_vezes(client, master, quadro, db, entregar=False)
    detalhe = client.get(f"{API}/cards/{card['id']}", headers=master).json()
    esperado = (datetime.now(UTC) - (base + timedelta(days=1))).total_seconds() / 86400
    assert detalhe["aging_days"] == pytest.approx(esperado, abs=0.05)
    assert detalhe["sle"]["started_at"] == _instante(base, 1)

    params = {"from": _instante(base, -1)[:10], "to": datetime.now(UTC).date().isoformat()}
    envelhecimento = client.get(
        f"{API}/boards/{quadro['id']}/metrics/aging", params=params, headers=master
    ).json()
    pontos = [
        p
        for serie in envelhecimento["series"]
        for p in serie["points"]
        if p.get("card_id") == card["id"] or p.get("key") == card["key"]
    ]
    assert pontos, envelhecimento["series"]
    assert pontos[0]["y"] == pytest.approx(esperado, abs=0.05)


def test_aviso_de_sle_conta_do_compromisso(client, app, auth, master, users, quadro, db) -> None:
    """NGK-132 (Paulo, 06/12/2026): o aviso conta do primeiro compromisso, nao da criacao."""
    import asyncio

    from backend.app.avisos import check_sle
    from backend.app.db import Database as AppDatabase

    assert (
        client.patch(
            f"{API}/boards/{quadro['id']}", json={"sle_days": 7}, headers=master
        ).status_code
        == 200
    )
    card = novo(client, master, quadro, assignee_id=users["editor"]["id"])
    assert mover(client, master, card, quadro, "In Progress").status_code == 200
    agora = datetime.now(UTC).replace(microsecond=0)
    db.ex(
        "UPDATE cards SET created_at = ?, committed_at = ? WHERE id = ?",
        _instante(agora, -30),
        _instante(agora, -3),
        card["id"],
    )

    def rodada(now: str) -> int:
        async def run() -> int:
            database = AppDatabase(app.state.database.url)
            try:
                return await check_sle(database.sessions, now=now)
            finally:
                await database.dispose()

        return asyncio.run(run())

    rodada(_instante(agora, 0))
    assert db.q1("SELECT * FROM card_sle_notices WHERE card_id = ?", card["id"]) is None, (
        "criado ha 30 dias, comprometido ha 3: dentro do SLE"
    )
    rodada(_instante(agora, 5))
    assert db.q1("SELECT * FROM card_sle_notices WHERE card_id = ?", card["id"]) is not None
