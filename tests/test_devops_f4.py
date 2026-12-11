"""Integracao DevOps, F4 (NGK-136, plano-integracao-devops §6, DVO-14, 10/12/2026).

Falha ligada a causa: o incidente vira cartao de demanda de falha (urgente, tipo falha)
no Backlog do quadro do projeto, ligado ao deploy ativo naquele ambiente; os cartoes
desse deploy sao as **mudancas recentes**, que a pessoa confirma como causa ou descarta;
a resolucao fecha a recuperacao e entra na taxa de falha de mudanca e no tempo de
recuperacao da F3, por classe e tipo. O que vira cartao e configuracao do projeto.
"""

from __future__ import annotations

import uuid
from collections.abc import Iterator
from datetime import UTC, datetime, timedelta
from typing import Any

import pytest

from test_devops_f1 import coluna, enviar, evento

API = "/api/v1"
HORA = timedelta(hours=1)


def iso(moment: datetime) -> str:
    return moment.strftime("%Y-%m-%dT%H:%M:%SZ")


@pytest.fixture()
def master(auth) -> dict[str, str]:
    return auth("master")


@pytest.fixture()
def quadro(client, master) -> Iterator[dict[str, Any]]:
    """``simple``: Backlog -> In Progress (compromisso) -> Review -> Done."""
    body = {"name": f"F4 {uuid.uuid4().hex[:8]}", "kind": "operational", "template": "simple"}
    response = client.post(f"{API}/boards", json=body, headers=master)
    assert response.status_code == 201, response.text
    board = response.json()
    yield board
    client.delete(f"{API}/boards/{board['id']}?hard=true", headers=master)


@pytest.fixture()
def projeto(client, master, quadro) -> Iterator[dict[str, Any]]:
    """Um projeto padrao do produto, com o quadro do teste para os cartoes de falha."""
    chave = "F" + uuid.uuid4().hex[:5].upper()
    response = client.post(
        f"{API}/projects", json={"name": f"Projeto {chave}", "key": chave}, headers=master
    )
    assert response.status_code == 201, response.text
    project = response.json()
    ajuste = client.put(
        f"{API}/devops/project-settings/{project['id']}",
        json={"is_default": True, "failure_board_id": quadro["id"]},
        headers=master,
    )
    assert ajuste.status_code == 200, ajuste.text
    yield project
    client.put(
        f"{API}/devops/project-settings/{project['id']}", json={"is_default": False}, headers=master
    )


@pytest.fixture()
def integracao(client, master) -> Iterator[dict[str, Any]]:
    body = {"name": f"f4 {uuid.uuid4().hex[:8]}", "source": "generic"}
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
        body = {"key": chave, "name": nome.upper(), "position": 300 + posicao}
        response = client.post(
            f"{API}/environments", json={**body, "is_production": producao}, headers=master
        )
        assert response.status_code == 201, response.text
        criados[nome] = chave
        criados[f"{nome}_id"] = response.json()["id"]
    yield criados
    for nome in ("hml", "prod"):
        client.delete(f"{API}/environments/{criados[f'{nome}_id']}", headers=master)


def cartao(client, headers, board, projeto, titulo: str, **extra: Any) -> dict[str, Any]:
    body = {
        "board_id": board["id"],
        "column_id": coluna(board, "Backlog"),
        "title": titulo,
        "project_id": projeto["id"],
    }
    response = client.post(f"{API}/cards", json={**body, **extra}, headers=headers)
    assert response.status_code == 201, response.text
    return response.json()


def deploy(env: str, chaves: list[str], moment: datetime, versao: str = "v1") -> dict[str, Any]:
    content = {"_id": "app", "environment": {"id": env}, "artifactId": versao}
    evt = evento("dev.cdevents.service.deployed.0.2.0", content, nagarecardkeys=",".join(chaves))
    evt["time"] = iso(moment)
    return evt


def incidente(
    etapa: str,
    sujeito: str,
    moment: datetime,
    env: str | None = None,
    severidade: str = "critical",
    titulo: str = "API fora do ar",
) -> dict[str, Any]:
    content: dict[str, Any] = {"_id": sujeito, "title": titulo, "severity": severidade}
    if env:
        content["environment"] = {"id": env}
    evt = evento(f"dev.cdevents.incident.{etapa}.0.2.0", content)
    evt["time"] = iso(moment)
    return evt


def do_incidente(client, headers, sujeito: str) -> dict[str, Any]:
    itens = client.get(f"{API}/incidents", headers=headers).json()["items"]
    return next(item for item in itens if item["external_id"] == sujeito)


def test_incidente_vira_cartao_ligado_ao_deploy_com_as_mudancas_recentes(
    client, master, quadro, projeto, integracao, ambientes
) -> None:
    base = datetime.now(UTC).replace(microsecond=0) - timedelta(days=2)
    a = cartao(client, master, quadro, projeto, "Checkout novo")
    b = cartao(client, master, quadro, projeto, "Cupom")
    feito = enviar(client, integracao, deploy(ambientes["prod"], [a["key"], b["key"]], base))
    assert feito.status_code == 202, feito.text

    sujeito = f"pd-{uuid.uuid4().hex[:6]}"
    resposta = enviar(
        client, integracao, incidente("detected", sujeito, base + HORA, ambientes["prod"])
    )
    assert resposta.status_code == 202, resposta.text

    item = do_incidente(client, master, sujeito)
    assert item["state"] == "open"
    assert item["severity"] == "critical"
    assert item["deployment"]["environment"] == ambientes["prod"]
    assert item["deployment"]["is_production"] is True
    assert {c["card_key"]: c["state"] for c in item["changes"]} == {
        a["key"]: "recent",
        b["key"]: "recent",
    }
    assert item["counts_as_failure"] is True
    falha = client.get(f"{API}/cards/{item['card']['id']}", headers=master).json()
    assert falha["service_class"] == "expedite"
    assert falha["demand_type"] == "failure"
    assert falha["column_id"] == coluna(quadro, "Backlog")
    assert falha["project_id"] == projeto["id"]
    assert falha["key"].startswith(projeto["key"] + "-")
    assert "API fora do ar" in falha["title"]

    # A aba Entrega do cartao de falha mostra o incidente; a da mudanca, onde ela aparece.
    entrega = client.get(f"{API}/cards/{falha['id']}/delivery", headers=master).json()
    assert entrega["incident"]["id"] == item["id"]
    da_mudanca = client.get(f"{API}/cards/{a['id']}/delivery", headers=master).json()
    assert [i["id"] for i in da_mudanca["recent_change_of"]] == [item["id"]]
    assert any(link["kind"] == "incident" for link in da_mudanca["links"])

    # A pessoa confirma A e descarta B; o historico de A registra.
    url = f"{API}/incidents/{item['id']}/changes"
    assert client.post(
        f"{url}/{a['id']}", json={"decision": "confirmed"}, headers=master
    ).is_success
    decidido = client.post(f"{url}/{b['id']}", json={"decision": "dismissed"}, headers=master)
    assert decidido.status_code == 200, decidido.text
    estados = {c["card_key"]: c["state"] for c in decidido.json()["changes"]}
    assert estados == {a["key"]: "confirmed", b["key"]: "dismissed"}
    assert decidido.json()["counts_as_failure"] is True
    historico = client.get(f"{API}/cards/{a['id']}/history", headers=master).json()
    assert any(
        (linha.get("field") == "incident_cause") for linha in historico.get("events", historico)
    )

    # Resolvido na ferramenta: fecha a recuperacao e propoe a entrega.
    resolvido = enviar(
        client, integracao, incidente("resolved", sujeito, base + 3 * HORA, ambientes["prod"])
    )
    assert resolvido.status_code == 202, resolvido.text
    item = do_incidente(client, master, sujeito)
    assert item["state"] == "resolved"
    assert item["recovery_hours"] == pytest.approx(2.0)
    propostas = client.get(f"{API}/cards/{falha['id']}/proposals", headers=master).json()
    assert [p["to_column_name"] for p in propostas] == ["Done"]

    # Na F3: falha de mudanca por incidente, recuperacao de 2 h, por classe e tipo.
    janela = {"from": iso(base - HORA), "to": iso(base + 4 * HORA)}
    painel = client.get(
        f"{API}/boards/{quadro['id']}/metrics/delivery", params=janela, headers=master
    ).json()
    kpis = {k["key"]: k for k in painel["dora"]["kpis"]}
    falhas = kpis["change_failure_rate"]
    assert falhas["value"] == pytest.approx(100.0)
    assert falhas["by_reason"]["incident"] == 1
    assert falhas["by_class"][0]["key"] == "standard"
    assert falhas["by_class"][0]["failed"] == 1
    assert falhas["by_type"][0]["rate"] == pytest.approx(100.0)
    assert kpis["recovery_time"]["value"] == pytest.approx(2.0)
    demanda = painel["failure_demand"]
    assert demanda["incidents"] == 1
    assert demanda["confirmed_cause"] == 1
    assert demanda["recovery_hours"] == pytest.approx(2.0)

    # REP-16 leva a falha de mudanca por classe e tipo e os incidentes.
    relatorio = client.get(
        f"{API}/reports/delivery_dora",
        params={
            "board_id": quadro["id"],
            "period": "custom",
            "from": (base - timedelta(days=1)).date().isoformat(),
            "to": datetime.now(UTC).date().isoformat(),
        },
        headers=master,
    )
    assert relatorio.status_code == 200, relatorio.text
    secoes = {s["id"]: s for s in relatorio.json()["sections"]}
    assert "change_failure" in secoes
    tabelas = [b for b in secoes["change_failure"]["blocks"] if b.get("type") == "table"]
    assert tabelas and tabelas[0]["rows"][0]["failed"] == 1


def test_descartar_todas_as_mudancas_tira_a_falha_da_conta(
    client, master, quadro, projeto, integracao, ambientes
) -> None:
    base = datetime.now(UTC).replace(microsecond=0) - timedelta(days=1)
    a = cartao(client, master, quadro, projeto, "Busca")
    enviar(client, integracao, deploy(ambientes["prod"], [a["key"]], base))
    sujeito = f"og-{uuid.uuid4().hex[:6]}"
    enviar(client, integracao, incidente("detected", sujeito, base + HORA, ambientes["prod"]))
    item = do_incidente(client, master, sujeito)
    resposta = client.post(
        f"{API}/incidents/{item['id']}/changes/{a['id']}",
        json={"decision": "dismissed"},
        headers=master,
    )
    assert resposta.json()["counts_as_failure"] is False
    janela = {"from": iso(base - HORA), "to": iso(base + 2 * HORA)}
    painel = client.get(
        f"{API}/boards/{quadro['id']}/metrics/delivery", params=janela, headers=master
    ).json()
    falhas = next(k for k in painel["dora"]["kpis"] if k["key"] == "change_failure_rate")
    assert falhas["value"] == pytest.approx(0.0)

    # E voltar a "recente" devolve a falha.
    de_volta = client.post(
        f"{API}/incidents/{item['id']}/changes/{a['id']}",
        json={"decision": "recent"},
        headers=master,
    )
    assert de_volta.json()["counts_as_failure"] is True


def test_configuracao_do_projeto_decide_o_que_vira_cartao(
    client, master, quadro, projeto, integracao, ambientes
) -> None:
    agora = datetime.now(UTC).replace(microsecond=0)
    # Padrao: incidente de hml nao vira cartao (so producao ou sem ambiente).
    hml = f"hml-{uuid.uuid4().hex[:6]}"
    enviar(client, integracao, incidente("detected", hml, agora, ambientes["hml"]))
    item = do_incidente(client, master, hml)
    assert item["card"] is None
    assert item["skipped"] == "environment"

    # Sem ambiente vira cartao (padrao), no projeto padrao.
    sem = f"sem-{uuid.uuid4().hex[:6]}"
    enviar(client, integracao, incidente("detected", sem, agora, severidade="low"))
    item = do_incidente(client, master, sem)
    assert item["card"] is not None
    assert item["project_id"] == projeto["id"]

    # Severidade minima alta: o baixo so aparece.
    ajuste = client.put(
        f"{API}/devops/project-settings/{projeto['id']}",
        json={"failure_min_severity": "high", "failure_environments": [ambientes["hml"]]},
        headers=master,
    )
    assert ajuste.status_code == 200, ajuste.text
    assert ajuste.json()["failure_environments"] == [ambientes["hml"]]
    baixo = f"baixo-{uuid.uuid4().hex[:6]}"
    enviar(client, integracao, incidente("detected", baixo, agora, ambientes["hml"], "low"))
    assert do_incidente(client, master, baixo)["skipped"] == "severity"
    alto = f"alto-{uuid.uuid4().hex[:6]}"
    enviar(client, integracao, incidente("detected", alto, agora, ambientes["hml"], "P2"))
    item = do_incidente(client, master, alto)
    assert item["severity"] == "high"
    assert item["card"] is not None

    # Ambiente desconhecido e recusado; editor nao muda a configuracao.
    ruim = client.put(
        f"{API}/devops/project-settings/{projeto['id']}",
        json={"failure_environments": ["nao-existe"]},
        headers=master,
    )
    assert ruim.status_code == 400
    assert ruim.json()["error"]["code"] == "environment_unknown"


def test_configuracao_listada_com_padroes(client, master, projeto, auth) -> None:
    lista = client.get(f"{API}/devops/project-settings", headers=master).json()
    assert lista["default_project_id"] == projeto["id"]
    meu = next(item for item in lista["items"] if item["project_id"] == projeto["id"])
    assert meu["security_map"]["critical"] == {
        "service_class": "expedite",
        "days": 2,
        "card": True,
    }
    assert meu["security_map"]["low"]["card"] is False
    editor = auth("editor")
    negado = client.put(
        f"{API}/devops/project-settings/{projeto['id']}", json={"is_default": True}, headers=editor
    )
    assert negado.status_code == 403


def test_repeticao_e_resolucao_fora_de_ordem(
    client, master, quadro, projeto, integracao, ambientes
) -> None:
    agora = datetime.now(UTC).replace(microsecond=0)
    sujeito = f"rep-{uuid.uuid4().hex[:6]}"
    enviar(client, integracao, incidente("detected", sujeito, agora, ambientes["prod"], "medium"))
    enviar(client, integracao, incidente("detected", sujeito, agora + HORA, ambientes["prod"]))
    itens = [
        i
        for i in client.get(f"{API}/incidents", headers=master).json()["items"]
        if i["external_id"] == sujeito
    ]
    assert len(itens) == 1
    assert itens[0]["severity"] == "critical"  # piorou: fica a pior

    # Resolvido sem nunca ter sido avisado: so registra.
    so = f"so-{uuid.uuid4().hex[:6]}"
    enviar(client, integracao, incidente("resolved", so, agora, ambientes["prod"]))
    item = do_incidente(client, master, so)
    assert item["state"] == "resolved"
    assert item["card"] is None


# ---------------------------------------------------------------------------
# ng_0016: sobe, desce e sobe de novo
# ---------------------------------------------------------------------------


def test_ng_0016_sobe_desce_e_sobe() -> None:
    import tempfile
    from pathlib import Path

    from backend.app.db import downgrade_sync, migrate_sync

    from sqlhelper import connect

    novas = {"devops_project_settings", "incidents", "incident_changes", "security_findings"}

    def tabelas(url: str) -> set[str]:
        db = connect(url)
        try:
            return {r["name"] for r in db.q("SELECT name FROM sqlite_master WHERE type='table'")}
        finally:
            db.close()

    with tempfile.TemporaryDirectory() as pasta:
        url = f"sqlite+aiosqlite:///{(Path(pasta) / 'ida-e-volta.db').as_posix()}"
        migrate_sync(url, "ng_0016")
        assert novas <= tabelas(url)
        downgrade_sync(url, "ng_0015")
        assert not novas & tabelas(url)
        migrate_sync(url, "head")
        assert novas <= tabelas(url)
