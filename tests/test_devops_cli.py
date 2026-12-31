"""CLI ``devops/nagare.py`` (NGK-133, F1 DevOps): eventos do git, deploy, pipeline, envio
pronto e prontidão, num repositório git temporário e contra um servidor HTTP de mentira
que registra as chamadas (``http.server`` numa thread). NGK-134 (F2): ``pr-status``, com o
mesmo servidor fazendo as vezes da API do GitHub em ``/gh``."""

from __future__ import annotations

import importlib.util
import json
import os
import subprocess
import sys
import threading
from collections.abc import Iterator
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any
from urllib.parse import parse_qs, urlsplit

import pytest

_PATH = Path(__file__).resolve().parents[1] / "devops" / "nagare.py"
_SPEC = importlib.util.spec_from_file_location("nagare_devops_cli", _PATH)
assert _SPEC and _SPEC.loader
cli = importlib.util.module_from_spec(_SPEC)
_SPEC.loader.exec_module(cli)

_LIMPAR = (
    "NAGARE_URL",
    "NAGARE_TOKEN",
    "NAGARE_SOURCE",
    "NAGARE_CA_BUNDLE",
    "NAGARE_TIMEOUT",
    "NAGARE_LANG",
    "NAGARE_ACTOR",
    "NAGARE_RUN_ID",
    "GITHUB_ACTOR",
    "GITHUB_RUN_ID",
    "GITLAB_USER_LOGIN",
    "CI_PIPELINE_ID",
    "BUILD_REQUESTEDFOR",
    "BUILD_BUILDID",
    "BUILD_ID",
    "CLAUDECODE",
    "CI",
    # pr-status: o CI em que a suíte roda não pode vazar para os testes.
    "GITHUB_ACTIONS",
    "GITHUB_EVENT_PATH",
    "GITHUB_REF",
    "GITHUB_HEAD_REF",
    "GITHUB_SHA",
    "GITHUB_REPOSITORY",
    "GITHUB_TOKEN",
    "GH_TOKEN",
    "GITHUB_API_URL",
    "GITLAB_CI",
    "TF_BUILD",
    "BITBUCKET_BUILD_NUMBER",
)


# ---------------------------------------------------------------------------
# repositório git temporário
# ---------------------------------------------------------------------------


def _git(repo: Path, *args: str) -> str:
    done = subprocess.run(
        ["git", "-C", str(repo), "-c", "commit.gpgsign=false", *args],
        capture_output=True,
        check=True,
    )
    return done.stdout.decode("utf-8").strip()


def _commit(repo: Path, mensagem: str, arquivo: str = "a.txt") -> str:
    alvo = repo / arquivo
    with alvo.open("a", encoding="utf-8", newline="\n") as fh:
        fh.write(mensagem.splitlines()[0] + "\n")
    _git(repo, "add", arquivo)
    _git(repo, "commit", "-q", "-m", mensagem)
    return _git(repo, "rev-parse", "HEAD")


@pytest.fixture()
def repo(tmp_path: Path) -> Path:
    pasta = tmp_path / "app"
    pasta.mkdir()
    _git(pasta, "init", "-q", "-b", "main")
    _git(pasta, "config", "user.name", "Pessoa Teste")
    _git(pasta, "config", "user.email", "pessoa@example.com")
    _git(pasta, "remote", "add", "origin", "git@github.com:acme/app.git")
    return pasta


@pytest.fixture()
def tres(repo: Path) -> list[str]:
    """Três commits em main: com chave, de agente com chave, sem chave."""
    return [
        _commit(repo, "Primeiro passo (NGK-1)"),
        _commit(
            repo,
            "Tela nova NGK-2\n\nCorpo do commit.\n\nCo-Authored-By: Claude Opus <noreply@x.com>",
        ),
        _commit(repo, "Ajuste sem chave"),
    ]


# ---------------------------------------------------------------------------
# servidor de mentira
# ---------------------------------------------------------------------------


class _Api:
    def __init__(self) -> None:
        self.calls: list[dict[str, Any]] = []
        self.last_deployment: dict[str, Any] = {"deployment": None}
        self.readiness: dict[str, Any] = {"ready": True, "cards": [], "reasons": []}
        self.erro: tuple[int, dict[str, Any]] | None = None
        self.url = ""
        self.pr_status: dict[str, Any] = {"cards": [], "note": ""}
        self.comentarios: list[dict[str, Any]] = []
        self.deployments: dict[str, Any] = {"items": [], "total": 0, "has_more": False}
        self.notes: dict[str, dict[str, Any]] = {}

    def eventos(self) -> list[dict[str, Any]]:
        saida: list[dict[str, Any]] = []
        for call in self.calls:
            if call["method"] == "POST":
                body = call["body"]
                saida.extend(body if isinstance(body, list) else [body])
        return saida


def _handler(api: _Api) -> type[BaseHTTPRequestHandler]:
    class Handler(BaseHTTPRequestHandler):
        def log_message(self, format: str, *args: Any) -> None:
            pass

        def _answer(self, status: int, payload: Any) -> None:
            raw = json.dumps(payload).encode("utf-8")
            self.send_response(status)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(raw)))
            self.end_headers()
            self.wfile.write(raw)

        def _record(self, body: Any) -> str:
            parts = urlsplit(self.path)
            api.calls.append(
                {
                    "method": self.command,
                    "path": parts.path,
                    "query": {k: v[0] for k, v in parse_qs(parts.query).items()},
                    "content_type": self.headers.get("Content-Type"),
                    "authorization": self.headers.get("Authorization"),
                    "language": self.headers.get("Accept-Language"),
                    "body": body,
                }
            )
            return parts.path

        def do_GET(self) -> None:
            path = self._record(None)
            if api.erro:
                self._answer(*api.erro)
            elif path == "/api/v1/events/last-deployment":
                self._answer(200, api.last_deployment)
            elif path == "/api/v1/readiness":
                self._answer(200, api.readiness)
            elif path == "/api/v1/pr-status":
                self._answer(200, api.pr_status)
            elif path == "/api/v1/deployments":
                self._answer(200, api.deployments)
            elif path.startswith("/api/v1/deployments/") and path.endswith("/release-notes"):
                deployment = path.split("/")[-2]
                if deployment in api.notes:
                    self._answer(200, api.notes[deployment])
                else:
                    self._answer(404, {"error": {"code": "not_found", "message": deployment}})
            elif path.startswith("/gh/") and path.endswith("/comments"):
                self._answer(200, api.comentarios)
            else:
                self._answer(404, {"error": {"code": "not_found", "message": path}})

        def do_POST(self) -> None:
            length = int(self.headers.get("Content-Length") or 0)
            body = json.loads(self.rfile.read(length).decode("utf-8"))
            path = self._record(body)
            if api.erro:
                self._answer(*api.erro)
                return
            if path.startswith("/gh/"):
                if path.endswith("/comments"):
                    api.comentarios.append({"id": 100 + len(api.comentarios), **body})
                self._answer(201, {"id": 1})
                return
            events = body if isinstance(body, list) else [body]
            results = []
            for event in events:
                keys = [k for k in (event.get("nagarecardkeys") or "").split(",") if k]
                results.append(
                    {
                        "id": event["id"],
                        "result": "accepted" if keys else "unlinked",
                        "reason": None,
                        "cards": keys,
                        "moved": [{"card": k, "to": "Na homologação"} for k in keys],
                        "proposed": [],
                    }
                )
            self._answer(202, {"results": results})

        def do_PATCH(self) -> None:
            length = int(self.headers.get("Content-Length") or 0)
            body = json.loads(self.rfile.read(length).decode("utf-8"))
            path = self._record(body)
            comment_id = int(path.rsplit("/", 1)[-1])
            for comentario in api.comentarios:
                if comentario["id"] == comment_id:
                    comentario.update(body)
            self._answer(200, {"id": comment_id})

    return Handler


@pytest.fixture()
def api() -> Iterator[_Api]:
    estado = _Api()
    server = ThreadingHTTPServer(("127.0.0.1", 0), _handler(estado))
    server.daemon_threads = True
    thread = threading.Thread(target=server.serve_forever, kwargs={"poll_interval": 0.05})
    thread.start()
    estado.url = f"http://127.0.0.1:{server.server_address[1]}/api/v1"
    try:
        yield estado
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=5)


# ---------------------------------------------------------------------------
# como rodar a CLI
# ---------------------------------------------------------------------------


@pytest.fixture(autouse=True)
def _ambiente_limpo(monkeypatch: pytest.MonkeyPatch) -> None:
    for nome in _LIMPAR:
        monkeypatch.delenv(nome, raising=False)


@pytest.fixture()
def conectado(api: _Api, monkeypatch: pytest.MonkeyPatch) -> _Api:
    monkeypatch.setenv("NAGARE_URL", api.url)
    monkeypatch.setenv("NAGARE_TOKEN", "ngi_teste")
    return api


def _rodar(capsys: pytest.CaptureFixture[str], *argv: str) -> tuple[int, str, str]:
    code = cli.main(list(argv))
    captured = capsys.readouterr()
    return code, captured.out, captured.err


def _dry(capsys: pytest.CaptureFixture[str], *argv: str) -> Any:
    code, out, _ = _rodar(capsys, *argv, "--dry-run")
    assert code == 0
    return json.loads(out)


# ---------------------------------------------------------------------------
# event git
# ---------------------------------------------------------------------------


def test_https_url_converte_ssh_e_tira_credencial() -> None:
    assert cli.https_url("git@github.com:acme/app.git") == "https://github.com/acme/app"
    assert cli.https_url("ssh://git@github.com/acme/app.git") == "https://github.com/acme/app"
    assert cli.https_url("https://u:tok@github.com/acme/app.git") == "https://github.com/acme/app"
    assert cli.https_url("https://gitlab.local:8443/g/app") == "https://gitlab.local:8443/g/app"
    assert cli.https_url("/caminho/local") is None


def test_git_primeira_vez_manda_so_a_ponta_e_dry_run_nao_grava(capsys, repo, tres) -> None:
    eventos = _dry(capsys, "event", "git", "--repo", str(repo))
    assert len(eventos) == 1
    evento = eventos[0]
    assert evento["specversion"] == "1.0"
    assert evento["type"] == "dev.cdevents.change.merged.0.2.0"
    assert evento["id"] == f"acme/app/{tres[2]}"
    assert evento["source"] == "nagare-cli/acme/app"
    assert evento["datacontenttype"] == "application/json"
    assert evento["time"].endswith("Z")
    assert evento["data"]["subject"]["id"] == tres[2]
    assert evento["data"]["context"]["type"] == evento["type"]
    assert not (repo / ".git" / "nagare-cli.json").exists()


def test_git_since_monta_os_eventos_dos_commits(capsys, repo, tres) -> None:
    eventos = _dry(capsys, "event", "git", "--repo", str(repo), "--since", tres[0])
    assert [e["data"]["subject"]["id"] for e in eventos] == tres[1:]
    agente = eventos[0]
    content = agente["data"]["subject"]["content"]
    assert content["title"] == "Tela nova NGK-2"
    assert content["description"].startswith("Corpo do commit.")
    assert content["branch"] == content["target_branch"] == "main"
    assert content["commit"] == tres[1]
    assert content["repository"] == {"id": "acme/app", "url": "https://github.com/acme/app"}
    assert content["commits"][0]["id"] == tres[1]
    assert "NGK-2" in content["commits"][0]["message"]
    assert content["url"] == f"https://github.com/acme/app/commit/{tres[1]}"
    assert agente["nagareactorkind"] == "agent"
    assert agente["nagareactor"] == "pessoa@example.com"
    assert eventos[1]["nagareactorkind"] == "human"


def test_git_manda_em_lote_guarda_o_ultimo_e_reenvio_e_idempotente(
    capsys, repo, tres, conectado
) -> None:
    code, out, _ = _rodar(capsys, "event", "git", "--repo", str(repo), "--since", tres[0])
    assert code == 0
    assert "2 eventos enviados" in out
    (call,) = conectado.calls
    assert call["method"] == "POST" and call["path"] == "/api/v1/events"
    assert call["content_type"] == "application/cloudevents-batch+json"
    assert call["authorization"] == "Bearer ngi_teste"
    primeiro_envio = [e["id"] for e in call["body"]]

    estado = json.loads((repo / ".git" / "nagare-cli.json").read_text(encoding="utf-8"))
    assert estado["git"]["main"]["last_sha"] == tres[2]

    code, out, _ = _rodar(capsys, "event", "git", "--repo", str(repo))
    assert code == 0 and "nada novo" in out
    assert len(conectado.calls) == 1

    novo = _commit(repo, "Mais um NGK-3")
    _rodar(capsys, "event", "git", "--repo", str(repo))
    assert [e["data"]["subject"]["id"] for e in conectado.calls[-1]["body"]] == [novo]

    # Reenviar o mesmo intervalo repete os mesmos ids (o servidor deduplica).
    _rodar(capsys, "event", "git", "--repo", str(repo), "--since", tres[0])
    assert [e["id"] for e in conectado.calls[-1]["body"]][:2] == primeiro_envio


def test_git_divide_o_lote(capsys, repo, tres, conectado, monkeypatch) -> None:
    monkeypatch.setattr(cli, "BATCH_MAX", 2)
    raiz = _git(repo, "rev-list", "--max-parents=0", "HEAD")
    _commit(repo, "Quarto")
    _rodar(capsys, "event", "git", "--repo", str(repo), "--since", raiz)
    assert [len(c["body"]) for c in conectado.calls] == [2, 1]


def test_git_merge_leva_os_commits_da_branch(capsys, repo, tres) -> None:
    _git(repo, "checkout", "-q", "-b", "NGK-5-tela")
    ramo = _commit(repo, "Parte da tela NGK-5", "b.txt")
    _git(repo, "checkout", "-q", "main")
    _git(repo, "merge", "-q", "--no-ff", "-m", "Merge da tela", "NGK-5-tela")
    eventos = _dry(capsys, "event", "git", "--repo", str(repo), "--since", tres[2])
    assert len(eventos) == 1  # só o merge: a branch entra pelos commits dele
    ids = [c["id"] for c in eventos[0]["data"]["subject"]["content"]["commits"]]
    assert ramo in ids


# ---------------------------------------------------------------------------
# event deploy
# ---------------------------------------------------------------------------


def test_deploy_cards_auto_pelo_ultimo_deploy(capsys, repo, tres, conectado) -> None:
    conectado.last_deployment = {"deployment": {"id": "d1", "commit": tres[0]}}
    code, out, _ = _rodar(
        capsys,
        "event",
        "deploy",
        "--env",
        "hml",
        "--version",
        "1.4.2",
        "--cards",
        "auto",
        "--repo",
        str(repo),
        "--url",
        "https://ci/1",
    )
    assert code == 0
    pergunta, envio = conectado.calls
    assert pergunta["path"] == "/api/v1/events/last-deployment"
    assert pergunta["query"] == {"environment": "hml"}
    assert envio["content_type"] == "application/cloudevents+json"
    evento = envio["body"]
    assert evento["type"] == "dev.cdevents.service.deployed.0.2.0"
    assert evento["nagarecardkeys"] == "NGK-2"
    content = evento["data"]["subject"]["content"]
    assert content["environment"] == {"id": "hml"}
    assert content["artifactId"] == "1.4.2"
    assert content["outcome"] == "success"
    assert content["url"] == "https://ci/1"
    assert content["commit"] == tres[2]
    assert [c["id"] for c in content["commits"]] == tres[1:]
    assert evento["data"]["subject"]["id"] == "app"
    assert "cartões: NGK-2" in out
    assert "moveu NGK-2 para Na homologação" in out


def test_deploy_cards_auto_sem_deploy_anterior_usa_o_commit_atual(
    capsys, repo, tres, conectado
) -> None:
    _commit(repo, "Fecha NGK-9")
    code, _, err = _rodar(
        capsys, "event", "deploy", "--env", "hml", "--cards", "auto", "--repo", str(repo)
    )
    assert code == 0
    assert "nenhum deploy anterior" in err
    assert conectado.calls[-1]["body"]["nagarecardkeys"] == "NGK-9"


def test_deploy_service_vai_na_pergunta(capsys, repo, tres, conectado) -> None:
    _rodar(
        capsys,
        "event",
        "deploy",
        "--env",
        "prod",
        "--service",
        "api",
        "--cards",
        "auto",
        "--repo",
        str(repo),
    )
    assert conectado.calls[0]["query"] == {"environment": "prod", "service": "api"}
    assert conectado.calls[1]["body"]["data"]["subject"]["id"] == "api"


def test_deploy_cartoes_explicitos_e_volta(capsys, repo, tres) -> None:
    evento = _dry(
        capsys,
        "event",
        "deploy",
        "--env",
        "hml",
        "--result",
        "rolledback",
        "--cards",
        "ngk-1, NGK-7",
        "--repo",
        str(repo),
        "--actor",
        "esteira",
        "--actor-kind",
        "bot",
    )
    assert evento["type"] == "dev.cdevents.service.rolledback.0.2.0"
    assert evento["nagarecardkeys"] == "NGK-1,NGK-7"
    assert evento["nagareactor"] == "esteira" and evento["nagareactorkind"] == "bot"
    assert "outcome" not in evento["data"]["subject"]["content"]
    assert evento["data"]["subject"]["content"]["commits"][0]["id"] == tres[2]


def test_deploy_falha_e_agente_no_claude_code(capsys, repo, tres, monkeypatch) -> None:
    monkeypatch.setenv("CLAUDECODE", "1")
    evento = _dry(
        capsys, "event", "deploy", "--env", "hml", "--result", "failure", "--repo", str(repo)
    )
    assert evento["data"]["subject"]["content"]["outcome"] == "failure"
    assert evento["nagareactorkind"] == "agent"


def test_deploy_chave_invalida_sai_com_2(capsys, repo) -> None:
    code, _, err = _rodar(capsys, "event", "deploy", "--env", "hml", "--cards", "x1", "--dry-run")
    assert code == 2 and "chave de cartão inválida" in err


# ---------------------------------------------------------------------------
# event pipeline e event send
# ---------------------------------------------------------------------------


def test_pipeline_started_e_finished(capsys, repo, tres) -> None:
    inicio = _dry(
        capsys,
        "event",
        "pipeline",
        "--name",
        "ci",
        "--status",
        "started",
        "--repo",
        str(repo),
        "--run-id",
        "42",
    )
    assert inicio["type"] == "dev.cdevents.pipelinerun.started.0.2.0"
    content = inicio["data"]["subject"]["content"]
    assert content["pipelineName"] == "ci" and "outcome" not in content
    assert content["branch"] == "main"
    assert inicio["data"]["subject"]["id"] == "42"

    fim = _dry(
        capsys,
        "event",
        "pipeline",
        "--name",
        "ci",
        "--status",
        "finished",
        "--outcome",
        "failure",
        "--url",
        "https://ci/42",
        "--branch",
        "NGK-5-tela",
        "--repo",
        str(repo),
        "--run-id",
        "42",
    )
    assert fim["type"] == "dev.cdevents.pipelinerun.finished.0.2.0"
    content = fim["data"]["subject"]["content"]
    assert content == {
        "pipelineName": "ci",
        "outcome": "failure",
        "url": "https://ci/42",
        "branch": "NGK-5-tela",
        "repository": {"id": "acme/app", "url": "https://github.com/acme/app"},
    }


def test_send_um_e_lote(capsys, tmp_path, conectado) -> None:
    um = {"type": "dev.nagare.ext.teste", "source": "x", "id": "e1", "data": {}}
    arquivo = tmp_path / "um.json"
    arquivo.write_text(json.dumps(um), encoding="utf-8")
    code, out, _ = _rodar(capsys, "event", "send", "--file", str(arquivo))
    assert code == 0 and "1 evento enviado" in out
    assert conectado.calls[-1]["content_type"] == "application/cloudevents+json"
    assert conectado.calls[-1]["body"]["specversion"] == "1.0"

    lote = tmp_path / "lote.json"
    lote.write_text(json.dumps([um, {**um, "id": "e2"}]), encoding="utf-8")
    code, out, _ = _rodar(capsys, "event", "send", "--file", str(lote), "--json")
    assert code == 0
    assert conectado.calls[-1]["content_type"] == "application/cloudevents-batch+json"
    assert [r["id"] for r in json.loads(out)["results"]] == ["e1", "e2"]


# ---------------------------------------------------------------------------
# F3 (NGK-135): hora do autor nos commits, --time, event feature e notes
# ---------------------------------------------------------------------------


def _commit_em(repo: Path, mensagem: str, quando: str) -> str:
    with (repo / "a.txt").open("a", encoding="utf-8", newline="\n") as fh:
        fh.write(mensagem + "\n")
    _git(repo, "add", "a.txt")
    _git(repo, "commit", "-q", "--date", quando, "-m", mensagem)
    return _git(repo, "rev-parse", "HEAD")


def test_utc_le_z_fuso_e_sem_fuso() -> None:
    assert cli.utc("2026-11-30T14:05:00Z") == "2026-11-30T14:05:00Z"
    assert cli.utc("2026-11-30T14:05:00-03:00") == "2026-11-30T17:05:00Z"
    assert cli.utc("2026-11-30T14:05:00") == "2026-11-30T14:05:00Z"
    assert cli.utc().endswith("Z")


def test_commits_levam_a_hora_em_que_o_autor_escreveu(capsys, repo, tres) -> None:
    escrito = _commit_em(repo, "Pix pronto NGK-8", "2026-11-30T14:05:00-03:00")
    [evento] = _dry(capsys, "event", "git", "--repo", str(repo), "--since", tres[2])
    [commit] = evento["data"]["subject"]["content"]["commits"]
    assert commit["id"] == escrito
    assert commit["timestamp"] == "2026-11-30T17:05:00Z"
    # o evento é o merge (a hora do commit em main), não a hora do autor
    assert evento["time"] != commit["timestamp"]

    deploy = _dry(
        capsys, "event", "deploy", "--env", "hml", "--cards", "auto", "--since", tres[2],
        "--repo", str(repo),
    )  # fmt: skip
    commits = deploy["data"]["subject"]["content"]["commits"]
    assert [(c["id"], c["timestamp"]) for c in commits] == [(escrito, "2026-11-30T17:05:00Z")]


def test_deploy_com_time_tem_id_fixo_e_event_id(capsys, repo, tres) -> None:
    argv = ("event", "deploy", "--env", "prod", "--version", "1.3.0", "--repo", str(repo))
    evento = _dry(capsys, *argv, "--time", "2026-11-20T18:30:00-03:00")
    assert evento["time"] == "2026-11-20T21:30:00Z"
    assert evento["data"]["context"]["timestamp"] == "2026-11-20T21:30:00Z"
    assert evento["id"] == "nagare-cli/acme/app/app/prod/1.3.0/2026-11-20T21:30:00Z"
    # recarregar o mesmo histórico repete o id (o Nagare descarta o repetido)
    assert _dry(capsys, *argv, "--time", "2026-11-20T21:30:00Z")["id"] == evento["id"]
    assert _dry(capsys, *argv, "--event-id", "carga/prod/42")["id"] == "carga/prod/42"
    sem_data = _dry(capsys, *argv)
    assert sem_data["id"] != evento["id"] and sem_data["time"] != evento["time"]

    code, _, err = _rodar(capsys, *argv, "--time", "ontem", "--dry-run")
    assert code == 2 and "--time deve ser ISO 8601" in err


def test_git_da_branch_remota_vai_com_o_nome_dela(capsys, repo, tres) -> None:
    """--branch origin/main (num worktree) manda branch main, que é o que as regras olham."""
    _git(repo, "update-ref", "refs/remotes/origin/main", tres[2])
    eventos = _dry(capsys, "event", "git", "--repo", str(repo), "--branch", "origin/main",
                   "--since", tres[1])  # fmt: skip
    [evento] = eventos if isinstance(eventos, list) else [eventos]
    content = evento["data"]["subject"]["content"]
    assert content["branch"] == content["target_branch"] == "main"
    assert cli.branch_name(repo, "main") == "main"
    assert cli.branch_name(repo, "NGK-5/tela") == "NGK-5/tela"


def test_deploy_do_historico_leva_o_commit_implantado(capsys, repo, tres) -> None:
    """--commit: o deploy antigo leva o commit dele, não o HEAD de hoje (nem as chaves do HEAD)."""
    argv = ("event", "deploy", "--env", "prod", "--version", "1.0.0", "--repo", str(repo))
    evento = _dry(capsys, *argv, "--commit", tres[0][:7], "--time", "2026-11-20T21:30:00Z")
    content = evento["data"]["subject"]["content"]
    assert content["commit"] == tres[0]
    assert [c["id"] for c in content["commits"]] == [tres[0]]
    assert evento.get("nagarecardkeys") is None

    auto = _dry(capsys, *argv, "--commit", tres[1], "--cards", "auto", "--since", tres[0])
    assert auto["nagarecardkeys"] == "NGK-2"
    assert auto["data"]["subject"]["content"]["commit"] == tres[1]

    code, _, err = _rodar(capsys, *argv, "--commit", "0" * 40, "--dry-run")
    assert code == 2 and "não está no repositório" in err


def test_feature_released_parcial_publico_e_volta(capsys, repo) -> None:
    base = ("event", "feature", "--env", "prod", "--actor", "esteira", "--actor-kind", "bot")
    liberada = _dry(capsys, *base, "--flag", "ngk-12-checkout", "--state", "released")
    assert liberada["type"] == "dev.nagare.ext.feature.released.0.2.0"
    assert liberada["source"] == "nagare-cli/openfeature"
    assert liberada["subject"] == "ngk-12-checkout"
    assert liberada["nagarecardkeys"] == "NGK-12"
    assert liberada["nagareactor"] == "esteira" and liberada["nagareactorkind"] == "bot"
    assert liberada["data"]["subject"]["type"] == "feature"
    assert liberada["data"]["subject"]["content"] == {
        "flag": "ngk-12-checkout",
        "environment": "prod",
        "outcome": "released",
        "percentage": 100.0,
        "provider": "openfeature",
        "card_keys": ["NGK-12"],
    }

    parcial = _dry(
        capsys, *base, "--flag", "frete", "--state", "partial", "--percentage", "10",
        "--title", "Frete grátis NGK-14", "--provider", "flagd",
    )  # fmt: skip
    content = parcial["data"]["subject"]["content"]
    assert content["outcome"] == "partial" and content["percentage"] == 10.0
    assert parcial["nagarecardkeys"] == "NGK-14" and parcial["source"] == "nagare-cli/flagd"

    publico = _dry(
        capsys, *base, "--flag", "cupom", "--state", "released", "--audience", "--cards",
        "ngk-1, NGK-2",
    )  # fmt: skip
    content = publico["data"]["subject"]["content"]
    assert content["audience"] is True and "percentage" not in content
    assert publico["nagarecardkeys"] == "NGK-1,NGK-2"

    volta = _dry(
        capsys, *base, "--flag", "ngk-12-checkout", "--state", "rolledback",
        "--time", "2026-12-01T09:00:00Z",
    )  # fmt: skip
    assert volta["type"] == "dev.nagare.ext.feature.rolledback.0.2.0"
    assert volta["time"] == "2026-12-01T09:00:00Z"
    assert (
        volta["id"] == "nagare-cli/openfeature/ngk-12-checkout/prod/rolledback/2026-12-01T09:00:00Z"
    )
    assert volta["data"]["subject"]["content"]["percentage"] == 0.0

    code, _, err = _rodar(capsys, *base, "--flag", "x", "--state", "partial", "--percentage", "120")
    assert code == 2 and "0 a 100" in err
    code, _, err = _rodar(capsys, *base, "--flag", "x", "--state", "released", "--cards", "x1")
    assert code == 2 and "chave de cartão inválida" in err


def test_feature_manda_e_mostra_o_resultado(capsys, conectado) -> None:
    code, out, _ = _rodar(
        capsys, "event", "feature", "--flag", "ngk-12-checkout", "--env", "prod", "--state",
        "partial", "--percentage", "25",
    )  # fmt: skip
    assert code == 0
    envio = conectado.calls[-1]
    assert envio["path"] == "/api/v1/events"
    assert envio["content_type"] == "application/cloudevents+json"
    assert envio["body"]["data"]["subject"]["content"]["percentage"] == 25.0
    assert "cartões: NGK-12" in out
    assert "flag ngk-12-checkout em prod liberação parcial (25%) · aceito · NGK-12" in out


_NOTAS = {
    "deployment": {"id": "d9", "environment": "prod", "version": "1.4.2"},
    "markdown": "# prod 1.4.2\n\n- NGK-1 Tela nova\n",
    "groups": [{"title": "Novidades", "cards": [{"key": "NGK-1"}]}],
}


def test_notes_pelo_deploy_e_pelo_ambiente(capsys, conectado, tmp_path) -> None:
    conectado.notes = {"d9": _NOTAS}
    code, out, _ = _rodar(capsys, "notes", "--deployment", "d9")
    assert code == 0 and out == "# prod 1.4.2\n\n- NGK-1 Tela nova\n"
    assert conectado.calls[-1]["path"] == "/api/v1/deployments/d9/release-notes"
    assert conectado.calls[-1]["authorization"] == "Bearer ngi_teste"

    conectado.deployments = {"items": [{"id": "d9"}], "total": 3, "has_more": True}
    arquivo = tmp_path / "NOTAS.md"
    code, out, _ = _rodar(capsys, "notes", "--env", "prod", "--out", str(arquivo))
    assert code == 0 and "gravadas em" in out
    pergunta, notas = conectado.calls[-2:]
    assert pergunta["path"] == "/api/v1/deployments"
    assert pergunta["query"] == {"environment": "prod", "result": "success", "limit": "1"}
    assert notas["path"] == "/api/v1/deployments/d9/release-notes"
    assert arquivo.read_text(encoding="utf-8") == _NOTAS["markdown"]

    code, out, _ = _rodar(capsys, "notes", "--env", "prod", "--format", "json")
    assert code == 0 and json.loads(out)["groups"][0]["title"] == "Novidades"


def test_notes_sem_deploy_e_uso_errado_saem_com_2(capsys, conectado) -> None:
    code, _, err = _rodar(capsys, "notes", "--env", "prod")
    assert code == 2 and "nenhum deploy bom em prod" in err
    code, _, err = _rodar(capsys, "notes")
    assert code == 2 and "--deployment" in err
    code, _, err = _rodar(capsys, "notes", "--deployment", "zz")
    assert code == 2 and "HTTP 404" in err


# ---------------------------------------------------------------------------
# readiness e erros
# ---------------------------------------------------------------------------


def test_readiness_pronto_sai_com_0(capsys, conectado) -> None:
    conectado.readiness = {
        "ready": True,
        "cards": [{"key": "NGK-1", "column": "Concluído", "accepted": True}],
        "reasons": [],
    }
    code, out, _ = _rodar(capsys, "readiness", "NGK-1", "ngk-2")
    assert code == 0
    assert conectado.calls[0]["query"] == {"cards": "NGK-1,NGK-2"}
    assert "Pronto para publicar: sim" in out


def test_pede_as_mensagens_em_portugues_e_nagare_lang_troca(capsys, conectado, monkeypatch) -> None:
    _rodar(capsys, "readiness", "NGK-1")
    assert conectado.calls[-1]["language"] == "pt-BR"
    monkeypatch.setenv("NAGARE_LANG", "en")
    _rodar(capsys, "readiness", "NGK-1")
    assert conectado.calls[-1]["language"] == "en"


def test_readiness_nao_pronto_sai_com_1(capsys, conectado) -> None:
    conectado.readiness = {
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
    code, out, _ = _rodar(capsys, "readiness", "NGK-1")
    assert code == 1
    assert "Pronto para publicar: não" in out
    assert "SLE 9,1 de 7 dias (estourado)" in out
    assert "NGK-1 ainda não foi aceito" in out

    code, out, _ = _rodar(capsys, "readiness", "NGK-1", "--json")
    assert code == 1 and json.loads(out)["ready"] is False


# ---------------------------------------------------------------------------
# pr-status (NGK-134, DVO-05): sempre neutro
# ---------------------------------------------------------------------------

_PR_STATUS = {
    "cards": [
        {
            "key": "NGK-7",
            "found": True,
            "title": "Tela de login",
            "url": "https://nagare/kanban/card/NGK-7",
            "column": "Em construção",
            "service_class": "standard",
            "age_days": 5.2,
            "sle_days": 7,
            "sle_pct": 74.3,
            "sle_level": "watch",
            "blocked": True,
            "blocker": {"reason": "Pipeline ci@main vermelho", "automatic": True},
            "waits": [{"kind": "pipeline"}],
        },
        {"key": "NGK-99", "found": False},
    ],
    "note": "Só informa: o Nagare nunca reprova um PR.",
}


@pytest.fixture()
def no_github(conectado: _Api, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> _Api:
    evento = tmp_path / "evento.json"
    evento.write_text(
        json.dumps(
            {
                "pull_request": {
                    "number": 7,
                    "title": "NGK-7 tela de login",
                    "head": {"ref": "feature/ngk-7", "sha": "abc123"},
                }
            }
        ),
        encoding="utf-8",
    )
    monkeypatch.setenv("GITHUB_ACTIONS", "true")
    monkeypatch.setenv("GITHUB_EVENT_PATH", str(evento))
    monkeypatch.setenv("GITHUB_REPOSITORY", "dono/repo")
    monkeypatch.setenv("GITHUB_TOKEN", "ghs_teste")
    monkeypatch.setenv("GITHUB_API_URL", conectado.url.replace("/api/v1", "/gh"))
    conectado.pr_status = _PR_STATUS
    return conectado


def test_pr_status_comenta_uma_vez_e_depois_atualiza(capsys, no_github, repo) -> None:
    code, out, _ = _rodar(capsys, "pr-status", "--repo", str(repo))
    assert code == 0
    assert "comentário criado (NGK-7)" in out
    pedido = next(c for c in no_github.calls if c["path"] == "/api/v1/pr-status")
    assert pedido["query"] == {"cards": "NGK-7"}
    assert len(no_github.comentarios) == 1
    corpo = no_github.comentarios[0]["body"]
    assert corpo.startswith(cli.PR_MARKER)
    assert "[NGK-7](https://nagare/kanban/card/NGK-7)" in corpo
    assert "74% de 7 d (atenção)" in corpo
    assert "Padrão" in corpo and "5,2 d" in corpo
    assert "bloqueado: Pipeline ci@main vermelho (automático)" in corpo
    assert "| NGK-99 | não encontrado |" in corpo
    assert "nunca reprova" in corpo
    gh = [c for c in no_github.calls if c["path"].startswith("/gh/")]
    assert gh[0]["authorization"] == "Bearer ghs_teste"

    code, out, _ = _rodar(capsys, "pr-status", "--repo", str(repo))
    assert code == 0 and "comentário atualizado" in out
    assert len(no_github.comentarios) == 1
    assert no_github.calls[-1]["method"] == "PATCH"


def test_pr_status_check_e_neutro(capsys, no_github, repo) -> None:
    code, out, _ = _rodar(capsys, "pr-status", "--modo", "check", "--cards", "ngk-7")
    assert code == 0 and "check neutro" in out
    check = no_github.calls[-1]
    assert check["path"] == "/gh/repos/dono/repo/check-runs"
    assert check["body"]["conclusion"] == "neutral"
    assert check["body"]["head_sha"] == "abc123"
    assert check["body"]["output"]["title"] == "NGK-7 Em construção · SLE 74% · bloqueado"


def test_pr_status_nunca_reprova(capsys, no_github, repo, monkeypatch) -> None:
    # o Nagare fora do ar: avisa e sai com 0
    no_github.erro = (503, {"error": {"code": "down", "message": "fora"}})
    code, _out, err = _rodar(capsys, "pr-status", "--repo", str(repo))
    assert code == 0 and "o PR segue sem o status" in err
    # sem token do GitHub: avisa e sai com 0
    no_github.erro = None
    monkeypatch.delenv("GITHUB_TOKEN")
    code, _, err = _rodar(capsys, "pr-status", "--repo", str(repo))
    assert code == 0 and "não consegui escrever no PR" in err
    # sem chave nenhuma: nada a fazer
    monkeypatch.delenv("GITHUB_EVENT_PATH")
    monkeypatch.delenv("GITHUB_ACTIONS")
    code, _, err = _rodar(capsys, "pr-status", "--repo", str(repo))
    assert code == 0 and "nenhuma chave" in err


def test_pr_status_fora_do_ci_imprime(capsys, conectado) -> None:
    conectado.pr_status = _PR_STATUS
    code, out, err = _rodar(capsys, "pr-status", "--cards", "NGK-7,NGK-99")
    assert code == 0
    assert "não reconheci o CI" in err
    assert out.startswith(cli.PR_MARKER)
    code, out, _ = _rodar(capsys, "pr-status", "--cards", "NGK-7", "--json")
    assert json.loads(out)["cards"][0]["sle_pct"] == 74.3


def test_erro_http_mostra_a_mensagem_da_api_e_sai_com_2(capsys, conectado) -> None:
    conectado.erro = (403, {"error": {"code": "feature_disabled", "message": "Desligada"}})
    code, _, err = _rodar(capsys, "readiness", "NGK-1")
    assert code == 2
    assert "HTTP 403" in err and "[feature_disabled] Desligada" in err


def test_sem_configuracao_sai_com_2(capsys, repo, tres) -> None:
    code, _, err = _rodar(capsys, "event", "git", "--repo", str(repo))
    assert code == 2 and "NAGARE_URL" in err


def test_roda_como_script(repo, tres) -> None:
    env = {k: v for k, v in os.environ.items() if k not in _LIMPAR}
    done = subprocess.run(
        [sys.executable, str(_PATH), "event", "git", "--repo", str(repo), "--dry-run"],
        capture_output=True,
        env=env,
        check=False,
    )
    assert done.returncode == 0, done.stderr.decode("utf-8", "replace")
    assert json.loads(done.stdout.decode("utf-8"))[0]["id"] == f"acme/app/{tres[2]}"


# ---------------------------------------------------------------------------
# F4 (NGK-136): incidente, achado de seguranca e o JSON nativo de uma ferramenta
# ---------------------------------------------------------------------------


def test_incident_aberto_e_resolvido(capsys, conectado) -> None:
    code, out, _ = _rodar(
        capsys, "event", "incident", "--id", "INC-7", "--state", "detected", "--env", "prod",
        "--service", "api", "--severity", "P1", "--title", "API fora", "--cards", "ngk-3",
        "--time", "2026-12-10T10:00:00-03:00",
    )  # fmt: skip
    assert code == 0, out
    corpo = conectado.calls[-1]["body"]
    assert corpo["type"] == "dev.cdevents.incident.detected.0.2.0"
    assert corpo["subject"] == "INC-7"
    assert corpo["nagarecardkeys"] == "NGK-3"
    assert corpo["time"] == "2026-12-10T13:00:00Z"
    conteudo = corpo["data"]["subject"]["content"]
    assert conteudo["environment"] == {"id": "prod"}
    assert conteudo["service"] == {"id": "api"}
    assert conteudo["severity"] == "P1"
    assert "incidente INC-7 aberto" in out
    code, out, _ = _rodar(capsys, "event", "incident", "--id", "INC-7", "--state", "resolved")
    assert code == 0
    assert conectado.calls[-1]["body"]["type"] == "dev.cdevents.incident.resolved.0.2.0"


def test_vulnerability_e_sem_id_nem_regra(capsys, conectado) -> None:
    code, out, _ = _rodar(
        capsys, "event", "vulnerability", "--state", "found", "--id", "CVE-2026-1",
        "--package", "lodash", "--repo-name", "acme/app", "--severity", "high",
        "--scanner", "grype",
    )  # fmt: skip
    assert code == 0, out
    corpo = conectado.calls[-1]["body"]
    assert corpo["type"] == "dev.nagare.ext.vulnerability.found.0.2.0"
    conteudo = corpo["data"]["subject"]["content"]
    assert conteudo["repository"] == {"id": "acme/app"}
    assert (conteudo["identifier"], conteudo["package"], conteudo["scanner"]) == (
        "CVE-2026-1",
        "lodash",
        "grype",
    )
    code, _, err = _rodar(capsys, "event", "vulnerability", "--state", "found")
    assert code == 2 and "--rule" in err


def test_native_embrulha_o_relatorio(capsys, conectado, tmp_path) -> None:
    relatorio = tmp_path / "trivy.json"
    relatorio.write_text(json.dumps({"ArtifactName": "app", "Results": []}), encoding="utf-8")
    code, _, _ = _rodar(
        capsys, "event", "native", "--tool", "trivy", "--file", str(relatorio),
        "--repo-name", "acme/app", "--header", "X-Nagare-Scan-Id: s1",
    )  # fmt: skip
    assert code == 0
    corpo = conectado.calls[-1]["body"]
    assert corpo["type"] == "dev.nagare.ext.native"
    assert corpo["nagarenative"] == "trivy"
    assert corpo["data"]["headers"] == {
        "X-Nagare-Scan-Id": "s1",
        "X-Nagare-Repository": "acme/app",
    }
    assert corpo["data"]["body"]["ArtifactName"] == "app"
    code, _, err = _rodar(
        capsys, "event", "native", "--tool", "trivy", "--file", str(relatorio), "--header", "x"
    )
    assert code == 2 and "Nome:valor" in err
