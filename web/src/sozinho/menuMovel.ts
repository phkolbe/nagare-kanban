/**
 * Menu principal em tela estreita (NGK-199, proposta P1 da auditoria de acessibilidade do NGK-168).
 *
 * Ate 900 px de largura (a mesma quebra do `base.css` do @pampufa/ui, que ja tira o menu da tela
 * e mostra o `.menu-movel`), o menu fica fora da tela: com zoom de 200% num monitor de 1280 a
 * 1800 px nao havia como abri-lo, e o Tab ainda passava pelos links invisiveis (WCAG 1.4.10,
 * 2.4.11, 2.4.7). Aqui o botao abre o menu por cima (a classe `menu-aberto` do Shell, como na
 * Pampufa); aberto, o foco entra nele, o Tab circula dentro, Esc fecha e o foco volta ao botao;
 * fechado, o menu fica `inert` (fora do Tab e do leitor de tela).
 */

import { useEffect, useRef, useState, type RefObject } from 'react'
import { useLocation } from 'react-router-dom'

const TELA_ESTREITA = '(max-width: 900px)'
const FOCAVEIS = 'a[href], button:not([disabled]), select:not([disabled]), input:not([disabled]), [tabindex]:not([tabindex="-1"])'

function useTelaEstreita() {
  const [estreita, setEstreita] = useState(() => typeof window !== 'undefined' && window.matchMedia(TELA_ESTREITA).matches)
  useEffect(() => {
    const consulta = window.matchMedia(TELA_ESTREITA)
    const mudar = () => setEstreita(consulta.matches)
    mudar()
    consulta.addEventListener('change', mudar)
    return () => consulta.removeEventListener('change', mudar)
  }, [])
  return estreita
}

export function useMenuMovel(lateral: RefObject<HTMLElement>, botao: RefObject<HTMLButtonElement>) {
  const estreita = useTelaEstreita()
  const [aberto, setAberto] = useState(false)
  const abertoAgora = useRef(aberto)
  abertoAgora.current = aberto
  const { pathname } = useLocation()

  const fechar = (devolverFoco: boolean) => {
    setAberto(false)
    if (devolverFoco) botao.current?.focus()
  }

  // Escolheu uma tela no menu: ele fecha e o foco volta ao botao (o menu fica inerte).
  useEffect(() => {
    if (abertoAgora.current) fechar(true)
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [pathname])

  // A tela alargou (zoom de volta a 100%): o menu volta a ser a coluna fixa.
  useEffect(() => {
    if (!estreita) setAberto(false)
  }, [estreita])

  // Fechado na tela estreita, o menu esta fora da tela: sai do Tab e do leitor de tela.
  useEffect(() => {
    if (lateral.current) lateral.current.inert = estreita && !aberto
  }, [lateral, estreita, aberto])

  // Aberto: o foco entra no menu, o Tab circula nele, Esc fecha e o clique fora tambem.
  useEffect(() => {
    if (!aberto) return
    const menu = lateral.current
    if (!menu) return
    const focaveis = () => [...menu.querySelectorAll<HTMLElement>(FOCAVEIS)].filter((el) => el.getClientRects().length > 0)
    focaveis()[0]?.focus()
    const tecla = (e: KeyboardEvent) => {
      if (e.defaultPrevented) return
      if (e.key === 'Escape') {
        e.preventDefault()
        fechar(true)
        return
      }
      if (e.key !== 'Tab') return
      const lista = focaveis()
      const primeiro = lista[0]
      const ultimo = lista[lista.length - 1]
      if (!primeiro || !ultimo) return
      const atual = document.activeElement
      if (!menu.contains(atual)) {
        e.preventDefault()
        primeiro.focus()
      } else if (e.shiftKey && atual === primeiro) {
        e.preventDefault()
        ultimo.focus()
      } else if (!e.shiftKey && atual === ultimo) {
        e.preventDefault()
        primeiro.focus()
      }
    }
    const clique = (e: MouseEvent) => {
      const alvo = e.target as Node
      if (!menu.contains(alvo) && !botao.current?.contains(alvo)) fechar(false)
    }
    document.addEventListener('keydown', tecla)
    document.addEventListener('mousedown', clique)
    return () => {
      document.removeEventListener('keydown', tecla)
      document.removeEventListener('mousedown', clique)
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [aberto])

  return { estreita, aberto, alternar: () => setAberto((antes) => !antes) }
}
