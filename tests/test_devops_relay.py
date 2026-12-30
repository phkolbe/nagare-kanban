"""nagare-relay (NGK-141, F1b DevOps): recebe webhooks locais (Jenkins, Alertmanager,
CloudEvents) e lê as APIs do GitHub e do GitLab, guarda tudo numa fila em disco e manda
ao Nagare com reenvio. Contra servidores HTTP de mentira numa thread: um Nagare que cai e
volta, e uma ferramenta que responde o que o teste mandar."""

from __future__ import annotations

import importlib.util
import json
import os
import sys
import threading
import time
import urllib.error
import urllib.request
from collections.abc import Callable, Iterator
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any
from urllib.parse import parse_qs, urlsplit

import pytest

_PATH = Path(__file__).resolve().parents[1] / "devops" / "relay" / "nagare_relay.py"
_SPEC = importlib.util.spec_from_file_location("nagare_relay_teste", _PATH)
assert _SPEC and _SPEC.loader
relay = importlib.util.module_from_spec(_SPEC)
sys.modules[_SPEC.name] = relay
_SPEC.loader.exec_module(relay)

_LIMPAR = (
    "NAGARE_URL",
    "NAGARE_TOKEN",
    "NAGARE_CA_BUNDLE",
    "NAGARE_INSECURE",
    "NAGARE_TIMEOUT",
    "RELAY_CONFIG",
    "RELAY_DATA",
    "RELAY_LISTEN",
    "RELAY_INBOUND_TOKEN",
    "RELAY_GITHUB_REPOS",
    "RELAY_GITLAB_PROJECTS",
    "RELAY_FLAGD",
    "RELAY_POLL_INTERVAL",
    "RELAY_SEND_INTERVAL",
    "RELAY_BACKOFF_BASE",
    "RELAY_BACKOFF_MAX",
    "RELAY_MAX_QUEUE",
    "RELAY_BACKFILL_HOURS",
    "RELAY_SOURCE",
    "GITHUB_TOKEN",
    "GITHUB_API_URL",
    "GITLAB_TOKEN",
    "GITLAB_API_URL",
)


@pytest.fixture(autouse=True)
def _ambiente_limpo(monkeypatch: pytest.MonkeyPatch) -> None:
    for nome in _LIMPAR:
        monkeypatch.delenv(nome, raising=False)


# ---------------------------------------------------------------------------
# servidores de mentira
# ---------------------------------------------------------------------------


def _serve(handler: type[BaseHTTPRequestHandler]) -> tuple[ThreadingHTTPServer, str]:
    server = ThreadingHTTPServer(("127.0.0.1", 0), handler)
    server.daemon_threads = True
    threading.Thread(target=server.serve_forever, kwargs={"poll_interval": 0.05}).start()
    return server, f"http://127.0.0.1:{server.server_address[1]}"


def _answer(handler: BaseHTTPRequestHandler, status: int, payload: Any, **headers: str) -> None:
    raw = json.dumps(payload).encode("utf-8")
    handler.send_response(status)
    handler.send_header("Content-Type", "application/json")
    handler.send_header("Content-Length", str(len(raw)))
    for name, value in headers.items():
        handler.send_header(name.replace("_", "-"), value)
    handler.end_headers()
    handler.wfile.write(raw)


class _Nagare:
    """``modo``: ``ok``, ``fora`` (503), ``token`` (401). Um lote com o id ``ruim`` → 400;
    o id ``recusar`` → ``rejected``."""

    def __init__(self) -> None:
        self.modo = "ok"
        self.posts: list[dict[str, Any]] = []
        self.tentativas = 0
        self.last_deployment: dict[str, Any] = {"deployment": None}
        self.perguntas: list[dict[str, str]] = []
        self.url = ""

    def eventos(self) -> list[dict[str, Any]]:
        return [e for post in self.posts for e in post["body"]]


@pytest.fixture()
def nagare() -> Iterator[_Nagare]:
    estado = _Nagare()

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, fmt: str, *args: Any) -> None:
            pass

        def do_GET(self) -> None:
            parts = urlsplit(self.path)
            estado.perguntas.append({k: v[0] for k, v in parse_qs(parts.query).items()})
            _answer(self, 200, estado.last_deployment)

        def do_POST(self) -> None:
            length = int(self.headers.get("Content-Length") or 0)
            body = json.loads(self.rfile.read(length).decode("utf-8"))
            estado.tentativas += 1
            if estado.modo == "fora":
                _answer(self, 503, {"error": {"code": "unavailable", "message": "fora"}})
                return
            if estado.modo == "token":
                _answer(self, 401, {"error": {"code": "invalid_token", "message": "token"}})
                return
            if any(e.get("id") == "ruim" for e in body):
                _answer(self, 400, {"error": {"code": "invalid_event", "message": "ruim"}})
                return
            estado.posts.append(
                {
                    "body": body,
                    "content_type": self.headers.get("Content-Type"),
                    "authorization": self.headers.get("Authorization"),
                }
            )
            results = [
                {
                    "id": e["id"],
                    "result": "rejected" if e["id"] == "recusar" else "accepted",
                    "reason": "unknown type" if e["id"] == "recusar" else None,
                    "cards": [k for k in (e.get("nagarecardkeys") or "").split(",") if k],
                }
                for e in body
            ]
            _answer(self, 202, {"results": results})

    server, base = _serve(Handler)
    estado.url = f"{base}/api/v1"
    try:
        yield estado
    finally:
        server.shutdown()
        server.server_close()


class _Ferramenta:
    """Responde ``rotas[caminho]`` (sem olhar a consulta) e guarda as consultas."""

    def __init__(self) -> None:
        self.rotas: dict[str, Any] = {}
        self.chamadas: list[tuple[str, dict[str, str], dict[str, str]]] = []
        self.url = ""


@pytest.fixture()
def ferramenta() -> Iterator[_Ferramenta]:
    estado = _Ferramenta()

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, fmt: str, *args: Any) -> None:
            pass

        def do_GET(self) -> None:
            parts = urlsplit(self.path)
            query = {k: v[0] for k, v in parse_qs(parts.query).items()}
            estado.chamadas.append((parts.path, query, dict(self.headers)))
            if parts.path not in estado.rotas:
                _answer(self, 404, {"message": f"404 {parts.path}"})
                return
            _answer(self, 200, estado.rotas[parts.path])

    server, base = _serve(Handler)
    estado.url = base
    try:
        yield estado
    finally:
        server.shutdown()
        server.server_close()


def _config(tmp_path: Path, url: str, **extra: Any) -> Any:
    valores: dict[str, Any] = {
        "nagare_url": url,
        "nagare_token": "ngi_relay",
        "data_dir": tmp_path / "dados",
        "timeout": 3.0,
        "send_interval": 0.05,
        "backoff_base": 0.05,
        "backoff_max": 0.2,
    }
    valores.update(extra)
    return relay.Config(**valores)


def _esperar(condicao: Callable[[], bool], segundos: float = 10.0) -> None:
    fim = time.monotonic() + segundos
    while time.monotonic() < fim:
        if condicao():
            return
        time.sleep(0.05)
    raise AssertionError("a condição não chegou a tempo")


def _post(url: str, payload: Any, token: str | None = None) -> tuple[int, Any]:
    headers = {"Content-Type": "application/json"}
    if token:
        headers["Authorization"] = f"Bearer {token}"
    data = json.dumps(payload).encode("utf-8")
    request = urllib.request.Request(url, data=data, headers=headers, method="POST")
    try:
        with urllib.request.urlopen(request, timeout=5) as response:
            return response.status, json.loads(response.read())
    except urllib.error.HTTPError as exc:
        with exc:
            return exc.code, json.loads(exc.read() or b"{}")


_JENKINS = {
    "name": "loja-deploy",
    "url": "job/loja-deploy/",
    "build": {
        "full_url": "https://jenkins.acme/job/loja-deploy/42/",
        "number": 42,
        "phase": "COMPLETED",
        "status": "FAILURE",
        "scm": {
            "url": "https://git.acme/loja.git",
            "branch": "origin/feature/NGK-5-carrinho",
            "commit": "a" * 40,
        },
        "parameters": {"NAGARE_CARDS": "NGK-5,ngk-6"},
    },
}


# ---------------------------------------------------------------------------
# configuração
# ---------------------------------------------------------------------------


def test_so_https_para_o_nagare_e_http_so_no_loopback() -> None:
    assert relay.check_nagare_url("https://nagare.acme/api/v1/") == "https://nagare.acme/api/v1"
    assert relay.check_nagare_url("http://127.0.0.1:8770/api/v1") == "http://127.0.0.1:8770/api/v1"
    assert relay.check_nagare_url("http://localhost/api/v1") == "http://localhost/api/v1"
    for errada in ("http://nagare.acme/api/v1", "ftp://x/y", "nagare.acme"):
        with pytest.raises(relay.RelayError, match="https"):
            relay.check_nagare_url(errada)


def test_config_le_o_arquivo_e_os_segredos_so_do_ambiente(tmp_path: Path) -> None:
    arquivo = tmp_path / "relay.json"
    arquivo.write_text(
        json.dumps(
            {
                "nagare": {"url": "https://nagare.acme/api/v1"},
                "data_dir": str(tmp_path / "d"),
                "receive": {"listen": "0.0.0.0:8787"},
                "read": {
                    "interval": 30,
                    "github": {"repos": ["acme/loja"]},
                    "gitlab": {"api_url": "https://git.acme/api/v4", "projects": "g/p, g/q"},
                },
            }
        ),
        encoding="utf-8",
    )
    env = {
        "NAGARE_TOKEN": "ngi_x",
        "RELAY_INBOUND_TOKEN": "entrada",
        "GITHUB_TOKEN": "ghp_x",
        "GITLAB_TOKEN": "glpat_x",
    }
    config = relay.load_config(str(arquivo), env)
    assert config.nagare_url == "https://nagare.acme/api/v1"
    assert config.listen == "0.0.0.0:8787"
    assert config.poll_interval == 30
    assert [(t.kind, t.api_url, t.repos, t.token) for t in config.tools] == [
        ("github", "https://api.github.com", ["acme/loja"], "ghp_x"),
        ("gitlab", "https://git.acme/api/v4", ["g/p", "g/q"], "glpat_x"),
    ]
    assert config.receives and config.reads

    # Escutar fora do loopback sem token de entrada: recusa.
    with pytest.raises(relay.RelayError, match="RELAY_INBOUND_TOKEN"):
        relay.load_config(str(arquivo), {**env, "RELAY_INBOUND_TOKEN": ""})
    # Ler sem o token da ferramenta: lê como anônimo (só o público, NGK-204)...
    anonimo = relay.load_config(str(arquivo), {**env, "GITLAB_TOKEN": ""})
    assert [t.token for t in anonimo.tools] == ["ghp_x", ""]
    # ... a não ser que o arquivo nomeie o token: aí a falta é engano e recusa.
    dados = json.loads(arquivo.read_text(encoding="utf-8"))
    dados["read"]["gitlab"]["token_env"] = "GITLAB_LEITURA"
    nomeado = tmp_path / "nomeado.json"
    nomeado.write_text(json.dumps(dados), encoding="utf-8")
    with pytest.raises(relay.RelayError, match="GITLAB_LEITURA"):
        relay.load_config(str(nomeado), env)
    # Sem o token do Nagare: recusa.
    with pytest.raises(relay.RelayError, match="NAGARE_TOKEN"):
        relay.load_config(str(arquivo), {**env, "NAGARE_TOKEN": ""})
    # Segredo no arquivo: recusa.
    arquivo.write_text(json.dumps({"nagare": {"url": "https://n/a"}, "token": "x"}), "utf-8")
    with pytest.raises(relay.RelayError, match="variável de ambiente"):
        relay.load_config(str(arquivo), env)


def test_config_so_do_ambiente(tmp_path: Path) -> None:
    config = relay.load_config(
        None,
        {
            "NAGARE_URL": "https://nagare.acme/api/v1",
            "NAGARE_TOKEN": "ngi_x",
            "RELAY_DATA": str(tmp_path),
            "RELAY_LISTEN": "127.0.0.1:9000",
            "RELAY_GITHUB_REPOS": "acme/a,acme/b",
            "GITHUB_TOKEN": "t",
            "GITHUB_API_URL": "https://ghe.acme/api/v3/",
            "RELAY_BACKOFF_MAX": "60",
        },
    )
    assert config.listen == "127.0.0.1:9000"
    assert config.inbound_token == ""
    assert config.tools[0].api_url == "https://ghe.acme/api/v3"
    assert config.tools[0].repos == ["acme/a", "acme/b"]
    assert config.backoff_max == 60
    with pytest.raises(relay.RelayError, match="número"):
        relay.load_config(
            None, {"NAGARE_URL": "https://n/a", "NAGARE_TOKEN": "x", "RELAY_MAX_QUEUE": "muitos"}
        )


def test_ler_github_publico_sem_token(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    """NGK-204 (DO2): repositório público sem token, no limite da API anônima."""
    env = {
        "NAGARE_URL": "https://nagare.acme/api/v1",
        "NAGARE_TOKEN": "ngi_x",
        "RELAY_DATA": str(tmp_path),
        "RELAY_GITHUB_REPOS": "acme/a",
        "RELAY_POLL_INTERVAL": "300",
    }
    config = relay.load_config(None, env)
    tool = config.tools[0]
    assert tool.token == ""
    assert "Authorization" not in relay.ToolApi(tool, 5).headers
    # 3 leituras a cada 5 min = 36 por hora, dentro das 60.
    assert "~36 chamadas por hora" in relay.anonymous_reading(tool, 300)
    assert "passa do limite" not in relay.anonymous_reading(tool, 300)
    assert "RELAY_POLL_INTERVAL >= 180" in relay.anonymous_reading(tool, 60)

    for name in list(os.environ):
        if name.startswith(("NAGARE_", "RELAY_", "GITHUB_", "GITLAB_")):
            monkeypatch.delenv(name)
    for name, value in env.items():
        monkeypatch.setenv(name, value)
    assert relay.main(["check"]) == 0
    assert "sem token: só repositórios públicos" in capsys.readouterr().out


# ---------------------------------------------------------------------------
# tradutores
# ---------------------------------------------------------------------------


def test_jenkins_vira_pipelinerun() -> None:
    (event,) = relay.from_jenkins(_JENKINS, "nagare-relay")
    assert event["type"] == "dev.cdevents.pipelinerun.finished.0.2.0"
    assert event["source"] == "nagare-relay/jenkins"
    assert event["id"] == "jenkins/job/loja-deploy/#42/finished"
    assert event["nagarecardkeys"] == "NGK-5,NGK-6"
    assert event["nagareactorkind"] == "bot"
    content = event["data"]["subject"]["content"]
    assert content["outcome"] == "failure"
    assert content["branch"] == "feature/NGK-5-carrinho"
    assert content["commit"] == "a" * 40
    assert content["pipelineName"] == "loja-deploy"
    assert content["url"] == "https://jenkins.acme/job/loja-deploy/42/"

    started = json.loads(json.dumps(_JENKINS))
    started["build"]["phase"] = "STARTED"
    started["build"].pop("status")
    (event,) = relay.from_jenkins(started, "nagare-relay")
    assert event["type"] == "dev.cdevents.pipelinerun.started.0.2.0"
    assert "outcome" not in event["data"]["subject"]["content"]

    # FINALIZED tem o mesmo id do COMPLETED: o Nagare descarta o repetido.
    finalized = json.loads(json.dumps(_JENKINS))
    finalized["build"]["phase"] = "FINALIZED"
    assert relay.from_jenkins(finalized, "x")[0]["id"].endswith("#42/finished")
    queued = json.loads(json.dumps(_JENKINS))
    queued["build"]["phase"] = "QUEUED"
    assert relay.from_jenkins(queued, "x") == []
    with pytest.raises(ValueError, match="Notification"):
        relay.from_jenkins({"name": "x"}, "x")


def test_alertmanager_vira_incidente() -> None:
    payload = {
        "version": "4",
        "status": "firing",
        "externalURL": "http://am.acme",
        "alerts": [
            {
                "status": "firing",
                "labels": {
                    "alertname": "ErroAlto",
                    "service": "loja",
                    "environment": "prod",
                    "nagare_cards": "NGK-8",
                },
                "annotations": {"summary": "5xx acima de 5%"},
                "startsAt": "2026-12-07T10:00:00.123Z",
                "endsAt": "0001-01-01T00:00:00Z",
                "generatorURL": "http://prom.acme/graph",
                "fingerprint": "abc123",
            },
            {
                "status": "resolved",
                "labels": {"alertname": "Lento", "job": "api", "env": "hml"},
                "annotations": {"nagare_cards": "NGK-9 e NGK-10"},
                "startsAt": "2026-12-07T09:00:00Z",
                "endsAt": "2026-12-07T09:30:00Z",
                "fingerprint": "def456",
            },
        ],
    }
    firing, resolved = relay.from_alertmanager(payload, "nagare-relay")
    assert firing["type"] == "dev.cdevents.incident.detected.0.1.0"
    assert firing["id"] == "alertmanager/abc123/2026-12-07T10:00:00.123Z/detected"
    assert firing["time"] == "2026-12-07T10:00:00Z"
    assert firing["nagarecardkeys"] == "NGK-8"
    content = firing["data"]["subject"]["content"]
    assert content["title"] == "ErroAlto: 5xx acima de 5%"
    assert content["environment"] == {"id": "prod"}
    assert content["service"] == {"id": "loja"}
    assert content["url"] == "http://prom.acme/graph"
    assert resolved["type"] == "dev.cdevents.incident.resolved.0.1.0"
    assert resolved["time"] == "2026-12-07T09:30:00Z"
    assert resolved["nagarecardkeys"] == "NGK-9,NGK-10"
    assert resolved["data"]["subject"]["content"]["environment"] == {"id": "hml"}


def test_cloudevent_pronto_completa_o_id_e_confere_o_envelope() -> None:
    (event,) = relay.from_cloudevents({"type": "dev.cdevents.change.merged.0.2.0", "source": "s"})
    assert event["specversion"] == "1.0" and event["id"]
    assert len(relay.from_cloudevents([{"type": "t", "source": "s", "id": "1"}] * 2)) == 2
    with pytest.raises(ValueError, match="type e source"):
        relay.from_cloudevents({"type": "t"})
    with pytest.raises(ValueError):
        relay.from_cloudevents("texto")


def test_parse_time_aceita_o_que_as_apis_mandam() -> None:
    assert relay.iso(relay.parse_time("2026-12-07T10:00:00Z")) == "2026-12-07T10:00:00Z"
    assert relay.iso(relay.parse_time("2026-12-07T10:00:00.1234567Z")) == "2026-12-07T10:00:00Z"
    assert relay.iso(relay.parse_time("2026-12-07T07:00:00-03:00")) == "2026-12-07T10:00:00Z"
    assert relay.parse_time("ontem") is None and relay.parse_time(None) is None


# ---------------------------------------------------------------------------
# fila e envio
# ---------------------------------------------------------------------------


def _ce(event_id: str, keys: str | None = None) -> dict[str, Any]:
    event = {"specversion": "1.0", "id": event_id, "source": "teste", "type": "t"}
    if keys:
        event["nagarecardkeys"] = keys
    return event


def test_receber_webhook_e_entregar_depois_da_queda(tmp_path: Path, nagare: _Nagare) -> None:
    """O "pronto quando" do cartão: o relay recebe o webhook local, o Nagare está fora,
    o evento espera na fila em disco e chega quando o Nagare volta."""
    nagare.modo = "fora"
    config = _config(tmp_path, nagare.url, listen="127.0.0.1:0", inbound_token="segredo-de-entrada")
    ponte = relay.Relay(config)
    rodando = threading.Thread(target=ponte.run, daemon=True)
    rodando.start()
    _esperar(lambda: ponte.server is not None)
    base = f"http://127.0.0.1:{ponte.server.server_address[1]}"
    try:
        assert _post(f"{base}/jenkins", _JENKINS)[0] == 401
        assert _post(f"{base}/jenkins?token=errado", _JENKINS)[0] == 401
        status, corpo = _post(f"{base}/jenkins", _JENKINS, token="segredo-de-entrada")
        assert (status, corpo) == (202, {"queued": 1})

        _esperar(lambda: nagare.tentativas >= 3)
        assert ponte.queue.size() == 1
        assert nagare.posts == []
        with urllib.request.urlopen(f"{base}/healthz", timeout=5) as resposta:
            assert json.loads(resposta.read())["queue"] == 1

        nagare.modo = "ok"
        _esperar(lambda: ponte.queue.size() == 0)
        (post,) = nagare.posts
        assert post["content_type"] == "application/cloudevents-batch+json"
        assert post["authorization"] == "Bearer ngi_relay"
        (event,) = post["body"]
        assert event["type"] == "dev.cdevents.pipelinerun.finished.0.2.0"
        assert event["nagarecardkeys"] == "NGK-5,NGK-6"
        assert ponte.queue.dead_size() == 0
    finally:
        ponte.stop()
        rodando.join(timeout=5)
    assert not rodando.is_alive()


def test_receber_recusa_o_que_nao_entende(tmp_path: Path, nagare: _Nagare) -> None:
    config = _config(tmp_path, nagare.url, listen="127.0.0.1:0")
    ponte = relay.Relay(config)
    ponte.start_receiver()
    base = f"http://127.0.0.1:{ponte.server.server_address[1]}"
    try:
        assert _post(f"{base}/outra", {})[0] == 404
        assert _post(f"{base}/alertmanager", {"x": 1})[0] == 400
        assert _post(f"{base}/events", {"type": "t"})[0] == 400
        status, corpo = _post(f"{base}/events", [_ce("1"), _ce("2")])
        assert (status, corpo) == (202, {"queued": 2})
        ponte.queue.max_items = 2
        assert _post(f"{base}/events", _ce("3"))[0] == 503
    finally:
        ponte.server.shutdown()
        ponte.server.server_close()


def test_fila_em_disco_sobrevive_ao_reinicio(tmp_path: Path, nagare: _Nagare) -> None:
    # Primeiro processo: o Nagare não responde (ninguém escuta na porta 9).
    fora = relay.Relay(_config(tmp_path, "http://127.0.0.1:9/api/v1", timeout=1.0))
    fora.queue.put([_ce("a", "NGK-1"), _ce("b")])
    assert fora.flush_once() is False
    assert fora.failures == 1
    assert fora.queue.size() == 2
    del fora

    # Outro processo, a mesma pasta: entrega na ordem de chegada.
    volta = relay.Relay(_config(tmp_path, nagare.url))
    assert volta.queue.size() == 2
    assert volta.flush_once() is True
    assert [e["id"] for e in nagare.eventos()] == ["a", "b"]
    assert volta.queue.size() == 0


def test_espera_cresce_ate_o_maximo_e_respeita_retry_after(tmp_path: Path, nagare: _Nagare) -> None:
    ponte = relay.Relay(_config(tmp_path, nagare.url, backoff_base=1.0, backoff_max=8.0))
    assert ponte.backoff() == ponte.config.send_interval
    esperas = []
    for falhas in (1, 2, 3, 4, 6):
        ponte.failures = falhas
        esperas.append(ponte.backoff())
    assert 0.8 <= esperas[0] <= 1.2
    assert 1.6 <= esperas[1] <= 2.4
    assert 3.2 <= esperas[2] <= 4.8
    assert all(e <= 8.0 * 1.2 for e in esperas)
    ponte.failures, ponte.retry_after = 1, 5.0
    assert ponte.backoff() >= 5.0


def test_queda_longa_nao_derruba_o_relay(tmp_path: Path, nagare: _Nagare) -> None:
    # NGK-249: depois de 1.024 falhas seguidas, 2 ** n não cabia num float e o relay caía.
    ponte = relay.Relay(_config(tmp_path, nagare.url, backoff_base=2.0, backoff_max=300.0))
    for falhas in (1_024, 1_025, 1_026, 100_000):
        ponte.failures = falhas
        assert 300.0 * 0.8 <= ponte.backoff() <= 300.0 * 1.2


def test_lote_recusado_vai_um_a_um_e_so_o_ruim_vai_para_dead(
    tmp_path: Path, nagare: _Nagare
) -> None:
    ponte = relay.Relay(_config(tmp_path, nagare.url))
    ponte.queue.put([_ce("bom-1"), _ce("ruim"), _ce("recusar"), _ce("bom-2")])
    assert ponte.flush_once() is True
    assert sorted(e["id"] for e in nagare.eventos()) == ["bom-1", "bom-2", "recusar"]
    assert ponte.queue.size() == 0
    mortos = sorted(
        (json.loads(p.read_text(encoding="utf-8")) for p in ponte.queue.dead_dir.glob("*.json")),
        key=lambda m: m["event"]["id"],
    )
    assert [(m["event"]["id"], m["reason"][:12]) for m in mortos] == [
        ("recusar", "rejected: un"),
        ("ruim", "HTTP 400 em "),
    ]


def test_token_errado_segura_a_fila(tmp_path: Path, nagare: _Nagare) -> None:
    nagare.modo = "token"
    ponte = relay.Relay(_config(tmp_path, nagare.url))
    ponte.queue.put([_ce("x")])
    assert ponte.flush_once() is False
    assert ponte.queue.size() == 1 and ponte.queue.dead_size() == 0
    nagare.modo = "ok"
    assert ponte.flush_once() is True
    assert ponte.queue.size() == 0


def test_arquivo_ilegivel_na_fila_vai_para_dead(tmp_path: Path, nagare: _Nagare) -> None:
    ponte = relay.Relay(_config(tmp_path, nagare.url))
    (ponte.queue.dir / "00000000000000000001-000001-aaaaaaaa.json").write_text("{", "utf-8")
    ponte.queue.put([_ce("ok")])
    assert ponte.flush_once() is True
    assert [e["id"] for e in nagare.eventos()] == ["ok"]
    assert ponte.queue.dead_size() == 1


# ---------------------------------------------------------------------------
# modo ler
# ---------------------------------------------------------------------------

_CURSOR = "2026-12-07T10:00:00Z"


def _tool(kind: str, url: str, repos: list[str]) -> Any:
    return relay.ToolConfig(kind=kind, api_url=url, token=f"{kind}-token", repos=repos)


def test_ler_github(tmp_path: Path, nagare: _Nagare, ferramenta: _Ferramenta) -> None:
    repo = "acme/loja"
    ferramenta.rotas = {
        f"/repos/{repo}/pulls": [
            {
                "number": 12,
                "title": "Carrinho novo (NGK-5)",
                "body": "corpo",
                "state": "closed",
                "html_url": "https://github.com/acme/loja/pull/12",
                "created_at": "2026-12-07T10:05:00Z",
                "updated_at": "2026-12-07T11:00:00Z",
                "merged_at": "2026-12-07T11:00:00Z",
                "closed_at": "2026-12-07T11:00:00Z",
                "merge_commit_sha": "m" * 40,
                "user": {"login": "dependabot[bot]", "type": "Bot"},
                "head": {"ref": "feature/NGK-5", "sha": "h" * 40},
                "base": {"ref": "main", "repo": {"html_url": "https://github.com/acme/loja"}},
            },
            {
                "number": 3,
                "title": "Velho",
                "state": "open",
                "created_at": "2026-12-01T10:00:00Z",
                "updated_at": "2026-12-07T09:00:00Z",
                "head": {"ref": "x"},
                "base": {"ref": "main"},
            },
        ],
        f"/repos/{repo}/actions/runs": {
            "workflow_runs": [
                {
                    "id": 700,
                    "name": "CI",
                    "status": "completed",
                    "conclusion": "failure",
                    "run_attempt": 2,
                    "html_url": "https://github.com/acme/loja/actions/runs/700",
                    "head_branch": "feature/NGK-5",
                    "head_sha": "h" * 40,
                    "display_title": "Carrinho novo (NGK-5)",
                    "updated_at": "2026-12-07T10:30:00Z",
                    "actor": {"login": "ana"},
                },
                {
                    "id": 701,
                    "name": "CI",
                    "status": "in_progress",
                    "run_started_at": "2026-12-07T10:40:00Z",
                    "updated_at": "2026-12-07T10:41:00Z",
                    "head_branch": "main",
                },
                {
                    "id": 702,
                    "name": "Docs",
                    "status": "completed",
                    "conclusion": "skipped",
                    "updated_at": "2026-12-07T10:42:00Z",
                },
            ]
        },
        f"/repos/{repo}/deployments": [
            {
                "id": 90,
                "environment": "hml",
                "sha": "d" * 40,
                "ref": "v1.4.2",
                "payload": {},
                "updated_at": "2026-12-07T11:10:00Z",
                "creator": {"login": "ana", "type": "User"},
            },
            {
                "id": 91,
                "environment": "prod",
                "sha": "e" * 40,
                "ref": "v1.4.3",
                "updated_at": "2026-12-07T11:20:00Z",
            },
        ],
        f"/repos/{repo}/deployments/90/statuses": [
            {
                "id": 5001,
                "state": "success",
                "created_at": "2026-12-07T11:10:00Z",
                "environment_url": "https://hml.acme",
            }
        ],
        f"/repos/{repo}/deployments/91/statuses": [{"id": 5002, "state": "in_progress"}],
        f"/repos/{repo}/compare/{'b' * 40}...{'d' * 40}": {
            "commits": [
                {"sha": "c1", "commit": {"message": "Carrinho (NGK-5)"}},
                {"sha": "c2", "commit": {"message": "Ajuste (NGK-6)"}},
            ]
        },
    }
    nagare.last_deployment = {"deployment": {"commit": "b" * 40}}
    config = _config(tmp_path, nagare.url, tools=[_tool("github", ferramenta.url, [repo])])
    ponte = relay.Relay(config)
    for recurso in ("changes", "runs", "deployments"):
        ponte.state.set_cursor(f"github:{repo}:{recurso}", _CURSOR)

    assert ponte.poll_once() == 5
    assert ponte.flush_once() is True
    eventos = {e["id"]: e for e in nagare.eventos()}
    assert sorted(eventos) == sorted(
        [
            f"github/{repo}/pr/12/created",
            f"github/{repo}/pr/12/merged",
            f"github/{repo}/run/700/2/finished",
            f"github/{repo}/run/701/1/started",
            f"github/{repo}/deployment/90/5001",
        ]
    )
    merged = eventos[f"github/{repo}/pr/12/merged"]
    assert merged["type"] == "dev.cdevents.change.merged.0.2.0"
    assert merged["source"] == f"nagare-relay/github/{repo}"
    assert merged["nagareactorkind"] == "bot"
    content = merged["data"]["subject"]["content"]
    assert content["branch"] == "feature/NGK-5" and content["target_branch"] == "main"
    assert content["commit"] == "m" * 40 and content["number"] == 12
    run = eventos[f"github/{repo}/run/700/2/finished"]["data"]["subject"]["content"]
    assert run["outcome"] == "failure" and run["title"] == "Carrinho novo (NGK-5)"
    deploy = eventos[f"github/{repo}/deployment/90/5001"]
    assert deploy["type"] == "dev.cdevents.service.deployed.0.2.0"
    assert deploy["subject"] == "loja"
    content = deploy["data"]["subject"]["content"]
    assert content["environment"] == {"id": "hml"} and content["artifactId"] == "v1.4.2"
    assert content["url"] == "https://hml.acme"
    assert [c["message"] for c in content["commits"]] == ["Carrinho (NGK-5)", "Ajuste (NGK-6)"]
    # O último deploy veio do Nagare (o relay ainda não tinha histórico).
    assert nagare.perguntas == [{"environment": "hml", "service": "loja"}]
    assert ponte.state.deploy(f"github:{repo}:hml") == "d" * 40

    # O token da ferramenta só vai para a ferramenta.
    assert all(h.get("Authorization") == "Bearer github-token" for _, _, h in ferramenta.chamadas)
    assert all("github-token" not in json.dumps(e) for e in nagare.eventos())

    # Os cursores andaram; o deploy em prod (ainda rodando) segura o cursor dos deploys.
    assert ponte.state.cursor(f"github:{repo}:changes") == "2026-12-07T11:00:00Z"
    assert ponte.state.cursor(f"github:{repo}:runs") == "2026-12-07T10:42:00Z"
    assert ponte.state.cursor(f"github:{repo}:deployments") == "2026-12-07T11:10:00Z"

    # Segunda leitura: nada novo até o deploy em prod terminar.
    assert ponte.poll_once() == 0
    ferramenta.rotas[f"/repos/{repo}/deployments/91/statuses"] = [
        {"id": 5003, "state": "failure", "created_at": "2026-12-07T11:25:00Z"}
    ]
    assert ponte.poll_once() == 1
    assert ponte.flush_once() is True
    falha = nagare.eventos()[-1]
    assert falha["id"] == f"github/{repo}/deployment/91/5003"
    assert falha["data"]["subject"]["content"]["outcome"] == "failure"
    assert ponte.state.deploy(f"github:{repo}:prod") is None


def test_ler_gitlab(tmp_path: Path, nagare: _Nagare, ferramenta: _Ferramenta) -> None:
    projeto = "acme/pagamentos"
    codificado = "/projects/acme%2Fpagamentos"
    ferramenta.rotas = {
        f"{codificado}/merge_requests": [
            {
                "iid": 4,
                "title": "Pix (NGK-11)",
                "description": "",
                "state": "merged",
                "web_url": "https://gitlab.com/acme/pagamentos/-/merge_requests/4",
                "source_branch": "NGK-11-pix",
                "target_branch": "main",
                "created_at": "2026-12-06T10:00:00Z",
                "updated_at": "2026-12-07T10:30:00.000Z",
                "merged_at": "2026-12-07T10:30:00.000Z",
                "merge_commit_sha": "f" * 40,
                "author": {"username": "bia"},
            }
        ],
        f"{codificado}/pipelines": [
            {
                "id": 55,
                "status": "success",
                "ref": "main",
                "sha": "f" * 40,
                "web_url": "https://gitlab.com/acme/pagamentos/-/pipelines/55",
                "updated_at": "2026-12-07T10:50:00Z",
                "finished_at": "2026-12-07T10:50:00Z",
            },
            {"id": 56, "status": "pending", "ref": "main", "updated_at": "2026-12-07T10:51:00Z"},
        ],
        f"{codificado}/repository/commits/{'f' * 40}": {
            "id": "f" * 40,
            "title": "Merge branch 'NGK-11-pix'",
            "message": "Merge branch 'NGK-11-pix'\n\nPix (NGK-11)",
        },
        f"{codificado}/deployments": [
            {
                "id": 7,
                "status": "success",
                "sha": "f" * 40,
                "ref": "v2.0.0",
                "environment": {"name": "hml"},
                "deployable": {"web_url": "https://gitlab.com/acme/pagamentos/-/jobs/9"},
                "user": {"username": "bia"},
                "updated_at": "2026-12-07T11:00:00Z",
            }
        ],
    }
    config = _config(tmp_path, nagare.url, tools=[_tool("gitlab", ferramenta.url, [projeto])])
    ponte = relay.Relay(config)
    for recurso in ("changes", "runs", "deployments"):
        ponte.state.set_cursor(f"gitlab:{projeto}:{recurso}", _CURSOR)

    assert ponte.poll_once() == 3
    assert ponte.flush_once() is True
    eventos = {e["id"]: e for e in nagare.eventos()}
    assert sorted(eventos) == [
        f"gitlab/{projeto}/deployment/7/success",
        f"gitlab/{projeto}/mr/4/merged",
        f"gitlab/{projeto}/pipeline/55/finished",
    ]
    mr = eventos[f"gitlab/{projeto}/mr/4/merged"]["data"]["subject"]["content"]
    assert mr["branch"] == "NGK-11-pix" and mr["commit"] == "f" * 40
    assert mr["repository"] == {"id": projeto, "url": f"{ferramenta.url}/{projeto}"}
    pipeline = eventos[f"gitlab/{projeto}/pipeline/55/finished"]["data"]["subject"]["content"]
    assert pipeline["outcome"] == "success" and pipeline["title"] == "Merge branch 'NGK-11-pix'"
    deploy = eventos[f"gitlab/{projeto}/deployment/7/success"]["data"]["subject"]["content"]
    assert deploy["environment"] == {"id": "hml"} and deploy["artifactId"] == "v2.0.0"
    # Sem deploy anterior (nem no relay nem no Nagare): só o commit implantado.
    assert [c["message"] for c in deploy["commits"]] == [
        "Merge branch 'NGK-11-pix'\n\nPix (NGK-11)"
    ]
    # O GitLab recebe o cursor e o token no cabeçalho dele.
    _path, query, headers = next(c for c in ferramenta.chamadas if c[0].endswith("/pipelines"))
    assert query["updated_after"] == _CURSOR and query["order_by"] == "updated_at"
    assert headers.get("Private-Token") == "gitlab-token"
    assert ponte.state.deploy(f"gitlab:{projeto}:hml") == "f" * 40


def test_primeira_leitura_comeca_agora_sem_despejar_o_historico(
    tmp_path: Path, nagare: _Nagare, ferramenta: _Ferramenta
) -> None:
    repo = "acme/loja"
    ferramenta.rotas = {
        f"/repos/{repo}/pulls": [
            {
                "number": 1,
                "state": "closed",
                "created_at": "2026-01-01T00:00:00Z",
                "updated_at": "2026-01-02T00:00:00Z",
                "merged_at": "2026-01-02T00:00:00Z",
                "head": {},
                "base": {},
            }
        ],
        f"/repos/{repo}/actions/runs": {"workflow_runs": []},
        f"/repos/{repo}/deployments": [],
    }
    ponte = relay.Relay(
        _config(tmp_path, nagare.url, tools=[_tool("github", ferramenta.url, [repo])])
    )
    assert ponte.poll_once() == 0
    assert ponte.state.cursor(f"github:{repo}:changes") is not None


def test_ferramenta_fora_nao_derruba_a_leitura(tmp_path: Path, nagare: _Nagare) -> None:
    tool = _tool("github", "http://127.0.0.1:9", ["acme/loja"])
    ponte = relay.Relay(_config(tmp_path, nagare.url, timeout=1.0, tools=[tool]))
    assert ponte.poll_once() == 0
    assert ponte.flush_once() is True


# ---------------------------------------------------------------------------
# modo ler: flagd (F3, NGK-135, DVO-11)
# ---------------------------------------------------------------------------


def _flagd(**flags: Any) -> dict[str, Any]:
    return {"$schema": "https://flagd.dev/schema/v0/flags.json", "flags": flags}


def _bool_flag(state: str = "ENABLED", default: str = "on", **extra: Any) -> dict[str, Any]:
    return {
        "state": state,
        "variants": {"on": True, "off": False},
        "defaultVariant": default,
        **extra,
    }


def test_flagd_o_que_cada_flag_serve() -> None:
    serve = relay.flagd_serving
    assert serve(_bool_flag()) == {"state": "released", "percentage": 100.0, "audience": False}
    assert serve(_bool_flag(default="off"))["state"] == "off"
    assert serve(_bool_flag(state="DISABLED"))["state"] == "off"
    fracao = {"fractional": [{"var": "email"}, ["on", 10], ["off", 90]]}
    assert serve(_bool_flag(default="off", targeting=fracao)) == {
        "state": "partial",
        "percentage": 10.0,
        "audience": False,
    }
    regra = {"if": [{"ends_with": [{"var": "email"}, "@acme.com"]}, "on", "off"]}
    assert serve(_bool_flag(default="off", targeting=regra)) == {
        "state": "released",
        "percentage": 0.0,
        "audience": True,
    }
    # regra sem "senão": quem não casa fica na variante padrão (ligada) → todos
    sem_senao = {"if": [{"in": [{"var": "tier"}, ["beta"]]}, "off"]}
    assert serve(_bool_flag(targeting=sem_senao))["state"] == "released"
    # $ref para os $evaluators do arquivo
    avaliadores = {"funcionarios": regra}
    ref = _bool_flag(default="off", targeting={"$ref": "funcionarios"})
    assert serve(ref, avaliadores)["audience"] is True
    # variantes que não são booleanas: só a "off" desliga
    cor = {"state": "ENABLED", "variants": {"azul": "#00f", "off": ""}, "defaultVariant": "azul"}
    assert serve(cor)["state"] == "released"
    assert serve({**cor, "defaultVariant": "off"})["state"] == "off"


def test_config_do_flagd_no_arquivo_e_no_ambiente(tmp_path: Path) -> None:
    arquivo = tmp_path / "relay.json"
    arquivo.write_text(
        json.dumps(
            {
                "nagare": {"url": "https://nagare.acme/api/v1"},
                "read": {
                    "flagd": [
                        {"environment": "prod", "path": "/etc/flagd/flags.json"},
                        {
                            "environment": "hml",
                            "name": "loja-hml",
                            "url": "https://flagd-hml/flags.json",
                            "token_env": "FLAGD_TOKEN",
                        },
                    ]
                },
            }
        ),
        encoding="utf-8",
    )
    env = {"NAGARE_TOKEN": "ngi_x", "FLAGD_TOKEN": "segredo"}
    config = relay.load_config(str(arquivo), env)
    assert [(f.name, f.environment, f.location, f.token) for f in config.flagd] == [
        ("prod", "prod", "/etc/flagd/flags.json", ""),
        ("loja-hml", "hml", "https://flagd-hml/flags.json", "segredo"),
    ]
    assert config.reads and not config.tools
    with pytest.raises(relay.RelayError, match="FLAGD_TOKEN"):
        relay.load_config(str(arquivo), {"NAGARE_TOKEN": "ngi_x"})

    config = relay.load_config(
        None,
        {
            "NAGARE_URL": "https://nagare.acme/api/v1",
            "NAGARE_TOKEN": "ngi_x",
            "RELAY_FLAGD": "prod=/etc/flags.json, hml=http://flagd:8080/flags.json",
        },
    )
    assert [(f.environment, f.location) for f in config.flagd] == [
        ("prod", "/etc/flags.json"),
        ("hml", "http://flagd:8080/flags.json"),
    ]
    with pytest.raises(relay.RelayError, match="RELAY_FLAGD"):
        relay.load_config(
            None, {"NAGARE_URL": "https://n/a", "NAGARE_TOKEN": "x", "RELAY_FLAGD": "/so/caminho"}
        )


def test_ler_flagd_primeira_leitura_guarda_e_depois_manda_a_mudanca(
    tmp_path: Path, nagare: _Nagare, ferramenta: _Ferramenta
) -> None:
    arquivo = tmp_path / "flags.json"

    def gravar(documento: dict[str, Any]) -> None:
        arquivo.write_text(json.dumps(documento), encoding="utf-8")

    gravar(
        _flagd(
            **{
                "ngk-12-checkout": _bool_flag(default="off"),
                "frete": _bool_flag(default="off", metadata={"cards": ["NGK-14"]}),
                "cupom": _bool_flag(),
                "velha": _bool_flag(state="DISABLED"),
            }
        )
    )
    ferramenta.rotas = {"/flags.json": _flagd(busca=_bool_flag(default="off"))}
    fontes = [
        relay.FlagdConfig(location=str(arquivo), environment="prod"),
        relay.FlagdConfig(
            location=f"{ferramenta.url}/flags.json", environment="hml", name="hml", token="ft"
        ),
    ]
    ponte = relay.Relay(_config(tmp_path, nagare.url, flagd=fontes))

    # primeira leitura: só guarda (sem despejar o que já estava ligado)
    assert ponte.poll_once() == 0
    assert ponte.state.flags("flagd:prod")["cupom"]["state"] == "released"
    assert ponte.state.flags("flagd:hml")["busca"]["state"] == "off"
    _path, _query, headers = ferramenta.chamadas[0]
    assert headers.get("Authorization") == "Bearer ft"

    regra = {"if": [{"ends_with": [{"var": "email"}, "@acme.com"]}, "on", "off"]}
    gravar(
        _flagd(
            **{
                "ngk-12-checkout": _bool_flag(),
                "frete": _bool_flag(
                    default="off",
                    targeting={"fractional": [["on", 25], ["off", 75]]},
                    metadata={"cards": ["NGK-14"], "title": "Frete grátis"},
                ),
                "cupom": _bool_flag(state="DISABLED"),
                "velha": _bool_flag(state="DISABLED"),
            }
        )
    )
    ferramenta.rotas["/flags.json"] = _flagd(busca=_bool_flag(default="off", targeting=regra))
    assert ponte.poll_once() == 4
    assert ponte.flush_once() is True
    eventos = {
        (e["subject"], e["data"]["subject"]["content"]["environment"]): e for e in nagare.eventos()
    }
    assert sorted(eventos) == [
        ("busca", "hml"),
        ("cupom", "prod"),
        ("frete", "prod"),
        ("ngk-12-checkout", "prod"),
    ]
    liberada = eventos[("ngk-12-checkout", "prod")]
    assert liberada["type"] == "dev.nagare.ext.feature.released.0.2.0"
    assert liberada["source"] == "nagare-relay/flagd/prod"
    assert liberada["nagarecardkeys"] == "NGK-12"
    content = liberada["data"]["subject"]["content"]
    assert (content["outcome"], content["percentage"], content["provider"]) == (
        "released",
        100.0,
        "flagd",
    )
    frete = eventos[("frete", "prod")]
    assert frete["data"]["subject"]["content"]["outcome"] == "partial"
    assert frete["data"]["subject"]["content"]["percentage"] == 25.0
    assert frete["data"]["subject"]["content"]["title"] == "Frete grátis"
    assert frete["nagarecardkeys"] == "NGK-14"
    cupom = eventos[("cupom", "prod")]
    assert cupom["type"] == "dev.nagare.ext.feature.rolledback.0.2.0"
    assert cupom["data"]["subject"]["content"]["outcome"] == "rolledback"
    busca = eventos[("busca", "hml")]["data"]["subject"]["content"]
    assert busca["outcome"] == "released" and busca["audience"] is True

    # nada mudou: nada a mandar; a flag removida depois de ligada volta
    assert ponte.poll_once() == 0
    documento = json.loads(arquivo.read_text(encoding="utf-8"))
    del documento["flags"]["ngk-12-checkout"]
    gravar(documento)
    assert ponte.poll_once() == 1
    assert ponte.flush_once() is True
    removida = nagare.eventos()[-1]
    assert removida["subject"] == "ngk-12-checkout"
    assert removida["type"] == "dev.nagare.ext.feature.rolledback.0.2.0"


def test_flagd_ilegivel_nao_derruba_a_leitura(tmp_path: Path, nagare: _Nagare) -> None:
    ruim = tmp_path / "ruim.json"
    ruim.write_text("{", encoding="utf-8")
    fontes = [
        relay.FlagdConfig(location=str(ruim), environment="prod"),
        relay.FlagdConfig(location=str(tmp_path / "nao-existe.json"), environment="hml"),
    ]
    ponte = relay.Relay(_config(tmp_path, nagare.url, flagd=fontes))
    assert ponte.poll_once() == 0
    assert ponte.state.flags("flagd:prod") is None


# ---------------------------------------------------------------------------
# linha de comando
# ---------------------------------------------------------------------------


def test_comandos_check_status_e_flush(
    tmp_path: Path, nagare: _Nagare, monkeypatch: pytest.MonkeyPatch, capsys
) -> None:
    monkeypatch.setenv("NAGARE_URL", nagare.url)
    monkeypatch.setenv("NAGARE_TOKEN", "ngi_relay")
    monkeypatch.setenv("RELAY_DATA", str(tmp_path / "d"))
    monkeypatch.setenv("RELAY_LOG", "WARNING")
    assert relay.main(["check"]) == 0
    out = capsys.readouterr().out
    assert nagare.url in out and "receber: desligado" in out and "ngi_relay" not in out

    relay.DiskQueue(tmp_path / "d").put([_ce("q1")])
    assert relay.main(["status"]) == 0
    assert json.loads(capsys.readouterr().out)["queue"] == 1
    assert relay.main(["flush"]) == 0
    assert [e["id"] for e in nagare.eventos()] == ["q1"]

    nagare.modo = "fora"
    relay.DiskQueue(tmp_path / "d").put([_ce("q2")])
    assert relay.main(["flush"]) == 1

    monkeypatch.setenv("NAGARE_URL", "http://nagare.acme/api/v1")
    assert relay.main(["check"]) == 2
    assert "https" in capsys.readouterr().err


# ---------------------------------------------------------------------------
# F4 (NGK-136): o JSON nativo de uma ferramenta, traduzido no Nagare
# ---------------------------------------------------------------------------


def test_hooks_da_ferramenta_embrulham_o_json_nativo(tmp_path: Path, nagare: _Nagare) -> None:
    config = _config(tmp_path, nagare.url, listen="127.0.0.1:0")
    ponte = relay.Relay(config)
    ponte.start_receiver()
    base = f"http://127.0.0.1:{ponte.server.server_address[1]}"
    alerta = {"action": "created", "alert": {"number": 3}, "repository": {"full_name": "a/b"}}
    try:
        dados = json.dumps(alerta).encode("utf-8")
        pedido = urllib.request.Request(
            f"{base}/hooks/dependabot",
            data=dados,
            headers={
                "Content-Type": "application/json",
                "X-GitHub-Event": "dependabot_alert",
                "X-GitHub-Delivery": "d-1",
                "X-Hub-Signature-256": "sha256=fica-no-relay",
            },
            method="POST",
        )
        with urllib.request.urlopen(pedido, timeout=5) as resposta:
            assert json.loads(resposta.read()) == {"queued": 1}
        assert _post(f"{base}/hooks/nao-existe", alerta)[0] == 400
        assert _post(f"{base}/hooks/trivy", "texto")[0] == 400
    finally:
        ponte.server.shutdown()
        ponte.server.server_close()
    ((_, evento),) = ponte.queue.peek(10)
    assert evento["type"] == "dev.nagare.ext.native"
    assert evento["nagarenative"] == "dependabot"
    assert evento["id"] == "native/dependabot/d-1"
    # Só os cabeçalhos que os tradutores leem; a assinatura fica no relay.
    assert evento["data"]["headers"] == {
        "X-GitHub-Event": "dependabot_alert",
        "X-GitHub-Delivery": "d-1",
    }
    assert evento["data"]["body"] == alerta


def test_evento_nativo_tem_id_fixo_pelo_conteudo() -> None:
    um = relay.native_event("trivy", {"Results": []}, {"X-Nagare-Scan-Id": "s"}, "r")
    dois = relay.native_event("trivy", {"Results": []}, {"X-Nagare-Scan-Id": "s"}, "r")
    assert um["id"] == dois["id"] and um["source"] == "r/trivy"
    with pytest.raises(ValueError):
        relay.native_event("outra", {}, {}, "r")
