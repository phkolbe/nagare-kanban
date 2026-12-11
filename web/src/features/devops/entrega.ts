/**
 * F1 DevOps (NGK-133): a parte pura das telas de entrega (selos, aba Entrega e Administracao ›
 * DevOps), sem React, para as verificacoes de `checks/telas.check.ts`.
 */

import type {
  Ambiente,
  AmbienteDoCartao,
  EntregaDoCartao,
  EntregaNoQuadro,
  EventoDeEntrega,
  GatilhoDeRegra,
  Idioma,
  Proposta,
  TipoDeVinculo,
  VinculoDeEntrega,
} from '../../api/tipos'
import type { Chave } from '../../i18n/mensagens'
import type { Traducao } from '../../i18n/texto'

type Tradutor = Pick<Traducao, 't' | 'idioma'>

/** "03/12" em portugues, "12/03" em ingles; no fuso da tela (as verificacoes passam o fuso). */
export function diaEMes(iso: string | null | undefined, idioma: Idioma, fuso?: string): string {
  if (!iso) return '—'
  const quando = new Date(iso)
  if (Number.isNaN(quando.getTime())) return '—'
  return new Intl.DateTimeFormat(idioma, { day: '2-digit', month: '2-digit', timeZone: fuso }).format(quando)
}

/** A versao como as ferramentas mostram: "1.4.2" vira "v1.4.2"; "v1.4.2" e "abc123" ficam. */
export function comV(versao: string | null | undefined): string | null {
  if (!versao) return null
  return /^\d/.test(versao) ? `v${versao}` : versao
}

/**
 * O ambiente atual do cartao no quadro: o ultimo na ordem dos ambientes. A API manda so os
 * implantados com sucesso, ja em ordem; sem data, nao conta.
 */
export function ambienteAtual(entrega: EntregaNoQuadro | null | undefined): EntregaNoQuadro['environments'][number] | null {
  const implantados = (entrega?.environments ?? []).filter((a) => a.since)
  return implantados[implantados.length - 1] ?? null
}

/** Na aba Entrega vem todo ambiente: o atual e o ultimo com deploy que nao falhou. */
export function ambienteAtualDaAba(ambientes: AmbienteDoCartao[]): AmbienteDoCartao | null {
  const implantados = ambientes.filter((a) => a.since && a.result !== 'failure')
  return implantados[implantados.length - 1] ?? null
}

/** O selo pequeno do quadro: "hml desde 03/12". */
export function seloDoAmbiente(ambiente: { key: string; since: string | null }, tr: Tradutor, fuso?: string): string {
  return ambiente.since ? tr.t('entrega.selo_ambiente', { ambiente: ambiente.key, quando: diaEMes(ambiente.since, tr.idioma, fuso) }) : ambiente.key
}

/** O selo da aba: "Homologação desde 03/12 · v1.4.2", "Produção —" quando nao implantado. */
export function textoDoAmbiente(ambiente: AmbienteDoCartao, tr: Tradutor, fuso?: string): string {
  if (!ambiente.since) return `${ambiente.name} —`
  const chave: Chave = ambiente.result === 'failure' ? 'entrega.ambiente_falhou' : 'entrega.ambiente_desde'
  const texto = tr.t(chave, { ambiente: ambiente.name, quando: diaEMes(ambiente.since, tr.idioma, fuso) })
  const versao = comV(ambiente.version)
  return versao ? `${texto} · ${versao}` : texto
}

export interface SeloDaProposta {
  /** O texto do selo, com `{coluna}`. */
  texto: Chave
  /** O botao de um clique; `null` quando nao ha o que fazer (esperando vaga). */
  botao: Chave | null
  tom: 'puxar' | 'devolver' | 'vaga'
}

/**
 * O selo da proposta aberta (§4.5): "pronto para puxar → Coluna" com o botao de mover; a
 * devolucao proposta pede categoria e motivo; "esperando vaga" so mostra (o servidor move
 * quando abrir vaga).
 */
export function seloDaProposta(proposta: Proposta | null | undefined): SeloDaProposta | null {
  if (!proposta || proposta.state !== 'open') return null
  if (proposta.kind === 'wait_slot') return { texto: 'entrega.selo_vaga', botao: null, tom: 'vaga' }
  if (proposta.kind === 'rework') return { texto: 'entrega.selo_devolver', botao: 'entrega.devolver', tom: 'devolver' }
  return { texto: 'entrega.selo_puxar', botao: 'entrega.mover', tom: 'puxar' }
}

/** So as abertas, as mais antigas primeiro (a ordem em que chegaram). */
export function propostasAbertas(propostas: Proposta[]): Proposta[] {
  return propostas.filter((p) => p.state === 'open').sort((a, b) => a.created_at.localeCompare(b.created_at))
}

/** A ordem dos vinculos na aba: o codigo primeiro, depois esteira, deploy e o resto. */
export const ORDEM_DOS_VINCULOS: TipoDeVinculo[] = [
  'pr',
  'branch',
  'commit',
  'pipeline',
  'deployment',
  'incident',
  'vulnerability',
  'feature_flag',
  'dependency',
]

function posicaoDoTipo(tipo: string): number {
  const posicao = ORDEM_DOS_VINCULOS.indexOf(tipo as TipoDeVinculo)
  return posicao < 0 ? ORDEM_DOS_VINCULOS.length : posicao
}

/** Pelo tipo (na ordem acima) e, no mesmo tipo, o mais recente primeiro. */
export function ordenarVinculos(vinculos: VinculoDeEntrega[]): VinculoDeEntrega[] {
  return [...vinculos].sort((a, b) => posicaoDoTipo(a.kind) - posicaoDoTipo(b.kind) || b.last_event_at.localeCompare(a.last_event_at))
}

/** Os tipos presentes, na ordem da aba, com quantos de cada (os botoes do filtro). */
export function tiposPresentes(vinculos: VinculoDeEntrega[]): { tipo: TipoDeVinculo; quantos: number }[] {
  const contagem = new Map<TipoDeVinculo, number>()
  for (const v of vinculos) contagem.set(v.kind, (contagem.get(v.kind) ?? 0) + 1)
  return [...contagem.entries()].sort((a, b) => posicaoDoTipo(a[0]) - posicaoDoTipo(b[0])).map(([tipo, quantos]) => ({ tipo, quantos }))
}

/** O filtro da aba: vazio mostra todos. */
export function filtrarVinculos(vinculos: VinculoDeEntrega[], tipo: TipoDeVinculo | ''): VinculoDeEntrega[] {
  return ordenarVinculos(tipo ? vinculos.filter((v) => v.kind === tipo) : vinculos)
}

/** A linha do tempo: o mais recente em cima, como no Historico. */
export function linhaDoTempo(eventos: EventoDeEntrega[]): EventoDeEntrega[] {
  return [...eventos].sort((a, b) => b.time.localeCompare(a.time))
}

/** Sem dado nenhum: nenhum deploy, vinculo, evento ou proposta (a aba explica como ligar). */
export function entregaVazia(entrega: EntregaDoCartao): boolean {
  return (
    !entrega.environments.some((a) => a.since) &&
    entrega.links.length === 0 &&
    entrega.timeline.length === 0 &&
    propostasAbertas(entrega.proposals).length === 0 &&
    // F4 (NGK-136): o incidente, as mudancas recentes e o achado tambem sao dado de entrega.
    !entrega.incident &&
    (entrega.recent_change_of ?? []).length === 0 &&
    !entrega.finding
  )
}

/** O nome do tipo de vinculo na lingua da tela; tipo novo da API fica como veio. */
export function chaveDoTipo(tipo: string): Chave | null {
  return ORDEM_DOS_VINCULOS.includes(tipo as TipoDeVinculo) ? (`entrega.tipo.${tipo}` as Chave) : null
}

/** Os estados que a tela traduz; outro estado aparece como veio da API. */
export const ESTADOS_TRADUZIDOS = [
  'open',
  'merged',
  'closed',
  'success',
  'failure',
  'running',
  'released',
  'partial',
  'rolledback',
  // F4 (NGK-136): incidente e achado de seguranca
  'resolved',
  'fixed',
  'confirmed',
  'dismissed',
] as const

export function chaveDoEstado(estado: string): Chave | null {
  return (ESTADOS_TRADUZIDOS as readonly string[]).includes(estado) ? (`entrega.estado.${estado}` as Chave) : null
}

export type CorDoEstado ='cinza' | 'azul' | 'verde' | 'amarelo' | 'vermelho'

/** A cor do estado de um vinculo (PR aberto, merge, esteira verde ou vermelha...). */
export function corDoEstado(estado: string | null | undefined): CorDoEstado {
  switch (estado) {
    case 'merged':
    case 'success':
    case 'resolved':
    case 'fixed':
    case 'released':
      return 'verde'
    case 'failure':
    case 'error':
    case 'detected':
    case 'found':
    case 'rolledback':
      return 'vermelho'
    case 'open':
    case 'running':
    case 'started':
      return 'azul'
    case 'queued':
    case 'pending':
    case 'partial':
      return 'amarelo'
    case 'confirmed':
      return 'vermelho'
    default:
      return 'cinza'
  }
}

// ----------------------------------------------------------------- Administracao › DevOps

/**
 * O mapa de ambientes da integracao, uma linha por ambiente: "nome na ferramenta = chave no
 * Nagare" (tambem aceita ":" e "->"). Linhas vazias ficam de fora; as que nao leem voltam em `erros`
 * (numeradas de 1).
 */
export function lerMapaDeAmbientes(texto: string): { mapa: Record<string, string>; erros: number[] } {
  const mapa: Record<string, string> = {}
  const erros: number[] = []
  texto.split(/\r?\n/).forEach((linha, i) => {
    const limpa = linha.trim()
    if (!limpa) return
    const partes = /^(.+?)\s*(?:->|=|:)\s*(.+)$/.exec(limpa)
    const de = partes?.[1]?.trim()
    const para = partes?.[2]?.trim()
    if (!de || !para) erros.push(i + 1)
    else mapa[de] = para
  })
  return { mapa, erros }
}

export function textoDoMapa(mapa: Record<string, string> | null | undefined): string {
  return Object.entries(mapa ?? {})
    .map(([de, para]) => `${de} = ${para}`)
    .join('\n')
}

/** O endereco do hook para colar na ferramenta: a API devolve o caminho; a tela poe o servidor. */
export function urlDoHook(caminho: string, origem: string): string {
  if (/^https?:\/\//.test(caminho)) return caminho
  return `${origem.replace(/\/+$/, '')}/${caminho.replace(/^\/+/, '')}`
}

/**
 * Sobe ou desce um ambiente na ordem: as posicoes novas (de 0 em diante na ordem atual, com os
 * dois trocados) e so as que mudaram, para gravar uma a uma.
 */
export function trocarPosicao(ambientes: Ambiente[], id: string, passo: -1 | 1): { id: string; position: number }[] {
  const ordem = [...ambientes].sort((a, b) => a.position - b.position)
  const i = ordem.findIndex((a) => a.id === id)
  const j = i + passo
  if (i < 0 || j < 0 || j >= ordem.length) return []
  ;[ordem[i], ordem[j]] = [ordem[j]!, ordem[i]!]
  return ordem.flatMap((a, posicao) => (a.position === posicao ? [] : [{ id: a.id, position: posicao }]))
}

/** Os filtros que fazem sentido em cada gatilho: ambiente no deploy; branch no codigo e na esteira. */
export function camposDoGatilho(gatilho: GatilhoDeRegra): { ambiente: boolean; branch: boolean } {
  // F3 (NGK-135): a liberacao da flag tambem e por ambiente.
  const deploy = gatilho === 'deployment_succeeded' || gatilho === 'deployment_failed' || gatilho === 'feature_released'
  return { ambiente: deploy, branch: !deploy }
}
