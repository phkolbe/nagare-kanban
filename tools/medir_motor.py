"""Mede a latência por painel e a memória do motor de fluxo (KAWA-101, M0 do Kawa).

A linha de base para comparar depois da extração do ``backend/app/flow`` para o pacote
Kawa (KAWA-D6). Usa o mesmo gerador determinístico do teste de referência
(``tests/referencia_motor_dados.py``) num SQLite próprio, em três volumes:

* ``pequeno``: o quadro do teste (30 semanas, cerca de 245 cartões);
* ``medio``: 52 semanas com o triplo das chegadas (cerca de 1,1 mil cartões);
* ``grande``: 104 semanas com seis vezes as chegadas (cerca de 4,4 mil cartões).

Cada painel é medido como o router o serve: o ``MetricsContext`` lido do banco e o cálculo.
Também mede ``só o cálculo`` de cada painel, sobre um contexto já lido: é a parte que sai
para o Kawa. O tempo é a mediana de ``--repeticoes`` rodadas intercaladas (cada rodada passa
por todos os painéis, para a deriva da máquina não pesar em quem vem primeiro), sem o
``tracemalloc`` (que atrasa tudo);
o pico de memória do Python vem de uma rodada à parte com ``tracemalloc``. No fim sai o pico
de memória do processo (o que o limite do contêiner enxerga: 256 MB na hml, 384 MB em
produção).

Uso::

    uv run python tools/medir_motor.py                    # os três volumes, tabela na tela
    uv run python tools/medir_motor.py --volumes pequeno --repeticoes 3 --json saida.json
"""

from __future__ import annotations

import argparse
import asyncio
import gc
import json
import os
import platform
import statistics
import sys
import tempfile
import time
import tracemalloc
from collections.abc import Callable
from datetime import UTC, datetime
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo

RAIZ = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(RAIZ), str(RAIZ / "tests")]
os.environ.setdefault("NAGARE_IGNORE_DOTENV", "1")

from backend.app import upstream  # noqa: E402
from backend.app.db import Database as AppDatabase  # noqa: E402
from backend.app.db import iso, migrate_sync  # noqa: E402
from backend.app.flow import forecast, metrics, xmr  # noqa: E402
from backend.app.flow.impact import impact_report  # noqa: E402
from backend.app.flow.kmm import compute_kmm  # noqa: E402
from backend.app.flow.metrics import MetricsContext  # noqa: E402

from referencia_motor_dados import AGORA, FUSO, MUDANCA, Quadro, montar  # noqa: E402
from sqlhelper import connect  # noqa: E402

VOLUMES: dict[str, dict[str, int]] = {
    "pequeno": {"escala": 1, "semanas": 30},
    "medio": {"escala": 3, "semanas": 52},
    "grande": {"escala": 6, "semanas": 104},
}
SEMENTE = 20260816
#: A janela padrão dos painéis (90 dias até o relógio), como a tela abre.
JANELA = {"now": AGORA}


# ---------------------------------------------------------------------------
# memória do processo
# ---------------------------------------------------------------------------


def memoria_processo() -> dict[str, float | None]:
    """``{atual_mb, pico_mb}`` do processo (conjunto de trabalho no Windows, RSS no Linux)."""
    if sys.platform == "win32":
        import ctypes
        from ctypes import wintypes

        class Contadores(ctypes.Structure):
            _fields_ = [
                ("cb", wintypes.DWORD),
                ("PageFaultCount", wintypes.DWORD),
                ("PeakWorkingSetSize", ctypes.c_size_t),
                ("WorkingSetSize", ctypes.c_size_t),
                ("QuotaPeakPagedPoolUsage", ctypes.c_size_t),
                ("QuotaPagedPoolUsage", ctypes.c_size_t),
                ("QuotaPeakNonPagedPoolUsage", ctypes.c_size_t),
                ("QuotaNonPagedPoolUsage", ctypes.c_size_t),
                ("PagefileUsage", ctypes.c_size_t),
                ("PeakPagefileUsage", ctypes.c_size_t),
            ]

        contadores = Contadores()
        contadores.cb = ctypes.sizeof(Contadores)
        psapi = ctypes.WinDLL("psapi")
        kernel = ctypes.WinDLL("kernel32")
        kernel.GetCurrentProcess.restype = wintypes.HANDLE
        psapi.GetProcessMemoryInfo.argtypes = [
            wintypes.HANDLE,
            ctypes.POINTER(Contadores),
            wintypes.DWORD,
        ]
        psapi.GetProcessMemoryInfo.restype = wintypes.BOOL
        psapi.GetProcessMemoryInfo(
            kernel.GetCurrentProcess(), ctypes.byref(contadores), contadores.cb
        )
        mega = 1024 * 1024
        return {
            "atual_mb": contadores.WorkingSetSize / mega,
            "pico_mb": contadores.PeakWorkingSetSize / mega,
        }
    import resource

    pico = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss / 1024  # KB no Linux
    atual = None
    try:
        with open("/proc/self/statm", encoding="ascii") as statm:
            atual = int(statm.read().split()[1]) * os.sysconf("SC_PAGE_SIZE") / 1024 / 1024
    except OSError:
        pass
    return {"atual_mb": atual, "pico_mb": pico}


# ---------------------------------------------------------------------------
# o banco
# ---------------------------------------------------------------------------


def montar_banco(pasta: Path, nome: str) -> tuple[str, dict[str, Quadro]]:
    caminho = pasta / f"{nome}.db"
    url = f"sqlite+aiosqlite:///{caminho.as_posix()}"
    migrate_sync(url)
    db = connect(url)
    try:
        quadros = montar(db, **VOLUMES[nome])
    finally:
        db.close()
    return url, quadros


def com_sessao(url: str, funcao: Callable[[Any], Any]) -> Any:
    async def rodar() -> Any:
        database = AppDatabase(url)
        try:
            async with database.sessions() as sessao:
                return await funcao(sessao)
        finally:
            await database.dispose()

    return asyncio.run(rodar())


def sincrono(url: str, funcao: Callable[[Any], Any]) -> Any:
    return com_sessao(url, lambda sessao: sessao.run_sync(funcao))


def contexto(url: str, quadro: Quadro) -> MetricsContext:
    return sincrono(url, lambda s: MetricsContext(s, quadro.linha, **JANELA))


# ---------------------------------------------------------------------------
# os painéis
# ---------------------------------------------------------------------------


def paineis(url: str, quadro: Quadro) -> dict[str, Callable[[], Any]]:
    """Cada painel como o router serve: contexto lido do banco e o cálculo."""

    def com_contexto(funcao: Callable[[MetricsContext], Any]) -> Callable[[], Any]:
        return lambda: funcao(contexto(url, quadro))

    def amostras() -> list[int]:
        ctx = contexto(url, quadro)
        entregas = [iso(r.delivered_at) for r in ctx.records if r.delivered_at is not None]
        return forecast.weekly_throughput_from_deliveries(
            entregas, zone=ZoneInfo(FUSO), weeks=12, end=AGORA
        )

    def impacto() -> Any:
        inicio = datetime(2026, 6, 1, 3, tzinfo=UTC)
        return sincrono(
            url,
            lambda s: impact_report(
                s, [quadro.linha], start=inicio, end=AGORA, change=MUDANCA, now=AGORA
            ),
        )

    def triagem() -> Any:
        async def ler(s: Any) -> Any:
            return await upstream.triage(s, quadro.linha)

        return com_sessao(url, ler)

    def descartes() -> Any:
        async def ler(s: Any) -> Any:
            inicio = datetime(2026, 6, 1, 3, tzinfo=UTC)
            return await upstream.discard_stats(s, quadro.linha, inicio, AGORA)

        return com_sessao(url, ler)

    colunas = forecast.column_specs_from_rows(contexto(url, quadro).all_columns)

    return {
        "contexto (só a leitura)": lambda: contexto(url, quadro),
        "summary": com_contexto(metrics.summary),
        "aging": com_contexto(metrics.aging),
        "throughput": com_contexto(metrics.throughput),
        "cfd": com_contexto(metrics.cfd),
        "flow_efficiency": com_contexto(metrics.flow_efficiency),
        "distribution": com_contexto(metrics.distribution),
        "scatter": com_contexto(metrics.scatter),
        "blockers": com_contexto(metrics.blockers),
        "demand": com_contexto(metrics.demand),
        "littles_law": com_contexto(metrics.littles_law),
        "rework": com_contexto(metrics.rework),
        "kmm": com_contexto(compute_kmm),
        "xmr": com_contexto(xmr.xmr),
        "impact": impacto,
        "upstream triage": triagem,
        "upstream discard_stats": descartes,
        "monte carlo quando (10 mil)": lambda: forecast.monte_carlo_when(
            amostras(), 60, seed=SEMENTE, start_date="2026-12-01"
        ),
        "monte carlo quantos (10 mil)": lambda: forecast.monte_carlo_how_many(
            amostras(), 42, seed=SEMENTE, start_date="2026-12-01"
        ),
        "simulador (12 semanas)": lambda: forecast.simulate_flow(
            colunas, weeks=12, arrival_rate=8.0, seed=SEMENTE
        ),
    }


def calculos(ctx: MetricsContext) -> dict[str, Callable[[], Any]]:
    """Só o cálculo, sobre um contexto já lido: a parte que sai para o Kawa."""
    entregas = [iso(r.delivered_at) for r in ctx.records if r.delivered_at is not None]
    amostras = forecast.weekly_throughput_from_deliveries(
        entregas, zone=ZoneInfo(FUSO), weeks=12, end=AGORA
    )
    funcoes: dict[str, Callable[[MetricsContext], Any]] = {
        "summary": metrics.summary,
        "aging": metrics.aging,
        "throughput": metrics.throughput,
        "cfd": metrics.cfd,
        "flow_efficiency": metrics.flow_efficiency,
        "distribution": metrics.distribution,
        "scatter": metrics.scatter,
        "blockers": metrics.blockers,
        "demand": metrics.demand,
        "littles_law": metrics.littles_law,
        "rework": metrics.rework,
        "kmm": compute_kmm,
        "xmr": xmr.xmr,
    }
    out: dict[str, Callable[[], Any]] = {
        f"só o cálculo: {nome}": (lambda f=f: f(ctx)) for nome, f in funcoes.items()
    }
    out["só o cálculo: monte carlo quando (10 mil)"] = lambda: forecast.monte_carlo_when(
        amostras, 60, seed=SEMENTE, start_date="2026-12-01"
    )
    out["só o cálculo: monte carlo quantos (10 mil)"] = lambda: forecast.monte_carlo_how_many(
        amostras, 42, seed=SEMENTE, start_date="2026-12-01"
    )
    return out


def medir_todos(funcoes: dict[str, Callable[[], Any]], repeticoes: int) -> dict[str, Any]:
    """Tempos intercalados (uma rodada passa por todos os painéis), para que a deriva da
    máquina não pese mais em quem vem primeiro; depois o pico do Python, um a um."""
    for funcao in funcoes.values():
        funcao()  # aquece (imports tardios, caches do SQLAlchemy)
    tempos: dict[str, list[float]] = {nome: [] for nome in funcoes}
    for _ in range(repeticoes):
        for nome, funcao in funcoes.items():
            gc.collect()
            inicio = time.perf_counter()
            funcao()
            tempos[nome].append((time.perf_counter() - inicio) * 1000.0)
    saida: dict[str, Any] = {}
    for nome, funcao in funcoes.items():
        gc.collect()
        tracemalloc.start()
        funcao()
        _, pico = tracemalloc.get_traced_memory()
        tracemalloc.stop()
        saida[nome] = {
            "mediana_ms": statistics.median(tempos[nome]),
            "min_ms": min(tempos[nome]),
            "max_ms": max(tempos[nome]),
            "pico_python_mb": pico / 1024 / 1024,
        }
    return saida


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--volumes", nargs="+", default=list(VOLUMES), choices=list(VOLUMES))
    parser.add_argument("--repeticoes", type=int, default=5)
    parser.add_argument("--json", type=Path, help="grava o resultado neste arquivo")
    args = parser.parse_args()

    resultado: dict[str, Any] = {
        "quando": datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "python": platform.python_version(),
        "plataforma": platform.platform(),
        "processador": platform.processor() or platform.machine(),
        "repeticoes": args.repeticoes,
        "memoria_inicial": memoria_processo(),
        "volumes": {},
    }
    with tempfile.TemporaryDirectory(prefix="medir-motor-") as pasta:
        for nome in args.volumes:
            url, quadros = montar_banco(Path(pasta), nome)
            quadro = quadros["referencia"]
            ctx = contexto(url, quadro)
            volume: dict[str, Any] = {
                **VOLUMES[nome],
                "cartoes": len(quadro.cartoes),
                "no_contexto": len(ctx.records),
                "entregues": sum(1 for r in ctx.records if r.delivered_at is not None),
                "movimentos": sum(len(c.passos) for c in quadro.cartoes),
                "paineis": {},
            }
            print(
                f"\n== {nome}: {volume['cartoes']} cartões, {volume['movimentos']} movimentos",
                flush=True,
            )
            funcoes = {**paineis(url, quadro), **calculos(ctx)}
            volume["paineis"] = medir_todos(funcoes, args.repeticoes)
            del ctx, funcoes
            for painel, medida in volume["paineis"].items():
                print(
                    f"{painel:46} {medida['mediana_ms']:9.1f} ms (mín. {medida['min_ms']:8.1f})"
                    f"   pico Python {medida['pico_python_mb']:7.1f} MB",
                    flush=True,
                )
            volume["memoria_processo"] = memoria_processo()
            resultado["volumes"][nome] = volume
    resultado["memoria_final"] = memoria_processo()
    print(f"\nmemória do processo: {resultado['memoria_final']}")
    if args.json:
        args.json.write_text(
            json.dumps(resultado, ensure_ascii=False, indent=1) + "\n", encoding="utf-8"
        )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
