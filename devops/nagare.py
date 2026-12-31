#!/usr/bin/env python
"""nagare: a CLI que manda os eventos da esteira (git, deploy, pipeline) ao Nagare Kanban.

F1 da integração DevOps (NGK-133, plano ``plano-integracao-devops.md`` §4.2 e §4.8).
Um arquivo só, com a biblioteca padrão do Python 3.10+: copie para o runner e rode
``python nagare.py …``. Os eventos são CloudEvents 1.0 com tipo e corpo CDEvents.

Ambiente
    ``NAGARE_URL``        base da API, com o prefixo (ex.: ``https://sr03:8443/nagare/kanban/api/v1``)
    ``NAGARE_TOKEN``      token da integração (``ngi_…``)
    ``NAGARE_SOURCE``     o ``source`` dos eventos (padrão ``nagare-cli/<repositório>``)
    ``NAGARE_CA_BUNDLE``  arquivo PEM da autoridade do certificado próprio (ou ``--insecure``)
    ``NAGARE_TIMEOUT``    segundos por chamada (padrão 30)
    ``NAGARE_LANG``       idioma das mensagens da API (padrão ``pt-BR``)

Comandos
    ``event git``       um ``change.merged`` por commit novo da branch principal
    ``event deploy``    ``service.deployed`` (ou ``.rolledback``) num ambiente
    ``event pipeline``  ``pipelinerun.started`` / ``.finished``
    ``event feature``   a liberação ao cliente por feature flag (F3, NGK-135)
    ``event incident``  um incidente aberto ou resolvido (F4, NGK-136)
    ``event vulnerability``  um achado de segurança achado, corrigido ou descartado (F4)
    ``event native``    o JSON nativo de uma ferramenta (Trivy, Snyk…), traduzido no Nagare
    ``event send``      um CloudEvent pronto (ou um lote) de um arquivo
    ``readiness``       a prontidão dos cartões; sai com 0 se prontos, 1 se não
    ``pr-status``       escreve no PR a idade, o % do SLE, a classe e o bloqueio (F2, NGK-134)
    ``notes``           as notas de versão de um deploy (F3, NGK-135)

Os commits vão com a hora em que o autor os escreveu (o começo do lead time). ``event
deploy`` e ``event feature`` aceitam ``--time`` para carregar o histórico com a data real
(o id do evento fica fixo pela data: recarregar não duplica).

``pr-status`` é sempre neutro: nunca reprova o PR e sai com 0 mesmo quando algo falha.
Por padrão mantém um comentário único no PR (atualizado a cada execução); ``--modo check``
escreve um status informativo. Ele acha o CI sozinho (GitHub Actions, GitLab CI, Azure
Pipelines, Bitbucket Pipelines) e usa o token do próprio pipeline: ``GITHUB_TOKEN``,
``GITLAB_TOKEN``, ``SYSTEM_ACCESSTOKEN`` ou ``BITBUCKET_TOKEN``.

Códigos de saída: 0 ok, 1 não pronto (``readiness``), 2 erro (HTTP, rede, git, uso).
"""

# O arquivo roda no Python 3.10 dos runners: ``datetime.UTC`` só existe no 3.11.
# ruff: noqa: UP017

from __future__ import annotations

import argparse
import contextlib
import getpass
import json
import os
import re
import ssl
import subprocess
import sys
import urllib.error
import urllib.parse
import urllib.request
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

VERSION = "0.1.0"
SPECVERSION = "1.0"
CDEVENTS_VERSION = "0.4.1"
BATCH_MAX = 100
STATE_FILE = "nagare-cli.json"
CARD_KEY = re.compile(r"\b[A-Z][A-Z0-9]{1,9}-\d+\b")
AGENT_TRAILER = re.compile(r"^co-authored-by:\s*claude\b", re.IGNORECASE | re.MULTILINE)

T_CHANGE_MERGED = "dev.cdevents.change.merged.0.2.0"
T_DEPLOYED = "dev.cdevents.service.deployed.0.2.0"
T_ROLLEDBACK = "dev.cdevents.service.rolledback.0.2.0"
T_PIPELINE = "dev.cdevents.pipelinerun.{}.0.2.0"
T_FEATURE_RELEASED = "dev.nagare.ext.feature.released.0.2.0"
T_FEATURE_ROLLEDBACK = "dev.nagare.ext.feature.rolledback.0.2.0"
T_INCIDENT = "dev.cdevents.incident.{}.0.2.0"
T_VULNERABILITY = "dev.nagare.ext.vulnerability.{}.0.2.0"
T_NATIVE = "dev.nagare.ext.native"

CT_EVENT = "application/cloudevents+json"
CT_BATCH = "application/cloudevents-batch+json"

RESULT_LABEL = {
    "accepted": "aceito",
    "duplicate": "duplicado",
    "unlinked": "sem cartão",
    "rejected": "recusado",
}


class CliError(Exception):
    """Erro que vira uma linha no stderr e o código de saída 2."""


# ---------------------------------------------------------------------------
# git
# ---------------------------------------------------------------------------


def git(repo: str | Path, *args: str) -> str:
    """Roda o git no repositório e devolve a saída em UTF-8 (sem o fim de linha final)."""
    try:
        done = subprocess.run(
            ["git", "-C", str(repo), "-c", "i18n.logOutputEncoding=UTF-8", *args],
            capture_output=True,
            check=False,
        )
    except FileNotFoundError:
        raise CliError("o git não está instalado ou não está no PATH") from None
    if done.returncode != 0:
        erro = done.stderr.decode("utf-8", "replace").strip()
        raise CliError(f"git {' '.join(args)}: {erro or 'falhou'}")
    return done.stdout.decode("utf-8", "replace").rstrip("\n")


def is_repo(repo: str | Path) -> bool:
    try:
        git(repo, "rev-parse", "--git-dir")
    except CliError:
        return False
    return True


def has_commit(repo: str | Path, sha: str) -> bool:
    try:
        git(repo, "cat-file", "-e", f"{sha}^{{commit}}")
    except CliError:
        return False
    return True


_FIELD = "\x1f"
_RECORD = "\x1e"
_LOG_FORMAT = _FIELD.join(["%H", "%an", "%ae", "%cI", "%aI", "%s", "%b", "%P"]) + _RECORD


def log(repo: str | Path, *rev: str, first_parent: bool = False) -> list[dict[str, Any]]:
    """Commits do intervalo, do mais antigo ao mais novo."""
    args = ["log", "--reverse", f"--format={_LOG_FORMAT}"]
    if first_parent:
        args.append("--first-parent")
    out = git(repo, *args, *rev, "--")
    commits = []
    for record in out.split(_RECORD):
        record = record.strip("\n")
        if not record:
            continue
        sha, name, email, when, written, subject, body, parents = record.split(_FIELD)
        commits.append(
            {
                "sha": sha,
                "author": name,
                "email": email,
                "time": when,
                "author_time": written,
                "subject": subject,
                "body": body.strip(),
                "parents": parents.split(),
            }
        )
    return commits


def message(commit: dict[str, Any]) -> str:
    return f"{commit['subject']}\n\n{commit['body']}".strip()


def commit_items(commits: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """``content.commits``: id, mensagem e quando o autor escreveu (o começo do lead time)."""
    items = []
    for c in commits:
        item = {"id": c["sha"], "message": message(c)}
        if c.get("author_time"):
            item["timestamp"] = utc(c["author_time"])
        items.append(item)
    return items


def remote_info(repo: str | Path) -> dict[str, Any]:
    """``{id, url, github}`` do ``origin``; sem remoto, o nome da pasta."""
    try:
        raw = git(repo, "remote", "get-url", "origin")
    except CliError:
        raw = ""
    url = https_url(raw) if raw else None
    if url:
        parsed = urllib.parse.urlsplit(url)
        repo_id = parsed.path.strip("/")
        return {"id": repo_id, "url": url, "github": parsed.hostname == "github.com"}
    top = git(repo, "rev-parse", "--show-toplevel")
    return {"id": Path(top).name, "url": None, "github": False}


def https_url(remote: str) -> str | None:
    """SSH (``git@host:dono/repo.git``, ``ssh://…``) → ``https://host/dono/repo``.

    Usuário e senha embutidos na URL ficam de fora.
    """
    remote = remote.strip()
    scp = re.match(r"^[\w.-]+@([\w.-]+):(?!//)(.+)$", remote)
    if scp:
        host, path = scp.group(1), scp.group(2)
    else:
        parsed = urllib.parse.urlsplit(remote)
        if parsed.scheme not in ("http", "https", "ssh", "git", "git+ssh") or not parsed.hostname:
            return None
        host, path = parsed.hostname, parsed.path
        if parsed.scheme in ("http", "https") and parsed.port:
            host = f"{host}:{parsed.port}"
    path = path.strip("/")
    if path.endswith(".git"):
        path = path[: -len(".git")]
    return f"https://{host}/{path}" if path else None


def git_dir(repo: str | Path) -> Path:
    path = Path(git(repo, "rev-parse", "--git-dir"))
    return path if path.is_absolute() else (Path(repo) / path).resolve()


def read_state(repo: str | Path) -> dict[str, Any]:
    try:
        return json.loads((git_dir(repo) / STATE_FILE).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def write_state(repo: str | Path, state: dict[str, Any]) -> None:
    path = git_dir(repo) / STATE_FILE
    with path.open("w", encoding="utf-8", newline="\n") as fh:
        json.dump(state, fh, indent=2, ensure_ascii=False)
        fh.write("\n")


def card_keys(texts: list[str]) -> list[str]:
    """As chaves (NGK-123) na ordem em que aparecem, sem repetir."""
    seen: dict[str, None] = {}
    for text in texts:
        for key in CARD_KEY.findall(text or ""):
            seen.setdefault(key, None)
    return list(seen)


# ---------------------------------------------------------------------------
# CloudEvents
# ---------------------------------------------------------------------------


def utc(when: str | None = None) -> str:
    """ISO UTC com ``Z``; sem argumento, agora. Sem fuso, o instante é lido como UTC."""
    # O git grava "Z" em commit UTC, e o fromisoformat do 3.10 não lê "Z".
    moment = (
        datetime.fromisoformat(when.strip().replace("Z", "+00:00").replace("z", "+00:00"))
        if when
        else datetime.now(timezone.utc)
    )
    if moment.tzinfo is None:
        moment = moment.replace(tzinfo=timezone.utc)
    return moment.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def time_arg(value: str | None) -> str | None:
    """O ``--time`` (ISO 8601) em UTC; inválido vira erro de uso."""
    if not value:
        return None
    try:
        return utc(value)
    except ValueError:
        raise CliError(
            f"--time deve ser ISO 8601, ex.: 2026-11-30T14:05:00-03:00 (veio {value!r})"
        ) from None


def cloudevent(
    *,
    type_: str,
    source: str,
    subject_id: str,
    subject_type: str,
    content: dict[str, Any],
    time: str | None = None,
    event_id: str | None = None,
    extensions: dict[str, str | None] | None = None,
) -> dict[str, Any]:
    event_id = event_id or str(uuid.uuid4())
    time = time or utc()
    event: dict[str, Any] = {
        "specversion": SPECVERSION,
        "id": event_id,
        "source": source,
        "type": type_,
        "time": time,
        "datacontenttype": "application/json",
        "subject": subject_id,
    }
    for name, value in (extensions or {}).items():
        if value:
            event[name] = value
    event["data"] = {
        "context": {
            "version": CDEVENTS_VERSION,
            "id": event_id,
            "source": source,
            "type": type_,
            "timestamp": time,
        },
        "subject": {
            "id": subject_id,
            "source": source,
            "type": subject_type,
            "content": {k: v for k, v in content.items() if v is not None},
        },
    }
    return event


def commit_url(repo_info: dict[str, Any], sha: str) -> str | None:
    if repo_info.get("github") and repo_info.get("url"):
        return f"{repo_info['url']}/commit/{sha}"
    return None


def repository(repo_info: dict[str, Any]) -> dict[str, Any]:
    return {"id": repo_info["id"], "url": repo_info["url"]}


def default_source(args: argparse.Namespace, repo_info: dict[str, Any] | None) -> str:
    if args.source:
        return args.source
    if os.environ.get("NAGARE_SOURCE"):
        return os.environ["NAGARE_SOURCE"]
    if repo_info:
        return f"nagare-cli/{repo_info['id']}"
    return "nagare-cli"


def default_actor(repo: str | Path = ".") -> str:
    for name in ("NAGARE_ACTOR", "GITHUB_ACTOR", "GITLAB_USER_LOGIN", "BUILD_REQUESTEDFOR"):
        if os.environ.get(name):
            return os.environ[name]
    try:
        return git(repo, "config", "user.email") or getpass.getuser()
    except (CliError, OSError):
        return getpass.getuser()


def default_actor_kind() -> str:
    """``agent`` dentro do Claude Code, ``bot`` num CI, senão ``human``."""
    if os.environ.get("CLAUDECODE"):
        return "agent"
    if os.environ.get("CI", "").lower() in ("1", "true", "yes"):
        return "bot"
    return "human"


# ---------------------------------------------------------------------------
# HTTP
# ---------------------------------------------------------------------------


class Api:
    def __init__(self, url: str, token: str, *, insecure: bool, timeout: float) -> None:
        self.url = url.rstrip("/")
        self.token = token
        self.timeout = timeout
        cafile = os.environ.get("NAGARE_CA_BUNDLE") or None
        self.context = ssl.create_default_context(cafile=cafile)
        if insecure:
            self.context.check_hostname = False
            self.context.verify_mode = ssl.CERT_NONE

    def call(
        self,
        method: str,
        path: str,
        *,
        params: dict[str, str] | None = None,
        body: Any = None,
        content_type: str = CT_EVENT,
    ) -> Any:
        url = f"{self.url}{path}"
        if params:
            url = f"{url}?{urllib.parse.urlencode(params)}"
        headers = {
            "Accept": "application/json",
            "Authorization": f"Bearer {self.token}",
            # As mensagens da API (motivos da prontidão, resultados) no idioma da CLI.
            "Accept-Language": os.environ.get("NAGARE_LANG") or "pt-BR",
            "User-Agent": f"nagare-cli/{VERSION}",
        }
        data = None
        if body is not None:
            data = json.dumps(body, ensure_ascii=False).encode("utf-8")
            headers["Content-Type"] = content_type
        request = urllib.request.Request(url, data=data, headers=headers, method=method)
        try:
            with urllib.request.urlopen(
                request, timeout=self.timeout, context=self.context
            ) as response:
                raw = response.read()
        except urllib.error.HTTPError as exc:
            with exc:
                raw = exc.read()
            raise CliError(api_message(exc.code, method, path, raw)) from None
        except urllib.error.URLError as exc:
            raise CliError(f"não consegui falar com {self.url} ({exc.reason})") from None
        except TimeoutError:
            raise CliError(f"{method} {path}: sem resposta em {self.timeout:g}s") from None
        if not raw:
            return {}
        try:
            return json.loads(raw.decode("utf-8"))
        except (ValueError, UnicodeDecodeError):
            raise CliError(f"{method} {path}: a resposta não é JSON") from None


def api_message(status: int, method: str, path: str, raw: bytes) -> str:
    try:
        payload = json.loads(raw.decode("utf-8"))
    except (ValueError, UnicodeDecodeError):
        payload = None
    if isinstance(payload, dict) and isinstance(payload.get("error"), dict):
        error = payload["error"]
        text = f"[{error.get('code', 'erro')}] {error.get('message', '')}".strip()
        details = error.get("details")
        if details:
            text = f"{text} {json.dumps(details, ensure_ascii=False)}"
        return f"HTTP {status} em {method} {path}: {text}"
    if isinstance(payload, dict) and payload.get("detail"):
        return f"HTTP {status} em {method} {path}: {payload['detail']}"
    return f"HTTP {status} em {method} {path}"


def make_api(args: argparse.Namespace, *, required: bool = True) -> Api | None:
    url = args.url or os.environ.get("NAGARE_URL", "")
    token = args.token or os.environ.get("NAGARE_TOKEN", "")
    if not (url and token):
        if required:
            raise CliError("defina NAGARE_URL e NAGARE_TOKEN (ou --api-url e --token)")
        return None
    timeout = args.timeout or float(os.environ.get("NAGARE_TIMEOUT") or 30)
    return Api(url, token, insecure=args.insecure, timeout=timeout)


# ---------------------------------------------------------------------------
# envio e saída
# ---------------------------------------------------------------------------


def out(text: str = "") -> None:
    print(text, flush=True)


def warn(text: str) -> None:
    print(f"aviso: {text}", file=sys.stderr, flush=True)


def send(args: argparse.Namespace, events: list[dict[str, Any]], *, batch: bool) -> list[dict]:
    """Manda (ou imprime, com ``--dry-run``) e devolve os ``results`` da API."""
    if args.dry_run:
        payload: Any = events if batch else events[0]
        out(json.dumps(payload, indent=2, ensure_ascii=False))
        return []
    api = make_api(args)
    assert api is not None
    results: list[dict[str, Any]] = []
    if batch:
        for start in range(0, len(events), BATCH_MAX):
            chunk = events[start : start + BATCH_MAX]
            response = api.call("POST", "/events", body=chunk, content_type=CT_BATCH)
            results.extend(_results(response))
            args.on_chunk_sent(chunk)
    else:
        response = api.call("POST", "/events", body=events[0], content_type=CT_EVENT)
        results.extend(_results(response))
    return results


def _results(response: Any) -> list[dict[str, Any]]:
    if isinstance(response, dict) and isinstance(response.get("results"), list):
        return response["results"]
    return []


def report(args: argparse.Namespace, results: list[dict[str, Any]], labels: dict[str, str]) -> int:
    if args.dry_run:
        return 0
    if args.json:
        out(json.dumps({"results": results}, indent=2, ensure_ascii=False))
        return 0
    counts: dict[str, int] = {}
    for item in results:
        counts[item.get("result", "?")] = counts.get(item.get("result", "?"), 0) + 1
    resumo = ", ".join(f"{n} {RESULT_LABEL.get(k, k)}" for k, n in counts.items())
    total = len(results)
    out(f"{total} evento{'s' if total != 1 else ''} enviado{'s' if total != 1 else ''}: {resumo}")
    for item in results:
        out("  " + result_line(item, labels))
    return 0


def result_line(item: dict[str, Any], labels: dict[str, str]) -> str:
    ce_id = str(item.get("id", ""))
    name = labels.get(ce_id, ce_id)
    parts = [name, RESULT_LABEL.get(item.get("result", ""), str(item.get("result")))]
    if item.get("cards"):
        parts.append(", ".join(item["cards"]))
    for move in item.get("moved") or []:
        parts.append(f"moveu {move.get('card')} para {move.get('to')}")
    for move in item.get("proposed") or []:
        parts.append(f"propôs {move.get('card')} → {move.get('to')}")
    if item.get("reason"):
        parts.append(f"({item['reason']})")
    return " · ".join(parts)


# ---------------------------------------------------------------------------
# comandos
# ---------------------------------------------------------------------------


def branch_name(repo: str | Path, branch: str) -> str:
    """``origin/main`` → ``main``: a branch de um remoto vai com o nome que ela tem lá.

    Num worktree o ``main`` local fica velho, e lá se usa ``--branch origin/main``; as regras do
    quadro olham a branch ``main``.
    """
    remote, _, name = branch.partition("/")
    if not name:
        return branch
    try:
        remotes = git(repo, "remote").split()
        git(repo, "rev-parse", "--verify", "--quiet", f"refs/remotes/{branch}")
    except CliError:
        return branch
    return name if remote in remotes else branch


def cmd_git(args: argparse.Namespace) -> int:
    repo = args.repo
    if not is_repo(repo):
        raise CliError(f"{repo} não é um repositório git")
    branch = args.branch
    tip = git(repo, "rev-parse", "--verify", f"{branch}^{{commit}}")
    target = branch_name(repo, branch)
    info = remote_info(repo)
    state = read_state(repo)
    sent = state.setdefault("git", {}).setdefault(branch, {})
    since = args.since or sent.get("last_sha")
    if since and not has_commit(repo, since):
        warn(f"o commit {since} não está no repositório; mando só o último de {branch}")
        since = None
    # Primeira vez sem --since: só a ponta, para não despejar o histórico no quadro.
    commits = log(repo, f"{since}..{tip}", first_parent=True) if since else log(repo, "-1", tip)
    if not commits:
        out(f"nada novo em {branch} desde {since[:12] if since else '-'}")
        return 0

    source = default_source(args, info)
    events, labels = [], {}
    for commit in commits:
        merged = [commit]
        if len(commit["parents"]) > 1:
            # Merge: os commits que ele trouxe vão em content.commits (as chaves estão neles).
            merged = log(repo, f"{commit['parents'][0]}..{commit['sha']}")
        event_id = f"{info['id']}/{commit['sha']}"
        kind = "agent" if AGENT_TRAILER.search(commit["body"]) else "human"
        events.append(
            cloudevent(
                type_=T_CHANGE_MERGED,
                source=source,
                subject_id=commit["sha"],
                subject_type="change",
                time=utc(commit["time"]),
                event_id=event_id,
                content={
                    "title": commit["subject"],
                    "description": commit["body"],
                    "branch": target,
                    "target_branch": target,
                    "commit": commit["sha"],
                    "repository": repository(info),
                    "commits": commit_items(merged),
                    "url": commit_url(info, commit["sha"]),
                },
                extensions={
                    "nagareactorkind": kind,
                    "nagareactor": commit["email"] or commit["author"],
                },
            )
        )
        labels[event_id] = f"{commit['sha'][:7]} {commit['subject'][:60]}"

    def chunk_sent(chunk: list[dict[str, Any]]) -> None:
        sent["last_sha"] = chunk[-1]["data"]["subject"]["id"]
        sent["sent_at"] = utc()
        write_state(repo, state)

    args.on_chunk_sent = chunk_sent
    results = send(args, events, batch=True)
    return report(args, results, labels)


def _last_deployment(args: argparse.Namespace, api: Api | None) -> dict[str, Any] | None:
    if api is None:
        warn("sem NAGARE_URL/NAGARE_TOKEN não sei o último deploy; uso só o commit atual")
        return None
    params = {"environment": args.env}
    if args.service:
        params["service"] = args.service
    response = api.call("GET", "/events/last-deployment", params=params)
    deployment = response.get("deployment") if isinstance(response, dict) else None
    return deployment if isinstance(deployment, dict) else None


def deployment_commit(deployment: dict[str, Any]) -> str | None:
    """O commit que o deploy anterior levou (o campo exato ainda não está no contrato)."""
    for key in ("commit", "commit_sha", "revision", "sha"):
        value = deployment.get(key)
        if isinstance(value, dict):
            value = value.get("id")
        if isinstance(value, str) and value:
            return value
    commits = deployment.get("commits")
    if isinstance(commits, list) and commits:
        last = commits[-1]
        return last.get("id") if isinstance(last, dict) else str(last)
    return None


def cmd_deploy(args: argparse.Namespace) -> int:
    repo = args.repo
    in_repo = is_repo(repo)
    if args.cards == "auto" and not in_repo:
        raise CliError("--cards auto precisa de um repositório git (--repo)")
    info = remote_info(repo) if in_repo else None
    # O commit implantado: o HEAD, ou --commit ao carregar o histórico (NGK-135).
    if args.commit and not in_repo:
        raise CliError("--commit precisa de um repositório git (--repo)")
    if args.commit and not has_commit(repo, args.commit):
        raise CliError(f"o commit {args.commit} não está no repositório")
    head = git(repo, "rev-parse", f"{args.commit or 'HEAD'}^{{commit}}") if in_repo else None

    commits: list[dict[str, Any]] = []
    keys: list[str] = []
    if args.cards == "auto":
        base = args.since
        if not base:
            api = make_api(args, required=not args.dry_run)
            previous = _last_deployment(args, api)
            base = deployment_commit(previous) if previous else None
            if previous is None and api is not None:
                warn(f"nenhum deploy anterior em {args.env}; uso só o commit atual")
        if base and not has_commit(repo, base):
            warn(f"o commit {base} do último deploy não está no repositório; uso só o atual")
            base = None
        commits = log(repo, f"{base}..{head}") if base else log(repo, "-1", str(head))
        keys = card_keys([message(c) for c in commits])
    elif args.cards:
        keys = [k.strip().upper() for k in args.cards.split(",") if k.strip()]
        bad = [k for k in keys if not CARD_KEY.fullmatch(k)]
        if bad:
            raise CliError(f"chave de cartão inválida: {', '.join(bad)}")
    if in_repo and not commits:
        commits = log(repo, "-1", str(head))

    service = args.service or (info["id"].rsplit("/", 1)[-1] if info else "servico")
    rolled_back = args.result == "rolledback"
    when = time_arg(args.time)
    source = default_source(args, info)
    event_id = args.event_id
    if not event_id and when:
        # Carga do histórico com a data real: o mesmo deploy recarregado tem o mesmo id.
        event_id = f"{source}/{service}/{args.env}/{args.version or head or '-'}/{when}"
    content: dict[str, Any] = {
        "environment": {"id": args.env},
        "artifactId": args.version,
        "outcome": None if rolled_back else args.result,
        "url": args.url_link,
        "repository": repository(info) if info else None,
        "commit": head,
        "commits": commit_items(commits) or None,
    }
    event = cloudevent(
        type_=T_ROLLEDBACK if rolled_back else T_DEPLOYED,
        source=source,
        subject_id=service,
        subject_type="service",
        content=content,
        time=when,
        event_id=event_id,
        extensions={
            "nagarecardkeys": ",".join(keys) or None,
            "nagareactorkind": args.actor_kind or default_actor_kind(),
            "nagareactor": args.actor or default_actor(repo),
        },
    )
    where = f"{args.env}" + (f" ({args.version})" if args.version else "")
    labels = {event["id"]: f"deploy em {where}"}
    if not args.dry_run and not args.json:
        out(f"cartões: {', '.join(keys) if keys else 'nenhum'}")
    return report(args, send(args, [event], batch=False), labels)


def _ci_run_id() -> str | None:
    for name in ("NAGARE_RUN_ID", "GITHUB_RUN_ID", "CI_PIPELINE_ID", "BUILD_BUILDID", "BUILD_ID"):
        if os.environ.get(name):
            return os.environ[name]
    return None


def cmd_pipeline(args: argparse.Namespace) -> int:
    repo = args.repo
    info = remote_info(repo) if is_repo(repo) else None
    branch = args.branch
    if not branch and info:
        try:
            branch = git(repo, "rev-parse", "--abbrev-ref", "HEAD")
        except CliError:
            branch = None
    run_id = args.run_id or _ci_run_id()
    if not run_id:
        head = git(repo, "rev-parse", "HEAD") if info else uuid.uuid4().hex
        run_id = f"{args.name}/{head}"
    finished = args.status == "finished"
    event = cloudevent(
        type_=T_PIPELINE.format(args.status),
        source=default_source(args, info),
        subject_id=run_id,
        subject_type="pipelineRun",
        content={
            "pipelineName": args.name,
            "outcome": (args.outcome or "success") if finished else None,
            "url": args.url_link,
            "branch": branch,
            "repository": repository(info) if info else None,
        },
        extensions={
            "nagareactorkind": args.actor_kind or default_actor_kind(),
            "nagareactor": args.actor or default_actor(repo),
        },
    )
    label = f"pipeline {args.name} {'terminou' if finished else 'começou'}"
    if finished:
        label += f" ({args.outcome or 'success'})"
    return report(args, send(args, [event], batch=False), {event["id"]: label})


def cmd_send(args: argparse.Namespace) -> int:
    try:
        raw = sys.stdin.read() if args.file == "-" else Path(args.file).read_text(encoding="utf-8")
        payload = json.loads(raw)
    except OSError as exc:
        raise CliError(f"não consegui ler {args.file}: {exc}") from None
    except ValueError as exc:
        raise CliError(f"{args.file} não é JSON: {exc}") from None
    batch = isinstance(payload, list)
    events = payload if batch else [payload]
    if not events or not all(isinstance(e, dict) for e in events):
        raise CliError("o arquivo deve ter um CloudEvent (objeto) ou um lote (lista de objetos)")
    for event in events:
        event.setdefault("specversion", SPECVERSION)
        event.setdefault("id", str(uuid.uuid4()))
        if "type" not in event or "source" not in event:
            raise CliError("todo CloudEvent precisa de type e source")
    args.on_chunk_sent = lambda chunk: None
    labels = {str(e["id"]): f"{e['type']} {e['id']}" for e in events}
    return report(args, send(args, events, batch=batch), labels)


FEATURE_LABEL = {
    "released": "liberada",
    "partial": "liberação parcial",
    "rolledback": "desligada",
}


def cmd_feature(args: argparse.Namespace) -> int:
    """A liberação ao cliente por feature flag (F3, NGK-135, DV40): ``released`` quando a
    flag serve a todos (100%) ou a um público de uma regra (``--audience``); ``partial`` só
    aparece na linha do tempo; ``rolledback`` é a flag desligada depois de ligada."""
    if args.percentage is not None and not 0 <= args.percentage <= 100:
        raise CliError("--percentage vai de 0 a 100")
    if args.cards and args.cards != "auto":
        keys = [k.strip().upper() for k in args.cards.split(",") if k.strip()]
        bad = [k for k in keys if not CARD_KEY.fullmatch(k)]
        if bad:
            raise CliError(f"chave de cartão inválida: {', '.join(bad)}")
    else:
        # auto: as chaves na chave da flag (ngk-12-checkout conta) e no título.
        keys = card_keys([args.flag.upper(), args.title or ""])
    when = time_arg(args.time)
    source = args.source or os.environ.get("NAGARE_SOURCE") or f"nagare-cli/{args.provider}"
    event_id = args.event_id
    if not event_id and when:
        event_id = f"{source}/{args.flag}/{args.env}/{args.state}/{when}"
    rolled_back = args.state == "rolledback"
    percentage = args.percentage
    if percentage is None and args.state == "released" and not args.audience:
        percentage = 100.0
    event = cloudevent(
        type_=T_FEATURE_ROLLEDBACK if rolled_back else T_FEATURE_RELEASED,
        source=source,
        subject_id=args.flag,
        subject_type="feature",
        content={
            "flag": args.flag,
            "environment": args.env,
            "outcome": args.state,
            "percentage": 0.0 if rolled_back else percentage,
            "audience": True if args.audience and not rolled_back else None,
            "title": args.title,
            "url": args.url_link,
            "provider": args.provider,
            "card_keys": keys or None,
        },
        time=when,
        event_id=event_id,
        extensions={
            "nagarecardkeys": ",".join(keys) or None,
            "nagareactorkind": args.actor_kind or default_actor_kind(),
            "nagareactor": args.actor or default_actor(),
        },
    )
    where = f"{args.flag} em {args.env}"
    label = f"flag {where} {FEATURE_LABEL[args.state]}"
    if args.state == "partial" and percentage is not None:
        label += f" ({percentage:g}%)"
    if not args.dry_run and not args.json:
        out(f"cartões: {', '.join(keys) if keys else 'nenhum'}")
    return report(args, send(args, [event], batch=False), {event["id"]: label})


SEVERITIES = ["critical", "high", "medium", "low", "info"]
NATIVE_TOOLS = [
    "pagerduty",
    "opsgenie",
    "sentry",
    "alertmanager",
    "dependabot",
    "snyk",
    "trivy",
    "codeql",
    "github",
    "gitlab",
    "azure_devops",
    "bitbucket",
    "jenkins",
    "argocd",
    "flux",
    "tekton",
    "spinnaker",
    "launchdarkly",
    "unleash",
    "openfeature",
]


def _keys_arg(value: str | None) -> list[str]:
    keys = [k.strip().upper() for k in (value or "").split(",") if k.strip()]
    bad = [k for k in keys if not CARD_KEY.fullmatch(k)]
    if bad:
        raise CliError(f"chave de cartão inválida: {', '.join(bad)}")
    return keys


def cmd_incident(args: argparse.Namespace) -> int:
    """Um incidente aberto (``detected``) ou resolvido (``resolved``) (F4, NGK-136, DVO-14):
    no Nagare vira um cartão de demanda de falha ligado ao deploy ativo no ambiente."""
    keys = _keys_arg(args.cards)
    when = time_arg(args.time)
    source = args.source or os.environ.get("NAGARE_SOURCE") or "nagare-cli/incident"
    event_id = args.event_id
    if not event_id and when:
        event_id = f"{source}/{args.id}/{args.state}/{when}"
    event = cloudevent(
        type_=T_INCIDENT.format(args.state),
        source=source,
        subject_id=args.id,
        subject_type="incident",
        content={
            "title": args.title,
            "description": args.description,
            "environment": {"id": args.env} if args.env else None,
            "service": {"id": args.service} if args.service else None,
            "severity": args.severity,
            "url": args.url_link,
        },
        time=when,
        event_id=event_id,
        extensions={
            "nagarecardkeys": ",".join(keys) or None,
            "nagareactorkind": args.actor_kind or default_actor_kind(),
            "nagareactor": args.actor or default_actor(),
        },
    )
    estado = "aberto" if args.state == "detected" else "resolvido"
    label = f"incidente {args.id} {estado}"
    return report(args, send(args, [event], batch=False), {event["id"]: label})


def cmd_vulnerability(args: argparse.Namespace) -> int:
    """Um achado de segurança (F4, NGK-136, DVO-15): ``found``, ``fixed`` ou ``dismissed``.
    O mesmo CVE no mesmo pacote e repositório é um achado só, venha de que ferramenta vier;
    sem CVE, a regra e o arquivo (achado de código)."""
    if not (args.id or args.rule):
        raise CliError("informe --id (CVE, GHSA ou o id da ferramenta) ou --rule")
    when = time_arg(args.time)
    source = args.source or os.environ.get("NAGARE_SOURCE") or f"nagare-cli/{args.scanner}"
    what = args.id or f"{args.rule}:{args.file or ''}"
    subject = f"{args.repo_name or ''}|{args.package or ''}|{what}"
    event_id = args.event_id
    if not event_id and when:
        event_id = f"{source}/{subject}/{args.state}/{when}"
    event = cloudevent(
        type_=T_VULNERABILITY.format(args.state),
        source=source,
        subject_id=subject,
        subject_type="vulnerability",
        content={
            "title": args.title,
            "repository": {"id": args.repo_name} if args.repo_name else None,
            "identifier": args.id,
            "package": args.package,
            "package_version": args.package_version,
            "fixed_version": args.fixed_version,
            "rule": args.rule,
            "file": args.file,
            "severity": args.severity,
            "url": args.url_link,
            "scanner": args.scanner,
        },
        time=when,
        event_id=event_id,
        extensions={"nagarecardkeys": ",".join(_keys_arg(args.cards)) or None},
    )
    estado = {"found": "achado", "fixed": "corrigido", "dismissed": "descartado"}[args.state]
    label = f"{what} {estado}"
    return report(args, send(args, [event], batch=False), {event["id"]: label})


def cmd_native(args: argparse.Namespace) -> int:
    """O corpo nativo de uma ferramenta (um relatório do Trivy, o JSON de um webhook)
    dentro de um CloudEvent ``dev.nagare.ext.native``: o Nagare o traduz com o mesmo
    tradutor do webhook. Serve a quem não alcança o Nagare pelo webhook da ferramenta."""
    try:
        raw = sys.stdin.read() if args.file == "-" else Path(args.file).read_text(encoding="utf-8")
        body = json.loads(raw)
    except OSError as exc:
        raise CliError(f"não consegui ler {args.file}: {exc}") from None
    except ValueError as exc:
        raise CliError(f"{args.file} não é JSON: {exc}") from None
    headers: dict[str, str] = {}
    for item in args.header or []:
        name, sep, value = item.partition(":")
        if not sep or not name.strip():
            raise CliError(f"--header deve ser Nome:valor (veio {item!r})")
        headers[name.strip()] = value.strip()
    if args.repo_name:
        headers.setdefault("X-Nagare-Repository", args.repo_name)
    source = args.source or os.environ.get("NAGARE_SOURCE") or f"nagare-cli/{args.tool}"
    event = {
        "specversion": SPECVERSION,
        "id": str(uuid.uuid4()),
        "source": source,
        "type": T_NATIVE,
        "time": utc(),
        "datacontenttype": "application/json",
        "nagarenative": args.tool,
        "data": {"headers": headers, "body": body},
    }
    results = send(args, [event], batch=False)
    return report(args, results, {})


def cmd_notes(args: argparse.Namespace) -> int:
    """As notas de versão de um deploy (F3, NGK-135): o deploy pelo id, ou o último bom do
    ambiente (``--env``). Imprime o Markdown (ou o JSON) ou grava em ``--out``."""
    if bool(args.deployment) == bool(args.env):
        raise CliError("informe --deployment <id> ou --env <ambiente> (um dos dois)")
    api = make_api(args)
    assert api is not None
    deployment = args.deployment
    if not deployment:
        params = {"environment": args.env, "result": "success", "limit": "1"}
        listing = api.call("GET", "/deployments", params=params)
        items = listing.get("items") if isinstance(listing, dict) else None
        first = items[0] if isinstance(items, list) and items else None
        if not isinstance(first, dict) or not first.get("id"):
            raise CliError(f"nenhum deploy bom em {args.env}")
        deployment = str(first["id"])
    path = f"/deployments/{urllib.parse.quote(deployment, safe='')}/release-notes"
    notes = api.call("GET", path)
    if args.json or args.format == "json":
        text = json.dumps(notes, indent=2, ensure_ascii=False)
    else:
        text = str((notes or {}).get("markdown") or "") if isinstance(notes, dict) else ""
        if not text:
            raise CliError(f"o deploy {deployment} veio sem notas em Markdown")
    if args.out:
        try:
            with open(args.out, "w", encoding="utf-8", newline="\n") as fh:
                fh.write(text.rstrip("\n") + "\n")
        except OSError as exc:
            raise CliError(f"não consegui gravar {args.out}: {exc}") from None
        out(f"notas do deploy {deployment} gravadas em {args.out}")
        return 0
    out(text.rstrip("\n"))
    return 0


def _fmt_days(value: Any) -> str:
    try:
        return f"{float(value):.1f}".replace(".", ",")
    except (TypeError, ValueError):
        return "?"


def cmd_readiness(args: argparse.Namespace) -> int:
    keys = [k.strip().upper() for raw in args.cards for k in raw.split(",") if k.strip()]
    if not keys and not args.deployment:
        raise CliError("informe as chaves dos cartões (NGK-1 NGK-2) ou --deployment")
    params = {"deployment": args.deployment} if args.deployment else {"cards": ",".join(keys)}
    api = make_api(args)
    assert api is not None
    response = api.call("GET", "/readiness", params=params)
    ready = bool(isinstance(response, dict) and response.get("ready"))
    if args.json:
        out(json.dumps(response, indent=2, ensure_ascii=False))
        return 0 if ready else 1
    out(f"Pronto para publicar: {'sim' if ready else 'não'}")
    for card in response.get("cards") or []:
        line = [str(card.get("key")), str(card.get("column") or "-")]
        line.append("aceito" if card.get("accepted") else "não aceito")
        if card.get("blocked"):
            line.append("bloqueado")
        if card.get("open_rework"):
            line.append(f"{card['open_rework']} devolução aberta")
        if card.get("linked_incidents"):
            line.append(f"{card['linked_incidents']} incidente")
        sle = card.get("sle") or {}
        if sle.get("sle_days") is not None:
            text = f"SLE {_fmt_days(sle.get('age_days'))} de {sle['sle_days']} dias"
            line.append(text + (" (estourado)" if sle.get("breached") else ""))
        out("  " + " · ".join(line))
    reasons = response.get("reasons") or []
    if reasons:
        out("Motivos:")
        for reason in reasons:
            out(f"  - {reason}")
    return 0 if ready else 1


# ---------------------------------------------------------------------------
# pr-status (F2, NGK-134, DVO-05): o fluxo do cartão dentro do PR. Sempre neutro: nunca
# reprova o PR e sai com 0 mesmo quando algo falha (só avisa no stderr).
# ---------------------------------------------------------------------------

PR_MARKER = "<!-- nagare:pr-status -->"
CLASS_LABEL = {
    "expedite": "Urgente",
    "standard": "Padrão",
    "fixed_date": "Data fixa",
    "intangible": "Intangível",
}
LEVEL_LABEL = {
    "on_track": "no prazo",
    "watch": "atenção",
    "at_risk": "em risco",
    "breached": "estourado",
    "met": "cumprido",
    "unknown": "sem SLE",
    "not_committed": "não comprometido",
}
WAIT_LABEL = {
    "pipeline": "pipeline vermelho",
    "review": "PR sem revisão",
    "approval": "aprovação pendente",
    "dependency": "dependência",
}


def detect_provider() -> str | None:
    if os.environ.get("GITHUB_ACTIONS") == "true":
        return "github"
    if os.environ.get("GITLAB_CI"):
        return "gitlab"
    if os.environ.get("TF_BUILD"):
        return "azure"
    if os.environ.get("BITBUCKET_BUILD_NUMBER"):
        return "bitbucket"
    return None


def _github_event() -> dict[str, Any]:
    path = os.environ.get("GITHUB_EVENT_PATH")
    if not path:
        return {}
    try:
        return json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def pr_context(args: argparse.Namespace, provider: str | None) -> dict[str, Any]:
    """Número, título, branch, commit e repositório do PR: dos argumentos ou do CI."""
    env = os.environ.get
    ctx: dict[str, Any] = {"number": None, "title": "", "body": "", "branch": "", "sha": None}
    if provider == "github":
        pr = _github_event().get("pull_request") or {}
        ref = env("GITHUB_REF") or ""
        match = re.match(r"refs/pull/(\d+)/", ref)
        ctx.update(
            number=pr.get("number") or (match.group(1) if match else None),
            title=pr.get("title") or "",
            body=pr.get("body") or "",
            branch=(pr.get("head") or {}).get("ref") or env("GITHUB_HEAD_REF") or "",
            sha=(pr.get("head") or {}).get("sha") or env("GITHUB_SHA"),
            repo=env("GITHUB_REPOSITORY"),
        )
    elif provider == "gitlab":
        ctx.update(
            number=env("CI_MERGE_REQUEST_IID"),
            title=env("CI_MERGE_REQUEST_TITLE") or "",
            body=env("CI_MERGE_REQUEST_DESCRIPTION") or "",
            branch=env("CI_MERGE_REQUEST_SOURCE_BRANCH_NAME") or env("CI_COMMIT_REF_NAME") or "",
            sha=env("CI_COMMIT_SHA"),
            repo=env("CI_PROJECT_ID"),
        )
    elif provider == "azure":
        source = env("SYSTEM_PULLREQUEST_SOURCEBRANCH") or env("BUILD_SOURCEBRANCH") or ""
        ctx.update(
            number=env("SYSTEM_PULLREQUEST_PULLREQUESTID"),
            branch=source.removeprefix("refs/heads/"),
            sha=env("SYSTEM_PULLREQUEST_SOURCECOMMITID") or env("BUILD_SOURCEVERSION"),
            repo=env("BUILD_REPOSITORY_ID"),
        )
    elif provider == "bitbucket":
        workspace, slug = env("BITBUCKET_WORKSPACE"), env("BITBUCKET_REPO_SLUG")
        ctx.update(
            number=env("BITBUCKET_PR_ID"),
            branch=env("BITBUCKET_BRANCH") or "",
            sha=env("BITBUCKET_COMMIT"),
            repo=f"{workspace}/{slug}" if workspace and slug else None,
        )
    for name in ("number", "title", "branch", "sha"):
        value = getattr(args, f"pr_{name}", None)
        if value:
            ctx[name] = value
    if args.pr_repo:
        ctx["repo"] = args.pr_repo
    return ctx


def pr_card_keys(args: argparse.Namespace, ctx: dict[str, Any]) -> list[str]:
    if args.cards:
        return [k.strip().upper() for k in args.cards.split(",") if k.strip()]
    texts = [ctx.get("branch") or "", ctx.get("title") or "", ctx.get("body") or ""]
    with contextlib.suppress(CliError):
        if is_repo(args.repo):
            texts.append(git(args.repo, "log", "-1", "--format=%B"))
    return card_keys(texts)


def _pct(value: Any) -> str:
    try:
        return str(round(float(value)))
    except (TypeError, ValueError):
        return "?"


def _days(value: Any) -> str:
    return "-" if value is None else f"{_fmt_days(value)} d"


def pr_markdown(status: dict[str, Any]) -> str:
    """O comentário (ou o resumo do check): uma linha por cartão."""
    lines = [
        PR_MARKER,
        "### Nagare · fluxo do cartão",
        "",
        "| Cartão | Coluna | Classe | Idade | SLE | Bloqueio |",
        "|---|---|---|---|---|---|",
    ]
    for card in status.get("cards") or []:
        if not card.get("found"):
            lines.append(f"| {card.get('key')} | não encontrado | - | - | - | - |")
            continue
        title = str(card.get("title") or "").replace("|", "\\|")
        link = f"[{card['key']}]({card['url']})" if card.get("url") else card["key"]
        sle = "-"
        if card.get("sle_days") is not None and card.get("sle_pct") is not None:
            level = LEVEL_LABEL.get(card.get("sle_level"), card.get("sle_level"))
            sle = f"{_pct(card['sle_pct'])}% de {card['sle_days']} d ({level})"
        elif card.get("sle_level"):
            sle = LEVEL_LABEL.get(card["sle_level"], card["sle_level"])
        blocked = "-"
        blocker = card.get("blocker")
        if blocker:
            reason = str(blocker.get("reason") or "").replace("|", "\\|")
            blocked = f"bloqueado: {reason}" + (" (automático)" if blocker.get("automatic") else "")
        waits = [
            WAIT_LABEL.get(w.get("kind"), w.get("kind"))
            for w in card.get("waits") or []
            if not (blocker and blocker.get("automatic"))
        ]
        if waits and not blocker:
            blocked = "esperando: " + ", ".join(waits)
        lines.append(
            f"| {link} {title} | {card.get('column') or '-'} | "
            f"{CLASS_LABEL.get(card.get('service_class'), card.get('service_class'))} | "
            f"{_days(card.get('age_days'))} | {sle} | {blocked} |"
        )
    lines += ["", "_Só informa: o Nagare nunca reprova um PR._"]
    return "\n".join(lines)


def pr_summary(status: dict[str, Any]) -> str:
    """Uma linha (a descrição do status check)."""
    parts = []
    for card in status.get("cards") or []:
        if not card.get("found"):
            continue
        bit = f"{card['key']} {card.get('column') or ''}".strip()
        if card.get("sle_pct") is not None:
            bit += f" · SLE {_pct(card['sle_pct'])}%"
        if card.get("blocked"):
            bit += " · bloqueado"
        parts.append(bit)
    return ("; ".join(parts) or "nenhum cartão do Nagare")[:250]


def http_json(method: str, url: str, headers: dict[str, str], body: Any = None) -> Any:
    """Chamada à ferramenta do PR com o token do próprio pipeline."""
    data = None
    headers = {"Accept": "application/json", "User-Agent": f"nagare-cli/{VERSION}", **headers}
    if body is not None:
        data = json.dumps(body, ensure_ascii=False).encode("utf-8")
        headers["Content-Type"] = "application/json"
    request = urllib.request.Request(url, data=data, headers=headers, method=method)
    timeout = float(os.environ.get("NAGARE_TIMEOUT") or 30)
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            raw = response.read()
    except urllib.error.HTTPError as exc:
        with exc:
            raw = exc.read()
        raise CliError(f"HTTP {exc.code} em {method} {url}: {raw[:300]!r}") from None
    except (urllib.error.URLError, TimeoutError) as exc:
        raise CliError(f"não consegui falar com {url} ({exc})") from None
    return json.loads(raw.decode("utf-8")) if raw else {}


def _token(*names: str) -> str:
    for name in names:
        value = os.environ.get(name)
        if value:
            return value
    raise CliError(f"defina {' ou '.join(names)} com o token do pipeline")


def _find(items: Any, text_of: Any) -> Any:
    for item in items if isinstance(items, list) else []:
        if PR_MARKER in str(text_of(item) or ""):
            return item
    return None


def _write_github(ctx: dict[str, Any], mode: str, status: dict[str, Any]) -> str:
    api = (os.environ.get("GITHUB_API_URL") or "https://api.github.com").rstrip("/")
    headers = {
        "Authorization": f"Bearer {_token('GITHUB_TOKEN', 'GH_TOKEN')}",
        "Accept": "application/vnd.github+json",
    }
    repo = ctx.get("repo")
    if not repo:
        raise CliError("sem o repositório (GITHUB_REPOSITORY ou --repo-name)")
    if mode == "check":
        if not ctx.get("sha"):
            raise CliError("sem o commit do PR (--sha)")
        body = {
            "name": "Nagare",
            "head_sha": ctx["sha"],
            "status": "completed",
            "conclusion": "neutral",
            "output": {"title": pr_summary(status), "summary": pr_markdown(status)},
        }
        http_json("POST", f"{api}/repos/{repo}/check-runs", headers, body)
        return "check neutro"
    number = ctx["number"]
    base = f"{api}/repos/{repo}/issues"
    found = _find(
        http_json("GET", f"{base}/{number}/comments?per_page=100", headers), lambda c: c.get("body")
    )
    text = pr_markdown(status)
    if found:
        http_json("PATCH", f"{base}/comments/{found['id']}", headers, {"body": text})
        return "comentário atualizado"
    http_json("POST", f"{base}/{number}/comments", headers, {"body": text})
    return "comentário criado"


def _write_gitlab(ctx: dict[str, Any], mode: str, status: dict[str, Any]) -> str:
    api = (os.environ.get("CI_API_V4_URL") or "https://gitlab.com/api/v4").rstrip("/")
    headers = {"PRIVATE-TOKEN": _token("GITLAB_TOKEN", "NAGARE_GITLAB_TOKEN")}
    project = urllib.parse.quote(str(ctx.get("repo") or ""), safe="")
    if not project:
        raise CliError("sem o projeto (CI_PROJECT_ID ou --repo-name)")
    if mode == "check":
        if not ctx.get("sha"):
            raise CliError("sem o commit do MR (--sha)")
        body = {"state": "success", "name": "Nagare", "description": pr_summary(status)}
        http_json("POST", f"{api}/projects/{project}/statuses/{ctx['sha']}", headers, body)
        return "status informativo"
    base = f"{api}/projects/{project}/merge_requests/{ctx['number']}/notes"
    found = _find(http_json("GET", f"{base}?per_page=100", headers), lambda n: n.get("body"))
    text = pr_markdown(status)
    if found:
        http_json("PUT", f"{base}/{found['id']}", headers, {"body": text})
        return "comentário atualizado"
    http_json("POST", base, headers, {"body": text})
    return "comentário criado"


def _write_azure(ctx: dict[str, Any], mode: str, status: dict[str, Any]) -> str:
    collection = (os.environ.get("SYSTEM_COLLECTIONURI") or "").rstrip("/")
    project = urllib.parse.quote(os.environ.get("SYSTEM_TEAMPROJECT") or "", safe="")
    if not (collection and project and ctx.get("repo")):
        raise CliError("sem SYSTEM_COLLECTIONURI, SYSTEM_TEAMPROJECT ou o repositório")
    headers = {"Authorization": f"Bearer {_token('SYSTEM_ACCESSTOKEN')}"}
    base = (
        f"{collection}/{project}/_apis/git/repositories/{ctx['repo']}/pullRequests/{ctx['number']}"
    )
    version = "api-version=7.1"
    if mode == "check":
        body = {
            "state": "notApplicable",
            "description": pr_summary(status),
            "context": {"name": "nagare", "genre": "nagare"},
        }
        http_json("POST", f"{base}/statuses?{version}", headers, body)
        return "status informativo"
    threads = http_json("GET", f"{base}/threads?{version}", headers)
    found = None
    for thread in (threads or {}).get("value") or []:
        comment = (thread.get("comments") or [{}])[0]
        if PR_MARKER in str(comment.get("content") or ""):
            found = (thread["id"], comment.get("id") or 1)
            break
    text = pr_markdown(status)
    if found:
        url = f"{base}/threads/{found[0]}/comments/{found[1]}?{version}"
        http_json("PATCH", url, headers, {"content": text})
        return "comentário atualizado"
    body = {
        "comments": [{"parentCommentId": 0, "content": text, "commentType": 1}],
        "status": "closed",
    }
    http_json("POST", f"{base}/threads?{version}", headers, body)
    return "comentário criado"


def _write_bitbucket(ctx: dict[str, Any], mode: str, status: dict[str, Any]) -> str:
    api = (os.environ.get("NAGARE_BITBUCKET_API") or "https://api.bitbucket.org/2.0").rstrip("/")
    headers = {"Authorization": f"Bearer {_token('BITBUCKET_TOKEN', 'NAGARE_BITBUCKET_TOKEN')}"}
    repo = ctx.get("repo")
    if not repo:
        raise CliError("sem BITBUCKET_WORKSPACE/BITBUCKET_REPO_SLUG ou --repo-name")
    if mode == "check":
        if not ctx.get("sha"):
            raise CliError("sem o commit do PR (--sha)")
        body = {
            "key": "NAGARE",
            "state": "SUCCESSFUL",
            "name": "Nagare",
            "description": pr_summary(status),
            "url": next(
                (c["url"] for c in status.get("cards") or [] if c.get("url")),
                "https://nagare.app",
            ),
        }
        http_json(
            "POST", f"{api}/repositories/{repo}/commit/{ctx['sha']}/statuses/build", headers, body
        )
        return "status informativo"
    base = f"{api}/repositories/{repo}/pullrequests/{ctx['number']}/comments"
    page = http_json("GET", f"{base}?pagelen=100", headers)
    found = _find((page or {}).get("values"), lambda c: (c.get("content") or {}).get("raw"))
    text = pr_markdown(status)
    if found:
        http_json("PUT", f"{base}/{found['id']}", headers, {"content": {"raw": text}})
        return "comentário atualizado"
    http_json("POST", base, headers, {"content": {"raw": text}})
    return "comentário criado"


PR_WRITERS = {
    "github": _write_github,
    "gitlab": _write_gitlab,
    "azure": _write_azure,
    "bitbucket": _write_bitbucket,
}


def cmd_pr_status(args: argparse.Namespace) -> int:
    """Escreve no PR a idade, o % do SLE, a classe e o bloqueio dos cartões. Sai com 0
    sempre (o passo é informativo: nunca reprova o PR); problemas viram aviso."""
    provider = None if args.provider == "auto" else args.provider
    provider = provider or detect_provider()
    ctx = pr_context(args, provider)
    keys = pr_card_keys(args, ctx)
    if not keys:
        warn("nenhuma chave de cartão no branch, no título ou no último commit; nada a escrever")
        return 0
    try:
        api = make_api(args)
        assert api is not None
        status = api.call("GET", "/pr-status", params={"cards": ",".join(keys)})
    except CliError as exc:
        warn(f"o Nagare não respondeu ({exc}); o PR segue sem o status")
        return 0
    if args.json:
        out(json.dumps(status, indent=2, ensure_ascii=False))
        return 0
    mode = args.mode
    if mode == "stdout" or provider is None:
        if provider is None and mode != "stdout":
            warn("não reconheci o CI (GitHub, GitLab, Azure, Bitbucket); imprimindo o status")
        out(pr_markdown(status))
        return 0
    if mode == "comment" and not ctx.get("number"):
        warn("não é um PR (sem o número); nada a comentar")
        return 0
    try:
        done = PR_WRITERS[provider](ctx, mode, status)
    except (CliError, KeyError, ValueError) as exc:
        warn(f"não consegui escrever no PR ({exc})")
        return 0
    out(f"pr-status: {done} ({', '.join(keys)})")
    return 0


# ---------------------------------------------------------------------------
# linha de comando
# ---------------------------------------------------------------------------


def build_parser() -> argparse.ArgumentParser:
    common = argparse.ArgumentParser(add_help=False)
    common.add_argument("--api-url", dest="url", help="base da API (padrão: NAGARE_URL)")
    common.add_argument("--token", help="token da integração (padrão: NAGARE_TOKEN)")
    common.add_argument("--insecure", action="store_true", help="não confere o certificado")
    common.add_argument("--timeout", type=float, help="segundos por chamada (padrão 30)")
    common.add_argument("--json", action="store_true", help="imprime a resposta crua da API")

    event_common = argparse.ArgumentParser(add_help=False, parents=[common])
    event_common.add_argument("--dry-run", action="store_true", help="imprime o JSON sem mandar")
    event_common.add_argument("--source", help="source do CloudEvent (padrão: NAGARE_SOURCE)")

    actor = argparse.ArgumentParser(add_help=False)
    actor.add_argument("--actor", help="quem fez (padrão: NAGARE_ACTOR, o login do CI ou o git)")
    actor.add_argument(
        "--actor-kind",
        choices=["human", "agent", "bot"],
        help="padrão: agent no Claude Code, bot num CI, senão human",
    )

    parser = argparse.ArgumentParser(
        prog="nagare",
        description="Manda os eventos da esteira ao Nagare Kanban e consulta a prontidão.",
    )
    parser.add_argument("--version", action="version", version=f"nagare-cli {VERSION}")
    commands = parser.add_subparsers(dest="command", required=True)

    event = commands.add_parser("event", help="manda um evento")
    kinds = event.add_subparsers(dest="kind", required=True)

    p_git = kinds.add_parser(
        "git", parents=[event_common], help="um change.merged por commit novo da branch"
    )
    p_git.add_argument("--since", help="sha a partir do qual mandar (exclusivo)")
    p_git.add_argument("--branch", default="main", help="branch principal (padrão: main)")
    p_git.add_argument("--repo", default=".", help="pasta do repositório (padrão: a atual)")
    p_git.set_defaults(func=cmd_git)

    p_deploy = kinds.add_parser(
        "deploy", parents=[event_common, actor], help="deploy (ou volta) num ambiente"
    )
    p_deploy.add_argument("--env", required=True, help="chave do ambiente (ex.: hml)")
    p_deploy.add_argument("--version", dest="version", help="versão implantada")
    p_deploy.add_argument("--service", help="serviço (padrão: o nome do repositório)")
    p_deploy.add_argument(
        "--result", choices=["success", "failure", "rolledback"], default="success"
    )
    p_deploy.add_argument(
        "--cards", help="'auto' (do git log desde o último deploy) ou NGK-1,NGK-2"
    )
    p_deploy.add_argument("--since", help="com --cards auto: sha do deploy anterior")
    p_deploy.add_argument(
        "--commit", help="commit implantado (padrão: HEAD), para carregar o histórico"
    )
    p_deploy.add_argument("--url", dest="url_link", help="link do deploy")
    p_deploy.add_argument("--repo", default=".", help="pasta do repositório (padrão: a atual)")
    p_deploy.add_argument(
        "--time", help="quando foi (ISO 8601), para carregar o histórico (padrão: agora)"
    )
    p_deploy.add_argument(
        "--event-id",
        help="id do evento, para recarregar sem duplicar (padrão com --time: fixo pela data)",
    )
    p_deploy.set_defaults(func=cmd_deploy)

    p_feature = kinds.add_parser(
        "feature",
        parents=[event_common, actor],
        help="liberação ao cliente por feature flag (released, partial, rolledback)",
    )
    p_feature.add_argument("--flag", required=True, help="chave da flag (ex.: ngk-12-checkout)")
    p_feature.add_argument("--env", required=True, help="ambiente da ferramenta (ex.: prod)")
    p_feature.add_argument(
        "--state",
        choices=["released", "partial", "rolledback"],
        required=True,
        help="released: a todos ou a um público; partial: só uma parte; rolledback: desligada",
    )
    p_feature.add_argument(
        "--percentage", type=float, help="parte (0-100) que recebe a flag ligada"
    )
    p_feature.add_argument(
        "--audience", action="store_true", help="ligada para um público (regra ou segmento)"
    )
    p_feature.add_argument(
        "--cards", help="NGK-1,NGK-2 ou 'auto' (padrão: as chaves na flag e no título)"
    )
    p_feature.add_argument("--title", help="nome da flag ou da funcionalidade")
    p_feature.add_argument("--url", dest="url_link", help="link da flag na ferramenta")
    p_feature.add_argument("--time", help="quando foi (ISO 8601; padrão: agora)")
    p_feature.add_argument("--event-id", help="id do evento (padrão com --time: fixo pela data)")
    p_feature.add_argument(
        "--provider",
        default="openfeature",
        help="a ferramenta (padrão: openfeature; ex.: flagd, launchdarkly, unleash)",
    )
    p_feature.set_defaults(func=cmd_feature)

    p_pipe = kinds.add_parser(
        "pipeline", parents=[event_common, actor], help="pipelinerun.started / finished"
    )
    p_pipe.add_argument("--name", required=True, help="nome da esteira")
    p_pipe.add_argument("--status", choices=["started", "finished"], required=True)
    p_pipe.add_argument("--outcome", choices=["success", "failure", "error", "cancel"])
    p_pipe.add_argument("--url", dest="url_link", help="link da execução")
    p_pipe.add_argument("--branch", help="branch (padrão: a atual)")
    p_pipe.add_argument("--run-id", help="id da execução (padrão: o do CI)")
    p_pipe.add_argument("--repo", default=".", help="pasta do repositório (padrão: a atual)")
    p_pipe.set_defaults(func=cmd_pipeline)

    p_inc = kinds.add_parser(
        "incident",
        parents=[event_common, actor],
        help="incidente aberto ou resolvido (vira cartão de falha, F4)",
    )
    p_inc.add_argument("--id", required=True, help="id do incidente na ferramenta")
    p_inc.add_argument("--state", choices=["detected", "resolved"], required=True)
    p_inc.add_argument("--title", help="título do incidente")
    p_inc.add_argument("--description", help="descrição")
    p_inc.add_argument("--env", help="chave do ambiente (ex.: prod)")
    p_inc.add_argument("--service", help="serviço afetado")
    p_inc.add_argument(
        "--severity", help=f"{', '.join(SEVERITIES)} (ou P1-P5, SEV1-SEV5; padrão: high)"
    )
    p_inc.add_argument("--cards", help="NGK-1,NGK-2: mudanças a ligar além das do deploy")
    p_inc.add_argument("--url", dest="url_link", help="link do incidente")
    p_inc.add_argument("--time", help="quando foi (ISO 8601; padrão: agora)")
    p_inc.add_argument("--event-id", help="id do evento (padrão com --time: fixo pela data)")
    p_inc.set_defaults(func=cmd_incident)

    p_vul = kinds.add_parser(
        "vulnerability",
        parents=[event_common],
        help="achado de segurança achado, corrigido ou descartado (vira cartão, F4)",
    )
    p_vul.add_argument("--state", choices=["found", "fixed", "dismissed"], required=True)
    p_vul.add_argument("--id", help="CVE, GHSA ou o id da ferramenta")
    p_vul.add_argument("--package", help="pacote")
    p_vul.add_argument("--package-version", help="versão instalada")
    p_vul.add_argument("--fixed-version", help="versão que corrige")
    p_vul.add_argument("--repo-name", help="dono/repo (decide o projeto)")
    p_vul.add_argument("--rule", help="regra (achado de código, sem CVE)")
    p_vul.add_argument("--file", help="arquivo")
    p_vul.add_argument("--severity", help=f"{', '.join(SEVERITIES)} (padrão: medium)")
    p_vul.add_argument("--title", help="título")
    p_vul.add_argument("--scanner", default="cli", help="a ferramenta (padrão: cli)")
    p_vul.add_argument("--cards", help="NGK-1,NGK-2: cartões a ligar")
    p_vul.add_argument("--url", dest="url_link", help="link do achado")
    p_vul.add_argument("--time", help="quando foi (ISO 8601; padrão: agora)")
    p_vul.add_argument("--event-id", help="id do evento (padrão com --time: fixo pela data)")
    p_vul.set_defaults(func=cmd_vulnerability)

    p_nat = kinds.add_parser(
        "native",
        parents=[event_common],
        help="o JSON nativo de uma ferramenta (relatório do Trivy, webhook), traduzido no Nagare",
    )
    p_nat.add_argument("--tool", choices=NATIVE_TOOLS, required=True, help="a ferramenta")
    p_nat.add_argument("--file", required=True, help="arquivo JSON (- = stdin)")
    p_nat.add_argument(
        "--header",
        action="append",
        help="cabeçalho do webhook, Nome:valor (ex.: X-GitHub-Event:dependabot_alert)",
    )
    p_nat.add_argument("--repo-name", help="dono/repo do relatório (vira X-Nagare-Repository)")
    p_nat.set_defaults(func=cmd_native)

    p_send = kinds.add_parser("send", parents=[event_common], help="manda um CloudEvent pronto")
    p_send.add_argument("--file", required=True, help="arquivo JSON (objeto ou lista; - = stdin)")
    p_send.set_defaults(func=cmd_send)

    p_ready = commands.add_parser(
        "readiness", parents=[common], help="os cartões estão prontos? (0 sim, 1 não)"
    )
    p_ready.add_argument("cards", nargs="*", help="chaves: NGK-1 NGK-2 (ou NGK-1,NGK-2)")
    p_ready.add_argument("--deployment", help="id de um deploy em vez das chaves")
    p_ready.set_defaults(func=cmd_readiness)

    p_notes = commands.add_parser(
        "notes", parents=[common], help="as notas de versão de um deploy (Markdown ou JSON)"
    )
    p_notes.add_argument("--deployment", help="id do deploy")
    p_notes.add_argument("--env", help="ou o último deploy bom deste ambiente (ex.: prod)")
    p_notes.add_argument(
        "--format", choices=["markdown", "json"], default="markdown", help="padrão: markdown"
    )
    p_notes.add_argument("--out", help="grava num arquivo em vez de imprimir")
    p_notes.set_defaults(func=cmd_notes)

    p_pr = commands.add_parser(
        "pr-status",
        parents=[common],
        help="escreve no PR o fluxo dos cartões (sempre neutro: nunca reprova)",
    )
    p_pr.add_argument("--cards", help="NGK-1,NGK-2 (padrão: do branch, do título e do commit)")
    p_pr.add_argument(
        "--modo",
        dest="mode",
        choices=["comment", "check", "stdout"],
        default="comment",
        help="comment (padrão: um comentário único), check (status informativo) ou stdout",
    )
    p_pr.add_argument(
        "--provedor",
        dest="provider",
        choices=["auto", "github", "gitlab", "azure", "bitbucket"],
        default="auto",
        help="a ferramenta do PR (padrão: a do CI em que roda)",
    )
    p_pr.add_argument("--pr", dest="pr_number", help="número do PR (padrão: o do CI)")
    p_pr.add_argument("--titulo", dest="pr_title", help="título do PR (padrão: o do CI)")
    p_pr.add_argument("--branch", dest="pr_branch", help="branch do PR (padrão: a do CI)")
    p_pr.add_argument("--sha", dest="pr_sha", help="commit do PR, para --modo check")
    p_pr.add_argument(
        "--repo-name", dest="pr_repo", help="dono/repo, id do projeto ou do repositório"
    )
    p_pr.add_argument("--repo", default=".", help="pasta do repositório (padrão: a atual)")
    p_pr.set_defaults(func=cmd_pr_status)
    return parser


def main(argv: list[str] | None = None) -> int:
    for stream in (sys.stdout, sys.stderr):
        reconfigure = getattr(stream, "reconfigure", None)
        if reconfigure is not None:
            with contextlib.suppress(ValueError, OSError):
                reconfigure(encoding="utf-8")
    args = build_parser().parse_args(argv)
    if not hasattr(args, "dry_run"):
        args.dry_run = False
    try:
        return args.func(args)
    except CliError as exc:
        print(f"erro: {exc}", file=sys.stderr, flush=True)
        return 2


if __name__ == "__main__":
    sys.exit(main())
