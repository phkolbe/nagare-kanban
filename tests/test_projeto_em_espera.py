"""Projeto em On hold pausa de verdade (NGK-245, decisoes-nagare §37, OH1–OH12, 28/12/2026).

- nenhum cartao do projeto muda de coluna, em nenhuma direcao e por nenhum caminho, e ele
  tambem nao sai do projeto; a trava e do projeto do cartao, nao do quadro;
- criar na entrada do quadro, arquivar, descartar, restaurar e reordenar seguem livres;
- o movimento automatico vira uma linha no historico, uma vez, e a fila anda para o proximo;
- na pausa o sino nao avisa SLE; na volta sai um aviso so, com o resumo;
- vale nas Tarefas da Pampufa, onde a situacao vem do SR GJ.
"""

# ruff: noqa: F811 (as fixtures importadas de outro modulo)

from __future__ import annotations

import uuid
from collections.abc import Iterator
from datetime import UTC, datetime, timedelta
from typing import Any

import pytest

from sqlhelper import Database, connect
from test_avisos_do_sino import rodada
from test_devops_f1 import (  # noqa: F401 (fixtures)
    API,
    coluna,
    enviar,
    integracao,
    master,
    merge,
    mover,
    onde,
    quadro,
    regra,
)
from test_devops_f4 import do_incidente, incidente
from test_integracao_pampufa import (
    PRODUCT,
    FakePampufa,
    _remove_products,
    columns_of,
    headers,
    providencia,
)

CAMPO = "not_moved_on_hold"


@pytest.fixture()
def projetos(client, master, db: Database) -> Iterator[Any]:
    """``projetos()`` cria um projeto ativo; no fim todos somem do banco."""
    criados: list[str] = []

    def criar(**extra: Any) -> dict[str, Any]:
        corpo = {"name": "Kawa", "key": f"K{uuid.uuid4().hex[:6]}", **extra}
        response = client.post(f"{API}/projects", json=corpo, headers=master)
        assert response.status_code == 201, response.text
        criados.append(response.json()["id"])
        return response.json()

    yield criar
    for projeto in criados:
        db.ex("UPDATE cards SET project_id = NULL WHERE project_id = ?", projeto)
        db.ex("DELETE FROM projects WHERE id = ?", projeto)


def situacao(client, headers_, projeto, status: str, **extra: Any) -> dict[str, Any]:
    response = client.patch(
        f"{API}/projects/{projeto['id']}", json={"status": status, **extra}, headers=headers_
    )
    assert response.status_code == 200, response.text
    return response.json()


def cartao(client, headers_, board, projeto=None, nome="Backlog", **extra: Any) -> dict[str, Any]:
    corpo = {
        "board_id": board["id"],
        "column_id": coluna(board, nome),
        "title": "Em espera",
        "project_id": projeto["id"] if projeto else None,
        **extra,
    }
    response = client.post(f"{API}/cards", json=corpo, headers=headers_)
    assert response.status_code == 201, response.text
    return response.json()


def recusado(response) -> dict[str, Any]:
    assert response.status_code == 409, response.text
    erro = response.json()["error"]
    assert erro["code"] == "project_on_hold", erro
    return erro


def nao_moveu(client, headers_, card) -> list[dict[str, Any]]:
    itens = client.get(f"{API}/cards/{card['id']}/events", headers=headers_).json()["items"]
    return [e for e in itens if e["field"] == CAMPO]


# ------------------------------------------------------------------ OH1 e OH9: nada se move


def test_nenhum_cartao_do_projeto_se_move_em_nenhuma_direcao(
    client, auth, master, quadro, projetos
) -> None:
    kawa, outro = projetos(), projetos(name="Nagare")
    client.patch(f"{API}/boards/{quadro['id']}", json={"allow_rework": True}, headers=master)
    parado = cartao(client, master, quadro, kawa, "In Progress")
    vizinho = cartao(client, master, quadro, outro)
    sem_projeto = cartao(client, master, quadro)
    situacao(client, master, kawa, "on_hold")

    erro = recusado(mover(client, master, parado, quadro, "Review"))
    assert erro["details"]["project_key"] == kawa["key"]
    assert "active" in erro["message"]
    recusado(mover(client, auth("editor"), parado, quadro, "Review"))
    recusado(mover(client, master, parado, quadro, "Backlog", force=True))
    recusado(
        mover(
            client,
            master,
            parado,
            quadro,
            "Backlog",
            rework_category="defect",
            rework_reason="Voltou",
        )
    )
    assert onde(client, master, parado) == "In Progress"
    assert nao_moveu(client, master, parado) == [], "a recusa de uma pessoa nao vira historico"

    # O quadro e de varios projetos: os outros seguem andando.
    assert mover(client, master, vizinho, quadro, "In Progress").status_code == 200
    assert mover(client, master, sem_projeto, quadro, "In Progress").status_code == 200

    situacao(client, master, kawa, "active")
    assert mover(client, master, parado, quadro, "Review").status_code == 200


def test_o_cartao_nao_sai_do_projeto_mas_outro_pode_entrar(
    client, master, quadro, projetos
) -> None:
    kawa, outro = projetos(), projetos(name="Nagare")
    parado = cartao(client, master, quadro, kawa)
    chega = cartao(client, master, quadro, outro, "In Progress")
    situacao(client, master, kawa, "on_hold")

    url = f"{API}/cards/{parado['id']}"
    recusado(client.patch(url, json={"project_id": outro["id"]}, headers=master))
    recusado(client.patch(url, json={"project_id": None}, headers=master))
    # Mandar o mesmo projeto junto de outro campo (a tela faz isso) nao e trocar.
    mesmo = client.patch(url, json={"project_id": kawa["id"], "title": "Novo"}, headers=master)
    assert mesmo.status_code == 200 and mesmo.json()["title"] == "Novo"

    url = f"{API}/cards/{chega['id']}"
    entrou = client.patch(url, json={"project_id": kawa["id"]}, headers=master)
    assert entrou.status_code == 200, entrou.text
    recusado(mover(client, master, chega, quadro, "Review"))


def test_esvaziar_a_coluna_e_abrir_envelope_tambem_sao_mover(
    client, master, quadro, projetos
) -> None:
    kawa = projetos()
    livre = cartao(client, master, quadro)
    parado = cartao(client, master, quadro, kawa)
    situacao(client, master, kawa, "on_hold")
    drenar = client.post(
        f"{API}/columns/{coluna(quadro, 'Backlog')}/drain",
        json={"to_column_id": coluna(quadro, "Review")},
        headers=master,
    )
    assert recusado(drenar)["details"]["cards"] == [parado["key"]]
    assert onde(client, master, livre) == "Backlog", "ou vai tudo, ou nao vai nada"


def test_envelope_do_projeto_em_espera_entra_mas_nao_abre(client, master, board, projetos) -> None:
    kawa = projetos()
    situacao(client, master, kawa, "on_hold")
    demanda = client.post(
        f"{API}/projects/{kawa['id']}/demands",
        json={"title": "Ideia na pausa", "board_id": board["id"]},
        headers=master,
    )
    assert demanda.status_code == 201, demanda.text
    card = demanda.json()
    recusado(client.post(f"{API}/cards/{card['id']}/open-envelope", headers=master))
    situacao(client, master, kawa, "active")
    aberto = client.post(f"{API}/cards/{card['id']}/open-envelope", headers=master)
    assert aberto.status_code == 200, aberto.text


# ------------------------------------------------------------------ OH2, OH10, OH11 e OH12


def test_na_pausa_so_se_cria_na_entrada_do_quadro(client, master, quadro, projetos) -> None:
    kawa = projetos()
    situacao(client, master, kawa, "on_hold")
    cartao(client, master, quadro, kawa, "Backlog")
    corpo = {
        "board_id": quadro["id"],
        "column_id": coluna(quadro, "In Progress"),
        "title": "Direto na construcao",
        "project_id": kawa["id"],
    }
    erro = recusado(client.post(f"{API}/cards", json=corpo, headers=master))
    assert "Backlog" in erro["message"]
    sem_projeto = client.post(f"{API}/cards", json={**corpo, "project_id": None}, headers=master)
    assert sem_projeto.status_code == 201


def test_tirar_do_quadro_restaurar_e_reordenar_seguem_livres(
    client, master, quadro, projetos
) -> None:
    kawa = projetos()
    um = cartao(client, master, quadro, kawa)
    dois = cartao(client, master, quadro, kawa)
    situacao(client, master, kawa, "on_hold")

    ordem = client.post(
        f"{API}/cards/{dois['id']}/reorder", json={"before_card_id": um["id"]}, headers=master
    )
    assert ordem.status_code == 200 and ordem.json()["changed"] is True
    descarte = client.post(
        f"{API}/cards/{um['id']}/discard", json={"reason": "duplicate"}, headers=master
    )
    assert descarte.status_code == 200, descarte.text
    volta = client.patch(f"{API}/cards/{um['id']}", json={"archived": False}, headers=master)
    assert volta.status_code == 200, volta.text
    assert client.delete(f"{API}/cards/{dois['id']}", headers=master).status_code == 200


# ------------------------------------------------------------------ OH3: os automaticos


def test_o_evento_nao_move_e_fica_no_historico(
    client, master, integracao, quadro, projetos
) -> None:
    kawa = projetos()
    regra(client, master, quadro, "change_merged", "Review")
    card = cartao(client, master, quadro, kawa, "In Progress")
    situacao(client, master, kawa, "on_hold")

    resposta = enviar(client, integracao, merge(card["key"]))
    assert resposta.status_code == 202, resposta.text
    resultado = resposta.json()["results"][0]
    assert resultado["result"] == "accepted", "o evento e aceito: quem mandou nao tenta de novo"
    assert resultado["moved"] == [] and resultado["proposed"] == []
    assert onde(client, master, card) == "In Progress"

    linha = nao_moveu(client, master, card)
    assert len(linha) == 1
    assert linha[0]["new_value"] == "Review" and "#12" in linha[0]["old_value"]
    assert linha[0]["label"].startswith("Did not move to “Review”: project on hold")

    # Na volta nada anda sozinho: a pessoa move o que precisar.
    situacao(client, master, kawa, "active")
    assert onde(client, master, card) == "In Progress"


def test_a_fila_do_wip_pula_quem_esta_em_espera(
    client, master, integracao, quadro, projetos, wip_block
) -> None:
    client.patch(f"{API}/columns/{coluna(quadro, 'Review')}", json={"wip_max": 1}, headers=master)
    regra(client, master, quadro, "change_merged", "Review")
    kawa = projetos()
    ocupa = cartao(client, master, quadro)
    for passo in ("In Progress", "Review"):
        assert mover(client, master, ocupa, quadro, passo).status_code == 200
    primeiro = cartao(client, master, quadro, kawa, "In Progress")
    segundo = cartao(client, master, quadro, None, "In Progress")
    for card in (primeiro, segundo):
        r = enviar(client, integracao, merge(card["key"])).json()["results"][0]
        assert r["proposed"][0]["kind"] == "wait_slot"
    situacao(client, master, kawa, "on_hold")

    assert mover(client, master, ocupa, quadro, "Done").status_code == 200
    assert onde(client, master, primeiro) == "In Progress"
    assert onde(client, master, segundo) == "Review", "a vaga vai para o proximo da fila"
    assert len(nao_moveu(client, master, primeiro)) == 1
    abertas = client.get(f"{API}/cards/{primeiro['id']}/proposals", headers=master).json()
    assert abertas == [], "saiu da fila: nao tenta de novo a cada vaga"
    assert mover(client, master, segundo, quadro, "Done").status_code == 200
    assert len(nao_moveu(client, master, primeiro)) == 1


# ------------------------------------------------------------------ OH5: o sino


def _avisos(client, headers_, tipo: str, desde: set[str]) -> list[dict[str, Any]]:
    itens = client.get(f"{API}/notifications?limit=100", headers=headers_).json()["items"]
    return [a for a in itens if a["kind"] == tipo and a["id"] not in desde]


def test_na_pausa_o_sino_cala_e_na_volta_sai_um_resumo(
    app, client, auth, master, users, quadro, projetos, db: Database
) -> None:
    from backend.app.db import iso, parse_iso, utcnow

    client.patch(f"{API}/boards/{quadro['id']}", json={"sle_days": 7}, headers=master)
    kawa = projetos(owner_id=users["editor"]["id"])
    atrasados = [cartao(client, master, quadro, kawa, "In Progress") for _ in range(2)]
    em_dia = cartao(client, master, quadro, kawa, "In Progress")
    antes = parse_iso(utcnow())
    assert antes is not None
    for card in atrasados:
        db.ex(
            "UPDATE cards SET committed_at = ? WHERE id = ?",
            iso(antes - timedelta(days=9)),
            card["id"],
        )
    situacao(client, master, kawa, "on_hold", on_hold_reason="Espera o Deai")
    pessoas = {p: auth(p) for p in ("editor", "administrator", "master")}
    vistos = {
        a["id"]
        for h in pessoas.values()
        for a in client.get(f"{API}/notifications?limit=100", headers=h).json()["items"]
    }

    rodada(app, utcnow())
    for h in pessoas.values():
        links = [a["link"] for a in _avisos(client, h, "card_over_sle", vistos)]
        assert not {f"/card/{c['key']}" for c in atrasados} & set(links)

    situacao(client, master, kawa, "active")
    for h in pessoas.values():
        resumo = _avisos(client, h, "project_resumed", vistos)
        assert len(resumo) == 1, resumo
        assert "2" in resumo[0]["title"] and "Kawa" in resumo[0]["title"]
        assert all(c["key"] in resumo[0]["body"] for c in atrasados)
        assert em_dia["key"] not in resumo[0]["body"]
        assert resumo[0]["link"] == f"/projects/{kawa['id']}"

    # Os do resumo nao avisam de novo; quem passar depois avisa como sempre.
    rodada(app, utcnow())
    for h in pessoas.values():
        links = [a["link"] for a in _avisos(client, h, "card_over_sle", vistos)]
        assert not {f"/card/{c['key']}" for c in atrasados} & set(links)
    rodada(app, iso(antes + timedelta(days=8)))
    links = [a["link"] for a in _avisos(client, master, "card_over_sle", vistos)]
    assert f"/card/{em_dia['key']}" in links

    # Outra pausa sem ninguem atrasado: silencio.
    situacao(client, master, kawa, "on_hold")
    situacao(client, master, kawa, "active")
    assert len(_avisos(client, master, "project_resumed", vistos)) == 1


# ------------------------------------------------------------------ OH6: desde quando e por que


def test_a_pausa_guarda_a_data_e_o_motivo(client, master, quadro, projetos) -> None:
    kawa = projetos()
    assert kawa["on_hold_since"] is None and kawa["on_hold_reason"] is None
    card = cartao(client, master, quadro, kawa)
    versao = f"{API}/boards/{quadro['id']}/version"
    ativa = client.get(versao, headers=master).json()["version"]

    pausado = situacao(client, master, kawa, "on_hold", on_hold_reason="  Espera   o Deai ")
    assert pausado["on_hold_since"] and pausado["on_hold_reason"] == "Espera o Deai"
    assert client.get(versao, headers=master).json()["version"] != ativa, "a tela recarrega"

    faixa = {
        "id": kawa["id"],
        "key": kawa["key"],
        "name": "Kawa",
        "since": pausado["on_hold_since"],
        "reason": "Espera o Deai",
    }
    visao = client.get(f"{API}/boards/{quadro['id']}/view", headers=master).json()
    assert visao["projects_on_hold"] == [faixa]
    detalhe = client.get(f"{API}/cards/{card['id']}", headers=master).json()
    assert detalhe["project_on_hold"] == faixa

    # Editar outra coisa nao mexe na pausa; trocar so o motivo mantem a data.
    url = f"{API}/projects/{kawa['id']}"
    nome = client.patch(url, json={"name": "Kawa 2"}, headers=master).json()
    assert nome["on_hold_since"] == pausado["on_hold_since"]
    assert nome["on_hold_reason"] == "Espera o Deai"
    outro = client.patch(url, json={"on_hold_reason": ""}, headers=master).json()
    assert outro["on_hold_reason"] is None
    assert outro["on_hold_since"] == pausado["on_hold_since"]

    volta = situacao(client, master, kawa, "active", on_hold_reason="nao vale fora da pausa")
    assert volta["on_hold_since"] is None and volta["on_hold_reason"] is None
    visao = client.get(f"{API}/boards/{quadro['id']}/view", headers=master).json()
    assert visao["projects_on_hold"] == []
    detalhe = client.get(f"{API}/cards/{card['id']}", headers=master).json()
    assert detalhe["project_on_hold"] is None


def test_quem_ja_estava_em_espera_trava_sem_inventar_a_data(
    client, master, quadro, projetos, db: Database
) -> None:
    kawa = projetos()
    card = cartao(client, master, quadro, kawa)
    db.ex("UPDATE projects SET status = 'on_hold' WHERE id = ?", kawa["id"])
    recusado(mover(client, master, card, quadro, "In Progress"))
    visao = client.get(f"{API}/boards/{quadro['id']}/view", headers=master).json()
    assert visao["projects_on_hold"][0]["since"] is None


# ------------------------------------------------------------------ OH7: a Pampufa


@pytest.fixture()
def pampufa(app, database_url: str) -> Iterator[FakePampufa]:
    fake = FakePampufa()
    previous = app.state.pampufa
    app.state.pampufa = fake
    yield fake
    app.state.pampufa = previous
    _remove_products(database_url, (PRODUCT,))


def test_o_projeto_em_espera_no_sr_gj_trava_as_tarefas(client, pampufa) -> None:
    servico = headers(pampufa.token("servico:sr-adv", {PRODUCT: ["system"]}))
    editor = headers(pampufa.person({PRODUCT: ["nagare.editor"]}))
    primeira = client.post(
        f"{API}/integration/providencias", json=providencia(), headers=servico
    ).json()
    card = client.get(f"{API}/cards/{primeira['card']['id']}", headers=editor).json()
    colunas = columns_of(client, editor["Authorization"].split()[1], card["board_id"])
    corpo = {"name": "Motiva", "key": "mtv", "status": "on_hold"}
    url = f"{API}/integration/projects/sradv/p245"
    projeto = client.put(url, json=corpo, headers=servico).json()["project_id"]
    tarefa = client.post(
        f"{API}/cards",
        json={"board_id": card["board_id"], "title": "Tarefa", "project_id": projeto},
        headers=editor,
    )
    assert tarefa.status_code == 201, tarefa.text
    segunda = list(colunas.values())[1]["id"]
    mover_ = f"{API}/cards/{tarefa.json()['id']}/move"
    recusado(client.post(mover_, json={"to_column_id": segunda}, headers=editor))

    lido = client.get(f"{API}/projects/{projeto}", headers=editor).json()
    assert lido["on_hold_since"]
    # O SR GJ manda a situacao de novo a cada edicao: a data da pausa nao muda.
    client.put(url, json={**corpo, "name": "Motiva 2"}, headers=servico)
    relido = client.get(f"{API}/projects/{projeto}", headers=editor).json()
    assert relido["on_hold_since"] == lido["on_hold_since"]

    client.put(url, json={**corpo, "status": "active"}, headers=servico)
    andou = client.post(mover_, json={"to_column_id": segunda}, headers=editor)
    assert andou.status_code == 200, andou.text


def test_a_etapa_do_servico_nao_quebra_e_registra_uma_vez(client, pampufa, db: Database) -> None:
    servico = headers(pampufa.token("servico:sr-adv", {PRODUCT: ["system"]}))
    editor = headers(pampufa.person({PRODUCT: ["nagare.editor"]}))
    ref = str(uuid.uuid4())
    url = f"{API}/integration/cards/sradv/{ref}"
    etapa = {"titulo": "Reuniao", "estagio": "a_fazer"}
    card = client.put(url, json=etapa, headers=servico).json()["card"]
    projeto = client.get(f"{API}/cards/{card['id']}", headers=editor).json()["project_id"]
    db.ex("UPDATE projects SET status = 'on_hold' WHERE id = ?", projeto)

    for _ in range(3):
        r = client.put(url, json={**etapa, "estagio": "fazendo"}, headers=servico)
        assert r.status_code == 200, r.text
        assert r.json()["warning"] == "project_on_hold"
        assert r.json()["card"]["coluna"] == card["coluna"]
    assert len(nao_moveu(client, editor, card)) == 1

    # O que nasce sozinho durante a pausa entra na primeira coluna, sem se perder.
    nova = client.put(
        f"{API}/integration/cards/sradv/{uuid.uuid4()}",
        json={**etapa, "estagio": "fazendo"},
        headers=servico,
    ).json()
    assert nova["created"] is True and nova["card"]["coluna"] == "Entrada"


def test_trocar_o_fluxo_do_produto_espera_o_projeto_voltar(client, pampufa, db: Database) -> None:
    servico = headers(pampufa.service())
    admin = headers(pampufa.person({PRODUCT: ["nagare.admin"]}))
    card = client.post(
        f"{API}/integration/providencias", json=providencia(), headers=servico
    ).json()["card"]
    atual = client.get(f"{API}/cards/{card['id']}", headers=admin).json()["project_id"]
    novo = client.post(
        f"{API}/projects", json={"name": "V2", "key": f"V{uuid.uuid4().hex[:5]}"}, headers=admin
    ).json()
    quadro_novo = client.post(
        f"{API}/boards",
        json={"name": f"V2 {uuid.uuid4().hex[:4]}", "template": "providencias"},
        headers=admin,
    ).json()
    corpo = {"project_id": novo["id"], "board_id": quadro_novo["id"], "motivo": "Outro fluxo"}
    db.ex("UPDATE projects SET status = 'on_hold' WHERE id = ?", atual)
    recusado(client.put(f"{API}/integration/product", json=corpo, headers=admin))
    lido = client.get(f"{API}/cards/{card['id']}", headers=admin).json()
    assert lido["archived"] is False and lido["board_id"] == card["board_id"]

    db.ex("UPDATE projects SET status = 'active' WHERE id = ?", atual)
    trocado = client.put(f"{API}/integration/product", json=corpo, headers=admin)
    assert trocado.status_code == 200, trocado.text


# ------------------------------------------------------------------ OH12: o que nasce sozinho


def test_a_falha_da_producao_nasce_na_entrada_durante_a_pausa(
    client, master, integracao, quadro, projetos
) -> None:
    kawa = projetos()
    url = f"{API}/devops/project-settings/{kawa['id']}"
    ajuste = {
        "is_default": True,
        "failure_board_id": quadro["id"],
        "failure_column_id": coluna(quadro, "In Progress"),
    }
    assert client.put(url, json=ajuste, headers=master).status_code == 200
    situacao(client, master, kawa, "on_hold")
    try:
        sujeito = f"pd-{uuid.uuid4().hex[:6]}"
        aviso = incidente("detected", sujeito, datetime.now(UTC).replace(microsecond=0))
        assert enviar(client, integracao, aviso).status_code == 202
        falha = do_incidente(client, master, sujeito)["card"]
        assert falha is not None, "a pausa nao perde a falha"
        assert onde(client, master, falha) == "Backlog"
    finally:
        client.put(url, json={"is_default": False}, headers=master)


# ------------------------------------------------------------------ a migracao


def test_ng_0027_sobe_desce_e_sobe(tmp_path) -> None:
    from backend.app.db import downgrade_sync, migrate_sync

    novas = {"on_hold_since", "on_hold_reason"}
    url = f"sqlite+aiosqlite:///{(tmp_path / 'ida-e-volta.db').as_posix()}"

    def colunas() -> set[str]:
        banco = connect(url)
        try:
            return {r["name"] for r in banco.q("SELECT name FROM pragma_table_info('projects')")}
        finally:
            banco.close()

    migrate_sync(url, "ng_0027")
    assert novas <= colunas()
    downgrade_sync(url, "ng_0026")
    assert not novas & colunas()
    migrate_sync(url, "head")
    assert novas <= colunas()
