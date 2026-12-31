/**
 * Os dois modos das telas do Nagare (decisao de 17/10/2026, N3):
 *
 * - `plataforma`: dentro da Pampufa, em `/grupo-sr/<produto>/tarefas/...`, com o Shell, o login
 *   unico e o token do `@pampufa/ui`; a API atras do gateway em `/nagare/kanban/api/v1`.
 * - `sozinho`: o Nagare fora da plataforma (`:8770/` ou `/nagare/kanban/` no gateway), com shell e
 *   login locais, produto `nagare` e a API no mesmo servidor (`/api/v1`).
 *
 * As telas nao sabem em que modo estao: pedem o produto e os caminhos a este contexto.
 */

import { createContext, useContext, type ReactNode } from 'react'

export type Modo = 'plataforma' | 'sozinho'

/**
 * Exemplo de chave de projeto do produto (SR GJ 4.6): a sigla dele, como a do projeto que
 * recebe as providencias (`sr-gj` -> `SRGJ`, ate 8 letras); no Nagare sozinho, `PROJ`.
 */
export function exemploDeChave(produto: string): string {
  if (produto === PRODUTO_SOZINHO) return 'PROJ'
  return produto.toUpperCase().replace(/[^A-Z0-9]/g, '').slice(0, 8) || 'PROJ'
}

/** O produto do Nagare fora da plataforma. */
export const PRODUTO_SOZINHO = 'nagare'

/** O modo vem do caminho em que a pagina abriu (o mesmo build serve os dois). */
export function modoDoCaminho(caminho: string): Modo {
  return caminho === '/grupo-sr' || caminho.startsWith('/grupo-sr/') ? 'plataforma' : 'sozinho'
}

/**
 * Fora da plataforma o Nagare abre em `/nagare/kanban/` (direto em `:8770` ou atras do gateway). Em `/nagare/`, o
 * endereco de antes, so onde a borda ainda o atende (NGK-252).
 */
export function baseDoSozinho(caminho: string): string {
  return ['/nagare/kanban', '/nagare'].find((base) => caminho === base || caminho.startsWith(`${base}/`)) ?? ''
}

export const MODO: Modo = typeof window === 'undefined' ? 'sozinho' : modoDoCaminho(window.location.pathname)
export const BASE_SOZINHO = typeof window === 'undefined' ? '' : baseDoSozinho(window.location.pathname)

export interface ContextoNagare {
  modo: Modo
  /** Produto da API (`X-Produto`). */
  produto: string
  nomeProduto: string
  /** Caminho de uma tela do Nagare para o roteador: `quadro/123` -> `/sr-adv/tarefas/quadro/123`. */
  rota: (caminho: string) => string
  /** O endereco proprio de um cartao, pela chave (24/11/2026): `PPLAT-404` -> `/card/PPLAT-404`. */
  rotaDoCartao: (chave: string) => string
}

/**
 * No Nagare sozinho as funcionalidades tem nome em ingles na URL (decisao de 19/10/2026):
 * `/nagare/kanban/board`, `/nagare/kanban/projects`, `/nagare/kanban/metrics`, `/nagare/kanban/simulator`, `/nagare/kanban/admin/users`.
 * As telas continuam pedindo os caminhos de sempre (`quadro/123`); na plataforma nada muda.
 */
export const SEGMENTOS_SOZINHO: Record<string, string> = {
  quadro: 'board',
  projetos: 'projects',
  metricas: 'metrics',
  simulador: 'simulator',
  relatorios: 'reports',
  emitidos: 'issued',
  agendamentos: 'schedules',
  admin: 'admin',
  usuarios: 'users',
  papeis: 'roles',
  flags: 'flags',
  planos: 'plans',
  ia: 'ai',
  integracoes: 'integrations',
  entrar: 'sign-in',
  cartao: 'card',
  'sem-cartao': 'no-card',
  portfolio: 'portfolio',
  espera: 'waiting',
}
const DO_INGLES: Record<string, string> = Object.fromEntries(Object.entries(SEGMENTOS_SOZINHO).map(([pt, en]) => [en, pt]))

/** Um trecho da URL do Nagare sozinho no nome que as telas usam (`users` -> `usuarios`). */
export function segmentoDaUrl(segmento: string): string {
  return DO_INGLES[segmento] ?? segmento
}

/** O caminho das telas no nome da URL do Nagare sozinho (`quadro/1` -> `board/1`). */
export function caminhoEmIngles(caminho: string): string {
  return caminho
    .split('/')
    .map((parte) => SEGMENTOS_SOZINHO[parte] ?? parte)
    .join('/')
}

/** As rotas das telas, nos dois modos (sem a base do roteador). */
export function montarRota(modo: Modo, produto: string, caminho: string): string {
  const limpo = caminho.replace(/^\/+/, '')
  if (modo === 'plataforma') return `/${produto}/tarefas/${limpo}`.replace(/\/$/, '')
  return `/${caminhoEmIngles(limpo)}`.replace(/\/$/, '') || '/'
}

/**
 * O endereco proprio do cartao, pela chave (decisao de 24/11/2026; a chave e unica no produto):
 * - Nagare sozinho: `/card/PPLAT-404` (sob `/nagare/kanban`);
 * - produto da Pampufa aberto pelo Nagare sozinho: `/sr-adv/card/SRADV-101` (o produto vai junto,
 *   para o link abrir no produto certo mesmo com outro escolhido no seletor);
 * - dentro da Pampufa: `/sr-adv/tarefas/cartao/SRADV-101` (sob `/grupo-sr`).
 * O mesmo formato do `card_url` do backend (`backend/app/integration.py`).
 */
export function rotaDoCartao(modo: Modo, produto: string, chave: string): string {
  const parte = encodeURIComponent(chave)
  if (modo === 'plataforma') return `/${produto}/tarefas/cartao/${parte}`
  return produto === PRODUTO_SOZINHO ? `/card/${parte}` : `/${produto}/card/${parte}`
}

const Contexto = createContext<ContextoNagare | null>(null)

export function ProvedorNagare({
  modo,
  produto,
  nomeProduto,
  children,
}: {
  modo: Modo
  produto: string
  nomeProduto: string
  children: ReactNode
}) {
  const valor: ContextoNagare = {
    modo,
    produto,
    nomeProduto,
    rota: (c) => montarRota(modo, produto, c),
    rotaDoCartao: (chave) => rotaDoCartao(modo, produto, chave),
  }
  return <Contexto.Provider value={valor}>{children}</Contexto.Provider>
}

export function useNagare(): ContextoNagare {
  const contexto = useContext(Contexto)
  if (!contexto) throw new Error('useNagare fora do ProvedorNagare')
  return contexto
}
