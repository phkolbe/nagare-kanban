/**
 * Anuncio so para o leitor de tela (WCAG 4.1.3, NGK-168): uma regiao `aria-live="polite"`
 * escondida (`visualmente-oculto`), criada no `body` na primeira vez. Serve ao que muda na tela
 * sem aviso visivel: o cartao que mudou de lugar pelo teclado, a contagem depois de um filtro. O
 * que ja tem aviso na tela segue pelo `useAvisos`.
 */

let regiao: HTMLElement | null = null
let pendente: number | undefined

export function anunciar(texto: string) {
  if (typeof document === 'undefined' || !texto) return
  if (!regiao || !regiao.isConnected) {
    regiao = document.createElement('div')
    regiao.className = 'visualmente-oculto'
    regiao.setAttribute('aria-live', 'polite')
    regiao.setAttribute('role', 'status')
    document.body.appendChild(regiao)
  }
  const alvo = regiao
  // Esvazia e escreve no tique seguinte: o mesmo texto duas vezes seguidas tambem e lido.
  alvo.textContent = ''
  window.clearTimeout(pendente)
  pendente = window.setTimeout(() => (alvo.textContent = texto), 60)
}

/**
 * O cartao que mudou de coluna e outro no na tela: o foco que voltou da janela de mover ficava no
 * `body`. Por ~1,5 s, enquanto o foco estiver solto, ele volta para o cartao no lugar novo; para
 * se a pessoa ja foi para outro lugar ou se abriu outra janela (a confirmacao do WIP, por exemplo).
 */
export function manterFocoNoCartao(id: string, tentativas = 15) {
  window.setTimeout(() => {
    if (document.querySelector('.ng-fundo')) return
    const ativo = document.activeElement
    const cartao = document.querySelector<HTMLElement>(`.ng-cartao[data-cartao="${id}"]`)
    if (ativo && ativo !== document.body && ativo !== cartao) return
    if (cartao && ativo !== cartao) cartao.focus()
    if (tentativas > 0) manterFocoNoCartao(id, tentativas - 1)
  }, 100)
}
