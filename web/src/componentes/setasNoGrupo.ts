/**
 * Teclado nos grupos de abas e de opcoes (`role="tablist"` e `role="radiogroup"`), WCAG 2.1.1 e
 * 4.1.2 (NGK-168): so o escolhido entra no Tab (`tabIndex` 0, os outros -1) e as setas, o Home e
 * o End andam entre os botoes e ja escolhem, como pedem os padroes de abas e de radio do ARIA.
 * Antes cada botao entrava no Tab e as setas nao faziam nada.
 */

import type { KeyboardEvent } from 'react'

const ITENS = '[role="tab"]:not([disabled]):not([aria-disabled="true"]), [role="radio"]:not([disabled]):not([aria-disabled="true"])'

/** Para o `onKeyDown` do grupo. */
export function setasNoGrupo(e: KeyboardEvent<HTMLElement>) {
  if (e.altKey || e.ctrlKey || e.metaKey) return
  const itens = Array.from(e.currentTarget.querySelectorAll<HTMLElement>(ITENS))
  const atual = itens.indexOf(document.activeElement as HTMLElement)
  if (atual < 0 || itens.length < 2) return
  const proximo = indiceDaSeta(e.key, atual, itens.length)
  if (proximo === null) return
  e.preventDefault()
  itens[proximo]!.focus()
  itens[proximo]!.click()
}

/** Para onde a tecla leva, num grupo de `total` botoes (volta ao comeco no fim); `null` se nao e seta. */
export function indiceDaSeta(tecla: string, atual: number, total: number): number | null {
  switch (tecla) {
    case 'ArrowRight':
    case 'ArrowDown':
      return (atual + 1) % total
    case 'ArrowLeft':
    case 'ArrowUp':
      return (atual - 1 + total) % total
    case 'Home':
      return 0
    case 'End':
      return total - 1
    default:
      return null
  }
}

/** O `tabIndex` de cada botao do grupo: so o escolhido entra no Tab. */
export const tabDoGrupo = (escolhido: boolean) => (escolhido ? 0 : -1)
