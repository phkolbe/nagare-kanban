/**
 * Parte pura da agenda dos relatórios (NGK-121, onda 3, 29/11/2026; decisões R25, R32 e R33).
 * Conferida por `checks/telas.check.ts`.
 *
 * - A agenda emite sozinha o período fechado anterior: semanal (a semana de segunda a domingo)
 *   ou mensal (o mês inteiro), num dia e numa hora do fuso do produto, e avisa o dono no sino.
 * - Perdeu a hora (Nagare fora do ar): sai uma vez quando ele volta, só a mais recente.
 * - Cada um mexe nas suas; master e administradores veem e pausam as dos outros.
 */

import type { Parametros } from './formato'
import type { PessoaResumo } from './emitidos'

export type Cadencia = 'weekly' | 'monthly'

export interface Agenda {
  id: string
  product_id: string
  template: string
  code: string
  params: { board_id?: string | null; project_id?: string | null; project_ids?: string[]; column_id?: string | null }
  cadence: Cadencia
  /** 0 = segunda ... 6 = domingo */
  weekday: number | null
  day: number | null
  hour: number
  active: boolean
  owner: PessoaResumo | null
  next_run_at: string
  last_run_at: string | null
  last_issue_id: string | null
  last_error: string | null
  created_at: string
}

export interface EscolhaDaAgenda {
  cadence: Cadencia
  weekday: number
  day: number
  hour: number
}

export const ESCOLHA_PADRAO: EscolhaDaAgenda = { cadence: 'weekly', weekday: 0, day: 1, hour: 8 }

/** O corpo do `POST /reports/schedules`: o modelo, o escopo do relatório aberto e quando. */
export function corpoDaAgenda(modelo: string, p: Parametros, escolha: EscolhaDaAgenda): Record<string, unknown> {
  const corpo: Record<string, unknown> = { template: modelo, cadence: escolha.cadence, hour: escolha.hour }
  if (escolha.cadence === 'weekly') corpo.weekday = escolha.weekday
  else corpo.day = escolha.day
  if (p.board_id) corpo.board_id = p.board_id
  if (p.project_id) corpo.project_id = p.project_id
  if (p.project_ids) corpo.project_ids = p.project_ids.split(',').filter(Boolean)
  // REP-14: a coluna da homologacao escolhida vai junto.
  if (p.column_id) corpo.column_id = p.column_id
  return corpo
}

/** O nome do dia da semana (0 = segunda) na língua da tela. */
export function nomeDoDia(indice: number, idioma: string): string {
  // 2026-11-30 é uma segunda-feira.
  const dia = new Date(Date.UTC(2026, 10, 30 + indice, 12))
  return new Intl.DateTimeFormat(idioma, { weekday: 'long', timeZone: 'UTC' }).format(dia)
}

/** "08:00" */
export function horaDaAgenda(hora: number): string {
  return `${String(hora).padStart(2, '0')}:00`
}

/** Quem pode pausar e quem pode mudar o resto (R33). */
export function podeNaAgenda(agenda: Pick<Agenda, 'owner'>, eu: { id: string; role: string } | null): { pausar: boolean; mudar: boolean } {
  if (!eu) return { pausar: false, mudar: false }
  const dono = agenda.owner?.id === eu.id
  const gerencia = eu.role === 'master' || eu.role === 'administrator'
  return { pausar: dono || gerencia, mudar: dono }
}
