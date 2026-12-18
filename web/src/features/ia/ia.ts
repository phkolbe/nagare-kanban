/**
 * A IA com a chave do cliente (NGK-189 e a onda de IA, decisoes-nagare §25): tipos, chamadas e
 * o estado que decide se os botoes de IA aparecem. Sem flag `ai`, sem chave, com a funcao
 * desligada ou no teto do mes, os botoes somem (PS3: nada polui a tela de quem nao usa).
 */

import { useQuery } from '@tanstack/react-query'

import { useNagare } from '../../app/contexto'
import { nagare } from '../../api/nagare'
import { useT } from '../../i18n'

export const FUNCOES_IA = [
  'write_card',
  'classify',
  'similar',
  'card_summary',
  'ask_board',
  'weekly_summary',
  'blocker_causes',
  'refinement',
  'anomaly',
] as const
export type FuncaoIa = (typeof FUNCOES_IA)[number]

export interface EstadoIa {
  enabled: boolean
  flag: boolean
  configured: boolean
  capped: boolean
  functions: FuncaoIa[]
  daily_limit: number
  used_today: number
  remaining_today: number
  include_comments: boolean
}

export interface FuncaoConfig {
  key: FuncaoIa
  card: string
  automatic: boolean
  enabled: boolean
  model: string
  own_model: string | null
  default_model: string
  sends: string[]
  price_known: boolean
}

export interface ConfigIa {
  product_id: string
  provider: string
  providers: string[]
  base_url: string | null
  has_key: boolean
  key_set_at: string | null
  configured: boolean
  default_model: string | null
  include_comments: boolean
  daily_limit: number
  monthly_cap_usd: number | null
  monthly_cap_tokens: number | null
  prices: Record<string, { input: number; output: number }>
  weekly: { weekday: number; hour: number }
  functions: FuncaoConfig[]
  month: { month: string; tokens: number; usd: number; calls: number }
}

export interface Balde {
  requests: number
  failed: number
  input_tokens: number
  output_tokens: number
  cost_usd: number
}

export interface UsoIa {
  days: number
  from: string
  by_day: (Balde & { day: string })[]
  by_function: (Balde & { function: string })[]
  by_person: (Balde & { user_id: string | null; name: string | null; automatic: boolean })[]
  totals: Partial<Balde>
  month: { month: string; tokens: number; usd: number; calls: number }
  caps: { usd: number | null; tokens: number | null }
  share: number
}

/** O que a IA escreveu e fica (IA9), sempre marcado como feito pela IA. */
export interface NotaIa {
  id: string
  function: FuncaoIa
  board_id: string | null
  card_id: string | null
  title: string
  body: string
  data: Record<string, unknown>
  model: string | null
  created_by: string | null
  created_by_name: string | null
  automatic: boolean
  created_at: string
}

export const chavesIa = {
  estado: (produto: string) => ['nagare', produto, 'ia', 'estado'] as const,
  config: (produto: string) => ['nagare', produto, 'ia', 'config'] as const,
  uso: (produto: string, dias: number) => ['nagare', produto, 'ia', 'uso', dias] as const,
  notas: (produto: string, alvo: string, funcao: string) => ['nagare', produto, 'ia', 'notas', alvo, funcao] as const,
  todas: (produto: string) => ['nagare', produto, 'ia'] as const,
}

/** O estado da IA para a pessoa; so pergunta com a flag `ai` ligada no produto. */
export function useIa(): { estado: EstadoIa | undefined; liga: (funcao: FuncaoIa) => boolean } {
  const { produto } = useNagare()
  const { eu } = useT()
  const flag = eu?.flags.ai === true
  const { data } = useQuery({
    queryKey: chavesIa.estado(produto),
    queryFn: () => nagare<EstadoIa>(produto, '/ai/status'),
    enabled: flag,
    staleTime: 60_000,
  })
  return { estado: data, liga: (funcao) => Boolean(flag && data?.enabled && data.functions.includes(funcao)) }
}

export function postIa<T>(produto: string, caminho: string, corpo: unknown): Promise<T> {
  return nagare<T>(produto, caminho, { metodo: 'POST', corpo })
}

/** Dolares com duas casas (ou quatro, quando o valor e pequeno). */
export function dolares(valor: number | null | undefined, idioma: string): string {
  const v = Number(valor ?? 0)
  const casas = v > 0 && v < 0.1 ? 4 : 2
  return `US$ ${v.toLocaleString(idioma, { minimumFractionDigits: casas, maximumFractionDigits: casas })}`
}
