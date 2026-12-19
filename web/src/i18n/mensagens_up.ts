/**
 * Textos do custo do atraso, da triagem pelo CD3 e do descarte com motivo (NGK-150,
 * decisoes-nagare §26, UP1–UP9). Juntos em `mensagens.ts`, com a mesma exigencia: toda chave
 * existe em portugues e em ingles.
 */

export const ptUp = {
  'flag.cost_of_delay': 'Custo do atraso e descarte',
  'flag.cost_of_delay.dica':
    'Custo do atraso nas opções do upstream, em ordem de CD3 (custo do atraso ÷ duração) no quadro e no painel Triagem, e descarte com motivo, com as taxas de descarte e de aborto nas métricas.',
  'admin.upstream': 'Upstream',
  'custo.flag_desligada': 'O custo do atraso não está no plano ou foi desligado nas flags.',

  // no cartao (UP1)
  'custo.titulo': 'Custo do atraso',
  'custo.valor': 'Valor para o cliente',
  'custo.valor.low': 'Baixo',
  'custo.valor.medium': 'Médio',
  'custo.valor.high': 'Alto',
  'custo.valor.very_high': 'Muito alto',
  'custo.urgencia': 'Urgência',
  'custo.urgencia.can_wait': 'Pode esperar',
  'custo.urgencia.decays': 'Perde valor aos poucos',
  'custo.urgencia.fixed_date': 'Data marcada',
  'custo.urgencia.now': 'Já está custando',
  'custo.semanal': 'Quanto se perde por semana de atraso (R$)',
  'custo.ajuda': 'Com o custo e o tamanho, o cartão ganha o CD3 e entra na ordem da Triagem.',
  'custo.falta_tamanho': 'Falta o tamanho para calcular o CD3.',
  'custo.falta_custo': 'Falta o custo do atraso para calcular o CD3.',
  'custo.falta_tamanho_curto': 'falta tamanho',
  'custo.falta_custo_curto': 'falta custo',
  'custo.leitura_historico':
    'CD3 {cd3} ({posicao}º na Triagem): custo {custo} por semana ÷ {dias} dias, a mediana do lead time deste tamanho no quadro.',
  'custo.leitura_tabela':
    'CD3 {cd3} ({posicao}º na Triagem): custo {custo} por semana ÷ {dias} dias, da tabela do produto (o quadro ainda tem pouco histórico deste tamanho).',
  'custo.selo': 'CD3 {cd3}',
  'custo.selo_sem': 'CD3 ?',
  'custo.selo_dica': 'CD3 {cd3}: {posicao}º do upstream; duração de {dias} dias.',

  // a configuracao (UP1, UP2)
  'custo.config.titulo': 'Custo do atraso',
  'custo.config.descricao':
    'O CD3 é o custo do atraso por semana dividido pela duração em semanas. A duração vem do tamanho do cartão: a mediana do lead time do quadro para aquele tamanho; sem histórico suficiente (menos de cinco entregues no último ano), a tabela abaixo.',
  'custo.config.modo': 'Como se informa o custo',
  'custo.modo.scale': 'Escala simples',
  'custo.modo.money': 'R$ por semana',
  'custo.modo.scale.dica': 'Cada cartão escolhe o valor para o cliente e a urgência; o Nagare faz a conta em pontos.',
  'custo.modo.money.dica': 'Cada cartão informa quanto se perde por semana de atraso, em reais.',
  'custo.config.dias': 'Dias por tamanho, enquanto o quadro tem pouco histórico:',
  'custo.config.dias_do': 'Dias do tamanho {tamanho}',
  'custo.config.padrao': 'Voltar ao padrão',
  'custo.config.dias_invalidos': 'Cada tamanho precisa de mais de 0 e até 3650 dias.',

  // os motivos (UP4)
  'descarte.motivos.titulo': 'Motivos de descarte',
  'descarte.motivos.descricao':
    'Os motivos para tirar um cartão do quadro: descartado antes do compromisso, abortado depois. Um motivo que algum cartão já tem é arquivado, não excluído.',
  'descarte.motivos.padrao': 'O produto usa a lista padrão; a primeira mudança a torna sua.',
  'descarte.motivos.nome': 'Nome do motivo',
  'descarte.motivos.novo': 'Novo motivo',
  'descarte.motivo.no_value': 'Sem valor suficiente',
  'descarte.motivo.duplicate': 'Duplicada',
  'descarte.motivo.solved_elsewhere': 'Resolvida de outro jeito',
  'descarte.motivo.too_costly': 'Custo alto demais',
  'descarte.motivo.missed_window': 'Prazo perdido',
  'descarte.motivo.other': 'Outro',

  // descartar e abortar (UP5)
  'descarte.discarded.botao': 'Descartar',
  'descarte.discarded.titulo': 'Descartar {chave}',
  'descarte.discarded.texto':
    'Descartar uma opção antes do compromisso é decisão boa e barata. O cartão sai do quadro, guarda o motivo e entra na taxa de descarte. Dá para desfazer desarquivando.',
  'descarte.discarded.ok': 'Cartão descartado.',
  'descarte.aborted.botao': 'Abortar',
  'descarte.aborted.titulo': 'Abortar {chave}',
  'descarte.aborted.texto':
    'O cartão já passou do compromisso: sair agora é aborto. Ele sai do quadro, guarda o motivo e entra na taxa de aborto. Dá para desfazer desarquivando.',
  'descarte.aborted.aviso': 'Aborto custa caro: o trabalho já feito se perde. O motivo ajuda a evitar o próximo.',
  'descarte.aborted.ok': 'Cartão abortado.',
  'descarte.motivo': 'Motivo',
  'descarte.escolha': 'Escolha o motivo',
  'descarte.nota': 'Observação (opcional)',
  'descarte.nota_obrigatoria': 'Diga o motivo em poucas palavras',
  'descarte.saida.discarded': 'Descartado',
  'descarte.saida.aborted': 'Abortado',
  'historico.discarded': 'Descartado — {motivo}',
  'historico.aborted': 'Abortado — {motivo}',
  'historico.discarded_com_nota': 'Descartado — {motivo}: {nota}',
  'historico.aborted_com_nota': 'Abortado — {motivo}: {nota}',

  // a triagem (UP3)
  'triagem.titulo': 'Triagem do upstream',
  'triagem.botao': 'Triagem',
  'triagem.dica': 'As opções do upstream em ordem de CD3, para a reunião de reposição.',
  'triagem.descricao_escala':
    'CD3 = custo do atraso por semana (valor × urgência, em pontos) ÷ duração em semanas. Primeiro o que mais custa esperar por semana de trabalho.',
  'triagem.descricao_dinheiro':
    'CD3 = custo do atraso por semana (R$) ÷ duração em semanas. Primeiro o que mais custa esperar por semana de trabalho.',
  'triagem.vazio': 'Nenhuma opção aberta no upstream.',
  'triagem.col.cartao': 'Cartão',
  'triagem.col.coluna': 'Coluna',
  'triagem.col.tamanho': 'Tamanho',
  'triagem.col.custo_pontos': 'Custo/semana (pontos)',
  'triagem.col.custo_dinheiro': 'Custo/semana (R$)',
  'triagem.col.duracao': 'Duração (dias)',
  'triagem.duracoes': 'Duração por tamanho:',
  'triagem.duracao_historico': '{tamanho} {dias} d (mediana de {n})',
  'triagem.duracao_tabela': '{tamanho} {dias} d (tabela)',
  'triagem.ordenar': 'Upstream por CD3',
  'triagem.ordenar_dica': 'Mostra as colunas do upstream na ordem do CD3, só na tela; a ordem gravada não muda.',

  // as metricas (UP7, UP8)
  'mt.painel.descarte': 'Descarte e aborto',
  'mt.ajuda.descarte.mostra': 'Quantas opções do upstream foram descartadas com motivo e quantos cartões foram abortados depois do compromisso.',
  'mt.ajuda.descarte.ler':
    'Taxa de descarte é descartados ÷ (descartados + comprometidos): mostra que o time escolhe. Taxa de aborto é abortados ÷ (abortados + entregues): quanto mais baixa, melhor.',
  'mt.ajuda.descarte.fazer':
    'Descarte cedo, no upstream, o que não vale a pena; se o aborto sobe, veja os motivos e refine melhor antes do compromisso.',
  'metricas.descarte_taxa': 'Taxa de descarte (upstream)',
  'metricas.descarte_conta': '{descartados} descartados · {comprometidos} comprometidos',
  'metricas.aborto_taxa': 'Taxa de aborto (depois do compromisso)',
  'metricas.aborto_conta': '{abortados} abortados · {entregues} entregues',
  'metricas.descarte_motivos': 'Motivos',
  'metricas.descarte_pouca_amostra': 'Poucas opções decididas no período: leia como indício, não como tendência.',
  'metricas.descarte_vazio': 'Nenhum cartão saiu do quadro com motivo neste período.',
  'metricas.descarte_cartoes': 'Cartões que saíram',
  'metricas.descarte_saida': 'Saída',
  'metricas.descarte_motivo': 'Motivo',
  'metricas.descarte_quando': 'Quando',

  // os erros da API (pelo codigo)
  'erro.discard_note_required': 'Com o motivo "Outro", diga o motivo em poucas palavras.',
  'erro.invalid_discard_reason': 'Este motivo não está na lista do produto.',
  'erro.card_delivered': 'Cartão entregue não se descarta: arquive.',
  'erro.discard_reason_name_taken': 'Já existe um motivo com esse nome.',
  'erro.discard_reason_in_use': 'Há cartões que saíram com esse motivo. Arquive em vez de excluir.',
  'erro.discard_reason_last_active': 'O produto precisa de pelo menos um motivo em uso.',
  'erro.discard_reason_name_required': 'Dê um nome ao motivo.',
  'erro.invalid_size_days': 'Os dias vão de XS a XL, cada um acima de 0 e até 3650.',
} as const

export type ChaveUp = keyof typeof ptUp

export const enUp: Record<ChaveUp, string> = {
  'flag.cost_of_delay': 'Cost of delay and discard',
  'flag.cost_of_delay.dica':
    'Cost of delay on the upstream options, ranked by CD3 (cost of delay ÷ duration) on the board and in the Triage panel, and discard with a reason, with the discard and abort rates in the metrics.',
  'admin.upstream': 'Upstream',
  'custo.flag_desligada': 'Cost of delay is not in the plan or was switched off in the flags.',

  'custo.titulo': 'Cost of delay',
  'custo.valor': 'Value for the customer',
  'custo.valor.low': 'Low',
  'custo.valor.medium': 'Medium',
  'custo.valor.high': 'High',
  'custo.valor.very_high': 'Very high',
  'custo.urgencia': 'Urgency',
  'custo.urgencia.can_wait': 'Can wait',
  'custo.urgencia.decays': 'Loses value over time',
  'custo.urgencia.fixed_date': 'Fixed date',
  'custo.urgencia.now': 'Already costing',
  'custo.semanal': 'Lost per week of delay (money)',
  'custo.ajuda': 'With a cost and a size, the card gets its CD3 and joins the Triage ranking.',
  'custo.falta_tamanho': 'The size is missing to work out the CD3.',
  'custo.falta_custo': 'The cost of delay is missing to work out the CD3.',
  'custo.falta_tamanho_curto': 'no size',
  'custo.falta_custo_curto': 'no cost',
  'custo.leitura_historico':
    'CD3 {cd3} (#{posicao} in Triage): cost {custo} a week ÷ {dias} days, the board’s median lead time for this size.',
  'custo.leitura_tabela':
    'CD3 {cd3} (#{posicao} in Triage): cost {custo} a week ÷ {dias} days, from the product’s table (the board has little history for this size yet).',
  'custo.selo': 'CD3 {cd3}',
  'custo.selo_sem': 'CD3 ?',
  'custo.selo_dica': 'CD3 {cd3}: #{posicao} upstream; duration {dias} days.',

  'custo.config.titulo': 'Cost of delay',
  'custo.config.descricao':
    'CD3 is the cost of delay per week divided by the duration in weeks. The duration comes from the card’s size: the board’s median lead time for that size; without enough history (fewer than five delivered in the last year), the table below.',
  'custo.config.modo': 'How the cost is entered',
  'custo.modo.scale': 'Simple scale',
  'custo.modo.money': 'Money per week',
  'custo.modo.scale.dica': 'Each card picks the value for the customer and the urgency; the Nagare does the maths in points.',
  'custo.modo.money.dica': 'Each card says how much is lost per week of delay, in money.',
  'custo.config.dias': 'Days per size, while the board has little history:',
  'custo.config.dias_do': 'Days for size {tamanho}',
  'custo.config.padrao': 'Back to the default',
  'custo.config.dias_invalidos': 'Each size needs more than 0 and up to 3650 days.',

  'descarte.motivos.titulo': 'Discard reasons',
  'descarte.motivos.descricao':
    'The reasons to take a card off the board: discarded before the commitment point, aborted after it. A reason some card already has is archived, not deleted.',
  'descarte.motivos.padrao': 'The product uses the default list; the first change makes it its own.',
  'descarte.motivos.nome': 'Reason name',
  'descarte.motivos.novo': 'New reason',
  'descarte.motivo.no_value': 'Not enough value',
  'descarte.motivo.duplicate': 'Duplicate',
  'descarte.motivo.solved_elsewhere': 'Solved another way',
  'descarte.motivo.too_costly': 'Costs too much',
  'descarte.motivo.missed_window': 'Missed the window',
  'descarte.motivo.other': 'Other',

  'descarte.discarded.botao': 'Discard',
  'descarte.discarded.titulo': 'Discard {chave}',
  'descarte.discarded.texto':
    'Discarding an option before the commitment point is a good, cheap decision. The card leaves the board, keeps the reason and counts in the discard rate. Restore it to undo.',
  'descarte.discarded.ok': 'Card discarded.',
  'descarte.aborted.botao': 'Abort',
  'descarte.aborted.titulo': 'Abort {chave}',
  'descarte.aborted.texto':
    'The card is past the commitment point: leaving now is an abort. It leaves the board, keeps the reason and counts in the abort rate. Restore it to undo.',
  'descarte.aborted.aviso': 'An abort is expensive: the work done is lost. The reason helps avoid the next one.',
  'descarte.aborted.ok': 'Card aborted.',
  'descarte.motivo': 'Reason',
  'descarte.escolha': 'Choose the reason',
  'descarte.nota': 'Note (optional)',
  'descarte.nota_obrigatoria': 'Say why in a few words',
  'descarte.saida.discarded': 'Discarded',
  'descarte.saida.aborted': 'Aborted',
  'historico.discarded': 'Discarded — {motivo}',
  'historico.aborted': 'Aborted — {motivo}',
  'historico.discarded_com_nota': 'Discarded — {motivo}: {nota}',
  'historico.aborted_com_nota': 'Aborted — {motivo}: {nota}',

  'triagem.titulo': 'Upstream triage',
  'triagem.botao': 'Triage',
  'triagem.dica': 'The upstream options ranked by CD3, for the replenishment meeting.',
  'triagem.descricao_escala':
    'CD3 = cost of delay per week (value × urgency, in points) ÷ duration in weeks. First what costs most to wait for, per week of work.',
  'triagem.descricao_dinheiro':
    'CD3 = cost of delay per week (money) ÷ duration in weeks. First what costs most to wait for, per week of work.',
  'triagem.vazio': 'No open option upstream.',
  'triagem.col.cartao': 'Card',
  'triagem.col.coluna': 'Column',
  'triagem.col.tamanho': 'Size',
  'triagem.col.custo_pontos': 'Cost/week (points)',
  'triagem.col.custo_dinheiro': 'Cost/week (money)',
  'triagem.col.duracao': 'Duration (days)',
  'triagem.duracoes': 'Duration per size:',
  'triagem.duracao_historico': '{tamanho} {dias} d (median of {n})',
  'triagem.duracao_tabela': '{tamanho} {dias} d (table)',
  'triagem.ordenar': 'Upstream by CD3',
  'triagem.ordenar_dica': 'Shows the upstream columns in CD3 order, on screen only; the saved order does not change.',

  'mt.painel.descarte': 'Discard and abort',
  'mt.ajuda.descarte.mostra': 'How many upstream options were discarded with a reason and how many cards were aborted after the commitment point.',
  'mt.ajuda.descarte.ler':
    'The discard rate is discarded ÷ (discarded + committed): it shows the team chooses. The abort rate is aborted ÷ (aborted + delivered): the lower, the better.',
  'mt.ajuda.descarte.fazer':
    'Discard early, upstream, what is not worth it; if aborts go up, read the reasons and refine better before the commitment point.',
  'metricas.descarte_taxa': 'Discard rate (upstream)',
  'metricas.descarte_conta': '{descartados} discarded · {comprometidos} committed',
  'metricas.aborto_taxa': 'Abort rate (after commitment)',
  'metricas.aborto_conta': '{abortados} aborted · {entregues} delivered',
  'metricas.descarte_motivos': 'Reasons',
  'metricas.descarte_pouca_amostra': 'Few options decided in the period: read it as a hint, not a trend.',
  'metricas.descarte_vazio': 'No card left the board with a reason in this period.',
  'metricas.descarte_cartoes': 'Cards that left',
  'metricas.descarte_saida': 'Exit',
  'metricas.descarte_motivo': 'Reason',
  'metricas.descarte_quando': 'When',

  'erro.discard_note_required': 'With the reason "Other", say why in a few words.',
  'erro.invalid_discard_reason': 'This reason is not in the product’s list.',
  'erro.card_delivered': 'A delivered card is not discarded: archive it.',
  'erro.discard_reason_name_taken': 'There is already a reason with this name.',
  'erro.discard_reason_in_use': 'Some cards left with this reason. Archive it instead of deleting.',
  'erro.discard_reason_last_active': 'The product needs at least one reason in use.',
  'erro.discard_reason_name_required': 'Give the reason a name.',
  'erro.invalid_size_days': 'Days go from XS to XL, each above 0 and up to 3650.',
}
