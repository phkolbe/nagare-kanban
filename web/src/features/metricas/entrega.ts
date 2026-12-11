/**
 * Entrega e DORA (F3 DevOps, NGK-135; flag `devops_delivery_metrics`): o formato da resposta de
 * `GET /boards/{id}/metrics/delivery` e as decisoes puras do painel (valor por unidade, cor do
 * nivel, se o numero melhorou, a barra das fases). Conferidas em `npm run check`.
 */

import type { Chave } from '../../i18n'

export type NivelDora = 'elite' | 'high' | 'medium' | 'low'

export interface IndicadorDora {
  key: 'deployment_frequency' | 'change_lead_time' | 'change_failure_rate' | 'recovery_time' | 'deployment_rework_rate'
  label: string
  value: number | null
  unit: 'per_week' | 'days' | 'hours' | 'percent'
  sample_size: number
  low_confidence: boolean
  level: NivelDora | null
  level_label: string | null
  previous: number | null
  count?: number
  p85?: number | null
  starts?: Record<string, number>
  failed?: number
  by_reason?: Record<'failure' | 'rolledback' | 'rework' | 'incident', number>
  /** F4 (NGK-136, DVO-14): a taxa de falha de mudanca por classe de servico e por tipo. */
  by_class?: FalhaPorGrupo[]
  by_type?: FalhaPorGrupo[]
  unrecovered?: number
  rework?: number
}

/** Uma linha da falha de mudanca por classe ou por tipo (F4). */
export interface FalhaPorGrupo {
  key: string
  label: string
  changes: number
  failed: number
  rate: number | null
  recovery_hours: number | null
}

/** A demanda de falha do quadro no periodo (F4, DVO-14): os incidentes que tocam o quadro. */
export interface DemandaDeFalha {
  incidents: number
  open: number
  with_card: number
  tied_to_deploy: number
  confirmed_cause: number
  all_dismissed: number
  recovery_hours: number | null
  recovery_p85_hours: number | null
  recovered: number
  by_severity: Record<string, number>
  items: {
    id: string
    title: string | null
    severity: string
    environment: string | null
    detected_at: string
    recovered_at: string | null
    card: string | null
    card_id: string | null
    confirmed: boolean
    changes: number
  }[]
}

export interface Estatistica {
  p50: number | null
  p85: number | null
  mean: number | null
  sample_size: number
  low_confidence: boolean
}

export type Fase = 'discovery' | 'build' | 'wait' | 'validation' | 'release'
export const FASES: Fase[] = ['discovery', 'build', 'wait', 'validation', 'release']

export interface LinhaDeFase extends Estatistica {
  key: Fase
  label: string
  share_pct: number | null
  from_events: number
  previous: number | null
}

export interface DeployDoPainel {
  id: string
  deployed_at: string
  environment: string | null
  service: string | null
  version: string | null
  result: 'success' | 'failure' | 'rolledback'
  failed: boolean
  failure_reason: 'failure' | 'rolledback' | 'rework' | 'incident' | null
  recovered_at: string | null
  rework: boolean
  cards: string[]
}

export interface CartaoLiberado {
  card_id: string
  key: string | null
  title: string | null
  production_at: string | null
  released_at: string | null
  days: number | null
  flag_state: 'released' | 'partial' | 'rolledback' | null
}

export interface PainelEntregaDora {
  board_id: string
  board_name: string | null
  previous: { from: string | null; to: string | null }
  production_environments: string[]
  has_production: boolean
  dora: { kpis: IndicadorDora[]; unlinked_production_deploys: number; note: string }
  end_to_end: { phases: LinhaDeFase[]; total: Estatistica & { previous: number | null }; delivered: number; in_production: number }
  by_type: { key: string; label: string; count: number; share_pct: number | null; p50: number | null; p85: number | null; mean: number | null }[]
  batch: {
    deploys: number
    size: Estatistica
    max: number | null
    rows: { deployment_id: string; deployed_at: string; environment: string | null; service: string | null; version: string | null; cards: number; carried: number; lead_p50: number | null }[]
    wait_column: { id: string; name: string | null } | null
    wait: Estatistica
    waits: { card_id: string; key: string | null; title: string | null; days: number | null }[]
    points: { x: number; y: number }[]
    correlation: number | null
    reading: string
  }
  release: Estatistica & { released: CartaoLiberado[]; waiting: CartaoLiberado[] }
  deployments: DeployDoPainel[]
  low_confidence_sample: number
  /** F4 (NGK-136): so com a flag `devops_failure_demand` e algum incidente. */
  failure_demand?: DemandaDeFalha | null
}

/** O valor de um indicador DORA em texto: por semana, dias, horas (dias acima de 48 h) ou %. */
export function valorDora(
  valor: number | null | undefined,
  unidade: IndicadorDora['unit'],
  numero: (v: number, casas?: number) => string,
  rotulos: { porSemana: string; dias: string; horas: string },
): { valor: string; unidade: string } {
  if (valor === null || valor === undefined || !Number.isFinite(valor)) return { valor: '—', unidade: '' }
  switch (unidade) {
    case 'percent':
      return { valor: `${numero(valor, 0)}%`, unidade: '' }
    case 'per_week':
      return { valor: numero(valor, valor < 10 ? 1 : 0), unidade: rotulos.porSemana }
    case 'hours':
      if (valor >= 48) return { valor: numero(valor / 24, 1), unidade: rotulos.dias }
      return { valor: numero(valor, valor < 10 ? 1 : 0), unidade: rotulos.horas }
    default:
      return { valor: numero(valor, valor < 10 ? 1 : 0), unidade: rotulos.dias }
  }
}

/** A cor do nivel DORA: elite e alto bons, medio de atencao, baixo ruim. */
export function corDoNivel(nivel: NivelDora | null): 'verde' | 'azul' | 'amarelo' | 'vermelho' | 'cinza' {
  switch (nivel) {
    case 'elite':
      return 'verde'
    case 'high':
      return 'azul'
    case 'medium':
      return 'amarelo'
    case 'low':
      return 'vermelho'
    default:
      return 'cinza'
  }
}

/** Mais e melhor so na frequencia; nos outros quatro, menos e melhor. */
export function melhorou(indicador: Pick<IndicadorDora, 'key' | 'value' | 'previous'>): boolean | null {
  const { value, previous } = indicador
  if (value == null || previous == null || value === previous) return null
  return indicador.key === 'deployment_frequency' ? value > previous : value < previous
}

/** Os pedacos da barra ponta a ponta: so as fases com tempo, em % do total (somam 100). */
export function fatiasDasFases(fases: Pick<LinhaDeFase, 'key' | 'mean'>[]): { fase: Fase; pct: number }[] {
  const com = fases.filter((f) => (f.mean ?? 0) > 0)
  const total = com.reduce((s, f) => s + (f.mean ?? 0), 0)
  if (total <= 0) return []
  return com.map((f) => ({ fase: f.key, pct: Math.round(((f.mean ?? 0) / total) * 1000) / 10 }))
}

/** A chave do texto do motivo da falha de um deploy. */
export function chaveDoMotivo(motivo: DeployDoPainel['failure_reason']): Chave | null {
  return motivo ? (`dora.motivo.${motivo}` as Chave) : null
}

export const COR_DA_FASE: Record<Fase, string> = {
  discovery: 'var(--muted)',
  build: 'var(--ng-standard)',
  wait: 'var(--amber)',
  validation: 'var(--gold)',
  release: 'var(--green)',
}
