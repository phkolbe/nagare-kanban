"""Integracao DevOps, F1 (NGK-133, plano-integracao-devops §4, 06/12/2026).

O Nagare recebe eventos (CloudEvents/CDEvents, webhooks nativos), liga-os aos cartoes pela
chave, mostra a entrega (ambientes, vinculos, linha do tempo), propoe ou faz movimentos pelas
regras do quadro (sempre sob as regras de sempre: WIP, so para frente, devolucao so proposta),
responde a prontidao e publica os proprios eventos para assinaturas (webhook e chat).
"""

from __future__ import annotations

import asyncio
import base64
import hashlib
import hmac
import json
import time
import uuid
from collections.abc import Iterator
from datetime import UTC, datetime
from typing import Any

import httpx
import pytest

from sqlhelper import Database

API = "/api/v1"


# ---------------------------------------------------------------------------
# helpers
# ---------------------------------------------------------------------------


@pytest.fixture()
def master(auth) -> dict[str, str]:
    return auth("master")


@pytest.fixture()
def quadro(client, master) -> Iterator[dict[str, Any]]:
    """``simple_delivery``: Backlog → In Progress (compromisso) → Review (fila) → Done."""
    body = {"name": f"F1 {uuid.uuid4().hex[:8]}", "kind": "operational", "template": "simple"}
    response = client.post(f"{API}/boards", json=body, headers=master)
    assert response.status_code == 201, response.text
    board = response.json()
    yield board
    client.delete(f"{API}/boards/{board['id']}?hard=true", headers=master)


@pytest.fixture()
def integracao(client, master) -> Iterator[dict[str, Any]]:
    """Uma integracao generica com os dois escopos: ``{integration, token, secret}``."""
    body = {"name": f"teste {uuid.uuid4().hex[:8]}", "source": "generic"}
    response = client.post(f"{API}/integrations", json=body, headers=master)
    assert response.status_code == 201, response.text
    created = response.json()
    yield created
    client.delete(f"{API}/integrations/{created['integration']['id']}", headers=master)


@pytest.fixture()
def ambientes(client, master) -> Iterator[dict[str, str]]:
    """``hml`` e ``prod`` (producao) do produto, com chaves unicas por teste."""
    sufixo = uuid.uuid4().hex[:6]
    criados: dict[str, str] = {}
    for posicao, (nome, producao) in enumerate((("hml", False), ("prod", True))):
        chave = f"{nome}-{sufixo}"
        body = {"key": chave, "name": nome.upper(), "position": 100 + posicao}
        response = client.post(
            f"{API}/environments", json={**body, "is_production": producao}, headers=master
        )
        assert response.status_code == 201, response.text
        criados[nome] = chave
        criados[f"{nome}_id"] = response.json()["id"]
    yield criados
    for nome in ("hml", "prod"):
        client.delete(f"{API}/environments/{criados[f'{nome}_id']}", headers=master)


def coluna(board: dict[str, Any], nome: str) -> str:
    return next(c["id"] for c in board["columns"] if c["name"] == nome)


def novo(client, headers, board, nome="Backlog", titulo="F1") -> dict[str, Any]:
    body = {"board_id": board["id"], "column_id": coluna(board, "Backlog"), "title": titulo}
    response = client.post(f"{API}/cards", json=body, headers=headers)
    assert response.status_code == 201, response.text
    card = response.json()
    if nome != "Backlog":
        for passo in ("In Progress", "Review", "Done"):
            moved = mover(client, headers, card, board, passo)
            assert moved.status_code == 200, moved.text
            if passo == nome:
                break
    return client.get(f"{API}/cards/{card['id']}", headers=headers).json()


def mover(client, headers, card, board, nome, **extra):
    return client.post(
        f"{API}/cards/{card['id']}/move",
        json={"to_column_id": coluna(board, nome), **extra},
        headers=headers,
    )


def onde(client, headers, card) -> str:
    return client.get(f"{API}/cards/{card['id']}", headers=headers).json()["column_name"]


def evento(tipo: str, content: dict[str, Any], **ext: Any) -> dict[str, Any]:
    return {
        "specversion": "1.0",
        "id": uuid.uuid4().hex,
        "source": "/teste/nagare-kanban",
        "type": tipo,
        "time": datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "data": {"subject": {"id": content.pop("_id", "x"), "content": content}},
        **ext,
    }


def merge(key: str, branch: str = "main") -> dict[str, Any]:
    return evento(
        "dev.cdevents.change.merged.0.2.0",
        {"_id": "12", "title": f"{key} pronto", "target_branch": branch, "number": "12"},
    )


def deploy(key: str, env: str, versao: str = "1.4.2", outcome: str = "success") -> dict[str, Any]:
    return evento(
        "dev.cdevents.service.deployed.0.2.0",
        {
            "_id": "nagare",
            "environment": {"id": env},
            "artifactId": versao,
            "commit": "abc1234def",
            "outcome": outcome,
        },
        nagarecardkeys=key,
    )


def enviar(client, integracao, *eventos, token: str | None = None):
    headers = {"Authorization": f"Bearer {token or integracao['token']}"}
    body: Any = list(eventos) if len(eventos) > 1 else eventos[0]
    return client.post(f"{API}/events", json=body, headers=headers)


def regra(client, headers, board, trigger, destino, mode="auto", **extra) -> dict[str, Any]:
    body = {"trigger": trigger, "column_id": coluna(board, destino), "mode": mode, **extra}
    response = client.post(f"{API}/boards/{board['id']}/event-rules", json=body, headers=headers)
    assert response.status_code == 201, response.text
    return response.json()


def rodar(app, corrotina) -> Any:
    """Uma rodada de fundo num banco proprio (o do TestClient vive em outro laco)."""
    from backend.app.db import Database as AppDatabase

    async def run() -> Any:
        database = AppDatabase(app.state.database.url)
        try:
            return await corrotina(database.sessions)
        finally:
            await database.dispose()

    return asyncio.run(run())


# ---------------------------------------------------------------------------
# flags and integrations
# ---------------------------------------------------------------------------


def test_flags_ligadas_no_sozinho_e_desligadas_nos_produtos(client, master) -> None:
    sozinho = client.get(f"{API}/flags/effective", headers=master).json()
    assert sozinho["devops_events"] is True and sozinho["devops_outbound"] is True
    produto = {**master, "X-Produto": "sr-gj"}
    efetivas = client.get(f"{API}/flags/effective", headers=produto).json()
    assert efetivas["devops_events"] is False and efetivas["devops_outbound"] is False
    negado = client.get(f"{API}/integrations", headers=produto)
    assert negado.status_code == 403 and negado.json()["error"]["code"] == "feature_disabled"
    negado = client.get(f"{API}/subscriptions", headers=produto)
    assert negado.status_code == 403


def test_integracao_mostra_token_e_segredo_uma_vez(client, master, integracao) -> None:
    assert integracao["token"].startswith("ngi_")
    assert integracao["secret"]
    lista = client.get(f"{API}/integrations", headers=master).json()
    minha = next(i for i in lista if i["id"] == integracao["integration"]["id"])
    assert "token" not in minha and "secret" not in minha
    assert minha["token_prefix"] == integracao["token"][:10]
    assert minha["hook_url"].endswith(f"/hooks/{minha['id']}/generic")
    assert minha["scopes"] == ["events:write", "readiness:read"]


def test_so_quem_administra_cria_integracao(client, auth) -> None:
    body = {"name": "nao pode", "source": "cli"}
    response = client.post(f"{API}/integrations", json=body, headers=auth("editor"))
    assert response.status_code == 403


def test_rotacionar_invalida_o_token_antigo(client, master, integracao, quadro) -> None:
    card = novo(client, master, quadro)
    iid = integracao["integration"]["id"]
    novo_par = client.post(f"{API}/integrations/{iid}/rotate", headers=master).json()
    assert enviar(client, integracao, merge(card["key"])).status_code == 401
    ok = enviar(client, integracao, merge(card["key"]), token=novo_par["token"])
    assert ok.status_code == 202, ok.text


# ---------------------------------------------------------------------------
# ingestion and linking
# ---------------------------------------------------------------------------


def test_evento_liga_ao_cartao_pela_chave_e_e_idempotente(
    client, master, integracao, quadro
) -> None:
    card = novo(client, master, quadro, "In Progress")
    evt = merge(card["key"])
    first = enviar(client, integracao, evt)
    assert first.status_code == 202, first.text
    result = first.json()["results"][0]
    assert result["result"] == "accepted" and result["cards"] == [card["key"]]
    again = enviar(client, integracao, evt).json()["results"][0]
    assert again["result"] == "duplicate"
    sem_chave = enviar(client, integracao, merge("ZZZ-999999")).json()["results"][0]
    assert sem_chave["result"] == "unlinked"
    ruim = enviar(client, integracao, {"specversion": "1.0", "id": "x"}).json()["results"][0]
    assert ruim["result"] == "rejected" and "source" in ruim["reason"]

    entrega = client.get(f"{API}/cards/{card['key']}/delivery", headers=master).json()
    assert [link["kind"] for link in entrega["links"]] == ["pr"]
    assert entrega["links"][0]["state"] == "merged"
    assert entrega["timeline"][0]["type"].startswith("dev.cdevents.change.merged")
    assert entrega["timeline"][0]["title"] == f"Merged #12: {card['key']} pronto"


def test_merge_sem_pr_mostra_o_commit(client, master, integracao, quadro) -> None:
    """Commit direto na main (a CLI ou um CDEvent puro): sem número de PR, o commit nomeia."""
    card = novo(client, master, quadro, "In Progress")
    sha = "14ec9b0c0ffee0123456789abcdef0123456789a"
    sem_commit = evento(
        "dev.cdevents.change.merged.0.2.0",
        {"_id": sha, "title": f"Tela nova ({card['key']})", "target_branch": "main"},
    )
    assert enviar(client, integracao, sem_commit).status_code == 202
    entrega = client.get(f"{API}/cards/{card['key']}/delivery", headers=master).json()
    assert entrega["timeline"][0]["title"] == f"Merged 14ec9b0c0f: Tela nova ({card['key']})"
    assert [link["kind"] for link in entrega["links"]] == ["commit"]


def test_lote_e_modo_binario(client, master, integracao, quadro) -> None:
    card = novo(client, master, quadro, "In Progress")
    lote = enviar(client, integracao, merge(card["key"]), merge(card["key"]))
    assert [r["result"] for r in lote.json()["results"]] == ["accepted", "accepted"]
    binario = client.post(
        f"{API}/events",
        content=json.dumps({"subject": {"id": "1", "content": {"title": card["key"]}}}),
        headers={
            "Authorization": f"Bearer {integracao['token']}",
            "Content-Type": "application/json",
            "ce-specversion": "1.0",
            "ce-id": uuid.uuid4().hex,
            "ce-source": "/teste/binario",
            "ce-type": "dev.cdevents.change.created.0.2.0",
        },
    )
    assert binario.status_code == 202, binario.text
    assert binario.json()["results"][0]["cards"] == [card["key"]]


def test_token_sem_escopo_e_corpo_grande(client, master, integracao) -> None:
    iid = integracao["integration"]["id"]
    client.patch(f"{API}/integrations/{iid}", json={"scopes": ["readiness:read"]}, headers=master)
    negado = enviar(client, integracao, merge("NGK-1"))
    assert negado.status_code == 403 and negado.json()["error"]["code"] == "insufficient_scope"
    client.patch(f"{API}/integrations/{iid}", json={"scopes": ["events:write"]}, headers=master)
    grande = client.post(
        f"{API}/events",
        content=b"[" + b" " * (1024 * 1024 + 10) + b"]",
        headers={"Authorization": f"Bearer {integracao['token']}"},
    )
    assert grande.status_code == 413


# ---------------------------------------------------------------------------
# deployments, the Delivery tab, badges, last-deployment
# ---------------------------------------------------------------------------


def test_deploy_mostra_ambiente_selo_e_ultimo_deploy(
    client, master, integracao, quadro, ambientes
) -> None:
    card = novo(client, master, quadro, "Review")
    r = enviar(client, integracao, deploy(card["key"], ambientes["hml"]))
    assert r.json()["results"][0]["result"] == "accepted", r.text

    entrega = client.get(f"{API}/cards/{card['id']}/delivery", headers=master).json()
    hml = next(e for e in entrega["environments"] if e["key"] == ambientes["hml"])
    assert hml["version"] == "1.4.2" and hml["result"] == "success" and hml["since"]
    prod = next(e for e in entrega["environments"] if e["key"] == ambientes["prod"])
    assert prod["since"] is None

    view = client.get(f"{API}/boards/{quadro['id']}/view", headers=master).json()
    mini = next(c for c in view["cards"] if c["id"] == card["id"])
    assert [e["key"] for e in mini["delivery"]["environments"]] == [ambientes["hml"]]
    detalhe = client.get(f"{API}/cards/{card['id']}", headers=master).json()
    assert detalhe["delivery"]["environments"][0]["key"] == ambientes["hml"]

    ultimo = client.get(
        f"{API}/events/last-deployment",
        params={"environment": ambientes["hml"]},
        headers={"Authorization": f"Bearer {integracao['token']}"},
    ).json()["deployment"]
    assert ultimo["commit"] == "abc1234def" and ultimo["version"] == "1.4.2"
    assert card["id"] in ultimo["cards"]


# ---------------------------------------------------------------------------
# event rules
# ---------------------------------------------------------------------------


def test_regra_automatica_move_sob_as_regras_do_quadro(client, master, integracao, quadro) -> None:
    regra(client, master, quadro, "change_merged", "Review", branch="main")
    card = novo(client, master, quadro, "In Progress")
    outro_ramo = enviar(client, integracao, merge(card["key"], branch="develop")).json()
    assert outro_ramo["results"][0]["moved"] == []
    r = enviar(client, integracao, merge(card["key"])).json()["results"][0]
    assert r["moved"] == [{"card": card["key"], "to": "Review"}]
    assert onde(client, master, card) == "Review"
    detalhe = client.get(f"{API}/cards/{card['id']}", headers=master).json()
    ultimo = detalhe["movements"][-1]
    assert ultimo["to_column_name"] == "Review" if "to_column_name" in ultimo else True


def test_regra_que_propoe_e_aceitar_com_um_clique(
    client, master, integracao, quadro, ambientes
) -> None:
    regra(
        client, master, quadro, "deployment_succeeded", "Done", "propose",
        environment_key=ambientes["prod"],
    )  # fmt: skip
    card = novo(client, master, quadro, "Review")
    r = enviar(client, integracao, deploy(card["key"], ambientes["prod"])).json()["results"][0]
    assert r["proposed"] == [{"card": card["key"], "to": "Done", "kind": "forward"}]
    assert onde(client, master, card) == "Review"

    view = client.get(f"{API}/boards/{quadro['id']}/view", headers=master).json()
    proposta = next(c for c in view["cards"] if c["id"] == card["id"])["delivery"]["proposal"]
    assert proposta["to_column_name"] == "Done" and proposta["kind"] == "forward"
    leitor = client.post(f"{API}/proposals/{proposta['id']}/accept", headers=master)
    assert leitor.status_code == 200, leitor.text
    assert onde(client, master, card) == "Done"
    assert client.get(f"{API}/cards/{card['id']}/proposals", headers=master).json() == []
    de_novo = client.post(f"{API}/proposals/{proposta['id']}/accept", headers=master)
    assert de_novo.status_code == 409


def test_descartar_proposta(client, master, integracao, quadro) -> None:
    regra(client, master, quadro, "change_merged", "Review", "propose")
    card = novo(client, master, quadro, "In Progress")
    enviar(client, integracao, merge(card["key"]))
    proposta = client.get(f"{API}/cards/{card['id']}/proposals", headers=master).json()[0]
    assert client.post(f"{API}/proposals/{proposta['id']}/dismiss", headers=master).json() == {
        "ok": True
    }
    assert client.get(f"{API}/cards/{card['id']}/proposals", headers=master).json() == []


def test_avanco_com_cartao_adiante_nao_propoe_nada(client, master, integracao, quadro) -> None:
    """DV19: a correção mergeada com o cartão já adiante da coluna não propõe devolução."""
    regra(client, master, quadro, "change_merged", "In Progress", "propose")
    regra(client, master, quadro, "deployment_succeeded", "In Progress", environment_key="hml")
    client.patch(f"{API}/boards/{quadro['id']}", json={"allow_rework": True}, headers=master)
    card = novo(client, master, quadro, "Review")
    r = enviar(client, integracao, merge(card["key"])).json()["results"][0]
    assert r["result"] == "accepted" and r["moved"] == [] and r["proposed"] == []
    r = enviar(client, integracao, deploy(card["key"], "hml")).json()["results"][0]
    assert r["moved"] == [] and r["proposed"] == []
    assert client.get(f"{API}/cards/{card['id']}/proposals", headers=master).json() == []
    assert onde(client, master, card) == "Review"


def test_regra_para_tras_so_propoe_devolucao(client, master, integracao, quadro) -> None:
    regra(client, master, quadro, "pipeline_failed", "In Progress")
    client.patch(f"{API}/boards/{quadro['id']}", json={"allow_rework": True}, headers=master)
    card = novo(client, master, quadro, "Review")
    falhou = evento(
        "dev.cdevents.pipelinerun.finished.0.2.0",
        {"_id": "ci-9", "pipelineName": "ci", "outcome": "failure"},
        nagarecardkeys=card["key"],
    )
    r = enviar(client, integracao, falhou).json()["results"][0]
    assert r["moved"] == [] and r["proposed"][0]["kind"] == "rework"
    assert onde(client, master, card) == "Review"
    proposta = client.get(f"{API}/cards/{card['id']}/proposals", headers=master).json()[0]
    sem_motivo = client.post(f"{API}/proposals/{proposta['id']}/accept", headers=master)
    assert sem_motivo.status_code == 400
    categoria = client.get(f"{API}/rework-categories", headers=master)
    cat = (
        categoria.json()[0]["key"]
        if categoria.status_code == 200 and categoria.json()
        else "defect"
    )
    aceito = client.post(
        f"{API}/proposals/{proposta['id']}/accept",
        json={"rework_category": cat, "rework_reason": "CI falhou"},
        headers=master,
    )
    assert aceito.status_code == 200, aceito.text
    assert onde(client, master, card) == "In Progress"


def test_coluna_cheia_sob_trava_espera_vaga(client, master, integracao, quadro, wip_block) -> None:
    response = client.patch(
        f"{API}/columns/{coluna(quadro, 'Review')}", json={"wip_max": 1}, headers=master
    )
    assert response.status_code == 200, response.text
    regra(client, master, quadro, "change_merged", "Review")
    ocupa = novo(client, master, quadro, "Review")
    card = novo(client, master, quadro, "In Progress")
    r = enviar(client, integracao, merge(card["key"])).json()["results"][0]
    assert r["moved"] == [] and r["proposed"][0]["kind"] == "wait_slot"
    assert onde(client, master, card) == "In Progress"
    # A vaga abre: o servidor faz o movimento que esperava.
    assert mover(client, master, ocupa, quadro, "Done").status_code == 200
    assert onde(client, master, card) == "Review"


def test_regras_sugeridas_e_crud(client, master, quadro, ambientes) -> None:
    sugeridas = client.post(
        f"{API}/boards/{quadro['id']}/event-rules/suggested", headers=master
    ).json()
    gatilhos = {(r["trigger"], r["column_name"], r["mode"]) for r in sugeridas}
    assert ("change_opened", "In Progress", "propose") in gatilhos
    assert ("change_merged", "Review", "auto") in gatilhos
    assert ("deployment_succeeded", "Done", "propose") in gatilhos
    # De novo nao duplica.
    outra = client.post(f"{API}/boards/{quadro['id']}/event-rules/suggested", headers=master)
    assert len(outra.json()) == len(sugeridas)
    rid = sugeridas[0]["id"]
    mudou = client.patch(f"{API}/event-rules/{rid}", json={"is_active": False}, headers=master)
    assert mudou.json()["is_active"] is False
    assert client.delete(f"{API}/event-rules/{rid}", headers=master).json() == {"ok": True}
    fora = client.post(
        f"{API}/boards/{quadro['id']}/event-rules",
        json={"trigger": "change_merged", "column_id": str(uuid.uuid4())},
        headers=master,
    )
    assert fora.status_code == 400


# ---------------------------------------------------------------------------
# readiness
# ---------------------------------------------------------------------------


def test_prontidao_pela_coluna_de_entrega_ou_escolhida(client, master, integracao, quadro) -> None:
    card = novo(client, master, quadro, "Review")
    token = {"Authorization": f"Bearer {integracao['token']}"}
    r = client.get(f"{API}/readiness", params={"cards": card["key"]}, headers=token).json()
    assert r["ready"] is False and r["cards"][0]["accepted"] is False and r["reasons"]
    assert "has not been accepted yet" in r["reasons"][0]
    # A chamada com token não tem pessoa: o Accept-Language decide (a CLI manda pt-BR).
    pt = {**token, "Accept-Language": "pt-BR,pt;q=0.9,en;q=0.5"}
    r = client.get(f"{API}/readiness", params={"cards": card["key"]}, headers=pt).json()
    assert "ainda não foi aceito" in r["reasons"][0]
    escolhe = client.put(
        f"{API}/boards/{quadro['id']}/ready-column",
        json={"column_id": coluna(quadro, "Review")},
        headers=master,
    )
    assert escolhe.status_code == 200, escolhe.text
    r = client.get(f"{API}/readiness", params={"cards": card["key"]}, headers=master).json()
    assert r["ready"] is True, r
    falta = client.get(f"{API}/readiness", headers=token)
    assert falta.status_code == 400


# ---------------------------------------------------------------------------
# native webhooks
# ---------------------------------------------------------------------------


def _assinar(secret: str, corpo: bytes, prefixo: bytes = b"") -> str:
    return "sha256=" + hmac.new(secret.encode(), prefixo + corpo, hashlib.sha256).hexdigest()


def test_webhook_do_github_conferido_pelo_segredo(client, master, quadro) -> None:
    criada = client.post(
        f"{API}/integrations", json={"name": f"gh {uuid.uuid4().hex[:6]}", "source": "github"},
        headers=master,
    ).json()  # fmt: skip
    card = novo(client, master, quadro, "In Progress")
    corpo = json.dumps(
        {
            "action": "closed",
            "number": 7,
            "pull_request": {"number": 7, "merged": True, "title": f"{card['key']} fim"},
            "repository": {"full_name": "phkolbe/teste"},
        }
    ).encode()
    url = f"{API}/hooks/{criada['integration']['id']}/github"
    base = {"X-GitHub-Event": "pull_request", "X-GitHub-Delivery": uuid.uuid4().hex}
    ruim = client.post(url, content=corpo, headers={**base, "X-Hub-Signature-256": "sha256=00"})
    assert ruim.status_code == 401
    ok = client.post(
        url,
        content=corpo,
        headers={**base, "X-Hub-Signature-256": _assinar(criada["secret"], corpo)},
    )
    assert ok.status_code == 202, ok.text
    assert ok.json()["results"][0]["cards"] == [card["key"]]
    errado = client.post(f"{API}/hooks/{criada['integration']['id']}/gitlab", content=corpo)
    assert errado.status_code == 400


def test_webhook_do_gitlab_azure_e_generico(client, master, quadro) -> None:
    card = novo(client, master, quadro, "In Progress")

    def criar(fonte: str) -> dict[str, Any]:
        body = {"name": f"{fonte} {uuid.uuid4().hex[:6]}", "source": fonte}
        return client.post(f"{API}/integrations", json=body, headers=master).json()

    gitlab = criar("gitlab")
    corpo = json.dumps({"object_kind": "nada"}).encode()
    url = f"{API}/hooks/{gitlab['integration']['id']}/gitlab"
    assert client.post(url, content=corpo, headers={"X-Gitlab-Token": "x"}).status_code == 401
    ok = client.post(url, content=corpo, headers={"X-Gitlab-Token": gitlab["secret"]})
    assert ok.status_code == 202 and ok.json() == {"results": []}

    azure = criar("azure_devops")
    url = f"{API}/hooks/{azure['integration']['id']}/azure_devops"
    basic = base64.b64encode(f"nagare:{azure['secret']}".encode()).decode()
    ok = client.post(url, content=corpo, headers={"Authorization": f"Basic {basic}"})
    assert ok.status_code == 202, ok.text

    generico = criar("generic")
    url = f"{API}/hooks/{generico['integration']['id']}/generic"
    corpo = json.dumps(merge(card["key"])).encode()
    agora = str(int(time.time()))
    assinatura = _assinar(generico["secret"], corpo, agora.encode() + b".")
    ok = client.post(
        url,
        content=corpo,
        headers={"X-Nagare-Timestamp": agora, "X-Nagare-Signature-256": assinatura},
    )
    assert ok.status_code == 202, ok.text
    velho = str(int(time.time()) - 3600)
    antigo = client.post(
        url,
        content=corpo,
        headers={
            "X-Nagare-Timestamp": velho,
            "X-Nagare-Signature-256": _assinar(generico["secret"], corpo, velho.encode() + b"."),
        },
    )
    assert antigo.status_code == 401


# ---------------------------------------------------------------------------
# outbound subscriptions
# ---------------------------------------------------------------------------


@pytest.fixture()
def receptor() -> Iterator[list[httpx.Request]]:
    from backend.app.devops import outbound

    recebidos: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        recebidos.append(request)
        return httpx.Response(204 if "falha" not in str(request.url) else 500)

    outbound.transport = httpx.MockTransport(handler)
    yield recebidos
    outbound.transport = None


def test_assinatura_recebe_os_eventos_assinados(
    app, client, master, quadro, receptor, db: Database
) -> None:
    from backend.app.devops.outbound import deliver_outbound

    criada = client.post(
        f"{API}/subscriptions",
        json={
            "name": "receptor",
            "url": "http://receptor.teste/hook",
            "format": "cloudevents",
            "filters": {"board_id": quadro["id"]},
        },
        headers=master,
    )
    assert criada.status_code == 201, criada.text
    sub, secret = criada.json()["subscription"], criada.json()["secret"]
    card = novo(client, master, quadro, "In Progress")
    tipos = {
        row["event"]
        for row in db.q("SELECT event FROM webhook_outbox WHERE subscription_id = ?", sub["id"])
    }
    assert {"dev.nagare.card.moved", "dev.nagare.card.committed"} <= tipos
    lista = client.get(f"{API}/subscriptions", headers=master).json()
    assert next(s for s in lista if s["id"] == sub["id"])["pending"] >= 2

    enviados = rodar(app, deliver_outbound)
    assert enviados >= 2
    pedido = receptor[0]
    carimbo = pedido.headers["X-Nagare-Timestamp"]
    assert pedido.headers["X-Nagare-Signature-256"] == _assinar(
        secret, pedido.content, carimbo.encode() + b"."
    )
    corpo = json.loads(pedido.content)
    assert corpo["specversion"] == "1.0" and corpo["subject"] == card["key"]
    assert client.get(f"{API}/subscriptions", headers=master).json()
    client.delete(f"{API}/subscriptions/{sub['id']}", headers=master)


def test_formatos_de_chat_e_teste(client, master, receptor) -> None:
    from backend.app.devops.outbound import render

    evento_ = {
        "type": "dev.nagare.card.moved",
        "subject": "NGK-1",
        "data": {"summary": "NGK-1 foi para Review", "card": {"url": "http://x/card/NGK-1"}},
    }
    slack = json.loads(render("slack", None, evento_)[0])
    assert slack == {"text": "NGK-1 foi para Review <http://x/card/NGK-1|NGK-1>"}
    teams = json.loads(render("teams", None, evento_)[0])
    cartao = teams["attachments"][0]["content"]
    assert cartao["type"] == "AdaptiveCard" and cartao["actions"][0]["url"].endswith("NGK-1")
    google = json.loads(render("google_chat", None, evento_)[0])
    assert google["text"].startswith("NGK-1 foi para Review")

    criada = client.post(
        f"{API}/subscriptions",
        json={"name": "chat", "url": "https://chat.teste/falha", "format": "slack"},
        headers=master,
    ).json()
    assert criada["secret"] is None
    teste = client.post(f"{API}/subscriptions/{criada['subscription']['id']}/test", headers=master)
    assert teste.json()["ok"] is False and teste.json()["status"] == 500
    tipo_ruim = client.patch(
        f"{API}/subscriptions/{criada['subscription']['id']}",
        json={"event_types": ["dev.nagare.nada"]},
        headers=master,
    )
    assert tipo_ruim.status_code == 400
    client.delete(f"{API}/subscriptions/{criada['subscription']['id']}", headers=master)


def test_filtro_de_quadro_e_de_tipo(client, master, quadro, db: Database) -> None:
    criada = client.post(
        f"{API}/subscriptions",
        json={
            "name": "so bloqueio",
            "url": "http://receptor.teste/b",
            "event_types": ["dev.nagare.card.blocked"],
            "filters": {"board_id": quadro["id"]},
        },
        headers=master,
    ).json()["subscription"]
    card = novo(client, master, quadro, "In Progress")
    bloqueio = client.post(
        f"{API}/cards/{card['id']}/block", json={"reason": "espera"}, headers=master
    )
    assert bloqueio.status_code == 201, bloqueio.text
    tipos = [
        row["event"]
        for row in db.q("SELECT event FROM webhook_outbox WHERE subscription_id = ?", criada["id"])
    ]
    assert tipos == ["dev.nagare.card.blocked"]
    client.delete(f"{API}/subscriptions/{criada['id']}", headers=master)


def test_mudanca_do_cartao_so_vai_para_quem_pede(client, master, quadro, db: Database) -> None:
    """NCI-115: classe, custo do atraso, prazo e quem espera, sem o cartao sair do lugar."""

    def assina(nome: str, **extra: Any) -> str:
        corpo = {"name": nome, "url": "http://receptor.teste/c", **extra}
        corpo["filters"] = {"board_id": quadro["id"]}
        return client.post(f"{API}/subscriptions", json=corpo, headers=master).json()[
            "subscription"
        ]["id"]

    def chegaram(sub: str) -> list[dict[str, Any]]:
        linhas = db.q(
            "SELECT payload FROM webhook_outbox WHERE subscription_id = ? ORDER BY created_at, id",
            sub,
        )
        corpos = [x["payload"] for x in linhas]
        return [json.loads(c) if isinstance(c, str) else c for c in corpos]

    tudo = assina("tudo")
    pede = assina("pede", event_types=["dev.nagare.card.updated", "dev.nagare.card.moved"])
    card = novo(client, master, quadro, "In Progress")
    [movido] = chegaram(pede)
    assert movido["data"]["card"]["committed_at"] and "wip_max" in movido["data"]["to"]
    assert movido["data"]["card"]["board"]["sle_days"] == quadro["sle_days"]

    def muda(**campos: Any) -> dict[str, Any]:
        antes = len(chegaram(pede))
        resposta = client.patch(f"{API}/cards/{card['id']}", json=campos, headers=master)
        assert resposta.status_code == 200, resposta.text
        depois = chegaram(pede)
        assert len(depois) == antes + 1, campos
        return depois[-1]["data"]

    dados = muda(service_class="expedite", cod_value="high", cod_urgency="now")
    assert dados["card"]["service_class"] == "expedite" and dados["card"]["cod_value"] == "high"
    assert dados["column"]["name"] == "In Progress" and dados["card"]["waiting"] == 0
    assert muda(due_date="2027-03-01")["card"]["due_date"] == "2027-03-01"

    antes = len(chegaram(pede))
    client.patch(f"{API}/cards/{card['id']}", json={"requester": "Ana"}, headers=master)
    assert len(chegaram(pede)) == antes

    outro = novo(client, master, quadro)
    dep = client.post(
        f"{API}/cards/{outro['id']}/dependencies",
        json={"kind": "card", "card_key": card["key"]},
        headers=master,
    ).json()
    assert chegaram(pede)[-1]["data"]["card"]["waiting"] == 1
    client.post(f"{API}/dependencies/{dep['id']}/resolve", headers=master)
    assert chegaram(pede)[-1]["data"]["card"]["waiting"] == 0

    assert client.delete(f"{API}/cards/{outro['id']}", headers=master).status_code == 200
    ultimo = chegaram(pede)[-1]
    assert ultimo["subject"] == outro["key"] and ultimo["data"]["card"]["archived"] is True
    # Quem recebe todos os avisos nao passa a receber este.
    assert "dev.nagare.card.updated" not in {e["type"] for e in chegaram(tudo)}
    for sub in (tudo, pede):
        client.delete(f"{API}/subscriptions/{sub}", headers=master)


# ---------------------------------------------------------------------------
# retention
# ---------------------------------------------------------------------------


def test_retencao_apaga_o_bruto_e_guarda_o_resumo(
    app, client, master, integracao, quadro, db: Database
) -> None:
    from backend.app.devops.outbound import purge_raw

    card = novo(client, master, quadro, "In Progress")
    evt = merge(card["key"])
    enviar(client, integracao, evt)
    db.ex(
        "UPDATE devops_events SET received_at = ? WHERE event_id = ?",
        "2020-01-01T00:00:00Z",
        evt["id"],
    )
    rodar(app, lambda sessions: purge_raw(sessions, 90))
    row = db.q1("SELECT raw, summary FROM devops_events WHERE event_id = ?", evt["id"])
    assert row["raw"] is None and row["summary"]
