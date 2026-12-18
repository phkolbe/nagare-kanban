/**
 * Popover de botao (menu da pessoa, troca de produto, sino) pelo teclado (WCAG 2.1.1, 2.4.3 e
 * 4.1.2, NGK-168): ao abrir, o foco entra (no item marcado, senao no primeiro); Esc fecha e devolve
 * o foco ao botao que abriu; num menu (`role="menuitem*"`), as setas, Home e End andam entre os
 * itens. `envoltorio` e o elemento que tem o botao (com `aria-expanded`) e o `.popover`.
 */

import { useEffect, useRef, type RefObject } from 'react'

import { indiceDaSeta } from './setasNoGrupo'

const FOCAVEIS = 'a[href], button:not([disabled]), input:not([disabled]), select:not([disabled]), textarea:not([disabled]), [tabindex]:not([tabindex="-1"])'
const ITENS_DE_MENU = '[role="menuitem"], [role="menuitemradio"], [role="menuitemcheckbox"]'

export function usePopoverPeloTeclado(aberto: boolean, fechar: () => void, envoltorio: RefObject<HTMLElement>, menu = false) {
  const fecharAgora = useRef(fechar)
  fecharAgora.current = fechar
  useEffect(() => {
    const raiz = envoltorio.current
    if (!aberto || !raiz) return
    const botao = raiz.querySelector<HTMLElement>('[aria-expanded]')
    const caixa = raiz.querySelector<HTMLElement>('.popover')
    const itens = () => Array.from(caixa?.querySelectorAll<HTMLElement>(menu ? ITENS_DE_MENU : FOCAVEIS) ?? []).filter((el) => el.getClientRects().length > 0)
    ;(caixa?.querySelector<HTMLElement>('[aria-checked="true"]') ?? itens()[0])?.focus()
    const tecla = (e: KeyboardEvent) => {
      if (e.key === 'Escape') {
        e.stopPropagation()
        fecharAgora.current()
        botao?.focus()
        return
      }
      if (!menu || e.altKey || e.ctrlKey || e.metaKey) return
      const lista = itens()
      const atual = lista.indexOf(document.activeElement as HTMLElement)
      if (atual < 0) return
      const proximo = indiceDaSeta(e.key === 'ArrowRight' || e.key === 'ArrowLeft' ? '' : e.key, atual, lista.length)
      if (proximo === null) return
      e.preventDefault()
      lista[proximo]!.focus()
    }
    raiz.addEventListener('keydown', tecla)
    return () => raiz.removeEventListener('keydown', tecla)
  }, [aberto, envoltorio, menu])
}
