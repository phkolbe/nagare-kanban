#!/usr/bin/env python
"""nagare-relay: a ponte entre a rede de quem integra e o Nagare Kanban.

F1b da integração DevOps (NGK-141, plano ``plano-integracao-devops.md`` §4.8, DV8). Roda
**dentro** da rede (imagem Docker ``nagare-devops`` ou este arquivo, com a biblioteca
padrão do Python 3.10+) e tem dois modos, que podem rodar juntos:

``receber``  um servidor HTTP local recebe webhooks de quem não alcança o Nagare
             (Jenkins pelo Notification plugin, Alertmanager, ou CloudEvents prontos) e,
             em ``/hooks/<ferramenta>``, o JSON nativo de qualquer ferramenta que o Nagare
             traduz (PagerDuty, Opsgenie, Sentry, Dependabot, Snyk, Trivy, CodeQL…, F4);
``ler``      consulta as APIs do GitHub e do GitLab (PRs/MRs, esteiras e deploys) com o
             token **guardado no relay**: o Nagare nunca recebe nem guarda esse token;
             e lê os arquivos de flags do flagd (OpenFeature, F3/NGK-135) para mandar a
             liberação ao cliente por feature flag.

Tudo vira CloudEvent (tipo CDEvents) numa **fila em disco**; um laço manda a fila ao
``POST /events`` do Nagare em lotes, com reenvio e espera crescente quando o Nagare cai.
A única conexão de saída para o Nagare é HTTPS (``http://`` só no loopback, para teste).
O id de cada evento é fixo (``github/dono/repo/pr/12/merged``), e o Nagare descarta o
repetido: reenviar é sempre seguro.

Configuração: um JSON sem segredos (``--config``) e o ambiente. Segredos só no ambiente:
``NAGARE_TOKEN`` (o token ``ngi_…`` da integração), ``RELAY_INBOUND_TOKEN`` (quem manda
webhook ao relay), ``GITHUB_TOKEN`` e ``GITLAB_TOKEN``. Veja ``devops/relay/README.md``.

Comandos: ``run`` (tudo, até SIGTERM), ``flush`` (manda a fila e sai), ``poll`` (uma
leitura e um envio), ``status`` e ``check``. Saída 0 ok, 1 fila não esvaziou, 2 erro.
"""

# O arquivo roda no Python 3.10 da imagem e dos agentes: ``datetime.UTC`` só existe no 3.11.
# ruff: noqa: UP017

from __future__ import annotations

import argparse
import contextlib
import hmac
import ipaddress
import json
import logging
import os
import random
import re
import signal
import ssl
import sys
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
import uuid
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any, ClassVar

VERSION = "0.2.0"
SPECVERSION = "1.0"
CDEVENTS_VERSION = "0.4.1"
BATCH_MAX = 100
BODY_MAX = 1_000_000
BACKOFF_MAX_EXPONENT = 30
CT_BATCH = "application/cloudevents-batch+json"
CARD_KEY = re.compile(r"\b[A-Z][A-Z0-9]{1,9}-\d+\b")

T_CHANGE = "dev.cdevents.change.{}.0.2.0"
T_PIPELINE = "dev.cdevents.pipelinerun.{}.0.2.0"
T_DEPLOYED = "dev.cdevents.service.deployed.0.2.0"
T_INCIDENT = "dev.cdevents.incident.{}.0.1.0"
T_FEATURE = "dev.nagare.ext.feature.{}.0.2.0"

log = logging.getLogger("nagare-relay")


class RelayError(Exception):
    """Configuração ou uso errado: uma linha no stderr e o código 2."""


class Transient(Exception):
    """O Nagare (ou a ferramenta) não respondeu agora; tentar de novo depois."""

    def __init__(self, message: str, retry_after: float | None = None) -> None:
        super().__init__(message)
        self.retry_after = retry_after


class Permanent(Exception):
    """O Nagare recusou o lote (4xx): reenviar igual não adianta."""

    def __init__(self, status: int, message: str) -> None:
        super().__init__(message)
        self.status = status


class QueueFull(Exception):
    """A fila chegou ao limite (``max_queue``)."""


# ---------------------------------------------------------------------------
# tempo
# ---------------------------------------------------------------------------


def utc_now() -> datetime:
    return datetime.now(timezone.utc)


def iso(moment: datetime) -> str:
    return moment.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def parse_time(value: Any) -> datetime | None:
    """ISO 8601 das APIs (``Z`` e milissegundos inclusive) → UTC; inválido → ``None``."""
    if not isinstance(value, str) or not value:
        return None
    text = value.strip().replace("Z", "+00:00").replace("z", "+00:00")
    match = re.match(r"^(.*T\d\d:\d\d:\d\d)(\.\d+)?(.*)$", text)
    if match:
        frac = (match.group(2) or "")[:7].ljust(7, "0") if match.group(2) else ""
        text = f"{match.group(1)}{frac}{match.group(3)}"
    try:
        moment = datetime.fromisoformat(text)
    except ValueError:
        return None
    if moment.tzinfo is None:
        moment = moment.replace(tzinfo=timezone.utc)
    return moment.astimezone(timezone.utc)


def later(value: Any, cursor: datetime) -> bool:
    moment = parse_time(value)
    return bool(moment and moment > cursor)


# ---------------------------------------------------------------------------
# configuração
# ---------------------------------------------------------------------------


@dataclass
class ToolConfig:
    kind: str  # github | gitlab
    api_url: str
    token: str
    repos: list[str]
    ca_bundle: str | None = None
    insecure: bool = False


@dataclass
class FlagdConfig:
    """Um arquivo de flags do flagd (o provedor de referência do OpenFeature): o caminho ou
    a URL, e o ambiente que ele representa."""

    location: str
    environment: str
    name: str = ""
    ca_bundle: str | None = None
    insecure: bool = False
    token: str = ""

    def __post_init__(self) -> None:
        self.name = self.name or self.environment


@dataclass
class Config:
    nagare_url: str
    nagare_token: str
    data_dir: Path
    ca_bundle: str | None = None
    insecure: bool = False
    timeout: float = 30.0
    listen: str | None = None
    inbound_token: str = ""
    tools: list[ToolConfig] = field(default_factory=list)
    flagd: list[FlagdConfig] = field(default_factory=list)
    poll_interval: float = 60.0
    send_interval: float = 5.0
    backoff_base: float = 2.0
    backoff_max: float = 300.0
    max_queue: int = 50_000
    backfill_hours: float = 0.0
    source: str = "nagare-relay"

    @property
    def receives(self) -> bool:
        return bool(self.listen)

    @property
    def reads(self) -> bool:
        return any(tool.repos for tool in self.tools) or bool(self.flagd)


def _loopback(host: str | None) -> bool:
    if not host:
        return False
    if host.lower() == "localhost":
        return True
    try:
        return ipaddress.ip_address(host.strip("[]")).is_loopback
    except ValueError:
        return False


def check_nagare_url(url: str) -> str:
    """Só HTTPS para o Nagare; ``http://`` só no loopback (teste local)."""
    parsed = urllib.parse.urlsplit(url)
    if parsed.scheme == "https" and parsed.hostname:
        return url.rstrip("/")
    if parsed.scheme == "http" and _loopback(parsed.hostname):
        return url.rstrip("/")
    raise RelayError(f"NAGARE_URL deve ser https:// (veio {parsed.scheme or '?'}://…)")


def split_listen(listen: str) -> tuple[str, int]:
    host, _, port = listen.rpartition(":")
    if not port.isdigit():
        raise RelayError(f"listen deve ser host:porta (veio {listen!r})")
    return (host.strip("[]") or "0.0.0.0"), int(port)


def _bool(value: Any) -> bool:
    if isinstance(value, bool):
        return value
    return str(value or "").strip().lower() in ("1", "true", "yes", "on", "sim")


def _list(value: Any) -> list[str]:
    if isinstance(value, list):
        return [str(v).strip() for v in value if str(v).strip()]
    return [v.strip() for v in str(value or "").split(",") if v.strip()]


def load_flagd(block: Any, env: dict[str, str]) -> list[FlagdConfig]:
    """``read.flagd`` (lista de ``{environment, path|url, name, token_env, ca_bundle,
    insecure}``) ou ``RELAY_FLAGD`` (``prod=/etc/flagd/flags.json,hml=https://…``)."""
    sources: list[FlagdConfig] = []
    raw = env.get("RELAY_FLAGD")
    if raw:
        for part in _list(raw):
            environment, sep, location = part.partition("=")
            if not sep or not environment.strip() or not location.strip():
                raise RelayError(f"RELAY_FLAGD: use ambiente=caminho_ou_url (veio {part!r})")
            sources.append(FlagdConfig(location=location.strip(), environment=environment.strip()))
        return sources
    if block in (None, [], {}):
        return sources
    if isinstance(block, dict):
        block = [block]
    if not isinstance(block, list):
        raise RelayError("read.flagd deve ser uma lista de {environment, path ou url}")
    for item in block:
        location = str((item or {}).get("path") or (item or {}).get("url") or "").strip()
        environment = str((item or {}).get("environment") or "").strip()
        if not location or not environment:
            raise RelayError("cada read.flagd precisa de environment e de path ou url")
        token = ""
        if item.get("token_env"):
            token = env.get(str(item["token_env"])) or ""
            if not token:
                raise RelayError(
                    f"o flagd de {environment} precisa do token em {item['token_env']}"
                )
        sources.append(
            FlagdConfig(
                location=location,
                environment=environment,
                name=str(item.get("name") or ""),
                ca_bundle=item.get("ca_bundle") or None,
                insecure=_bool(item.get("insecure")),
                token=token,
            )
        )
    return sources


def load_config(path: str | None, env: dict[str, str] | None = None) -> Config:
    """O JSON (sem segredos) com o ambiente por cima; os segredos só do ambiente."""
    env = dict(os.environ if env is None else env)
    data: dict[str, Any] = {}
    if path:
        try:
            data = json.loads(Path(path).read_text(encoding="utf-8"))
        except OSError as exc:
            raise RelayError(f"não consegui ler {path}: {exc}") from None
        except ValueError as exc:
            raise RelayError(f"{path} não é JSON: {exc}") from None
        for secret in ("token", "nagare_token", "inbound_token"):
            if secret in data:
                raise RelayError(f"{path}: {secret} não vai no arquivo; use a variável de ambiente")

    nagare = data.get("nagare") or {}
    receive = data.get("receive") or {}
    read = data.get("read") or {}
    url = env.get("NAGARE_URL") or nagare.get("url") or ""
    token = env.get("NAGARE_TOKEN") or ""
    if not url or not token:
        raise RelayError("defina NAGARE_URL e NAGARE_TOKEN (o token ngi_… da integração)")

    tools: list[ToolConfig] = []
    for kind, default_api, repos_key in (
        ("github", "https://api.github.com", "repos"),
        ("gitlab", "https://gitlab.com/api/v4", "projects"),
    ):
        block = read.get(kind) or {}
        upper = kind.upper()
        repos = _list(env.get(f"RELAY_{upper}_{repos_key.upper()}") or block.get(repos_key))
        if not repos:
            continue
        secret_name = block.get("token_env") or f"{upper}_TOKEN"
        secret = env.get(secret_name) or ""
        # Sem token, só repositório público, no limite da API anônima (NGK-204, DO2):
        # no GitHub, 60 chamadas por hora por IP. O ``check`` mostra a conta. Quem nomeou
        # o token no arquivo (``token_env``) quer ler com ele: a falta é engano e recusa.
        if not secret and block.get("token_env"):
            raise RelayError(f"o modo ler do {kind} precisa do token em {secret_name}")
        tools.append(
            ToolConfig(
                kind=kind,
                api_url=(env.get(f"{upper}_API_URL") or block.get("api_url") or default_api).rstrip(
                    "/"
                ),
                token=secret,
                repos=repos,
                ca_bundle=block.get("ca_bundle") or None,
                insecure=_bool(block.get("insecure")),
            )
        )

    flagd = load_flagd(read.get("flagd"), env)

    listen = env.get("RELAY_LISTEN") or receive.get("listen") or None
    inbound = env.get("RELAY_INBOUND_TOKEN") or ""
    if listen:
        host, _ = split_listen(listen)
        if not inbound and not _loopback(host):
            raise RelayError("quem escuta fora do loopback precisa de RELAY_INBOUND_TOKEN")

    def number(name: str, key: str, block: dict[str, Any], default: float) -> float:
        raw = env.get(name) or block.get(key)
        try:
            return float(raw) if raw not in (None, "") else default
        except (TypeError, ValueError):
            raise RelayError(f"{key} deve ser um número (veio {raw!r})") from None

    return Config(
        nagare_url=check_nagare_url(url),
        nagare_token=token,
        data_dir=Path(env.get("RELAY_DATA") or data.get("data_dir") or "relay-data"),
        ca_bundle=env.get("NAGARE_CA_BUNDLE") or nagare.get("ca_bundle") or None,
        insecure=_bool(env.get("NAGARE_INSECURE") or nagare.get("insecure")),
        timeout=number("NAGARE_TIMEOUT", "timeout", nagare, 30.0),
        listen=listen,
        inbound_token=inbound,
        tools=tools,
        flagd=flagd,
        poll_interval=number("RELAY_POLL_INTERVAL", "interval", read, 60.0),
        send_interval=number("RELAY_SEND_INTERVAL", "send_interval", data, 5.0),
        backoff_base=number("RELAY_BACKOFF_BASE", "backoff_base", data, 2.0),
        backoff_max=number("RELAY_BACKOFF_MAX", "backoff_max", data, 300.0),
        max_queue=int(number("RELAY_MAX_QUEUE", "max_queue", data, 50_000)),
        backfill_hours=number("RELAY_BACKFILL_HOURS", "backfill_hours", read, 0.0),
        source=env.get("RELAY_SOURCE") or data.get("source") or "nagare-relay",
    )


# ---------------------------------------------------------------------------
# fila em disco
# ---------------------------------------------------------------------------


def _write_json(path: Path, payload: Any) -> None:
    """Grava de uma vez (arquivo temporário + rename): a fila nunca vê meio arquivo."""
    tmp = path.with_name(f".{path.name}.{uuid.uuid4().hex[:8]}.tmp")
    with tmp.open("w", encoding="utf-8", newline="\n") as fh:
        json.dump(payload, fh, ensure_ascii=False)
        fh.flush()
        with contextlib.suppress(OSError):
            os.fsync(fh.fileno())
    os.replace(tmp, path)


class DiskQueue:
    """Um arquivo por evento em ``queue/``, na ordem de chegada; os recusados vão para
    ``dead/`` com o motivo, para quem integra olhar."""

    def __init__(self, root: Path, max_items: int = 50_000) -> None:
        self.dir = root / "queue"
        self.dead_dir = root / "dead"
        self.dir.mkdir(parents=True, exist_ok=True)
        self.dead_dir.mkdir(parents=True, exist_ok=True)
        self.max_items = max_items
        self._lock = threading.Lock()
        self._seq = 0

    def size(self) -> int:
        return sum(1 for _ in self.dir.glob("*.json"))

    def dead_size(self) -> int:
        return sum(1 for _ in self.dead_dir.glob("*.json"))

    def put(self, events: list[dict[str, Any]]) -> int:
        if not events:
            return 0
        with self._lock:
            if self.size() + len(events) > self.max_items:
                raise QueueFull(f"a fila chegou a {self.max_items} eventos")
            for event in events:
                self._seq = (self._seq + 1) % 1_000_000
                name = f"{time.time_ns():020d}-{self._seq:06d}-{uuid.uuid4().hex[:8]}.json"
                _write_json(self.dir / name, event)
        return len(events)

    def peek(self, limit: int = BATCH_MAX) -> list[tuple[Path, dict[str, Any]]]:
        items: list[tuple[Path, dict[str, Any]]] = []
        for path in sorted(self.dir.glob("*.json"))[:limit]:
            try:
                event = json.loads(path.read_text(encoding="utf-8"))
            except (OSError, ValueError) as exc:
                self._bury(path, {"raw": _safe_read(path)}, f"arquivo ilegível: {exc}")
                continue
            items.append((path, event))
        return items

    def done(self, path: Path) -> None:
        with contextlib.suppress(FileNotFoundError):
            path.unlink()

    def dead(self, path: Path, event: dict[str, Any], reason: str) -> None:
        self._bury(path, event, reason)

    def _bury(self, path: Path, event: Any, reason: str) -> None:
        _write_json(
            self.dead_dir / path.name, {"reason": reason, "at": iso(utc_now()), "event": event}
        )
        with contextlib.suppress(FileNotFoundError):
            path.unlink()


def _safe_read(path: Path) -> str:
    try:
        return path.read_text(encoding="utf-8", errors="replace")[:10_000]
    except OSError:
        return ""


class State:
    """Cursores da leitura e o último commit implantado por ambiente (``state.json``)."""

    def __init__(self, root: Path) -> None:
        self.path = root / "state.json"
        self._lock = threading.Lock()
        try:
            self.data: dict[str, Any] = json.loads(self.path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            self.data = {}
        self.data.setdefault("cursors", {})
        self.data.setdefault("deploys", {})
        self.data.setdefault("flags", {})

    def cursor(self, key: str) -> str | None:
        return self.data["cursors"].get(key)

    def set_cursor(self, key: str, value: str) -> None:
        with self._lock:
            self.data["cursors"][key] = value
            _write_json(self.path, self.data)

    def deploy(self, key: str) -> str | None:
        return self.data["deploys"].get(key)

    def set_deploy(self, key: str, sha: str) -> None:
        with self._lock:
            self.data["deploys"][key] = sha
            _write_json(self.path, self.data)

    def flags(self, key: str) -> dict[str, Any] | None:
        """O que cada flag servia na última leitura de um arquivo do flagd."""
        value = self.data["flags"].get(key)
        return value if isinstance(value, dict) else None

    def set_flags(self, key: str, flags: dict[str, Any]) -> None:
        with self._lock:
            self.data["flags"][key] = flags
            _write_json(self.path, self.data)


# ---------------------------------------------------------------------------
# HTTP
# ---------------------------------------------------------------------------


def ssl_context(ca_bundle: str | None, insecure: bool) -> ssl.SSLContext:
    context = ssl.create_default_context(cafile=ca_bundle or None)
    if insecure:
        context.check_hostname = False
        context.verify_mode = ssl.CERT_NONE
    return context


def _retry_after(headers: Any) -> float | None:
    raw = headers.get("Retry-After") if headers is not None else None
    try:
        return max(0.0, float(raw)) if raw else None
    except ValueError:
        return None


def http_json(
    method: str,
    url: str,
    *,
    headers: dict[str, str],
    context: ssl.SSLContext,
    timeout: float,
    body: Any = None,
    content_type: str = "application/json",
) -> tuple[Any, Any]:
    """Uma chamada JSON. 408/425/429/5xx e rede → ``Transient``; outro 4xx → ``Permanent``."""
    data = None
    headers = {"Accept": "application/json", "User-Agent": f"nagare-relay/{VERSION}", **headers}
    if body is not None:
        data = json.dumps(body, ensure_ascii=False).encode("utf-8")
        headers["Content-Type"] = content_type
    request = urllib.request.Request(url, data=data, headers=headers, method=method)
    path = urllib.parse.urlsplit(url).path
    try:
        with urllib.request.urlopen(request, timeout=timeout, context=context) as response:
            raw = response.read()
            response_headers = response.headers
    except urllib.error.HTTPError as exc:
        with exc:
            raw = exc.read()
        text = _error_text(raw)
        if exc.code in (408, 425, 429) or exc.code >= 500:
            raise Transient(
                f"HTTP {exc.code} em {method} {path}{text}", _retry_after(exc.headers)
            ) from None
        raise Permanent(exc.code, f"HTTP {exc.code} em {method} {path}{text}") from None
    except (urllib.error.URLError, TimeoutError, ConnectionError, OSError) as exc:
        reason = getattr(exc, "reason", exc)
        raise Transient(f"sem resposta de {urllib.parse.urlsplit(url).netloc} ({reason})") from None
    if not raw:
        return {}, response_headers
    try:
        return json.loads(raw.decode("utf-8")), response_headers
    except (ValueError, UnicodeDecodeError):
        raise Permanent(200, f"{method} {path}: a resposta não é JSON") from None


def _error_text(raw: bytes) -> str:
    try:
        payload = json.loads(raw.decode("utf-8"))
    except (ValueError, UnicodeDecodeError):
        return ""
    if isinstance(payload, dict) and isinstance(payload.get("error"), dict):
        error = payload["error"]
        return f": [{error.get('code', 'erro')}] {error.get('message', '')}".rstrip()
    if isinstance(payload, dict) and payload.get("message"):
        return f": {payload['message']}"
    return ""


class Nagare:
    """O cliente do Nagare: só ``POST /events`` e ``GET /events/last-deployment``."""

    def __init__(self, config: Config) -> None:
        self.url = config.nagare_url
        self.headers = {
            "Authorization": f"Bearer {config.nagare_token}",
            "Accept-Language": "pt-BR",
        }
        self.context = ssl_context(config.ca_bundle, config.insecure)
        self.timeout = config.timeout

    def send(self, events: list[dict[str, Any]]) -> list[dict[str, Any]]:
        payload, _ = http_json(
            "POST",
            f"{self.url}/events",
            headers=self.headers,
            context=self.context,
            timeout=self.timeout,
            body=events,
            content_type=CT_BATCH,
        )
        results = payload.get("results") if isinstance(payload, dict) else None
        return results if isinstance(results, list) else []

    def last_deployment(self, environment: str, service: str) -> dict[str, Any] | None:
        query = urllib.parse.urlencode({"environment": environment, "service": service})
        try:
            payload, _ = http_json(
                "GET",
                f"{self.url}/events/last-deployment?{query}",
                headers=self.headers,
                context=self.context,
                timeout=self.timeout,
            )
        except (Transient, Permanent) as exc:
            log.warning("não consegui perguntar o último deploy de %s: %s", environment, exc)
            return None
        deployment = payload.get("deployment") if isinstance(payload, dict) else None
        return deployment if isinstance(deployment, dict) else None


# ---------------------------------------------------------------------------
# envio da fila
# ---------------------------------------------------------------------------


class Sender:
    """Manda a fila ao Nagare em lotes. Um lote recusado (4xx) vai um a um, e só o evento
    que o Nagare recusa sozinho vai para ``dead/``; 401/403 seguram a fila (token errado
    não pode jogar eventos fora)."""

    def __init__(self, queue: DiskQueue, nagare: Nagare) -> None:
        self.queue = queue
        self.nagare = nagare

    def flush(self) -> dict[str, int]:
        """Manda até a fila esvaziar. ``Transient`` sobe (o laço espera e tenta de novo)."""
        counts = {"sent": 0, "dead": 0}
        while True:
            items = self.queue.peek(BATCH_MAX)
            if not items:
                return counts
            try:
                self._deliver(items, counts)
            except Permanent as exc:
                if exc.status in (401, 403):
                    raise Transient(
                        f"{exc} (confira o NAGARE_TOKEN e o escopo events:write)"
                    ) from None
                if len(items) == 1:
                    path, event = items[0]
                    self.queue.dead(path, event, str(exc))
                    counts["dead"] += 1
                    log.error("evento %s recusado: %s", event.get("id"), exc)
                    continue
                for item in items:
                    try:
                        self._deliver([item], counts)
                    except Permanent as single:
                        if single.status in (401, 403):
                            raise Transient(str(single)) from None
                        self.queue.dead(item[0], item[1], str(single))
                        counts["dead"] += 1
                        log.error("evento %s recusado: %s", item[1].get("id"), single)

    def _deliver(self, items: list[tuple[Path, dict[str, Any]]], counts: dict[str, int]) -> None:
        results = self.nagare.send([event for _, event in items])
        by_id = {str(r.get("id")): r for r in results if isinstance(r, dict)}
        for path, event in items:
            result = by_id.get(str(event.get("id"))) or {}
            if result.get("result") == "rejected":
                reason = result.get("reason") or "recusado"
                self.queue.dead(path, event, f"rejected: {reason}")
                counts["dead"] += 1
                log.warning("o Nagare recusou %s: %s", event.get("id"), reason)
                continue
            self.queue.done(path)
            counts["sent"] += 1
            log.info(
                "%s · %s%s",
                event.get("id"),
                result.get("result", "enviado"),
                f" · {', '.join(result['cards'])}" if result.get("cards") else "",
            )


# ---------------------------------------------------------------------------
# CloudEvents
# ---------------------------------------------------------------------------


def cloudevent(
    *,
    type_: str,
    source: str,
    event_id: str,
    subject_id: str,
    subject_type: str,
    content: dict[str, Any],
    time: str | None = None,
    extensions: dict[str, str | None] | None = None,
) -> dict[str, Any]:
    """O mesmo envelope da CLI ``nagare.py``: CloudEvent 1.0 com o corpo CDEvents."""
    time = time or iso(utc_now())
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
            "content": {k: v for k, v in content.items() if v not in (None, "", [])},
        },
    }
    return event


def _keys(*values: Any) -> str | None:
    seen: dict[str, None] = {}
    for value in values:
        for key in CARD_KEY.findall(str(value or "").upper()):
            seen.setdefault(key, None)
    return ",".join(seen) or None


def _strip_ref(ref: Any) -> str | None:
    if not isinstance(ref, str) or not ref:
        return None
    for prefix in ("refs/heads/", "refs/tags/", "origin/"):
        if ref.startswith(prefix):
            return ref[len(prefix) :]
    return ref


def from_cloudevents(payload: Any) -> list[dict[str, Any]]:
    """CloudEvent pronto (objeto) ou lote (lista): confere o envelope e completa o id."""
    events = payload if isinstance(payload, list) else [payload]
    if not events or not all(isinstance(e, dict) for e in events):
        raise ValueError("esperava um CloudEvent (objeto) ou um lote (lista de objetos)")
    if len(events) > BATCH_MAX:
        raise ValueError(f"no máximo {BATCH_MAX} eventos por lote")
    for event in events:
        if not event.get("type") or not event.get("source"):
            raise ValueError("todo CloudEvent precisa de type e source")
        event.setdefault("specversion", SPECVERSION)
        event.setdefault("id", str(uuid.uuid4()))
    return events


_JENKINS_OUTCOME = {
    "SUCCESS": "success",
    "FAILURE": "failure",
    "UNSTABLE": "failure",
    "ABORTED": "cancel",
    "NOT_BUILT": "cancel",
}


def from_jenkins(payload: Any, source: str) -> list[dict[str, Any]]:
    """Notification plugin do Jenkins (JSON): ``STARTED`` → ``pipelinerun.started``;
    ``COMPLETED`` e ``FINALIZED`` → ``.finished`` (o mesmo id: o repetido é descartado)."""
    if not isinstance(payload, dict) or not isinstance(payload.get("build"), dict):
        raise ValueError("esperava o JSON do Notification plugin (name, build)")
    build = payload["build"]
    phase = str(build.get("phase") or "").upper()
    if phase not in ("STARTED", "COMPLETED", "FINALIZED"):
        return []
    job = str(payload.get("display_name") or payload.get("name") or "jenkins")
    number = build.get("number")
    finished = phase != "STARTED"
    status = str(build.get("status") or "").upper()
    if finished and status not in _JENKINS_OUTCOME:
        return []
    scm = build.get("scm") if isinstance(build.get("scm"), dict) else {}
    params = build.get("parameters") if isinstance(build.get("parameters"), dict) else {}
    branch = _strip_ref(scm.get("branch") or params.get("BRANCH_NAME"))
    url = build.get("full_url") or None
    run = f"{payload.get('url') or job}#{number}"
    stage = "finished" if finished else "started"
    commits = [
        {"id": c.get("commitId") or c.get("id"), "message": c.get("msg") or c.get("message")}
        for c in (scm.get("changes") or [])
        if isinstance(c, dict)
    ]
    return [
        cloudevent(
            type_=T_PIPELINE.format(stage),
            source=f"{source}/jenkins",
            event_id=f"jenkins/{run}/{stage}",
            subject_id=str(url or run),
            subject_type="pipelineRun",
            time=iso(utc_now()),
            content={
                "pipelineName": job,
                "outcome": _JENKINS_OUTCOME.get(status) if finished else None,
                "url": url,
                "branch": branch,
                "commit": scm.get("commit"),
                "repository": {"id": scm.get("url"), "url": scm.get("url")}
                if scm.get("url")
                else None,
                "title": f"{job} #{number}",
                "commits": [c for c in commits if c["id"]] or None,
            },
            extensions={
                "nagarecardkeys": _keys(params.get("NAGARE_CARDS")),
                "nagareactorkind": "bot",
            },
        )
    ]


def from_alertmanager(payload: Any, source: str) -> list[dict[str, Any]]:
    """Webhook do Alertmanager (versão 4): cada alerta ``firing`` → ``incident.detected``;
    ``resolved`` → ``incident.resolved``. Os cartões vêm do rótulo ou da anotação
    ``nagare_cards``; o ambiente de ``environment``/``env``; o serviço de ``service``/``job``."""
    if not isinstance(payload, dict) or not isinstance(payload.get("alerts"), list):
        raise ValueError("esperava o JSON do Alertmanager (alerts)")
    events = []
    for alert in payload["alerts"]:
        if not isinstance(alert, dict):
            continue
        labels = alert.get("labels") if isinstance(alert.get("labels"), dict) else {}
        notes = alert.get("annotations") if isinstance(alert.get("annotations"), dict) else {}
        status = str(alert.get("status") or payload.get("status") or "firing").lower()
        resolved = status == "resolved"
        stage = "resolved" if resolved else "detected"
        name = labels.get("alertname") or "alerta"
        fingerprint = (
            alert.get("fingerprint")
            or uuid.uuid5(uuid.NAMESPACE_URL, json.dumps(labels, sort_keys=True)).hex[:16]
        )
        starts = alert.get("startsAt") or ""
        when = parse_time(alert.get("endsAt") if resolved else starts) or utc_now()
        summary = notes.get("summary") or notes.get("description") or ""
        events.append(
            cloudevent(
                type_=T_INCIDENT.format(stage),
                source=f"{source}/alertmanager",
                event_id=f"alertmanager/{fingerprint}/{starts}/{stage}",
                subject_id=str(fingerprint),
                subject_type="incident",
                time=iso(when),
                content={
                    "title": f"{name}: {summary}" if summary else name,
                    "description": notes.get("description"),
                    "environment": {"id": labels.get("environment") or labels.get("env")}
                    if (labels.get("environment") or labels.get("env"))
                    else None,
                    "service": {"id": labels.get("service") or labels.get("job")}
                    if (labels.get("service") or labels.get("job"))
                    else None,
                    "url": alert.get("generatorURL") or payload.get("externalURL"),
                    "severity": labels.get("severity"),
                },
                extensions={
                    "nagarecardkeys": _keys(labels.get("nagare_cards"), notes.get("nagare_cards")),
                    "nagareactorkind": "bot",
                },
            )
        )
    return events


# ---------------------------------------------------------------------------
# modo receber
# ---------------------------------------------------------------------------


class Receiver(ThreadingHTTPServer):
    daemon_threads = True
    allow_reuse_address = True

    def __init__(self, config: Config, queue: DiskQueue, wake: threading.Event) -> None:
        host, port = split_listen(config.listen or "127.0.0.1:8787")
        self.config = config
        self.queue = queue
        self.wake = wake
        super().__init__((host, port), _Handler)


_ROUTES = {"/events": "events", "/jenkins": "jenkins", "/alertmanager": "alertmanager"}

#: NGK-136 (F4): ``/hooks/<ferramenta>`` recebe o JSON nativo de uma ferramenta e o manda
#: ao Nagare dentro de um CloudEvent ``dev.nagare.ext.native``: quem traduz é o Nagare, com
#: o mesmo tradutor do webhook direto (um lugar só para os tradutores).
NATIVE_TOOLS = (
    "pagerduty", "opsgenie", "sentry", "alertmanager", "dependabot", "snyk", "trivy", "codeql",
    "github", "gitlab", "azure_devops", "bitbucket", "jenkins", "argocd", "flux", "tekton",
    "spinnaker", "launchdarkly", "unleash", "openfeature",
)  # fmt: skip
#: Os cabeçalhos que os tradutores leem (o resto, inclusive os de autenticação, fica).
NATIVE_HEADERS = (
    "X-GitHub-Event",
    "X-GitHub-Delivery",
    "X-Gitlab-Event",
    "X-Event-Key",
    "Sentry-Hook-Resource",
    "Request-ID",
    "X-Snyk-Event",
    "X-Nagare-Repository",
    "X-Nagare-Scan-Id",
    "X-Nagare-Time",
)


def native_event(tool: str, payload: Any, headers: Any, source: str) -> dict[str, Any]:
    """O CloudEvent que leva o JSON nativo de ``tool`` ao Nagare. O id é fixo pelo
    conteúdo (ou pela entrega da ferramenta): reenviar não duplica."""
    if tool not in NATIVE_TOOLS:
        raise ValueError(f"ferramenta desconhecida: {tool}")
    if not isinstance(payload, (dict, list)):
        raise ValueError("esperava o JSON da ferramenta (objeto)")
    kept = {name: str(headers.get(name)) for name in NATIVE_HEADERS if headers.get(name)}
    digest = uuid.uuid5(
        uuid.NAMESPACE_URL, json.dumps([tool, kept, payload], sort_keys=True, default=str)
    ).hex
    return {
        "specversion": SPECVERSION,
        "id": f"native/{tool}/{kept.get('X-GitHub-Delivery') or digest}",
        "source": f"{source}/{tool}",
        "type": "dev.nagare.ext.native",
        "time": iso(utc_now()),
        "datacontenttype": "application/json",
        "nagarenative": tool,
        "data": {"headers": kept, "body": payload},
    }


class _Handler(BaseHTTPRequestHandler):
    server: Receiver
    server_version = f"nagare-relay/{VERSION}"

    def log_message(self, fmt: str, *args: Any) -> None:
        log.debug("%s %s", self.address_string(), fmt % args)

    def _answer(self, status: int, payload: dict[str, Any]) -> None:
        body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def _authorized(self) -> bool:
        expected = self.server.config.inbound_token
        if not expected:
            return True
        given = ""
        auth = self.headers.get("Authorization") or ""
        if auth.lower().startswith("bearer "):
            given = auth[7:].strip()
        given = given or (self.headers.get("X-Relay-Token") or "").strip()
        if not given:
            query = urllib.parse.parse_qs(urllib.parse.urlsplit(self.path).query)
            given = (query.get("token") or [""])[0]
        return hmac.compare_digest(given.encode(), expected.encode())

    def do_GET(self) -> None:
        if urllib.parse.urlsplit(self.path).path == "/healthz":
            self._answer(
                200,
                {
                    "ok": True,
                    "version": VERSION,
                    "queue": self.server.queue.size(),
                    "dead": self.server.queue.dead_size(),
                },
            )
            return
        self._answer(404, {"error": "not_found"})

    def do_POST(self) -> None:
        path = urllib.parse.urlsplit(self.path).path.rstrip("/")
        route = _ROUTES.get(path)
        tool = path[len("/hooks/") :] if path.startswith("/hooks/") else None
        if tool:
            route = "native"
        if route is None:
            self._answer(404, {"error": "not_found"})
            return
        if not self._authorized():
            self._answer(401, {"error": "invalid_token"})
            return
        try:
            length = int(self.headers.get("Content-Length") or 0)
        except ValueError:
            length = -1
        if length < 0 or length > BODY_MAX:
            self._answer(413, {"error": "payload_too_large"})
            return
        raw = self.rfile.read(length)
        try:
            payload = json.loads(raw.decode("utf-8")) if raw else None
            source = self.server.config.source
            if route == "events":
                events = from_cloudevents(payload)
            elif route == "native":
                events = [native_event(str(tool), payload, self.headers, source)]
            elif route == "jenkins":
                events = from_jenkins(payload, source)
            else:
                events = from_alertmanager(payload, source)
        except (ValueError, UnicodeDecodeError) as exc:
            self._answer(400, {"error": "invalid_payload", "message": str(exc)})
            return
        try:
            queued = self.server.queue.put(events)
        except QueueFull as exc:
            log.error("%s: recusei %d evento(s) de %s", exc, len(events), route)
            self._answer(503, {"error": "queue_full"})
            return
        if queued:
            log.info("recebi %d evento(s) de %s", queued, route)
            self.server.wake.set()
        self._answer(202, {"queued": queued})


# ---------------------------------------------------------------------------
# modo ler: GitHub e GitLab
# ---------------------------------------------------------------------------

#: Chamadas de uma leitura por repositório (PRs, execuções e deploys) e o limite da API
#: anônima do GitHub por hora.
READS_PER_REPO = 3
GITHUB_ANONYMOUS_PER_HOUR = 60


def anonymous_reading(tool: ToolConfig, poll_interval: float) -> str:
    """A conta da leitura sem token: só repositório público e, no GitHub, 60 por hora."""
    if tool.kind != "github":
        return "sem token: só projetos públicos"
    per_hour = READS_PER_REPO * len(tool.repos) * 3600 / max(poll_interval, 1.0)
    text = (
        f"sem token: só repositórios públicos; ~{per_hour:.0f} chamadas por hora "
        f"(limite anônimo do GitHub: {GITHUB_ANONYMOUS_PER_HOUR})"
    )
    if per_hour > GITHUB_ANONYMOUS_PER_HOUR:
        minimum = READS_PER_REPO * len(tool.repos) * 3600 / GITHUB_ANONYMOUS_PER_HOUR
        text += f" — passa do limite: use RELAY_POLL_INTERVAL >= {minimum:.0f} ou um token"
    return text


class ToolApi:
    def __init__(self, tool: ToolConfig, timeout: float) -> None:
        self.tool = tool
        self.context = ssl_context(tool.ca_bundle, tool.insecure)
        self.timeout = timeout
        if tool.kind == "github":
            self.headers = {
                "Accept": "application/vnd.github+json",
                "X-GitHub-Api-Version": "2022-11-28",
            }
            if tool.token:
                self.headers["Authorization"] = f"Bearer {tool.token}"
        else:
            self.headers = {"PRIVATE-TOKEN": tool.token} if tool.token else {}

    def get(self, path: str, params: dict[str, Any] | None = None) -> tuple[Any, Any]:
        url = f"{self.tool.api_url}{path}"
        if params:
            url = f"{url}?{urllib.parse.urlencode(params)}"
        try:
            return http_json(
                "GET", url, headers=self.headers, context=self.context, timeout=self.timeout
            )
        except Permanent as exc:
            if exc.status == 403:
                # GitHub responde 403 quando acaba o limite de chamadas.
                raise Transient(str(exc)) from None
            raise


class Reader:
    """Lê uma ferramenta e devolve os eventos novos desde o cursor de cada recurso."""

    kind = ""

    def __init__(self, tool: ToolConfig, config: Config, state: State, nagare: Nagare) -> None:
        self.api = ToolApi(tool, config.timeout)
        self.tool = tool
        self.config = config
        self.state = state
        self.nagare = nagare

    def source(self, repo: str) -> str:
        return f"{self.config.source}/{self.kind}/{repo}"

    def start_cursor(self) -> datetime:
        return utc_now() - timedelta(hours=self.config.backfill_hours)

    def poll(self, queue: DiskQueue) -> int:
        """Lê cada repositório e recurso; o cursor só anda depois que a fila aceitou."""
        total = 0
        for repo in self.tool.repos:
            for resource in ("changes", "runs", "deployments"):
                key = f"{self.kind}:{repo}:{resource}"
                cursor = parse_time(self.state.cursor(key))
                if cursor is None:
                    cursor = self.start_cursor()
                    self.state.set_cursor(key, iso(cursor))
                try:
                    events, newest = getattr(self, resource)(repo, cursor)
                except Transient as exc:
                    log.warning("%s %s (%s): %s", self.kind, repo, resource, exc)
                    continue
                except Permanent as exc:
                    log.error("%s %s (%s): %s", self.kind, repo, resource, exc)
                    continue
                queue.put(events)
                total += len(events)
                if newest and newest > cursor:
                    self.state.set_cursor(key, iso(newest))
        return total

    # implementados por GitHubReader e GitLabReader
    def changes(self, repo: str, cursor: datetime) -> tuple[list[dict[str, Any]], datetime | None]:
        raise NotImplementedError

    def runs(self, repo: str, cursor: datetime) -> tuple[list[dict[str, Any]], datetime | None]:
        raise NotImplementedError

    def deployments(
        self, repo: str, cursor: datetime
    ) -> tuple[list[dict[str, Any]], datetime | None]:
        raise NotImplementedError

    def deploy_commits(self, repo: str, environment: str, sha: str) -> list[dict[str, Any]]:
        """Os commits que o deploy leva: do último commit implantado no ambiente até este.
        Sem histórico no relay, pergunta ao Nagare o último deploy (como a CLI)."""
        key = f"{self.kind}:{repo}:{environment}"
        base = self.state.deploy(key)
        if not base:
            previous = self.nagare.last_deployment(environment, repo.rsplit("/", 1)[-1])
            base = (previous or {}).get("commit") or None
        commits: list[dict[str, Any]] = []
        if base and base != sha:
            with contextlib.suppress(Transient, Permanent):
                commits = self.compare(repo, base, sha)
        if not commits:
            with contextlib.suppress(Transient, Permanent):
                commits = self.commit(repo, sha)
        return commits

    def compare(self, repo: str, base: str, head: str) -> list[dict[str, Any]]:
        raise NotImplementedError

    def commit(self, repo: str, sha: str) -> list[dict[str, Any]]:
        raise NotImplementedError


def _newest(current: datetime | None, value: Any) -> datetime | None:
    moment = parse_time(value)
    if moment and (current is None or moment > current):
        return moment
    return current


class GitHubReader(Reader):
    kind = "github"
    MAX_PAGES = 5

    def _repo_block(self, repo: str, html: str | None) -> dict[str, Any]:
        return {"id": repo, "url": html or f"https://github.com/{repo}"}

    def changes(self, repo: str, cursor: datetime) -> tuple[list[dict[str, Any]], datetime | None]:
        events: list[dict[str, Any]] = []
        newest: datetime | None = None
        pulls: list[dict[str, Any]] = []
        for page in range(1, self.MAX_PAGES + 1):
            data, _ = self.api.get(
                f"/repos/{repo}/pulls",
                {
                    "state": "all",
                    "sort": "updated",
                    "direction": "desc",
                    "per_page": 50,
                    "page": page,
                },
            )
            batch = [p for p in data if isinstance(p, dict)] if isinstance(data, list) else []
            fresh = [p for p in batch if later(p.get("updated_at"), cursor)]
            pulls.extend(fresh)
            if len(fresh) < len(batch) or len(batch) < 50:
                break
        for pr in reversed(pulls):
            newest = _newest(newest, pr.get("updated_at"))
            number = pr.get("number")
            head = pr.get("head") if isinstance(pr.get("head"), dict) else {}
            base = pr.get("base") if isinstance(pr.get("base"), dict) else {}
            user = pr.get("user") if isinstance(pr.get("user"), dict) else {}
            repo_html = (
                (base.get("repo") or {}).get("html_url")
                if isinstance(base.get("repo"), dict)
                else None
            )
            content = {
                "title": pr.get("title"),
                "description": pr.get("body"),
                "branch": head.get("ref"),
                "target_branch": base.get("ref"),
                "number": number,
                "url": pr.get("html_url"),
                "repository": self._repo_block(repo, repo_html),
            }
            stages = []
            if later(pr.get("created_at"), cursor):
                stages.append(("created", pr.get("created_at"), head.get("sha")))
            if pr.get("merged_at") and later(pr.get("merged_at"), cursor):
                stages.append(("merged", pr.get("merged_at"), pr.get("merge_commit_sha")))
            elif pr.get("state") == "closed" and later(pr.get("closed_at"), cursor):
                stages.append(("abandoned", pr.get("closed_at"), head.get("sha")))
            for stage, when, sha in stages:
                events.append(
                    cloudevent(
                        type_=T_CHANGE.format(stage),
                        source=self.source(repo),
                        event_id=f"github/{repo}/pr/{number}/{stage}",
                        subject_id=str(number),
                        subject_type="change",
                        time=iso(parse_time(when) or utc_now()),
                        content={**content, "commit": sha},
                        extensions={
                            "nagareactor": user.get("login"),
                            "nagareactorkind": "bot" if user.get("type") == "Bot" else "human",
                        },
                    )
                )
        return events, newest

    _CONCLUSION: ClassVar[dict[str, str]] = {
        "success": "success",
        "failure": "failure",
        "timed_out": "failure",
        "startup_failure": "failure",
        "cancelled": "cancel",
    }

    def runs(self, repo: str, cursor: datetime) -> tuple[list[dict[str, Any]], datetime | None]:
        events: list[dict[str, Any]] = []
        newest: datetime | None = None
        runs: list[dict[str, Any]] = []
        for page in range(1, self.MAX_PAGES + 1):
            data, _ = self.api.get(f"/repos/{repo}/actions/runs", {"per_page": 50, "page": page})
            batch = data.get("workflow_runs") if isinstance(data, dict) else None
            batch = [r for r in batch if isinstance(r, dict)] if isinstance(batch, list) else []
            fresh = [r for r in batch if later(r.get("updated_at"), cursor)]
            runs.extend(fresh)
            # A lista vem pela criação; uma execução longa pode ser atualizada depois de
            # outras mais novas, por isso só para quando a página inteira é velha.
            if not fresh or len(batch) < 50:
                break
        for run in reversed(runs):
            newest = _newest(newest, run.get("updated_at"))
            status = run.get("status")
            if status == "completed":
                outcome = self._CONCLUSION.get(str(run.get("conclusion")))
                if outcome is None:
                    continue
                stage, when = "finished", run.get("updated_at")
            elif status == "in_progress" and later(run.get("run_started_at"), cursor):
                outcome, stage, when = None, "started", run.get("run_started_at")
            else:
                continue
            actor = run.get("triggering_actor") or run.get("actor") or {}
            attempt = run.get("run_attempt") or 1
            events.append(
                cloudevent(
                    type_=T_PIPELINE.format(stage),
                    source=self.source(repo),
                    event_id=f"github/{repo}/run/{run.get('id')}/{attempt}/{stage}",
                    subject_id=str(run.get("id")),
                    subject_type="pipelineRun",
                    time=iso(parse_time(when) or utc_now()),
                    content={
                        "pipelineName": run.get("name"),
                        "outcome": outcome,
                        "url": run.get("html_url"),
                        "branch": run.get("head_branch"),
                        "commit": run.get("head_sha"),
                        "title": run.get("display_title"),
                        "repository": self._repo_block(repo, None),
                    },
                    extensions={
                        "nagareactor": actor.get("login") if isinstance(actor, dict) else None,
                        "nagareactorkind": "bot",
                    },
                )
            )
        return events, newest

    def deployments(
        self, repo: str, cursor: datetime
    ) -> tuple[list[dict[str, Any]], datetime | None]:
        events: list[dict[str, Any]] = []
        newest: datetime | None = None
        pending: datetime | None = None
        data, _ = self.api.get(f"/repos/{repo}/deployments", {"per_page": 30})
        deployments = [d for d in data if isinstance(d, dict)] if isinstance(data, list) else []
        for deployment in reversed(deployments):
            if not later(deployment.get("updated_at"), cursor):
                continue
            statuses, _ = self.api.get(
                f"/repos/{repo}/deployments/{deployment.get('id')}/statuses", {"per_page": 1}
            )
            status = statuses[0] if isinstance(statuses, list) and statuses else None
            if not isinstance(status, dict):
                continue
            state = status.get("state")
            if state not in ("success", "failure", "error"):
                # Ainda rodando: o cursor fica antes dele, para ver o resultado depois.
                moment = parse_time(deployment.get("updated_at"))
                if state not in ("inactive",) and moment and (pending is None or moment < pending):
                    pending = moment
                continue
            newest = _newest(newest, deployment.get("updated_at"))
            environment = str(deployment.get("environment") or "")
            sha = str(deployment.get("sha") or "")
            payload = (
                deployment.get("payload") if isinstance(deployment.get("payload"), dict) else {}
            )
            commits = self.deploy_commits(repo, environment, sha) if sha else []
            creator = (
                deployment.get("creator") if isinstance(deployment.get("creator"), dict) else {}
            )
            events.append(
                cloudevent(
                    type_=T_DEPLOYED,
                    source=self.source(repo),
                    event_id=f"github/{repo}/deployment/{deployment.get('id')}/{status.get('id')}",
                    subject_id=repo.rsplit("/", 1)[-1],
                    subject_type="service",
                    time=iso(parse_time(status.get("created_at")) or utc_now()),
                    content={
                        "environment": {"id": environment},
                        "artifactId": payload.get("version") or deployment.get("ref"),
                        "outcome": "success" if state == "success" else "failure",
                        "url": status.get("environment_url")
                        or status.get("log_url")
                        or status.get("target_url"),
                        "repository": self._repo_block(repo, None),
                        "commit": sha,
                        "commits": commits,
                    },
                    extensions={
                        "nagareactor": creator.get("login"),
                        "nagareactorkind": "bot" if creator.get("type") == "Bot" else "human",
                    },
                )
            )
            if state == "success" and sha:
                self.state.set_deploy(f"github:{repo}:{environment}", sha)
        if pending is not None and newest is not None and newest >= pending:
            newest = pending - timedelta(seconds=1)
        return events, newest

    def compare(self, repo: str, base: str, head: str) -> list[dict[str, Any]]:
        data, _ = self.api.get(f"/repos/{repo}/compare/{base}...{head}")
        commits = data.get("commits") if isinstance(data, dict) else None
        return [
            {"id": c.get("sha"), "message": (c.get("commit") or {}).get("message")}
            for c in (commits or [])
            if isinstance(c, dict)
        ]

    def commit(self, repo: str, sha: str) -> list[dict[str, Any]]:
        data, _ = self.api.get(f"/repos/{repo}/commits/{sha}")
        if not isinstance(data, dict):
            return []
        return [{"id": data.get("sha"), "message": (data.get("commit") or {}).get("message")}]


class GitLabReader(Reader):
    kind = "gitlab"
    MAX_PAGES = 5

    def __init__(self, *args: Any, **kwargs: Any) -> None:
        super().__init__(*args, **kwargs)
        self._titles: dict[str, str | None] = {}

    @staticmethod
    def _id(repo: str) -> str:
        return urllib.parse.quote(repo, safe="") if not repo.isdigit() else repo

    def _list(self, path: str, cursor: datetime) -> list[dict[str, Any]]:
        items: list[dict[str, Any]] = []
        for page in range(1, self.MAX_PAGES + 1):
            data, headers = self.api.get(
                path,
                {
                    "updated_after": iso(cursor),
                    "order_by": "updated_at",
                    "sort": "asc",
                    "per_page": 100,
                    "page": page,
                    **({"scope": "all"} if path.endswith("merge_requests") else {}),
                },
            )
            batch = [i for i in data if isinstance(i, dict)] if isinstance(data, list) else []
            items.extend(i for i in batch if later(i.get("updated_at"), cursor))
            if len(batch) < 100 or not (headers and headers.get("X-Next-Page")):
                break
        return items

    def _repo_block(self, repo: str) -> dict[str, Any]:
        base = self.tool.api_url.rsplit("/api/", 1)[0]
        return {"id": repo, "url": f"{base}/{repo}"}

    def changes(self, repo: str, cursor: datetime) -> tuple[list[dict[str, Any]], datetime | None]:
        events: list[dict[str, Any]] = []
        newest: datetime | None = None
        for mr in self._list(f"/projects/{self._id(repo)}/merge_requests", cursor):
            newest = _newest(newest, mr.get("updated_at"))
            iid = mr.get("iid")
            author = mr.get("author") if isinstance(mr.get("author"), dict) else {}
            content = {
                "title": mr.get("title"),
                "description": mr.get("description"),
                "branch": mr.get("source_branch"),
                "target_branch": mr.get("target_branch"),
                "number": iid,
                "url": mr.get("web_url"),
                "repository": self._repo_block(repo),
            }
            stages = []
            if later(mr.get("created_at"), cursor):
                stages.append(("created", mr.get("created_at"), mr.get("sha")))
            if mr.get("state") == "merged" and later(mr.get("merged_at"), cursor):
                sha = mr.get("merge_commit_sha") or mr.get("squash_commit_sha") or mr.get("sha")
                stages.append(("merged", mr.get("merged_at"), sha))
            elif mr.get("state") == "closed" and later(mr.get("closed_at"), cursor):
                stages.append(("abandoned", mr.get("closed_at"), mr.get("sha")))
            for stage, when, sha in stages:
                events.append(
                    cloudevent(
                        type_=T_CHANGE.format(stage),
                        source=self.source(repo),
                        event_id=f"gitlab/{repo}/mr/{iid}/{stage}",
                        subject_id=str(iid),
                        subject_type="change",
                        time=iso(parse_time(when) or utc_now()),
                        content={**content, "commit": sha},
                        extensions={
                            "nagareactor": author.get("username"),
                            "nagareactorkind": "bot" if author.get("bot") else "human",
                        },
                    )
                )
        return events, newest

    _STATUS: ClassVar[dict[str, str]] = {
        "success": "success",
        "failed": "failure",
        "canceled": "cancel",
    }

    def _title(self, repo: str, sha: str | None) -> str | None:
        if not sha:
            return None
        if sha not in self._titles:
            try:
                data, _ = self.api.get(f"/projects/{self._id(repo)}/repository/commits/{sha}")
                self._titles[sha] = data.get("title") if isinstance(data, dict) else None
            except (Transient, Permanent):
                return None
            if len(self._titles) > 500:
                self._titles.pop(next(iter(self._titles)))
        return self._titles.get(sha)

    def runs(self, repo: str, cursor: datetime) -> tuple[list[dict[str, Any]], datetime | None]:
        events: list[dict[str, Any]] = []
        newest: datetime | None = None
        for pipeline in self._list(f"/projects/{self._id(repo)}/pipelines", cursor):
            newest = _newest(newest, pipeline.get("updated_at"))
            status = pipeline.get("status")
            if status == "running":
                stage, outcome = "started", None
                when = pipeline.get("started_at") or pipeline.get("updated_at")
            elif status in self._STATUS:
                stage, outcome = "finished", self._STATUS[status]
                when = pipeline.get("finished_at") or pipeline.get("updated_at")
            else:
                continue
            events.append(
                cloudevent(
                    type_=T_PIPELINE.format(stage),
                    source=self.source(repo),
                    event_id=f"gitlab/{repo}/pipeline/{pipeline.get('id')}/{stage}",
                    subject_id=str(pipeline.get("id")),
                    subject_type="pipelineRun",
                    time=iso(parse_time(when) or utc_now()),
                    content={
                        "pipelineName": pipeline.get("name")
                        or pipeline.get("source")
                        or "pipeline",
                        "outcome": outcome,
                        "url": pipeline.get("web_url"),
                        "branch": pipeline.get("ref"),
                        "commit": pipeline.get("sha"),
                        "title": self._title(repo, pipeline.get("sha")),
                        "repository": self._repo_block(repo),
                    },
                    extensions={"nagareactorkind": "bot"},
                )
            )
        return events, newest

    def deployments(
        self, repo: str, cursor: datetime
    ) -> tuple[list[dict[str, Any]], datetime | None]:
        events: list[dict[str, Any]] = []
        newest: datetime | None = None
        for deployment in self._list(f"/projects/{self._id(repo)}/deployments", cursor):
            newest = _newest(newest, deployment.get("updated_at"))
            status = deployment.get("status")
            if status not in ("success", "failed"):
                continue
            env_block = deployment.get("environment")
            environment = str(
                env_block.get("name") if isinstance(env_block, dict) else env_block or ""
            )
            sha = str(deployment.get("sha") or "")
            deployable = (
                deployment.get("deployable")
                if isinstance(deployment.get("deployable"), dict)
                else {}
            )
            user = deployment.get("user") if isinstance(deployment.get("user"), dict) else {}
            commits = self.deploy_commits(repo, environment, sha) if sha else []
            events.append(
                cloudevent(
                    type_=T_DEPLOYED,
                    source=self.source(repo),
                    event_id=f"gitlab/{repo}/deployment/{deployment.get('id')}/{status}",
                    subject_id=repo.rsplit("/", 1)[-1],
                    subject_type="service",
                    time=iso(parse_time(deployment.get("updated_at")) or utc_now()),
                    content={
                        "environment": {"id": environment},
                        "artifactId": deployment.get("ref"),
                        "outcome": "success" if status == "success" else "failure",
                        "url": deployable.get("web_url")
                        or (env_block.get("external_url") if isinstance(env_block, dict) else None),
                        "repository": self._repo_block(repo),
                        "commit": sha,
                        "commits": commits,
                    },
                    extensions={"nagareactor": user.get("username"), "nagareactorkind": "human"},
                )
            )
            if status == "success" and sha:
                self.state.set_deploy(f"gitlab:{repo}:{environment}", sha)
        return events, newest

    def compare(self, repo: str, base: str, head: str) -> list[dict[str, Any]]:
        data, _ = self.api.get(
            f"/projects/{self._id(repo)}/repository/compare", {"from": base, "to": head}
        )
        commits = data.get("commits") if isinstance(data, dict) else None
        return [
            {"id": c.get("id"), "message": c.get("message") or c.get("title")}
            for c in (commits or [])
            if isinstance(c, dict)
        ]

    def commit(self, repo: str, sha: str) -> list[dict[str, Any]]:
        data, _ = self.api.get(f"/projects/{self._id(repo)}/repository/commits/{sha}")
        if not isinstance(data, dict):
            return []
        return [{"id": data.get("id"), "message": data.get("message") or data.get("title")}]


# ---------------------------------------------------------------------------
# modo ler: flagd (F3, NGK-135, DVO-11) — a liberação ao cliente por feature flag
# ---------------------------------------------------------------------------

_OFF_VARIANTS = {"off", "disabled", "false", "control", "no"}


def flagd_on_variants(variants: Any) -> set[str]:
    """As variantes que servem a funcionalidade: as ``true`` de uma flag booleana; numa de
    outro tipo, toda variante que não se chama ``off`` (``disabled``, ``control``…)."""
    if not isinstance(variants, dict):
        return set()
    if any(isinstance(value, bool) for value in variants.values()):
        return {name for name, value in variants.items() if value is True}
    return {
        name
        for name, value in variants.items()
        if str(name).lower() not in _OFF_VARIANTS and value not in (None, "", 0)
    }


def _bucket_weight(bucket: list[Any]) -> float:
    weight = bucket[1] if len(bucket) > 1 else 1
    return float(weight) if isinstance(weight, int | float) and weight > 0 else 0.0


def _targeting(node: Any, on: set[str], evaluators: dict[str, Any], depth: int = 0) -> Any:
    """``(parte servida ligada a todos que chegam aqui, alguma condição serve ligada)``.
    A parte é ``None`` quando a regra cai na variante padrão (ou não dá para saber)."""
    if depth > 20:
        return None, False
    if isinstance(node, str):
        return (100.0 if node in on else 0.0), False
    if not isinstance(node, dict) or len(node) != 1:
        return None, False
    op, args = next(iter(node.items()))
    if op == "$ref":
        return _targeting(evaluators.get(str(args)), on, evaluators, depth + 1)
    if op == "fractional" and isinstance(args, list):
        buckets = [b for b in args if isinstance(b, list) and b and isinstance(b[0], str)]
        total = sum(_bucket_weight(b) for b in buckets)
        if total <= 0:
            return None, False
        return sum(_bucket_weight(b) for b in buckets if b[0] in on) / total * 100, False
    if op == "if" and isinstance(args, list) and len(args) >= 2:
        has_else = len(args) % 2 == 1
        audience = False
        for result in args[1 : len(args) - 1 if has_else else len(args) : 2]:
            share, inner = _targeting(result, on, evaluators, depth + 1)
            audience = audience or inner or (share or 0) > 0
        if not has_else:
            return None, audience
        share, inner = _targeting(args[-1], on, evaluators, depth + 1)
        return share, audience or inner
    return None, False


def flagd_serving(flag: Any, evaluators: dict[str, Any] | None = None) -> dict[str, Any]:
    """O que uma flag do flagd serve, pela DV40: ``released`` (a todos, 100%, ou a um
    público de uma regra), ``partial`` (uma parte, pelo ``fractional``) ou ``off``."""
    off = {"state": "off", "percentage": 0.0, "audience": False}
    if not isinstance(flag, dict) or str(flag.get("state") or "").upper() != "ENABLED":
        return off
    on = flagd_on_variants(flag.get("variants"))
    default = 100.0 if flag.get("defaultVariant") in on else 0.0
    share, audience = None, False
    if flag.get("targeting"):
        share, audience = _targeting(flag["targeting"], on, evaluators or {})
    share = min(100.0, max(0.0, default if share is None else share))
    if share >= 100:
        return {"state": "released", "percentage": 100.0, "audience": False}
    if audience:
        return {"state": "released", "percentage": round(share, 2), "audience": True}
    if share > 0:
        return {"state": "partial", "percentage": round(share, 2), "audience": False}
    return off


class FlagdReader:
    """Lê os arquivos de flags do flagd e manda a mudança do que cada flag serve. A primeira
    leitura de um arquivo só guarda o estado (sem despejar o histórico)."""

    kind = "flagd"

    def __init__(self, sources: list[FlagdConfig], config: Config, state: State) -> None:
        self.sources = sources
        self.config = config
        self.state = state

    def document(self, source: FlagdConfig) -> dict[str, Any]:
        location = source.location
        if location.startswith(("http://", "https://")):
            headers = {"Authorization": f"Bearer {source.token}"} if source.token else {}
            payload, _ = http_json(
                "GET",
                location,
                headers=headers,
                context=ssl_context(source.ca_bundle, source.insecure),
                timeout=self.config.timeout,
            )
        else:
            try:
                payload = json.loads(Path(location).read_text(encoding="utf-8"))
            except OSError as exc:
                raise Transient(f"não consegui ler {location}: {exc}") from None
            except ValueError as exc:
                raise Permanent(0, f"{location} não é JSON: {exc}") from None
        if not isinstance(payload, dict) or not isinstance(payload.get("flags"), dict):
            raise Permanent(0, f"{location} não tem o objeto flags do flagd")
        return payload

    def poll(self, queue: DiskQueue) -> int:
        total = 0
        for source in self.sources:
            key = f"flagd:{source.name}"
            try:
                document = self.document(source)
            except (Transient, Permanent) as exc:
                log.warning("flagd %s: %s", source.name, exc)
                continue
            evaluators = document.get("$evaluators")
            evaluators = evaluators if isinstance(evaluators, dict) else {}
            flags = document["flags"]
            current = {name: flagd_serving(flag, evaluators) for name, flag in flags.items()}
            previous = self.state.flags(key)
            if previous is None:
                self.state.set_flags(key, current)
                log.info("flagd %s: %d flag(s) guardadas (primeira leitura)", key, len(current))
                continue
            events = []
            for name in sorted({*current, *previous}):
                event = self.change(source, name, flags.get(name), previous.get(name), current)
                if event:
                    events.append(event)
            queue.put(events)
            total += len(events)
            self.state.set_flags(key, current)
        return total

    def change(
        self,
        source: FlagdConfig,
        name: str,
        flag: Any,
        before: Any,
        current: dict[str, Any],
    ) -> dict[str, Any] | None:
        now = current.get(name) or {"state": "off", "percentage": 0.0, "audience": False}
        before = before if isinstance(before, dict) else {"state": "off"}
        if now == before or (now["state"] == "off" and before.get("state") == "off"):
            return None
        outcome = "rolledback" if now["state"] == "off" else now["state"]
        meta = (flag or {}).get("metadata") if isinstance(flag, dict) else None
        meta = meta if isinstance(meta, dict) else {}
        title = meta.get("title") or meta.get("name") or name
        description = meta.get("description")
        cards = meta.get("cards") or meta.get("card_keys")
        if isinstance(cards, list):
            cards = ",".join(str(c) for c in cards)
        keys = _keys(name, cards, title, description)
        moment = iso(utc_now())
        return cloudevent(
            type_=T_FEATURE.format("rolledback" if outcome == "rolledback" else "released"),
            source=f"{self.config.source}/flagd/{source.name}",
            event_id=f"flagd/{source.name}/{name}/{outcome}/{moment}",
            subject_id=name,
            subject_type="feature",
            time=moment,
            content={
                "flag": name,
                "environment": source.environment,
                "outcome": outcome,
                "percentage": now["percentage"],
                "audience": True if now.get("audience") else None,
                "title": title,
                "description": description,
                "url": meta.get("url"),
                "provider": "flagd",
                "card_keys": keys.split(",") if keys else None,
            },
            extensions={"nagarecardkeys": keys, "nagareactorkind": "bot"},
        )


# ---------------------------------------------------------------------------
# o relay
# ---------------------------------------------------------------------------


class Relay:
    def __init__(self, config: Config) -> None:
        self.config = config
        config.data_dir.mkdir(parents=True, exist_ok=True)
        self.queue = DiskQueue(config.data_dir, config.max_queue)
        self.state = State(config.data_dir)
        self.nagare = Nagare(config)
        self.sender = Sender(self.queue, self.nagare)
        self.readers: list[Reader | FlagdReader] = [
            (GitHubReader if tool.kind == "github" else GitLabReader)(
                tool, config, self.state, self.nagare
            )
            for tool in config.tools
        ]
        if config.flagd:
            self.readers.append(FlagdReader(config.flagd, config, self.state))
        self.wake = threading.Event()
        self.stopping = threading.Event()
        self.server: Receiver | None = None
        self.failures = 0
        self.retry_after: float | None = None

    # -- partes que os comandos usam ------------------------------------------------

    def poll_once(self) -> int:
        total = 0
        for reader in self.readers:
            try:
                total += reader.poll(self.queue)
            except QueueFull as exc:
                log.error("%s: a leitura do %s espera a fila andar", exc, reader.kind)
        if total:
            log.info("li %d evento(s) novo(s)", total)
            self.wake.set()
        return total

    def flush_once(self) -> bool:
        """Manda a fila; ``True`` se esvaziou."""
        try:
            counts = self.sender.flush()
        except Transient as exc:
            self.failures += 1
            self.retry_after = exc.retry_after
            # Na queda, avisa na primeira tentativa e depois a cada dez (o log não enche).
            level = logging.WARNING if self.failures % 10 == 1 else logging.DEBUG
            log.log(
                level,
                "o Nagare não recebeu agora (%s); %d na fila, tentativa %d",
                exc,
                self.queue.size(),
                self.failures,
            )
            return False
        if self.failures:
            log.info("o Nagare voltou; a fila andou")
        self.failures = 0
        if counts["sent"] or counts["dead"]:
            log.info("enviados %d, recusados %d", counts["sent"], counts["dead"])
        return True

    def backoff(self) -> float:
        if not self.failures:
            return self.config.send_interval
        # O expoente tem teto: numa queda longa, 2 ** n deixa de caber num float (NGK-249).
        growth = 2 ** min(self.failures - 1, BACKOFF_MAX_EXPONENT)
        delay = min(self.config.backoff_max, self.config.backoff_base * growth)
        delay *= random.uniform(0.8, 1.2)
        if self.retry_after:
            delay = max(delay, min(self.retry_after, self.config.backoff_max))
        return delay

    # -- run ------------------------------------------------------------------------

    def start_receiver(self) -> Receiver:
        self.server = Receiver(self.config, self.queue, self.wake)
        thread = threading.Thread(target=self.server.serve_forever, name="receber", daemon=True)
        thread.start()
        host, port = self.server.server_address[:2]
        log.info(
            "modo receber em http://%s:%s (/events, /jenkins, /alertmanager, /hooks/<ferramenta>)",
            host,
            port,
        )
        return self.server

    def _poll_loop(self) -> None:
        while not self.stopping.is_set():
            self.poll_once()
            self.stopping.wait(self.config.poll_interval)

    def run(self) -> int:
        if not (self.config.receives or self.config.reads):
            log.warning("nem receber nem ler configurados: só mando a fila que já existe")
        if self.config.receives:
            self.start_receiver()
        if self.config.reads:
            repos = sum(len(tool.repos) for tool in self.config.tools)
            log.info(
                "modo ler: %d repositório(s) e %d arquivo(s) do flagd, a cada %gs",
                repos,
                len(self.config.flagd),
                self.config.poll_interval,
            )
            threading.Thread(target=self._poll_loop, name="ler", daemon=True).start()
        log.info("mandando para %s (fila em %s)", self.config.nagare_url, self.queue.dir)
        while not self.stopping.is_set():
            self.flush_once()
            if self.failures:
                # Nagare fora: espera crescente, mesmo que cheguem webhooks (vão para a fila).
                self.stopping.wait(self.backoff())
            else:
                self.wake.wait(self.config.send_interval)
            self.wake.clear()
        if self.server:
            self.server.shutdown()
            self.server.server_close()
        log.info("parado; %d evento(s) ficam na fila", self.queue.size())
        return 0

    def stop(self, *_: Any) -> None:
        self.stopping.set()
        self.wake.set()


# ---------------------------------------------------------------------------
# linha de comando
# ---------------------------------------------------------------------------


def build_parser() -> argparse.ArgumentParser:
    common = argparse.ArgumentParser(add_help=False)
    common.add_argument("--config", help="arquivo JSON (sem segredos; padrão RELAY_CONFIG)")
    parser = argparse.ArgumentParser(
        prog="nagare-relay",
        description="Recebe webhooks e lê as APIs dentro da rede e manda ao Nagare Kanban.",
    )
    parser.add_argument("--version", action="version", version=f"nagare-relay {VERSION}")
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("run", parents=[common], help="receber, ler e mandar até SIGTERM")
    commands.add_parser("flush", parents=[common], help="manda a fila e sai (1 se sobrou)")
    commands.add_parser("poll", parents=[common], help="uma leitura das APIs e um envio")
    commands.add_parser("status", parents=[common], help="fila, recusados e cursores")
    commands.add_parser("check", parents=[common], help="confere a configuração e sai")
    return parser


def main(argv: list[str] | None = None) -> int:
    for stream in (sys.stdout, sys.stderr):
        reconfigure = getattr(stream, "reconfigure", None)
        if reconfigure is not None:
            with contextlib.suppress(ValueError, OSError):
                reconfigure(encoding="utf-8")
    args = build_parser().parse_args(argv)
    logging.basicConfig(
        level=os.environ.get("RELAY_LOG", "INFO").upper(),
        format="%(asctime)s %(levelname)s %(message)s",
        stream=sys.stderr,
    )
    try:
        config = load_config(args.config or os.environ.get("RELAY_CONFIG"))
    except RelayError as exc:
        print(f"erro: {exc}", file=sys.stderr, flush=True)
        return 2

    if args.command == "check":
        print(f"Nagare: {config.nagare_url}")
        print(f"fila: {config.data_dir}")
        print(f"receber: {config.listen or 'desligado'}")
        for tool in config.tools:
            print(f"ler {tool.kind} ({tool.api_url}): {', '.join(tool.repos)}")
            if not tool.token:
                print(f"  {anonymous_reading(tool, config.poll_interval)}")
        for source in config.flagd:
            print(f"ler flagd {source.name} ({source.environment}): {source.location}")
        if not config.tools and not config.flagd:
            print("ler: desligado")
        return 0

    relay = Relay(config)
    if args.command == "status":
        print(
            json.dumps(
                {
                    "queue": relay.queue.size(),
                    "dead": relay.queue.dead_size(),
                    "cursors": relay.state.data["cursors"],
                },
                indent=2,
                ensure_ascii=False,
            )
        )
        return 0
    if args.command == "poll":
        relay.poll_once()
        return 0 if relay.flush_once() else 1
    if args.command == "flush":
        return 0 if relay.flush_once() else 1

    for name in ("SIGTERM", "SIGINT"):
        if hasattr(signal, name):
            signal.signal(getattr(signal, name), relay.stop)
    return relay.run()


if __name__ == "__main__":
    sys.exit(main())
