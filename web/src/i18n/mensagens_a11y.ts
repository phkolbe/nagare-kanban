/**
 * Textos da acessibilidade (NGK-168, 18/12/2026): nomes para o leitor de tela que nao aparecem na
 * tela (rotulos de botoes so com simbolo, de campos sem rotulo visivel, das regioes). Juntos em
 * `mensagens.ts`, com a mesma exigencia: toda chave existe em portugues e em ingles.
 */

export const ptA11y = {
  'a11y.pular_conteudo': 'Pular para o conteúdo',
  // cartao do quadro e arrasto
  'a11y.responsavel': 'Responsável: {nome}',
  'a11y.projeto': 'Projeto {projeto}',
  'a11y.cartao_instrucoes':
    'Enter abre o cartão. As setas andam entre os cartões. Quando você pode mover: M leva para outra coluna; Alt com seta para cima ou para baixo muda a ordem na coluna.',
  'a11y.arrasto_pegou': 'Cartão {chave} pego para arrastar.',
  'a11y.arrasto_sobre': 'Cartão {chave} sobre a coluna {coluna}.',
  'a11y.arrasto_soltou': 'Cartão {chave} solto na coluna {coluna}.',
  'a11y.arrasto_cancelou': 'Arrasto do cartão {chave} cancelado.',
  'a11y.posicao': 'Cartão {chave} agora na posição {n} de {total}.',
  'a11y.cartao_movido': 'Movendo o cartão {chave} para {coluna}.',
  'a11y.cartoes_visiveis': '{n} cartões na tela.',
  'a11y.cartao_visivel': '1 cartão na tela.',
  'a11y.novo_cartao_em': 'Novo cartão em {coluna}',
  // casca do Nagare sozinho
  'a11y.nao_lidos': 'não lidos',
  'a11y.quadros_achados': '{n} quadros encontrados.',
  'a11y.quadro_achado': '1 quadro encontrado.',
  // detalhe do cartao
  'a11y.sugestoes': '{n} pessoas sugeridas. Setas escolhem, Enter menciona.',
  'a11y.sugestao': '1 pessoa sugerida. Enter menciona.',
  'a11y.comentario_enviado': 'Comentário enviado.',
  // consolidado
  'a11y.contagem': '{n} cartões',
  'a11y.contagem_um': '1 cartão',
  'a11y.contagem_wip': '{n} de {max} cartões no WIP',
  'a11y.wip_cheio': 'WIP cheio',
  // metricas, relatorios e simulador (o bom e o ruim que so a cor dizia)
  'a11y.melhorou': 'melhorou',
  'a11y.piorou': 'piorou',
  'a11y.melhor': 'melhor',
  'a11y.pior': 'pior',
  'a11y.sim': 'sim',
  'a11y.nao': 'não',
  'a11y.filtros_ativos': '{n} ativos',
  'a11y.filtro_ativo': '1 ativo',
  'a11y.opcoes': '{n} opções na lista.',
  'a11y.opcao': '1 opção na lista.',
  'a11y.salvo': 'Salvo.',
  'a11y.item_posicao': '{nome} agora na posição {n} de {total}.',
  'a11y.alvo': 'alvo {valor}',
  'a11y.acao_de': '{acao}: {nome}',
  'a11y.relatorio_atualizado': 'Relatório atualizado: {periodo}.',
  'a11y.atalho': 'Atalho',
  'a11y.o_que_faz': 'O que faz',
  'a11y.copiar_o': 'Copiar {o}',
} as const

type ChaveA11y = keyof typeof ptA11y

export const enA11y: Record<ChaveA11y, string> = {
  'a11y.pular_conteudo': 'Skip to content',
  'a11y.responsavel': 'Assignee: {nome}',
  'a11y.projeto': 'Project {projeto}',
  'a11y.cartao_instrucoes':
    'Enter opens the card. The arrow keys move between cards. When you can move it: M sends it to another column; Alt with the up or down arrow changes its order in the column.',
  'a11y.arrasto_pegou': 'Card {chave} picked up.',
  'a11y.arrasto_sobre': 'Card {chave} over the {coluna} column.',
  'a11y.arrasto_soltou': 'Card {chave} dropped in the {coluna} column.',
  'a11y.arrasto_cancelou': 'Dragging card {chave} was cancelled.',
  'a11y.posicao': 'Card {chave} is now at position {n} of {total}.',
  'a11y.cartao_movido': 'Moving card {chave} to {coluna}.',
  'a11y.cartoes_visiveis': '{n} cards on screen.',
  'a11y.cartao_visivel': '1 card on screen.',
  'a11y.novo_cartao_em': 'New card in {coluna}',
  'a11y.nao_lidos': 'unread',
  'a11y.quadros_achados': '{n} boards found.',
  'a11y.quadro_achado': '1 board found.',
  'a11y.sugestoes': '{n} people suggested. Arrows choose, Enter mentions.',
  'a11y.sugestao': '1 person suggested. Enter mentions.',
  'a11y.comentario_enviado': 'Comment sent.',
  'a11y.contagem': '{n} cards',
  'a11y.contagem_um': '1 card',
  'a11y.contagem_wip': '{n} of {max} cards in WIP',
  'a11y.wip_cheio': 'WIP full',
  'a11y.melhorou': 'improved',
  'a11y.piorou': 'got worse',
  'a11y.melhor': 'better',
  'a11y.pior': 'worse',
  'a11y.sim': 'yes',
  'a11y.nao': 'no',
  'a11y.filtros_ativos': '{n} active',
  'a11y.filtro_ativo': '1 active',
  'a11y.opcoes': '{n} options in the list.',
  'a11y.opcao': '1 option in the list.',
  'a11y.salvo': 'Saved.',
  'a11y.item_posicao': '{nome} is now at position {n} of {total}.',
  'a11y.alvo': 'target {valor}',
  'a11y.acao_de': '{acao}: {nome}',
  'a11y.relatorio_atualizado': 'Report updated: {periodo}.',
  'a11y.atalho': 'Shortcut',
  'a11y.o_que_faz': 'What it does',
  'a11y.copiar_o': 'Copy {o}',
}
