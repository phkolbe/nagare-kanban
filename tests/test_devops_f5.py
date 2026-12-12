"""Integracao DevOps, F5 (NGK-137, plano-integracao-devops §6, DVO-17 a DVO-19, 10/12/2026).

Inteligencia do fluxo: autor pessoa, agente ou bot e a carga de revisao humana (DVO-17); o
fluxo real contra o quadro desenhado, que so sugere (DVO-18); e o alerta de piora pelos
graficos XmR, no sino e no canal, um aviso por episodio (DVO-19). As contas dos cenarios
estao nos comentarios, como pede o "pronto quando".
"""

from __future__ import annotations

import functools
import uuid
from collections.abc import Iterator
from datetime import UTC, datetime, timedelta
from typing import Any

import pytest
from backend.app.devops.agents import Patterns, classify
from backend.app.flow import xmr

from test_devops_f1 import coluna, enviar, evento, mover, rodar

API = "/api/v1"
DIA = timedelta(days=1)
HORA = timedelta(hours=1)


@pytest.fixture()
def master(auth) -> dict[str, str]:
    return auth("master")


@pytest.fixture()
def quadro(client, master) -> Iterator[dict[str, Any]]:
    """``simple``: Backlog -> In Progress (compromisso) -> Review (fila) -> Done."""
    body = {"name": f"F5 {uuid.uuid4().hex[:8]}", "kind": "operational", "template": "simple"}
    response = client.post(f"{API}/boards", json=body, headers=master)
    assert response.status_code == 201, response.text
    board = response.json()
    yield board
    client.delete(f"{API}/boards/{board['id']}?hard=true", headers=master)


@pytest.fixture()
def integracao(client, master) -> Iterator[dict[str, Any]]:
    body = {"name": f"f5 {uuid.uuid4().hex[:8]}", "source": "generic"}
    response = client.post(f"{API}/integrations", json=body, headers=master)
    assert response.status_code == 201, response.text
    created = response.json()
    yield created
    client.delete(f"{API}/integrations/{created['integration']['id']}", headers=master)


@pytest.fixture()
def padroes(client, master) -> Iterator[None]:
    """Os padroes do Nagare no comeco e no fim (o teste pode muda-los)."""
    client.delete(f"{API}/devops/agent-patterns", headers=master)
    yield
    client.delete(f"{API}/devops/agent-patterns", headers=master)


def iso(moment: datetime) -> str:
    return moment.strftime("%Y-%m-%dT%H:%M:%SZ")


def quando(evt: dict[str, Any], moment: datetime) -> dict[str, Any]:
    evt["time"] = iso(moment)
    return evt


def cartao(client, headers, board, titulo: str) -> dict[str, Any]:
    body = {"board_id": board["id"], "column_id": coluna(board, "Backlog"), "title": titulo}
    response = client.post(f"{API}/cards", json=body, headers=headers)
    assert response.status_code == 201, response.text
    return response.json()


def caminho(client, headers, board, card, db, passos: list[tuple[str, datetime]]) -> None:
    """Move o cartao pelas colunas dadas e troca as datas pelas do cenario."""
    criado = passos[0][1] - DIA
    for nome, _moment in passos:
        response = mover(client, headers, card, board, nome)
        assert response.status_code == 200, response.text
    for nome, moment in passos:
        db.ex(
            "UPDATE card_movements SET moved_at = ? WHERE card_id = ? AND to_column_id = ?",
            iso(moment),
            card["id"],
            coluna(board, nome),
        )
    entrada = dict(passos)
    db.ex(
        "UPDATE card_movements SET moved_at = ? WHERE card_id = ? AND to_column_id = ?",
        iso(criado),
        card["id"],
        coluna(board, "Backlog"),
    )
    db.ex(
        "UPDATE cards SET created_at = ?, opened_at = ?, committed_at = ?, delivered_at = ? "
        "WHERE id = ?",
        iso(criado),
        iso(criado),
        iso(entrada["In Progress"]) if "In Progress" in entrada else None,
        iso(entrada["Done"]) if "Done" in entrada else None,
        card["id"],
    )


def pr(
    key: str, numero: str, moment: datetime, tipo: str = "created", **ext: Any
) -> dict[str, Any]:
    content = {
        "_id": numero,
        "number": numero,
        "title": f"{key} pronto",
        "repository": "org/app",
    }
    if tipo == "reviewed":
        content["state"] = "approved"
    return quando(evento(f"dev.cdevents.change.{tipo}.0.2.0", content, **ext), moment)


def merge_pr(
    key: str, numero: str, moment: datetime, trailer: str | None, **ext: Any
) -> dict[str, Any]:
    mensagem = f"{key} feito\n\ncorpo"
    if trailer:
        mensagem += f"\n\nCo-Authored-By: {trailer}"
    content = {
        "_id": numero,
        "number": numero,
        "title": f"{key} pronto",
        "repository": "org/app",
        "commits": [{"id": uuid.uuid4().hex[:10], "message": mensagem}],
    }
    return quando(evento("dev.cdevents.change.merged.0.2.0", content, **ext), moment)


# ---------------------------------------------------------------------------
# DVO-17: quem escreveu
# ---------------------------------------------------------------------------


def test_classificacao_pessoa_agente_bot() -> None:
    padrao = Patterns()
    claude = {"commits": [{"coauthors": ["Claude Opus 5.5 <noreply@anthropic.com>"]}]}
    assert classify(claude, padrao) == "agent"
    # a mensagem antiga, sem os co-autores guardados, ainda traz o trailer
    antigo = {"commits": [{"message": "feito\n\nCo-Authored-By: Claude <noreply@anthropic.com>"}]}
    assert classify(antigo, padrao) == "agent"
    # o adaptador chama de bot o login com [bot]; o padrao de agente vence
    assert classify({"actor": "copilot-swe-agent[bot]", "actor_kind": "bot"}, padrao) == "agent"
    assert classify({"actor": "dependabot[bot]", "actor_kind": "bot"}, padrao) == "bot"
    assert classify({"actor": "alguem-bot[bot]"}, padrao) == "bot"
    assert classify({"actor": "paulo", "actor_kind": "agent"}, padrao) == "agent"
    assert classify({"actor": "paulo", "actor_kind": "human"}, padrao) == "human"
    assert classify({"actor": "paulo"}, padrao) == "human"
    # palavra inteira: "Claudete" nao e o Claude
    assert classify({"commits": [{"coauthors": ["Claudete <c@x.com>"]}]}, padrao) == "human"
    # o produto tira o Claude: o trailer sozinho volta a ser pessoa
    sem_claude = Patterns({"coauthors": ["Copilot"]})
    assert classify(claude, sem_claude) == "human"


def test_ingestao_guarda_os_coautores_alem_dos_300_caracteres(
    client, master, integracao, quadro, db
) -> None:
    card = cartao(client, master, quadro, "longo")
    mensagem = f"{card['key']} " + "x" * 600 + "\n\nCo-Authored-By: Claude <noreply@anthropic.com>"
    content = {
        "_id": "ab12cd34ef",
        "title": f"{card['key']} longo",
        "commits": [{"id": "ab12cd34ef", "message": mensagem}],
    }
    response = enviar(client, integracao, evento("dev.cdevents.change.merged.0.2.0", content))
    assert response.status_code == 202, response.text
    row = db.q1(
        "SELECT e.summary FROM devops_events e JOIN devops_event_cards c ON c.event_id = e.id "
        "WHERE c.card_id = ?",
        card["id"],
    )
    summary = (
        row["summary"]
        if isinstance(row["summary"], dict)
        else __import__("json").loads(row["summary"])
    )
    commit = summary["commits"][0]
    assert len(commit["message"]) == 300
    assert commit["coauthors"] == ["Claude <noreply@anthropic.com>"]


def test_painel_dos_agentes(client, master, integracao, quadro, db, padroes) -> None:
    """Tres cartoes entregues, um de cada grupo, e a revisao dos PRs.

    - A: PR 101 de agente (commit com Co-Authored-By: Claude), lead time 2 dias, revisao
      humana 5 h depois de aberto;
    - B: PR 102 de pessoa, lead time 4 dias, revisao humana 1 h depois;
    - C: PR 103 de agente e PR 104 de pessoa (misto), lead time 6 dias, devolvido uma vez;
    - D: so um PR do dependabot (fora da comparacao).
    """
    agora = datetime.now(UTC).replace(microsecond=0)
    t0 = agora - 20 * DIA
    cards = {nome: cartao(client, master, quadro, nome) for nome in "ABCD"}
    k = {nome: c["key"] for nome, c in cards.items()}
    eventos = [
        pr(k["A"], "101", t0 + HORA, actor="paulo"),
        pr(k["A"], "101", t0 + 6 * HORA, "reviewed", nagareactor="revisora"),
        merge_pr(k["A"], "101", t0 + DIA, "Claude <noreply@anthropic.com>", nagareactor="paulo"),
        pr(k["B"], "102", t0 + HORA),
        pr(k["B"], "102", t0 + 2 * HORA, "reviewed", nagareactor="revisora"),
        merge_pr(k["B"], "102", t0 + DIA, None, nagareactor="paulo"),
        merge_pr(k["C"], "103", t0 + DIA, "Claude <noreply@anthropic.com>"),
        merge_pr(k["C"], "104", t0 + 2 * DIA, None, nagareactor="paulo"),
        merge_pr(k["D"], "105", t0 + DIA, None, nagareactor="dependabot[bot]"),
    ]
    for evt in eventos:
        response = enviar(client, integracao, evt)
        assert response.status_code == 202, response.text
    for nome, dias in (("A", 2), ("B", 4), ("C", 6), ("D", 1)):
        caminho(
            client,
            master,
            quadro,
            cards[nome],
            db,
            [("In Progress", t0), ("Review", t0 + (dias - 0.5) * DIA), ("Done", t0 + dias * DIA)],
        )
    db.ex(
        "UPDATE card_movements SET rework_category = 'defect', rework_reason = 'x' "
        "WHERE card_id = ? AND to_column_id = ?",
        cards["C"]["id"],
        coluna(quadro, "Review"),
    )

    url = f"{API}/boards/{quadro['id']}/metrics/ai-agents?from={iso(t0 - DIA)[:10]}"
    painel = client.get(url, headers=master).json()
    mudancas = painel["changes"]
    # PRs 101, 103 de agente; 102, 104 de pessoa; 105 bot
    assert mudancas["by_kind"] == {"human": 2, "agent": 2, "bot": 1}
    assert mudancas["by_type"]["pr"] == {"human": 2, "agent": 2, "bot": 1}
    assert mudancas["agent_share"] == 40.0
    grupos = {g["key"]: g for g in painel["groups"]}
    assert grupos["agent"]["delivered"] == 1
    assert grupos["agent"]["lead_time_days"]["p50"] == 2.0
    assert grupos["human"]["lead_time_days"]["p50"] == 4.0
    assert grupos["mixed"]["lead_time_days"]["p50"] == 6.0
    assert grupos["mixed"]["rework_rate"] == 100.0
    assert grupos["agent"]["rework_rate"] == 0.0
    assert painel["delivered_without_code"] == 1  # o D, so de bot
    carga = painel["review_load"]
    # PR 101 pediu revisao (aberto pronto) e esperou 5 h; uma revisao humana
    assert carga["agent"]["prs"] == 2
    assert carga["agent"]["asked_review"] == 1
    assert carga["agent"]["human_reviews"] == 1
    assert carga["agent"]["wait_hours"]["p50"] == 5.0
    assert carga["human"]["wait_hours"]["p50"] == 1.0
    assert carga["share_of_human_reviews"] == 50.0
    # sem nome de pessoa em lugar nenhum
    assert "revisora" not in str(painel) and "paulo" not in str(painel)

    # o produto tira o Claude: os PRs 101 e 103 passam a ser de pessoa
    response = client.put(
        f"{API}/devops/agent-patterns",
        json={"coauthors": ["Copilot"], "agent_logins": [], "bot_logins": ["*[bot]"]},
        headers=master,
    )
    assert response.status_code == 200, response.text
    assert response.json()["is_default"] is False
    painel = client.get(url, headers=master).json()
    assert painel["changes"]["by_kind"] == {"human": 4, "agent": 0, "bot": 1}
    assert client.delete(f"{API}/devops/agent-patterns", headers=master).json()["is_default"]


def test_padroes_so_quem_administra_muda(client, auth, padroes) -> None:
    leitor = auth("viewer")
    assert client.get(f"{API}/devops/agent-patterns", headers=leitor).status_code == 200
    negado = client.put(f"{API}/devops/agent-patterns", json={"coauthors": []}, headers=leitor)
    assert negado.status_code == 403


# ---------------------------------------------------------------------------
# DVO-18: fluxo real
# ---------------------------------------------------------------------------


def test_fluxo_real_sem_amostra(client, master, quadro, db) -> None:
    t0 = datetime.now(UTC).replace(microsecond=0) - 10 * DIA
    for i in range(3):
        card = cartao(client, master, quadro, f"poucos {i}")
        caminho(client, master, quadro, card, db, [("In Progress", t0), ("Done", t0 + 2 * DIA)])
    painel = client.get(f"{API}/boards/{quadro['id']}/metrics/real-flow", headers=master).json()
    assert painel["sample_size"] == 3
    assert painel["enough_sample"] is False
    assert painel["suggestions"] == []
    assert painel["only_suggests"] is True


def test_fluxo_real_sugere_coluna_sem_uso_e_etapa_escondida(
    client, master, integracao, quadro, db
) -> None:
    """Nove cartoes vao de In Progress direto para Done, pulando Review.

    Em cinco deles o merge chega 1 dia depois de entrar em In Progress e o cartao so sai
    3 dias depois do merge: 3 dias medianos de uma etapa que o quadro nao desenha.
    """
    t0 = datetime.now(UTC).replace(microsecond=0) - 20 * DIA
    estrutura_antes = client.get(f"{API}/boards/{quadro['id']}", headers=master).json()
    for i in range(9):
        card = cartao(client, master, quadro, f"real {i}")
        inicio = t0 + i * HORA
        if i < 5:
            evt = evento(
                "dev.cdevents.change.merged.0.2.0",
                {"_id": f"m{i}", "title": f"{card['key']} pronto", "number": f"{200 + i}"},
            )
            response = enviar(client, integracao, quando(evt, inicio + DIA))
            assert response.status_code == 202, response.text
        caminho(
            client, master, quadro, card, db, [("In Progress", inicio), ("Done", inicio + 4 * DIA)]
        )
    painel = client.get(f"{API}/boards/{quadro['id']}/metrics/real-flow", headers=master).json()
    assert painel["enough_sample"] is True
    assert painel["sample_size"] == 9
    revisao = next(c for c in painel["columns"] if c["name"] == "Review")
    assert revisao["entered"] == 0
    assert revisao["crossed_without_stopping"] == 9
    tipos = {s["kind"]: s for s in painel["suggestions"]}
    assert tipos["unused_column"]["column"] == "Review"
    assert tipos["unused_column"]["cards"] == 9
    etapa = tipos["hidden_step"]
    assert etapa["column"] == "In Progress"
    assert etapa["after"] == "merged"
    assert etapa["cards"] == 5
    assert etapa["days_p50"] == 3.0
    assert painel["variants"][0]["share"] == 100.0
    pulo = next(e for e in painel["graph"] if e["kind"] == "skip")
    assert pulo["cards"] == 9
    # so sugere: o quadro nao mudou
    depois = client.get(f"{API}/boards/{quadro['id']}", headers=master).json()
    assert [c["name"] for c in depois["columns"]] == [c["name"] for c in estrutura_antes["columns"]]


# ---------------------------------------------------------------------------
# DVO-19: XmR
# ---------------------------------------------------------------------------


def test_sinais_do_fluxo_sem_semana_inteira(client, master, quadro) -> None:
    # quadro sem entrega: nenhuma semana inteira; antes quebrava no zip(strict=True)
    # (rodada de piora na hml, 11/12/2026)
    painel = client.get(f"{API}/boards/{quadro['id']}/metrics/flow-signals", headers=master)
    assert painel.status_code == 200, painel.text
    corpo = painel.json()
    assert corpo["weeks"] == 0
    assert all(grafico["points"] == [] for grafico in corpo["charts"])


def test_limites_e_regras_do_xmr() -> None:
    assert xmr.limits([3, 3, 3, 3, 3]) is None  # abaixo de 6, sem grafico
    base = [4.0, 6.0, 4.0, 6.0, 4.0, 6.0]
    lim = xmr.limits(base)
    assert lim is not None and lim.provisional and lim.baseline == 6
    assert lim.centre == 5.0 and lim.mr_bar == 2.0
    assert round(lim.upper, 2) == 10.32 and round(lim.lower, 2) == -0.32
    assert round(lim.mr_upper, 3) == 6.536
    # vazao: pior e para baixo; acima do limite e o lado bom e nao avisa
    assert xmr.evaluate("throughput", [*base, 11.0], xmr.limits([*base, 11.0])) == []
    # 20 pontos fixam os limites nos 20 primeiros
    vinte = [5.0, 6.0] * 10
    fixo = xmr.limits([*vinte, 0.0, 0.0])
    assert fixo is not None and not fixo.provisional and fixo.baseline == 20
    # ponto fora do limite (para baixo) e salto da amplitude movel
    sinais = {s.rule for s in xmr.evaluate("throughput", [*vinte, -1.0], fixo)}
    assert {"beyond_limit", "moving_range"} <= sinais
    # oito seguidos abaixo do centro (5,5)
    oito = [*vinte, 5.0, 5.0, 5.0, 5.0, 5.0, 5.0, 5.0, 5.0]
    sinais = xmr.evaluate("throughput", oito, fixo)
    corrida = next(s for s in sinais if s.rule == "run_of_eight")
    assert corrida.episode_start == 27  # o episodio comecou no oitavo ponto
    # tres de quatro mais perto do limite que do centro: idade do WIP subindo
    idade = [5.0, 6.0] * 10
    lim_idade = xmr.limits(idade)
    assert lim_idade is not None
    meio = lim_idade.centre + 1.33 * lim_idade.mr_bar  # 5,5 + 1,33 = 6,83
    serie = [*idade, 7.0, 5.0, 7.0, 7.0]
    assert meio < 7.0
    assert "three_of_four" in {s.rule for s in xmr.evaluate("wip_age", serie, lim_idade)}


@pytest.fixture()
def assinatura(client, master) -> Iterator[dict[str, Any]]:
    body = {
        "name": f"piora {uuid.uuid4().hex[:6]}",
        "url": "https://exemplo.invalid/hook",
        "event_types": ["dev.nagare.flow.degraded"],
    }
    response = client.post(f"{API}/subscriptions", json=body, headers=master)
    assert response.status_code == 201, response.text
    created = response.json()["subscription"]
    yield created
    client.delete(f"{API}/subscriptions/{created['id']}", headers=master)


def test_alerta_de_piora_dispara_uma_vez_por_episodio(
    app, client, master, quadro, db, assinatura
) -> None:
    """Oito semanas entregando 3 cartoes, e a nona sem nenhuma entrega.

    Limites provisorios dos 9 pontos: centro 24/9 = 2,67; amplitude movel media 3/8 =
    0,375; limite inferior 2,67 - 2,66 x 0,375 = 1,67. A nona semana (0) esta abaixo dele.
    O porque aponta a coluna com o trabalho mais velho: In Progress, com os dois cartoes
    parados la.
    """
    from backend.app.devops.degraded import check_degraded

    hoje = datetime.now(UTC).replace(hour=12, minute=0, second=0, microsecond=0)
    segunda = hoje - timedelta(days=hoje.weekday())
    inicio = segunda - 9 * 7 * DIA  # nove semanas inteiras antes desta
    for semana in range(8):
        for j in range(3):
            card = cartao(client, master, quadro, f"s{semana}-{j}")
            entrada = inicio + semana * 7 * DIA + timedelta(hours=10 + j)
            caminho(
                client,
                master,
                quadro,
                card,
                db,
                [("In Progress", entrada), ("Done", entrada + DIA)],
            )
    parados = []
    for j in range(2):
        card = cartao(client, master, quadro, f"parado {j}")
        caminho(client, master, quadro, card, db, [("In Progress", inicio + 8 * 7 * DIA - DIA)])
        db.ex("UPDATE cards SET assignee_id = NULL WHERE id = ?", card["id"])
        parados.append(card["key"])

    painel = client.get(f"{API}/boards/{quadro['id']}/metrics/flow-signals", headers=master).json()
    vazao = next(c for c in painel["charts"] if c["series"] == "throughput")
    assert [p["value"] for p in vazao["points"]] == [3.0] * 8 + [0.0]
    assert vazao["limits"]["provisional"] is True
    assert vazao["limits"]["lower"] == 1.67
    alerta = next(
        a for a in painel["alerts"] if a["series"] == "throughput" and a["rule"] == "beyond_limit"
    )
    assert alerta["why"]["column"] == "In Progress"
    assert sorted(c["key"] for c in alerta["why"]["cards"]) == sorted(parados)

    agora = iso(datetime.now(UTC))
    contou = rodar(app, functools.partial(check_degraded, now=agora))
    assert contou >= 1
    avisos = db.q(
        "SELECT title, body, link FROM notifications WHERE kind = 'flow_degraded' AND link LIKE ?",
        f"%/metrics/{quadro['id']}%",
    )
    assert avisos, "o master recebe o aviso no sino"
    assert any("In Progress" in (a["body"] or "") for a in avisos)
    fila = db.q(
        "SELECT payload FROM webhook_outbox WHERE subscription_id = ? AND event = ?",
        assinatura["id"],
        "dev.nagare.flow.degraded",
    )
    assert fila, "a assinatura do canal recebe o evento"
    quantos = len(avisos)
    # a segunda rodada nao repete o mesmo episodio
    rodar(app, functools.partial(check_degraded, now=agora))
    de_novo = db.q(
        "SELECT id FROM notifications WHERE kind = 'flow_degraded' AND link LIKE ?",
        f"%/metrics/{quadro['id']}%",
    )
    assert len(de_novo) == quantos
