/** A status page do Nagare sozinho (NGK-146): o formato da API e as decisoes da tela (puro). */

import type { Chave } from '../../i18n/mensagens'

export type Estado = 'operational' | 'degraded' | 'outage' | 'off' | 'starting'
export type Geral = 'operational' | 'degraded' | 'outage'
export type Grupo = 'core' | 'loop' | 'external'
export type Tipo = 'incident' | 'maintenance'
export type Impacto = 'none' | 'minor' | 'major' | 'critical'
export type Situacao =
  | 'investigating'
  | 'identified'
  | 'monitoring'
  | 'resolved'
  | 'scheduled'
  | 'in_progress'
  | 'completed'

export interface Servico {
  key: string
  group: Grupo
  state: Estado
  latency_ms: number | null
  checked_at: string | null
  detail: Record<string, unknown>
}

export interface Atualizacao {
  id: string
  state: Situacao
  body: string
  created_at: string
}

export interface Incidente {
  id: string
  kind: Tipo
  title: string
  impact: Impacto
  state: Situacao
  components: string[]
  starts_at: string
  ends_at: string | null
  updates: Atualizacao[]
}

export interface Nota {
  version: string
  date: string | null
  items: string[]
  current: boolean
}

export interface Versao {
  servico: string
  versao: string
  commit: string | null
  data_build: string | null
  no_ar_desde: string | null
  ambiente: string
  code_version: string
}

export interface PaginaStatus {
  overall: Geral
  checked_at: string
  version: Versao
  services: Servico[]
  incidents: { active: Incidente[]; maintenance: Incidente[]; recent: Incidente[] }
  release_notes: Nota[]
}

/** A tela pede o status de novo a cada 30 s (decisao de 13/12/2026: atualizacao automatica). */
export const INTERVALO_STATUS_MS = 30_000

export const GRUPOS: Grupo[] = ['core', 'loop', 'external']
export const IMPACTOS: Impacto[] = ['none', 'minor', 'major', 'critical']
export const SITUACOES: Record<Tipo, Situacao[]> = {
  incident: ['investigating', 'identified', 'monitoring', 'resolved'],
  maintenance: ['scheduled', 'in_progress', 'completed'],
}

/** A cor da etiqueta do estado. */
export function corDoEstado(estado: Estado | Geral): 'verde' | 'amarelo' | 'vermelho' | 'cinza' | 'azul' {
  switch (estado) {
    case 'operational':
      return 'verde'
    case 'degraded':
      return 'amarelo'
    case 'outage':
      return 'vermelho'
    case 'starting':
      return 'azul'
    default:
      return 'cinza'
  }
}

/** A cor do impacto de um incidente. */
export function corDoImpacto(impacto: Impacto): 'cinza' | 'amarelo' | 'vermelho' {
  if (impacto === 'critical' || impacto === 'major') return 'vermelho'
  if (impacto === 'minor') return 'amarelo'
  return 'cinza'
}

/** `5` -> `5 s`, `600` -> `10 min`, `3600` -> `1 h`, `5400` -> `1 h 30 min`. */
export function intervaloEmTexto(segundos: number): string {
  if (segundos < 60) return `${Math.round(segundos)} s`
  const minutos = Math.round(segundos / 60)
  if (minutos < 60) return `${minutos} min`
  const horas = Math.floor(minutos / 60)
  const resto = minutos % 60
  return resto ? `${horas} h ${resto} min` : `${horas} h`
}

/** `12.34` -> `12 ms`, `0.4` -> `<1 ms`, `null` -> `—`. */
export function latenciaEmTexto(ms: number | null): string {
  if (ms === null || ms === undefined) return '—'
  if (ms < 1) return '<1 ms'
  return `${Math.round(ms)} ms`
}

/** O commit curto (7 letras), como o GitHub mostra. */
export function commitCurto(commit: string | null): string {
  return commit ? commit.slice(0, 7) : '—'
}

/** O texto do servico pela chave; uma chave nova (sem texto) aparece como veio. */
export function chaveDoServico(chave: string): Chave {
  return `status.servico.${chave}` as Chave
}

/** Os servicos de um grupo, na ordem da API. */
export function servicosDoGrupo(servicos: Servico[], grupo: Grupo): Servico[] {
  return servicos.filter((s) => s.group === grupo)
}

/** O estado que o incidente ganha ao ser criado, quando a pessoa nao escolhe. */
export function situacaoInicial(tipo: Tipo): Situacao {
  return tipo === 'incident' ? 'investigating' : 'scheduled'
}

/** Um `datetime-local` (hora da pessoa) em ISO UTC; vazio vira `null`. */
export function localParaIso(valor: string): string | null {
  if (!valor) return null
  const data = new Date(valor)
  return Number.isNaN(data.getTime()) ? null : data.toISOString()
}

/** Um ISO em `datetime-local` (hora da pessoa), para editar. */
export function isoParaLocal(iso: string | null): string {
  if (!iso) return ''
  const data = new Date(iso)
  if (Number.isNaN(data.getTime())) return ''
  const doisDigitos = (n: number) => String(n).padStart(2, '0')
  return `${data.getFullYear()}-${doisDigitos(data.getMonth() + 1)}-${doisDigitos(data.getDate())}T${doisDigitos(data.getHours())}:${doisDigitos(data.getMinutes())}`
}

/** Toda chave de texto montada pelo nome nesta tela (para conferir que existe nas duas linguas). */
export const CHAVES_MONTADAS: string[] = [
  ...(['operational', 'degraded', 'outage'] as const).map((g) => `status.geral.${g}`),
  ...(['operational', 'degraded', 'outage', 'off', 'starting'] as const).map((e) => `status.estado.${e}`),
  ...GRUPOS.map((g) => `status.grupo.${g}`),
  ...IMPACTOS.map((i) => `status.impacto.${i}`),
  ...[...SITUACOES.incident, ...SITUACOES.maintenance].map((s) => `status.situacao.${s}`),
  ...[
    'api',
    'database',
    'pampufa_webhooks',
    'devops_outbound',
    'devops_waits',
    'flow_degraded',
    'audit_seal',
    'sle_notices',
    'notice_purge',
    'report_schedules',
    'ai_rounds',
    'forecast_health',
    'pampufa_jwks',
    'pampufa_outbox',
    'devops_integrations',
    'devops_subscriptions',
  ].map((s) => `status.servico.${s}`),
]
