"""O retrato do Kawa e o contexto das Métricas dizem o mesmo (KAWA-104, M2 do Kawa).

O quadro de referência do M0 (:mod:`referencia_motor_dados`) é lido pelo adaptador e montado
num :class:`kawa.flow.FlowSnapshot`; cada visita, lead time e soma tem de bater com o
:class:`MetricsContext`, com e sem o envelope na conta. É o que permite aos indicadores (M4)
passarem a ler o retrato sem mudar número.
"""

from __future__ import annotations

import asyncio
from collections.abc import Callable, Iterator
from typing import Any

import pytest
from backend.app.db import Database as AppDatabase
from backend.app.db import migrate_sync
from backend.app.flow import adapter
from backend.app.flow.intervals import ENVELOPE, to_exit, to_item, to_stages
from backend.app.flow.metrics import MetricsContext
from kawa.flow import FlowSnapshot

from referencia_motor_dados import AGORA, JANELA_ATE, JANELA_DE, Quadro, montar
from sqlhelper import connect


@pytest.fixture(scope="module")
def banco(tmp_path_factory: pytest.TempPathFactory) -> Iterator[tuple[str, dict[str, Quadro]]]:
    caminho = tmp_path_factory.mktemp("flow-retrato") / "retrato.db"
    url = f"sqlite+aiosqlite:///{caminho.as_posix()}"
    migrate_sync(url)
    db = connect(url)
    try:
        quadros = montar(db)
    finally:
        db.close()
    yield url, quadros


def _sincrono(url: str, funcao: Callable[[Any], Any]) -> Any:
    async def rodar() -> Any:
        database = AppDatabase(url)
        try:
            async with database.sessions() as sessao:
                return await sessao.run_sync(funcao)
        finally:
            await database.dispose()

    return asyncio.run(rodar())


def _retrato(sessao: Any, ctx: MetricsContext) -> FlowSnapshot:
    cartoes = adapter.load_cards(sessao, ctx.board_id)
    movimentos = adapter.load_movements(sessao, ctx.board_id, [c["id"] for c in cartoes])
    return FlowSnapshot.build(
        to_stages(adapter.load_columns(sessao, ctx.board_id)).values(),
        [to_item(c, ctx.include_envelope) for c in cartoes],
        [m for lista in movimentos.values() for m in lista],
        exits=[saida for c in cartoes if (saida := to_exit(c)) is not None],
        calendar=ctx.calendar,
        frm=ctx.window_start,
        to=ctx.window_end,
        now=ctx.now,
    )


@pytest.mark.parametrize("com_envelope", [False, True])
@pytest.mark.parametrize("nome", ["referencia", "baixa", "vazio"])
def test_retrato_do_kawa_igual_ao_contexto_das_metricas(
    banco: tuple[str, dict[str, Quadro]], nome: str, com_envelope: bool
) -> None:
    url, quadros = banco

    def montar_os_dois(sessao: Any) -> tuple[MetricsContext, FlowSnapshot]:
        ctx = MetricsContext(
            sessao,
            quadros[nome].linha,
            frm=JANELA_DE,
            to=JANELA_ATE,
            now=AGORA,
            include_envelope=com_envelope,
        )
        return ctx, _retrato(sessao, ctx)

    ctx, retrato = _sincrono(url, montar_os_dois)

    assert retrato.as_of == ctx.as_of
    assert [e.id for e in retrato.stages] == [c["id"] for c in ctx.all_columns]
    assert [f.id for f in retrato.flows] == [r.id for r in ctx.records]
    assert bool(ctx.records) is (nome != "vazio")
    for fluxo, registro in zip(retrato.flows, ctx.records, strict=True):
        assert list(fluxo.intervals) == [i.kawa for i in registro.intervals]
        assert fluxo.committed_at == registro.committed_at
        assert fluxo.delivered_at == registro.delivered_at
        assert fluxo.started_at == registro.start_at
        assert (fluxo.lead.customer, fluxo.lead.discovery, fluxo.lead.system) == (
            registro.lead.customer,
            registro.lead.discovery,
            registro.lead.system,
        )
        # o envelope é fila para o pacote; o Nagare o separa e, quando o quadro não o conta,
        # nem o soma
        envelope = sum(i.seconds for i in registro.intervals if i.kind == ENVELOPE)
        assert registro.split.envelope_seconds == (envelope if com_envelope else 0)
        assert fluxo.split.touch == pytest.approx(registro.split.touch_seconds)
        assert fluxo.split.wait == pytest.approx(registro.split.wait_seconds + envelope)
