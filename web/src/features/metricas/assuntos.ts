/**
 * Navegacao da pagina de Metricas (NGK-142, RM-28, decisoes MT1–MT15 de 09/12/2026): o catalogo
 * dos assuntos e dos paineis de cada um (nenhum painel da pagina antiga some), o endereco
 * (filtros, assunto e painel na busca, para o link de um painel abrir a pagina nele com os mesmos
 * filtros), os alertas do topo (so os que a API ja da) e o sinal de cada uma das seis perguntas.
 * Tudo puro: conferido em `npm run check`.
 *
 * F5 DevOps (NGK-137, 10/12/2026): o nono assunto, Inteligencia, logo depois de Riscos, com os
 * paineis Agentes de IA no fluxo, Fluxo real × quadro desenhado e Piora do fluxo (XmR); a piora
 * do fluxo entra nos alertas do topo.
 */

import { CLASSES, type ClasseServico, type SegmentoVisao } from '../../api/tipos'
import type { Chave } from '../../i18n'
import { PERIODOS, type FiltrosMetricas, type Periodo, type Resumo, type Series, type ValorMetrica } from './consultas'
import { seriesComPiora, type SerieXmr, type SinaisDoFluxo } from './inteligencia'

export type AssuntoId = 'indicadores' | 'fluxo' | 'tempo' | 'entrega' | 'demanda' | 'riscos' | 'inteligencia' | 'pessoas' | 'maturidade'

export type PainelId =
  | 'principais'
  | 'mais-indicadores'
  | 'cfd'
  | 'little'
  | 'idade'
  | 'eficiencia'
  | 'dispersao'
  | 'distribuicao'
  | 'previsao'
  | 'vazao'
  | 'dora'
  | 'mix'
  | 'demanda-projeto'
  | 'bloqueios'
  | 'devolucao'
  // NGK-150 (UP8): a taxa de descarte do upstream e a de aborto
  | 'descarte'
  // F4 DevOps (NGK-136): o SLA de correcao de seguranca
  | 'seguranca'
  | 'agentes'
  | 'fluxo-real'
  | 'piora'
  | 'pessoas'
  | 'kmm'

export const ASSUNTOS: AssuntoId[] = ['indicadores', 'fluxo', 'tempo', 'entrega', 'demanda', 'riscos', 'inteligencia', 'pessoas', 'maturidade']

/**
 * Os paineis na ordem da pagina. `largo` ocupa a linha inteira; os outros vao de dois em dois,
 * do mesmo tamanho (pedido do Paulo: caixas alinhadas e do mesmo tamanho), e cada assunto fecha
 * as linhas sem buraco.
 */
export const PAINEIS: { id: PainelId; assunto: AssuntoId; largo: boolean }[] = [
  { id: 'principais', assunto: 'indicadores', largo: true },
  { id: 'mais-indicadores', assunto: 'indicadores', largo: true },
  { id: 'cfd', assunto: 'fluxo', largo: true },
  // a idade do WIP tem uma faixa por coluna do quadro: precisa da linha inteira
  { id: 'idade', assunto: 'fluxo', largo: true },
  { id: 'little', assunto: 'fluxo', largo: false },
  { id: 'eficiencia', assunto: 'fluxo', largo: false },
  { id: 'dispersao', assunto: 'tempo', largo: false },
  { id: 'distribuicao', assunto: 'tempo', largo: false },
  { id: 'previsao', assunto: 'tempo', largo: true },
  { id: 'vazao', assunto: 'entrega', largo: true },
  { id: 'dora', assunto: 'entrega', largo: true },
  { id: 'mix', assunto: 'demanda', largo: true },
  { id: 'demanda-projeto', assunto: 'demanda', largo: true },
  { id: 'descarte', assunto: 'demanda', largo: true },
  { id: 'bloqueios', assunto: 'riscos', largo: false },
  { id: 'devolucao', assunto: 'riscos', largo: false },
  { id: 'seguranca', assunto: 'riscos', largo: true },
  // F5 DevOps (NGK-137): tabelas e graficos largos, cada um na linha inteira
  { id: 'agentes', assunto: 'inteligencia', largo: true },
  { id: 'fluxo-real', assunto: 'inteligencia', largo: true },
  { id: 'piora', assunto: 'inteligencia', largo: true },
  { id: 'pessoas', assunto: 'pessoas', largo: true },
  { id: 'kmm', assunto: 'maturidade', largo: true },
]

const IDS_DE_PAINEL: ReadonlySet<string> = new Set(PAINEIS.map((p) => p.id))

export function ehPainel(id: string | null | undefined): id is PainelId {
  return Boolean(id && IDS_DE_PAINEL.has(id))
}

export function ehAssunto(id: string | null | undefined): id is AssuntoId {
  return Boolean(id && (ASSUNTOS as string[]).includes(id))
}

export function assuntoDoPainel(painel: PainelId): AssuntoId {
  return PAINEIS.find((p) => p.id === painel)!.assunto
}

/** Os paineis de um assunto, sem os que a tela nao mostra (ex.: demanda por projeto sem `multi_project`). */
export function paineisDoAssunto(assunto: AssuntoId, visivel: (p: PainelId) => boolean = () => true): PainelId[] {
  return PAINEIS.filter((p) => p.assunto === assunto && visivel(p.id)).map((p) => p.id)
}

export const nomeDoAssunto = (a: AssuntoId): Chave => `mt.assunto.${a}` as Chave
export const nomeDoPainel = (p: PainelId): Chave => `mt.painel.${p}` as Chave
export const ajudaDoPainel = (p: PainelId, parte: 'mostra' | 'ler' | 'fazer'): Chave => `mt.ajuda.${p}.${parte}` as Chave

/** O id do elemento na pagina (a rolagem e o indice usam). */
export const idDoAssunto = (a: AssuntoId) => `assunto-${a}`
export const idDoPainel = (p: PainelId) => `painel-${p}`

/** Os fixados guardados que ainda existem, na ordem, sem repetir (a lista do usuario pode ser velha). */
export function fixadosValidos(guardados: readonly string[] | undefined): PainelId[] {
  return [...new Set((guardados ?? []).filter(ehPainel))]
}

export function alternarFixado(fixados: readonly PainelId[], painel: PainelId): PainelId[] {
  return fixados.includes(painel) ? fixados.filter((p) => p !== painel) : [...fixados, painel]
}

// ------------------------------------------------------------------ endereco

/** O que o endereco guarda alem dos filtros: o assunto aberto e o painel do link. */
export interface Foco {
  assunto?: AssuntoId
  painel?: PainelId
}

const DATA = /^\d{4}-\d{2}-\d{2}$/

/**
 * Os filtros e o foco lidos da busca do endereco; o que falta ou nao vale cai no padrao (o link
 * velho ou mexido a mao abre a pagina, so sem aquele filtro).
 */
export function lerEndereco(busca: URLSearchParams, padrao: FiltrosMetricas, segmentos: readonly SegmentoVisao[]): { filtros: FiltrosMetricas; foco: Foco } {
  const periodo = busca.get('periodo')
  const classe = busca.get('classe')
  const segmento = busca.get('segmento')
  const de = busca.get('de')
  const ate = busca.get('ate')
  const filtros: FiltrosMetricas = {
    ...padrao,
    periodo: PERIODOS.some((p) => p.chave === periodo) ? (periodo as Periodo) : padrao.periodo,
    projeto: busca.get('projeto') ?? padrao.projeto,
    classe: classe && (CLASSES as readonly string[]).includes(classe) ? (classe as ClasseServico) : padrao.classe,
    segmento: segmento && (segmentos as readonly string[]).includes(segmento) ? (segmento as SegmentoVisao) : padrao.segmento,
  }
  if (filtros.periodo === 'custom') {
    if (de && DATA.test(de)) filtros.de = de
    if (ate && DATA.test(ate)) filtros.ate = ate
  }
  const painel = busca.get('painel')
  const assunto = busca.get('assunto')
  const foco: Foco = {}
  if (ehPainel(painel)) {
    foco.painel = painel
    foco.assunto = assuntoDoPainel(painel)
  } else if (ehAssunto(assunto)) foco.assunto = assunto
  return { filtros, foco }
}

/** A busca do endereco: so o que difere do padrao, para o link ficar curto. */
export function escreverEndereco(filtros: FiltrosMetricas, padrao: FiltrosMetricas, foco: Foco = {}): string {
  const busca = new URLSearchParams()
  if (filtros.periodo !== padrao.periodo) busca.set('periodo', filtros.periodo)
  if (filtros.periodo === 'custom') {
    if (filtros.de) busca.set('de', filtros.de)
    if (filtros.ate) busca.set('ate', filtros.ate)
  }
  if (filtros.projeto) busca.set('projeto', filtros.projeto)
  if (filtros.classe) busca.set('classe', filtros.classe)
  if (filtros.segmento !== padrao.segmento) busca.set('segmento', filtros.segmento)
  if (foco.painel) busca.set('painel', foco.painel)
  else if (foco.assunto) busca.set('assunto', foco.assunto)
  const texto = busca.toString()
  return texto ? `?${texto}` : ''
}

// ------------------------------------------------------------------ alertas (MT7)

export type TipoDeAlerta = 'sle' | 'wip' | 'chegada' | 'piora'

export interface Alerta {
  tipo: TipoDeAlerta
  /** O painel que explica o alerta (o clique leva ate ele). */
  painel: PainelId
  /** Quantos cartoes (SLE), quantas colunas (WIP), o saldo do fluxo (chegada) ou quantos sinais (piora). */
  n: number
  /** As colunas acima do WIP, para a frase. */
  colunas?: string[]
  /** As series que pioraram (piora do fluxo), para a frase. */
  series?: SerieXmr[]
}

interface CategoriaDaIdade {
  id: string
  name: string
  count?: number
  wip_max?: number | null
}

/**
 * Os alertas do quadro que a API ja da (MT7): cartoes em andamento acima do SLE e colunas acima
 * do WIP (da idade do WIP), chegada maior que saida (o saldo do fluxo do resumo) e a piora do
 * fluxo (F5, DVO-19: os sinais XmR ativos na ultima semana inteira, um alerta so com as series
 * que pioraram; `sinais` so vem com a flag `devops_flow_insights`).
 */
export function alertasDoQuadro(dados: { idade?: Series; resumo?: Resumo; porProjeto: boolean; sinais?: Pick<SinaisDoFluxo, 'alerts'> }): Alerta[] {
  const alertas: Alerta[] = []
  const pontos = dados.idade?.series.find((s) => s.key === 'cards')?.points ?? []
  const acimaDoSle = pontos.filter((p) => p.over_sle === true).length
  if (acimaDoSle > 0) alertas.push({ tipo: 'sle', painel: 'idade', n: acimaDoSle })
  const colunas = ((dados.idade?.categories ?? []) as CategoriaDaIdade[]).filter((c) => (c.wip_max ?? 0) > 0 && (c.count ?? 0) > (c.wip_max ?? 0))
  if (colunas.length > 0) alertas.push({ tipo: 'wip', painel: 'idade', n: colunas.length, colunas: colunas.map((c) => c.name) })
  const saldo = dados.resumo?.metrics.net_flow?.value
  if (saldo != null && saldo > 0) alertas.push({ tipo: 'chegada', painel: dados.porProjeto ? 'demanda-projeto' : 'cfd', n: saldo })
  const sinais = dados.sinais?.alerts ?? []
  if (sinais.length > 0) alertas.push({ tipo: 'piora', painel: 'piora', n: sinais.length, series: seriesComPiora(dados.sinais) })
  return alertas
}

// ------------------------------------------------------------------ sinais das perguntas (MT2)

export type Sinal = 'bom' | 'alerta' | 'perigo' | 'neutro'

/** A partir de quanto a piora contra o periodo anterior acende o alerta (10%). */
export const PIORA_QUE_ALERTA = 10

/** O sinal da tendencia: melhorou e bom; piorou 10% ou mais e alerta; o resto, neutro. */
export function sinalDaTendencia(valor: Pick<ValorMetrica, 'trend_pct' | 'higher_is_better'> | undefined): Sinal {
  if (!valor || valor.trend_pct == null || valor.higher_is_better == null || valor.trend_pct === 0) return 'neutro'
  const melhorou = valor.trend_pct > 0 === valor.higher_is_better
  if (melhorou) return 'bom'
  return Math.abs(valor.trend_pct) >= PIORA_QUE_ALERTA ? 'alerta' : 'neutro'
}

/** Quanto tempo leva? Acima do SLE do quadro e perigo; sem SLE, vale a tendencia. */
export function sinalDoLeadTime(p85: ValorMetrica | undefined, sleDias: number | null | undefined): Sinal {
  if (p85?.value != null && sleDias && p85.value > sleDias) return 'perigo'
  return sinalDaTendencia(p85)
}

/** A coluna de espera onde o cartao fica mais tempo (o "onde acumula" da eficiencia). */
export interface ColunaDeEspera {
  column_name: string
  avg_days_per_card: number
  share_of_lead_time_pct: number
  kind: string
}

/** Quanto do lead time numa coluna so ja acende o alerta em "Onde trava?" (30%). */
export const ESPERA_QUE_ALERTA = 30

/** A coluna que mais segura o trabalho: a de espera com mais dias por cartao (sem espera, a maior). */
export function ondeTrava(colunas: readonly ColunaDeEspera[] | undefined): ColunaDeEspera | null {
  const todas = [...(colunas ?? [])].filter((c) => c.kind !== 'done' && c.avg_days_per_card > 0)
  const espera = todas.filter((c) => c.kind === 'queue')
  const base = espera.length ? espera : todas
  return base.sort((a, b) => b.avg_days_per_card - a.avg_days_per_card)[0] ?? null
}

export function sinalDaTrava(coluna: ColunaDeEspera | null, espera: ValorMetrica | undefined): Sinal {
  if (coluna && coluna.share_of_lead_time_pct >= ESPERA_QUE_ALERTA) return 'alerta'
  return sinalDaTendencia(espera)
}

/** O que entra? Chegando mais do que sai, a fila cresce: alerta. */
export function sinalDaChegada(saldo: ValorMetrica | undefined): Sinal {
  if (saldo?.value == null) return 'neutro'
  return saldo.value > 0 ? 'alerta' : 'bom'
}

/** Os assuntos marcados no indice: o dos alertas e o das perguntas com alerta ou perigo. */
export function assuntosComAlerta(alertas: readonly Alerta[], perguntas: readonly { assunto: AssuntoId; sinal: Sinal }[]): Set<AssuntoId> {
  const marcados = new Set<AssuntoId>(alertas.map((a) => assuntoDoPainel(a.painel)))
  for (const p of perguntas) if (p.sinal === 'alerta' || p.sinal === 'perigo') marcados.add(p.assunto)
  return marcados
}
