/**
 * Popup aberto segura a roda do mouse (NGK-138, 06/12/2026). Com uma janela, a gaveta do cartao,
 * o painel de ferramentas, o sino, um menu ou uma lista aberta, a roda rola so o que esta dentro
 * do popup; a tela de tras (a pagina e o quadro) fica parada, mesmo quando o popup chega ao fim
 * ou o mouse esta fora dele.
 *
 * Um unico ouvinte no documento, ligado na montagem (main.tsx), vale para todos os popups pelas
 * classes: `.ng-fundo` (janela e gaveta), `.popover` (os do Nagare e os da casca da Pampufa no
 * modo Tarefas) e `.ng-caixa-lista`. Popup novo com uma dessas classes ja entra sem codigo a mais.
 * A janela e a gaveta tambem param a pagina (`pararPagina`): a barra de rolagem da pagina nao
 * arrasta por tras delas.
 */

const POPUP = '.ng-fundo, .popover, .ng-caixa-lista'

const visivel = (el: Element) => el.getClientRects().length > 0

/** O que decide se um elemento ainda rola: o estilo e as medidas dele. */
export interface Medidas {
  overflowX: string
  overflowY: string
  scrollTop: number
  scrollLeft: number
  scrollHeight: number
  scrollWidth: number
  clientHeight: number
  clientWidth: number
}

/** O elemento ainda rola nessa direcao (rolavel e sem ter chegado ao fim)? */
export function aindaRola(m: Medidas, dx: number, dy: number): boolean {
  const rolavel = (o: string) => o === 'auto' || o === 'scroll'
  if (dy !== 0 && rolavel(m.overflowY) && m.scrollHeight > m.clientHeight + 1) {
    if (dy > 0 ? m.scrollTop + m.clientHeight < m.scrollHeight - 1 : m.scrollTop > 0) return true
  }
  if (dx !== 0 && rolavel(m.overflowX) && m.scrollWidth > m.clientWidth + 1) {
    if (dx > 0 ? m.scrollLeft + m.clientWidth < m.scrollWidth - 1 : m.scrollLeft > 0) return true
  }
  return false
}

/** A direcao da roda: Shift + roda vertical rola para o lado. */
export function direcaoDaRoda(deltaX: number, deltaY: number, shift: boolean): [number, number] {
  return shift && deltaX === 0 ? [deltaY, 0] : [deltaX, deltaY]
}

function rola(el: Element, dx: number, dy: number): boolean {
  const { overflowX, overflowY } = getComputedStyle(el)
  const { scrollTop, scrollLeft, scrollHeight, scrollWidth, clientHeight, clientWidth } = el
  return aindaRola({ overflowX, overflowY, scrollTop, scrollLeft, scrollHeight, scrollWidth, clientHeight, clientWidth }, dx, dy)
}

function naRoda(e: WheelEvent) {
  // Ctrl + roda e o zoom do navegador: nao e rolagem.
  if (e.ctrlKey || e.defaultPrevented) return
  if (![...document.querySelectorAll(POPUP)].some(visivel)) return
  const [dx, dy] = direcaoDaRoda(e.deltaX, e.deltaY, e.shiftKey)
  const alvo = e.target instanceof Element ? e.target : null
  // O popup mais de dentro: a lista de mencoes dentro da gaveta, a lista de cadastro dentro da janela.
  const dono = alvo?.closest(POPUP)
  if (alvo && dono) {
    for (let el: Element | null = alvo; el; el = el.parentElement) {
      if (rola(el, dx, dy)) return
      if (el === dono) break
    }
  }
  e.preventDefault()
}

let ligado = false

/** Liga o ouvinte uma vez por pagina (os dois modos montam por main.tsx). */
export function segurarRodaNosPopups() {
  if (ligado) return
  ligado = true
  window.addEventListener('wheel', naRoda, { passive: false, capture: true })
}

let paradas = 0

/**
 * Para a rolagem da pagina enquanto houver janela ou gaveta aberta; devolve quem solta. A largura
 * da barra fica reservada (`scrollbar-gutter`) para a tela de tras nao pular para o lado.
 */
export function pararPagina(): () => void {
  const html = document.documentElement
  if (paradas++ === 0) {
    const temBarra = window.innerWidth - html.clientWidth > 0
    html.classList.add('ng-pagina-parada')
    if (temBarra) html.style.scrollbarGutter = 'stable'
  }
  let solto = false
  return () => {
    if (solto) return
    solto = true
    if (--paradas === 0) {
      html.classList.remove('ng-pagina-parada')
      html.style.scrollbarGutter = ''
    }
  }
}
