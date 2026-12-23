"""Rede de segurança do motor de fluxo (KAWA-101, M0 do Kawa, decisão KAWA-D6).

Fixa os números que o ``backend/app/flow`` (e o ``upstream.py``) dão **hoje**, antes que o
motor saia para o pacote Kawa. Depois da extração, o mesmo teste tem de passar sem tocar nos
arquivos de referência; um número que mudar de propósito (o M1 corrige o ``span_weeks``,
KAWA-D8; o M4 unifica percentil, semana e base do SLE) muda a referência no mesmo passo,
com a diferença explicada.

Como funciona:

* os dados vêm de :mod:`referencia_motor_dados`, gravados num SQLite **próprio** deste
  módulo (não no banco semeado da suíte), com o relógio (``AGORA``), o fuso do workspace
  (``America/Sao_Paulo``) e o idioma (inglês, o padrão do catálogo) explícitos;
* cada painel vira um JSON em ``tests/referencia_motor/``; o teste compara campo a campo,
  números com tolerância relativa de 1e-9 (só para o ruído de ponto flutuante);
* para gravar de novo (só quando a mudança de número for decidida)::

      NAGARE_REFERENCIA_GRAVAR=1 uv run pytest tests/test_referencia_motor.py

Além dos instantâneos, há testes explícitos para o que precisa ser lido: os dois percentis,
as definições de semana, as duas bases do SLE, a amostra baixa, a semana vazia e o
comportamento atual (com o defeito) do ``span_weeks``.
"""

from __future__ import annotations

import asyncio
import dataclasses
import json
import math
import os
from collections.abc import Callable, Iterator
from datetime import UTC, date, datetime, timedelta
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo

import pytest
from backend.app import upstream
from backend.app.db import Database as AppDatabase
from backend.app.db import iso, migrate_sync
from backend.app.flow import forecast, xmr
from backend.app.flow.adapter import board_flows, load_stays
from backend.app.flow.impact import anonymise, impact_report
from backend.app.flow.intervals import (
    card_intervals,
    first_reach_times,
    lead_times,
    reached_by,
    touch_wait,
)
from backend.app.flow.kmm import compute_kmm
from backend.app.flow.metrics import (
    MetricsContext,
    aging,
    blockers,
    cfd,
    demand,
    distribution,
    flow_efficiency,
    littles_law,
    percentile,
    percentile_set,
    rework,
    scatter,
    summary,
    throughput,
)
from backend.app.texts import EN, current_locale

from referencia_motor_dados import (
    AGORA,
    FUSO,
    INICIO,
    JANELA_ATE,
    JANELA_DE,
    MUDANCA,
    Quadro,
    montar,
)
from sqlhelper import connect

PASTA = Path(__file__).with_name("referencia_motor")
GRAVAR = os.environ.get("NAGARE_REFERENCIA_GRAVAR") == "1"
#: A semente do Nagare para o Monte Carlo e o simulador.
SEMENTE = 20260816
FUSO_TZ = ZoneInfo(FUSO)
TOLERANCIA = 1e-9


# ---------------------------------------------------------------------------
# instantâneos
# ---------------------------------------------------------------------------


def _serializar(valor: Any) -> Any:
    if isinstance(valor, datetime):
        return iso(valor)
    if isinstance(valor, date):
        return valor.isoformat()
    if dataclasses.is_dataclass(valor) and not isinstance(valor, type):
        return dataclasses.asdict(valor)
    if isinstance(valor, set | frozenset):
        return sorted(valor)
    raise TypeError(f"não sei gravar {type(valor).__name__}")


def _normal(valor: Any) -> Any:
    return json.loads(json.dumps(valor, ensure_ascii=False, default=_serializar))


def _diferencas(esperado: Any, atual: Any, caminho: str) -> Iterator[str]:
    numero = (int, float)
    if isinstance(esperado, bool) or isinstance(atual, bool):
        if esperado is not atual:
            yield f"{caminho}: esperado {esperado!r}, veio {atual!r}"
    elif isinstance(esperado, numero) and isinstance(atual, numero):
        if type(esperado) is not type(atual) or not math.isclose(
            esperado, atual, rel_tol=TOLERANCIA, abs_tol=1e-12
        ):
            yield f"{caminho}: esperado {esperado!r}, veio {atual!r}"
    elif isinstance(esperado, dict) and isinstance(atual, dict):
        for chave in sorted(set(esperado) | set(atual)):
            if chave not in atual:
                yield f"{caminho}.{chave}: sumiu"
            elif chave not in esperado:
                yield f"{caminho}.{chave}: apareceu ({atual[chave]!r:.80})"
            else:
                yield from _diferencas(esperado[chave], atual[chave], f"{caminho}.{chave}")
    elif isinstance(esperado, list) and isinstance(atual, list):
        if len(esperado) != len(atual):
            yield f"{caminho}: {len(esperado)} itens esperados, vieram {len(atual)}"
        for indice, (a, b) in enumerate(zip(esperado, atual, strict=False)):
            yield from _diferencas(a, b, f"{caminho}[{indice}]")
    elif esperado != atual:
        yield f"{caminho}: esperado {esperado!r:.120}, veio {atual!r:.120}"


def conferir(nome: str, valor: Any) -> None:
    """Compara ``valor`` com ``referencia_motor/<nome>.json`` (ou grava, com a variável)."""
    atual = _normal(valor)
    arquivo = PASTA / f"{nome}.json"
    if GRAVAR:
        PASTA.mkdir(exist_ok=True)
        texto = json.dumps(atual, ensure_ascii=False, indent=1, sort_keys=True)
        arquivo.write_text(texto + "\n", encoding="utf-8", newline="\n")
        return
    assert arquivo.exists(), (
        f"falta a referência {arquivo.name}; grave com NAGARE_REFERENCIA_GRAVAR=1"
    )
    esperado = json.loads(arquivo.read_text(encoding="utf-8"))
    achadas = list(_diferencas(esperado, atual, nome))
    assert not achadas, f"{len(achadas)} diferença(s):\n" + "\n".join(achadas[:25])


# ---------------------------------------------------------------------------
# o banco e o contexto
# ---------------------------------------------------------------------------


@pytest.fixture(scope="module")
def referencia(tmp_path_factory: pytest.TempPathFactory) -> tuple[str, dict[str, Quadro]]:
    """O banco próprio do módulo: migrado, vazio e com os três quadros de referência."""
    caminho = tmp_path_factory.mktemp("referencia-motor") / "referencia.db"
    url = f"sqlite+aiosqlite:///{caminho.as_posix()}"
    migrate_sync(url)
    db = connect(url)
    try:
        quadros = montar(db)
    finally:
        db.close()
    return url, quadros


@pytest.fixture(autouse=True)
def _em_ingles() -> Iterator[None]:
    """O idioma explícito: os rótulos saem em inglês, a chave do catálogo."""
    token = current_locale.set(EN)
    yield
    current_locale.reset(token)


def com_sessao(url: str, funcao: Callable[[Any], Any]) -> Any:
    """Roda ``await funcao(sessão assíncrona)`` num banco aberto e fechado só para isso."""

    async def rodar() -> Any:
        database = AppDatabase(url)
        try:
            async with database.sessions() as sessao:
                return await funcao(sessao)
        finally:
            await database.dispose()

    return asyncio.run(rodar())


def sincrono(url: str, funcao: Callable[[Any], Any]) -> Any:
    """Roda ``funcao(sessão síncrona)``, como os routers fazem com ``run_sync``."""
    return com_sessao(url, lambda sessao: sessao.run_sync(funcao))


def contexto(url: str, quadro: Quadro, **filtros: Any) -> MetricsContext:
    opcoes = {"frm": JANELA_DE, "to": JANELA_ATE, "now": AGORA, **filtros}
    return sincrono(url, lambda s: MetricsContext(s, quadro.linha, **opcoes))


@pytest.fixture(scope="module")
def contextos(referencia: tuple[str, dict[str, Quadro]]) -> dict[str, MetricsContext]:
    url, quadros = referencia
    return {nome: contexto(url, quadro) for nome, quadro in quadros.items()}


QUADROS = ("referencia", "baixa", "vazio")


# ---------------------------------------------------------------------------
# o cenário em si
# ---------------------------------------------------------------------------


def test_cenario_com_relogio_e_fuso_explicitos(
    contextos: dict[str, MetricsContext], referencia: tuple[str, dict[str, Quadro]]
) -> None:
    _, quadros = referencia
    ctx = contextos["referencia"]
    assert str(ctx.zone) == FUSO
    assert ctx.now == AGORA
    # a janela "até 30/11" vai até a meia-noite de São Paulo (03h UTC), KAWA-D10
    assert ctx.as_of == datetime(2026, 12, 1, 2, 59, 59, 999999, tzinfo=UTC)
    # o tamanho do cenário: se o gerador mudar, as referências todas mudam com ele
    # 224 do gerador + 21 das duas cargas; 39 saíram (33 descartes, 6 abortos) e são
    # arquivados, então o contexto vê 206; 147 + 21 entregues
    cartoes = quadros["referencia"].cartoes
    assert len(cartoes) == 245
    assert sum(1 for c in cartoes if c.exit_kind == "discarded") == 33
    assert sum(1 for c in cartoes if c.exit_kind == "aborted") == 6
    assert len(ctx.records) == 206
    assert sum(1 for r in ctx.records if r.delivered_at is not None) == 168
    assert len(contextos["baixa"].records) == 4
    assert contextos["vazio"].records == []


# ---------------------------------------------------------------------------
# intervals: permanências, lead times, toque e espera
# ---------------------------------------------------------------------------


def test_intervalos_de_um_cartao_montado_a_mao() -> None:
    """Fora de ordem, com retorno e em curso: a reconstrução e as somas, número a número."""
    colunas = {
        "q": {"name": "Fila", "kind": "queue", "segment": "downstream", "position": 1},
        "a": {"name": "Fazendo", "kind": "activity", "segment": "downstream", "position": 2},
        "d": {"name": "Feito", "kind": "done", "segment": "downstream", "position": 3},
    }
    cartao = {
        "id": "c1",
        "created_at": "2026-03-02T12:00:00Z",
        "committed_at": "2026-03-02T12:00:00Z",
        "delivered_at": None,
    }
    movimentos = [  # fora de ordem de propósito
        {"to_column_id": "a", "moved_at": "2026-03-03T12:00:00Z"},
        {"to_column_id": "q", "moved_at": "2026-03-02T12:00:00Z"},
        {"to_column_id": "q", "moved_at": "2026-03-04T00:00:00Z"},
        {"to_column_id": "a", "moved_at": "2026-03-05T06:00:00Z"},
    ]
    intervalos = card_intervals(cartao, movimentos, colunas, now="2026-03-06T06:00:00Z")
    assert [(i.column_id, i.seconds, i.visit, i.is_open) for i in intervalos] == [
        ("q", 86400.0, 1, False),
        ("a", 43200.0, 1, False),
        ("q", 108000.0, 2, False),
        ("a", 86400.0, 2, True),
    ]
    divisao = touch_wait(cartao, intervalos)
    assert divisao.touch_seconds == 129600.0
    assert divisao.wait_seconds == 194400.0
    assert divisao.flow_efficiency == pytest.approx(40.0)  # em por cento
    conferir("intervalos-a-mao", [i.as_dict() for i in intervalos] + [divisao.as_dict()])


def test_intervalos_do_quadro(referencia: tuple[str, dict[str, Quadro]]) -> None:
    url, quadros = referencia
    quadro = quadros["referencia"]
    fluxos, colunas = sincrono(url, lambda s: board_flows(s, quadro.id, now=AGORA))
    por_cartao = []
    for fluxo in fluxos:
        por_cartao.append(
            {
                "key": fluxo.card["key"],
                "lead": lead_times(fluxo.card).as_dict(),
                "lead_with_envelope": lead_times(fluxo.card, True).as_dict(),
                "touch_wait": touch_wait(fluxo.card, fluxo.intervals).as_dict(),
                "touch_wait_with_envelope": touch_wait(fluxo.card, fluxo.intervals, True).as_dict(),
                "intervals": [i.as_dict() for i in fluxo.intervals],
            }
        )
    ordem = [c["id"] for c in sorted(colunas.values(), key=lambda c: c["position"])]
    alcance = first_reach_times(fluxos, ordem)
    segundas = [INICIO + timedelta(weeks=n) for n in range(31)]
    cfd_semanal = [[reached_by(serie, segunda) for serie in alcance] for segunda in segundas]
    conferir("intervalos-quadro", {"cards": por_cartao, "reach_by_monday": cfd_semanal})


# ---------------------------------------------------------------------------
# metrics: idade, vazão, CFD, eficiência, Little, bloqueios, retrabalho, SLE
# ---------------------------------------------------------------------------

PAINEIS: dict[str, Callable[[MetricsContext], Any]] = {
    "summary": summary,
    "aging": aging,
    "throughput_week": lambda c: throughput(c, "week"),
    "throughput_day": lambda c: throughput(c, "day", rolling=7),
    "throughput_month": lambda c: throughput(c, "month", rolling=3),
    "cfd": cfd,
    "cfd_day": lambda c: cfd(c, "day"),
    "flow_efficiency": flow_efficiency,
    "distribution": distribution,
    "distribution_system": lambda c: distribution(c, 2.0, "system"),
    "scatter": scatter,
    "scatter_system": lambda c: scatter(c, "system"),
    "scatter_discovery": lambda c: scatter(c, "discovery"),
    "blockers": blockers,
    "demand": demand,
    "littles_law": littles_law,
    "rework": rework,
    "kmm": compute_kmm,
}


@pytest.mark.parametrize("nome_quadro", QUADROS)
def test_metricas(contextos: dict[str, MetricsContext], nome_quadro: str) -> None:
    ctx = contextos[nome_quadro]
    conferir(f"metricas-{nome_quadro}", {nome: painel(ctx) for nome, painel in PAINEIS.items()})


FILTROS: dict[str, dict[str, Any]] = {
    "upstream": {"segment": "upstream"},
    "downstream": {"segment": "downstream"},
    "with_envelope": {"include_envelope": True},
    "expedite": {"service_class": "expedite"},
    "project_plt": {"project_id": "00000000-0000-7000-8400-000000000001"},
    "default_window": {"frm": None, "to": None},
    "past_window": {"frm": "2026-07-01", "to": "2026-08-31"},
}


@pytest.mark.parametrize("filtro", list(FILTROS))
def test_metricas_com_filtros(referencia: tuple[str, dict[str, Quadro]], filtro: str) -> None:
    url, quadros = referencia
    ctx = contexto(url, quadros["referencia"], **FILTROS[filtro])
    conferir(
        f"metricas-filtro-{filtro}",
        {
            "summary": summary(ctx),
            "aging": aging(ctx),
            "throughput_week": throughput(ctx, "week"),
            "flow_efficiency": flow_efficiency(ctx),
            "littles_law": littles_law(ctx),
        },
    )


def test_amostra_baixa_e_semana_vazia(contextos: dict[str, MetricsContext]) -> None:
    ctx = contextos["baixa"]
    vazao = throughput(ctx, "week")
    assert vazao["low_confidence"] is True
    # BAI-1 na semana de 02/11 e BAI-2 na de 16/11: a semana de 09/11 é um zero, não some
    pontos = {p["x"]: p["y"] for p in vazao["series"][0]["points"]}
    assert pontos["2026-11-02"] == 1
    assert pontos["2026-11-09"] == 0
    assert pontos["2026-11-16"] == 1
    # sem SLE no quadro não há atendimento: a tela mostra "—", não 0,0 % (KAWA-D22)
    assert scatter(ctx)["meta"]["sle_days"] is None
    assert scatter(ctx)["meta"]["sle_attainment_pct"] is None
    # o quadro vazio responde sem quebrar e sem inventar número
    vazio = contextos["vazio"]
    assert summary(vazio)["sample_size"] == 0
    assert littles_law(vazio)["low_confidence"] is True


# ---------------------------------------------------------------------------
# os dois percentis e as cinco semanas (unificados só no M4)
# ---------------------------------------------------------------------------

AMOSTRAS_PERCENTIL: dict[str, list[float]] = {
    "vazia": [],
    "um": [3.0],
    "dois": [1.0, 4.0],
    "empate": [2.0, 2.0, 2.0, 5.0],
    "dez": [0.5, 1.25, 2.0, 2.0, 3.3, 4.0, 5.5, 7.0, 11.0, 19.75],
    "inteiros": [0, 1, 1, 2, 3, 3, 3, 4, 6, 9, 12],
}


def test_os_dois_percentis() -> None:
    saida = {}
    for nome, valores in AMOSTRAS_PERCENTIL.items():
        saida[nome] = {
            "metrics.percentile": {p: percentile(valores, p) for p in (0, 50, 70, 85, 95, 100)},
            "metrics.percentile_set": percentile_set(valores),
            "forecast.percentile": {
                p: forecast.percentile(valores, p) for p in (0, 50, 70, 85, 95, 100)
            },
            "forecast.percentile_nearest": {
                p: forecast.percentile(valores, p, interpolate=False)
                for p in (0, 50, 70, 85, 95, 100)
            },
            "forecast.percentiles": forecast.percentiles(valores),
            "forecast.percentiles_nearest": forecast.percentiles(valores, interpolate=False),
        }
    conferir("percentis", saida)
    dez = AMOSTRAS_PERCENTIL["dez"]
    # a mesma interpolação linear; o arredondamento é que difere (4 casas contra 2)
    assert percentile_set(dez)["p95"] == 15.8125
    assert forecast.percentiles(dez)["p95"] == 15.81
    # o "mais próximo" do forecast não interpola
    assert forecast.percentile(dez, 85, interpolate=False) == 11.0


def test_tempo_por_coluna_sai_das_datas(referencia: tuple[str, dict[str, Quadro]]) -> None:
    """A Previsão e o REP-11 leem as datas dos movimentos, não os segundos gravados (KAWA-D23)."""
    from sqlalchemy import text

    url, quadros = referencia
    quadro = quadros["referencia"].id

    def ler(s: Any) -> tuple[Any, Any, Any]:
        antes = (load_stays(s, quadro), forecast.board_history(s, quadro)["observed_service_days"])
        s.execute(text("UPDATE card_movements SET seconds_in_from_column = NULL"))
        depois = (load_stays(s, quadro), forecast.board_history(s, quadro)["observed_service_days"])
        s.rollback()
        fluxos, _colunas = board_flows(s, quadro, now=AGORA)
        return antes, depois, fluxos

    antes, depois, fluxos = sincrono(url, ler)
    assert antes == depois
    assert antes[1]
    # e batem com as visitas terminadas de cada cartão no quadro
    esperado = {
        (i.column_id, i.exited, i.seconds)
        for fluxo in fluxos
        for i in fluxo.intervals
        if i.exited is not None and not i.is_terminal and fluxo.card.get("exit_kind") is None
    }
    assert esperado
    assert esperado <= set(antes[0])


def test_a_semana_e_uma_so(contextos: dict[str, MetricsContext]) -> None:
    """Uma entrega na segunda 30/11 à 01h UTC é domingo 22h em São Paulo: cai na semana de
    23/11 nas Métricas, no XmR e na previsão (KAWA-D10, segunda 00h no fuso do workspace).
    Até o M1 cada módulo tinha a sua semana (análise do motor, l.92)."""
    from backend.app.flow.metrics import _period_start

    momento = datetime(2026, 11, 30, 1, 0, 0, tzinfo=UTC)
    ctx = contextos["referencia"]
    segunda = datetime(2026, 11, 23, 3, 0, 0, tzinfo=UTC)  # 23/11 00h em São Paulo
    assert _period_start(momento, "week", ctx.calendar) == segunda
    assert xmr._week_start(momento, ctx) == segunda
    # a previsão conta semanas inteiras do calendário até o fim pedido: a de 16/11 com
    # uma entrega e a de 23/11 com duas; a de 30/11 ainda não terminou em AGORA
    assert forecast.weekly_throughput_from_deliveries(
        ["2026-11-16T12:00:00Z", "2026-11-23T11:00:00Z", iso(momento)], zone=ctx.zone, end=AGORA
    ) == [1, 2]
    # com a semana de UTC, a última entrega iria para a semana de 30/11, ainda aberta
    assert forecast.weekly_throughput_from_deliveries(
        ["2026-11-16T12:00:00Z", "2026-11-23T11:00:00Z", iso(momento)], zone=UTC, end=AGORA
    ) == [1, 1]


# ---------------------------------------------------------------------------
# SLE: duas bases (cliente no metrics, sistema no impact)
# ---------------------------------------------------------------------------


def test_sle_tem_duas_bases(
    contextos: dict[str, MetricsContext], referencia: tuple[str, dict[str, Quadro]]
) -> None:
    url, quadros = referencia
    ctx = contextos["referencia"]
    entregues = ctx.delivered_between()
    cliente = [r.lead.customer_days for r in entregues if r.lead.customer_days is not None]
    sle = quadros["referencia"].linha["sle_days"]
    esperado_cliente = round(sum(1 for v in cliente if v <= sle) / len(cliente) * 100.0, 1)
    meta = scatter(ctx)["meta"]
    assert meta["sle_attainment_pct"] == esperado_cliente

    inicio = datetime(2026, 6, 1, tzinfo=UTC)
    fim = datetime(2026, 11, 30, 23, 59, 59, tzinfo=UTC)
    relatorio = sincrono(
        url,
        lambda s: impact_report(s, [quadros["referencia"].linha], start=inicio, end=fim, now=AGORA),
    )
    sistema = [r.lead.system_days for r in entregues if r.lead.system_days is not None]
    esperado_sistema = round(sum(1 for v in sistema if v <= sle) / len(sistema) * 100.0, 1)
    impacto = relatorio["boards"][0]["sle"]
    assert impacto["days"] == sle
    # a base do impacto é o lead time do sistema (e só as entregas confiáveis, EC11)
    assert impacto["pct"] != esperado_cliente
    assert abs(impacto["pct"] - esperado_sistema) < 2.0


# ---------------------------------------------------------------------------
# impact
# ---------------------------------------------------------------------------


def test_impacto(referencia: tuple[str, dict[str, Quadro]]) -> None:
    url, quadros = referencia
    inicio = datetime(2026, 6, 1, 3, 0, 0, tzinfo=UTC)
    fim = datetime(2026, 12, 1, 3, 0, 0, tzinfo=UTC)
    linhas = [quadros["referencia"].linha, quadros["baixa"].linha, quadros["vazio"].linha]
    relatorio = sincrono(
        url,
        lambda s: impact_report(s, linhas, start=inicio, end=fim, change=MUDANCA, now=AGORA),
    )
    sem_mudanca = sincrono(
        url, lambda s: impact_report(s, linhas[:1], start=inicio, end=fim, now=AGORA)
    )
    sem_filtro = sincrono(
        url,
        lambda s: impact_report(
            s, linhas[:1], start=inicio, end=fim, change=MUDANCA, bulk_threshold=0, now=AGORA
        ),
    )
    rotulos = {quadros["referencia"].id: "Caso A", quadros["baixa"].id: "Caso B"}
    conferir(
        "impacto",
        {
            "report": relatorio,
            "no_change": sem_mudanca,
            "no_bulk_filter": sem_filtro,
            "anonymised": anonymise(relatorio, rotulos),
        },
    )
    entregas = relatorio["boards"][0]["deliveries"]
    # 11 entregas no minuto quebrado de 15/09; a de linha do tempo corrigida volta a contar
    assert entregas["left_out"] == 10
    assert entregas["corrected_cards"] == 1
    assert [m["minute"] for m in entregas["bulk_minutes"]] == ["2026-09-15T21:30"]
    # o minuto redondo de 06/10 (10 entregas às 13:00:00) fica
    assert entregas["round_minutes_kept"] == 1


# ---------------------------------------------------------------------------
# upstream.py: descarte, aborto, custo do atraso e CD3
# ---------------------------------------------------------------------------


class _Congelado(datetime):
    @classmethod
    def now(cls, tz: Any = None) -> datetime:  # type: ignore[override]
        return AGORA if tz is None else AGORA.astimezone(tz)


def test_upstream(
    referencia: tuple[str, dict[str, Quadro]], monkeypatch: pytest.MonkeyPatch
) -> None:
    url, quadros = referencia
    # o upstream lê o relógio sozinho (size_durations sem now, triage e o generated_at)
    monkeypatch.setattr(upstream, "datetime", _Congelado)
    monkeypatch.setattr(upstream, "utcnow", lambda: iso(AGORA))
    inicio = datetime(2026, 6, 1, 3, 0, 0, tzinfo=UTC)
    fim = datetime(2026, 12, 1, 3, 0, 0, tzinfo=UTC)
    saida: dict[str, Any] = {}
    for nome in QUADROS:
        linha = quadros[nome].linha

        async def ler(s: Any, linha: dict[str, Any] = linha) -> dict[str, Any]:
            return {
                "durations": await upstream.size_durations(s, linha, now=AGORA),
                "triage": await upstream.triage(s, linha),
                "discard_stats": await upstream.discard_stats(s, linha, inicio, fim),
                "discard_stats_plt": await upstream.discard_stats(
                    s, linha, inicio, fim, project_id="00000000-0000-7000-8400-000000000001"
                ),
            }

        saida[nome] = com_sessao(url, ler)

    tabela = {
        size: {"days": days, "source": "table", "sample": 0}
        for size, days in upstream.DEFAULT_SIZE_DAYS.items()
    }
    cartoes = [
        {"size": "m", "cod_value": "high", "cod_urgency": "now"},
        {"size": "xs", "cod_value": "low", "cod_urgency": "can_wait"},
        {"size": None, "cod_value": "medium", "cod_urgency": "decays"},
        {"size": "l", "cod_value": None, "cod_urgency": "decays"},
        {"size": "xl", "cod_weekly": 1500.0},
        {"size": "s", "cod_weekly": -1.0},
        {"size": None, "cod_weekly": None},
    ]
    saida["cd3"] = {
        modo: [upstream.cd3_of(c, modo, tabela) for c in cartoes] for modo in upstream.COD_MODES
    }
    conferir("upstream", saida)

    ref = saida["referencia"]
    assert ref["discard_stats"]["discarded"] > 0 and ref["discard_stats"]["aborted"] > 0
    assert saida["baixa"]["discard_stats"]["low_confidence"] is True
    # CD3 = custo do atraso por semana ÷ duração em semanas: 5 × 5 ÷ (8 dias ÷ 7) = 21,88
    assert saida["cd3"]["scale"][0]["cd3"] == 21.88
    assert saida["cd3"]["scale"][2]["missing"] == "size"
    assert saida["cd3"]["scale"][3]["missing"] == "cost"


# ---------------------------------------------------------------------------
# forecast: Monte Carlo (quando e quantos) com a semente 20260816
# ---------------------------------------------------------------------------


@pytest.fixture(scope="module")
def entregas(contextos: dict[str, MetricsContext]) -> list[str]:
    return sorted(
        iso(r.delivered_at) for r in contextos["referencia"].records if r.delivered_at is not None
    )


def test_amostras_semanais(entregas: list[str]) -> None:
    conferir(
        "previsao-amostras",
        {
            "all": forecast.weekly_throughput_from_deliveries(entregas, zone=FUSO_TZ, end=AGORA),
            "12_weeks": forecast.weekly_throughput_from_deliveries(
                entregas, zone=FUSO_TZ, weeks=12, end=AGORA
            ),
            "12_weeks_no_empty": forecast.weekly_throughput_from_deliveries(
                entregas, zone=FUSO_TZ, weeks=12, end=AGORA, include_empty_weeks=False
            ),
        },
    )


def test_monte_carlo(entregas: list[str]) -> None:
    amostras = forecast.weekly_throughput_from_deliveries(
        entregas, zone=FUSO_TZ, weeks=12, end=AGORA
    )
    quando = forecast.monte_carlo_when(
        amostras, 30, seed=SEMENTE, start_date="2026-12-01", target_date="2027-01-15"
    )
    quantos = forecast.monte_carlo_how_many(amostras, 42, seed=SEMENTE, start_date="2026-12-01")
    conferir(
        "previsao-monte-carlo",
        {
            "samples": amostras,
            "when": quando,
            "how_many": quantos,
            "when_1000": forecast.monte_carlo_when(
                amostras, 30, trials=1000, seed=SEMENTE, start_date="2026-12-01"
            ),
            "how_many_10_days": forecast.monte_carlo_how_many(
                amostras, 10, seed=SEMENTE, start_date="2026-12-01"
            ),
            "when_other_seed": forecast.monte_carlo_when(
                amostras, 30, seed=1, start_date="2026-12-01"
            ),
            # amostra baixa: duas semanas, uma delas vazia
            "when_low_sample": forecast.monte_carlo_when(
                [0, 2], 5, seed=SEMENTE, start_date="2026-12-01"
            ),
            "how_many_one_sample": forecast.monte_carlo_how_many(
                [1], 14, seed=SEMENTE, start_date="2026-12-01"
            ),
            "histogram": forecast.histogram([3, 3, 4, 5, 5, 5, 6, 9]),
            "histogram_wide": forecast.histogram(list(range(0, 200, 3)), max_bins=10),
        },
    )
    # a mesma semente dá o mesmo número; a semente é parte do resultado
    assert (
        forecast.monte_carlo_when(
            amostras, 30, seed=SEMENTE, start_date="2026-12-01", target_date="2027-01-15"
        )
        == quando
    )


@pytest.mark.parametrize(
    "amostras",
    [[], [0, 0, 0], ["x", None, -1]],
    ids=["vazia", "so-zeros", "invalidas"],
)
def test_monte_carlo_recusa_amostra_sem_vazao(amostras: list[Any]) -> None:
    with pytest.raises(ValueError):
        forecast.monte_carlo_when(amostras, 10, seed=SEMENTE)
    with pytest.raises(ValueError):
        forecast.monte_carlo_how_many(amostras, 10, seed=SEMENTE)


def test_simulador(contextos: dict[str, MetricsContext]) -> None:
    """O simulador de fluxo e os experimentos, com a semente do Nagare e colunas fixas."""
    colunas = forecast.column_specs_from_rows(contextos["referencia"].all_columns)
    fluxo = forecast.simulate_flow(colunas, weeks=8, arrival_rate=6.0, seed=SEMENTE)
    conferir(
        "previsao-simulador",
        {
            "columns": [dataclasses.asdict(c) for c in colunas],
            "flow": fluxo,
            "wip": forecast.wip_experiment(colunas, weeks=8, arrival_rate=6.0, seed=SEMENTE),
            "class_of_service": forecast.class_of_service_experiment(
                colunas, weeks=8, arrival_rate=6.0, seed=SEMENTE
            ),
        },
    )


def test_amostras_semanais_sem_o_defeito_do_span_weeks() -> None:
    """``weekly_throughput_from_deliveries`` com a KAWA-D8 corrigida no M1.

    Até o M1 a linha ``span_weeks = max(1, int(weeks))`` sobrescrevia o cálculo: um
    ``weeks`` maior que a história não era limitado por ela, e ``include_empty_weeks`` não
    mudava o número de semanas. Agora as semanas vão da semana da primeira entrega até a
    última semana inteira antes do fim, e ``weeks`` só corta as mais antigas.
    """
    entregas = ["2026-11-02T12:00:00Z", "2026-11-10T12:00:00Z", "2026-11-23T12:00:00Z"]
    semanas = forecast.weekly_throughput_from_deliveries
    # semanas de 02/11, 09/11, 16/11 (vazia) e 23/11; a de 30/11 não terminou em AGORA
    assert semanas(entregas, zone=FUSO_TZ, end=AGORA) == [1, 1, 0, 1]
    # weeks maior que a história fica na história
    assert semanas(entregas, zone=FUSO_TZ, end=AGORA, weeks=10) == [1, 1, 0, 1]
    # weeks menor corta as mais antigas
    assert semanas(entregas, zone=FUSO_TZ, end=AGORA, weeks=2) == [0, 1]
    # sem as semanas vazias, sai a de 16/11
    assert semanas(entregas, zone=FUSO_TZ, end=AGORA, weeks=10, include_empty_weeks=False) == [
        1,
        1,
        1,
    ]
    # uma entrega só: a semana dela e as que vieram depois, vazias
    assert semanas(entregas[:1], zone=FUSO_TZ, end=AGORA) == [1, 0, 0, 0]
    assert semanas([], zone=FUSO_TZ, end=AGORA) == []
    # o fim é obrigatório: sem ele, a amostra dependeria do relógio
    with pytest.raises(TypeError):
        semanas(entregas, zone=FUSO_TZ)  # type: ignore[call-arg]


# ---------------------------------------------------------------------------
# xmr
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("nome_quadro", QUADROS)
def test_xmr_do_quadro(contextos: dict[str, MetricsContext], nome_quadro: str) -> None:
    conferir(f"xmr-{nome_quadro}", xmr.xmr(contextos[nome_quadro]))


def test_xmr_sinais_do_quadro_lento(contextos: dict[str, MetricsContext]) -> None:
    painel = xmr.xmr(contextos["referencia"])
    assert painel["weeks"] == 29
    assert all(chart["enough_sample"] for chart in painel["charts"])
    # as cinco semanas finais, lentas e cheias, acendem algum alerta
    assert painel["alerts"], "o cenário lento deveria acender algum sinal"
    baixa = xmr.xmr(contextos["baixa"])
    assert all(chart["limits"] is None for chart in baixa["charts"])
    assert baixa["alerts"] == []


SERIES_XMR: dict[str, list[float]] = {
    "estavel": [5, 6, 5, 7, 6, 5, 6, 5],
    "pico": [5, 6, 5, 7, 6, 5, 6, 20],
    "queda_longa": [8, 9, 8, 9, 8, 9, 3, 3, 3, 3, 3, 3, 3, 3],
    "tres_de_quatro": [5, 5, 6, 5, 5, 6, 9, 9, 5, 9],
    "curta": [1, 2, 3, 4, 5],
    "linha_base": [float(i % 5) for i in range(25)],
}


def test_xmr_limites_e_regras() -> None:
    saida = {}
    for nome, valores in SERIES_XMR.items():
        limite = xmr.limits(valores)
        saida[nome] = {
            "limits": limite,
            **{
                serie: {
                    "signals": xmr.evaluate(serie, valores, limite),
                    "marks": xmr.marks(serie, valores, limite),
                }
                for serie in xmr.SERIES
            },
        }
    conferir("xmr-limites", saida)
    assert xmr.limits(SERIES_XMR["curta"]) is None
