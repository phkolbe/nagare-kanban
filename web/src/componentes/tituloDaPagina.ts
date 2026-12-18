/**
 * Titulo da aba por tela no Nagare sozinho (WCAG 2.4.2, NGK-168): o `<h1>` da tela e o nome do
 * produto ("Nagare Flow · Nagare Kanban"); antes toda tela era so "Nagare Kanban". Segue o `<h1>`
 * enquanto ele muda (a tela carrega aos poucos). A pagina do cartao poe o titulo dela e fica.
 *
 * Ao trocar de tela, o leitor de tela ouve o nome da nova (WCAG 4.1.3): numa SPA o foco fica no
 * link clicado e nada mais avisa que a tela mudou.
 */

import { useEffect, useRef, type RefObject } from 'react'
import { useLocation } from 'react-router-dom'

import { anunciar } from './anunciar'

/** O texto do `<h1>` sem o que e so para os olhos (o ⓘ e outros simbolos com aria-hidden). */
export function textoDoTitulo(h1: Element): string {
  const copia = h1.cloneNode(true) as Element
  copia.querySelectorAll('[aria-hidden="true"]').forEach((el) => el.remove())
  return (copia.textContent ?? '').replace(/\s+/g, ' ').trim()
}

export function useTituloPeloH1(conteudo: RefObject<HTMLElement>, produto: string) {
  const { pathname } = useLocation()
  const primeira = useRef(true)
  useEffect(() => {
    const raiz = conteudo.current
    if (!raiz) return
    const anunciarTela = !primeira.current
    primeira.current = false
    let ultimo = ''
    const aplicar = () => {
      if (raiz.querySelector('.ng-pagina-cartao')) return
      const h1 = raiz.querySelector('h1')
      const texto = h1 ? textoDoTitulo(h1) : ''
      if (!texto || texto === ultimo) return
      const primeiroTexto = ultimo === ''
      ultimo = texto
      document.title = `${texto} · ${produto}`
      if (anunciarTela && primeiroTexto) anunciar(texto)
    }
    aplicar()
    // Uma leitura por quadro de animacao, por mais que a tela mude (o quadro se atualiza sozinho).
    let pedido = 0
    const observador = new MutationObserver(() => {
      if (!pedido) pedido = window.requestAnimationFrame(() => ((pedido = 0), aplicar()))
    })
    observador.observe(raiz, { childList: true, subtree: true, characterData: true })
    return () => {
      observador.disconnect()
      window.cancelAnimationFrame(pedido)
    }
  }, [pathname, conteudo, produto])
}
