"""MCP dos relatorios (NGK-121, decisao R34): ler, emitir e agendar pelo Claude.

As ferramentas falam com a API de teste por um cliente que imita o ``NagareClient`` do MCP.
"""

from __future__ import annotations

import importlib.util
from pathlib import Path
from typing import Any

import pytest

_PATH = Path(__file__).resolve().parents[1] / "mcp" / "nagare_mcp.py"
_SPEC = importlib.util.spec_from_file_location("nagare_mcp_relatorios", _PATH)
assert _SPEC and _SPEC.loader
mcp = importlib.util.module_from_spec(_SPEC)
_SPEC.loader.exec_module(mcp)

API = "/api/v1"


class _Cliente:
    """O ``NagareClient`` do MCP sobre o ``TestClient``."""

    base_url = "https://sr03:8443/nagare/kanban"

    def __init__(self, client, headers: dict[str, str]) -> None:
        self.client, self.headers = client, headers

    def _ok(self, response) -> Any:
        assert response.status_code < 300, response.text
        return response.json() if response.content else {}

    def get(self, path: str, params: dict[str, Any] | None = None) -> Any:
        return self._ok(self.client.get(API + path, params=params, headers=self.headers))

    def post(self, path: str, body: Any = None, params: dict[str, Any] | None = None) -> Any:
        return self._ok(
            self.client.post(API + path, json=body, params=params, headers=self.headers)
        )

    def patch(self, path: str, body: Any = None) -> Any:
        return self._ok(self.client.patch(API + path, json=body, headers=self.headers))


@pytest.fixture()
def cliente(client, auth) -> _Cliente:
    return _Cliente(client, auth("master"))


def test_toda_ferramenta_tem_quem_atenda() -> None:
    nomes = {t["name"] for t in mcp.TOOLS}
    assert nomes == set(mcp.HANDLERS)
    for nome in (
        "list_report_templates",
        "get_report",
        "issue_report",
        "list_issued_reports",
        "get_issued_report",
        "list_report_schedules",
        "schedule_report",
        "set_report_schedule_active",
    ):
        assert nome in nomes


def test_ler_e_emitir_pelo_mcp(cliente, board) -> None:
    modelos = mcp.tool_list_report_templates(cliente, {})["templates"]
    assert any(m["id"] == "delivery_review" and m["code"] == "REP-01" for m in modelos)

    ao_vivo = mcp.tool_get_report(cliente, {"template": "delivery_review", "board_id": board["id"]})
    assert ao_vivo["code"] == "REP-01" and ao_vivo["period"]
    assert ao_vivo["sections"] and any(b for s in ao_vivo["sections"] for b in s["blocks"])

    emitido = mcp.tool_issue_report(
        cliente, {"template": "delivery_review", "board_id": board["id"]}
    )
    assert emitido["link"] == f"https://sr03:8443/nagare/kanban/reports/issued/{emitido['id']}"
    lista = mcp.tool_list_issued_reports(cliente, {"template": "delivery_review"})["issued"]
    assert emitido["id"] in [i["id"] for i in lista]
    congelado = mcp.tool_get_issued_report(cliente, {"issue_id": emitido["id"]})
    assert congelado["code"] == "REP-01" and congelado["issued_at"]


def test_agendar_e_pausar_pelo_mcp(cliente, board) -> None:
    agenda = mcp.tool_schedule_report(
        cliente,
        {
            "template": "delivery_review",
            "cadence": "monthly",
            "day": 3,
            "hour": 7,
            "board_id": board["id"],
        },
    )
    try:
        assert agenda["cadence"] == "monthly" and agenda["day"] == 3 and agenda["hour"] == 7
        listadas = mcp.tool_list_report_schedules(cliente, {})["schedules"]
        assert agenda["id"] in [s["id"] for s in listadas]
        pausada = mcp.tool_set_report_schedule_active(
            cliente, {"schedule_id": agenda["id"], "active": False}
        )
        assert pausada["active"] is False
        with pytest.raises(mcp.ToolError):
            mcp.tool_set_report_schedule_active(cliente, {"schedule_id": agenda["id"]})
    finally:
        cliente.client.delete(f"{API}/reports/schedules/{agenda['id']}", headers=cliente.headers)


def test_relatorios_da_onda_4_pelo_mcp(cliente, board) -> None:
    """NGK-122: o REP-14 recebe a coluna e o REP-07 os filtros dele pelo MCP."""
    colunas = cliente.get(f"/boards/{board['id']}")["columns"]
    coluna = colunas[-2]["id"]
    aceite = mcp.tool_get_report(
        cliente,
        {"template": "homologation_acceptance", "board_id": board["id"], "column_id": coluna},
    )
    assert aceite["code"] == "REP-14"
    lista = mcp.tool_get_report(
        cliente,
        {
            "template": "card_list",
            "board_id": board["id"],
            "date_field": "created",
            "fields": "key,title",
        },
    )
    assert lista["code"] == "REP-07"
