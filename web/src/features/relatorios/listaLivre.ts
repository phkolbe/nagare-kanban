/**
 * Parte pura da lista livre de cartoes (REP-07, NGK-122, 30/11/2026; decisao R39). Conferida por
 * `checks/telas.check.ts`.
 *
 * - A pessoa escolhe as colunas da tabela (`fields`, na ordem fixa do servidor).
 * - Um filtro salvo guarda nome, filtros e colunas nas preferencias da pessoa
 *   (`preferences.saved_card_lists`, ate 20), valendo em qualquer aparelho.
 * - A lista livre so existe ao vivo: nao e emitida nem agendada.
 */

import type { Parametros } from './formato'

/** As colunas que a tabela pode ter, na ordem em que aparecem (a mesma do servidor). */
export const CAMPOS_DA_LISTA = [
  'card',
  'board',
  'column',
  'project',
  'client',
  'service_class',
  'demand_type',
  'card_type',
  'assignee',
  'tags',
  'created',
  'committed',
  'delivered',
  'due_date',
  'lead_time',
  'age',
  'blocked',
] as const

export type CampoDaLista = (typeof CAMPOS_DA_LISTA)[number]

/** As colunas de quem nao escolheu nenhuma. */
export const CAMPOS_PADRAO: readonly CampoDaLista[] = ['card', 'column', 'project', 'service_class', 'assignee', 'created', 'delivered']

/** As colunas escolhidas (`fields` da busca), na ordem fixa; nada valido: as padrao. */
export function camposEscolhidos(fields: string | undefined): CampoDaLista[] {
  const pedidos = new Set((fields ?? '').split(',').map((c) => c.trim()))
  const validos = CAMPOS_DA_LISTA.filter((c) => pedidos.has(c))
  return validos.length ? validos : [...CAMPOS_PADRAO]
}

/** Liga ou desliga uma coluna; a tabela nunca fica sem nenhuma. */
export function alternarCampo(fields: string | undefined, campo: CampoDaLista): string {
  const atuais = new Set<CampoDaLista>(camposEscolhidos(fields))
  if (atuais.has(campo)) {
    if (atuais.size === 1) return [...atuais].join(',')
    atuais.delete(campo)
  } else {
    atuais.add(campo)
  }
  return CAMPOS_DA_LISTA.filter((c) => atuais.has(c)).join(',')
}

export interface FiltroSalvo {
  name: string
  params: Record<string, string>
}

/** Quantos filtros uma pessoa guarda (R39). */
export const MAXIMO_DE_FILTROS = 20

/** O que um filtro salvo guarda: o periodo, os filtros e as colunas. */
export const CHAVES_DO_FILTRO: readonly (keyof Parametros)[] = [
  'period',
  'date',
  'from',
  'to',
  'board_id',
  'project_id',
  'column_id',
  'client',
  'service_class',
  'tag',
  'date_field',
  'fields',
]

/** Os parametros da tela que vao para o filtro salvo (sem os vazios). */
export function paramsDoFiltro(p: Parametros): Record<string, string> {
  const params: Record<string, string> = {}
  for (const chave of CHAVES_DO_FILTRO) {
    const valor = p[chave]
    if (valor) params[chave] = valor
  }
  return params
}

/**
 * A lista nova com o filtro salvo: o mesmo nome (sem diferenca de maiusculas) e substituido no
 * lugar; um nome novo vai para o fim. `null` quando ja ha 20 e o nome e novo, ou o nome e vazio.
 */
export function salvarFiltro(lista: readonly FiltroSalvo[], nome: string, p: Parametros): FiltroSalvo[] | null {
  const limpo = nome.trim()
  if (!limpo) return null
  const novo: FiltroSalvo = { name: limpo.slice(0, 80), params: paramsDoFiltro(p) }
  const indice = lista.findIndex((f) => f.name.toLocaleLowerCase() === limpo.toLocaleLowerCase())
  if (indice >= 0) return lista.map((f, i) => (i === indice ? novo : f))
  if (lista.length >= MAXIMO_DE_FILTROS) return null
  return [...lista, novo]
}

export function removerFiltro(lista: readonly FiltroSalvo[], nome: string): FiltroSalvo[] {
  return lista.filter((f) => f.name !== nome)
}

/** Os parametros da tela de um filtro salvo (semana, se ele nao guardou o periodo). */
export function parametrosDoFiltro(filtro: FiltroSalvo): Parametros {
  const periodo = filtro.params.period
  const p: Parametros = { period: periodo === 'month' || periodo === 'custom' ? periodo : 'week' }
  for (const chave of CHAVES_DO_FILTRO) {
    if (chave === 'period') continue
    const valor = filtro.params[chave]
    if (valor) p[chave] = valor
  }
  return p
}

/** Os clientes dos projetos, sem repetir, em ordem alfabetica (as opcoes do filtro). */
export function clientesDosProjetos(projetos: readonly { client_name?: string | null }[]): string[] {
  const nomes = new Set<string>()
  for (const projeto of projetos) {
    const nome = projeto.client_name?.trim()
    if (nome) nomes.add(nome)
  }
  return [...nomes].sort((a, b) => a.localeCompare(b, 'pt-BR'))
}
