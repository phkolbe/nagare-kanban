"""MCP da F3 DevOps (NGK-135): ``get_delivery_metrics``, ``list_deployments``,
``get_release_notes`` e ``forecast_to_production``, só leitura, contra a API simulada
do teste da F1; e a nota de versão no ``update_card``."""

from __future__ import annotations

import pytest

from test_mcp_entrega import _ApiSimulada, _chamar, mcp

LOTE = {"deploys": 3, "rows": [{"card": "NGK-1"}], "points": [[1, 2]], "waits": []}
NOTAS = {"deployment": {"id": "d1"}, "markdown": "# Notas", "groups": []}


def _painel() -> dict:
    return {
        "dora": {"kpis": [{"key": "deployment_frequency", "value": 2.1}]},
        "batch": dict(LOTE),
        "deployments": [{"id": f"d{n}"} for n in range(25)],
    }


def test_catalogo_tem_as_quatro_da_f3_so_leitura() -> None:
    por_nome = {t["name"]: t for t in mcp.TOOLS}
    for nome in (
        "get_delivery_metrics",
        "list_deployments",
        "get_release_notes",
        "forecast_to_production",
    ):
        assert nome in mcp.HANDLERS
        assert por_nome[nome]["description"].startswith("Read only")
        assert por_nome[nome]["inputSchema"]["additionalProperties"] is False
    assert por_nome["forecast_to_production"]["inputSchema"]["required"] == ["board_id", "items"]
    assert "release_note" in por_nome["update_card"]["inputSchema"]["properties"]


def test_get_delivery_metrics_resume_sem_detalhes() -> None:
    api = _ApiSimulada({"/boards/ngk/metrics/delivery": _painel()})
    saida = _chamar(api, "get_delivery_metrics", board_id="ngk", **{"from": "2026-11-09"})
    assert api.chamadas[-1] == ("/boards/ngk/metrics/delivery", {"from": "2026-11-09"})
    assert saida["batch"] == {"deploys": 3}
    assert len(saida["deployments"]) == 20 and saida["earlier_deployments"] == 5

    api = _ApiSimulada({"/boards/ngk/metrics/delivery": _painel()})
    saida = _chamar(api, "get_delivery_metrics", board_id="ngk", details=True)
    assert saida["batch"]["rows"] == [{"card": "NGK-1"}] and len(saida["deployments"]) == 25


def test_list_deployments_com_filtros() -> None:
    api = _ApiSimulada({"/deployments": {"items": [], "total": 0}})
    _chamar(api, "list_deployments", environment="prod", result="success", limit=5)
    assert api.chamadas[-1] == (
        "/deployments",
        {"environment": "prod", "result": "success", "limit": 5},
    )


def test_get_release_notes_pelo_id_ou_pelo_ultimo_deploy_do_ambiente() -> None:
    api = _ApiSimulada(
        {
            "/deployments/d1/release-notes": NOTAS,
            "/deployments": {"items": [{"id": "d1"}], "total": 1},
        }
    )
    assert _chamar(api, "get_release_notes", deployment_id="d1") == NOTAS
    assert api.chamadas[-1] == ("/deployments/d1/release-notes", {"format": "json"})
    assert _chamar(api, "get_release_notes", environment="prod") == NOTAS
    assert api.chamadas[-2] == (
        "/deployments",
        {"environment": "prod", "result": "success", "limit": 1},
    )
    with pytest.raises(mcp.ToolError):
        _chamar(api, "get_release_notes")
    vazio = _ApiSimulada({"/deployments": {"items": [], "total": 0}})
    with pytest.raises(mcp.ToolError):
        _chamar(vazio, "get_release_notes", environment="prod")


def test_forecast_to_production_tira_as_amostras() -> None:
    previsao = {
        "levels": [{"confidence": 85, "date": "2026-12-30"}],
        "samples": {"weeks": 12, "values": [1, 2, 3]},
        "production": {
            "levels": [{"confidence": 85, "days": 30}],
            "publication": {"stats": {"n": 4}, "values": [0.2, 1.0]},
        },
    }
    api = _ApiSimulada({"/boards/ngk/metrics/forecast": previsao})
    saida = _chamar(api, "forecast_to_production", board_id="ngk", items=10)
    assert api.chamadas[-1] == (
        "/boards/ngk/metrics/forecast",
        {"question": "when", "backlog_size": 10, "to_production": "true"},
    )
    assert saida["samples"] == {"weeks": 12}
    assert saida["production"]["publication"] == {"stats": {"n": 4}}
    with pytest.raises(mcp.ToolError):
        _chamar(api, "forecast_to_production", board_id="ngk")
