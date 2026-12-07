"""Integracao DevOps, F2 (NGK-134, plano-integracao-devops §6, DVO-04 a DVO-08, 07/12/2026).

Onde o dev espera: o tempo de CI no cartao, o fluxo do cartao dentro do PR, a espera
invisivel (pipeline vermelho, PR sem revisao, aprovacao pendente) que vira bloqueio e se solta
sozinha, o trabalho sem cartao, as dependencias entre times e os adaptadores de Jenkins,
Argo CD, Flux, Tekton e Spinnaker.
"""

from __future__ import annotations

import json
import uuid
from collections.abc import Iterator
from datetime import UTC, datetime, timedelta
from typing import Any

import pytest

from test_devops_f1 import coluna, enviar, evento, mover, novo, rodar

API = "/api/v1"


# ---------------------------------------------------------------------------
# helpers
# ---------------------------------------------------------------------------


@pytest.fixture()
def master(auth) -> dict[str, str]:
    return auth("master")


@pytest.fixture()
def quadro(client, master) -> Iterator[dict[str, Any]]:
    """``simple``: Backlog -> In Progress (compromisso) -> Review (fila) -> Done."""
    body = {"name": f"F2 {uuid.uuid4().hex[:8]}", "kind": "operational", "template": "simple"}
    response = client.post(f"{API}/boards", json=body, headers=master)
    assert response.status_code == 201, response.text
    board = response.json()
    yield board
    client.delete(f"{API}/boards/{board['id']}?hard=true", headers=master)


@pytest.fixture()
def integracao(client, master) -> Iterator[dict[str, Any]]:
    body = {"name": f"f2 {uuid.uuid4().hex[:8]}", "source": "generic"}
    response = client.post(f"{API}/integrations", json=body, headers=master)
    assert response.status_code == 201, response.text
    created = response.json()
    yield created
    client.delete(f"{API}/integrations/{created['integration']['id']}", headers=master)


def iso(moment: datetime) -> str:
    return moment.strftime("%Y-%m-%dT%H:%M:%SZ")


def agora() -> datetime:
    return datetime.now(UTC).replace(microsecond=0)


def quando(evt: dict[str, Any], moment: datetime) -> dict[str, Any]:
    evt["time"] = iso(moment)
    return evt


def pipeline(
    key: str | None,
    status: str,
    moment: datetime,
    outcome: str | None = None,
    *,
    run: str = "r1",
    commit: str = "c0ffee1",
    name: str = "ci",
    **extra: Any,
) -> dict[str, Any]:
    content = {
        "_id": run,
        "pipelineName": name,
        "outcome": outcome,
        "branch": "feature/x",
        "commit": commit,
        **extra,
    }
    ext = {"nagarecardkeys": key} if key else {}
    return quando(evento(f"dev.cdevents.pipelinerun.{status}.0.2.0", content, **ext), moment)


def pr(key: str | None, tipo: str, moment: datetime, number: str = "41", **extra: Any):
    content = {
        "_id": number,
        "number": number,
        "title": f"{key or 'sem chave'} ajuste",
        "repository": extra.pop("repository", "org/app"),
        **extra,
    }
    return quando(evento(f"dev.cdevents.change.{tipo}.0.2.0", content), moment)


def aprovacao(key: str, tipo: str, moment: datetime) -> dict[str, Any]:
    content = {"_id": "gate-hml", "title": "Gate da homologação"}
    return quando(evento(f"dev.nagare.ext.approval.{tipo}", content, nagarecardkeys=key), moment)


def detalhe(client, headers, card) -> dict[str, Any]:
    return client.get(f"{API}/cards/{card['id']}", headers=headers).json()


def abertos(client, headers, card) -> list[dict[str, Any]]:
    return [b for b in detalhe(client, headers, card)["blockers"] if b["ended_at"] is None]


def esperas(client, headers, card) -> list[dict[str, Any]]:
    response = client.get(f"{API}/cards/{card['id']}/waits", headers=headers)
    assert response.status_code == 200, response.text
    return response.json()


def rodada(app, moment: datetime) -> int:
    from backend.app.devops.waits import check_waits

    return rodar(app, lambda sessions: check_waits(sessions, now=iso(moment)))


def ok(response) -> Any:
    assert response.status_code in (200, 201, 202), response.text
    return response.json()


# ---------------------------------------------------------------------------
# flags
# ---------------------------------------------------------------------------


def test_flags_ligadas_no_sozinho_e_desligadas_nos_produtos(client, master) -> None:
    chaves = ("devops_dev_feedback", "devops_unlinked_work", "devops_dependencies")
    sozinho = ok(client.get(f"{API}/flags/effective", headers=master))
    assert all(sozinho[k] is True for k in chaves)
    produto = {**master, "X-Produto": "sr-gj"}
    efetivas = ok(client.get(f"{API}/flags/effective", headers=produto))
    assert all(efetivas[k] is False for k in chaves)
    negado = client.get(f"{API}/unlinked-work", headers=produto)
    assert negado.status_code == 403 and negado.json()["error"]["code"] == "feature_disabled"
    assert client.get(f"{API}/dependencies", headers=produto).status_code == 403


# ---------------------------------------------------------------------------
# DVO-06: espera invisivel vira bloqueio
# ---------------------------------------------------------------------------


def test_pipeline_vermelho_bloqueia_desde_o_comeco_e_solta_no_verde(
    client, master, integracao, quadro
) -> None:
    card = novo(client, master, quadro, "In Progress")
    inicio = agora() - timedelta(hours=5)
    ok(enviar(client, integracao, pipeline(card["key"], "finished", inicio, "failure")))

    bloqueios = abertos(client, master, card)
    assert len(bloqueios) == 1
    auto = bloqueios[0]
    assert auto["origin"] == "devops" and auto["category"] == "pipeline"
    assert auto["started_at"] == iso(inicio)  # conta desde o comeco da espera
    assert auto["wait"]["kind"] == "pipeline" and auto["wait"]["subject"] == "ci@feature/x"
    assert "ci" in auto["reason"]
    assert detalhe(client, master, card)["is_blocked"] is True

    ok(enviar(client, integracao, pipeline(card["key"], "finished", agora(), "success")))
    assert abertos(client, master, card) == []
    assert detalhe(client, master, card)["is_blocked"] is False
    [espera] = esperas(client, master, card)
    assert espera["state"] == "resolved" and espera["blocking"] is False


def test_limite_decide_a_rodada_de_fundo(client, master, integracao, quadro, app) -> None:
    card = novo(client, master, quadro, "In Progress")
    inicio = agora() - timedelta(hours=1)
    ok(enviar(client, integracao, pipeline(card["key"], "finished", inicio, "failure")))
    assert abertos(client, master, card) == []
    [espera] = esperas(client, master, card)
    assert espera["state"] == "open" and espera["limit_hours"] == 4

    assert rodada(app, agora() + timedelta(hours=1)) == 0
    assert rodada(app, inicio + timedelta(hours=4, minutes=1)) >= 1
    [auto] = abertos(client, master, card)
    assert auto["category"] == "pipeline" and auto["started_at"] == iso(inicio)
    assert esperas(client, master, card)[0]["blocking"] is True


def test_limites_por_quadro_e_desligado(client, master, integracao, quadro) -> None:
    url = f"{API}/boards/{quadro['id']}/wait-limits"
    atual = ok(client.get(url, headers=master))
    assert (atual["pipeline_hours"], atual["review_hours"], atual["approval_hours"]) == (4, 24, 24)
    body = {"pipeline_hours": None, "review_hours": 2, "approval_hours": 24}
    assert ok(client.put(url, json=body, headers=master))["pipeline_hours"] is None
    assert client.put(url, json={"review_hours": 0}, headers=master).status_code == 422

    card = novo(client, master, quadro, "In Progress")
    longe = agora() - timedelta(days=3)
    ok(enviar(client, integracao, pipeline(card["key"], "finished", longe, "failure")))
    assert abertos(client, master, card) == []  # pipeline desligado: nunca bloqueia
    [espera] = esperas(client, master, card)
    assert espera["state"] == "open" and espera["limit_hours"] is None


def test_pr_sem_revisao_e_aprovacao_pendente(client, master, integracao, quadro) -> None:
    card = novo(client, master, quadro, "In Progress")
    ontem = agora() - timedelta(hours=30)
    ok(enviar(client, integracao, pr(card["key"], "created", ontem)))
    [auto] = abertos(client, master, card)
    assert auto["category"] == "review" and auto["wait"]["subject"] == "org/app#41"

    # um so bloqueio por vez: a aprovacao fica na fila
    ok(enviar(client, integracao, aprovacao(card["key"], "requested", ontem)))
    assert len(abertos(client, master, card)) == 1
    tipos = {e["kind"]: e for e in esperas(client, master, card)}
    assert tipos["approval"]["state"] == "open" and tipos["approval"]["blocking"] is False

    # a revisao solta o primeiro; a aprovacao assume, contando do fim do anterior
    ok(enviar(client, integracao, pr(card["key"], "reviewed", agora())))
    [seguinte] = abertos(client, master, card)
    assert seguinte["category"] == "approval"
    assert seguinte["started_at"] >= iso(agora() - timedelta(minutes=5))

    ok(enviar(client, integracao, aprovacao(card["key"], "granted", agora())))
    assert abertos(client, master, card) == []


def test_pr_rascunho_nao_espera_revisao(client, master, integracao, quadro) -> None:
    card = novo(client, master, quadro, "In Progress")
    longe = agora() - timedelta(days=3)
    ok(enviar(client, integracao, pr(card["key"], "created", longe, draft=True)))
    assert esperas(client, master, card) == []


def test_bloqueio_manual_fica_e_a_espera_entra_na_fila(client, master, integracao, quadro) -> None:
    card = novo(client, master, quadro, "In Progress")
    manual = {"reason": "Esperando o cliente", "category": "waiting_on_customer"}
    ok(client.post(f"{API}/cards/{card['id']}/block", json=manual, headers=master))
    longe = agora() - timedelta(hours=6)
    ok(enviar(client, integracao, pipeline(card["key"], "finished", longe, "failure")))
    [so_um] = abertos(client, master, card)
    assert so_um["origin"] is None and so_um["category"] == "waiting_on_customer"

    ok(client.post(f"{API}/cards/{card['id']}/unblock", headers=master))
    [auto] = abertos(client, master, card)
    assert auto["origin"] == "devops"
    assert auto["started_at"] >= so_um["started_at"]  # sem contar em dobro


def test_desbloqueio_a_mao_solta_ate_a_proxima_espera(
    client, master, integracao, quadro, app
) -> None:
    card = novo(client, master, quadro, "In Progress")
    longe = agora() - timedelta(hours=6)
    ok(enviar(client, integracao, pipeline(card["key"], "finished", longe, "failure")))
    assert len(abertos(client, master, card)) == 1
    ok(client.post(f"{API}/cards/{card['id']}/unblock", headers=master))
    assert abertos(client, master, card) == []
    assert esperas(client, master, card)[0]["state"] == "released"
    rodada(app, agora() + timedelta(hours=8))
    assert abertos(client, master, card) == []  # aquela espera nao bloqueia de novo

    # o verde fecha a espera solta; o proximo vermelho e outra espera
    ok(enviar(client, integracao, pipeline(card["key"], "finished", agora(), "success")))
    ok(enviar(client, integracao, pipeline(card["key"], "finished", agora(), "failure", run="r2")))
    rodada(app, agora() + timedelta(hours=5))
    [auto] = abertos(client, master, card)
    assert auto["category"] == "pipeline"


def test_cartao_entregue_nao_ganha_bloqueio(client, master, integracao, quadro) -> None:
    card = novo(client, master, quadro, "Done")
    longe = agora() - timedelta(hours=6)
    ok(enviar(client, integracao, pipeline(card["key"], "finished", longe, "failure")))
    assert abertos(client, master, card) == []


# ---------------------------------------------------------------------------
# DVO-04: tempo de CI no cartao
# ---------------------------------------------------------------------------


def test_tempo_de_ci_vermelho_reexecucoes_e_instaveis(client, master, integracao, quadro) -> None:
    card = novo(client, master, quadro, "In Progress")
    t0 = agora() - timedelta(hours=3)
    k = card["key"]
    ok(
        enviar(
            client,
            integracao,
            pipeline(k, "started", t0, run="r1"),
            pipeline(k, "finished", t0 + timedelta(minutes=10), "failure", run="r1"),
            pipeline(k, "started", t0 + timedelta(minutes=30), run="r2"),
            pipeline(
                k,
                "finished",
                t0 + timedelta(minutes=40),
                "success",
                run="r2",
                attempt=2,
                flaky=["test_login"],
            ),
        )
    )
    ci = ok(client.get(f"{API}/cards/{card['id']}/ci", headers=master))
    assert ci["pipeline_seconds"] == 20 * 60
    assert ci["red_seconds"] == 30 * 60  # do vermelho ate o verde
    assert ci["red_now"] is False
    assert ci["runs_total"] == 2
    assert ci["reruns"] >= 2  # a tentativa 2 e a segunda execucao no mesmo commit
    assert "test_login" in ci["flaky"] and "ci" in ci["flaky"]


def test_fatia_esteira_na_eficiencia(client, master, quadro) -> None:
    response = client.get(f"{API}/boards/{quadro['id']}/metrics/flow-efficiency", headers=master)
    meta = ok(response).get("meta") or {}
    assert "pipeline_days" in meta and "pipeline_share_of_touch_pct" in meta


# ---------------------------------------------------------------------------
# DVO-05: o fluxo do cartao dentro do PR
# ---------------------------------------------------------------------------


def test_pr_status_por_token_e_pessoa(client, master, integracao, quadro) -> None:
    card = novo(client, master, quadro, "In Progress")
    longe = agora() - timedelta(hours=6)
    ok(enviar(client, integracao, pipeline(card["key"], "finished", longe, "failure")))
    headers = {"Authorization": f"Bearer {integracao['token']}"}
    params = {"cards": f"{card['key']},ZZZ-999"}
    status = ok(client.get(f"{API}/pr-status", params=params, headers=headers))
    meu = status["cards"][0]
    assert meu["key"] == card["key"] and meu["found"] is True
    assert meu["column"] == "In Progress" and meu["service_class"]
    assert meu["blocked"] is True and meu["blocker"]["automatic"] is True
    assert meu["blocker"]["category"] == "pipeline"
    assert status["cards"][1] == {"key": "ZZZ-999", "found": False}
    assert "never fails" in status["note"]
    assert ok(client.get(f"{API}/pr-status", params=params, headers=master))["cards"]
    assert client.get(f"{API}/pr-status", params=params).status_code == 401


# ---------------------------------------------------------------------------
# DVO-07: trabalho sem cartao
# ---------------------------------------------------------------------------


def _caixa(client, headers, **params) -> dict[str, Any]:
    return ok(client.get(f"{API}/unlinked-work", params=params, headers=headers))


def test_caixa_sem_cartao_criar_ligar_ignorar(client, master, integracao, quadro) -> None:
    repo = f"org/x{uuid.uuid4().hex[:6]}"
    ok(enviar(client, integracao, pr(None, "created", agora(), "7", repository=repo)))
    ok(enviar(client, integracao, pr(None, "created", agora(), "8", repository=repo)))
    ok(enviar(client, integracao, pr(None, "created", agora(), "9", repository=repo)))
    caixa = _caixa(client, master, board_id=quadro["id"])
    meus = {i["external_id"]: i for i in caixa["items"] if i["repository"] == repo}
    assert len(meus) == 3 and all(i["kind"] == "pr" for i in meus.values())
    assert caixa["coverage"]["total"] >= 3
    assert caixa["wip"]["open_prs_without_card"] >= 3
    assert (
        caixa["wip"]["real"]
        == caixa["wip"]["cards_in_progress"] + caixa["wip"]["open_prs_without_card"]
    )
    antes = ok(client.get(f"{API}/unlinked-work/count", headers=master))["pending"]
    sete, oito, nove = (meus[n] for n in sorted(meus))

    # criar cartao: cai no Backlog do quadro
    criado = ok(
        client.post(
            f"{API}/unlinked-work/{sete['id']}/card",
            json={"board_id": quadro["id"]},
            headers=master,
        )
    )
    assert criado["card"]["column_id"] == coluna(quadro, "Backlog")
    assert criado["item"]["resolution"] == "carded" and criado["item"]["card_key"]

    # ligar a um cartao que existe
    card = novo(client, master, quadro, "In Progress")
    ligado = ok(
        client.post(
            f"{API}/unlinked-work/{oito['id']}/link", json={"card_key": card["key"]}, headers=master
        )
    )
    assert ligado["item"]["card_key"] == card["key"]
    # o PR ligado ja abre a espera de revisao do cartao
    assert any(e["kind"] == "review" for e in esperas(client, master, card))

    # ignorar sai da conta; restaurar volta
    ok(client.post(f"{API}/unlinked-work/{nove['id']}/ignore", headers=master))
    assert ok(client.get(f"{API}/unlinked-work/count", headers=master))["pending"] == antes - 3
    ignorados = _caixa(client, master, ignored="true")["items"]
    assert any(i["id"] == nove["id"] for i in ignorados)
    ok(client.post(f"{API}/unlinked-work/{nove['id']}/restore", headers=master))
    assert ok(client.get(f"{API}/unlinked-work/count", headers=master))["pending"] == antes - 2

    resposta = client.post(f"{API}/unlinked-work/{sete['id']}/ignore", headers=master)
    assert resposta.status_code == 409


# ---------------------------------------------------------------------------
# DVO-08: dependencias
# ---------------------------------------------------------------------------


def _depende(client, headers, card, **body) -> dict[str, Any]:
    return ok(client.post(f"{API}/cards/{card['id']}/dependencies", json=body, headers=headers))


def test_dependencia_de_cartao_so_bloqueia_comprometido(client, master, quadro) -> None:
    outro = novo(client, master, quadro, "In Progress", titulo="Do outro time")
    card = novo(client, master, quadro, "Backlog", titulo="Depende")
    dep = _depende(client, master, card, kind="card", card_key=outro["key"])
    assert dep["state"] == "open" and dep["target_card"]["key"] == outro["key"]
    assert abertos(client, master, card) == []  # antes do compromisso so aparece

    ok(mover(client, master, card, quadro, "In Progress"))
    [auto] = abertos(client, master, card)
    assert auto["category"] == "dependency" and auto["origin"] == "devops"

    lado = ok(client.get(f"{API}/cards/{outro['id']}/dependencies", headers=master))
    assert lado["blocking"][0]["card_key"] == card["key"]

    # o outro cartao entregue solta sozinho
    for passo in ("Review", "Done"):
        ok(mover(client, master, outro, quadro, passo))
    assert abertos(client, master, card) == []
    resolvida = ok(client.get(f"{API}/cards/{card['id']}/dependencies", headers=master))
    assert resolvida["depends_on"][0]["state"] == "resolved"

    conflito = client.post(
        f"{API}/cards/{card['id']}/dependencies",
        json={"kind": "card", "card_key": card["key"]},
        headers=master,
    )
    assert conflito.status_code == 400


def test_dependencia_de_pr_solta_no_merge(client, master, integracao, quadro) -> None:
    card = novo(client, master, quadro, "In Progress")
    repo = f"org/lib{uuid.uuid4().hex[:6]}"
    dep = _depende(client, master, card, kind="pr", repository=repo, number="77")
    assert dep["label"] == f"{repo}#77"
    assert abertos(client, master, card)[0]["category"] == "dependency"
    assert (
        client.post(
            f"{API}/cards/{card['id']}/dependencies",
            json={"kind": "pr", "repository": repo, "number": "77"},
            headers=master,
        ).status_code
        == 409
    )
    assert client.post(
        f"{API}/cards/{card['id']}/dependencies", json={"kind": "pr", "repository": repo},
        headers=master,
    ).status_code == 422  # fmt: skip

    ok(enviar(client, integracao, pr(None, "merged", agora(), "77", repository=repo)))
    assert abertos(client, master, card) == []
    depois = ok(client.get(f"{API}/cards/{card['id']}/dependencies", headers=master))
    assert depois["depends_on"][0]["resolved_by_event"] is True


def test_dependencia_resolvida_a_mao_e_removida(client, master, quadro) -> None:
    card = novo(client, master, quadro, "In Progress")
    dep = _depende(client, master, card, kind="deployment", environment="prod", service="api")
    assert dep["label"] == "api → prod"
    assert len(abertos(client, master, card)) == 1
    ok(client.post(f"{API}/dependencies/{dep['id']}/resolve", headers=master))
    assert abertos(client, master, card) == []
    todas = ok(client.get(f"{API}/dependencies", params={"state": "all"}, headers=master))
    assert any(d["id"] == dep["id"] for d in todas)
    assert client.delete(f"{API}/dependencies/{dep['id']}", headers=master).status_code in (
        200,
        204,
    )


def test_mapa_de_dependencias_no_portfolio(client, master, quadro) -> None:
    outro = novo(client, master, quadro, "Backlog", titulo="Alvo")
    card = novo(client, master, quadro, "In Progress")
    _depende(client, master, card, kind="card", card_key=outro["key"])
    doc = ok(client.get(f"{API}/reports/portfolio", params={"period": "month"}, headers=master))
    secoes = {s["id"]: s for s in doc["sections"]}
    assert "dependencies" in secoes
    abertas = secoes["dependencies"]["blocks"][1]["rows"]
    assert any(r["card"]["key"] == card["key"] for r in abertas)


# ---------------------------------------------------------------------------
# adaptadores: Jenkins, Argo CD, Flux, Tekton, Spinnaker
# ---------------------------------------------------------------------------


def _fonte(client, headers, fonte: str) -> dict[str, Any]:
    body = {"name": f"{fonte} {uuid.uuid4().hex[:6]}", "source": fonte}
    return ok(client.post(f"{API}/integrations", json=body, headers=headers))


def _hook(client, criada, fonte, corpo, headers=None):
    url = f"{API}/hooks/{criada['integration']['id']}/{fonte}"
    base = {"X-Nagare-Token": criada["secret"], "Content-Type": "application/json"}
    return client.post(url, content=json.dumps(corpo).encode(), headers={**base, **(headers or {})})


def test_jenkins_pelo_notification_plugin(client, master, quadro) -> None:
    card = novo(client, master, quadro, "In Progress")
    criada = _fonte(client, master, "jenkins")
    corpo = {
        "name": "app-ci",
        "build": {
            "number": 12,
            "phase": "COMPLETED",
            "status": "UNSTABLE",
            "full_url": "https://jenkins/job/app-ci/12/",
            "scm": {"branch": "origin/feature/x", "commit": "abc1234"},
            "parameters": {"NAGARE_CARDS": card["key"]},
        },
    }
    url = f"{API}/hooks/{criada['integration']['id']}/jenkins"
    assert client.post(url, json=corpo, headers={"X-Nagare-Token": "errado"}).status_code == 401
    resultado = ok(_hook(client, criada, "jenkins", corpo))["results"][0]
    assert resultado["cards"] == [card["key"]]
    [espera] = esperas(client, master, card)
    assert espera["kind"] == "pipeline" and espera["subject"] == "app-ci@feature/x"
    again = ok(_hook(client, criada, "jenkins", corpo))["results"][0]
    assert again["result"] == "duplicate"


def test_argocd_app_inteiro_e_modelo_plano(client, master, quadro) -> None:
    card = novo(client, master, quadro, "In Progress")
    criada = _fonte(client, master, "argocd")
    corpo = {
        "app": {
            "metadata": {
                "name": "loja",
                "labels": {"nagare.dev/environment": "hml"},
                "annotations": {"nagare.dev/cards": card["key"], "nagare.dev/version": "2.0.1"},
            },
            "spec": {"destination": {"namespace": "loja-hml"}},
            "status": {
                "operationState": {
                    "phase": "Succeeded",
                    "finishedAt": iso(agora()),
                    "syncResult": {"revision": "f00ba12"},
                }
            },
        }
    }
    resultado = ok(_hook(client, criada, "argocd", corpo))["results"][0]
    assert resultado["cards"] == [card["key"]]
    plano = {"app": "loja", "phase": "Running", "revision": "x"}
    assert ok(_hook(client, criada, "argocd", plano))["results"] == []


def test_flux_com_token_ou_hmac(client, master, quadro) -> None:
    import hashlib
    import hmac

    card = novo(client, master, quadro, "In Progress")
    criada = _fonte(client, master, "flux")
    corpo = {
        "involvedObject": {"kind": "Kustomization", "name": "loja", "namespace": "hml"},
        "severity": "info",
        "reason": "ReconciliationSucceeded",
        "message": "aplicado",
        "metadata": {"revision": "main@sha1:abc1234", "cards": card["key"]},
        "timestamp": iso(agora()),
    }
    assert ok(_hook(client, criada, "flux", corpo))["results"][0]["cards"] == [card["key"]]
    bruto = json.dumps({**corpo, "timestamp": iso(agora() + timedelta(seconds=1))}).encode()
    assinatura = "sha256=" + hmac.new(criada["secret"].encode(), bruto, hashlib.sha256).hexdigest()
    url = f"{API}/hooks/{criada['integration']['id']}/flux"
    assert client.post(url, content=bruto, headers={"X-Signature": assinatura}).status_code == 202
    assert client.post(url, content=bruto, headers={"X-Signature": "sha256=00"}).status_code == 401


def test_tekton_binario(client, master, quadro) -> None:
    card = novo(client, master, quadro, "In Progress")
    criada = _fonte(client, master, "tekton")
    corpo = {
        "pipelineRun": {
            "metadata": {
                "name": "build-12",
                "uid": "u-12",
                "labels": {"tekton.dev/pipeline": "build"},
                "annotations": {"nagare.dev/cards": card["key"]},
            },
            "spec": {"params": [{"name": "branch", "value": "feature/y"}]},
            "status": {"startTime": iso(agora() - timedelta(hours=5))},
        }
    }
    headers = {
        "ce-type": "dev.tekton.event.pipelinerun.failed.v1",
        "ce-id": uuid.uuid4().hex,
        "ce-source": "/tekton/hml",
    }
    resultado = ok(_hook(client, criada, "tekton", corpo, headers))["results"][0]
    assert resultado["cards"] == [card["key"]]
    assert esperas(client, master, card)[0]["subject"] == "build@feature/y"


def test_spinnaker_deploy_e_pipeline(client, master, quadro) -> None:
    card = novo(client, master, quadro, "In Progress")
    criada = _fonte(client, master, "spinnaker")
    execucao = {
        "id": uuid.uuid4().hex,
        "name": "Deploy loja",
        "trigger": {"parameters": {"environment": "hml", "cards": card["key"], "version": "3"}},
        "endTime": int(agora().timestamp() * 1000),
    }
    corpo = {
        "details": {"type": "orca:pipeline:complete", "application": "loja"},
        "content": {"execution": execucao},
    }
    assert ok(_hook(client, criada, "spinnaker", corpo))["results"][0]["cards"] == [card["key"]]
    inicio = {**corpo, "details": {"type": "orca:pipeline:starting", "application": "loja"}}
    assert ok(_hook(client, criada, "spinnaker", inicio))["results"] == []


def test_fonte_nova_no_seletor_de_integracao(client, master) -> None:
    for fonte in ("jenkins", "argocd", "flux", "tekton", "spinnaker"):
        criada = _fonte(client, master, fonte)
        assert criada["integration"]["hook_url"].endswith(f"/{fonte}")
        client.delete(f"{API}/integrations/{criada['integration']['id']}", headers=master)


# ---------------------------------------------------------------------------
# ng_0014: sobe, desce e sobe de novo
# ---------------------------------------------------------------------------


def test_ng_0014_sobe_desce_e_sobe() -> None:
    import tempfile
    from pathlib import Path

    from backend.app.db import downgrade_sync, migrate_sync

    from sqlhelper import connect

    novas = {"devops_waits", "devops_work_items", "card_dependencies"}

    def tabelas(url: str) -> tuple[set[str], set[str]]:
        db = connect(url)
        try:
            nomes = {r["name"] for r in db.q("SELECT name FROM sqlite_master WHERE type='table'")}
            colunas = {r["name"] for r in db.q("PRAGMA table_info(blockers)")}
        finally:
            db.close()
        return nomes, colunas

    with tempfile.TemporaryDirectory() as pasta:
        url = f"sqlite+aiosqlite:///{(Path(pasta) / 'ida-e-volta.db').as_posix()}"
        migrate_sync(url, "ng_0014")
        nomes, colunas = tabelas(url)
        assert novas <= nomes and "origin" in colunas
        downgrade_sync(url, "ng_0013")
        nomes, colunas = tabelas(url)
        assert not novas & nomes and "origin" not in colunas
        migrate_sync(url, "head")
        assert novas <= tabelas(url)[0]
