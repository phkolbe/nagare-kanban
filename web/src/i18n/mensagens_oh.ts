/**
 * Textos do projeto em espera (NGK-245, decisoes-nagare §37, OH1–OH12). Juntos em `mensagens.ts`,
 * com a mesma exigencia: toda chave existe em portugues e em ingles.
 */

export const ptOh = {
  'mover.projeto_em_espera': 'O projeto está em espera: nenhum cartão dele se move. Para mover, volte o projeto para Ativo.',
  'erro.project_on_hold':
    'O projeto está em espera: os cartões dele não se movem nem saem do projeto, e cartão novo só entra no começo do quadro. Volte o projeto para Ativo para seguir.',
  'espera.desde': 'Em espera desde {quando}',
  'espera.sem_data': 'Em espera',
  'espera.varios': '{n} projetos em espera neste quadro',
  'espera.faixa': 'Projetos em espera neste quadro',
  'espera.motivo': 'Motivo da espera',
  'espera.motivo_dica': 'Opcional. Enquanto o projeto estiver em espera, nenhum cartão dele se move; o tempo segue contando.',
  'espera.criar_na_entrada': 'Este projeto está em espera: cartão novo dele só entra em “{coluna}”.',
  'espera.nao_sai': 'O projeto está em espera, por isso o cartão não troca de projeto.',
  'historico.nao_moveu_espera': 'Não moveu para {coluna}: projeto em espera',
}

export const enOh: Record<keyof typeof ptOh, string> = {
  'mover.projeto_em_espera': 'The project is on hold: none of its cards moves. To move it, set the project back to Active.',
  'erro.project_on_hold':
    'The project is on hold: its cards do not move or leave the project, and new cards only enter at the start of the board. Set the project back to Active to go on.',
  'espera.desde': 'On hold since {quando}',
  'espera.sem_data': 'On hold',
  'espera.varios': '{n} projects on hold on this board',
  'espera.faixa': 'Projects on hold on this board',
  'espera.motivo': 'Why it is on hold',
  'espera.motivo_dica': 'Optional. While the project is on hold, none of its cards moves; time keeps counting.',
  'espera.criar_na_entrada': 'This project is on hold: its new cards only enter through “{coluna}”.',
  'espera.nao_sai': 'The project is on hold, so the card cannot change project.',
  'historico.nao_moveu_espera': 'Did not move to {coluna}: project on hold',
}
