/**
 * A suite Nagare vista do Kanban (NGK-251): as ferramentas que a pessoa pode abrir (`GET /suite`),
 * a lembranca de onde ela estava em cada uma e os links que ficam na mesma aba.
 *
 * O canto superior esquerdo e o mesmo em todos os Nagares. Nos outros ele e o `suite.js` de cada
 * repositorio: a chave e o formato da lembranca sao os mesmos la e aqui.
 */

import { useEffect } from 'react'
import { useQuery } from '@tanstack/react-query'

import { MODO, PRODUTO_SOZINHO } from '../app/contexto'
import { nagare } from '../api/nagare'

export interface Ferramenta {
  id: string
  name: string
  url: string
  /** O desenho da ferramenta, servido por ela. */
  mark: string
}

export const FERRAMENTAS = ['nagare', PRODUTO_SOZINHO, 'suite'] as const

export function useFerramentas(): Ferramenta[] {
  // Sempre do Nagare: a lista nao muda com os dados que o quadro mostra.
  const busca = useQuery({
    queryKey: FERRAMENTAS,
    queryFn: () => nagare<{ items: Ferramenta[] }>(PRODUTO_SOZINHO, '/suite'),
    staleTime: 60_000,
  })
  return busca.data?.items ?? []
}

const ONDE = 'nagare.suite.onde'

function lembrancas(): Record<string, unknown> {
  try {
    const guardado: unknown = JSON.parse(window.sessionStorage.getItem(ONDE) ?? '{}')
    return guardado && typeof guardado === 'object' ? (guardado as Record<string, unknown>) : {}
  } catch {
    return {}
  }
}

/** O endereco da ferramenta: a tela em que a pessoa estava nela, nesta aba, ou o inicio dela. */
export function destino(ferramenta: Pick<Ferramenta, 'id' | 'url'>, onde: Record<string, unknown> = lembrancas()): string {
  const la = onde[ferramenta.id]
  return ferramenta.url.startsWith('/') && typeof la === 'string' && la.startsWith(ferramenta.url) ? la : ferramenta.url
}

/** Depois do login, a pagina da suite (NGK-254), a nao ser que a pessoa estivesse indo a um lugar certo. */
export const vaiAoInicio = (volta: string | null): boolean => !volta || volta === '/' || volta === '/board'

/** O endereco da pagina da suite, se ela existe aqui. Sem resposta logo, a entrada segue para o quadro. */
export async function paginaDaSuite(): Promise<string | null> {
  try {
    const demora = new Promise<never>((_, falha) => window.setTimeout(() => falha(new Error('demora')), 3000))
    const { items } = await Promise.race([nagare<{ items: Ferramenta[] }>(PRODUTO_SOZINHO, '/suite'), demora])
    const url = items.find((f) => f.id === 'home')?.url ?? ''
    return url.startsWith('/') && !url.startsWith('//') ? url : null
  } catch {
    return null
  }
}

/** Ao sair da pagina, por qualquer caminho, guarda a tela do Kanban para a volta. */
export function useLembrarDaqui() {
  useEffect(() => {
    const guarda = () => {
      const { pathname, search, hash } = window.location
      if (pathname.endsWith('/sign-in')) return
      try {
        window.sessionStorage.setItem(ONDE, JSON.stringify({ ...lembrancas(), kanban: pathname + search + hash }))
      } catch {
        /* sem armazenamento: a volta e pelo inicio */
      }
    }
    window.addEventListener('pagehide', guarda)
    return () => window.removeEventListener('pagehide', guarda)
  }, [])
}

/** Um link para outra ferramenta desta casa fica na mesma aba; para fora, e dentro da Pampufa, abre outra. */
export function alvoDoLink(url: string, aqui: string = window.location.origin): { target?: '_blank'; rel?: 'noreferrer' } {
  try {
    if (MODO === 'sozinho' && new URL(url, aqui).origin === aqui) return {}
  } catch {
    /* endereco torto: tratado como de fora */
  }
  return { target: '_blank', rel: 'noreferrer' }
}

/** O texto em pedacos, com os enderecos `http` separados para virar link. A pontuacao do fim fica de fora. */
export function partesComLinks(texto: string): { texto: string; url?: string }[] {
  const partes: { texto: string; url?: string }[] = []
  let ate = 0
  for (const achado of texto.matchAll(/https?:\/\/[^\s<>"'`]+/g)) {
    let url = achado[0].replace(/[.,;:!?*_]+$/, '')
    // `[nome](https://...)` e `(https://...)`: o parentese que fecha nao e do endereco.
    while (url.endsWith(')') && url.split(')').length > url.split('(').length) url = url.slice(0, -1).replace(/[.,;:!?*_]+$/, '')
    if (!URL.canParse(url)) continue
    if (achado.index > ate) partes.push({ texto: texto.slice(ate, achado.index) })
    partes.push({ texto: url, url })
    ate = achado.index + url.length
  }
  if (ate < texto.length) partes.push({ texto: texto.slice(ate) })
  return partes
}
