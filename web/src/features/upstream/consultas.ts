/**
 * Custo do atraso, triagem pelo CD3 e descarte com motivo (NGK-150, decisoes-nagare §26,
 * UP1–UP9): as consultas e os tipos. Tudo atras da flag `cost_of_delay`.
 */

import { useQuery } from '@tanstack/react-query'

import { PRODUTO_SOZINHO, useNagare } from '../../app/contexto'
import { chaves, nagare } from '../../api/nagare'
import type { Cartao, Tamanho } from '../../api/tipos'
import { useT, type Traducao } from '../../i18n'

export const VALORES = ['low', 'medium', 'high', 'very_high'] as const
export const URGENCIAS = ['can_wait', 'decays', 'fixed_date', 'now'] as const
export type ValorDoCusto = (typeof VALORES)[number]
export type UrgenciaDoCusto = (typeof URGENCIAS)[number]
export type ModoDoCusto = 'scale' | 'money'
export type Faltando = 'cost' | 'size' | null
export const MOTIVOS_PADRAO = [
  'no_value',
  'duplicate',
  'solved_elsewhere',
  'too_costly',
  'missed_window',
  'other',
  // PPLAT-568: os da lista padrao dos produtos da Pampufa.
  'not_needed',
  'opened_by_mistake',
  'client_gave_up',
] as const
export type MotivoPadrao = (typeof MOTIVOS_PADRAO)[number]

export interface OpcaoDaTriagem {
  id: string
  key: string
  title: string
  column_id: string
  column_name: string
  size: Tamanho | null
  cod: number | null
  duration_days: number | null
  duration_source: 'history' | 'table' | null
  cd3: number | null
  missing: Faltando
  rank: number | null
}

export interface DuracaoDoTamanho {
  days: number
  source: 'history' | 'table'
  sample: number
}

export interface Triagem {
  board_id: string
  mode: ModoDoCusto
  durations: Record<Tamanho, DuracaoDoTamanho>
  items: OpcaoDaTriagem[]
  with_cd3: number
}

export interface MotivoDeDescarte {
  key: string
  name: string | null
  position: number
  archived: boolean
  builtin: boolean
}

export interface ListaDeMotivos {
  product_id: string
  items: MotivoDeDescarte[]
  can_edit: boolean
}

export interface ConfigDoCusto {
  mode: ModoDoCusto
  size_days: Record<Tamanho, number>
  can_edit: boolean
}

export interface TaxasDeDescarte {
  discarded: number
  committed: number
  aborted: number
  delivered: number
  discard_rate_pct: number | null
  abort_rate_pct: number | null
  decided: number
  low_confidence: boolean
  reasons: { kind: 'discarded' | 'aborted'; reason: string; name: string; count: number }[]
  cards: {
    id: string
    key: string
    title: string
    kind: 'discarded' | 'aborted'
    reason: string
    reason_name: string
    note: string | null
    exited_at: string
  }[]
}

/** A flag do NGK-150 esta ligada para quem esta na tela. */
export function useCustoLigado(): boolean {
  const { eu } = useT()
  return eu?.flags.cost_of_delay === true
}

/** A triagem do upstream do quadro; refeita junto com a visao do quadro. */
export function useTriagem(quadroId: string | null | undefined, ligado = true) {
  const produto = useNagare().produto
  const flag = useCustoLigado()
  return useQuery({
    queryKey: [...chaves.visoes(produto, quadroId ?? ''), 'triagem'],
    queryFn: () => nagare<Triagem>(produto, `/boards/${quadroId}/triage`),
    enabled: Boolean(quadroId) && flag && ligado,
    staleTime: 30_000,
  })
}

/** O CD3 de cada cartao do upstream, pelo id (so os do upstream estao no mapa). */
export function useCd3DoQuadro(quadroId: string | null | undefined, ligado = true): Map<string, OpcaoDaTriagem> | null {
  const triagem = useTriagem(quadroId, ligado)
  if (!triagem.data) return null
  return new Map(triagem.data.items.map((item) => [item.id, item]))
}

export function useMotivos() {
  const produto = useNagare().produto
  const flag = useCustoLigado()
  return useQuery({
    queryKey: ['nagare', produto, 'motivos-de-descarte'],
    queryFn: () => nagare<ListaDeMotivos>(produto, '/discard-reasons'),
    // Nos produtos cancelar independe da flag (PPLAT-568).
    enabled: flag || produto !== PRODUTO_SOZINHO,
    staleTime: 60_000,
  })
}

export function useConfigDoCusto() {
  const produto = useNagare().produto
  const flag = useCustoLigado()
  return useQuery({
    queryKey: ['nagare', produto, 'custo-do-atraso'],
    queryFn: () => nagare<ConfigDoCusto>(produto, '/cost-of-delay/settings'),
    enabled: flag,
    staleTime: 60_000,
  })
}

/** O nome do motivo na lingua da tela: o do produto, ou o padrao pela chave. */
export function nomeDoMotivo(motivo: Pick<MotivoDeDescarte, 'key' | 'name'>, t: Traducao['t']): string {
  if (motivo.name) return motivo.name
  return (MOTIVOS_PADRAO as readonly string[]).includes(motivo.key)
    ? t(`descarte.motivo.${motivo.key as MotivoPadrao}`)
    : motivo.key
}

/** Antes do compromisso o cartao e descartado; depois, abortado (UP5). */
export function saidaDo(cartao: Pick<Cartao, 'committed_at'>): 'discarded' | 'aborted' {
  return cartao.committed_at ? 'aborted' : 'discarded'
}
