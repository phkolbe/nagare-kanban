/**
 * O alto da pagina de Metricas (NGK-142, MT2 e MT7): seis perguntas, cada uma com o numero, a
 * tendencia contra o periodo anterior e o sinal, e os alertas do quadro. Clicar numa pergunta
 * desce ate o assunto dela e o abre; clicar num alerta leva ao painel que o explica. Os numeros
 * vem das mesmas consultas dos paineis (o React Query nao repete a chamada); so "Quando
 * termina?" faz uma previsao propria, para o que esta em andamento.
 */

import { useQuery } from '@tanstack/react-query'

import { useNagare } from '../../app/contexto'
import { consulta, nagare } from '../../api/nagare'
import { useT, type Chave } from '../../i18n'
import type { ResultadoMonteCarlo } from '../simulador/tipos'
import { semSemanaFechada, type Kmm, type Resumo, type Series, type ValorMetrica } from './consultas'
import type { PainelEntregaDora } from './entrega'
import {
  nomeDoAssunto,
  ondeTrava,
  sinalDaChegada,
  sinalDaTendencia,
  sinalDaTrava,
  sinalDoLeadTime,
  type Alerta,
  type AssuntoId,
  type ColunaDeEspera,
  type PainelId,
  type Sinal,
} from './assuntos'

export interface Pergunta {
  chave: 'tempo' | 'ritmo' | 'trava' | 'entra' | 'termina' | 'entrega'
  assunto: AssuntoId
  painel?: PainelId
  sinal: Sinal
}

interface Dados {
  quadroId: string
  sleDias: number | null
  resumo?: Resumo
  eficiencia?: Series
  bloqueios?: Series
  kmm?: Kmm
  dora?: PainelEntregaDora
  flags: Record<string, boolean>
}

/** As seis perguntas com o assunto e o sinal (tambem marcam o indice). */
export function perguntasDoFluxo(d: Omit<Dados, 'quadroId' | 'flags' | 'kmm'> & { doraLigado: boolean }): Pergunta[] {
  const m = d.resumo?.metrics ?? {}
  const coluna = ondeTrava((d.eficiencia?.meta as { by_column?: ColunaDeEspera[] } | undefined)?.by_column)
  const frequencia = d.dora?.dora.kpis.find((k) => k.key === 'deployment_frequency')
  return [
    { chave: 'tempo', assunto: 'tempo', painel: 'dispersao', sinal: sinalDoLeadTime(m.customer_lead_time_p85, d.sleDias) },
    { chave: 'ritmo', assunto: 'entrega', painel: 'vazao', sinal: sinalDaTendencia(m.throughput) },
    { chave: 'trava', assunto: 'fluxo', painel: 'eficiencia', sinal: sinalDaTrava(coluna, m.wait_time) },
    { chave: 'entra', assunto: 'demanda', sinal: sinalDaChegada(m.net_flow) },
    { chave: 'termina', assunto: 'tempo', painel: 'previsao', sinal: 'neutro' },
    {
      chave: 'entrega',
      assunto: d.doraLigado ? 'entrega' : 'maturidade',
      painel: d.doraLigado ? 'dora' : 'kmm',
      sinal:
        frequencia?.value != null && frequencia.previous != null && frequencia.value !== frequencia.previous
          ? frequencia.value > frequencia.previous
            ? 'bom'
            : 'alerta'
          : 'neutro',
    },
  ]
}

export function Perguntas({
  dados,
  perguntas,
  ir,
}: {
  dados: Dados
  perguntas: Pergunta[]
  ir: (alvo: { assunto: AssuntoId }) => void
}) {
  const { t, numero } = useT()
  const { produto } = useNagare()
  const m = dados.resumo?.metrics ?? {}
  const dias = (v: number) => `${numero(v, v < 10 ? 1 : 0)} ${t('unidade.dias')}`
  const porSemana = (v: number) => numero(v, v < 10 ? 1 : 0)

  // Quando termina? O que esta em andamento agora (o WIP do filtro), a 85%.
  const wip = Math.round(m.wip?.value ?? 0)
  const monteCarlo = dados.flags.monte_carlo !== false
  const previsao = useQuery({
    queryKey: ['nagare', produto, 'previsao-do-andamento', dados.quadroId, wip],
    queryFn: () => nagare<ResultadoMonteCarlo>(produto, `/boards/${encodeURIComponent(dados.quadroId)}/metrics/forecast${consulta({ question: 'when', backlog_size: wip })}`),
    enabled: monteCarlo && wip > 0,
    staleTime: 60_000,
  })

  const coluna = ondeTrava((dados.eficiencia?.meta as { by_column?: ColunaDeEspera[] } | undefined)?.by_column)
  const pareto = ((dados.bloqueios?.meta as { pareto?: { category: string; share_pct: number }[] } | undefined)?.pareto ?? [])[0]
  const frequencia = dados.dora?.dora.kpis.find((k) => k.key === 'deployment_frequency')
  const nivel85 = previsao.data?.levels.find((n) => n.confidence === 85)

  const conteudo = (p: Pergunta): { valor: string; pe: string; extra?: string; tendencia?: ValorMetrica; fechado?: boolean } => {
    // ainda carregando: so a pergunta, sem numero nem sinal
    const pronto = p.chave === 'trava' ? dados.eficiencia : p.chave === 'entrega' ? (dados.dora ?? dados.kmm) : dados.resumo
    if (!pronto && !(p.chave === 'entrega' && dados.flags.devops_delivery_metrics !== true && dados.flags.kmm_dashboard === false))
      return { valor: '…', pe: '\u00a0' }
    switch (p.chave) {
      case 'tempo': {
        const v = m.customer_lead_time_p85
        return {
          valor: v?.value == null ? '—' : dias(v.value),
          pe: dados.sleDias ? t('mt.p.tempo.sle', { sle: dias(dados.sleDias) }) : t('mt.p.tempo.pe'),
          tendencia: v,
          fechado: dados.flags.metrics_basic === false,
        }
      }
      case 'ritmo': {
        const v = m.throughput
        return { valor: v?.value == null ? '—' : porSemana(v.value), pe: t('mt.p.ritmo.pe'), tendencia: v, fechado: dados.flags.metrics_basic === false }
      }
      case 'trava':
        return {
          valor: coluna?.column_name ?? '—',
          pe: coluna ? t('mt.p.trava.pe', { dias: dias(coluna.avg_days_per_card), pct: numero(coluna.share_of_lead_time_pct, 0) }) : t('mt.sem_dados'),
          extra: pareto
            ? t('mt.p.trava.bloqueio', { categoria: t(`bloqueio.categoria.${pareto.category}` as Chave), pct: numero(pareto.share_pct, 0) })
            : t('mt.p.trava.sem_bloqueio'),
          tendencia: m.wait_time,
          fechado: dados.flags.metrics_advanced === false,
        }
      case 'entra': {
        const chegam = m.arrival_rate?.value
        const saem = m.throughput?.value
        const saldo = m.net_flow?.value
        return {
          valor: chegam == null || saem == null ? '—' : t('mt.p.entra.valor', { chegam: porSemana(chegam), saem: porSemana(saem) }),
          pe: t('mt.p.entra.pe'),
          extra: saldo == null ? undefined : t('mt.p.entra.saldo', { saldo: `${saldo > 0 ? '+' : ''}${numero(saldo, 0)}` }),
          tendencia: m.arrival_rate,
          fechado: dados.flags.metrics_basic === false,
        }
      }
      case 'termina':
        return {
          valor: wip === 0 || previsao.isError ? '—' : (nivel85?.date_label ?? '…'),
          pe: wip === 0 ? t('mt.p.termina.vazio') : t('mt.p.termina.pe', { n: wip }),
          extra: wip > 0 && semSemanaFechada(previsao.error) ? t('mt.p.termina.sem_semana') : undefined,
          tendencia: m.wip,
          fechado: !monteCarlo,
        }
      case 'entrega': {
        const kmm = dados.flags.kmm_dashboard === false ? null : dados.kmm
        const textoKmm = kmm?.current_level ? t('mt.p.entrega.kmm', { nivel: kmm.current_level }) : t('mt.p.entrega.kmm_vazio')
        if (dados.flags.devops_delivery_metrics !== true)
          return { valor: kmm?.current_level ?? '—', pe: textoKmm, extra: t('mt.p.entrega.dora_fora'), fechado: dados.flags.kmm_dashboard === false }
        return {
          valor: frequencia?.value == null ? '—' : porSemana(frequencia.value),
          pe: t('mt.p.entrega.deploys'),
          extra: [frequencia?.level_label, textoKmm].filter(Boolean).join(' · '),
        }
      }
    }
  }

  return (
    <section className="ng-perguntas" aria-label={t('mt.perguntas')}>
      {perguntas.map((p) => {
        const c = conteudo(p)
        const v = c.tendencia
        const melhora = v?.trend_pct != null && v.higher_is_better != null ? v.trend_pct > 0 === v.higher_is_better : null
        const seta = v?.trend_pct == null ? null : v.trend_pct > 0 ? '▲' : v.trend_pct < 0 ? '▼' : '•'
        const tendencia = seta && v?.trend_pct != null ? t('mt.tendencia', { seta, pct: numero(Math.abs(v.trend_pct), 0) }) : t('mt.sem_tendencia')
        const carregando = c.valor === '…' && !c.fechado
        const sinal = c.fechado ? 'neutro' : p.sinal
        return (
          <button
            key={p.chave}
            type="button"
            className={`ng-pergunta sinal-${sinal}${c.fechado ? ' fechado' : ''}`}
            title={t('mt.pergunta_ir', { assunto: t(nomeDoAssunto(p.assunto)) })}
            onClick={() => ir({ assunto: p.assunto })}
          >
            <span className="ng-pergunta-texto">{t(`mt.p.${p.chave}`)}</span>
            <span className="ng-pergunta-valor">{c.fechado ? '🔒' : c.valor}</span>
            <span className="mini ng-pergunta-pe">{c.fechado ? t('mt.fora_do_plano') : c.pe}</span>
            <span className="mini ng-pergunta-pe">{c.fechado ? ' ' : (c.extra ?? ' ')}</span>
            <span className="ng-pergunta-rodape mini">
              <span className={melhora === null ? '' : melhora ? 'ng-bom' : 'ng-ruim'} title={tendencia}>
                {seta && v?.trend_pct != null ? `${seta} ${numero(Math.abs(v.trend_pct), 0)}%` : '—'}
                {seta && v?.trend_pct != null && melhora !== null && (
                  <span className="visualmente-oculto"> ({t(melhora ? 'a11y.melhorou' : 'a11y.piorou')})</span>
                )}
              </span>
              {carregando ? (
                <span>{'\u00a0'}</span>
              ) : (
                <span className={`ng-sinal ${sinal}`}>
                  <span className="ng-sinal-ponto" aria-hidden="true" />
                  {t(`mt.sinal.${sinal}`)}
                </span>
              )}
            </span>
          </button>
        )
      })}
    </section>
  )
}

export function Alertas({ alertas, ir }: { alertas: Alerta[]; ir: (alvo: { painel: PainelId }) => void }) {
  const { t, numero } = useT()
  if (alertas.length === 0) return null
  const frase = (a: Alerta) =>
    a.tipo === 'sle'
      ? t('mt.alerta.sle', { n: a.n })
      : a.tipo === 'wip'
        ? t('mt.alerta.wip', { colunas: (a.colunas ?? []).join(', ') })
        : a.tipo === 'piora'
          ? t('mt.alerta.piora', { series: (a.series ?? []).map((s) => t(`f5.xmr.piorou.${s}`)).join(' · ') })
          : t('mt.alerta.chegada', { n: numero(a.n, 0) })
  const icone: Record<Alerta['tipo'], string> = { sle: '⏱', wip: '⚠', chegada: '↘', piora: '📉' }
  return (
    <section className="ng-alertas" aria-label={t('mt.alertas')}>
      {alertas.map((a) => (
        <button key={a.tipo} type="button" className={`ng-alerta ${a.tipo === 'sle' ? 'perigo' : 'alerta'}`} onClick={() => ir({ painel: a.painel })}>
          <span aria-hidden="true">{icone[a.tipo]}</span>
          <span className="ng-alerta-frase">{frase(a)}</span>
          <span className="ng-alerta-ver">{t('mt.alerta.ver')} →</span>
        </button>
      ))}
    </section>
  )
}
