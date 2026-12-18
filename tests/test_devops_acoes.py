"""Ações de CI (NGK-141, F1b DevOps): o ponto de entrada comum ``devops/nagare_ci.py``
monta a linha de comando da CLI a partir das entradas ``NAGARE_*``, e cada invólucro
(GitHub Action, componente do GitLab, pipe do Bitbucket, tarefa e modelo do Azure,
passo do Jenkins) repassa todas as entradas. A tarefa do Azure roda de verdade no Node,
quando ele existe."""

from __future__ import annotations

import importlib.util
import json
import shutil
import subprocess
import sys
import threading
from collections.abc import Iterator
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any

import pytest

_DEVOPS = Path(__file__).resolve().parents[1] / "devops"
_SPEC = importlib.util.spec_from_file_location("nagare_ci_teste", _DEVOPS / "nagare_ci.py")
assert _SPEC and _SPEC.loader
ci = importlib.util.module_from_spec(_SPEC)
_SPEC.loader.exec_module(ci)

_LIMPAR_PREFIXOS = ("NAGARE_", "GITHUB_", "CI_", "BUILD_", "SYSTEM_", "BITBUCKET_")
_LIMPAR = (
    "GIT_BRANCH",
    "BRANCH_NAME",
    "CHANGE_BRANCH",
    "WORKSPACE",
    "TF_BUILD",
    "CLAUDECODE",
    "CI",
)


@pytest.fixture(autouse=True)
def _ambiente_limpo(monkeypatch: pytest.MonkeyPatch) -> None:
    import os

    for nome in list(os.environ):
        if nome.startswith(_LIMPAR_PREFIXOS) or nome in _LIMPAR:
            monkeypatch.delenv(nome, raising=False)


def _git(repo: Path, *args: str) -> str:
    done = subprocess.run(
        ["git", "-C", str(repo), "-c", "commit.gpgsign=false", *args],
        capture_output=True,
        check=True,
    )
    return done.stdout.decode("utf-8").strip()


@pytest.fixture()
def repo(tmp_path: Path) -> Path:
    pasta = tmp_path / "app"
    pasta.mkdir()
    _git(pasta, "init", "-q", "-b", "main")
    _git(pasta, "config", "user.name", "Pessoa Teste")
    _git(pasta, "config", "user.email", "pessoa@example.com")
    _git(pasta, "remote", "add", "origin", "https://github.com/acme/app.git")
    (pasta / "a.txt").write_text("um\n", encoding="utf-8")
    _git(pasta, "add", "a.txt")
    _git(pasta, "commit", "-q", "-m", "Primeiro passo (NGK-7)")
    return pasta


# ---------------------------------------------------------------------------
# entradas → linha de comando
# ---------------------------------------------------------------------------


def test_deploy_monta_os_argumentos_e_o_link_do_github() -> None:
    env = {
        "NAGARE_COMMAND": "deploy",
        "NAGARE_ENV": "hml",
        "NAGARE_VERSION": "1.4.2",
        "NAGARE_CARDS": "auto",
        "NAGARE_RESULT": "failure",
        "NAGARE_SERVICE": "loja",
        "NAGARE_ACTOR_KIND": "bot",
        "NAGARE_DRY_RUN": "true",
        "GITHUB_SERVER_URL": "https://github.com",
        "GITHUB_REPOSITORY": "acme/loja",
        "GITHUB_RUN_ID": "99",
        "GITHUB_WORKSPACE": "/w/loja",
    }
    assert ci.build_argv(env) == [
        "event",
        "deploy",
        "--env",
        "hml",
        "--version",
        "1.4.2",
        "--service",
        "loja",
        "--result",
        "failure",
        "--cards",
        "auto",
        "--url",
        "https://github.com/acme/loja/actions/runs/99",
        "--repo",
        "/w/loja",
        "--actor-kind",
        "bot",
        "--dry-run",
    ]


@pytest.mark.parametrize(
    ("ambiente", "branch", "link", "run_id", "repo"),
    [
        (
            {
                "GITHUB_HEAD_REF": "feature/NGK-3-tela",
                "GITHUB_REF_NAME": "12/merge",
                "GITHUB_REPOSITORY": "acme/loja",
                "GITHUB_RUN_ID": "5",
            },
            "feature/NGK-3-tela",
            "https://github.com/acme/loja/actions/runs/5",
            "",
            ".",
        ),
        (
            {
                "CI_COMMIT_REF_NAME": "NGK-3-tela",
                "CI_PIPELINE_URL": "https://gitlab.com/acme/loja/-/pipelines/7",
                "CI_PROJECT_DIR": "/builds/acme/loja",
            },
            "NGK-3-tela",
            "https://gitlab.com/acme/loja/-/pipelines/7",
            "",
            "/builds/acme/loja",
        ),
        (
            {
                "BUILD_SOURCEBRANCH": "refs/heads/feature/NGK-3",
                "SYSTEM_COLLECTIONURI": "https://dev.azure.com/acme/",
                "SYSTEM_TEAMPROJECT": "loja",
                "BUILD_BUILDID": "41",
                "BUILD_SOURCESDIRECTORY": "D:\\a\\1\\s",
            },
            "feature/NGK-3",
            "https://dev.azure.com/acme/loja/_build/results?buildId=41",
            "",
            "D:\\a\\1\\s",
        ),
        (
            {
                "BITBUCKET_BRANCH": "NGK-3-tela",
                "BITBUCKET_REPO_FULL_NAME": "acme/loja",
                "BITBUCKET_BUILD_NUMBER": "8",
                "BITBUCKET_CLONE_DIR": "/opt/atlassian/pipelines/agent/build",
            },
            "NGK-3-tela",
            "https://bitbucket.org/acme/loja/pipelines/results/8",
            "acme/loja/8",
            "/opt/atlassian/pipelines/agent/build",
        ),
        (
            {
                "GIT_BRANCH": "origin/NGK-3-tela",
                "BUILD_URL": "https://jenkins.acme/job/loja/3/",
                "WORKSPACE": "/var/jenkins/loja",
            },
            "NGK-3-tela",
            "https://jenkins.acme/job/loja/3/",
            "",
            "/var/jenkins/loja",
        ),
    ],
    ids=["github", "gitlab", "azure", "bitbucket", "jenkins"],
)
def test_pipeline_tira_branch_link_e_execucao_do_ci(
    ambiente: dict[str, str], branch: str, link: str, run_id: str, repo: str
) -> None:
    env = {"NAGARE_COMMAND": "pipeline", "NAGARE_PIPELINE": "ci", **ambiente}
    argv = ci.build_argv(env)
    esperado = ["event", "pipeline", "--name", "ci", "--status", "finished", "--url", link]
    esperado += ["--branch", branch]
    if run_id:
        esperado += ["--run-id", run_id]
    esperado += ["--repo", repo]
    assert argv == esperado


def test_entradas_explicitas_vencem_o_ci_e_args_a_mais() -> None:
    env = {
        "NAGARE_COMMAND": "pipeline",
        "NAGARE_PIPELINE": "build",
        "NAGARE_STATUS": "started",
        "NAGARE_BRANCH": "outra",
        "NAGARE_LINK": "https://ci/1",
        "NAGARE_RUN_ID": "r-1",
        "NAGARE_REPO": "/src",
        "NAGARE_INSECURE": "true",
        "NAGARE_JSON": "yes",
        "NAGARE_ARGS": "--source 'meu ci' --timeout 5",
        "GITHUB_HEAD_REF": "nao-esta",
        "GITHUB_RUN_ID": "5",
        "GITHUB_REPOSITORY": "acme/x",
    }
    assert ci.build_argv(env) == [
        "event",
        "pipeline",
        "--name",
        "build",
        "--status",
        "started",
        "--url",
        "https://ci/1",
        "--branch",
        "outra",
        "--run-id",
        "r-1",
        "--repo",
        "/src",
        "--insecure",
        "--json",
        "--source",
        "meu ci",
        "--timeout",
        "5",
    ]


def test_git_send_e_prontidao() -> None:
    assert ci.build_argv(
        {"NAGARE_COMMAND": "git", "NAGARE_BRANCH": "trunk", "NAGARE_SINCE": "abc"}
    ) == ["event", "git", "--branch", "trunk", "--since", "abc", "--repo", "."]
    assert ci.build_argv({"NAGARE_COMMAND": "send", "NAGARE_FILE": "ev.json"}) == [
        "event",
        "send",
        "--file",
        "ev.json",
    ]
    assert ci.build_argv({"NAGARE_COMMAND": "readiness", "NAGARE_CARDS": "NGK-1,NGK-2"}) == [
        "readiness",
        "NGK-1,NGK-2",
    ]
    assert ci.build_argv({"NAGARE_COMMAND": "Readiness", "NAGARE_DEPLOYMENT": "d-1"}) == [
        "readiness",
        "--deployment",
        "d-1",
    ]


def test_pr_status_e_notas() -> None:
    """NGK-203 (DO1): o fluxo no PR e as notas de versão também pelas ações."""
    assert ci.build_argv(
        {
            "NAGARE_COMMAND": "pr-status",
            "NAGARE_CARDS": "NGK-3",
            "NAGARE_PR_MODE": "check",
            "NAGARE_PR_PROVIDER": "gitlab",
            "NAGARE_PR_NUMBER": "12",
            "NAGARE_PR_SHA": "abc",
            "NAGARE_REPO_NAME": "acme/app",
            "NAGARE_BRANCH": "ngk-3-tela",
        }
    ) == [
        "pr-status", "--cards", "NGK-3", "--modo", "check", "--provedor", "gitlab",
        "--pr", "12", "--branch", "ngk-3-tela", "--sha", "abc", "--repo-name", "acme/app",
        "--repo", ".",
    ]  # fmt: skip
    # Ensaio: escreve na saída em vez de no PR.
    assert ci.build_argv({"NAGARE_COMMAND": "pr-status", "NAGARE_DRY_RUN": "true"}) == [
        "pr-status", "--modo", "stdout", "--repo", ".",
    ]  # fmt: skip
    notas = {"NAGARE_ENV": "prod", "NAGARE_FORMAT": "json", "NAGARE_OUT": "n.json"}
    assert ci.build_argv({"NAGARE_COMMAND": "notes", **notas}) == [
        "notes", "--env", "prod", "--format", "json", "--out", "n.json",
    ]  # fmt: skip
    # O deploy explícito vence o ambiente.
    assert ci.build_argv(
        {"NAGARE_COMMAND": "notes", "NAGARE_DEPLOYMENT": "d-1", "NAGARE_ENV": "prod"}
    ) == ["notes", "--deployment", "d-1"]


def test_feature_incidente_achado_e_nativo() -> None:
    """NGK-203 (DO1): os eventos da F3 e da F4 pelas ações, só com as opções de cada um."""
    assert ci.build_argv(
        {
            "NAGARE_COMMAND": "feature",
            "NAGARE_FLAG": "ngk-12-checkout",
            "NAGARE_ENV": "prod",
            "NAGARE_STATE": "partial",
            "NAGARE_PERCENTAGE": "10",
            "NAGARE_AUDIENCE": "true",
            "NAGARE_PROVIDER": "flagd",
            "NAGARE_ACTOR_KIND": "bot",
            "NAGARE_DRY_RUN": "true",
        }
    ) == [
        "event", "feature", "--flag", "ngk-12-checkout", "--env", "prod", "--state", "partial",
        "--percentage", "10", "--audience", "--provider", "flagd", "--actor-kind", "bot",
        "--dry-run",
    ]  # fmt: skip
    assert ci.build_argv(
        {
            "NAGARE_COMMAND": "incident",
            "NAGARE_ID": "INC-7",
            "NAGARE_STATE": "resolved",
            "NAGARE_ENV": "prod",
            "NAGARE_SERVICE": "api",
            "NAGARE_SEVERITY": "P1",
            "NAGARE_LINK": "https://pd/INC-7",
        }
    ) == [
        "event", "incident", "--id", "INC-7", "--state", "resolved", "--env", "prod",
        "--service", "api", "--severity", "P1", "--url", "https://pd/INC-7",
    ]  # fmt: skip
    # No GitHub, o achado sem dono/repo leva o repositório da execução.
    assert ci.build_argv(
        {
            "NAGARE_COMMAND": "vulnerability",
            "NAGARE_STATE": "found",
            "NAGARE_ID": "CVE-2026-1",
            "NAGARE_PACKAGE": "lib",
            "NAGARE_FIXED_VERSION": "1.1",
            "NAGARE_SCANNER": "trivy",
            "GITHUB_REPOSITORY": "acme/app",
        }
    ) == [
        "event", "vulnerability", "--state", "found", "--id", "CVE-2026-1", "--package", "lib",
        "--fixed-version", "1.1", "--repo-name", "acme/app", "--scanner", "trivy",
    ]  # fmt: skip
    assert ci.build_argv(
        {
            "NAGARE_COMMAND": "native",
            "NAGARE_TOOL": "dependabot",
            "NAGARE_FILE": "alerta.json",
            "NAGARE_HEADER": "X-GitHub-Event: dependabot_alert\n\nX-Outro: 1",
            "NAGARE_REPO_NAME": "acme/app",
        }
    ) == [
        "event", "native", "--tool", "dependabot", "--file", "alerta.json",
        "--header", "X-GitHub-Event: dependabot_alert", "--header", "X-Outro: 1",
        "--repo-name", "acme/app",
    ]  # fmt: skip


@pytest.mark.parametrize(
    "env",
    [
        {"NAGARE_COMMAND": "feature", "NAGARE_FLAG": "ngk-1-x", "NAGARE_ENV": "prod",
         "NAGARE_STATE": "released", "NAGARE_TITLE": "X", "NAGARE_CARDS": "NGK-1"},
        {"NAGARE_COMMAND": "incident", "NAGARE_ID": "INC-1", "NAGARE_STATE": "detected",
         "NAGARE_TITLE": "Caiu", "NAGARE_DESCRIPTION": "d", "NAGARE_SEVERITY": "high"},
        {"NAGARE_COMMAND": "vulnerability", "NAGARE_STATE": "found", "NAGARE_ID": "CVE-2026-1",
         "NAGARE_PACKAGE_VERSION": "1.0", "NAGARE_RULE": "r", "NAGARE_TITLE": "t",
         "NAGARE_REPO_NAME": "acme/app"},
    ],
)  # fmt: skip
def test_eventos_novos_em_ensaio_passam_pela_cli(
    capsys: pytest.CaptureFixture[str], env: dict[str, str]
) -> None:
    """A linha montada é aceita pela CLI de verdade (nenhuma opção que ela não conheça)."""
    assert ci.run_from_env({**env, "NAGARE_DRY_RUN": "true"}) == 0
    primeira, resto = capsys.readouterr().out.split("\n", 1)
    assert primeira.startswith(f"nagare event {env['NAGARE_COMMAND']}")
    assert json.loads(resto)["type"].startswith("dev.")


@pytest.mark.parametrize(
    ("env", "texto"),
    [
        ({}, "NAGARE_COMMAND"),
        ({"NAGARE_COMMAND": "apagar"}, "NAGARE_COMMAND"),
        ({"NAGARE_COMMAND": "deploy"}, "NAGARE_ENV"),
        ({"NAGARE_COMMAND": "pipeline"}, "NAGARE_PIPELINE"),
        ({"NAGARE_COMMAND": "send"}, "NAGARE_FILE"),
        ({"NAGARE_COMMAND": "readiness"}, "NAGARE_CARDS"),
        ({"NAGARE_COMMAND": "git", "NAGARE_DRY_RUN": "talvez"}, "NAGARE_DRY_RUN"),
        ({"NAGARE_COMMAND": "notes"}, "NAGARE_DEPLOYMENT"),
        ({"NAGARE_COMMAND": "feature", "NAGARE_FLAG": "f"}, "NAGARE_ENV e NAGARE_STATE"),
        ({"NAGARE_COMMAND": "incident", "NAGARE_STATE": "detected"}, "NAGARE_ID"),
        ({"NAGARE_COMMAND": "vulnerability"}, "NAGARE_STATE"),
        ({"NAGARE_COMMAND": "native", "NAGARE_TOOL": "trivy"}, "NAGARE_FILE"),
    ],
)
def test_entrada_errada_sai_com_2_mesmo_sem_fail(
    capsys: pytest.CaptureFixture[str], env: dict[str, str], texto: str
) -> None:
    assert ci.run_from_env(env) == 2
    assert texto in capsys.readouterr().err


# ---------------------------------------------------------------------------
# rodando a CLI
# ---------------------------------------------------------------------------


def test_deploy_dry_run_chama_a_cli_com_o_link_e_os_cartoes(
    capsys: pytest.CaptureFixture[str], repo: Path
) -> None:
    env = {
        "NAGARE_COMMAND": "deploy",
        "NAGARE_ENV": "hml",
        "NAGARE_VERSION": "2.0.0",
        "NAGARE_CARDS": "NGK-1,ngk-2",
        "NAGARE_DRY_RUN": "true",
        "NAGARE_REPO": str(repo),
        "CI_PIPELINE_URL": "https://gitlab.com/acme/app/-/pipelines/3",
    }
    assert ci.run_from_env(env) == 0
    out = capsys.readouterr().out
    primeira, resto = out.split("\n", 1)
    assert primeira.startswith("nagare event deploy --env hml --version 2.0.0")
    event = json.loads(resto)
    assert event["type"] == "dev.cdevents.service.deployed.0.2.0"
    assert event["nagarecardkeys"] == "NGK-1,NGK-2"
    content = event["data"]["subject"]["content"]
    assert content["environment"] == {"id": "hml"}
    assert content["artifactId"] == "2.0.0"
    assert content["url"] == "https://gitlab.com/acme/app/-/pipelines/3"


class _Nagare:
    def __init__(self) -> None:
        self.ready = False
        self.url = ""


@pytest.fixture()
def nagare() -> Iterator[_Nagare]:
    estado = _Nagare()

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, fmt: str, *args: Any) -> None:
            pass

        def do_GET(self) -> None:
            body = json.dumps(
                {
                    "ready": estado.ready,
                    "cards": [{"key": "NGK-1", "column": "Em construção", "accepted": False}],
                    "reasons": [] if estado.ready else ["NGK-1 ainda não foi aceito"],
                }
            ).encode("utf-8")
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    thread = threading.Thread(target=server.serve_forever, kwargs={"poll_interval": 0.05})
    thread.start()
    estado.url = f"http://127.0.0.1:{server.server_address[1]}/api/v1"
    try:
        yield estado
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=5)


def test_prontidao_grava_a_saida_e_falha_so_se_pedir(
    capsys: pytest.CaptureFixture[str], nagare: _Nagare, tmp_path: Path, monkeypatch
) -> None:
    monkeypatch.setenv("NAGARE_URL", nagare.url)
    monkeypatch.setenv("NAGARE_TOKEN", "ngi_teste")
    saida = tmp_path / "github_output"
    env = {"NAGARE_COMMAND": "readiness", "NAGARE_CARDS": "NGK-1", "GITHUB_OUTPUT": str(saida)}
    assert ci.run_from_env(env) == 1
    assert "Pronto para publicar: não" in capsys.readouterr().out
    assert saida.read_text(encoding="utf-8") == "ready=false\nexit-code=1\n"

    saida.unlink()
    assert ci.run_from_env({**env, "NAGARE_FAIL_ON_NOT_READY": "false"}) == 0
    assert "ready=false" in saida.read_text(encoding="utf-8")

    nagare.ready = True
    jenkins = tmp_path / "jenkins.txt"
    assert ci.run_from_env({**env, "GITHUB_OUTPUT": "", "NAGARE_OUTPUT": str(jenkins)}) == 0
    assert jenkins.read_text(encoding="utf-8") == "ready=true\nexit-code=0\n"


def test_prontidao_no_azure_vira_variavel_de_saida(
    capsys: pytest.CaptureFixture[str], nagare: _Nagare, monkeypatch
) -> None:
    monkeypatch.setenv("NAGARE_URL", nagare.url)
    monkeypatch.setenv("NAGARE_TOKEN", "ngi_teste")
    nagare.ready = True
    env = {"NAGARE_COMMAND": "readiness", "NAGARE_CARDS": "NGK-1", "TF_BUILD": "True"}
    assert ci.run_from_env(env) == 0
    out = capsys.readouterr().out
    assert "##vso[task.setvariable variable=NAGARE_READY;isOutput=true]true" in out
    assert "##vso[task.setvariable variable=NAGARE_EXIT_CODE;isOutput=true]0" in out


def test_nagare_fora_vira_aviso_no_evento_e_erro_na_prontidao(
    capsys: pytest.CaptureFixture[str], repo: Path, monkeypatch
) -> None:
    # Uma porta fechada: ninguém escuta.
    monkeypatch.setenv("NAGARE_URL", "http://127.0.0.1:9/api/v1")
    monkeypatch.setenv("NAGARE_TOKEN", "ngi_teste")
    monkeypatch.setenv("NAGARE_TIMEOUT", "2")
    deploy = {
        "NAGARE_COMMAND": "deploy",
        "NAGARE_ENV": "hml",
        "NAGARE_CARDS": "NGK-1",
        "NAGARE_REPO": str(repo),
        "GITHUB_ACTIONS": "true",
    }
    assert ci.run_from_env(deploy) == 0
    out = capsys.readouterr()
    assert "::warning title=Nagare::" in out.out
    assert "não consegui falar com" in out.err

    assert ci.run_from_env({**deploy, "NAGARE_FAIL_ON_ERROR": "true"}) == 2
    capsys.readouterr()
    assert ci.run_from_env({"NAGARE_COMMAND": "readiness", "NAGARE_CARDS": "NGK-1"}) == 2


def test_main_despacha_para_a_cli_e_o_relay(capsys: pytest.CaptureFixture[str]) -> None:
    assert ci.main(["--version"]) == 0
    assert capsys.readouterr().out.strip() == f"nagare-devops {ci.VERSION}"
    with pytest.raises(SystemExit) as fim:
        ci.main(["relay", "--version"])
    assert fim.value.code == 0
    assert "nagare-relay" in capsys.readouterr().out
    with pytest.raises(SystemExit) as fim:
        ci.main(["--help"])
    assert fim.value.code == 0
    assert "readiness" in capsys.readouterr().out


# ---------------------------------------------------------------------------
# os invólucros
# ---------------------------------------------------------------------------

_INVOLUCROS = [
    "github/action.yml",
    "gitlab/templates/nagare.yml",
    "bitbucket/pipe.yml",
    "azure/task/index.js",
    "azure/nagare-step.yml",
    "jenkins/vars/nagare.groovy",
]


@pytest.mark.parametrize("arquivo", _INVOLUCROS)
def test_cada_involucro_repassa_todas_as_entradas(arquivo: str) -> None:
    texto = (_DEVOPS / arquivo).read_text(encoding="utf-8")
    faltam = [nome for nome in ci.INPUTS if f"NAGARE_{nome}" not in texto]
    assert not faltam, f"{arquivo} não repassa {faltam}"


def test_versoes_iguais_em_todos_os_involucros() -> None:
    relay = (_DEVOPS / "relay" / "nagare_relay.py").read_text(encoding="utf-8")
    assert f'VERSION = "{ci.VERSION}"' in relay
    imagem = f"ghcr.io/phkolbe/nagare-devops:{ci.VERSION}"
    tag = f"devops-v{ci.VERSION}"
    for arquivo, esperado in [
        ("gitlab/templates/nagare.yml", imagem),
        ("bitbucket/pipe.yml", imagem),
        ("jenkins/vars/nagare.groovy", tag),
        ("azure/nagare-step.yml", tag),
        ("azure/task/index.js", tag),
        ("azure/task/task.json", tag),
    ]:
        assert esperado in (_DEVOPS / arquivo).read_text(encoding="utf-8"), arquivo
    task = json.loads((_DEVOPS / "azure/task/task.json").read_text(encoding="utf-8"))
    major, minor, patch = (int(p) for p in ci.VERSION.split("."))
    assert task["version"] == {"Major": major, "Minor": minor, "Patch": patch}


def test_action_do_github_usa_so_entradas_declaradas() -> None:
    yaml = pytest.importorskip("yaml")
    action = yaml.safe_load((_DEVOPS / "github/action.yml").read_text(encoding="utf-8"))
    assert action["runs"]["using"] == "composite"
    declaradas = set(action["inputs"])
    passo = action["runs"]["steps"][0]
    usadas = set()
    for valor in passo["env"].values():
        usadas.update(p.split("}")[0].split("||")[0].strip() for p in valor.split("inputs.")[1:])
    assert usadas <= declaradas
    assert "nagare_ci.py" in passo["run"]


def test_componente_do_gitlab_usa_so_entradas_declaradas() -> None:
    yaml = pytest.importorskip("yaml")
    spec, job = yaml.safe_load_all(
        (_DEVOPS / "gitlab/templates/nagare.yml").read_text(encoding="utf-8")
    )
    declaradas = set(spec["spec"]["inputs"])
    corpo = json.dumps(job)
    usadas = {p.split("]]")[0].strip() for p in corpo.split("$[[ inputs.")[1:]}
    assert usadas <= declaradas
    (definicao,) = job.values()
    assert definicao["script"] == ["nagare-devops"]
    assert definicao["variables"]["GIT_DEPTH"] == "0"


def test_tarefa_do_azure_mapeia_as_entradas_do_task_json() -> None:
    task = json.loads((_DEVOPS / "azure/task/task.json").read_text(encoding="utf-8"))
    index = (_DEVOPS / "azure/task/index.js").read_text(encoding="utf-8")
    proprias = {"cliRef", "cliUrl", "python"}
    for entrada in task["inputs"]:
        nome = entrada["name"]
        assert nome in proprias or f"  {nome}: 'NAGARE_" in index, nome


@pytest.mark.skipif(shutil.which("node") is None, reason="sem o Node")
def test_tarefa_do_azure_roda_a_cli(tmp_path: Path, repo: Path) -> None:
    pasta = tmp_path / "task"
    pasta.mkdir()
    for origem in (
        _DEVOPS / "azure/task/index.js",
        _DEVOPS / "nagare.py",
        _DEVOPS / "nagare_ci.py",
    ):
        shutil.copy(origem, pasta / origem.name)
    import os

    env = {k: v for k, v in os.environ.items() if not k.startswith(_LIMPAR_PREFIXOS)}
    env.update(
        {
            "INPUT_COMMAND": "deploy",
            "INPUT_ENV": "prod",
            "INPUT_VERSION": "3.1.0",
            "INPUT_CARDS": "NGK-9",
            "INPUT_RESULT": "success",
            # Padrões de entradas escondidas: não valem para o deploy.
            "INPUT_STATUS": "finished",
            "INPUT_OUTCOME": "success",
            "INPUT_DRYRUN": "true",
            "INPUT_FAILONNOTREADY": "true",
            "INPUT_REPO": str(repo),
            "INPUT_PYTHON": sys.executable,
        }
    )
    done = subprocess.run(
        ["node", str(pasta / "index.js")], capture_output=True, env=env, check=False, timeout=60
    )
    out = done.stdout.decode("utf-8")
    assert done.returncode == 0, out + done.stderr.decode("utf-8", "replace")
    primeira, resto = out.split("\n", 1)
    assert primeira.startswith("nagare event deploy --env prod --version 3.1.0")
    assert "--status" not in primeira
    event = json.loads(resto)
    assert event["nagarecardkeys"] == "NGK-9"
    assert event["data"]["subject"]["content"]["environment"] == {"id": "prod"}

    env["INPUT_COMMAND"] = "deploy"
    env.pop("INPUT_ENV")
    done = subprocess.run(
        ["node", str(pasta / "index.js")], capture_output=True, env=env, check=False, timeout=60
    )
    assert done.returncode == 2
    assert "NAGARE_ENV" in done.stderr.decode("utf-8", "replace")
    assert "##vso[task.complete result=Failed;]" in done.stdout.decode("utf-8")
