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
            "url": "https://nagare/card/NGK-7",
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
    assert "[NGK-7](https://nagare/card/NGK-7)" in corpo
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
