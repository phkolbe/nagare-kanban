/**
 * O assunto Inteligencia das Metricas (F5 DevOps, NGK-137, DVO-17 a DVO-19, 10/12/2026): os
 * formatos das tres respostas da API (`/metrics/ai-agents`, `/metrics/real-flow`,
 * `/metrics/flow-signals`) e dos padroes de agente (`/devops/agent-patterns`), e as contas puras
 * dos paineis: a frase de cada sugestao do fluxo real, os arcos dos saltos e das voltas, os
 * limites que o grafico XmR desenha, o rotulo dos limites provisorios e as series que pioraram.
 * Sem React: conferido em `npm run check`.
 */

import { eixoRedondo } from '../../graficos/escalas'
import type { Chave } from '../../i18n/mensagens'
import type { Traducao } from '../../i18n/texto'
import type { Painel } from './consultas'

/** O painel da pagina e a chamada da API que ele faz (a flag vem de `flagDoPainel`). */
export const API_DOS_PAINEIS_F5 = {
  agentes: 'ai-agents',
  'fluxo-real': 'real-flow',
  piora: 'flow-signals',
} as const satisfies Record<string, Painel>

// ------------------------------------------------------------------ agentes de IA (DVO-17)

export type TipoDeAutor = 'human' | 'agent' | 'bot'
/** A ordem da barra e da legenda: agente, pessoa, bot. */
export const TIPOS_DE_AUTOR: TipoDeAutor[] = ['agent', 'human', 'bot']
export type GrupoDeCartao = 'agent' | 'human' | 'mixed'

/** As cores de quem escreveu (variaveis do tema, claro e escuro). */
export const COR_DO_AUTOR: Record<TipoDeAutor | 'mixed', string> = {
  agent: 'var(--ng-cfd-7)',
  human: 'var(--ng-cfd-1)',
  bot: 'var(--muted)',
  mixed: 'var(--ng-cfd-4)',
}

export interface Percentis {
  p50: number | null
  p85: number | null
  sample_size: number
  low_confidence: boolean
}

export interface BlocoDeRevisao {
  prs: number
  asked_review: number
  waiting_now: number
  human_reviews: number
  reviews_per_pr: number | null
  wait_hours: Percentis & { total: number | null }
}

export interface PadroesDeAgente {
  coauthors: string[]
  agent_logins: string[]
  bot_logins: string[]
}

export interface PadroesSalvos extends PadroesDeAgente {
  defaults: PadroesDeAgente
  is_default: boolean
}

export interface AgentesNoFluxo {
  changes: {
    total: number
    by_kind: Record<TipoDeAutor, number>
    by_type: { pr: Record<TipoDeAutor, number>; commit: Record<TipoDeAutor, number> }
    agent_share: number | null
    weekly: ({ week: string } & Record<TipoDeAutor, number>)[]
  }
  groups: {
    key: GrupoDeCartao
    wip: number
    delivered: number
    lead_time_days: Percentis
    rework_rate: number | null
    reworked: number
  }[]
  delivered: number
  delivered_without_code: number
  review_load: {
    agent: BlocoDeRevisao
    human: BlocoDeRevisao
    share_of_human_reviews: number | null
    human_reviews_total: number
  }
  patterns: PadroesDeAgente
  sample_size: number
  low_confidence: boolean
}

/** Sem mudanca de codigo no periodo: o painel mostra so o estado vazio. */
export function semMudancas(d: Pick<AgentesNoFluxo, 'changes'> | undefined): boolean {
  return !d || d.changes.total === 0
}

/** A parte de cada tipo de autor nas mudancas (a barra de 100%), na ordem da legenda. */
export function parcelasDosAutores(porTipo: Record<TipoDeAutor, number>): { tipo: TipoDeAutor; n: number; pct: number }[] {
  const total = TIPOS_DE_AUTOR.reduce((soma, tipo) => soma + (porTipo[tipo] ?? 0), 0)
  return TIPOS_DE_AUTOR.map((tipo) => {
    const n = porTipo[tipo] ?? 0
    return { tipo, n, pct: total ? (100 * n) / total : 0 }
  })
}

/** Os padroes em vigor numa linha (vazio vira "nenhum"). */
export function listaDePadroes(valores: readonly string[] | undefined, nenhum: string): string {
  return valores && valores.length ? valores.join(', ') : nenhum
}

/** Lista de um padrao lida da caixa de texto: um por linha, sem vazios nem repetidos. */
export function lerListaDePadroes(texto: string): string[] {
  const vistos = new Set<string>()
  const saida: string[] = []
  for (const linha of texto.split(/\r?\n/)) {
    const valor = linha.trim()
    if (!valor || vistos.has(valor.toLowerCase())) continue
    vistos.add(valor.toLowerCase())
    saida.push(valor)
  }
  return saida
}

/** O maximo de itens de cada lista (`MAX_PATTERNS` do servidor). */
export const MAXIMO_DE_PADROES = 50

// ------------------------------------------------------------------ fluxo real (DVO-18)

export interface ColunaDoFluxoReal {
  id: string
  name: string | null
  kind: string | null
  position: number | null
  is_commitment_point: boolean
  is_delivery_point: boolean
  entered: number
  crossed_without_stopping: number
  use_share: number | null
  days_p50: number | null
  cards: number
}

export type TipoDeAresta = 'forward' | 'skip' | 'back'

export interface Aresta {
  from: string
  to: string
  count: number
  cards: number
  kind: TipoDeAresta
}

export interface Variante {
  columns: string[]
  count: number
  share: number | null
}

export type TipoDeSugestao = 'unused_column' | 'rarely_used' | 'hidden_step' | 'early_start' | 'frequent_return'
export const TIPOS_DE_SUGESTAO: TipoDeSugestao[] = ['unused_column', 'rarely_used', 'hidden_step', 'early_start', 'frequent_return']
export type Marco = 'merged' | 'staging' | 'production' | 'released'
export const MARCOS: Marco[] = ['merged', 'staging', 'production', 'released']

export interface CartaoDeExemplo {
  id: string
  key: string | null
  title: string | null
}

export interface Sugestao {
  kind: TipoDeSugestao
  column_id: string | null
  column: string | null
  cards: number
  of?: number
  share?: number | null
  upstream?: boolean
  after?: Marco
  days_p50?: number | null
  to_column_id?: string
  to_column?: string | null
  examples: CartaoDeExemplo[]
}

export interface FluxoReal {
  columns: ColunaDoFluxoReal[]
  graph: Aresta[]
  variants: Variante[]
  suggestions: Sugestao[]
  sample_size: number
  enough_sample: boolean
  min_cards: number
  min_evidence: number
  only_suggests: boolean
}

/**
 * A frase de uma sugestao (decisao do Paulo, 10/12/2026). Antes do compromisso, a coluna sem
 * uso ou pouco usada pode ser opcional por politica: a frase ganha essa ressalva.
 */
export function fraseDaSugestao(s: Sugestao, tr: Pick<Traducao, 't' | 'numero'>): string {
  const { t, numero } = tr
  const coluna = s.column ?? '?'
  const pct = (v: number | null | undefined) => numero(v ?? 0, 0)
  let frase: string
  switch (s.kind) {
    case 'unused_column':
      frase = t('f5.sug.unused_column', { coluna, n: s.cards })
      break
    case 'rarely_used':
      frase = t('f5.sug.rarely_used', { coluna, n: s.cards, de: s.of ?? s.cards, pct: pct(s.share) })
      break
    case 'hidden_step': {
      const marco: Marco = s.after && MARCOS.includes(s.after) ? s.after : 'merged'
      const dias = s.days_p50 ?? 0
      frase = t(`f5.sug.hidden_step.${marco}` as Chave, { coluna, n: s.cards, dias: t('f5.dias', { n: numero(dias, dias < 10 ? 1 : 0) }) })
      break
    }
    case 'early_start':
      frase = t('f5.sug.early_start', { coluna, n: s.cards })
      break
    case 'frequent_return':
      frase = t('f5.sug.frequent_return', { coluna, para: s.to_column ?? '?', n: s.cards, de: s.of ?? s.cards, pct: pct(s.share) })
      break
    default:
      frase = coluna
  }
  if (s.upstream && (s.kind === 'unused_column' || s.kind === 'rarely_used')) frase = `${frase} ${t('f5.sug.upstream')}`
  return frase
}

/** Um caminho pelo nome das colunas, na ordem: "Próximos → Em construção → Concluído". */
export function nomeDoCaminho(v: Pick<Variante, 'columns'>, colunas: readonly Pick<ColunaDoFluxoReal, 'id' | 'name'>[]): string {
  const nomes = new Map(colunas.map((c) => [c.id, c.name ?? '?']))
  return v.columns.map((id) => nomes.get(id) ?? '?').join(' → ')
}

export interface Arco {
  /** Posicao das colunas na ordem do quadro. */
  de: number
  para: number
  cartoes: number
  tipo: 'skip' | 'back'
  /** Espessura do traco, pelo numero de cartoes (1,5 a 7 px). */
  espessura: number
}

/** Os saltos (por cima) e as voltas (por baixo) do caminho real, do mais largo ao mais estreito. */
export function arcosDoFluxo(colunas: readonly Pick<ColunaDoFluxoReal, 'id'>[], grafo: readonly Aresta[]): Arco[] {
  const posicao = new Map(colunas.map((c, i) => [c.id, i]))
  const arestas = grafo.filter((a) => a.kind !== 'forward' && posicao.has(a.from) && posicao.has(a.to))
  const maior = Math.max(1, ...arestas.map((a) => a.cards))
  return arestas
    .map((a) => ({
      de: posicao.get(a.from)!,
      para: posicao.get(a.to)!,
      cartoes: a.cards,
      tipo: a.kind as 'skip' | 'back',
      espessura: Math.round((1.5 + (5.5 * a.cards) / maior) * 10) / 10,
    }))
    .sort((x, y) => Math.abs(y.para - y.de) - Math.abs(x.para - x.de) || y.cartoes - x.cartoes)
}

// ------------------------------------------------------------------ piora do fluxo (DVO-19)

export type SerieXmr = 'throughput' | 'wip_age' | 'net_flow'
export const SERIES_XMR: SerieXmr[] = ['throughput', 'wip_age', 'net_flow']
export type RegraXmr = 'beyond_limit' | 'run_of_eight' | 'three_of_four' | 'moving_range'
export const REGRAS_XMR: RegraXmr[] = ['beyond_limit', 'run_of_eight', 'three_of_four', 'moving_range']

export interface PontoXmr {
  week: string
  value: number | null
  moving_range: number | null
  signals: RegraXmr[]
}

export interface LimitesXmr {
  centre: number
  upper: number
  lower: number
  mr_bar: number
  mr_upper: number
  provisional: boolean
  baseline: number
}

export interface GraficoXmr {
  series: SerieXmr
  worse: 'up' | 'down'
  points: PontoXmr[]
  limits: LimitesXmr | null
  enough_sample: boolean
}

export interface CartaoDoPorque {
  id: string
  key: string | null
  title: string | null
  age_days: number | null
  column: string | null
  assignee_id: string | null
}

export interface AlertaXmr {
  series: SerieXmr
  rule: RegraXmr
  week: string
  episode_week: string
  value: number | null
  centre: number | null
  limit: number | null
  provisional: boolean
  why: { column_id: string | null; column: string | null; cards: CartaoDoPorque[]; count: number }
}

export interface SinaisDoFluxo {
  charts: GraficoXmr[]
  alerts: AlertaXmr[]
  weeks: number
  min_points: number
  baseline_points: number
}

/** As series com sinal ativo, sem repetir, na ordem dos graficos (o alerta do topo as nomeia). */
export function seriesComPiora(sinais: Pick<SinaisDoFluxo, 'alerts'> | undefined): SerieXmr[] {
  const ativas = new Set((sinais?.alerts ?? []).map((a) => a.series))
  return SERIES_XMR.filter((s) => ativas.has(s))
}

/** "limites provisórios (n de 20 semanas)", ou `null` quando ja sao fixos ou nao ha limites. */
export function rotuloDosLimites(limites: LimitesXmr | null, semanasDaBase: number, tr: Pick<Traducao, 't'>): string | null {
  if (!limites || !limites.provisional) return null
  return tr.t('f5.xmr.provisorios', { n: limites.baseline, total: semanasDaBase })
}

/**
 * As linhas que o grafico desenha: o centro, o limite de cima e o de baixo. Vazao e idade nao
 * ficam abaixo de zero: o limite de baixo negativo nao e desenhado. A chegada − saida pode.
 */
export function limitesDesenhados(g: Pick<GraficoXmr, 'series' | 'limits'>): { centro: number; superior: number; inferior: number | null } | null {
  if (!g.limits) return null
  const { centre, upper, lower } = g.limits
  const podeNegativo = g.series === 'net_flow'
  return { centro: centre, superior: upper, inferior: !podeNegativo && lower < 0 ? null : lower }
}

/** O dominio e as marcas do eixo de um grafico XmR (pontos e linhas cabem). */
export function eixoDoXmr(g: Pick<GraficoXmr, 'series' | 'limits' | 'points'>): { dominio: [number, number]; marcas: number[] } {
  const linhas = limitesDesenhados(g)
  const valores = [
    ...g.points.map((p) => p.value).filter((v): v is number => v != null),
    ...(linhas ? [linhas.centro, linhas.superior, ...(linhas.inferior == null ? [] : [linhas.inferior])] : []),
  ]
  const minimo = Math.min(0, ...valores)
  const maximo = Math.max(0, ...valores)
  return eixoRedondo(minimo, maximo === minimo ? minimo + 1 : maximo, 4)
}
