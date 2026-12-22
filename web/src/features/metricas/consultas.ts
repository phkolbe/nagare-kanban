/** Consultas das metricas de um quadro: cada painel e uma chamada (um erro nao derruba os outros). */

import { useQuery } from '@tanstack/react-query'
import { ErroApi } from '@pampufa/ui'

import { useNagare } from '../../app/contexto'
import { consulta, nagare } from '../../api/nagare'
import type { ClasseServico, SegmentoVisao } from '../../api/tipos'

/**
 * A previsao so sorteia semanas inteiras (KAWA-D10): sem nenhuma entrega, ou com todas na semana
 * corrente, o servidor responde `forecast_failed`. E uma situacao normal, nao uma falha.
 */
export const semSemanaFechada = (erro: unknown): boolean => erro instanceof ErroApi && erro.codigo === 'forecast_failed'

export type Painel =
  | 'summary'
  | 'throughput'
  | 'distribution'
  | 'cfd'
  | 'scatter'
  | 'aging'
  | 'flow-efficiency'
  | 'blockers'
  | 'demand'
  | 'littles-law'
  | 'kmm'
  | 'rework'
  | 'delivery'
  // F4 (NGK-136): o SLA de correcao de seguranca
  | 'security'
  | 'ai-agents'
  | 'real-flow'
  | 'flow-signals'
  // NGK-150 (UP8): descarte e aborto
  | 'discard'

/** Paineis atras de `metrics_advanced` (o servidor recusa sem a flag; a tela mostra bloqueado). */
export const AVANCADOS: ReadonlySet<Painel> = new Set(['cfd', 'scatter', 'aging', 'flow-efficiency', 'blockers', 'demand', 'littles-law'])

export function flagDoPainel(painel: Painel): string {
  if (painel === 'kmm') return 'kmm_dashboard'
  if (painel === 'delivery') return 'devops_delivery_metrics'
  if (painel === 'security') return 'devops_security_demand'
  // F5 DevOps (NGK-137): agentes de IA (DVO-17); fluxo real e piora do fluxo (DVO-18, DVO-19)
  if (painel === 'ai-agents') return 'devops_ai_agents'
  if (painel === 'real-flow' || painel === 'flow-signals') return 'devops_flow_insights'
  if (painel === 'discard') return 'cost_of_delay'
  return AVANCADOS.has(painel) ? 'metrics_advanced' : 'metrics_basic'
}

/**
 * Os paineis das flags DevOps (Business): so com a flag ligada de fato (`true`); as outras
 * flags das metricas valem enquanto nao vierem desligadas.
 */
export const SO_COM_FLAG_LIGADA: ReadonlySet<Painel> = new Set(['delivery', 'ai-agents', 'real-flow', 'flow-signals', 'discard'])

export function painelLigado(flags: Record<string, boolean | undefined>, painel: Painel): boolean {
  const valor = flags[flagDoPainel(painel)]
  return SO_COM_FLAG_LIGADA.has(painel) ? valor === true : valor !== false
}

export type Periodo = '30d' | '90d' | '182d' | '365d' | 'all' | 'custom'

export const PERIODOS: { chave: Periodo; dias: number | null }[] = [
  { chave: '30d', dias: 30 },
  { chave: '90d', dias: 90 },
  { chave: '182d', dias: 182 },
  { chave: '365d', dias: 365 },
  { chave: 'all', dias: null },
  { chave: 'custom', dias: null },
]

export interface FiltrosMetricas {
  periodo: Periodo
  /** Periodo livre (NGK-123): usados so quando `periodo` e `custom`. */
  de?: string
  ate?: string
  projeto: string
  classe: ClasseServico | ''
  segmento: SegmentoVisao
}

/**
 * `from`/`to` do periodo: ate hoje; "tudo" comeca na criacao do quadro. O periodo livre
 * (NGK-123) usa `de`/`ate`; um lado vazio cai no padrao (90 dias atras, hoje), e as datas
 * trocadas se desviram.
 */
export function janela(
  periodo: Periodo,
  hoje: string,
  criacao: string | null,
  livre: { de?: string; ate?: string } = {},
): { from: string; to: string } {
  if (periodo === 'custom') {
    const padrao = janela('90d', hoje, criacao)
    const de = livre.de || padrao.from
    const ate = livre.ate || hoje
    return de <= ate ? { from: de, to: ate } : { from: ate, to: de }
  }
  const dias = PERIODOS.find((p) => p.chave === periodo)?.dias ?? null
  if (dias === null) return { from: (criacao ?? '2000-01-01').slice(0, 10), to: hoje }
  const inicio = new Date(`${hoje}T00:00:00Z`)
  inicio.setUTCDate(inicio.getUTCDate() - dias)
  return { from: inicio.toISOString().slice(0, 10), to: hoje }
}

export function useMetrica<T>(
  quadroId: string,
  painel: Painel,
  filtros: FiltrosMetricas,
  hoje: string,
  criacao: string | null,
  ligado: boolean,
  /** Parametros proprios do painel (ex.: `period` da vazao, NGK-123). */
  extra: Record<string, string | number | undefined> = {},
) {
  const { produto } = useNagare()
  const { from, to } = janela(filtros.periodo, hoje, criacao, filtros)
  const busca = consulta({
    from,
    to,
    segment: filtros.segmento,
    project_id: filtros.projeto || undefined,
    service_class: filtros.classe || undefined,
    ...extra,
  })
  return useQuery({
    queryKey: ['nagare', produto, 'metricas', quadroId, painel, busca],
    queryFn: () => nagare<T>(produto, `/boards/${encodeURIComponent(quadroId)}/metrics/${painel}${busca}`),
    enabled: ligado,
    staleTime: 60_000,
    placeholderData: (anterior) => anterior,
  })
}

// ----------------------------------------------------------------- formatos das respostas (schemas.py)

export interface ValorMetrica {
  value: number | null
  unit: string
  trend_pct: number | null
  sample_size: number
  previous_value: number | null
  low_confidence: boolean
  label: string | null
  description: string | null
  higher_is_better: boolean | null
}

export interface Resumo {
  metrics: Record<string, ValorMetrica>
  percentiles: Record<string, number>
  sample_size: number
  low_confidence: boolean
}

export interface Ponto {
  x: string | number
  y: number
  [campo: string]: unknown
}

export interface Serie {
  key: string
  label: string | null
  points: Ponto[]
  mark?: string
  [campo: string]: unknown
}

export interface Series {
  series: Serie[]
  categories: unknown[]
  percentiles: Record<string, number>
  x_label: string | null
  y_label: string | null
  unit: string | null
  sample_size: number
  low_confidence: boolean
  meta: Record<string, unknown>
}

export interface Kmm {
  levels: {
    level: string
    name: string
    focus: string
    readiness_pct: number
    metrics: { key: string; label: string; available: boolean; value: unknown; why: string | null }[]
  }[]
  current_level: string | null
  current_level_name?: string | null
  next_level: string | null
  next_actions: string[]
  overall_readiness_pct: number
}
