/**
 * Textos do modo edicao do cartao (NGK-209, decisoes-nagare §30, ED1–ED6). Juntos em
 * `mensagens.ts`, com a mesma exigencia: toda chave existe em portugues e em ingles.
 */

export const ptEd = {
  'edicao.pergunta_titulo': 'Alterações não salvas',
  'edicao.pergunta_texto': 'Você mudou este cartão e ainda não salvou. O que fazer com as alterações?',
  'edicao.descartar': 'Descartar alterações',
  'edicao.continuar': 'Continuar editando',
  'edicao.salvando': 'Salvando…',
  'edicao.nao_salvo': 'Alterações não salvas',
  'edicao.titulo_obrigatorio': 'Dê um título ao cartão para salvar.',
  'a11y.editando': 'Editando o cartão. Salvar e Cancelar ficam no rodapé.',
  'a11y.edicao_cancelada': 'Edição cancelada; nada foi gravado.',
}

export type ChaveEd = keyof typeof ptEd

export const enEd: Record<ChaveEd, string> = {
  'edicao.pergunta_titulo': 'Unsaved changes',
  'edicao.pergunta_texto': 'You changed this card and have not saved yet. What should happen to the changes?',
  'edicao.descartar': 'Discard changes',
  'edicao.continuar': 'Keep editing',
  'edicao.salvando': 'Saving…',
  'edicao.nao_salvo': 'Unsaved changes',
  'edicao.titulo_obrigatorio': 'Give the card a title to save.',
  'a11y.editando': 'Editing the card. Save and Cancel are at the bottom.',
  'a11y.edicao_cancelada': 'Editing cancelled; nothing was saved.',
}
