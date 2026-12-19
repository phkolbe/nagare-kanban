/**
 * Parte pura do REP-19, o relatorio de impacto em Reports (NGK-206, decisoes-nagare §29,
 * RI1–RI8). Conferida por `checks/telas.check.ts`.
 *
 * - O relatorio abre nos ultimos 90 dias, em Intervalo (RI6), com o quadro padrao.
 * - Os quadros escolhidos vao na URL como `board_ids=a,b` (ate 20, como a API).
 * - O limite de lote (RI4) e um inteiro de 0 a 10000; vazio e o padrao (10).
 * - O rascunho de caso (RI3, RI7) leva os mesmos quadros, o periodo resolvido do relatorio, a
 *   data da mudanca e o limite; o titulo e o rotulo de cada quadro sao obrigatorios.
 */

import type { Documento, Parametros } from './formato'

/** Quantos dias o relatorio de impacto mostra quando ninguem escolheu o periodo (RI6). */
export const DIAS_PADRAO_DO_IMPACTO = 90
/** Quantos quadros um relatorio junta (o `MAX_BOARDS` da API). */
export const MAXIMO_DE_QUADROS = 20
/** O limite de lote da API quando nada e informado (EC11). */
export const LIMITE_DE_LOTE_PADRAO = 10
const LIMITE_DE_LOTE_MAXIMO = 10000

function somarDias(dia: string, dias: number): string {
  const d = new Date(`${dia}T00:00:00Z`)
  d.setUTCDate(d.getUTCDate() + dias)
  return d.toISOString().slice(0, 10)
}

/**
 * O que falta na URL quando o REP-19 abre: o periodo (se nenhum veio na busca) e o quadro padrao
 * (se nenhum foi escolhido). Vazio quando nao falta nada.
 */
export function abrirImpacto(busca: URLSearchParams, hoje: string, quadroPadrao: string | undefined): Partial<Parametros> {
  const novo: Partial<Parametros> = {}
  if (!busca.get('period')) Object.assign(novo, { period: 'custom', from: somarDias(hoje, -DIAS_PADRAO_DO_IMPACTO), to: hoje, date: undefined })
  if (!busca.get('board_ids') && quadroPadrao) novo.board_ids = quadroPadrao
  return novo
}

/** Os quadros escolhidos, sem repetir. */
export function quadrosEscolhidos(valor: string | undefined): string[] {
  return [...new Set((valor ?? '').split(',').map((v) => v.trim()).filter(Boolean))]
}

/** Marca ou desmarca um quadro; passar do maximo nao muda nada. */
export function alternarQuadro(valor: string | undefined, quadro: string): string | undefined {
  const atuais = quadrosEscolhidos(valor)
  const novos = atuais.includes(quadro) ? atuais.filter((q) => q !== quadro) : atuais.length >= MAXIMO_DE_QUADROS ? atuais : [...atuais, quadro]
  return novos.length ? novos.join(',') : undefined
}

/** O limite de lote digitado, ou `null` quando nao e um inteiro de 0 a 10000 (vazio: o padrao). */
export function limiteDeLote(texto: string): string | undefined | null {
  const limpo = texto.trim()
  if (!limpo) return undefined
  if (!/^\d+$/.test(limpo)) return null
  const n = Number(limpo)
  return n <= LIMITE_DE_LOTE_MAXIMO ? String(n) : null
}

/**
 * A data da mudanca cabe no periodo do Intervalo (estritamente dentro, como a API)? Na Semana e
 * no Mes a tela nao sabe os limites antes do relatorio chegar: a API responde.
 */
export function mudancaNoPeriodo(p: Pick<Parametros, 'period' | 'from' | 'to' | 'change_date'>): boolean {
  if (!p.change_date || p.period !== 'custom' || !p.from || !p.to) return true
  return p.change_date > p.from && p.change_date <= p.to
}

export interface QuadroDoCaso {
  board_id: string
  label: string
}

/** O rascunho so sai com titulo e com o rotulo publico de cada quadro (RI7). */
export function rascunhoPronto(titulo: string, quadros: string[], rotulos: Record<string, string>): boolean {
  return Boolean(titulo.trim()) && quadros.length > 0 && quadros.every((q) => Boolean((rotulos[q] ?? '').trim()))
}

/** O corpo do `POST /impact-cases`: os quadros do relatorio e o periodo ja resolvido. */
export function corpoDoRascunho(
  titulo: string,
  quadros: string[],
  rotulos: Record<string, string>,
  p: Pick<Parametros, 'change_date' | 'bulk_threshold'>,
  doc: Pick<Documento, 'period'>,
): Record<string, unknown> {
  const corpo: Record<string, unknown> = {
    title: titulo.trim(),
    boards: quadros.map((q): QuadroDoCaso => ({ board_id: q, label: (rotulos[q] ?? '').trim() })),
    from: doc.period.from,
    to: doc.period.to,
  }
  if (p.change_date) corpo.change_date = p.change_date
  if (p.bulk_threshold !== undefined && p.bulk_threshold !== '') corpo.bulk_threshold = Number(p.bulk_threshold)
  return corpo
}
