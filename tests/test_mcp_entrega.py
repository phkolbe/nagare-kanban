"""MCP da entrega (NGK-133, F1 DevOps): ``list_card_delivery``, ``get_readiness`` e
``list_integrations``, só leitura, contra uma API simulada que registra as chamadas (as
rotas do backend chegam em paralelo; o formato segue o contrato do F1)."""

from __future__ import annotations

import importlib.util
from pathlib import Path
from typing import Any

import pytest

_PATH = Path(__file__).resolve().parents[1] / "mcp" / "nagare_mcp.py"
_SPEC = importlib.util.spec_from_file_location("nagare_mcp_entrega", _PATH)
assert _SPEC and _SPEC.loader
mcp = importlib.util.module_from_spec(_SPEC)
_SPEC.loader.exec_module(mcp)

ENTREGA = {
    "environments": [
        {
            "key": "hml",
            "name": "Homologação",
            "is_production": False,
            "url": None,
            "since": "2026-12-03T12:00:00Z",
            "version": "1.4.2",
            "result": "success",
        }
    ],
    "links": [
        {
            "id": "l1",
            "kind": "pr",
            "external_id": "phkolbe/nagare-kanban#12",
            "title": "Tela nova",
            "url": "https://github.com/phkolbe/nagare-kanban/pull/12",
            "state": "merged",
            "environment": None,
            "first_seen_at": "2026-12-01T10:00:00Z",
            "last_event_at": "2026-12-02T10:00:00Z",
        }
    ],
    "timeline": [
        {
            "id": "t1",
            "time": "2026-12-03T12:00:00Z",
            "type": "dev.cdevents.service.deployed.0.2.0",
            "kind": "deployment",
            "title": "Deploy em Homologação (1.4.2)",
            "url": None,
            "actor": "paulo",
            "actor_kind": "human",
            "integration": "nagare-kanban (CLI)",
        }
    ],
    "proposals": [],
}

PRONTIDAO = {
    "ready": False,
    "cards": [
        {
            "key": "NGK-1",
            "column": "Na homologação",
            "accepted": False,
            "blocked": False,
            "open_rework": 0,
            "linked_incidents": 0,
            "sle": {"age_days": 9.1, "sle_days": 7, "breached": True},
        }
    ],
    "reasons": ["NGK-1 ainda não foi aceito (falta chegar em Concluído)"],
}

INTEGRACAO = {
    "id": "i1",
    "product_id": "nagare",
    "name": "nagare-kanban (CLI)",
    "source": "cli",
    "scopes": ["events:write", "readiness:read"],
    "env_map": {"homologacao": "hml"},
    "token_prefix": "ngi_ab12cd",
    "hook_url": "/nagare/api/v1/hooks/i1/generic",
    "is_active": True,
    "created_at": "2026-12-06T10:00:00Z",
    "last_event_at": None,
    "events_total": 0,
    "revoked_at": None,
}


class _ApiSimulada:
    """Imita o ``NagareClient``: só ``get``, registrando caminho e parâmetros."""

    def __init__(self, respostas: dict[str, Any]) -> None:
        self.respostas = respostas
        self.chamadas: list[tuple[str, dict[str, Any] | None]] = []

    def get(self, path: str, params: dict[str, Any] | None = None) -> Any:
        self.chamadas.append((path, params))
        resposta = self.respostas.get(path)
        if isinstance(resposta, Exception):
            raise resposta
        if resposta is None:
            raise mcp._api_error(
                404, "GET", path, {"error": {"code": "not_found", "message": path}}
            )
        return resposta


def _chamar(api: _ApiSimulada, nome: str, **args: Any) -> Any:
    return mcp.HANDLERS[nome](api, args)


def test_catalogo_tem_as_tres_de_entrega_so_leitura() -> None:
    por_nome = {t["name"]: t for t in mcp.TOOLS}
    for nome in ("list_card_delivery", "get_readiness", "list_integrations"):
        assert nome in mcp.HANDLERS
        assert por_nome[nome]["description"].startswith("Read only")
        assert por_nome[nome]["inputSchema"]["additionalProperties"] is False
    assert por_nome["list_card_delivery"]["inputSchema"]["required"] == ["card"]
    assert por_nome["get_readiness"]["inputSchema"]["required"] == ["cards"]


def test_list_card_delivery() -> None:
    api = _ApiSimulada({"/cards/NGK-133/delivery": ENTREGA})
    saida = _chamar(api, "list_card_delivery", card="NGK-133")
    assert api.chamadas == [("/cards/NGK-133/delivery", None)]
    assert saida["card"] == "NGK-133"
    assert saida["environments"][0]["version"] == "1.4.2"
    assert saida["links"][0]["external_id"] == "phkolbe/nagare-kanban#12"
    assert saida["timeline"][0]["kind"] == "deployment"
    assert saida["proposals"] == []


def test_list_card_delivery_codifica_o_id_e_explica_a_flag_desligada() -> None:
    desligada = mcp._api_error(
        403,
        "GET",
        "/cards/a%2Fb/delivery",
        {"error": {"code": "feature_disabled", "message": "devops_events off"}},
    )
    api = _ApiSimulada({"/cards/a%2Fb/delivery": desligada})
    with pytest.raises(mcp.ToolError) as erro:
        _chamar(api, "list_card_delivery", card="a/b")
    assert "[feature_disabled]" in erro.value.message
    assert "Hint:" in erro.value.message


def test_get_readiness_junta_as_chaves() -> None:
    api = _ApiSimulada({"/readiness": PRONTIDAO})
    saida = _chamar(api, "get_readiness", cards=["NGK-1", " ngk-2 "])
    assert api.chamadas == [("/readiness", {"cards": "NGK-1,NGK-2"})]
    assert saida["ready"] is False
    assert saida["cards"][0]["sle"]["breached"] is True
    assert saida["reasons"]

    _chamar(api, "get_readiness", cards="NGK-3,NGK-4")
    assert api.chamadas[-1] == ("/readiness", {"cards": "NGK-3,NGK-4"})

    with pytest.raises(mcp.ToolError):
        _chamar(api, "get_readiness", cards=[])


def test_list_integrations_nunca_devolve_segredo() -> None:
    vazada = {**INTEGRACAO, "token": "ngi_segredo", "secret": "hmac"}
    api = _ApiSimulada({"/integrations": [vazada]})
    saida = _chamar(api, "list_integrations")
    assert api.chamadas == [("/integrations", None)]
    (integracao,) = saida["integrations"]
    assert integracao["token_prefix"] == "ngi_ab12cd"
    assert integracao["scopes"] == ["events:write", "readiness:read"]
    assert "token" not in integracao and "secret" not in integracao


def test_pelo_servidor_mcp() -> None:
    """O mesmo caminho do agente: ``tools/call`` pelo despachante JSON-RPC."""
    api = _ApiSimulada({"/integrations": [INTEGRACAO]})
    server = mcp.MCPServer(api)
    resposta = server.handle(
        {
            "jsonrpc": "2.0",
            "id": 1,
            "method": "tools/call",
            "params": {"name": "list_integrations", "arguments": {}},
        }
    )
    assert "isError" not in resposta["result"]
    assert resposta["result"]["structuredContent"]["integrations"][0]["source"] == "cli"
    assert "nagare-kanban (CLI)" in resposta["result"]["content"][0]["text"]
