"""MCP completo (NGK-125, RM-07): o dia a dia do cartão, horas e tipos, Reports/sino/métricas
e a administração, cada ferramenta chamada contra a API de teste.

O cliente imita o ``NagareClient`` do MCP sobre o ``TestClient`` e devolve os erros da API
como ``ToolError``, do mesmo jeito que o MCP de verdade.
"""

from __future__ import annotations

import importlib.util
import uuid
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest

_PATH = Path(__file__).resolve().parents[1] / "mcp" / "nagare_mcp.py"
_SPEC = importlib.util.spec_from_file_location("nagare_mcp_completo", _PATH)
assert _SPEC and _SPEC.loader
mcp = importlib.util.module_from_spec(_SPEC)
_SPEC.loader.exec_module(mcp)

API = "/api/v1"


class _Cliente:
    base_url = "https://sr03:8443/nagare/kanban"

    def __init__(self, client, headers: dict[str, str]) -> None:
        self.client, self.headers = client, headers

    def _ok(self, method: str, path: str, response) -> Any:
        if response.status_code >= 300:
            raise mcp._api_error(response.status_code, method, path, response.json())
        return response.json() if response.content else {}

    def _call(self, method: str, path: str, **kw: Any) -> Any:
        params = {k: v for k, v in (kw.pop("params", None) or {}).items() if v is not None}
        response = self.client.request(
            method, API + path, params=params, headers=self.headers, **kw
        )
        return self._ok(method, path, response)

    def get(self, path: str, params: dict[str, Any] | None = None) -> Any:
        return self._call("GET", path, params=params)

    def post(self, path: str, body: Any = None, params: dict[str, Any] | None = None) -> Any:
        return self._call("POST", path, params=params, json=body if body is not None else {})

    def patch(self, path: str, body: Any = None) -> Any:
        return self._call("PATCH", path, json=body if body is not None else {})

    def put(self, path: str, body: Any = None) -> Any:
        return self._call("PUT", path, json=body if body is not None else {})

    def delete(self, path: str, params: dict[str, Any] | None = None) -> Any:
        return self._call("DELETE", path, params=params)


def _chamar(cliente: _Cliente, nome: str, **args: Any) -> Any:
    return mcp.HANDLERS[nome](cliente, args)


@pytest.fixture()
def cliente(client, auth) -> _Cliente:
    return _Cliente(client, auth("master"))


@pytest.fixture()
def quadro(cliente: _Cliente) -> Iterator[dict[str, Any]]:
    board = cliente.post(
        "/boards",
        {
            "name": f"MCP {uuid.uuid4().hex[:8]}",
            "kind": "operational",
            "template": "simple_delivery",
        },
    )
    yield board
    cliente.client.delete(f"{API}/boards/{board['id']}?hard=true", headers=cliente.headers)


def _cartao(cliente: _Cliente, quadro: dict[str, Any], titulo: str = "Cartão MCP") -> dict:
    return _chamar(cliente, "create_card", board_id=quadro["id"], title=titulo)["card"]


NOVAS = {
    "update_card",
    "archive_card",
    "list_comments",
    "add_comment",
    "block_card",
    "unblock_card",
    "add_task",
    "update_task",
    "reorder_card",
    "log_time",
    "list_time",
    "delete_time_entry",
    "get_people_hours",
    "list_card_types",
    "create_card_type",
    "update_card_type",
    "reorder_card_types",
    "create_report_link",
    "revoke_report_link",
    "update_report_schedule",
    "list_notifications",
    "mark_notifications_read",
    "get_flow_metric",
    "list_users",
    "get_roles",
    "create_user",
    "update_user",
    "update_board",
    "update_column",
    "add_column",
    "update_group",
    "get_project",
    "create_project",
    "update_project",
    "whoami",
    "get_workspace_settings",
    "get_exit_criteria_suggestions",
    "get_project_forecast_health",
    "set_project_forecast_health",
}


def test_catalogue_has_the_new_tools_with_closed_schemas() -> None:
    nomes = {t["name"] for t in mcp.TOOLS}
    assert nomes == set(mcp.HANDLERS)
    assert nomes >= NOVAS
    # + 3 do NGK-133, 3 do NGK-134, 4 do NGK-135, 4 do NGK-136, 3 do NGK-137, 1 do NGK-144,
    # 1 do NGK-201, 7 do NGK-202, 4 do NGK-150, 1 do NGK-159 e 2 do NGK-151
    assert len(nomes) == len(mcp.TOOLS) == 91
    for tool in mcp.TOOLS:
        schema = tool["inputSchema"]
        assert schema["additionalProperties"] is False
        assert set(schema["required"]) <= set(schema["properties"]), tool["name"]


def test_list_cards_pages_on_the_server(cliente, quadro) -> None:
    for n in range(3):
        _cartao(cliente, quadro, f"p{n}")
    primeira = _chamar(cliente, "list_cards", board_id=quadro["id"], limit=2)
    assert primeira["returned"] == 2 and primeira["total"] == 3
    assert primeira["truncated"] is True and primeira["next_offset"] == 2
    segunda = _chamar(cliente, "list_cards", board_id=quadro["id"], limit=2, offset=2)
    assert segunda["returned"] == 1 and "truncated" not in segunda
    chaves = {c["key"] for c in primeira["cards"] + segunda["cards"]}
    assert len(chaves) == 3


def test_card_day_to_day(cliente, quadro) -> None:
    cartao = _cartao(cliente, quadro)
    editado = _chamar(
        cliente, "update_card", card_id=cartao["key"], title="Novo título", size="m", tags=["x"]
    )
    assert editado["card"]["title"] == "Novo título" and editado["card"]["size"] == "m"
    with pytest.raises(mcp.ToolError, match="Nothing to change"):
        _chamar(cliente, "update_card", card_id=cartao["id"])

    _chamar(cliente, "add_comment", card_id=cartao["id"], body="primeiro")
    _chamar(cliente, "add_comment", card_id=cartao["id"], body="segundo")
    pagina = _chamar(cliente, "list_comments", card_id=cartao["id"], limit=1)
    assert [c["body"] for c in pagina["comments"]] == ["primeiro"]
    assert pagina["total"] == 2 and pagina["has_more"] is True

    bloqueio = _chamar(
        cliente, "block_card", card_id=cartao["id"], reason="Espera o cliente", category="people"
    )
    assert bloqueio["blocked"] and bloqueio["blocker"]["category"] == "people"
    assert _chamar(cliente, "unblock_card", card_id=cartao["id"])["blocker"]["ended_at"]
    with pytest.raises(mcp.ToolError, match="card_not_blocked"):
        _chamar(cliente, "unblock_card", card_id=cartao["id"])

    tarefa = _chamar(cliente, "add_task", card_id=cartao["id"], title="Revisar")["task"]
    feita = _chamar(cliente, "update_task", task_id=tarefa["id"], is_done=True)
    assert feita["task"]["is_done"] is True
    assert _chamar(cliente, "update_task", task_id=tarefa["id"], delete=True)["deleted"]

    outro = _cartao(cliente, quadro, "Outro")
    with pytest.raises(mcp.ToolError, match="exactly one"):
        _chamar(cliente, "reorder_card", card_id=outro["id"])
    ordem = _chamar(cliente, "reorder_card", card_id=outro["id"], before_card_id=cartao["id"])
    assert ordem["card"]["id"] == outro["id"] and "to_rank" in ordem

    assert _chamar(cliente, "archive_card", card_id=outro["id"])["archived"]
    volta = _chamar(cliente, "archive_card", card_id=outro["id"], restore=True)
    assert volta["restored"] and volta["card"]["id"] == outro["id"]


def test_hours_and_card_types(cliente, quadro, db) -> None:
    cartao = _cartao(cliente, quadro)
    lancada = _chamar(cliente, "log_time", card_id=cartao["id"], minutes=45, worked_on="2026-11-20")
    assert lancada["entry"]["minutes"] == 45 and lancada["entry"]["card_key"] == cartao["key"]
    _chamar(cliente, "log_time", card_id=cartao["id"], minutes=15)
    horas = _chamar(cliente, "list_time", card_id=cartao["id"])
    assert horas["total_minutes"] == 60 and len(horas["entries"]) == 2
    assert _chamar(cliente, "delete_time_entry", entry_id=lancada["entry"]["id"])["deleted"]
    assert _chamar(cliente, "list_time", card_id=cartao["id"])["total_minutes"] == 15
    pessoas = _chamar(cliente, "get_people_hours", **{"from": "2026-11-01", "to": "2026-12-31"})
    assert isinstance(pessoas, dict)

    tipos = _chamar(cliente, "list_card_types")
    assert tipos["card_types"] and all("key" in t for t in tipos["card_types"])
    # O Nagare sozinho sem linhas usa a lista de software; mexer na lista grava as linhas.
    # O teste devolve o produto como estava (os outros módulos leem a lista padrão).
    sem_linhas = not db.q("SELECT id FROM card_types WHERE product_id = 'nagare'")
    nome = f"Tipo {uuid.uuid4().hex[:6]}"
    criado = _chamar(cliente, "create_card_type", name=nome)
    novo = next(t for t in criado["items"] if t["name"] == nome)
    try:
        renomeado = _chamar(cliente, "update_card_type", key=novo["key"], name=nome + " 2")
        assert any(t["name"] == nome + " 2" for t in renomeado["items"])
        chaves = [t["key"] for t in renomeado["items"]]
        invertida = _chamar(cliente, "reorder_card_types", keys=list(reversed(chaves)))
        assert [t["key"] for t in invertida["items"]] == list(reversed(chaves))
        _chamar(cliente, "reorder_card_types", keys=chaves)
    finally:
        assert _chamar(cliente, "update_card_type", key=novo["key"], delete=True)["deleted"]
        if sem_linhas:
            db.ex("DELETE FROM card_types WHERE product_id = 'nagare'")


def test_reports_bell_and_metrics(cliente, board, projects) -> None:
    # Só o status do projeto (REP-02) e as horas (REP-03) vão para o cliente.
    emitido = mcp.tool_issue_report(
        cliente, {"template": "project_status", "project_id": projects["NGR"]["id"]}
    )
    link = _chamar(cliente, "create_report_link", issue_id=emitido["id"], days=3)
    assert link.get("id") and (link.get("url") or link.get("token"))
    assert _chamar(cliente, "revoke_report_link", issue_id=emitido["id"], link_id=link["id"])[
        "revoked"
    ]

    agenda = mcp.tool_schedule_report(
        cliente, {"template": "delivery_review", "cadence": "weekly", "board_id": board["id"]}
    )
    mudada = _chamar(
        cliente, "update_report_schedule", schedule_id=agenda["id"], cadence="monthly", day=5
    )
    assert mudada["cadence"] == "monthly" and mudada["day"] == 5
    assert _chamar(cliente, "update_report_schedule", schedule_id=agenda["id"], delete=True)[
        "deleted"
    ]

    avisos = _chamar(cliente, "list_notifications", limit=5)
    assert "unread" in avisos and isinstance(avisos["notifications"], list)
    assert "unread_by_kind" in avisos
    assert "marked" in _chamar(cliente, "mark_notifications_read")
    # NGK-130: o filtro e do servidor, e o total acompanha o filtro.
    assert _chamar(cliente, "list_notifications", unread_only=True)["total"] == 0
    lidos = _chamar(cliente, "list_notifications", state="read", limit=100)
    assert all(n["read_at"] for n in lidos["notifications"])

    vazao = _chamar(cliente, "get_flow_metric", board_id=board["id"], metric="throughput")
    assert vazao["kind"] and isinstance(vazao["series"], list)
    for serie in vazao["series"]:
        assert len(serie["points"]) <= 30
    curta = _chamar(
        cliente,
        "get_flow_metric",
        board_id=board["id"],
        metric="throughput",
        period="day",
        max_points=5,
    )
    assert all(len(s["points"]) <= 5 for s in curta["series"])
    envelhecimento = _chamar(cliente, "get_flow_metric", board_id=board["id"], metric="aging")
    assert "series" in envelhecimento
    with pytest.raises(mcp.ToolError, match="metric must be"):
        _chamar(cliente, "get_flow_metric", board_id=board["id"], metric="velocity")


def test_administration(cliente, quadro) -> None:
    me = _chamar(cliente, "whoami")
    assert me["role"] == "master" and me["email"]
    papeis = _chamar(cliente, "get_roles")
    assert papeis
    ajustes = _chamar(cliente, "get_workspace_settings")
    assert "flags" in ajustes

    usuarios = _chamar(cliente, "list_users", limit=2)
    assert len(usuarios["users"]) <= 2 and usuarios["total"] >= len(usuarios["users"])
    email = f"mcp.{uuid.uuid4().hex[:8]}@exemplo.com.br"
    novo = _chamar(
        cliente,
        "create_user",
        email=email,
        name="Pessoa MCP",
        password="segredo-123",
        role="viewer",
    )["user"]
    assert novo["email"] == email and novo["role"] == "viewer"
    desligado = _chamar(cliente, "update_user", user_id=novo["id"], is_active=False)
    assert desligado["user"]["is_active"] is False

    politica = _chamar(cliente, "update_board", board_id=quadro["id"], sle_days=9, wip_max=12)
    assert politica["board"]["sle_days"] == 9 and politica["board"]["wip_max"] == 12
    coluna = quadro["columns"][1]
    wip = _chamar(cliente, "update_column", column_id=coluna["id"], wip_max=4)
    assert wip["column"]["wip_max"] == 4
    nova = _chamar(
        cliente,
        "add_column",
        board_id=quadro["id"],
        name="Revisão MCP",
        segment="downstream",
        kind="queue",
    )
    assert nova["column"]["name"] == "Revisão MCP"
    grupos = cliente.get(f"/boards/{quadro['id']}").get("groups") or []
    if grupos:
        grupo = _chamar(cliente, "update_group", group_id=grupos[0]["id"], wip_max=7)
        assert grupo["wip_max"] == 7


def test_projects(cliente, quadro) -> None:
    chave = "M" + uuid.uuid4().hex[:4].upper()
    try:
        criado = _chamar(cliente, "create_project", name="Projeto MCP", key=chave)
    except mcp.ToolError as erro:  # a flag multi_project pode estar desligada
        pytest.skip(str(erro))
    projeto = criado["project"]
    detalhe = _chamar(cliente, "get_project", project_id=projeto["id"])
    assert detalhe["key"] == chave
    mudado = _chamar(cliente, "update_project", project_id=projeto["id"], status="on_hold")
    assert mudado["project"]["status"] == "on_hold"
    assert _chamar(cliente, "update_project", project_id=projeto["id"], archive=True)["archived"]


def test_correct_card_timeline_through_the_mcp(cliente, quadro) -> None:
    """NGK-144: the load's last step, through the MCP: the real dates and the reason."""
    colunas = {c["name"]: c["id"] for c in quadro["columns"]}
    cartao = _chamar(
        cliente, "create_card", board_id=quadro["id"], title="Carga", column_id=colunas["Backlog"]
    )["card"]
    _chamar(cliente, "move_card", card_id=cartao["id"], to_column_id=colunas["In Progress"])
    movimento = cliente.get(f"/cards/{cartao['id']}")["movements"][1]
    saida = _chamar(
        cliente,
        "correct_card_timeline",
        card_id=cartao["key"],
        created_at="2026-02-01T09:00:00Z",
        movements=[{"movement_id": movimento["id"], "moved_at": "2026-02-03T10:00:00Z"}],
        reason="carga do quadro antigo",
    )
    assert saida["corrected"] is True
    assert saida["card"]["committed_at"] == "2026-02-03T10:00:00Z"
    assert [m["moved_at"] for m in saida["movements"]] == [
        "2026-02-01T09:00:00Z",
        "2026-02-03T10:00:00Z",
    ]
    assert {c["what"] for c in saida["changes"]} >= {"created_at", "movement", "committed_at"}


def test_impact_report_and_cases(cliente, quadro) -> None:
    """NGK-201 e 202: o relatório de impacto e o caso, do rascunho à retirada."""
    feito = _cartao(cliente, quadro, "entregue")
    for coluna in ("In Progress", "Done"):
        destino = next(c["id"] for c in quadro["columns"] if c["name"] == coluna)
        cliente.post(f"/cards/{feito['id']}/move", {"to_column_id": destino})
    relatorio = _chamar(cliente, "get_impact_report", board_ids=[quadro["id"]])
    assert relatorio["boards"][0]["deliveries"]["counted"] == 1
    with pytest.raises(mcp.ToolError, match="at least one board"):
        _chamar(cliente, "get_impact_report", board_ids=[])

    cliente.patch("/flags/impact_cases", {"is_enabled": True})
    try:
        hoje = relatorio["period"]["to"][:10]
        caso = _chamar(
            cliente,
            "create_impact_case",
            title=f"Caso MCP {uuid.uuid4().hex[:6]}",
            boards=[{"board_id": quadro["id"], "label": "Um produto"}],
            **{"from": "2026-01-01", "to": hoje},
        )["case"]
        assert caso["status"] == "draft" and caso["has_frozen_numbers"] is False
        previa = _chamar(cliente, "preview_impact_case", case_id=caso["id"])
        assert previa["report"]["boards"][0]["label"] == "Um produto"
        editado = _chamar(cliente, "update_impact_case", case_id=caso["id"], quote="Abro o quadro")
        assert editado["case"]["id"] == caso["id"]
        with pytest.raises(mcp.ToolError):
            _chamar(cliente, "update_impact_case", case_id=caso["id"])
        publicado = _chamar(cliente, "publish_impact_case", case_id=caso["id"])
        assert publicado["case"]["has_frozen_numbers"] is True
        assert publicado["public_url"].endswith(f"/api/v1/public/cases/{caso['slug']}")
        lista = _chamar(cliente, "list_impact_cases", status="published")
        assert caso["id"] in {c["id"] for c in lista["cases"]}
        assert _chamar(cliente, "withdraw_impact_case", case_id=caso["id"])["withdrawn"]
        assert _chamar(cliente, "delete_impact_case", case_id=caso["id"])["deleted"]
    finally:
        cliente.patch("/flags/impact_cases", {"is_enabled": False})


def test_explicit_policies_through_the_mcp(cliente, quadro) -> None:
    """NGK-159 (PE1–PE3): suggestions, exit criteria, the board's switch and the move."""
    sugestoes = _chamar(cliente, "get_exit_criteria_suggestions", board_id=quadro["id"])
    assert {s["column"] for s in sugestoes["suggestions"]} == {"Backlog", "In Progress"}

    backlog = next(c for c in quadro["columns"] if c["name"] == "Backlog")
    andamento = next(c for c in quadro["columns"] if c["name"] == "In Progress")
    coluna = _chamar(
        cliente, "update_column", column_id=backlog["id"], exit_criteria=["Entendido", "Priorizado"]
    )["column"]
    assert coluna["exit_criteria"] == ["Entendido", "Priorizado"]
    board = _chamar(cliente, "update_board", board_id=quadro["id"], explicit_policies=True)
    assert board["board"]["policies_active"] is True
    lido = _chamar(cliente, "get_board", board_id=quadro["id"])
    assert next(c for c in lido["columns"] if c["id"] == backlog["id"])["exit_criteria"] == [
        "Entendido",
        "Priorizado",
    ]

    parcial = _cartao(cliente, quadro, "Parcial")
    movido = _chamar(
        cliente,
        "move_card",
        card_id=parcial["id"],
        to_column_id=andamento["id"],
        policy_checked=["Entendido"],
    )
    assert movido["policy_unmet"] == ["Priorizado"]
    assert movido["movement"]["policy_unmet"] == ["Priorizado"]

    completo = _cartao(cliente, quadro, "Completo")
    movido = _chamar(
        cliente,
        "move_card",
        card_id=completo["id"],
        to_column_id=andamento["id"],
        policy_all_met=True,
    )
    assert "policy_unmet" not in movido


def test_project_forecast_health_through_the_mcp(cliente, quadro, db) -> None:
    from datetime import UTC, datetime, timedelta

    alvo = (datetime.now(UTC).date() + timedelta(days=30)).isoformat()
    chave = "H" + uuid.uuid4().hex[:4].upper()
    projeto = _chamar(cliente, "create_project", name="Saúde MCP", key=chave, target_date=alvo)
    projeto = projeto["project"]
    try:
        lista = _chamar(cliente, "list_projects")["projects"]
        selo = next(p for p in lista if p["id"] == projeto["id"])["forecast_health"]
        assert selo["band"] == "green" and selo["open_count"] == 0

        lido = _chamar(cliente, "get_project_forecast_health", project_id=chave, refresh=True)
        assert lido["band"] == "green" and lido["chance"] == 100.0 and lido["can_switch"]
        desligado = _chamar(
            cliente, "set_project_forecast_health", project_id=projeto["id"], enabled=False
        )
        assert desligado["enabled"] is False and desligado.get("band") is None
        with pytest.raises(mcp.ToolError, match="forecast_health_off"):
            _chamar(cliente, "get_project_forecast_health", project_id=chave, refresh=True)
        with pytest.raises(mcp.ToolError, match="enabled"):
            _chamar(cliente, "set_project_forecast_health", project_id=chave)
    finally:
        db.ex("DELETE FROM project_forecast_health WHERE project_id = ?", projeto["id"])
        _chamar(cliente, "update_project", project_id=projeto["id"], archive=True)
