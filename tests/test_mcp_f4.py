"""MCP da F4 DevOps (NGK-136): ``list_incidents``, ``decide_incident_change``,
``list_security_findings`` e ``get_security_sla``, contra a API simulada do teste da F1;
e a aba Entrega com o incidente e o achado."""

from __future__ import annotations

from typing import Any

import pytest

from test_mcp_entrega import _ApiSimulada, _chamar, mcp


class _ApiComPost(_ApiSimulada):
    def post(self, path: str, body: Any = None, params: dict[str, Any] | None = None) -> Any:
        self.chamadas.append((path, body))
        return self.respostas.get(path) or {}


def test_catalogo_tem_as_quatro_da_f4() -> None:
    por_nome = {t["name"]: t for t in mcp.TOOLS}
    for nome in ("list_incidents", "list_security_findings", "get_security_sla"):
        assert por_nome[nome]["description"].startswith("Read only")
    decidir = por_nome["decide_incident_change"]
    assert not decidir["description"].startswith("Read only")
    assert decidir["inputSchema"]["required"] == ["incident_id", "card", "decision"]
    assert por_nome["get_security_sla"]["inputSchema"]["required"] == ["board_id"]


def test_incidentes_lista_um_e_decide() -> None:
    api = _ApiComPost(
        {
            "/incidents": {"items": [], "total": 0},
            "/incidents/i1": {"id": "i1"},
            "/incidents/i1/changes/NGK-7": {"id": "i1", "counts_as_failure": True},
        }
    )
    _chamar(api, "list_incidents", state="open", limit=5)
    assert api.chamadas[-1] == ("/incidents", {"state": "open", "limit": 5})
    assert _chamar(api, "list_incidents", incident_id="i1") == {"id": "i1"}
    saida = _chamar(
        api, "decide_incident_change", incident_id="i1", card="NGK-7", decision="confirmed"
    )
    assert api.chamadas[-1] == ("/incidents/i1/changes/NGK-7", {"decision": "confirmed"})
    assert saida["counts_as_failure"] is True
    with pytest.raises(mcp.ToolError):
        _chamar(api, "decide_incident_change", incident_id="i1", card="NGK-7", decision="x")


def test_achados_e_sla() -> None:
    api = _ApiSimulada(
        {
            "/security/findings": {"items": []},
            "/boards/ngk/metrics/security": {"by_severity": []},
        }
    )
    _chamar(api, "list_security_findings", severity="critical", board_id="ngk")
    assert api.chamadas[-1] == ("/security/findings", {"severity": "critical", "board_id": "ngk"})
    _chamar(api, "get_security_sla", board_id="ngk", **{"from": "2026-11-01"})
    assert api.chamadas[-1] == ("/boards/ngk/metrics/security", {"from": "2026-11-01"})


def test_aba_entrega_leva_o_incidente_e_o_achado() -> None:
    api = _ApiSimulada(
        {
            "/cards/NGK-9/delivery": {
                "environments": [],
                "links": [],
                "timeline": [],
                "proposals": [],
                "incident": {"id": "i1"},
                "finding": None,
            }
        }
    )
    saida = _chamar(api, "list_card_delivery", card="NGK-9")
    assert saida["incident"] == {"id": "i1"}
    assert "finding" not in saida
