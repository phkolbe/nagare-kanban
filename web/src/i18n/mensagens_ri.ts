/**
 * Textos do relatorio de impacto em Reports (REP-19, NGK-206, decisoes-nagare §29, RI1–RI8).
 * Juntos em `mensagens.ts`, com a mesma exigencia: toda chave existe em portugues e em ingles.
 */

export const ptRi = {
  // a escolha dos quadros (RI1)
  'impacto.quadros': 'Quadros',
  'impacto.escolha_quadros': 'Escolha os quadros',
  'impacto.n_quadros': '{n} quadros',
  'impacto.limite_quadros': 'Até {maximo} quadros num relatório.',
  'impacto.nenhum_quadro': 'Nenhum quadro ativo neste produto.',

  // a data da mudança
  'impacto.mudanca': 'Mudança em',
  'impacto.dica_mudanca': 'Opcional: compara a vazão antes e depois deste dia. Precisa cair dentro do período.',
  'impacto.mudanca_fora': 'A data da mudança precisa cair dentro do período.',
  'impacto.limpar_mudanca': 'Tirar a data da mudança',

  // o avançado (RI4)
  'impacto.avancado': 'Avançado',
  'impacto.limite_lote': 'Limite de lote',
  'impacto.dica_limite_lote':
    'Quantos movimentos no mesmo minuto marcam uma carga em lote: as entregas desse minuto ficam de fora, porque as datas dizem quando a carga rodou, não quando o trabalho aconteceu. 0 desliga o filtro. Vazio: 10.',
  'impacto.limite_invalido': 'Um número inteiro de 0 a 10000.',
  'impacto.aplicar': 'Aplicar',

  // o rascunho de caso (RI3, RI7)
  'impacto.criar_caso': 'Criar rascunho de caso',
  'impacto.dica_criar_caso':
    'Um caso público a partir deste relatório: os mesmos quadros, período, data da mudança e limite de lote. Os números só congelam quando o caso for publicado.',
  'impacto.caso_titulo': 'Rascunho de caso',
  'impacto.caso_explicacao':
    'No caso público, cada quadro aparece pelo rótulo que você escrever aqui, nunca pelo nome. Nomes de cartão e de pessoa nunca saem.',
  'impacto.caso_nome': 'Título do caso',
  'impacto.caso_rotulo': 'Rótulo público de “{quadro}”',
  'impacto.caso_periodo': 'Período: {periodo}',
  'impacto.caso_criar': 'Criar rascunho',
  'impacto.caso_criando': 'Criando…',
  'impacto.caso_falta': 'Escreva o título e o rótulo de cada quadro.',
  'impacto.caso_criado':
    'Rascunho “{titulo}” criado. O texto, a citação, a prévia e a publicação seguem pelo assistente de IA (MCP do Nagare) até a tela dos casos chegar.',

  // o cabeçalho do documento
  'relatorios.mudanca_em': 'mudança em {data}',

  // erros da API
  'erro.report_bad_bulk_threshold': 'O limite de lote é um número inteiro de 0 a 10000.',
  'erro.invalid_change_date': 'A data da mudança precisa cair dentro do período.',
  'erro.invalid_period': 'O período precisa começar antes de terminar, e não no futuro.',
  'erro.too_many_boards': 'Até 20 quadros num relatório.',
  'erro.report_board_required': 'Escolha ao menos um quadro.',
  'erro.report_not_schedulable': 'Este relatório é emitido à mão: não pode ser agendado.',
  'erro.case_slug_taken': 'Outro caso já usa este endereço.',
} as const

export const enRi: Record<keyof typeof ptRi, string> = {
  'impacto.quadros': 'Boards',
  'impacto.escolha_quadros': 'Choose the boards',
  'impacto.n_quadros': '{n} boards',
  'impacto.limite_quadros': 'Up to {maximo} boards in one report.',
  'impacto.nenhum_quadro': 'No active board in this product.',

  'impacto.mudanca': 'Change on',
  'impacto.dica_mudanca': 'Optional: compares the throughput before and after this day. It must fall inside the period.',
  'impacto.mudanca_fora': 'The change date must fall inside the period.',
  'impacto.limpar_mudanca': 'Remove the change date',

  'impacto.avancado': 'Advanced',
  'impacto.limite_lote': 'Load limit',
  'impacto.dica_limite_lote':
    'How many movements in the same minute mark a bulk load: the deliveries of that minute are left out, because their dates say when the load ran, not when the work happened. 0 turns the filter off. Empty: 10.',
  'impacto.limite_invalido': 'A whole number from 0 to 10000.',
  'impacto.aplicar': 'Apply',

  'impacto.criar_caso': 'Create case draft',
  'impacto.dica_criar_caso':
    'A public case from this report: the same boards, period, change date and load limit. The numbers only freeze when the case is published.',
  'impacto.caso_titulo': 'Case draft',
  'impacto.caso_explicacao':
    'In the public case, each board shows by the label you write here, never by its name. Card and people names never come out.',
  'impacto.caso_nome': 'Case title',
  'impacto.caso_rotulo': 'Public label of “{quadro}”',
  'impacto.caso_periodo': 'Period: {periodo}',
  'impacto.caso_criar': 'Create draft',
  'impacto.caso_criando': 'Creating…',
  'impacto.caso_falta': 'Write the title and the label of each board.',
  'impacto.caso_criado':
    'Draft “{titulo}” created. The text, the quote, the preview and publishing go on through the AI assistant (the Nagare MCP) until the cases screen arrives.',

  'relatorios.mudanca_em': 'change on {data}',

  'erro.report_bad_bulk_threshold': 'The load limit is a whole number from 0 to 10000.',
  'erro.invalid_change_date': 'The change date must fall inside the period.',
  'erro.invalid_period': 'The period must start before it ends, and not in the future.',
  'erro.too_many_boards': 'Up to 20 boards in one report.',
  'erro.report_board_required': 'Choose at least one board.',
  'erro.report_not_schedulable': 'This report is issued by hand: it cannot be scheduled.',
  'erro.case_slug_taken': 'Another case already uses this address.',
}
