"""MCP da F2 DevOps (NGK-134): ``get_card_ci``, ``list_unlinked_work`` e
``list_card_dependencies``, só leitura, contra a API simulada do teste da F1."""

from __future__ import annotations

import pytest

from test_mcp_entrega import _ApiSimulada, _chamar, mcp

CI = {"pipeline_seconds": 1200.0, "red_seconds": 1800.0, "red_now": False, "reruns": 1}
ESPERAS = [{"kind": "pipeline", "state": "open", "blocking": True}]
CAIXA = {"items": [{"id": "w1", "kind": "pr"}], "pending": 1, "coverage": {"pct": 80.0}}
DEPENDENCIAS = {"depends_on": [{"id": "d1", "kind": "pr"}], "blocking": []}


def test_catalogo_tem_as_tres_da_f2_so_leitura() -> None:
    por_nome = {t["name"]: t for t in mcp.TOOLS}
    for nome in ("get_card_ci", "list_unlinked_work", "list_card_dependencies"):
        assert nome in mcp.HANDLERS
        assert por_nome[nome]["description"].startswith("Read only")
        assert por_nome[nome]["inputSchema"]["additionalProperties"] is False
    assert por_nome["get_card_ci"]["inputSchema"]["required"] == ["card"]


def test_get_card_ci_junta_o_tempo_e_as_esperas() -> None:
    api = _ApiSimulada({"/cards/NGK-7/ci": CI, "/cards/NGK-7/waits": ESPERAS})
    saida = _chamar(api, "get_card_ci", card="NGK-7")
    assert saida == {"card": "NGK-7", "ci": CI, "waits": ESPERAS}


def test_list_unlinked_work_com_filtros() -> None:
    api = _ApiSimulada({"/unlinked-work": CAIXA})
    assert _chamar(api, "list_unlinked_work") == CAIXA
    assert api.chamadas[-1] == ("/unlinked-work", None)
    _chamar(api, "list_unlinked_work", board="ngk", ignored=True, days=7)
    assert api.chamadas[-1] == (
        "/unlinked-work",
        {"board_id": "ngk", "ignored": "true", "days": 7},
    )


def test_list_card_dependencies_do_cartao_ou_do_produto() -> None:
    api = _ApiSimulada({"/cards/NGK-7/dependencies": DEPENDENCIAS, "/dependencies": []})
    saida = _chamar(api, "list_card_dependencies", card="NGK-7")
    assert saida["card"] == "NGK-7" and saida["depends_on"][0]["id"] == "d1"
    assert _chamar(api, "list_card_dependencies") == {"dependencies": []}
    assert api.chamadas[-1] == ("/dependencies", {"state": "open"})
    with pytest.raises(mcp.ToolError):
        _chamar(api, "list_card_dependencies", state="todas")
