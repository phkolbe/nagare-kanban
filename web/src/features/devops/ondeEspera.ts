/**
 * F2 DevOps, "onde o dev espera" (NGK-134): a parte pura das telas (secoes Esteira, Esperas e
 * Depende de da aba Entrega, a tela Sem cartao e os limites de espera da Administracao ›
 * DevOps), sem React, para as verificacoes de `checks/telas.check.ts`.
 */

import type {
  CaixaSemCartao,
  Dependencia,
  Espera,
  ItemSemCartao,
  LimitesDeEspera,
  NovaDependencia,
  TipoDeDependencia,
} from '../../api/tipos'
import type { Chave } from '../../i18n/mensagens'
import type { Traducao } from '../../i18n/texto'

type Tradutor = Pick<Traducao, 't'>

/** Uma duracao curta: "< 1 min", "12 min", "3 h 5 min", "2 d 4 h". */
export function duracaoCurta(segundos: number | null | undefined, tr: Tradutor): string {
  if (segundos == null || !Number.isFinite(segundos) || segundos < 0) return '—'
  const minutos = Math.floor(segundos / 60)
  if (minutos < 1) return tr.t('duracao.menos_de_1_min')
  if (minutos < 60) return tr.t('duracao.min', { n: minutos })
  const horas = Math.floor(minutos / 60)
  if (horas < 24) {
    const m = minutos % 60
    return m ? tr.t('duracao.h_min', { h: horas, m }) : tr.t('duracao.h', { h: horas })
  }
  const dias = Math.floor(horas / 24)
  const h = horas % 24
  return h ? tr.t('duracao.d_h', { d: dias, h }) : tr.t('duracao.d', { d: dias })
}

/** O limite da espera: "4 h", "desligado" (`null`, nunca bloqueia) ou "na hora" (dependencia). */
export function textoDoLimite(limiteHoras: number | null, tr: Tradutor): string {
  if (limiteHoras == null) return tr.t('espera.limite_desligado')
  if (limiteHoras <= 0) return tr.t('espera.limite_na_hora')
  return tr.t('espera.limite_horas', { n: limiteHoras })
}

/** A linha "esperando ha 3 h · limite: 4 h" (a resolvida diz quanto durou). */
export function textoDaEspera(espera: Pick<Espera, 'state' | 'seconds' | 'limit_hours'>, tr: Tradutor): string {
  const tempo = duracaoCurta(espera.seconds, tr)
  const quanto = espera.state === 'open' ? tr.t('espera.ha', { tempo }) : tr.t('espera.durou', { tempo })
  return `${quanto} · ${tr.t('espera.limite', { limite: textoDoLimite(espera.limit_hours, tr) })}`
}

/** O que mostrar da espera: o titulo, senao o assunto (o PR, a esteira...), senao o tipo. */
export function nomeDaEspera(espera: { kind: string; title?: string | null; subject?: string | null }, tr: Tradutor): string {
  return espera.title || espera.subject || tr.t(chaveDoTipoDeEspera(espera.kind))
}

export function chaveDoTipoDeEspera(tipo: string): Chave {
  return (['pipeline', 'review', 'approval', 'dependency'].includes(tipo) ? `espera.tipo.${tipo}` : 'espera.tipo.dependency') as Chave
}

/** A cor da espera: bloqueando em vermelho, aberta em amarelo, resolvida em verde. */
export function corDaEspera(espera: Pick<Espera, 'state' | 'blocking'>): 'vermelho' | 'amarelo' | 'verde' | 'cinza' {
  if (espera.blocking) return 'vermelho'
  if (espera.state === 'open') return 'amarelo'
  if (espera.state === 'resolved') return 'verde'
  return 'cinza'
}

/** O commit curto (7 caracteres), como as ferramentas mostram. */
export function commitCurto(commit: string | null | undefined): string | null {
  if (!commit) return null
  return /^[0-9a-f]{8,}$/i.test(commit) ? commit.slice(0, 7) : commit
}

// ----------------------------------------------------------------- Depende de

export interface FormDeDependencia {
  tipo: TipoDeDependencia
  chave: string
  repositorio: string
  numero: string
  ambiente: string
  servico: string
  versao: string
  url: string
  rotulo: string
}

export const FORM_DE_DEPENDENCIA_VAZIO: FormDeDependencia = {
  tipo: 'card',
  chave: '',
  repositorio: '',
  numero: '',
  ambiente: '',
  servico: '',
  versao: '',
  url: '',
  rotulo: '',
}

/** Os campos de cada tipo (a ordem do formulario) e quais sao obrigatorios. */
export const CAMPOS_DA_DEPENDENCIA: Record<TipoDeDependencia, { campo: keyof FormDeDependencia; obrigatorio: boolean }[]> = {
  card: [{ campo: 'chave', obrigatorio: true }],
  pr: [
    { campo: 'repositorio', obrigatorio: true },
    { campo: 'numero', obrigatorio: true },
    { campo: 'url', obrigatorio: false },
  ],
  deployment: [
    { campo: 'ambiente', obrigatorio: true },
    { campo: 'servico', obrigatorio: false },
    { campo: 'versao', obrigatorio: false },
    { campo: 'url', obrigatorio: false },
  ],
}

export type ErroDaDependencia = 'falta' | 'numero' | 'url'

/**
 * O corpo do `POST /cards/{id}/dependencies` pelo formulario, so com os campos do tipo; ou os
 * erros por campo (obrigatorio vazio, numero que nao e so digitos, link sem http/https).
 */
export function corpoDaDependencia(
  form: FormDeDependencia,
): { corpo: NovaDependencia; erros: null } | { corpo: null; erros: Partial<Record<keyof FormDeDependencia, ErroDaDependencia>> } {
  const erros: Partial<Record<keyof FormDeDependencia, ErroDaDependencia>> = {}
  const valor = (campo: keyof FormDeDependencia) => form[campo].trim()
  for (const { campo, obrigatorio } of CAMPOS_DA_DEPENDENCIA[form.tipo]) {
    if (obrigatorio && !valor(campo)) erros[campo] = 'falta'
  }
  if (form.tipo === 'pr' && valor('numero') && !/^\d{1,10}$/.test(valor('numero').replace(/^#/, ''))) erros.numero = 'numero'
  if (form.tipo !== 'card' && valor('url') && !/^https?:\/\/\S+$/.test(valor('url'))) erros.url = 'url'
  if (Object.keys(erros).length > 0) return { corpo: null, erros }
  const corpo: NovaDependencia = { kind: form.tipo }
  if (form.tipo === 'card') corpo.card_key = valor('chave').toUpperCase()
  if (form.tipo === 'pr') {
    corpo.repository = valor('repositorio')
    corpo.number = valor('numero').replace(/^#/, '')
  }
  if (form.tipo === 'deployment') {
    corpo.environment = valor('ambiente')
    if (valor('servico')) corpo.service = valor('servico')
    if (valor('versao')) corpo.version = valor('versao')
  }
  if (form.tipo !== 'card' && valor('url')) corpo.url = valor('url')
  if (valor('rotulo')) corpo.label = valor('rotulo')
  return { corpo, erros: null }
}

/** As abertas primeiro; no mesmo estado, as mais antigas primeiro (a ordem da API). */
export function ordenarDependencias(dependencias: Dependencia[]): Dependencia[] {
  return [...dependencias].sort((a, b) => (a.state === b.state ? a.created_at.localeCompare(b.created_at) : a.state === 'open' ? -1 : 1))
}

// ----------------------------------------------------------------- Sem cartao

/** O contador da barra do quadro so aparece com algo pendente. */
export function mostrarContador(pendentes: number | null | undefined): boolean {
  return typeof pendentes === 'number' && pendentes > 0
}

/** O nome do item: o titulo, senao o identificador da ferramenta. */
export function nomeDoItem(item: Pick<ItemSemCartao, 'title' | 'external_id'>): string {
  return item.title?.trim() || item.external_id
}

/** O que a pessoa pode fazer com o item: criar, ligar e ignorar o pendente; restaurar o ignorado. */
export function acoesDoItem(item: Pick<ItemSemCartao, 'card_id' | 'resolution'>): ('criar' | 'ligar' | 'ignorar' | 'restaurar')[] {
  if (item.card_id) return []
  if (item.resolution === 'ignored') return ['restaurar']
  return ['criar', 'ligar', 'ignorar']
}

/** "73%" do trabalho com cartao; sem item nenhum, traco. */
export function textoDaCobertura(cobertura: CaixaSemCartao['coverage'], numero: (v: number, casas?: number) => string): string {
  return cobertura.pct == null ? '—' : `${numero(cobertura.pct, cobertura.pct % 1 ? 1 : 0)}%`
}

/** A chave do cartao como a API procura (maiusculas, sem espacos). */
export function chaveDigitada(texto: string): string {
  return texto.trim().toUpperCase()
}

// ----------------------------------------------------------------- limites de espera

export type TipoDeLimite = 'pipeline' | 'review' | 'approval'
export const TIPOS_DE_LIMITE: TipoDeLimite[] = ['pipeline', 'review', 'approval']

/** Um campo do formulario: as horas digitadas e o "desligado". */
export interface CampoDeLimite {
  horas: string
  desligado: boolean
}

export function camposDosLimites(limites: LimitesDeEspera): Record<TipoDeLimite, CampoDeLimite> {
  const campo = (tipo: TipoDeLimite): CampoDeLimite => {
    const horas = limites[`${tipo}_hours`]
    return horas == null ? { horas: String(limites.defaults[`${tipo}_hours`]), desligado: true } : { horas: String(horas), desligado: false }
  }
  return { pipeline: campo('pipeline'), review: campo('review'), approval: campo('approval') }
}

/**
 * O corpo do `PUT /boards/{id}/wait-limits`: horas inteiras de 1 a 720, ou `null` quando
 * desligado; ou os tipos com horas invalidas.
 */
export function corpoDosLimites(
  campos: Record<TipoDeLimite, CampoDeLimite>,
): { corpo: { pipeline_hours: number | null; review_hours: number | null; approval_hours: number | null }; erros: null } | { corpo: null; erros: TipoDeLimite[] } {
  const erros: TipoDeLimite[] = []
  const horas = (tipo: TipoDeLimite): number | null => {
    const campo = campos[tipo]
    if (campo.desligado) return null
    const texto = campo.horas.trim()
    const n = Number(texto)
    if (!/^\d+$/.test(texto) || n < 1 || n > 720) {
      erros.push(tipo)
      return null
    }
    return n
  }
  const corpo = { pipeline_hours: horas('pipeline'), review_hours: horas('review'), approval_hours: horas('approval') }
  return erros.length > 0 ? { corpo: null, erros } : { corpo, erros: null }
}
