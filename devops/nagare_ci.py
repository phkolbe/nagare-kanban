#!/usr/bin/env python
"""nagare-devops: o ponto de entrada comum das ações de CI e da imagem ``nagare-devops``.

F1b da integração DevOps (NGK-141, plano ``plano-integracao-devops.md`` §4.8); desde o
NGK-203 (DO1) cobrem todos os comandos da CLI. As ações
(GitHub Action, componente do GitLab, tarefa e modelo do Azure Pipelines, pipe do
Bitbucket e passo do Jenkins) são invólucros finos: cada uma só põe as entradas em
variáveis ``NAGARE_*`` e roda este arquivo, que monta a linha de comando da CLI
``nagare.py`` (na mesma pasta) e a chama. Assim o mapeamento é um só, e testado.

Três jeitos de rodar
    ``python nagare_ci.py``               lê ``NAGARE_COMMAND`` e as entradas do ambiente
    ``python nagare_ci.py relay …``       roda o ``nagare-relay`` (``relay/nagare_relay.py``)
    ``python nagare_ci.py <args da CLI>`` passa direto para a CLI (``readiness NGK-1``…)

Entradas (variáveis de ambiente; vazio = não informado)
    ``NAGARE_COMMAND``            ``git``, ``deploy``, ``pipeline``, ``send``, ``readiness``,
                                  ``pr-status``, ``notes``, ``feature``, ``incident``,
                                  ``vulnerability`` ou ``native``
    ``NAGARE_URL``, ``NAGARE_TOKEN``, ``NAGARE_SOURCE``, ``NAGARE_ACTOR``, ``NAGARE_LANG``,
    ``NAGARE_CA_BUNDLE``, ``NAGARE_TIMEOUT``  lidos pela própria CLI
    ``NAGARE_ENV``, ``NAGARE_VERSION``, ``NAGARE_SERVICE``, ``NAGARE_RESULT``,
    ``NAGARE_CARDS``, ``NAGARE_SINCE``                       deploy (``NAGARE_CARDS`` também
                                                             na prontidão)
    ``NAGARE_PIPELINE``, ``NAGARE_STATUS``, ``NAGARE_OUTCOME``, ``NAGARE_RUN_ID``  pipeline
    ``NAGARE_BRANCH``             git e pipeline (padrão: a branch do CI)
    ``NAGARE_LINK``               link do deploy ou da execução (padrão: a execução do CI)
    ``NAGARE_FILE``               send, native e vulnerability (o arquivo do achado)
    ``NAGARE_DEPLOYMENT``         readiness e notes por deploy (notes: ou ``NAGARE_ENV``)
    ``NAGARE_STATE``              feature (``released``, ``partial``, ``rolledback``), incident
                                  (``detected``, ``resolved``), vulnerability (``found``,
                                  ``fixed``, ``dismissed``)
    ``NAGARE_FLAG``, ``NAGARE_PERCENTAGE``, ``NAGARE_AUDIENCE``, ``NAGARE_PROVIDER``  feature
    ``NAGARE_ID``, ``NAGARE_TITLE``, ``NAGARE_SEVERITY``  incident e vulnerability (o título
                                  também na feature; ``NAGARE_DESCRIPTION`` só no incidente)
    ``NAGARE_PACKAGE``, ``NAGARE_PACKAGE_VERSION``, ``NAGARE_FIXED_VERSION``, ``NAGARE_RULE``,
    ``NAGARE_SCANNER``            vulnerability
    ``NAGARE_REPO_NAME``          ``dono/repo`` (vulnerability, native e pr-status)
    ``NAGARE_TOOL``, ``NAGARE_HEADER``  native (cabeçalhos ``Nome:valor``, um por linha)
    ``NAGARE_PR_MODE``, ``NAGARE_PR_PROVIDER``, ``NAGARE_PR_NUMBER``, ``NAGARE_PR_TITLE``,
    ``NAGARE_PR_SHA``             pr-status (padrões: os do CI; ``NAGARE_DRY_RUN`` = ``stdout``)
    ``NAGARE_FORMAT``, ``NAGARE_OUT``  notes (``markdown`` ou ``json``; arquivo de saída)
    ``NAGARE_REPO``               pasta do repositório (padrão: a do CI, ou a atual)
    ``NAGARE_ACTOR_KIND``         ``human``, ``agent`` ou ``bot``
    ``NAGARE_INSECURE``, ``NAGARE_DRY_RUN``, ``NAGARE_JSON``  ``true`` liga
    ``NAGARE_FAIL_ON_ERROR``      ``true`` faz o passo falhar se o Nagare não responder
                                  (padrão: ``false`` nos eventos, ``true`` na prontidão)
    ``NAGARE_FAIL_ON_NOT_READY``  ``false`` deixa a prontidão "não" passar (padrão ``true``)
    ``NAGARE_ARGS``               argumentos a mais para a CLI, separados como no shell
    ``NAGARE_OUTPUT``             arquivo onde gravar as saídas (``ready``, ``exit-code``,
                                  ``notes-file``), como o ``GITHUB_OUTPUT``

O Nagare nunca reprova a esteira (§1): um evento que não chegou vira aviso, e só a
prontidão, que o pipeline pediu, decide o código de saída.
"""

from __future__ import annotations

import importlib.util
import os
import shlex
import sys
from pathlib import Path
from types import ModuleType
from typing import Any

VERSION = "0.2.0"
EVENTS = ("git", "deploy", "pipeline", "send", "feature", "incident", "vulnerability", "native")
COMMANDS = (*EVENTS, "readiness", "pr-status", "notes")

# Entradas que as ações repassam (o teste confere que cada invólucro conhece todas).
INPUTS = (
    "COMMAND",
    "ENV",
    "VERSION",
    "SERVICE",
    "RESULT",
    "CARDS",
    "SINCE",
    "PIPELINE",
    "STATUS",
    "OUTCOME",
    "RUN_ID",
    "BRANCH",
    "LINK",
    "FILE",
    "DEPLOYMENT",
    "REPO",
    "ACTOR_KIND",
    "INSECURE",
    "DRY_RUN",
    "JSON",
    "FAIL_ON_ERROR",
    "FAIL_ON_NOT_READY",
    "ARGS",
    # NGK-203 (DO1): pr-status, notes, feature, incident, vulnerability e native.
    "STATE",
    "FLAG",
    "PERCENTAGE",
    "AUDIENCE",
    "PROVIDER",
    "ID",
    "TITLE",
    "DESCRIPTION",
    "SEVERITY",
    "PACKAGE",
    "PACKAGE_VERSION",
    "FIXED_VERSION",
    "RULE",
    "SCANNER",
    "REPO_NAME",
    "TOOL",
    "HEADER",
    "PR_MODE",
    "PR_PROVIDER",
    "PR_NUMBER",
    "PR_TITLE",
    "PR_SHA",
    "FORMAT",
    "OUT",
)

_TRUE = ("1", "true", "yes", "on", "sim")
_FALSE = ("0", "false", "no", "off", "nao", "não")


class UsageError(Exception):
    """Entrada errada: vira uma linha no stderr e o código 2 (sempre, mesmo sem fail)."""


def _get(env: dict[str, str], name: str) -> str:
    return (env.get(f"NAGARE_{name}") or "").strip()


def _flag(env: dict[str, str], name: str, default: bool) -> bool:
    value = _get(env, name).lower()
    if not value:
        return default
    if value in _TRUE:
        return True
    if value in _FALSE:
        return False
    raise UsageError(f"NAGARE_{name} deve ser true ou false (veio {value!r})")


# ---------------------------------------------------------------------------
# o que o CI já sabe: branch, link da execução, id, pasta
# ---------------------------------------------------------------------------


def _strip_ref(ref: str) -> str:
    for prefix in ("refs/heads/", "refs/tags/", "origin/"):
        if ref.startswith(prefix):
            return ref[len(prefix) :]
    return ref


def ci_branch(env: dict[str, str]) -> str:
    """A branch da execução (num PR, a de origem: é nela que costuma estar a chave)."""
    for name in (
        "GITHUB_HEAD_REF",
        "GITHUB_REF_NAME",
        "CI_MERGE_REQUEST_SOURCE_BRANCH_NAME",
        "CI_COMMIT_BRANCH",
        "CI_COMMIT_REF_NAME",
        "SYSTEM_PULLREQUEST_SOURCEBRANCH",
        "BUILD_SOURCEBRANCH",
        "BITBUCKET_BRANCH",
        "CHANGE_BRANCH",
        "BRANCH_NAME",
        "GIT_BRANCH",
    ):
        value = (env.get(name) or "").strip()
        if value:
            return _strip_ref(value)
    return ""


def ci_link(env: dict[str, str]) -> str:
    """O link da execução do CI, para o cartão abrir de onde veio o evento."""
    if env.get("GITHUB_RUN_ID") and env.get("GITHUB_REPOSITORY"):
        server = env.get("GITHUB_SERVER_URL") or "https://github.com"
        return f"{server}/{env['GITHUB_REPOSITORY']}/actions/runs/{env['GITHUB_RUN_ID']}"
    if env.get("CI_PIPELINE_URL"):
        return env["CI_PIPELINE_URL"]
    if env.get("SYSTEM_COLLECTIONURI") and env.get("BUILD_BUILDID"):
        project = env.get("SYSTEM_TEAMPROJECT") or ""
        base = env["SYSTEM_COLLECTIONURI"].rstrip("/")
        return f"{base}/{project}/_build/results?buildId={env['BUILD_BUILDID']}"
    if env.get("BITBUCKET_REPO_FULL_NAME") and env.get("BITBUCKET_BUILD_NUMBER"):
        return (
            f"https://bitbucket.org/{env['BITBUCKET_REPO_FULL_NAME']}"
            f"/pipelines/results/{env['BITBUCKET_BUILD_NUMBER']}"
        )
    return env.get("BUILD_URL") or ""


def ci_run_id(env: dict[str, str]) -> str:
    """Só o que a CLI não acha sozinha (ela já lê GitHub, GitLab, Azure e Jenkins)."""
    if env.get("BITBUCKET_REPO_FULL_NAME") and env.get("BITBUCKET_BUILD_NUMBER"):
        return f"{env['BITBUCKET_REPO_FULL_NAME']}/{env['BITBUCKET_BUILD_NUMBER']}"
    return ""


def ci_repo(env: dict[str, str]) -> str:
    for name in (
        "GITHUB_WORKSPACE",
        "CI_PROJECT_DIR",
        "BUILD_SOURCESDIRECTORY",
        "BITBUCKET_CLONE_DIR",
        "WORKSPACE",
    ):
        if env.get(name):
            return env[name]
    return "."


# ---------------------------------------------------------------------------
# entradas → linha de comando da CLI
# ---------------------------------------------------------------------------


def build_argv(env: dict[str, str]) -> list[str]:
    """A linha de comando da CLI para as entradas ``NAGARE_*``."""
    command = _get(env, "COMMAND").lower()
    if command not in COMMANDS:
        raise UsageError(
            f"NAGARE_COMMAND deve ser um de {', '.join(COMMANDS)} (veio {command or 'vazio'!r})"
        )
    argv: list[str] = []

    def add(option: str, name: str, value: str | None = None) -> None:
        value = _get(env, name) if value is None else value
        if value:
            argv.extend([option, value])

    def need(*names: str) -> None:
        faltam = [f"NAGARE_{n}" for n in names if not _get(env, n)]
        if faltam:
            raise UsageError(f"{command} precisa de {' e '.join(faltam)}")

    repo = _get(env, "REPO") or ci_repo(env)
    link = _get(env, "LINK") or ci_link(env)
    if command == "readiness":
        argv.append("readiness")
        if _get(env, "DEPLOYMENT"):
            add("--deployment", "DEPLOYMENT")
        else:
            cards = _get(env, "CARDS")
            if not cards:
                raise UsageError("a prontidão precisa de NAGARE_CARDS ou NAGARE_DEPLOYMENT")
            argv.append(cards)
    elif command == "pr-status":
        # Sempre neutro (§1): escreve no PR com o token do próprio CI, nunca reprova.
        argv.append("pr-status")
        add("--cards", "CARDS")
        add("--modo", "PR_MODE", "stdout" if _flag(env, "DRY_RUN", False) else None)
        add("--provedor", "PR_PROVIDER")
        add("--pr", "PR_NUMBER")
        add("--titulo", "PR_TITLE")
        add("--branch", "BRANCH")
        add("--sha", "PR_SHA")
        add("--repo-name", "REPO_NAME")
        add("--repo", "REPO", repo)
    elif command == "notes":
        if not (_get(env, "DEPLOYMENT") or _get(env, "ENV")):
            raise UsageError("as notas precisam de NAGARE_DEPLOYMENT ou NAGARE_ENV")
        argv.append("notes")
        add("--deployment", "DEPLOYMENT")
        if not _get(env, "DEPLOYMENT"):
            add("--env", "ENV")
        add("--format", "FORMAT")
        add("--out", "OUT")
    else:
        argv.extend(["event", command])
        if command == "git":
            add("--branch", "BRANCH")
            add("--since", "SINCE")
            add("--repo", "REPO", repo)
        elif command == "deploy":
            if not _get(env, "ENV"):
                raise UsageError("o deploy precisa de NAGARE_ENV (ex.: hml)")
            add("--env", "ENV")
            add("--version", "VERSION")
            add("--service", "SERVICE")
            add("--result", "RESULT")
            add("--cards", "CARDS")
            add("--since", "SINCE")
            add("--url", "LINK", link)
            add("--repo", "REPO", repo)
        elif command == "pipeline":
            if not _get(env, "PIPELINE"):
                raise UsageError("a esteira precisa de NAGARE_PIPELINE (o nome)")
            status = _get(env, "STATUS") or "finished"
            add("--name", "PIPELINE")
            add("--status", "STATUS", status)
            add("--outcome", "OUTCOME")
            add("--url", "LINK", link)
            add("--branch", "BRANCH", _get(env, "BRANCH") or ci_branch(env))
            add("--run-id", "RUN_ID", _get(env, "RUN_ID") or ci_run_id(env))
            add("--repo", "REPO", repo)
        elif command == "send":
            if not _get(env, "FILE"):
                raise UsageError("o envio precisa de NAGARE_FILE (o arquivo JSON)")
            add("--file", "FILE")
        elif command == "feature":
            need("FLAG", "ENV", "STATE")
            add("--flag", "FLAG")
            add("--env", "ENV")
            add("--state", "STATE")
            add("--percentage", "PERCENTAGE")
            if _flag(env, "AUDIENCE", False):
                argv.append("--audience")
            add("--cards", "CARDS")
            add("--title", "TITLE")
            add("--url", "LINK")
            add("--provider", "PROVIDER")
        elif command == "incident":
            need("ID", "STATE")
            add("--id", "ID")
            add("--state", "STATE")
            add("--title", "TITLE")
            add("--description", "DESCRIPTION")
            add("--env", "ENV")
            add("--service", "SERVICE")
            add("--severity", "SEVERITY")
            add("--cards", "CARDS")
            add("--url", "LINK")
        elif command == "vulnerability":
            need("STATE")
            add("--state", "STATE")
            add("--id", "ID")
            add("--package", "PACKAGE")
            add("--package-version", "PACKAGE_VERSION")
            add("--fixed-version", "FIXED_VERSION")
            add("--repo-name", "REPO_NAME", _get(env, "REPO_NAME") or env.get("GITHUB_REPOSITORY"))
            add("--rule", "RULE")
            add("--file", "FILE")
            add("--severity", "SEVERITY")
            add("--title", "TITLE")
            add("--scanner", "SCANNER")
            add("--cards", "CARDS")
            add("--url", "LINK")
        elif command == "native":
            need("TOOL", "FILE")
            add("--tool", "TOOL")
            add("--file", "FILE")
            for header in _get(env, "HEADER").splitlines():
                if header.strip():
                    argv.extend(["--header", header.strip()])
            add("--repo-name", "REPO_NAME")
        if command in ("deploy", "pipeline", "feature", "incident"):
            add("--actor-kind", "ACTOR_KIND")
        if _flag(env, "DRY_RUN", False):
            argv.append("--dry-run")
    if _flag(env, "INSECURE", False):
        argv.append("--insecure")
    if _flag(env, "JSON", False):
        argv.append("--json")
    extra = _get(env, "ARGS")
    if extra:
        argv.extend(shlex.split(extra))
    return argv


# ---------------------------------------------------------------------------
# saídas para o CI
# ---------------------------------------------------------------------------


def _write_outputs(env: dict[str, str], values: dict[str, str]) -> None:
    """Saídas da etapa: GitHub (``GITHUB_OUTPUT``), Jenkins e outros (``NAGARE_OUTPUT``,
    o mesmo formato ``nome=valor``) e Azure (``##vso``)."""
    for path in (env.get("GITHUB_OUTPUT"), env.get("NAGARE_OUTPUT")):
        if not path:
            continue
        with open(path, "a", encoding="utf-8", newline="\n") as fh:
            for name, value in values.items():
                fh.write(f"{name}={value}\n")
    if env.get("TF_BUILD"):
        for name, value in values.items():
            var = "NAGARE_" + name.upper().replace("-", "_")
            print(f"##vso[task.setvariable variable={var};isOutput=true]{value}", flush=True)


def _warn(env: dict[str, str], text: str) -> None:
    if env.get("GITHUB_ACTIONS"):
        print(f"::warning title=Nagare::{text}", flush=True)
    elif env.get("TF_BUILD"):
        print(f"##vso[task.logissue type=warning]{text}", flush=True)
    else:
        print(f"aviso: {text}", file=sys.stderr, flush=True)


# ---------------------------------------------------------------------------
# a CLI e o relay
# ---------------------------------------------------------------------------


def _load(name: str, candidates: list[Path]) -> ModuleType:
    for path in candidates:
        if path.is_file():
            spec = importlib.util.spec_from_file_location(name, path)
            if spec and spec.loader:
                module = importlib.util.module_from_spec(spec)
                # As dataclasses do relay procuram o próprio módulo em sys.modules.
                sys.modules[name] = module
                spec.loader.exec_module(module)
                return module
    tried = ", ".join(str(p) for p in candidates)
    raise UsageError(f"não achei {name} (procurei em {tried})")


def load_cli(env: dict[str, str] | None = None) -> Any:
    env = os.environ if env is None else env
    here = Path(__file__).resolve().parent
    paths = [Path(env["NAGARE_CLI"])] if env.get("NAGARE_CLI") else []
    return _load("nagare_cli", [*paths, here / "nagare.py"])


def load_relay() -> Any:
    here = Path(__file__).resolve().parent
    return _load("nagare_relay", [here / "relay" / "nagare_relay.py", here / "nagare_relay.py"])


def run_from_env(env: dict[str, str]) -> int:
    """O modo das ações: entradas do ambiente, códigos de saída do §1."""
    try:
        argv = build_argv(env)
        command = _get(env, "COMMAND").lower()
        fail_on_error = _flag(env, "FAIL_ON_ERROR", command == "readiness")
        fail_on_not_ready = _flag(env, "FAIL_ON_NOT_READY", True)
        cli = load_cli(env)
    except UsageError as exc:
        print(f"erro: {exc}", file=sys.stderr, flush=True)
        return 2
    print("nagare " + " ".join(shlex.quote(a) for a in argv), flush=True)
    code = int(cli.main(argv) or 0)
    if command == "readiness" and code in (0, 1):
        _write_outputs(env, {"ready": "true" if code == 0 else "false", "exit-code": str(code)})
        return 1 if code == 1 and fail_on_not_ready else 0
    outputs = {"exit-code": str(code)}
    if command == "notes" and _get(env, "OUT") and code == 0:
        outputs["notes-file"] = _get(env, "OUT")
    _write_outputs(env, outputs)
    if code != 0 and not fail_on_error:
        _warn(env, "o evento não chegou ao Nagare (a esteira segue; veja o erro acima)")
        return 0
    return code


def main(argv: list[str] | None = None) -> int:
    argv = sys.argv[1:] if argv is None else argv
    if argv and argv[0] in ("--version", "-V"):
        print(f"nagare-devops {VERSION}")
        return 0
    if argv and argv[0] == "relay":
        return int(load_relay().main(argv[1:]) or 0)
    if argv:
        return int(load_cli().main(argv) or 0)
    return run_from_env(dict(os.environ))


if __name__ == "__main__":
    sys.exit(main())
