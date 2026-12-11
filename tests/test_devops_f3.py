"""Integracao DevOps, F3 (NGK-135, plano-integracao-devops §6, DVO-09 a DVO-13, 09/12/2026).

Entrega e DORA: o lead time do cliente dividido em fases pelos eventos (com as colunas de
reserva), as cinco DORA com o aviso de amostra pequena, lote e janela de publicacao, deploy
nao e liberacao, notas de versao por deploy e a previsao ate producao.

O cenario do teste principal foi conferido a mao (as contas estao nos comentarios), como
pede o "pronto quando" da F3.
"""

from __future__ import annotations

import uuid
from collections.abc import Iterator
from datetime import UTC, datetime, timedelta
from typing import Any

import pytest

from test_devops_f1 import coluna, enviar, evento, mover

API = "/api/v1"
DIA = timedelta(days=1)


@pytest.fixture()
def master(auth) -> dict[str, str]:
    return auth("master")


@pytest.fixture()
def quadro(client, master) -> Iterator[dict[str, Any]]:
    """``simple``: Backlog -> In Progress (compromisso) -> Review (fila) -> Done."""
    body = {"name": f"F3 {uuid.uuid4().hex[:8]}", "kind": "operational", "template": "simple"}
    response = client.post(f"{API}/boards", json=body, headers=master)
    assert response.status_code == 201, response.text
    board = response.json()
    yield board
    client.delete(f"{API}/boards/{board['id']}?hard=true", headers=master)


@pytest.fixture()
def integracao(client, master) -> Iterator[dict[str, Any]]:
    body = {"name": f"f3 {uuid.uuid4().hex[:8]}", "source": "generic"}
    response = client.post(f"{API}/integrations", json=body, headers=master)
    assert response.status_code == 201, response.text
    created = response.json()
    yield created
    client.delete(f"{API}/integrations/{created['integration']['id']}", headers=master)


@pytest.fixture()
def ambientes(client, master) -> Iterator[dict[str, str]]:
    sufixo = uuid.uuid4().hex[:6]
    criados: dict[str, str] = {}
    for posicao, (nome, producao) in enumerate((("hml", False), ("prod", True))):
        chave = f"{nome}-{sufixo}"
        body = {"key": chave, "name": nome.upper(), "position": 200 + posicao}
        response = client.post(
            f"{API}/environments", json={**body, "is_production": producao}, headers=master
        )
        assert response.status_code == 201, response.text
        criados[nome] = chave
        criados[f"{nome}_id"] = response.json()["id"]
    yield criados
    for nome in ("hml", "prod"):
        client.delete(f"{API}/environments/{criados[f'{nome}_id']}", headers=master)


def iso(moment: datetime) -> str:
    return moment.strftime("%Y-%m-%dT%H:%M:%SZ")


def quando(evt: dict[str, Any], moment: datetime) -> dict[str, Any]:
    evt["time"] = iso(moment)
    return evt


def cartao(client, headers, board, titulo: str, **extra: Any) -> dict[str, Any]:
    body = {"board_id": board["id"], "column_id": coluna(board, "Backlog"), "title": titulo}
    response = client.post(f"{API}/cards", json={**body, **extra}, headers=headers)
    assert response.status_code == 201, response.text
    return response.json()


def entregar(client, headers, board, card, db, datas: dict[str, datetime]) -> None:
    """Leva o cartao ate Done e troca as datas pelas do cenario (a API grava "agora")."""
    for nome in ("In Progress", "Review", "Done"):
        response = mover(client, headers, card, board, nome)
        assert response.status_code == 200, response.text
    for nome, moment in datas.items():
        db.ex(
            "UPDATE card_movements SET moved_at = ? WHERE card_id = ? AND to_column_id = ?",
            iso(moment),
            card["id"],
            coluna(board, nome),
        )
    db.ex(
        "UPDATE cards SET created_at = ?, opened_at = ?, committed_at = ?, delivered_at = ? "
        "WHERE id = ?",
        iso(datas["Backlog"]),
        iso(datas["Backlog"]),
        iso(datas["In Progress"]),
        iso(datas["Done"]),
        card["id"],
    )


def merge(key: str, moment: datetime, commit_time: datetime | None = None) -> dict[str, Any]:
    commits = [{"id": uuid.uuid4().hex[:10], "message": f"{key} feito"}]
    if commit_time is not None:
        commits[0]["timestamp"] = iso(commit_time)
    content = {"_id": uuid.uuid4().hex[:10], "title": f"{key} pronto", "commits": commits}
    return quando(evento("dev.cdevents.change.merged.0.2.0", content), moment)


def pr_aberto(key: str, moment: datetime) -> dict[str, Any]:
    content = {"_id": "7", "number": "7", "title": f"{key} comeco", "repository": "org/app"}
    return quando(evento("dev.cdevents.change.created.0.2.0", content), moment)


def deploy(
    keys: str, env: str, moment: datetime, versao: str, outcome: str = "success"
) -> dict[str, Any]:
    tipo = (
        "dev.cdevents.service.rolledback.0.2.0"
        if outcome == "rolledback"
        else "dev.cdevents.service.deployed.0.2.0"
    )
    content = {
        "_id": "app",
        "environment": {"id": env},
        "artifactId": versao,
        "outcome": None if outcome == "rolledback" else outcome,
    }
    return quando(evento(tipo, content, nagarecardkeys=keys), moment)


def flag(key: str, env: str, moment: datetime, percentage: float = 100) -> dict[str, Any]:
    content = {
        "_id": f"flag-{key.lower()}",
        "flag": f"flag-{key.lower()}",
        "environment": env,
        "percentage": percentage,
    }
    return quando(
        evento("dev.nagare.ext.feature.released.0.2.0", content, nagarecardkeys=key), moment
    )


def kpi(painel: dict[str, Any], chave: str) -> dict[str, Any]:
    return next(k for k in painel["dora"]["kpis"] if k["key"] == chave)


def fase(painel: dict[str, Any], chave: str) -> dict[str, Any]:
    return next(f for f in painel["end_to_end"]["phases"] if f["key"] == chave)


# ---------------------------------------------------------------------------
# o cenario conferido a mao
# ---------------------------------------------------------------------------


@pytest.fixture()
def cenario(client, master, quadro, integracao, ambientes, db) -> dict[str, Any]:
    """Quatro cartoes, quatro deploys em producao (um com falha, um desfeito) e uma flag.

    T0 = 30 dias atras (dentro da janela padrao de 90 dias).

    A: criado T0, compromisso T0+2, commit T0+3, merge T0+5, hml T0+6, Done T0+7,
       prod #1 T0+8, flag liberada T0+9.
    B: criado T0+1, compromisso T0+3, PR aberto T0+4, merge T0+6, Done T0+7.5, prod #1 T0+8.
    C: criado T0+10, compromisso T0+10, commit T0+10.5, merge T0+11, prod #2 T0+12 (falhou),
       prod #3 T0+13 (bom), Done T0+13.5.
    D (defeito): criado T0+14, compromisso T0+14, merge T0+14.5 (sem hora de commit),
       prod #4 T0+15 (bom), desfeito T0+15.5, Done T0+15.2.
    """
    t0 = datetime.now(UTC).replace(microsecond=0) - 30 * DIA
    hml, prod = ambientes["hml"], ambientes["prod"]
    a = cartao(client, master, quadro, "Tela nova", release_note="Nova tela de pedidos")
    b = cartao(client, master, quadro, "Ajuste do filtro")
    c = cartao(client, master, quadro, "Relatorio mensal")
    d = cartao(client, master, quadro, "Erro no total", value_area="defect")
    datas = {
        a["id"]: (0, 2, 4, 7),
        b["id"]: (1, 3, 5, 7.5),
        c["id"]: (10, 10, 11, 13.5),
        d["id"]: (14, 14, 14.5, 15.2),
    }
    for card in (a, b, c, d):
        criado, compromisso, revisao, feito = datas[card["id"]]
        entregar(
            client,
            master,
            quadro,
            card,
            db,
            {
                "Backlog": t0 + criado * DIA,
                "In Progress": t0 + compromisso * DIA,
                "Review": t0 + revisao * DIA,
                "Done": t0 + feito * DIA,
            },
        )
    eventos = [
        merge(a["key"], t0 + 5 * DIA, commit_time=t0 + 3 * DIA),
        pr_aberto(b["key"], t0 + 4 * DIA),
        merge(b["key"], t0 + 6 * DIA),
        deploy(a["key"], hml, t0 + 6 * DIA, "1.0.0-rc"),
        deploy(f"{a['key']},{b['key']}", prod, t0 + 8 * DIA, "1.0.0"),
        flag(a["key"], prod, t0 + 9 * DIA),
        merge(c["key"], t0 + 11 * DIA, commit_time=t0 + 10.5 * DIA),
        deploy(c["key"], prod, t0 + 12 * DIA, "1.1.0", outcome="failure"),
        deploy(c["key"], prod, t0 + 13 * DIA, "1.1.1"),
        merge(d["key"], t0 + 14.5 * DIA),
        deploy(d["key"], prod, t0 + 15 * DIA, "1.2.0"),
        deploy(d["key"], prod, t0 + 15.5 * DIA, "1.2.0", outcome="rolledback"),
    ]
    response = enviar(client, integracao, *eventos)
    assert response.status_code == 202, response.text
    assert all(r["result"] == "accepted" for r in response.json()["results"]), response.text
    return {"t0": t0, "a": a, "b": b, "c": c, "d": d}


def test_dora_bate_com_a_conta_a_mao(client, master, quadro, cenario) -> None:
    painel = client.get(f"{API}/boards/{quadro['id']}/metrics/delivery", headers=master)
    assert painel.status_code == 200, painel.text
    p = painel.json()

    # Frequencia: 3 deploys bons (#1, #3, #4) em 90 dias = 3 / 90 * 7 por semana.
    freq = kpi(p, "deployment_frequency")
    assert freq["count"] == 3
    assert freq["value"] == pytest.approx(3 / 90 * 7, abs=0.01)
    assert freq["level"] in ("medium", "low") and freq["low_confidence"] is True

    # Lead time de mudanca: A 5 d (commit T0+3 -> prod T0+8), B 4 d (PR T0+4 -> T0+8),
    # C 2,5 d (commit T0+10,5 -> prod bom T0+13), D 0,5 d (merge T0+14,5 -> T0+15).
    # Mediana de [0,5; 2,5; 4; 5] = 3,25 d.
    lead = kpi(p, "change_lead_time")
    assert lead["value"] == pytest.approx(3.25, abs=0.01)
    assert lead["sample_size"] == 4
    assert lead["starts"] == {"commit": 2, "pr": 1, "merge": 1}
    assert lead["level"] == "high"

    # Falha: mudancas = #1, #2 (falhou), #3, #4 (desfeito) = 4; falharam #2 e #4 = 50%.
    falha = kpi(p, "change_failure_rate")
    assert falha["value"] == pytest.approx(50.0)
    assert falha["by_reason"] == {"failure": 1, "rolledback": 1, "rework": 0, "incident": 0}
    assert falha["level"] == "low"

    # Recuperacao: #2 -> #3 = 24 h; #4 -> o rollback = 12 h; mediana 18 h.
    rec = kpi(p, "recovery_time")
    assert rec["value"] == pytest.approx(18.0, abs=0.01)
    assert rec["level"] == "high"

    # Retrabalho de deploy: so o #4 leva um defeito = 1 / 4.
    retrabalho = kpi(p, "deployment_rework_rate")
    assert retrabalho["value"] == pytest.approx(25.0)
    assert retrabalho["level"] is None


def test_ponta_a_ponta_por_fase(client, master, quadro, cenario) -> None:
    p = client.get(f"{API}/boards/{quadro['id']}/metrics/delivery", headers=master).json()
    e2e = p["end_to_end"]
    assert e2e["delivered"] == 4 and e2e["in_production"] == 4
    # A: descoberta 2, construcao 3 (T0+2 -> merge T0+5), espera 1 (-> hml T0+6),
    #    validacao 2 (-> prod T0+8), liberacao 1 (-> flag T0+9); total 9.
    # B: 2, 3, 2 (merge T0+6 -> prod, sem hml), 0, 0; total 7.
    # C: 0, 1, 2 (merge T0+11 -> prod bom T0+13), 0, 0; total 3.
    # D: 0, 0,5, 0,5, 0, 0; total 1.
    assert fase(p, "discovery")["p50"] == pytest.approx(1.0)
    assert fase(p, "build")["p50"] == pytest.approx(2.0)
    assert fase(p, "wait")["p50"] == pytest.approx(1.5)
    assert fase(p, "release")["mean"] == pytest.approx(0.25)
    assert e2e["total"]["p50"] == pytest.approx(5.0)
    assert e2e["total"]["low_confidence"] is True
    tipos = {t["key"]: t for t in p["by_type"]}
    assert tipos["feature"]["count"] == 3 and tipos["defect"]["count"] == 1
    assert tipos["defect"]["p50"] == pytest.approx(1.0)


def test_lote_e_liberacao(client, master, quadro, cenario) -> None:
    p = client.get(f"{API}/boards/{quadro['id']}/metrics/delivery", headers=master).json()
    lote = {row["version"]: row["cards"] for row in p["batch"]["rows"]}
    assert lote == {"1.0.0": 2, "1.1.1": 1, "1.2.0": 1}
    assert p["batch"]["wait_column"]["name"] == "Review"
    # Espera em Review: A 3 d (T0+4 -> T0+7), B 2,5, C 2,5, D 0,7.
    esperas = {row["key"]: row["days"] for row in p["batch"]["waits"]}
    assert esperas[cenario["a"]["key"]] == pytest.approx(3.0)
    rel = p["release"]
    assert [r["key"] for r in rel["released"]] == [cenario["a"]["key"]]
    assert rel["released"][0]["days"] == pytest.approx(1.0)
    falhou = next(row for row in p["deployments"] if row["version"] == "1.1.0")
    assert falhou["failed"] is True and falhou["failure_reason"] == "failure"


def test_aba_entrega_tem_as_duas_datas(client, master, cenario) -> None:
    t0 = cenario["t0"]
    entrega = client.get(f"{API}/cards/{cenario['a']['id']}/delivery", headers=master).json()
    datas = entrega["dates"]
    assert datas["production_at"] == iso(t0 + 8 * DIA)
    assert datas["released_at"] == iso(t0 + 9 * DIA)
    assert datas["deploy_to_release_days"] == pytest.approx(1.0)
    assert datas["change_lead_time_days"] == pytest.approx(5.0)


def test_rollout_parcial_nao_libera(client, master, quadro, integracao, ambientes, db) -> None:
    t0 = datetime.now(UTC).replace(microsecond=0) - 5 * DIA
    card = cartao(client, master, quadro, "Flag parcial")
    entregar(
        client,
        master,
        quadro,
        card,
        db,
        {"Backlog": t0, "In Progress": t0 + DIA, "Review": t0 + 2 * DIA, "Done": t0 + 3 * DIA},
    )
    eventos = [
        deploy(card["key"], ambientes["prod"], t0 + 3 * DIA, "2.0.0"),
        flag(card["key"], ambientes["prod"], t0 + 4 * DIA, percentage=10),
    ]
    assert enviar(client, integracao, *eventos).status_code == 202
    entrega = client.get(f"{API}/cards/{card['id']}/delivery", headers=master).json()
    assert entrega["dates"]["released_at"] is None
    assert entrega["dates"]["flag_state"] == "partial"
    p = client.get(f"{API}/boards/{quadro['id']}/metrics/delivery", headers=master).json()
    assert [r["key"] for r in p["release"]["waiting"]] == [card["key"]]


def test_fases_pelas_colunas_sem_eventos(client, master, quadro, db) -> None:
    """Sem merge nem deploy: construcao ate entrar na espera (Review), e a validacao ate a
    entrega (o quadro simples nao tem coluna de verificacao depois da espera)."""
    t0 = datetime.now(UTC).replace(microsecond=0) - 10 * DIA
    card = cartao(client, master, quadro, "Sem esteira")
    entregar(
        client,
        master,
        quadro,
        card,
        db,
        {"Backlog": t0, "In Progress": t0 + DIA, "Review": t0 + 3 * DIA, "Done": t0 + 4 * DIA},
    )
    p = client.get(f"{API}/boards/{quadro['id']}/metrics/delivery", headers=master).json()
    assert fase(p, "discovery")["p50"] == pytest.approx(1.0)
    assert fase(p, "build")["p50"] == pytest.approx(2.0)
    assert fase(p, "build")["from_events"] == 0
    assert fase(p, "wait")["p50"] == pytest.approx(1.0)
    assert p["end_to_end"]["total"]["p50"] == pytest.approx(4.0)
    assert p["end_to_end"]["in_production"] == 0


def test_devolucao_depois_do_deploy_e_falha(client, master, quadro, integracao, ambientes, db):
    """DV37: deploy bom seguido de devolucao de um cartao dele conta como falha."""
    liga = client.patch(f"{API}/boards/{quadro['id']}", json={"allow_rework": True}, headers=master)
    assert liga.status_code == 200, liga.text
    t0 = datetime.now(UTC).replace(microsecond=0) - 3 * DIA
    card = cartao(client, master, quadro, "Volta depois")
    for nome in ("In Progress", "Review"):
        assert mover(client, master, card, quadro, nome).status_code == 200
    assert (
        enviar(client, integracao, deploy(card["key"], ambientes["prod"], t0, "3.0.0")).status_code
        == 202
    )
    volta = mover(
        client,
        master,
        card,
        quadro,
        "In Progress",
        rework_category="defect",
        rework_reason="quebrou na producao",
    )
    assert volta.status_code == 200, volta.text
    p = client.get(f"{API}/boards/{quadro['id']}/metrics/delivery", headers=master).json()
    falha = kpi(p, "change_failure_rate")
    assert falha["by_reason"]["rework"] == 1


# ---------------------------------------------------------------------------
# notas de versao (DVO-12)
# ---------------------------------------------------------------------------


def test_notas_de_versao_do_deploy(client, master, quadro, cenario, integracao) -> None:
    lista = client.get(f"{API}/deployments?result=success&limit=200", headers=master).json()
    primeiro = next(
        d for d in lista["items"] if d["version"] == "1.0.0" and cenario["a"]["key"] in d["cards"]
    )
    notas = client.get(f"{API}/deployments/{primeiro['id']}/release-notes", headers=master)
    assert notas.status_code == 200, notas.text
    md = notas.json()["markdown"]
    assert f"**{cenario['a']['key']}** Nova tela de pedidos" in md
    assert f"**{cenario['b']['key']}** Ajuste do filtro" in md
    assert "## Feature" in md
    # Pela CLI: o token da integracao (readiness:read) e o Markdown puro.
    token = {"Authorization": f"Bearer {integracao['token']}"}
    texto = client.get(
        f"{API}/deployments/{primeiro['id']}/release-notes?format=markdown", headers=token
    )
    assert texto.status_code == 200 and texto.headers["content-type"].startswith("text/markdown")
    assert texto.text == md


def test_data_das_notas_no_fuso_do_workspace() -> None:
    """Deploy às 23:00 de São Paulo é daquele dia, não do seguinte em UTC."""
    from zoneinfo import ZoneInfo

    from backend.app.flow import delivery as engine

    deploy = {"service": "app", "version": "1.0", "deployed_at": "2026-12-03T02:00:00Z"}
    cards = [{"key": "NGK-1", "title": "Tela", "value_area": "feature"}]
    sp = engine.release_notes(
        deploy, cards, type_names={}, projects={}, zone=ZoneInfo("America/Sao_Paulo")
    )
    assert " · 2026-12-02 · " in sp["markdown"]
    utc = engine.release_notes(deploy, cards, type_names={}, projects={})
    assert " · 2026-12-03 · " in utc["markdown"]


def test_nota_de_versao_editavel_no_cartao(client, master, quadro) -> None:
    card = cartao(client, master, quadro, "Com nota")
    mudou = client.patch(
        f"{API}/cards/{card['id']}", json={"release_note": "Agora exporta CSV"}, headers=master
    )
    assert mudou.status_code == 200, mudou.text
    assert client.get(f"{API}/cards/{card['id']}", headers=master).json()["release_note"] == (
        "Agora exporta CSV"
    )


# ---------------------------------------------------------------------------
# previsao ate producao (DVO-13), regra de liberacao e flag
# ---------------------------------------------------------------------------


def test_previsao_ate_producao_soma_a_publicacao(client, master, quadro, cenario) -> None:
    base = f"{API}/boards/{quadro['id']}/metrics/forecast?question=when&backlog_size=3"
    sem = client.get(base, headers=master).json()
    com = client.get(base + "&to_production=true", headers=master).json()
    assert "production" not in sem
    prod = com["production"]
    # Atrasos entrega -> producao (ou liberacao): A 2 d (Done T0+7 -> flag T0+9),
    # B 0,5, C 0 (prod antes do Done), D 0.
    assert prod["publication"]["sample_size"] == 4
    assert prod["publication"]["p50"] == pytest.approx(0.25)
    p85_semanas = next(level for level in com["levels"] if level["confidence"] == 85)
    p85_prod = next(level for level in prod["levels"] if level["confidence"] == 85)
    assert p85_prod["days"] >= p85_semanas["days"]


def test_regra_da_entrega_pela_liberacao(client, master, quadro, integracao, ambientes) -> None:
    body = {
        "trigger": "feature_released",
        "column_id": coluna(quadro, "Done"),
        "mode": "auto",
        "environment_key": ambientes["prod"],
    }
    regra = client.post(f"{API}/boards/{quadro['id']}/event-rules", json=body, headers=master)
    assert regra.status_code == 201, regra.text
    card = cartao(client, master, quadro, "Liberar")
    for nome in ("In Progress", "Review"):
        assert mover(client, master, card, quadro, nome).status_code == 200
    agora = datetime.now(UTC).replace(microsecond=0)
    parcial = enviar(client, integracao, flag(card["key"], ambientes["prod"], agora, 20))
    assert parcial.json()["results"][0]["moved"] == []
    total = enviar(client, integracao, flag(card["key"], ambientes["prod"], agora, 100))
    assert total.json()["results"][0]["moved"], total.text
    assert client.get(f"{API}/cards/{card['id']}", headers=master).json()["column_name"] == "Done"


def test_flag_desligada_nos_produtos(client, master) -> None:
    sozinho = client.get(f"{API}/flags/effective", headers=master).json()
    assert sozinho["devops_delivery_metrics"] is True
    produto = {**master, "X-Produto": "sr-gj"}
    assert (
        client.get(f"{API}/flags/effective", headers=produto).json()["devops_delivery_metrics"]
        is False
    )
