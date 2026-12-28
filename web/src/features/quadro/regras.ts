/**
 * Regras do quadro que a tela antecipa (o servidor confere de novo e tem a palavra final):
 * o fluxo anda para frente, envelope lacrado nao se move e o WIP so sinaliza: passar dele vale e
 * fica marcado (DV4, NGK-132). Sob a politica `block` do produto (DV5) a coluna (ou o grupo)
 * cheia recusa o cartao e o `expedite` passa pela coluna cheia com aviso (SPEC §6). Com a volta
 * liberada no quadro (DV6), o movimento para tras vira devolucao com categoria e motivo.
 * Cartao de projeto em espera nao muda de coluna, em nenhuma direcao (OH1, NGK-245).
 */

import type { Cartao, ClasseServico, Coluna, LugarNaColuna, PoliticaWip, ProjetoEmEspera, Quadro, SituacaoWip, TipoDemanda } from '../../api/tipos'
import type { Chave } from '../../i18n/mensagens'

/** Ordem do fluxo: montante antes de jusante, depois a posicao. */
export function ordenarColunas(colunas: readonly Coluna[]): Coluna[] {
  const peso = (c: Coluna) => (c.segment === 'upstream' ? 0 : 1)
  return [...colunas].sort((a, b) => peso(a) - peso(b) || a.position - b.position)
}

export interface Destino {
  estado: 'ok' | 'aviso' | 'invalido'
  motivo?: Chave
  /** Para tras num quadro que libera a volta: pede categoria e motivo (DV6). */
  devolucao?: boolean
}

/** O que muda a regra de mover de um quadro: a politica de WIP do produto e a volta liberada. */
export interface RegrasDoQuadro {
  politica: PoliticaWip
  volta: boolean
  /** Os projetos em espera do quadro (OH1, NGK-245): os cartoes deles nao se movem. */
  emEspera?: readonly string[]
}

export const REGRAS_PADRAO: RegrasDoQuadro = { politica: 'signal', volta: false }

export function regrasDo(
  quadro: Pick<Quadro, 'wip_policy' | 'allow_rework'> | null | undefined,
  emEspera: readonly Pick<ProjetoEmEspera, 'id'>[] = [],
): RegrasDoQuadro {
  return {
    politica: quadro?.wip_policy === 'block' ? 'block' : 'signal',
    volta: Boolean(quadro?.allow_rework),
    ...(emEspera.length > 0 ? { emEspera: emEspera.map((p) => p.id) } : {}),
  }
}

/** Onde o projeto em espera ainda recebe cartao novo (OH12): os envelopes e a primeira coluna depois deles. */
export function colunasDeEntrada(colunas: readonly Coluna[]): Coluna[] {
  const ordem = ordenarColunas(colunas)
  const primeira = ordem.find((c) => c.kind !== 'envelope')
  return [...ordem.filter((c) => c.kind === 'envelope'), ...(primeira ? [primeira] : [])]
}

type CartaoQueMove = Pick<Cartao, 'column_id' | 'envelope_state' | 'service_class'> & Partial<Pick<Cartao, 'delivered_at' | 'project_id'>>

/** O projeto do cartao esta em espera (OH1). */
export function paradoPelaEspera(cartao: Partial<Pick<Cartao, 'project_id'>>, regras: RegrasDoQuadro): boolean {
  return Boolean(cartao.project_id && regras.emEspera?.includes(cartao.project_id))
}

/** Cartao entregue (ou parado na coluna de entrega) nao volta (decisao do Paulo, 06/12/2026). */
function entregue(cartao: CartaoQueMove, colunas: readonly Coluna[]): boolean {
  return Boolean(cartao.delivered_at) || Boolean(colunas.find((c) => c.id === cartao.column_id)?.is_delivery_point)
}

export function validarDestino(
  cartao: CartaoQueMove,
  destinoId: string,
  colunas: readonly Coluna[],
  wip: SituacaoWip | undefined,
  regras: RegrasDoQuadro = REGRAS_PADRAO,
): Destino {
  // A propria coluna recebe o cartao para mudar a ordem (NGK-129), lacrado inclusive: ele nao sai dela.
  if (destinoId === cartao.column_id) return { estado: 'ok', motivo: 'mover.reordenar' }
  if (paradoPelaEspera(cartao, regras)) return { estado: 'invalido', motivo: 'mover.projeto_em_espera' }
  if (cartao.envelope_state === 'sealed') return { estado: 'invalido', motivo: 'mover.lacrado' }
  const ordem = ordenarColunas(colunas).map((c) => c.id)
  const de = ordem.indexOf(cartao.column_id)
  const para = ordem.indexOf(destinoId)
  if (para < 0) return { estado: 'invalido', motivo: 'mover.coluna_desconhecida' }
  const paraTras = de >= 0 && para < de
  if (paraTras) {
    if (!regras.volta) return { estado: 'invalido', motivo: 'mover.para_tras' }
    if (entregue(cartao, colunas)) return { estado: 'invalido', motivo: 'mover.entregue_nao_volta' }
  }
  const devolucao: Destino = { estado: 'aviso', motivo: 'mover.devolucao', devolucao: true }
  const barra = regras.politica === 'block'
  const destino = colunas.find((c) => c.id === destinoId)
  const celula = wip?.columns[destinoId]
  const cheia = celula?.max != null && celula.count >= celula.max
  if (cheia) {
    if (cartao.service_class === 'expedite' && barra) return paraTras ? devolucao : { estado: 'aviso', motivo: 'mover.expedite_passa' }
    if (barra) return { estado: 'invalido', motivo: 'mover.coluna_cheia' }
    return paraTras ? devolucao : { estado: 'aviso', motivo: 'mover.acima_do_wip' }
  }
  const origem = colunas.find((c) => c.id === cartao.column_id)
  const grupo = destino?.group_id ? wip?.groups[destino.group_id] : undefined
  const mesmoGrupo = origem?.group_id != null && origem.group_id === destino?.group_id
  if (grupo?.max != null && !mesmoGrupo && grupo.count >= grupo.max) {
    if (barra) return { estado: 'invalido', motivo: 'mover.grupo_cheio' }
    return paraTras ? devolucao : { estado: 'aviso', motivo: 'mover.acima_do_wip' }
  }
  if (paraTras) return devolucao
  if (celula?.max != null && celula.count + 1 >= celula.max) return { estado: 'aviso', motivo: 'mover.no_limite' }
  return { estado: 'ok' }
}

/** Para onde o cartao pode ir pelo menu de mover (teclado): so para frente. */
export function destinosAFrente(cartao: Pick<Cartao, 'column_id'>, colunas: readonly Coluna[]): Coluna[] {
  const ordem = ordenarColunas(colunas)
  const de = ordem.findIndex((c) => c.id === cartao.column_id)
  return ordem.slice(de + 1)
}

/**
 * Os destinos do menu de mover: para frente e, com a volta liberada no quadro (DV6) e o cartao
 * ainda nao entregue, tambem as colunas anteriores (a devolucao).
 */
export function destinosDoMenu(cartao: CartaoQueMove, colunas: readonly Coluna[], regras: RegrasDoQuadro = REGRAS_PADRAO): Coluna[] {
  if (!regras.volta || entregue(cartao, colunas)) return destinosAFrente(cartao, colunas)
  return ordenarColunas(colunas).filter((c) => c.id !== cartao.column_id)
}

// ------------------------------------------------------------ ordem na coluna (NGK-129)

/** A ordem dos cartoes numa coluna: a posicao, e a chave desempata (dados antigos). */
export function compararNaColuna(a: Pick<Cartao, 'position' | 'key'>, b: Pick<Cartao, 'position' | 'key'>): number {
  return a.position - b.position || a.key.localeCompare(b.key)
}

export type Direcao = 'cima' | 'baixo' | 'topo' | 'fim'

/**
 * O lugar novo de um cartao pelo teclado, entre os cartoes que a pessoa ve (`visiveis`, ja na
 * ordem da tela). Sempre pelo vizinho visivel: com filtro ou raia, os escondidos nao trocam de
 * lugar entre si (decisao do Paulo, 29/11/2026). `null`: ja esta na ponta.
 */
export function lugarPeloTeclado(visiveis: readonly Pick<Cartao, 'id'>[], cartaoId: string, direcao: Direcao): LugarNaColuna | null {
  const i = visiveis.findIndex((c) => c.id === cartaoId)
  if (i < 0) return null
  const ultimo = visiveis.length - 1
  if ((direcao === 'cima' || direcao === 'topo') && i === 0) return null
  if ((direcao === 'baixo' || direcao === 'fim') && i === ultimo) return null
  if (direcao === 'cima') return { before_card_id: visiveis[i - 1]!.id }
  if (direcao === 'baixo') return { after_card_id: visiveis[i + 1]!.id }
  if (direcao === 'topo') return { before_card_id: visiveis[0]!.id }
  return { after_card_id: visiveis[ultimo]!.id }
}

/**
 * O lugar novo ao soltar um arrasto na propria coluna: antes ou depois do cartao sob o ponteiro
 * (`alvoId`) ou, sem cartao sob ele (o vazio da celula), depois do ultimo visivel. `null` quando
 * o cartao ja esta ali (nada a gravar).
 */
export function lugarAoSoltar(
  visiveis: readonly Pick<Cartao, 'id'>[],
  cartaoId: string,
  alvoId: string | null,
  antesDoAlvo: boolean,
): LugarNaColuna | null {
  const ids = visiveis.map((c) => c.id)
  const de = ids.indexOf(cartaoId)
  if (de < 0) return null
  if (alvoId === null) return de === ids.length - 1 ? null : { after_card_id: ids[ids.length - 1]! }
  const alvo = ids.indexOf(alvoId)
  if (alvo < 0 || alvoId === cartaoId) return null
  // Soltar logo acima de quem ja vem depois (ou logo abaixo de quem vem antes) nao muda nada.
  if (antesDoAlvo && alvo === de + 1) return null
  if (!antesDoAlvo && alvo === de - 1) return null
  return antesDoAlvo ? { before_card_id: alvoId } : { after_card_id: alvoId }
}

/**
 * Sem cartao sob o ponteiro (o vao entre dois, ou o vazio embaixo), o lugar sai da altura: antes
 * do primeiro cartao cujo meio esta abaixo do ponteiro; se nenhum, depois do ultimo. `meios` vem
 * na ordem da tela e sem o cartao arrastado.
 */
export function alvoPelaAltura(meios: readonly { id: string; meio: number }[], y: number): { alvoId: string | null; antes: boolean } {
  const abaixo = meios.find((m) => m.meio > y)
  if (abaixo) return { alvoId: abaixo.id, antes: true }
  const ultimo = meios[meios.length - 1]
  return ultimo ? { alvoId: ultimo.id, antes: false } : { alvoId: null, antes: true }
}

/** A ordem da coluna depois de reordenar: o que a tela mostra antes de o servidor responder. */
export function aplicarLugar<T extends Pick<Cartao, 'id' | 'column_id' | 'position' | 'key'>>(
  cartoes: readonly T[],
  cartaoId: string,
  lugar: LugarNaColuna,
): T[] {
  const cartao = cartoes.find((c) => c.id === cartaoId)
  if (!cartao) return [...cartoes]
  const daColuna = cartoes.filter((c) => c.column_id === cartao.column_id).sort(compararNaColuna)
  const resto = daColuna.filter((c) => c.id !== cartaoId)
  const vizinho = 'before_card_id' in lugar ? lugar.before_card_id : lugar.after_card_id
  const k = resto.findIndex((c) => c.id === vizinho)
  if (k < 0) return [...cartoes]
  const casa = 'before_card_id' in lugar ? k : k + 1
  const ordem = [...resto.slice(0, casa), cartao, ...resto.slice(casa)]
  const posicao = new Map(ordem.map((c, i) => [c.id, i]))
  return cartoes.map((c) => (posicao.has(c.id) ? { ...c, position: posicao.get(c.id)! } : c))
}

// ------------------------------------------------------------ marca da classe (NGK-129)

/** O icone de cada classe (a dica diz o nome); o Padrao nao tem marca (decisao de 29/11/2026). */
export const ICONE_DA_CLASSE: Partial<Record<ClasseServico, string>> = {
  expedite: '⚡',
  fixed_date: '📅',
  intangible: '◌',
}

/** A marca aparece sem raias (a raia ja diz a classe) e nunca no Padrao. */
export function temMarcaDaClasse(classe: ClasseServico, raias: boolean): boolean {
  return !raias && classe !== 'standard'
}

/** Trechos contiguos de colunas do mesmo grupo (ou sem grupo), para as faixas de cima. */
export function faixasDeGrupo(colunas: readonly Coluna[]): { grupoId: string | null; inicio: number; tamanho: number }[] {
  const faixas: { grupoId: string | null; inicio: number; tamanho: number }[] = []
  colunas.forEach((coluna, indice) => {
    const ultima = faixas[faixas.length - 1]
    if (ultima && ultima.grupoId === coluna.group_id) ultima.tamanho += 1
    else faixas.push({ grupoId: coluna.group_id, inicio: indice, tamanho: 1 })
  })
  return faixas
}

// ------------------------------------------------------------------------- filtros

export interface Filtros {
  projeto: string
  responsavel: string
  etiqueta: string
  tipo: TipoDemanda | ''
  bloqueado: boolean
  texto: string
  classes: ClasseServico[]
  /** PPLAT-310: so os cartoes do caso do SR Adv (`?caso=<id>`, o "Tarefas deste caso"). */
  caso: string
}

export const FILTROS_VAZIOS: Filtros = {
  projeto: '',
  responsavel: '',
  etiqueta: '',
  tipo: '',
  bloqueado: false,
  texto: '',
  classes: [],
  caso: '',
}

/** Os filtros moram na URL (link compartilhavel, voltar do navegador). */
export function lerFiltros(busca: URLSearchParams): Filtros {
  const classes = (busca.get('classe') ?? '').split(',').filter(Boolean) as ClasseServico[]
  return {
    projeto: busca.get('projeto') ?? '',
    responsavel: busca.get('responsavel') ?? '',
    etiqueta: busca.get('etiqueta') ?? '',
    tipo: (busca.get('tipo') as TipoDemanda | null) ?? '',
    bloqueado: busca.get('bloqueado') === '1',
    texto: busca.get('q') ?? '',
    classes,
    caso: busca.get('caso') ?? '',
  }
}

export function gravarFiltros(busca: URLSearchParams, filtros: Filtros): URLSearchParams {
  const nova = new URLSearchParams(busca)
  const valores: Record<string, string> = {
    projeto: filtros.projeto,
    responsavel: filtros.responsavel,
    etiqueta: filtros.etiqueta,
    tipo: filtros.tipo,
    bloqueado: filtros.bloqueado ? '1' : '',
    q: filtros.texto,
    classe: filtros.classes.join(','),
    caso: filtros.caso,
  }
  for (const [chave, valor] of Object.entries(valores)) {
    if (valor) nova.set(chave, valor)
    else nova.delete(chave)
  }
  return nova
}

export function contarFiltros(filtros: Filtros): number {
  return [
    filtros.projeto,
    filtros.responsavel,
    filtros.etiqueta,
    filtros.tipo,
    filtros.bloqueado,
    filtros.texto,
    filtros.classes.length > 0,
    filtros.caso,
  ].filter(Boolean).length
}

/** Parametros que o servidor filtra (`GET /boards/{id}/view`); a classe filtra na tela. */
export function parametrosDaVisao(filtros: Filtros): Record<string, string | boolean | undefined> {
  return {
    project_id: filtros.projeto || undefined,
    assignee_id: filtros.responsavel || undefined,
    tag: filtros.etiqueta || undefined,
    demand_type: filtros.tipo || undefined,
    is_blocked: filtros.bloqueado || undefined,
    q: filtros.texto || undefined,
    case_id: filtros.caso || undefined,
  }
}

export function filtrarNaTela(cartoes: readonly Cartao[], filtros: Filtros): Cartao[] {
  if (filtros.classes.length === 0) return [...cartoes]
  return cartoes.filter((c) => filtros.classes.includes(c.service_class))
}

// ------------------------------------------------------------------- sinais do cartao

export type SituacaoDoTempo = 'ok' | 'atencao' | 'risco' | 'neutro'

export interface TempoDoCartao {
  /** Dias no fluxo, arredondados (o selo "12 d"). */
  dias: number
  situacao: SituacaoDoTempo
  /** Quanto do SLE ja foi (0,48 = 48%); sem SLE no quadro, `null`. */
  fracao: number | null
  /** A fracao em pontos percentuais, arredondada (a dica "48%"). */
  pct: number | null
}

/** A partir daqui o selo e a barra ficam ambar (decisao de 24/11/2026). */
export const LIMITE_ATENCAO_SLE = 0.7

/**
 * O tempo do cartao contra o SLE do quadro (decisao de 24/11/2026): verde ate 70% do SLE, ambar
 * de 70% ate o SLE, vermelho alem dele. Sem SLE, so o selo neutro; sem idade, nada.
 */
export function tempoDoCartao(idadeDias: number | null, sleDias: number | null): TempoDoCartao | null {
  if (idadeDias == null) return null
  const dias = Math.max(0, Math.round(idadeDias))
  if (!sleDias || sleDias <= 0) return { dias, situacao: 'neutro', fracao: null, pct: null }
  const fracao = Math.max(0, idadeDias) / sleDias
  const situacao: SituacaoDoTempo = fracao > 1 ? 'risco' : fracao >= LIMITE_ATENCAO_SLE ? 'atencao' : 'ok'
  return { dias, situacao, fracao, pct: Math.round(fracao * 100) }
}

/** Prazo do cartao: vencido, vence em ate 3 dias, ou em dia. */
export function situacaoDoPrazo(prazo: string | null, hoje: string): 'vencido' | 'proximo' | 'em_dia' | null {
  if (!prazo) return null
  const dia = prazo.slice(0, 10)
  if (dia < hoje) return 'vencido'
  const limite = new Date(`${hoje}T00:00:00Z`)
  limite.setUTCDate(limite.getUTCDate() + 3)
  return dia <= limite.toISOString().slice(0, 10) ? 'proximo' : 'em_dia'
}

/**
 * O prazo que o cartao mostra no quadro, em qualquer classe de servico (PPLAT-562). O entregue
 * mostra so a data, sem aviso: o vermelho e de quem ainda pede acao (decisao do Paulo, 23/12/2026).
 */
export function prazoNoCartao(
  cartao: Pick<Cartao, 'due_date' | 'delivered_at'>,
  hoje: string,
): ReturnType<typeof situacaoDoPrazo> | 'entregue' {
  const situacao = situacaoDoPrazo(cartao.due_date, hoje)
  return situacao && cartao.delivered_at ? 'entregue' : situacao
}

/** O vinculo do cartao com uma providencia da Pampufa (`custom_fields.pampufa`, NG8). */
export function providenciaDo(
  cartao: Pick<Cartao, 'custom_fields' | 'tags'>,
): { url: string | null; servico: string | null; tipo: string | null; resolvidaNaOrigem: boolean } | null {
  const vinculo = cartao.custom_fields?.pampufa as Record<string, unknown> | undefined
  if (!vinculo || typeof vinculo !== 'object') return null
  const texto = (valor: unknown) => (typeof valor === 'string' && valor ? valor : null)
  return {
    url: texto(vinculo.url),
    servico: texto(vinculo.servico),
    tipo: texto(vinculo.tipo),
    resolvidaNaOrigem: cartao.tags.includes('resolvido-na-origem'),
  }
}
