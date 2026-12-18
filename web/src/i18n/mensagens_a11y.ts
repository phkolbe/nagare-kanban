/**
 * Textos da acessibilidade (NGK-168, 18/12/2026): nomes para o leitor de tela que nao aparecem na
 * tela (rotulos de botoes so com simbolo, de campos sem rotulo visivel, das regioes). Juntos em
 * `mensagens.ts`, com a mesma exigencia: toda chave existe em portugues e em ingles.
 */

export const ptA11y = {
  'a11y.pular_conteudo': 'Pular para o conteúdo',
} as const

type ChaveA11y = keyof typeof ptA11y

export const enA11y: Record<ChaveA11y, string> = {
  'a11y.pular_conteudo': 'Skip to content',
}
