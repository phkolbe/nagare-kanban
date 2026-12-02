/**
 * Falha de conexao na entrada e na abertura do Nagare sozinho (NGK-131, decisao A10-y de
 * 02/12/2026). Quando o pedido nem chega ao servidor (o `fetch` falha: certificado trocado pelo
 * Caddy da homologacao, rede caida), a pagina se recarrega sozinha UMA vez; se falhar de novo, a
 * tela explica e oferece "Recarregar". A marca da recarga fica no `sessionStorage` (`nagare.recarga`)
 * com o motivo, a hora e, na entrada, o e-mail digitado. A senha nunca e guardada.
 */

import { ErroApi } from '@pampufa/ui'

export const CHAVE_RECARGA = 'nagare.recarga'

/** Depois desse tempo a marca nao conta mais: uma falha nova ganha de novo a recarga automatica. */
export const JANELA_DA_RECARGA_MS = 10 * 60_000

/** `entrar`: o login falhou; `sessao`: o primeiro `/auth/me` de quem ja estava logado falhou. */
export type MotivoDaRecarga = 'entrar' | 'sessao'

export interface MarcaDeRecarga {
  motivo: MotivoDaRecarga
  em: number
  email?: string
}

/** O pedido nao chegou ao servidor: o `fetch` rejeita com `TypeError` (Chrome, Firefox, Safari). */
export function ehFalhaDeRede(erro: unknown): boolean {
  return !(erro instanceof ErroApi) && erro instanceof TypeError
}

/** A marca guardada, se for valida e recente; senao `null`. */
export function lerMarca(texto: string | null, agora: number): MarcaDeRecarga | null {
  if (!texto) return null
  try {
    const marca = JSON.parse(texto) as Partial<MarcaDeRecarga>
    if (marca.motivo !== 'entrar' && marca.motivo !== 'sessao') return null
    if (typeof marca.em !== 'number' || marca.em > agora || agora - marca.em > JANELA_DA_RECARGA_MS) return null
    return { motivo: marca.motivo, em: marca.em, ...(typeof marca.email === 'string' ? { email: marca.email } : {}) }
  } catch {
    return null
  }
}

/** O texto da marca (o e-mail so na entrada; senha, nunca). */
export function textoDaMarca(motivo: MotivoDaRecarga, agora: number, email?: string): string {
  return JSON.stringify(motivo === 'entrar' && email ? { motivo, em: agora, email } : { motivo, em: agora })
}

/**
 * O que fazer depois de uma falha: `null` quando o servidor respondeu (erro da API, segue o caminho
 * de sempre); `recarregar` na primeira falha de rede; `explicar` quando a pagina ja se recarregou
 * ha pouco (sem laco de recargas) ou quando a falha nao e da API nem de rede.
 */
export function passoDaFalha(erro: unknown, marca: MarcaDeRecarga | null): 'recarregar' | 'explicar' | null {
  if (erro instanceof ErroApi) return null
  if (ehFalhaDeRede(erro) && !marca) return 'recarregar'
  return 'explicar'
}

export function marcaGuardada(agora: number = Date.now()): MarcaDeRecarga | null {
  try {
    return lerMarca(window.sessionStorage.getItem(CHAVE_RECARGA), agora)
  } catch {
    return null
  }
}

export function apagarMarca(): void {
  try {
    window.sessionStorage.removeItem(CHAVE_RECARGA)
  } catch {
    /* sem armazenamento */
  }
}

/**
 * Grava a marca e recarrega a pagina. Sem armazenamento nao da para saber, depois, que ja
 * recarregou: nesse caso nao recarrega (devolve `false`) e a tela explica na hora.
 */
export function recarregarComMarca(motivo: MotivoDaRecarga, email?: string): boolean {
  const agora = Date.now()
  try {
    window.sessionStorage.setItem(CHAVE_RECARGA, textoDaMarca(motivo, agora, email))
    if (!lerMarca(window.sessionStorage.getItem(CHAVE_RECARGA), agora)) return false
  } catch {
    return false
  }
  window.location.reload()
  return true
}
