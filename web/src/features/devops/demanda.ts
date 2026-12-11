/**
 * F4 DevOps (NGK-136): a parte pura das telas da falha ligada a causa (DVO-14) e da seguranca
 * como demanda (DVO-15), sem React, para as verificacoes de `checks/telas.check.ts`.
 *
 * "Mudancas recentes" (decisao do Paulo, 10/12/2026): a lista mecanica dos cartoes do deploy
 * que estava ativo quando o incidente abriu. Nao ha analise; a pessoa confirma a causa ou
 * descarta.
 */

import {
  SEVERIDADES,
  type AjusteDevopsProjeto,
  type ClasseServico,
  type EstadoDaMudanca,
  type Incidente,
  type RegraDeSeveridade,
  type Severidade,
  type SlaDoAchado,
} from '../../api/tipos'
import type { Chave } from '../../i18n/mensagens'

export const chaveDaSeveridade = (s: Severidade): Chave => `f4.severidade.${s}` as Chave
export const chaveDoEstadoDaMudanca = (e: EstadoDaMudanca): Chave => `f4.mudanca.${e}` as Chave
export const chaveDoEstadoDoAchado = (e: 'open' | 'fixed' | 'dismissed'): Chave => `f4.achado.${e}` as Chave

/** A cor da severidade: critica e alta vermelhas, media amarela, o resto cinza. */
export function corDaSeveridade(s: Severidade): 'vermelho' | 'amarelo' | 'azul' | 'cinza' {
  if (s === 'critical' || s === 'high') return 'vermelho'
  if (s === 'medium') return 'amarelo'
  if (s === 'low') return 'azul'
  return 'cinza'
}

export function corDoEstadoDaMudanca(e: EstadoDaMudanca): 'vermelho' | 'cinza' | 'azul' {
  return e === 'confirmed' ? 'vermelho' : e === 'dismissed' ? 'cinza' : 'azul'
}

/**
 * Conta na taxa de falha de mudanca (o mesmo que o servidor): o incidente ligado a um deploy de
 * producao conta ao abrir e sai quando todas as mudancas recentes sao descartadas.
 */
export function contaComoFalha(producao: boolean, estados: EstadoDaMudanca[]): boolean {
  if (!producao) return false
  return estados.length === 0 || estados.some((e) => e !== 'dismissed')
}

/** A frase de como o incidente entra na taxa de falha de mudanca. */
export function chaveDaContagem(incidente: Pick<Incidente, 'deployment' | 'counts_as_failure' | 'changes'>): Chave {
  if (!incidente.deployment) return 'f4.sem_deploy'
  if (!incidente.deployment.is_production) return 'f4.nao_producao'
  return incidente.counts_as_failure ? 'f4.conta_como_falha' : 'f4.todas_descartadas'
}

/** As acoes de uma mudanca: confirmar e descartar a recente; desfazer a decidida. */
export function acoesDaMudanca(e: EstadoDaMudanca): ('confirmed' | 'dismissed' | 'recent')[] {
  return e === 'recent' ? ['confirmed', 'dismissed'] : ['recent']
}

export const chaveDaAcao = (a: 'confirmed' | 'dismissed' | 'recent'): Chave =>
  a === 'confirmed' ? 'f4.confirmar_causa' : a === 'dismissed' ? 'f4.descartar' : 'f4.desfazer'

/** Por que o incidente nao virou cartao (a API manda o motivo; outro aparece como veio). */
export const MOTIVOS_SEM_CARTAO = ['disabled', 'environment', 'severity', 'no_project', 'no_board', 'resolved_only'] as const
export function chaveDoMotivoSemCartao(motivo: string | null): Chave | null {
  return motivo && (MOTIVOS_SEM_CARTAO as readonly string[]).includes(motivo) ? (`f4.sem_cartao.${motivo}` as Chave) : null
}

/** O SLA de correcao: o tom da barra (como o SLE: ate 70% ok, ate 100% atencao, acima estourou). */
export function tomDoSla(sla: Pick<SlaDoAchado, 'percent' | 'breached'>): 'ok' | 'atencao' | 'estourou' | 'sem' {
  if (sla.percent == null) return 'sem'
  if (sla.breached || sla.percent > 100) return 'estourou'
  return sla.percent >= 70 ? 'atencao' : 'ok'
}

/** A largura da barra do SLA, de 0 a 100. */
export function larguraDoSla(percent: number | null): number {
  if (percent == null || !Number.isFinite(percent)) return 0
  return Math.max(0, Math.min(100, percent))
}

// ----------------------------------------------------------------- Administracao › DevOps › Projetos

export interface CampoDaRegra {
  classe: ClasseServico
  dias: string
  cartao: boolean
}

export type CamposDoMapa = Record<Severidade, CampoDaRegra>

export function camposDoMapa(mapa: Record<Severidade, RegraDeSeveridade>): CamposDoMapa {
  return Object.fromEntries(
    SEVERIDADES.map((s) => [s, { classe: mapa[s].service_class, dias: mapa[s].days == null ? '' : String(mapa[s].days), cartao: mapa[s].card }]),
  ) as CamposDoMapa
}

/** O mapa para gravar, ou as severidades com prazo invalido (inteiro de 1 a 3650, ou vazio). */
export function corpoDoMapa(campos: CamposDoMapa): { mapa?: Record<Severidade, RegraDeSeveridade>; erros?: Severidade[] } {
  const erros: Severidade[] = []
  const mapa = {} as Record<Severidade, RegraDeSeveridade>
  for (const s of SEVERIDADES) {
    const campo = campos[s]
    const texto = campo.dias.trim()
    const dias = texto === '' ? null : Number(texto)
    if (dias !== null && (!Number.isInteger(dias) || dias < 1 || dias > 3650)) erros.push(s)
    mapa[s] = { service_class: campo.classe, days: dias, card: campo.cartao }
  }
  return erros.length ? { erros } : { mapa }
}

/** Os repositorios, um por linha (ou separados por virgula), sem repetir. */
export function lerRepositorios(texto: string): string[] {
  return [...new Set(texto.split(/[\n,]/).map((r) => r.trim()).filter(Boolean))]
}

/** O corpo do PUT da configuracao do projeto (so o que a tela edita). */
export function corpoDoAjuste(
  a: Pick<
    AjusteDevopsProjeto,
    | 'is_default'
    | 'failure_enabled'
    | 'failure_board_id'
    | 'failure_column_id'
    | 'failure_environments'
    | 'failure_without_environment'
    | 'failure_min_severity'
    | 'security_enabled'
    | 'security_board_id'
    | 'security_column_id'
    | 'repositories'
    | 'security_map'
  >,
): Record<string, unknown> {
  return {
    is_default: a.is_default,
    failure_enabled: a.failure_enabled,
    failure_board_id: a.failure_board_id || null,
    failure_column_id: a.failure_board_id ? a.failure_column_id || null : null,
    failure_environments: a.failure_environments && a.failure_environments.length ? a.failure_environments : null,
    failure_without_environment: a.failure_without_environment,
    failure_min_severity: a.failure_min_severity || null,
    security_enabled: a.security_enabled,
    security_board_id: a.security_board_id || null,
    security_column_id: a.security_board_id ? a.security_column_id || null : null,
    repositories: a.repositories,
    security_map: a.security_map,
  }
}
