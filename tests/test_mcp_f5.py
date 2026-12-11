"""MCP da F5 DevOps (NGK-137): ``get_ai_agent_metrics``, ``get_real_flow`` e
``get_flow_signals``, só leitura, contra a API simulada do teste da F1."""

from __future__ import annotations

from test_mcp_entrega import _ApiSimulada, _chamar, mcp


def test_catalogo_tem_as_tres_da_f5_so_leitura() -> None:
    por_nome = {t["name"]: t for t in mcp.TOOLS}
    for nome in ("get_ai_agent_metrics", "get_real_flow", "get_flow_signals"):
        assert nome in mcp.HANDLERS
        assert por_nome[nome]["description"].startswith("Read only")
        assert por_nome[nome]["inputSchema"]["additionalProperties"] is False
        assert por_nome[nome]["inputSchema"]["required"] == ["board_id"]


def test_agentes_sem_a_serie_semanal_a_menos_que_pedida() -> None:
    painel = {"changes": {"total": 3, "weekly": [{"week": "2026-12-07"}]}, "groups": []}
    api = _ApiSimulada({"/boards/ngk/metrics/ai-agents": painel})
    saida = _chamar(api, "get_ai_agent_metrics", board_id="ngk", **{"from": "2026-11-09"})
    assert api.chamadas[-1] == ("/boards/ngk/metrics/ai-agents", {"from": "2026-11-09"})
    assert "weekly" not in saida["changes"] and saida["changes"]["total"] == 3

    api = _ApiSimulada({"/boards/ngk/metrics/ai-agents": {"changes": {"weekly": [{"week": "x"}]}}})
    saida = _chamar(api, "get_ai_agent_metrics", board_id="ngk", details=True)
    assert saida["changes"]["weekly"] == [{"week": "x"}]


def test_fluxo_real_e_sinais_resumidos() -> None:
    real = {"suggestions": [{"kind": "unused_column"}], "graph": [1], "variants": [2]}
    api = _ApiSimulada({"/boards/ngk/metrics/real-flow": real})
    saida = _chamar(api, "get_real_flow", board_id="ngk")
    assert saida == {"suggestions": [{"kind": "unused_column"}]}

    sinais = {
        "charts": [{"series": "throughput", "points": [{"week": str(n)} for n in range(20)]}],
        "alerts": [{"series": "throughput", "rule": "beyond_limit"}],
    }
    api = _ApiSimulada({"/boards/ngk/metrics/flow-signals": sinais})
    saida = _chamar(api, "get_flow_signals", board_id="ngk", to="2026-12-10")
    assert api.chamadas[-1] == ("/boards/ngk/metrics/flow-signals", {"to": "2026-12-10"})
    grafico = saida["charts"][0]
    assert len(grafico["points"]) == 12 and grafico["earlier_points"] == 8
    assert grafico["points"][0] == {"week": "8"}
    assert saida["alerts"] == [{"series": "throughput", "rule": "beyond_limit"}]
