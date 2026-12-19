/**
 * Textos das politicas explicitas por coluna (NGK-159, decisoes-nagare §27, PE1–PE5). Juntos
 * em `mensagens.ts`, com a mesma exigencia: toda chave existe em portugues e em ingles.
 */

export const ptPe = {
  'flag.explicit_policies': 'Políticas explícitas por coluna',
  'flag.explicit_policies.dica':
    'Até 5 critérios de saída por coluna, num ⓘ discreto no cabeçalho e marcados na confirmação de mover, sem travar. Sair sem marcar tudo vira exceção de política no histórico do cartão e no REP-13. Cada quadro liga a sua.',

  // a estrutura do quadro (PE1, PE2, PE5)
  'politica.secao': 'Políticas das colunas',
  'politica.ligar': 'Usar critérios de saída nas colunas',
  'politica.ligar_dica':
    'Cada coluna diz o que precisa estar feito para o cartão sair dela. Ao mover, os critérios aparecem para marcar, sem travar; sair sem marcar tudo fica registrado como exceção de política.',
  'politica.limite': 'Até {max} critérios por coluna, em frases curtas. Coluna sem critérios não pede nada a mais.',
  'politica.coluna_sem': 'Sem critérios',
  'politica.novo': '+ Critério',
  'politica.exemplo': 'Ex.: testes passando',
  'politica.usar_sugestao': 'Usar a sugestão',
  'politica.usar_sugestao_dica': 'Preenche com: {criterios}. Depois é só editar ou apagar.',
  'politica.criterio_rotulo': 'Critério {n} de {coluna}',
  'politica.remover': 'Remover o critério {n} de {coluna}',

  // no quadro (PE4)
  'politica.icone': 'Política de {coluna}',
  'politica.para_sair': 'Para sair de {coluna}',

  // ao mover (PE3)
  'politica.marque': 'Para sair de {coluna}:',
  'politica.mover_mesmo': 'Mover assim mesmo',
  'politica.excecao_aviso': 'Sem marcar tudo, fica registrado como exceção de política.',
  'politica.excecao_feita': '{chave} saiu de {coluna} com exceção de política ({n} sem marcar).',
  'historico.policy_exception': 'Saiu de {coluna} sem: {criterios}',

  'erro.too_many_exit_criteria': 'Cada coluna tem no máximo 5 critérios de saída.',
  'erro.exit_criterion_too_long': 'Cada critério de saída tem no máximo 120 caracteres.',
} as const

export type ChavePe = keyof typeof ptPe

export const enPe: Record<ChavePe, string> = {
  'flag.explicit_policies': 'Explicit policies per column',
  'flag.explicit_policies.dica':
    'Up to 5 exit criteria per column, behind a discreet ⓘ on the header and ticked in the move confirmation, without blocking. Leaving without ticking them all is a policy exception in the card’s history and in REP-13. Each board switches it on.',

  'politica.secao': 'Column policies',
  'politica.ligar': 'Use exit criteria on the columns',
  'politica.ligar_dica':
    'Each column says what must be done for a card to leave it. When moving, the criteria show up to tick, without blocking; leaving without ticking them all is recorded as a policy exception.',
  'politica.limite': 'Up to {max} criteria per column, in short sentences. A column without criteria asks nothing more.',
  'politica.coluna_sem': 'No criteria',
  'politica.novo': '+ Criterion',
  'politica.exemplo': 'E.g. tests passing',
  'politica.usar_sugestao': 'Use the suggestion',
  'politica.usar_sugestao_dica': 'Fills in: {criterios}. Then edit or delete as you like.',
  'politica.criterio_rotulo': 'Criterion {n} of {coluna}',
  'politica.remover': 'Remove criterion {n} of {coluna}',

  'politica.icone': '{coluna} policy',
  'politica.para_sair': 'To leave {coluna}',

  'politica.marque': 'To leave {coluna}:',
  'politica.mover_mesmo': 'Move anyway',
  'politica.excecao_aviso': 'Without ticking them all, it is recorded as a policy exception.',
  'politica.excecao_feita': '{chave} left {coluna} with a policy exception ({n} unticked).',
  'historico.policy_exception': 'Left {coluna} without: {criterios}',

  'erro.too_many_exit_criteria': 'A column has at most 5 exit criteria.',
  'erro.exit_criterion_too_long': 'An exit criterion has at most 120 characters.',
}
