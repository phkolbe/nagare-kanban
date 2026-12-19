/**
 * Janela (modal) e gaveta lateral: Esc fecha, o foco entra e volta para onde estava. O clique
 * no fundo NAO fecha (regra geral da homologacao, 08/11/2026: um clique sem querer perdia o que
 * foi digitado); fecham o X, o Cancelar/Fechar de cada tela e o Esc.
 *
 * Excecao (NGK-209, ED6, 19/12/2026): a gaveta do cartao fecha no clique fora (`aoClicarFora`),
 * porque o modo edicao pergunta antes quando ha alteracao nao salva.
 */

import { useEffect, useLayoutEffect, useRef, useState, type ReactNode, type RefObject } from 'react'

import { useT } from '../i18n'
import { pararPagina } from './rolagemDosPopups'

/**
 * As sobreposicoes abertas, da de baixo para a de cima. Uma janela pode abrir outra por cima (o
 * "+" ao lado de uma lista abre o cadastro, 09/11/2026): o Esc fecha so a de cima.
 */
const abertas: object[] = []

/** Para onde cada sobreposicao devolve o foco ao fechar (NGK-168). */
const voltaDoFoco = new WeakMap<Element, HTMLElement | null>()

/** O que recebe foco pelo Tab dentro da janela ou da gaveta. */
const FOCAVEIS =
  'a[href], button:not([disabled]), input:not([disabled]):not([type="hidden"]), select:not([disabled]), textarea:not([disabled]), summary, [tabindex]:not([tabindex="-1"])'

/**
 * O Tab fica dentro da sobreposicao (WCAG 2.4.3, NGK-168): do ultimo volta ao primeiro e o
 * Shift+Tab do primeiro vai ao ultimo. Sem isso o foco saia para a tela de tras, que fica parada.
 */
function prenderTab(e: KeyboardEvent, caixa: HTMLElement | null) {
  if (!caixa) return
  const itens = Array.from(caixa.querySelectorAll<HTMLElement>(FOCAVEIS)).filter((el) => el.getClientRects().length > 0)
  const ativo = document.activeElement
  if (itens.length === 0) {
    e.preventDefault()
    caixa.focus()
    return
  }
  const primeiro = itens[0]!
  const ultimo = itens[itens.length - 1]!
  if (!caixa.contains(ativo)) {
    e.preventDefault()
    ;(e.shiftKey ? ultimo : primeiro).focus()
  } else if (e.shiftKey && (ativo === primeiro || ativo === caixa)) {
    e.preventDefault()
    ultimo.focus()
  } else if (!e.shiftKey && ativo === ultimo) {
    e.preventDefault()
    primeiro.focus()
  }
}

function useFecharComEsc(fechar: () => void, caixa: RefObject<HTMLElement>) {
  const eu = useRef({})
  useEffect(() => {
    const marca = eu.current
    abertas.push(marca)
    // A pagina de tras fica parada enquanto a sobreposicao esta aberta (NGK-138).
    const soltar = pararPagina()
    return () => {
      abertas.splice(abertas.indexOf(marca), 1)
      soltar()
    }
  }, [])
  useEffect(() => {
    const tecla = (e: KeyboardEvent) => {
      if (abertas[abertas.length - 1] !== eu.current) return
      if (e.key === 'Escape') {
        e.stopPropagation()
        fechar()
      } else if (e.key === 'Tab') {
        prenderTab(e, caixa.current)
      }
    }
    window.addEventListener('keydown', tecla)
    return () => window.removeEventListener('keydown', tecla)
  }, [fechar, caixa])
}

function useFocoPreso<T extends HTMLElement>() {
  const ref = useRef<T>(null)
  // Quem tinha o foco antes de abrir, lido no primeiro render: antes do `autoFocus` do React, que
  // poe o foco num campo daqui ja no commit (NGK-168).
  const [anterior] = useState(() => (typeof document === 'undefined' ? null : (document.activeElement as HTMLElement | null)))
  // O campo do `autoFocus` (o React nao grava o atributo `autofocus` no DOM, entao o seletor abaixo
  // nao o acha). Guardado no layout: a janela que fecha ao mesmo tempo devolve o foco dela antes.
  const autoFocado = useRef<HTMLElement | null>(null)
  useLayoutEffect(() => {
    const ativo = document.activeElement as HTMLElement | null
    if (ativo && ref.current?.contains(ativo)) autoFocado.current = ativo
  }, [])
  useEffect(() => {
    const caixa = ref.current
    // Aberta de dentro de outra que fechou junto (o menu Mover abre a confirmacao): se o botao de
    // origem sumiu, o foco volta para onde a de fora o devolveria.
    const de = anterior?.closest('[role="dialog"]')
    const herdado = de ? (voltaDoFoco.get(de) ?? null) : null
    if (caixa) voltaDoFoco.set(caixa, anterior)
    const alvo = autoFocado.current?.isConnected
      ? autoFocado.current
      : caixa?.querySelector<HTMLElement>('[autofocus], input, select, textarea, button')
    ;(alvo ?? caixa)?.focus()
    return () => (anterior?.isConnected ? anterior : herdado)?.focus?.()
  }, [])
  return ref
}

export function Janela({
  titulo,
  fechar,
  children,
  rodape,
  largura = 520,
}: {
  titulo: string
  fechar: () => void
  children: ReactNode
  rodape?: ReactNode
  largura?: number
}) {
  const { t } = useT()
  const ref = useFocoPreso<HTMLDivElement>()
  useFecharComEsc(fechar, ref)
  return (
    <div className="ng-fundo">
      <div
        className="ng-janela"
        role="dialog"
        aria-modal="true"
        aria-label={titulo}
        ref={ref}
        tabIndex={-1}
        style={{ maxWidth: largura }}
      >
        <div className="ng-janela-topo">
          <h2>{titulo}</h2>
          <button type="button" className="ng-fechar" aria-label={t('comum.fechar')} onClick={fechar}>
            ×
          </button>
        </div>
        <div className="ng-janela-corpo">{children}</div>
        {rodape && <div className="ng-janela-pe">{rodape}</div>}
      </div>
    </div>
  )
}

export function Gaveta({
  titulo,
  fechar,
  children,
  aoClicarFora,
}: {
  titulo: string
  fechar: () => void
  children: ReactNode
  /** O clique no fundo, fora da gaveta (so a do cartao, NGK-209); sem ele, o fundo nao faz nada. */
  aoClicarFora?: () => void
}) {
  const { t } = useT()
  const ref = useFocoPreso<HTMLElement>()
  useFecharComEsc(fechar, ref)
  // So conta o clique que comecou e terminou no fundo: arrastar a selecao de um texto da gaveta
  // ate fora dela nao fecha.
  const comecouNoFundo = useRef(false)
  return (
    <div
      className="ng-fundo ng-fundo-gaveta"
      onMouseDown={(e) => (comecouNoFundo.current = e.target === e.currentTarget)}
      onClick={(e) => {
        if (aoClicarFora && comecouNoFundo.current && e.target === e.currentTarget) aoClicarFora()
        comecouNoFundo.current = false
      }}
    >
      <aside className="ng-gaveta" role="dialog" aria-modal="true" aria-label={titulo} ref={ref} tabIndex={-1}>
        <button type="button" className="ng-fechar ng-fechar-gaveta" aria-label={t('comum.fechar')} onClick={fechar}>
          ×
        </button>
        {children}
      </aside>
    </div>
  )
}
