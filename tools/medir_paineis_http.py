"""Latência dos painéis de fluxo num Nagare de verdade, por HTTP (KAWA-101, M0 do Kawa).

Complementa ``tools/medir_motor.py`` (o motor isolado, num SQLite local): aqui cada painel é
pedido ao Nagare no ar, com o banco, o contêiner e o limite de memória dele. Só faz GET;
não muda nada. O servidor também registra cada pedido no histograma
``nagare_http_latency_seconds`` (``HTTP_LATENCY``), que dá para ler no ``/metrics`` depois.

Uso (homologação de casa, conta de teste por padrão, como o ``nagare-sync``)::

    python -I -X utf8 tools/medir_paineis_http.py --quadro <id> [--quadro <id>] [--repeticoes 5]

Ambiente: ``NAGARE_API`` (padrão ``https://sr03:8443/nagare/kanban/api/v1``), ``NAGARE_EMAIL`` e
``NAGARE_PASSWORD`` (padrão: a conta de teste ``nagare.master`` da homologação de casa).
"""

from __future__ import annotations

import argparse
import json
import os
import ssl
import statistics
import time
import urllib.parse
from http.client import HTTPSConnection
from typing import Any

API = os.environ.get("NAGARE_API", "https://sr03:8443/nagare/kanban/api/v1")
#: certificado da autoridade local da homologação de casa
CTX = ssl._create_unverified_context()

PAINEIS = (
    "summary",
    "aging",
    "throughput",
    "cfd",
    "flow-efficiency",
    "distribution",
    "scatter",
    "blockers",
    "demand",
    "littles-law",
    "rework",
    "kmm",
    "discard",
    "forecast",
)


_URL = urllib.parse.urlsplit(API)
#: Uma conexão só, mantida aberta: sem ela cada pedido paga o DNS e o TLS de novo (no
#: Windows, o nome ``sr03`` leva uns 2 s para resolver), e o tempo deixa de ser o do painel.
_CONEXAO = HTTPSConnection(_URL.hostname or "", _URL.port or 443, context=CTX, timeout=120)


def pedir(metodo: str, caminho: str, token: str | None, corpo: Any = None) -> Any:
    dados = json.dumps(corpo).encode() if corpo is not None else None
    cabecalhos = {"Accept": "application/json"}
    if dados:
        cabecalhos["Content-Type"] = "application/json"
    if token:
        cabecalhos["Authorization"] = "Bearer " + token
    _CONEXAO.request(metodo, _URL.path + caminho, body=dados, headers=cabecalhos)
    resposta = _CONEXAO.getresponse()
    corpo_resposta = resposta.read()
    if resposta.status >= 400:
        raise RuntimeError(f"{metodo} {caminho}: HTTP {resposta.status}")
    return json.loads(corpo_resposta or b"{}")


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--quadro", action="append", required=True)
    parser.add_argument("--repeticoes", type=int, default=5)
    parser.add_argument("--json", help="grava o resultado neste arquivo")
    args = parser.parse_args()

    email = os.environ.get("NAGARE_EMAIL", "nagare.master@grupo-sr.com.br")
    senha = os.environ.get("NAGARE_PASSWORD", "teste12345")
    token = pedir("POST", "/auth/login", None, {"email": email, "password": senha})["access_token"]
    rotas = [f"/boards/{{id}}/metrics/{p}" for p in PAINEIS] + ["/boards/{id}/triage"]
    resultado: dict[str, Any] = {"api": API, "repeticoes": args.repeticoes, "quadros": {}}
    for quadro in args.quadro:
        nome = pedir("GET", f"/boards/{quadro}", token).get("name")
        print(f"\n== {nome} ({quadro})", flush=True)
        medidas: dict[str, Any] = {}
        for rota in rotas:
            caminho = rota.replace("{id}", quadro)
            pedir("GET", caminho, token)  # aquece
            tempos = []
            for _ in range(args.repeticoes):
                inicio = time.perf_counter()
                pedir("GET", caminho, token)
                tempos.append((time.perf_counter() - inicio) * 1000.0)
            medidas[rota] = {
                "mediana_ms": statistics.median(tempos),
                "min_ms": min(tempos),
                "max_ms": max(tempos),
            }
            print(f"{rota:44} {statistics.median(tempos):8.1f} ms", flush=True)
        resultado["quadros"][quadro] = {"nome": nome, "rotas": medidas}
    if args.json:
        with open(args.json, "w", encoding="utf-8") as saida:
            json.dump(resultado, saida, ensure_ascii=False, indent=1)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
