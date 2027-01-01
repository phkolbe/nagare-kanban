"""O portfolio, fatia 1 (NGK-149, decisoes-nagare §38, PF1-PF15, 28/12/2026).

- o projeto anda por fases editaveis, com limite, compromisso e entrega; a fase manda na situacao;
- on hold guarda a fase, nao ocupa vaga, e a volta devolve a fase guardada;
- voltar, encerrar e passar do limite pedem motivo; encerrar espera os cartoes em andamento;
- posicionar quem ja existia guarda as datas reais como informadas, e nao inventa nenhuma;
- a fila junta as colunas marcadas e os bloqueados, do mais antigo ao mais novo;
- so no Nagare sozinho; nasce desligado e, desligado, nada muda.
"""

# ruff: noqa: F811 (as fixtures importadas de outro modulo)

from __future__ import annotations

import uuid
from collections.abc import Iterator
from datetime import UTC, date, datetime, timedelta
from typing import Any

import pytest

from sqlhelper import Database
from test_devops_f1 import API, coluna, master, mover, quadro  # noqa: F401 (fixtures)
from test_mcp_completo import cliente, mcp  # noqa: F401 (fixtures)
from test_projeto_em_espera import cartao, projetos  # noqa: F401 (fixtures)

FLAG = "project_portfolio"


@pytest.fixture()
def ligado(client, master, db: Database) -> Iterator[dict[str, dict[str, Any]]]:
    """Portfolio ligado, com as fases de partida por chave; no fim tudo volta."""
    fases = db.q("SELECT * FROM project_phases")
    # Os projetos da semente saem da conta: os limites aqui valem so para os do teste.
    semente = db.q("SELECT id, status, archived FROM projects")
    for p in semente:
        db.ex("UPDATE projects SET archived = ? WHERE id = ?", True, p["id"])
    assert ligar(client, master).status_code == 200
    yield {f["key"]: f for f in portfolio(client, master)["phases"]}
    ligar(client, master, False)
    db.ex("DELETE FROM project_phase_changes")
    db.ex("DELETE FROM project_phases WHERE key LIKE 'phase_%'")
    for f in fases:
        db.ex(
            "UPDATE project_phases SET name = ?, status = ?, position = ?, limit_max = ?,"
            " is_commitment = ?, is_delivery = ?, archived = ? WHERE id = ?",
            f["name"],
            f["status"],
            f["position"],
            f["limit_max"],
            bool(f["is_commitment"]),
            bool(f["is_delivery"]),
            bool(f["archived"]),
            f["id"],
        )
    db.ex("UPDATE product_settings SET portfolio_limit_policy = NULL")
    db.ex("UPDATE columns SET waits_for_person = ?", False)
    for p in semente:
        db.ex(
            "UPDATE projects SET archived = ?, status = ?, phase_id = NULL WHERE id = ?",
            bool(p["archived"]),
            p["status"],
            p["id"],
        )


def ligar(client, headers, sim: bool = True):
    return client.put(f"{API}/portfolio/enabled", json={"enabled": sim}, headers=headers)


def portfolio(client, headers) -> dict[str, Any]:
    resposta = client.get(f"{API}/portfolio", headers=headers)
    assert resposta.status_code == 200, resposta.text
    return resposta.json()


def ir(client, headers, projeto, fase: str, **extra: Any):
    return client.post(
        f"{API}/projects/{projeto['id']}/phase",
        json={"phase_id": fase, **extra},
        headers=headers,
    )


def foi(resposta) -> dict[str, Any]:
    assert resposta.status_code in (200, 201), resposta.text
    return resposta.json()


def erro(resposta, status: int, codigo: str) -> dict[str, Any]:
    assert resposta.status_code == status, resposta.text
    corpo = resposta.json()["error"]
    assert corpo["code"] == codigo, corpo
    return corpo["details"]


def ver(client, headers, projeto) -> dict[str, Any]:
    return foi(client.get(f"{API}/projects/{projeto['id']}/phase-history", headers=headers))


def situar(client, headers, projeto, **corpo: Any):
    return client.patch(f"{API}/projects/{projeto['id']}", json=corpo, headers=headers)


def antigo(db: Database, projeto, status: str = "active") -> dict[str, Any]:
    """Um projeto de antes do portfolio: sem fase nem historia."""
    db.ex(
        "UPDATE projects SET phase_id = NULL, phase_since = NULL, phase_committed_at = NULL,"
        " phase_delivered_at = NULL, status = ? WHERE id = ?",
        status,
        projeto["id"],
    )
    db.ex("DELETE FROM project_phase_changes WHERE project_id = ?", projeto["id"])
    return projeto


def dia(atras: int) -> str:
    return (date.today() - timedelta(days=atras)).isoformat()


# ------------------------------------------------------------------ desligado, nada muda


CAMPOS_DO_PROJETO = {
    "id", "name", "key", "color", "description", "status", "owner_id", "owner_name",
    "started_at", "target_date", "created_at", "archived", "client_name", "external_url",
    "managed_elsewhere", "on_hold_since", "on_hold_reason", "card_count", "sealed_count",
    "opened_count", "delivered_count", "in_flight_count", "forecast_health",
}  # fmt: skip


def test_nasce_desligado_e_nada_muda(client, auth, master, db, quadro, projetos) -> None:
    efetivas = client.get(f"{API}/flags/effective", headers=master).json()
    assert efetivas[FLAG] is False
    linha = db.q1("SELECT * FROM feature_flags WHERE key = ?", FLAG)
    assert (bool(linha["is_enabled"]), linha["min_plan"]) == (False, "enterprise")

    # O projeto nasce ativo, aceita qualquer situacao sem motivo e com cartao em andamento.
    p = projetos(phase_id="building", phase_reason="ignorado")
    assert p["status"] == "active" and set(p) == CAMPOS_DO_PROJETO
    cartao(client, master, quadro, p, "In Progress")
    for status in ("discovery", "active", "on_hold", "active", "done", "discovery", "cancelled"):
        mudou = foi(situar(client, master, p, status=status, phase_reason="ignorado"))
        assert mudou["status"] == status and set(mudou) == CAMPOS_DO_PROJETO
    linha = db.q1("SELECT * FROM projects WHERE id = ?", p["id"])
    assert [linha[c] for c in linha if c.startswith("phase_")] == [None] * 4
    assert db.q("SELECT id FROM project_phase_changes WHERE project_id = ?", p["id"]) == []

    # Coluna e quadro respondem o mesmo de antes; as rotas novas recusam.
    vista = client.get(f"{API}/boards/{quadro['id']}/view", headers=master)
    assert "waits_for_person" not in vista.text and "phase" not in vista.text
    url = f"{API}/projects/{p['id']}"
    for resposta in (
        client.get(f"{API}/portfolio", headers=master),
        client.get(f"{API}/portfolio/waiting", headers=master),
        client.put(f"{API}/portfolio/phases", json={"phases": []}, headers=master),
        client.patch(f"{API}/portfolio/settings", json={"limit_policy": "block"}, headers=master),
        client.get(f"{url}/phase-history", headers=master),
        client.post(f"{url}/phase", json={"phase_id": "building"}, headers=master),
        client.post(f"{url}/position", json={"phase_id": "building"}, headers=master),
        client.put(f"{url}/phase-dates", json={"dates": {}}, headers=master),
        client.get(f"{API}/boards/{quadro['id']}/waiting-columns", headers=master),
        client.put(
            f"{API}/boards/{quadro['id']}/waiting-columns", json={"column_ids": []}, headers=master
        ),
    ):
        erro(resposta, 403, "feature_disabled")


def test_ligar_e_do_administrador_e_do_plano(client, auth, master, db, ligado) -> None:
    ligar(client, master, False)
    for papel in ("viewer", "editor"):
        assert foi(client.get(f"{API}/portfolio/status", headers=auth(papel))) == {
            "available": True,
            "enabled": False,
            "can_switch": False,
            "min_plan": "enterprise",
        }
        erro(ligar(client, auth(papel)), 403, "insufficient_role")
    assert foi(ligar(client, auth("administrator")))["enabled"] is True
    ligar(client, master, False)

    # Fora do plano, nem ligar; desligar pode sempre.
    planos = {p["slug"]: p["id"] for p in db.q("SELECT id, slug FROM plans")}
    antes = db.q1("SELECT active_plan_id FROM workspace")["active_plan_id"]
    db.ex("UPDATE workspace SET active_plan_id = ?", planos["free"])
    try:
        estado = foi(client.get(f"{API}/portfolio/status", headers=master))
        assert (estado["available"], estado["enabled"]) == (False, False)
        erro(ligar(client, master), 403, "plan_upgrade_required")
        assert ligar(client, master, False).status_code == 200
    finally:
        db.ex("UPDATE workspace SET active_plan_id = ?", antes)


def test_so_no_nagare_sozinho(client, auth, master, db, ligado) -> None:
    """PF9: num produto da Pampufa ele nao existe, nem para o master, nem ligado aqui."""
    la = {**master, "X-Produto": "sr-adv"}
    assert client.get(f"{API}/flags/effective", headers=la).json()[FLAG] is False
    estado = foi(client.get(f"{API}/portfolio/status", headers=la))
    assert not any(estado[c] for c in ("available", "enabled", "can_switch"))
    erro(client.get(f"{API}/portfolio", headers=la), 403, "feature_disabled")
    erro(ligar(client, la), 409, "flag_standalone_only")
    recusa = client.patch(f"{API}/flags/{FLAG}", json={"is_enabled": True}, headers=la)
    erro(recusa, 409, "flag_standalone_only")
    # Nem com a chave gravada a forca no produto.
    assert client.get(f"{API}/flags/effective", headers=master).json()[FLAG] is True


def test_projeto_de_outro_modulo_fica_de_fora(client, master, db, ligado, projetos) -> None:
    p = antigo(db, projetos())
    db.ex("UPDATE projects SET external_source = 'sradv' WHERE id = ?", p["id"])
    tudo = portfolio(client, master)
    assert p["id"] not in {x["id"] for x in [*tudo["projects"], *tudo["to_place"]]}
    erro(
        client.post(
            f"{API}/projects/{p['id']}/position", json={"phase_id": "building"}, headers=master
        ),
        409,
        "project_managed_elsewhere",
    )
    assert ver(client, master, p)["in_portfolio"] is False


# ------------------------------------------------------------------ nascer e andar


def test_as_seis_fases_de_partida(client, auth, master, ligado) -> None:
    fases = portfolio(client, auth("viewer"))
    assert fases["can_edit"] is False and fases["limit_policy"] == "signal"
    assert [(f["key"], f["status"], f["limit_max"]) for f in fases["phases"]] == [
        ("idea", "discovery", None),
        ("validation", "discovery", 3),
        ("building", "active", 5),
        ("live", "active", None),
        ("evolution", "active", None),
        ("closed", "closed", None),
    ]
    assert [f["key"] for f in fases["phases"] if f["is_commitment"]] == ["building"]
    assert [f["key"] for f in fases["phases"] if f["is_delivery"]] == ["live"]
    assert [f["label"] for f in fases["phases"]] in (
        ["Ideia", "Validação", "Construção", "No ar", "Evolução", "Encerrado"],
        ["Idea", "Validation", "Building", "Live", "Evolution", "Closed"],
    )


def test_projeto_novo_nasce_na_primeira_fase_ou_na_escolhida(
    client, master, ligado, projetos
) -> None:
    ideia = projetos()
    assert ideia["status"] == "discovery"
    detalhe = ver(client, master, ideia)
    assert detalhe["phase"]["key"] == "idea"
    assert [(h["kind"], h["to_phase_id"], h["informed"]) for h in detalhe["history"]] == [
        ("created", ligado["idea"]["id"], False)
    ]
    assert detalhe["project"]["phase_since"] == ideia["created_at"]

    escolhida = projetos(phase_id="building")
    assert escolhida["status"] == "active"
    detalhe = ver(client, master, escolhida)["project"]
    assert detalhe["phase_committed_at"] and detalhe["phase_delivered_at"] is None

    # Quem manda a situacao pela API cai na primeira fase dela.
    assert ver(client, master, projetos(status="active"))["phase"]["key"] == "building"
    assert ver(client, master, projetos(status="done"))["phase"]["key"] == "closed"
    espera = projetos(status="on_hold", on_hold_reason="Verba")
    assert (espera["status"], espera["on_hold_reason"]) == ("on_hold", "Verba")
    assert ver(client, master, espera)["phase"]["key"] == "idea"
    corpo = {"name": "X", "key": "XPTO1", "phase_id": "nada"}
    erro(client.post(f"{API}/projects", json=corpo, headers=master), 400, "phase_not_found")


def test_a_fase_manda_na_situacao_e_marca_compromisso_e_entrega_uma_vez(
    client, auth, master, ligado, projetos
) -> None:
    p = projetos()
    foi(ir(client, master, p, "validation"))
    andou = foi(ir(client, auth("administrator"), p, "building"))
    assert andou["project"]["status"] == "active"
    compromisso = andou["project"]["phase_committed_at"]
    assert compromisso and andou["project"]["phase_delivered_at"] is None
    entregue = foi(ir(client, master, p, "live"))["project"]
    assert entregue["phase_delivered_at"]

    # Voltar pede motivo e nao apaga as primeiras datas.
    assert erro(ir(client, master, p, "validation"), 400, "phase_reason_required")["why"] == [
        "backward"
    ]
    erro(ir(client, master, p, "validation", reason="   "), 400, "phase_reason_required")
    voltou = foi(ir(client, master, p, "validation", reason="  Faltou   ouvir gente "))
    assert voltou["project"]["status"] == "discovery"
    assert voltou["project"]["phase_committed_at"] == compromisso
    assert voltou["project"]["phase_delivered_at"] == entregue["phase_delivered_at"]
    ultima = voltou["history"][0]
    assert (ultima["is_backward"], ultima["reason"]) == (True, "Faltou ouvir gente")
    assert ultima["actor_name"] and ultima["from_phase_id"] == ligado["live"]["id"]
    assert len(voltou["history"]) == 5

    # Soltar na mesma fase nao escreve nada.
    assert len(foi(ir(client, master, p, "validation"))["history"]) == 5


def test_pular_a_construcao_marca_as_duas_datas(client, master, ligado, projetos) -> None:
    p = foi(ir(client, master, projetos(), "evolution"))["project"]
    assert p["phase_committed_at"] == p["phase_delivered_at"] == p["phase_since"]


def test_so_master_e_administrador_mudam(client, auth, master, ligado, projetos, quadro) -> None:
    p = projetos()
    url = f"{API}/projects/{p['id']}"
    for papel in ("editor", "viewer"):
        quem = auth(papel)
        assert portfolio(client, quem)["can_edit"] is False
        assert ver(client, quem, p)["phase"]["key"] == "idea"
        assert client.get(f"{API}/portfolio/waiting", headers=quem).status_code == 200
        for resposta in (
            ir(client, quem, p, "validation"),
            client.post(f"{url}/position", json={"phase_id": "idea"}, headers=quem),
            client.put(f"{url}/phase-dates", json={"dates": {}}, headers=quem),
            client.patch(f"{API}/portfolio/settings", json={"limit_policy": "block"}, headers=quem),
            client.put(
                f"{API}/portfolio/phases",
                json={"phases": lista(ligado)},
                headers=quem,
            ),
            client.put(
                f"{API}/boards/{quadro['id']}/waiting-columns",
                json={"column_ids": []},
                headers=quem,
            ),
        ):
            erro(resposta, 403, "insufficient_role")


# ------------------------------------------------------------------ limite


def test_acima_do_limite_pede_motivo_e_marca_a_fase(client, master, ligado, projetos) -> None:
    for _ in range(3):
        foi(ir(client, master, projetos(), "validation"))
    quarto = projetos()
    detalhes = erro(ir(client, master, quarto, "validation"), 400, "phase_reason_required")
    assert detalhes["why"] == ["over_limit"]
    dentro = foi(ir(client, master, quarto, "validation", reason="Cliente esperando"))
    assert dentro["history"][0]["over_limit"] is True
    assert (dentro["phase"]["count"], dentro["phase"]["over"]) == (0, False), "sem contagem aqui"
    fase = portfolio(client, master)["phases"][1]
    assert (fase["count"], fase["over"]) == (4, True)
    corpo = {"name": "Mais um", "key": "MAIS1", "phase_id": "validation"}
    erro(client.post(f"{API}/projects", json=corpo, headers=master), 400, "phase_reason_required")


def test_o_administrador_troca_para_bloquear(client, auth, master, ligado, projetos) -> None:
    primeiros = [projetos(phase_id="validation") for _ in range(3)]
    p = projetos()
    trocou = client.patch(
        f"{API}/portfolio/settings", json={"limit_policy": "block"}, headers=auth("administrator")
    )
    assert foi(trocou) == {"limit_policy": "block"}
    detalhes = erro(
        ir(client, master, p, "validation", reason="Mesmo assim"), 409, "phase_limit_exceeded"
    )
    assert (detalhes["count"], detalhes["limit"]) == (3, 3)
    corpo = {"name": "Mais um", "key": "MAIS2", "phase_id": "validation"}
    erro(client.post(f"{API}/projects", json=corpo, headers=master), 409, "phase_limit_exceeded")

    # Em espera libera a vaga; e a volta confere a vaga de novo.
    foi(situar(client, master, primeiros[0], status="on_hold"))
    foi(ir(client, master, p, "validation"))
    erro(situar(client, master, primeiros[0], status="active"), 409, "phase_limit_exceeded")
    linha = foi(client.get(f"{API}/projects/{primeiros[0]['id']}", headers=master))
    assert linha["status"] == "on_hold", "recusado, segue em espera"


# ------------------------------------------------------------------ em espera


def test_em_espera_guarda_a_fase_e_volta_para_ela(client, master, ligado, projetos, quadro) -> None:
    p = projetos()
    foi(ir(client, master, p, "validation"))
    parado = cartao(client, master, quadro, p)
    foi(situar(client, master, p, status="on_hold", on_hold_reason="Verba"))
    detalhe = ver(client, master, p)
    assert detalhe["phase"]["key"] == "validation"
    assert (detalhe["history"][0]["kind"], detalhe["history"][0]["reason"]) == ("hold", "Verba")
    fase = portfolio(client, master)["phases"][1]
    assert (fase["count"], fase["on_hold_count"]) == (0, 1)
    # Pausa de verdade (NGK-245): nem o cartao, nem a fase.
    assert mover(client, master, parado, quadro, "In Progress").status_code == 409
    erro(ir(client, master, p, "building"), 409, "project_on_hold")

    # "active" devolve a fase guardada: segue em descoberta, sem compromisso inventado.
    voltou = foi(situar(client, master, p, status="active"))
    assert (voltou["status"], voltou["on_hold_since"]) == ("discovery", None)
    detalhe = ver(client, master, p)
    assert detalhe["phase"]["key"] == "validation"
    assert detalhe["history"][0]["kind"] == "resumed"
    assert detalhe["project"]["phase_committed_at"] is None


def test_volta_da_espera_acima_do_limite_pede_motivo(client, master, ligado, projetos) -> None:
    p = projetos(phase_id="validation")
    foi(situar(client, master, p, status="on_hold"))
    for _ in range(3):
        projetos(phase_id="validation")
    erro(situar(client, master, p, status="active"), 400, "phase_reason_required")
    foi(situar(client, master, p, status="active", phase_reason="Voltou a verba"))
    assert ver(client, master, p)["history"][0]["over_limit"] is True


# ------------------------------------------------------------------ situacao pela API


def test_mudar_a_situacao_pela_api_leva_a_primeira_fase_dela(
    client, master, ligado, projetos
) -> None:
    p = projetos()
    assert foi(situar(client, master, p, status="active"))["status"] == "active"
    detalhe = ver(client, master, p)
    assert detalhe["phase"]["key"] == "building" and detalhe["project"]["phase_committed_at"]
    # Ja da essa situacao: nada muda.
    foi(ir(client, master, p, "evolution"))
    foi(situar(client, master, p, status="active", name="Outro nome"))
    assert ver(client, master, p)["phase"]["key"] == "evolution"

    detalhes = erro(situar(client, master, p, status="done"), 400, "phase_reason_required")
    assert detalhes["why"] == ["closing"]
    foi(situar(client, master, p, status="done", phase_reason="Entregue"))
    assert ver(client, master, p)["phase"]["key"] == "closed"
    # Concluido <-> cancelado: a mesma fase, outro fim, com motivo.
    erro(situar(client, master, p, status="cancelled"), 400, "phase_reason_required")
    foi(situar(client, master, p, status="cancelled", phase_reason="Na verdade parou"))
    assert ver(client, master, p)["history"][0]["kind"] == "outcome"
    erro(situar(client, master, p, status="on_hold"), 409, "project_closed")

    # Reabrir e voltar de fase.
    erro(situar(client, master, p, status="active"), 400, "phase_reason_required")
    foi(situar(client, master, p, status="active", phase_reason="Reabriu"))
    assert ver(client, master, p)["phase"]["key"] == "building"


def test_da_espera_para_descoberta_volta_e_anda(client, master, ligado, projetos) -> None:
    p = projetos(phase_id="building")
    foi(situar(client, master, p, status="on_hold"))
    erro(situar(client, master, p, status="discovery"), 400, "phase_reason_required")
    assert ver(client, master, p)["project"]["status"] == "on_hold", "nada pela metade"
    foi(situar(client, master, p, status="discovery", phase_reason="Repensar"))
    detalhe = ver(client, master, p)
    assert detalhe["phase"]["key"] == "idea"
    assert [h["kind"] for h in detalhe["history"][:2]] == ["moved", "resumed"]


# ------------------------------------------------------------------ encerrar


def test_encerrar_espera_os_cartoes_em_andamento(client, master, ligado, projetos, quadro) -> None:
    p = projetos(phase_id="building")
    andando = cartao(client, master, quadro, p, "In Progress")
    cartao(client, master, quadro, p)  # o backlog pode ficar
    erro(ir(client, master, p, "closed", reason="Fim"), 400, "phase_outcome_required")
    detalhes = erro(
        ir(client, master, p, "closed", reason="Fim", outcome="done"),
        409,
        "project_has_cards_in_progress",
    )
    assert [c["key"] for c in detalhes["cards"]] == [andando["key"]]
    assert detalhes["cards"][0]["board_name"] and detalhes["cards"][0]["column_name"]
    assert [c["key"] for c in ver(client, master, p)["cards_in_progress"]] == [andando["key"]]
    erro(
        situar(client, master, p, status="done", phase_reason="Fim"),
        409,
        "project_has_cards_in_progress",
    )
    # Em espera tambem nao se encerra por cima deles.
    foi(situar(client, master, p, status="on_hold"))
    erro(
        ir(client, master, p, "closed", reason="Fim", outcome="cancelled"),
        409,
        "project_has_cards_in_progress",
    )
    foi(situar(client, master, p, status="active"))

    assert mover(client, master, andando, quadro, "Done").status_code == 200
    erro(ir(client, master, p, "closed", outcome="done"), 400, "phase_reason_required")
    fim = foi(ir(client, master, p, "closed", outcome="done", reason="Entregue"))
    assert fim["project"]["status"] == "done"
    assert fim["project"]["phase_delivered_at"] is None, "encerrar nao inventa a entrega"


def test_encerrar_em_espera_sem_cartao_limpa_a_espera(client, master, ligado, projetos) -> None:
    p = projetos()
    foi(situar(client, master, p, status="on_hold", on_hold_reason="Verba"))
    fim = foi(ir(client, master, p, "closed", outcome="cancelled", reason="Sem verba"))["project"]
    assert (fim["status"], fim["on_hold_since"], fim["on_hold_reason"]) == ("cancelled", None, None)


# ------------------------------------------------------------------ posicionar


def posicionar(client, headers, projeto, fase: str, dates=None, **extra: Any):
    return client.post(
        f"{API}/projects/{projeto['id']}/position",
        json={"phase_id": fase, "dates": dates or {}, **extra},
        headers=headers,
    )


def test_posicionar_guarda_as_datas_reais_como_informadas(
    client, master, db, ligado, projetos
) -> None:
    p = antigo(db, projetos())
    tudo = portfolio(client, master)
    falta = next(x for x in tudo["to_place"] if x["id"] == p["id"])
    assert falta["suggested_phase_id"] == ligado["building"]["id"]
    erro(ir(client, master, p, "building"), 409, "project_not_placed")

    datas = {"idea": dia(90), "building": dia(40), "live": dia(10)}
    detalhe = foi(posicionar(client, master, p, "live", datas))
    projeto = detalhe["project"]
    assert projeto["status"] == "active" and detalhe["phase"]["key"] == "live"
    assert projeto["phase_committed_at"][:10] == dia(40)
    assert projeto["phase_delivered_at"][:10] == projeto["phase_since"][:10] == dia(10)
    assert [(h["kind"], h["informed"], h["at"][:10]) for h in detalhe["history"]] == [
        ("positioned", True, dia(10)),
        ("positioned", True, dia(40)),
        ("positioned", True, dia(90)),
    ]
    assert all(h["recorded_at"][:10] >= dia(1) for h in detalhe["history"])
    erro(posicionar(client, master, p, "idea"), 409, "project_already_placed")


def test_data_que_ninguem_sabe_fica_vazia(client, master, db, ligado, projetos) -> None:
    p = antigo(db, projetos())
    projeto = foi(posicionar(client, master, p, "live"))["project"]
    assert projeto["phase_since"] is None
    assert projeto["phase_committed_at"] is None and projeto["phase_delivered_at"] is None
    # Seguir adiante tambem nao inventa: ele ja tinha passado por la, sem data.
    projeto = foi(ir(client, master, p, "evolution"))["project"]
    assert projeto["phase_since"]
    assert projeto["phase_committed_at"] is None and projeto["phase_delivered_at"] is None


def test_datas_recusadas(client, master, db, ligado, projetos) -> None:
    p = antigo(db, projetos())
    for datas, codigo in (
        ({"building": dia(-2)}, "phase_date_in_future"),
        ({"building": "ontem"}, "invalid_date"),
        ({"live": dia(3)}, "phase_date_after_current"),
        ({"idea": dia(3), "building": dia(5)}, "phase_dates_out_of_order"),
        ({"nada": dia(3)}, "phase_not_found"),
    ):
        erro(posicionar(client, master, p, "building", datas), 400, codigo)
    assert ver(client, master, p)["history"] == []


def test_posicionar_nao_pede_motivo_nem_bloqueia(client, master, db, ligado, projetos) -> None:
    client.patch(f"{API}/portfolio/settings", json={"limit_policy": "block"}, headers=master)
    for _ in range(4):
        foi(posicionar(client, master, antigo(db, projetos(), "discovery"), "validation"))
    fase = portfolio(client, master)["phases"][1]
    assert (fase["count"], fase["over"]) == (4, True)


def test_posicionar_encerrado_e_em_espera(client, master, db, ligado, projetos, quadro) -> None:
    feito = antigo(db, projetos(), "cancelled")
    assert (
        foi(posicionar(client, master, feito, "closed", {"closed": dia(5)}))["project"]["status"]
        == "cancelled"
    )
    parado = antigo(db, projetos(), "on_hold")
    assert foi(posicionar(client, master, parado, "building"))["project"]["status"] == "on_hold"
    vivo = antigo(db, projetos())
    cartao(client, master, quadro, vivo, "In Progress")
    erro(posicionar(client, master, vivo, "closed"), 400, "phase_outcome_required")
    erro(
        posicionar(client, master, vivo, "closed", outcome="done"),
        409,
        "project_has_cards_in_progress",
    )


def test_situacao_mudada_com_o_portfolio_desligado_pede_posicao_de_novo(
    client, master, ligado, projetos
) -> None:
    p = projetos(phase_id="building")
    ligar(client, master, False)
    foi(situar(client, master, p, status="discovery"))
    ligar(client, master)
    tudo = portfolio(client, master)
    assert p["id"] in {x["id"] for x in tudo["to_place"]}
    assert ver(client, master, p)["phase"] is None
    compromisso = ver(client, master, p)["project"]["phase_committed_at"]
    depois = foi(posicionar(client, master, p, "building", {"building": dia(30)}))
    assert depois["project"]["phase_committed_at"] == compromisso, "o registrado nao se apaga"


def test_corrigir_as_datas_informadas(client, master, db, ligado, projetos) -> None:
    p = antigo(db, projetos())
    foi(posicionar(client, master, p, "building", {"building": dia(40)}))
    url = f"{API}/projects/{p['id']}/phase-dates"
    novo = foi(
        client.put(url, json={"dates": {"idea": dia(80), "building": dia(50)}}, headers=master)
    )
    assert novo["project"]["phase_committed_at"][:10] == dia(50)
    assert novo["project"]["phase_since"][:10] == dia(50)
    assert [h["at"][:10] for h in novo["history"]] == [dia(50), dia(80)]

    # Depois de andar, o que foi registrado nao muda; o informado ainda se corrige.
    foi(ir(client, master, p, "live"))
    desde = ver(client, master, p)["project"]["phase_since"]
    novo = foi(client.put(url, json={"dates": {}}, headers=master))
    assert novo["project"]["phase_since"] == desde == novo["project"]["phase_delivered_at"]
    assert novo["project"]["phase_committed_at"] is None
    assert [h["kind"] for h in novo["history"]] == ["moved", "positioned"]

    nascido = projetos()
    url = f"{API}/projects/{nascido['id']}/phase-dates"
    erro(client.put(url, json={"dates": {}}, headers=master), 409, "no_informed_dates")


# ------------------------------------------------------------------ editar as fases


def lista(fases: dict[str, dict[str, Any]]) -> list[dict[str, Any]]:
    campos = ("id", "name", "status", "limit_max", "is_commitment", "is_delivery")
    return [{c: f[c] for c in campos} for f in fases.values()]


def gravar(client, headers, fases):
    return client.put(f"{API}/portfolio/phases", json={"phases": fases}, headers=headers)


def test_editar_as_fases(client, auth, ligado) -> None:
    fases = lista(ligado)
    fases[1] |= {"name": "Provar", "limit_max": 7}
    fases.insert(4, {"name": "Escala", "status": "active", "limit_max": 2})
    del fases[0]
    depois = foi(gravar(client, auth("administrator"), fases))["phases"]
    assert [f["name"] or f["key"] for f in depois] == [
        "Provar",
        "building",
        "live",
        "Escala",
        "evolution",
        "closed",
    ]
    assert depois[0]["limit_max"] == 7 and depois[0]["key"] == "validation"
    assert [f["position"] for f in depois] == [0, 1, 2, 3, 4, 5]
    # Vazio num nome de partida volta ao nome padrao.
    fases = [{c: f[c] for c in lista(ligado)[0]} for f in depois]
    fases[0]["name"] = None
    assert foi(gravar(client, auth("administrator"), fases))["phases"][0]["name"] is None


def test_a_estrutura_das_fases_se_mantem(client, master, ligado) -> None:
    def com(**por_indice: dict[str, Any]) -> list[dict[str, Any]]:
        fases = lista(ligado)
        for indice, campos in por_indice.items():
            fases[int(indice[1:])] |= campos
        return fases

    nova = {"name": "X", "status": "discovery"}
    casos = [
        ("commitment", com(_2={"is_commitment": False})),
        ("commitment", com(_4={"is_commitment": True})),
        ("delivery", com(_3={"is_delivery": False})),
        ("delivery_first", com(_2={"is_commitment": False}, _4={"is_commitment": True})),
        ("closing", lista(ligado)[:5]),
        ("order", [*lista(ligado)[1:], lista(ligado)[0]]),
        ("closed_limit", com(_5={"limit_max": 2})),
        ("name", [{"status": "discovery"}, *lista(ligado)]),
        ("repeated_name", com(_0={"name": "Mesmo"}, _1={"name": "mesmo"})),
        ("repeated", [lista(ligado)[0], *lista(ligado)]),
        ("unknown", [{**nova, "id": str(uuid.uuid4())}, *lista(ligado)]),
        ("too_many", [*({**nova, "name": f"F{i}"} for i in range(9)), *lista(ligado)]),
    ]  # fmt: skip
    for porque, fases in casos:
        assert erro(gravar(client, master, fases), 400, "invalid_phases")["why"] == porque
    assert [f["key"] for f in portfolio(client, master)["phases"]] == list(ligado)


def test_fase_com_projeto_nao_sai_nem_muda_de_situacao(client, master, ligado, projetos) -> None:
    p = projetos()
    foi(situar(client, master, p, status="on_hold"))  # em espera tambem conta
    fases = lista(ligado)
    assert erro(gravar(client, master, fases[1:]), 409, "phase_in_use")["count"] == 1
    trocada = [{**fases[0], "status": "active"}, *fases[2:]]
    erro(gravar(client, master, trocada), 409, "phase_in_use")
    foi(situar(client, master, p, status="active"))
    foi(ir(client, master, p, "validation"))
    foi(gravar(client, master, fases[1:]))
    # A historia guarda o nome da fase que saiu.
    assert ver(client, master, p)["history"][-1]["to_phase"]


# ------------------------------------------------------------------ a fila de espera


def marcar(client, headers, board, *nomes: str):
    return client.put(
        f"{API}/boards/{board['id']}/waiting-columns",
        json={"column_ids": [coluna(board, n) for n in nomes]},
        headers=headers,
    )


def fila(client, headers, **filtros: Any) -> list[dict[str, Any]]:
    resposta = client.get(f"{API}/portfolio/waiting", params=filtros, headers=headers)
    return foi(resposta)["items"]


def test_marcar_as_colunas(client, auth, master, ligado, quadro) -> None:
    estado = foi(marcar(client, auth("administrator"), quadro, "Review"))
    assert [c["name"] for c in estado["items"] if c["waits_for_person"]] == ["Review"]
    # So entre o envelope e a entrega; e nada pela metade.
    erro(marcar(client, master, quadro, "In Progress", "Done"), 400, "column_cannot_wait")
    url = f"{API}/boards/{quadro['id']}/waiting-columns"
    assert foi(client.get(url, headers=auth("viewer"))) == estado
    resposta = client.get(f"{API}/portfolio/waiting", headers=master).json()
    assert resposta["marked_columns"] == 1
    foi(marcar(client, master, quadro))
    assert client.get(f"{API}/portfolio/waiting", headers=master).json()["marked_columns"] == 0


def test_a_fila_junta_colunas_marcadas_e_bloqueados_do_mais_antigo(
    client, auth, master, db, ligado, quadro, projetos
) -> None:
    kawa, trato = projetos(), projetos(name="Trato")
    foi(marcar(client, master, quadro, "Review"))
    na_coluna = cartao(client, master, quadro, kawa, "Review")
    bloqueado = cartao(client, master, quadro, trato, "In Progress")
    os_dois = cartao(client, master, quadro, None, "Review")
    fora = cartao(client, master, quadro, kawa, "In Progress")
    for card in (bloqueado, os_dois):
        foi(
            client.post(
                f"{API}/cards/{card['id']}/block",
                json={"reason": "Espera o fiscal"},
                headers=master,
            )
        )

    def ha(dias: int) -> str:
        return (datetime.now(UTC) - timedelta(days=dias)).strftime("%Y-%m-%dT%H:%M:%SZ")

    db.ex("UPDATE card_movements SET moved_at = ? WHERE card_id = ?", ha(5), na_coluna["id"])
    db.ex("UPDATE blockers SET started_at = ? WHERE card_id = ?", ha(9), bloqueado["id"])
    db.ex("UPDATE card_movements SET moved_at = ? WHERE card_id = ?", ha(7), os_dois["id"])
    db.ex("UPDATE blockers SET started_at = ? WHERE card_id = ?", ha(2), os_dois["id"])

    itens = [i for i in fila(client, auth("viewer")) if i["board_id"] == quadro["id"]]
    assert [i["key"] for i in itens] == [bloqueado["key"], os_dois["key"], na_coluna["key"]]
    assert fora["key"] not in {i["key"] for i in itens}
    assert [i["waiting_since"][:10] for i in itens] == [ha(9)[:10], ha(7)[:10], ha(5)[:10]]
    assert (itens[0]["in_waiting_column"], itens[0]["blocked_reason"]) == (False, "Espera o fiscal")
    assert itens[1]["project"] is None and itens[1]["is_blocked"] and itens[1]["in_waiting_column"]
    assert itens[2]["project"]["key"] == kawa["key"]

    # Filtros e paginas.
    assert [i["key"] for i in fila(client, master, project_id=kawa["key"])] == [na_coluna["key"]]
    pagina = foi(
        client.get(
            f"{API}/portfolio/waiting",
            params={"board_id": quadro["id"], "limit": 1, "offset": 1},
            headers=master,
        )
    )
    assert [i["key"] for i in pagina["items"]] == [os_dois["key"]]
    assert (pagina["total"], pagina["has_more"]) == (3, True)

    # Projeto em espera aparece marcado; entregue e arquivado saem.
    foi(situar(client, master, trato, status="on_hold"))
    achado = next(i for i in fila(client, master) if i["key"] == bloqueado["key"])
    assert achado["project"]["on_hold"] is True
    assert mover(client, master, na_coluna, quadro, "Done").status_code == 200
    client.delete(f"{API}/cards/{os_dois['id']}", headers=master)
    resto = {i["key"] for i in fila(client, master, board_id=quadro["id"])}
    assert resto == {bloqueado["key"]}


def test_a_fila_diz_o_que_pesa_em_cada_cartao(
    client, auth, master, db, ligado, quadro, projetos
) -> None:
    """NDEC-102: o custo do atraso, quem depende do cartao e de quem ele e."""
    foi(marcar(client, master, quadro, "Review"))
    espera = cartao(client, master, quadro, projetos(), "Review")
    vazio = cartao(client, master, quadro, None, "Review")
    depende = cartao(client, master, quadro, None, "In Progress")
    entregue = cartao(client, master, quadro, None, "In Progress")
    eu = foi(client.get(f"{API}/auth/me", headers=master))
    url = f"{API}/cards/{espera['id']}"
    custo = {"cod_value": "high", "cod_urgency": "now", "assignee_id": eu["id"]}
    foi(client.patch(url, json=custo, headers=master))
    produto = db.q("SELECT product_id FROM cards WHERE id = ?", espera["id"])[0]["product_id"]
    for card, estado in ((depende, "open"), (entregue, "resolved"), (depende, "open")):
        db.ex(
            "INSERT INTO card_dependencies (id, product_id, card_id, kind, target_card_id, label,"
            " state, created_at) VALUES (?, ?, ?, 'card', ?, 'x', ?, '2026-12-01T00:00:00Z')",
            uuid.uuid4().hex,
            produto,
            card["id"],
            espera["id"],
            estado,
        )
    itens = {i["key"]: i for i in fila(client, auth("viewer"))}
    i = itens[espera["key"]]
    assert (i["cod_value"], i["cod_urgency"], i["cod_weekly"]) == ("high", "now", None)
    assert (i["assignee_id"], i["column_kind"]) == (eu["id"], coluna_de(client, master, espera))
    assert [d["key"] for d in i["dependents"]] == [depende["key"]]
    i = itens[vazio["key"]]
    assert (i["cod_value"], i["assignee_id"], i["dependents"]) == (None, None, [])
    db.ex("DELETE FROM card_dependencies WHERE target_card_id = ?", espera["id"])


def coluna_de(client, headers, card) -> str:
    return foi(client.get(f"{API}/cards/{card['id']}", headers=headers))["column_kind"]


def test_copiar_o_quadro_leva_a_marca(client, master, db, ligado, quadro) -> None:
    foi(marcar(client, master, quadro, "Review"))
    corpo = {"name": f"Copia {uuid.uuid4().hex[:6]}", "kind": "operational"}
    copia = foi(client.post(f"{API}/boards/{quadro['id']}/clone", json=corpo, headers=master))
    marcadas = db.q(
        "SELECT name FROM columns WHERE board_id = ? AND waits_for_person = ?", copia["id"], True
    )
    client.delete(f"{API}/boards/{copia['id']}?hard=true", headers=master)
    assert [c["name"] for c in marcadas] == ["Review"]


# ------------------------------------------------------------------ MCP


def _rpc(cliente, metodo: str, **params: Any) -> dict[str, Any]:
    pedido = {"jsonrpc": "2.0", "id": 1, "method": metodo, "params": params}
    return mcp.MCPServer(cliente).handle(pedido)["result"]


def _usar(cliente, nome: str, **argumentos: Any) -> dict[str, Any]:
    resposta = _rpc(cliente, "tools/call", name=nome, arguments=argumentos)
    assert not resposta.get("isError"), resposta["content"][0]["text"]
    return resposta["structuredContent"]


def _recusa(cliente, nome: str, **argumentos: Any) -> str:
    resposta = _rpc(cliente, "tools/call", name=nome, arguments=argumentos)
    assert resposta.get("isError"), resposta
    return resposta["content"][0]["text"]


def test_mcp_so_mostra_as_ferramentas_com_o_portfolio_ligado(client, master, cliente) -> None:
    assert _rpc(cliente, "tools/list")["tools"] == mcp.TOOLS, "desligado, o catalogo de sempre"
    assert "Unknown tool" in _recusa(cliente, "get_portfolio")
    assert "get_portfolio" not in _recusa(cliente, "nada")


def test_mcp_com_as_mesmas_regras_da_api(
    client, auth, master, db, ligado, projetos, quadro, cliente
) -> None:
    lista_ = {t["name"]: t for t in _rpc(cliente, "tools/list")["tools"]}
    assert set(lista_) == set(mcp.HANDLERS) | set(mcp.PORTFOLIO_HANDLERS)
    assert "phase_reason" in lista_["update_project"]["inputSchema"]["properties"]
    for tool in lista_.values():
        esquema = tool["inputSchema"]
        assert esquema["additionalProperties"] is False
        assert set(esquema["required"]) <= set(esquema["properties"]), tool["name"]

    velho = antigo(db, projetos())
    visto = _usar(cliente, "get_portfolio")
    assert [p["key"] for p in visto["to_place"]] == [velho["key"]]
    nome = visto["phases"][2]["label"]
    posto = _usar(
        cliente, "place_project", project_id=velho["key"], phase=nome, dates={"building": dia(20)}
    )
    assert posto["project"]["phase"] == nome
    assert posto["project"]["phase_committed_at"][:10] == dia(20)
    corrigido = _usar(
        cliente, "set_project_phase_dates", project_id=velho["key"], dates={"building": dia(25)}
    )
    assert corrigido["project"]["phase_since"][:10] == dia(25)

    preso = cartao(client, master, quadro, velho, "In Progress")
    texto = _recusa(
        cliente,
        "move_project_phase",
        project_id=velho["key"],
        phase="closed",
        outcome="done",
        reason="Fim",
    )
    assert preso["key"] in texto
    assert "phase_reason" in _recusa(
        cliente, "move_project_phase", project_id=velho["key"], phase="idea"
    )
    andou = _usar(cliente, "move_project_phase", project_id=velho["key"], phase="live")
    assert andou["history"][0]["to_phase"] == andou["project"]["phase"]
    historia = _usar(cliente, "get_project_phase_history", project_id=velho["key"])
    assert [c["key"] for c in historia["cards_in_progress"]] == [preso["key"]]

    foi(client.post(f"{API}/cards/{preso['id']}/block", json={"reason": "Espera"}, headers=master))
    marcadas = _usar(cliente, "set_waiting_columns", board_id=quadro["id"], columns=["review"])
    assert [c["name"] for c in marcadas["columns"] if c["waits_for_person"]] == ["Review"]
    assert _usar(cliente, "get_waiting_columns", board_id=quadro["id"])["columns"]
    espera = _usar(cliente, "list_waiting_cards", project_id=velho["key"])
    assert [(c["key"], c["blocked_reason"]) for c in espera["cards"]] == [(preso["key"], "Espera")]
    assert (espera["total"], espera["marked_columns"]) == (1, 1)

    fases = [{"id": f["key"]} for f in visto["phases"]]
    fases[1] |= {"name": "Provar", "limit_max": None}
    depois = _usar(cliente, "set_portfolio_phases", phases=fases)["phases"]
    assert depois[1]["label"] == "Provar" and "limit_max" not in depois[1]
    assert depois[2]["limit_max"] == 5, "o que nao foi mandado fica"
    assert _usar(cliente, "set_portfolio_limit_policy", limit_policy="block")
