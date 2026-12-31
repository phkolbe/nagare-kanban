/**
 * Cliente da API do Nagare, nos dois modos (ver `app/contexto.tsx`).
 *
 * - Na plataforma (NG1): a API fica atras do gateway em `/nagare/kanban/api/v1`, com o MESMO token da
 *   Pampufa (login unico, NG5) e o produto em `X-Produto`. Token, renovacao e problem+json vem
 *   do `@pampufa/ui` (o Nagare responde `codigo` e `title`).
 * - Sozinho: a API no proprio servidor, com o token do login local (`sessaoLocal.ts`).
 */

import { requisitar, type Opcoes } from '@pampufa/ui'

import { MODO } from '../app/contexto'
import { requisitarLocal } from './sessaoLocal'

/** Onde o gateway publica a API do Nagare (prefixo retirado, ver `infra/Caddyfile`). */
export const API_NAGARE = '/nagare/kanban/api/v1'

export function nagare<T>(produto: string, caminho: string, opcoes: Opcoes = {}): Promise<T> {
  const comProduto = { ...opcoes, cabecalhos: { 'X-Produto': produto, ...opcoes.cabecalhos } }
  if (MODO === 'sozinho') return requisitarLocal<T>(caminho, comProduto)
  return requisitar<T>(`${API_NAGARE}${caminho}`, comProduto)
}

/** Monta `?a=1&b=2` sem os valores vazios. */
export function consulta(parametros: Record<string, string | number | boolean | null | undefined>): string {
  const pares = Object.entries(parametros).filter(
    (par): par is [string, string | number | boolean] => par[1] !== undefined && par[1] !== null && par[1] !== '',
  )
  if (pares.length === 0) return ''
  return `?${new URLSearchParams(pares.map(([k, v]) => [k, String(v)])).toString()}`
}

/** Chaves do cache por produto (o mesmo cartao nunca aparece em dois produtos). */
export const chaves = {
  eu: (produto: string) => ['nagare', produto, 'eu'] as const,
  quadros: (produto: string) => ['nagare', produto, 'quadros'] as const,
  quadro: (produto: string, id: string) => ['nagare', produto, 'quadro', id] as const,
  visao: (produto: string, id: string, filtros: string) => ['nagare', produto, 'visao', id, filtros] as const,
  visoes: (produto: string, id: string) => ['nagare', produto, 'visao', id] as const,
  cartao: (produto: string, id: string) => ['nagare', produto, 'cartao', id] as const,
  /** Todos os cartoes abertos (detalhe, historico, horas): recarregados quando o quadro muda. */
  cartoes: (produto: string) => ['nagare', produto, 'cartao'] as const,
  /** A versao do quadro, conferida a cada ~10 s (atualizacao automatica, 23/11/2026). */
  versao: (produto: string, id: string) => ['nagare', produto, 'versao', id] as const,
  metricas: (produto: string, id: string) => ['nagare', produto, 'metricas', id] as const,
  historico: (produto: string, id: string) => ['nagare', produto, 'cartao', id, 'historico'] as const,
  projetos: (produto: string) => ['nagare', produto, 'projetos'] as const,
  projeto: (produto: string, id: string) => ['nagare', produto, 'projeto', id] as const,
  pessoas: (produto: string) => ['nagare', produto, 'pessoas'] as const,
  vinculo: (produto: string) => ['nagare', produto, 'vinculo'] as const,
  modelos: (produto: string) => ['nagare', produto, 'modelos'] as const,
  consolidado: () => ['nagare', 'pampufa', 'consolidado'] as const,
  regras: (produto: string) => ['pampufa', produto, 'nagare', 'regras'] as const,
  tipos: (produto: string) => ['nagare', produto, 'tipos'] as const,
  casos: (produto: string, termo: string) => ['sr-adv', produto, 'casos', termo] as const,
  /** F1 DevOps (NGK-133): a aba Entrega fica sob o cartao (refeita quando o cartao muda). */
  entrega: (produto: string, cartaoId: string) => ['nagare', produto, 'cartao', cartaoId, 'entrega'] as const,
  integracoes: (produto: string) => ['nagare', produto, 'devops', 'integracoes'] as const,
  ambientes: (produto: string) => ['nagare', produto, 'devops', 'ambientes'] as const,
  regrasDeEvento: (produto: string, quadroId: string) => ['nagare', produto, 'devops', 'regras', quadroId] as const,
  assinaturas: (produto: string) => ['nagare', produto, 'devops', 'assinaturas'] as const,
  // F4 (NGK-136): a configuracao de falha e seguranca por projeto.
  ajustesProjetos: (produto: string) => ['nagare', produto, 'devops', 'ajustes-projetos'] as const,
  /** F2 DevOps (NGK-134): esteira, esperas e dependencias ficam sob o cartao (refeitas com ele). */
  esteira: (produto: string, cartaoId: string) => ['nagare', produto, 'cartao', cartaoId, 'esteira'] as const,
  esperas: (produto: string, cartaoId: string) => ['nagare', produto, 'cartao', cartaoId, 'esperas'] as const,
  dependencias: (produto: string, cartaoId: string) => ['nagare', produto, 'cartao', cartaoId, 'dependencias'] as const,
  limitesDeEspera: (produto: string, quadroId: string) => ['nagare', produto, 'devops', 'limites', quadroId] as const,
  /** F5 DevOps (NGK-137, DVO-17): os padroes que marcam um autor como agente de IA ou bot. */
  padroesDeAgente: (produto: string) => ['nagare', produto, 'devops', 'padroes-de-agente'] as const,
  /** A caixa Sem cartao e o contador do quadro, refeitos juntos. */
  semCartao: (produto: string) => ['nagare', produto, 'devops', 'sem-cartao'] as const,
  caixaSemCartao: (produto: string, quadroId: string, ignorados: boolean) => ['nagare', produto, 'devops', 'sem-cartao', quadroId, ignorados] as const,
  contagemSemCartao: (produto: string) => ['nagare', produto, 'devops', 'sem-cartao', 'contagem'] as const,
}

/** Regras por tipo de providencia: API do pampufa, dono da ponte (NG9). */
export function urlRegras(produto: string): string {
  return `/api/v1/p/${encodeURIComponent(produto)}/pampufa/nagare/regras`
}

/**
 * Casos do SR Adv (PPLAT-310): a API do `sr-adv` atras do mesmo gateway, com o mesmo token da
 * Pampufa (login unico); o produto vai no caminho, como nas telas do SR Adv.
 */
export function urlCasos(produto: string): string {
  return `/api/v1/p/${encodeURIComponent(produto)}/sr-adv/casos`
}
