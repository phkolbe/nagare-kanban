/** Fecha um popover com o clique fora dele. */

import { useEffect, useRef, type RefObject } from 'react'

export function useFecharFora(ref: RefObject<HTMLElement>, aberto: boolean, fechar: () => void) {
  const fecharAgora = useRef(fechar)
  fecharAgora.current = fechar
  useEffect(() => {
    if (!aberto) return
    const clique = (e: MouseEvent) => ref.current && !ref.current.contains(e.target as Node) && fecharAgora.current()
    document.addEventListener('mousedown', clique)
    return () => document.removeEventListener('mousedown', clique)
  }, [aberto, ref])
}
