/**
 * Textos da F0 da integracao DevOps (NGK-132, 06/12/2026): WIP como sinal (DV4), a politica de
 * WIP do produto (DV5) e a volta como retrabalho registrado (DV6). Juntos em `mensagens.ts`, com
 * a mesma exigencia: toda chave existe em portugues e em ingles.
 */

export const ptF0 = {
  // WIP como sinal
  'mover.acima_do_wip': 'Passa do WIP: o movimento vale e fica sinalizado.',
  'mover.passou_wip': '{chave} entrou acima do WIP de {onde} ({atual}/{max}). Fica sinalizado no cartão, na coluna e no histórico.',
  'mover.passou_wip_grupo': 'grupo {nome}',
  'mover.passou_wip_fluxo': 'fluxo do quadro',
  'cartao.acima_do_wip': 'Entrou acima do WIP; o limite continua estourado',
  'cartao.acima_do_wip_selo': 'WIP+',
  'quadro.coluna_acima_do_wip': 'Acima do WIP: termine algo antes de puxar mais',
  // politica do produto
  'estrutura.politica_wip': 'Política de WIP do produto',
  'estrutura.politica_wip_dica':
    'Vale para todos os quadros do produto. Sinalizar: passar do WIP é permitido e fica marcado no cartão, na coluna, no histórico e no sino. Barrar: o movimento acima do WIP é recusado (o urgente passa pela coluna cheia).',
  'estrutura.politica_wip.signal': 'Sinalizar',
  'estrutura.politica_wip.block': 'Barrar',
  'estrutura.politica_wip_so_admin': 'Só o master e os administradores mudam a política de WIP.',
  // volta como retrabalho
  'estrutura.liberar_volta': 'Liberar volta como retrabalho (devolução com motivo)',
  'estrutura.liberar_volta_dica':
    'Ligado, quem pode mover devolve o cartão para uma coluna anterior com categoria e motivo; o lead time e a idade continuam contando desde o primeiro compromisso. Cartão entregue não volta.',
  'mover.devolucao': 'Devolução: pede categoria e motivo.',
  'mover.para_frente_ou_devolver': 'Para frente, ou de volta como devolução (com motivo). Destinos fora de ordem ficam desabilitados.',
  'mover.entregue_nao_volta': 'Cartão entregue não volta.',
  'devolver.titulo': 'Devolver {chave} para {coluna}',
  'devolver.texto': 'A devolução fica registrada no movimento e entra na taxa de devolução. O lead time e a idade não recomeçam.',
  'devolver.categoria': 'Categoria',
  'devolver.motivo': 'Motivo',
  'devolver.motivo_dica': 'O que precisa ser refeito, para quem vai pegar o cartão de volta.',
  'devolver.confirmar': 'Devolver',
  'devolver.feito': '{chave} devolvido para {coluna}.',
  'devolucao.defect': 'Defeito',
  'devolucao.acceptance_not_met': 'Critério de aceite não atendido',
  'devolucao.requirement_changed': 'Requisito mudou ou faltou',
  'devolucao.technical_impediment': 'Impedimento técnico',
  'devolucao.other': 'Outro',
  'historico.devolucao': 'Devolvido ({categoria}): {motivo}',
  'historico.acima_do_wip': 'Passou do WIP de {onde}',
  // NGK-144: correcao das datas reais do cartao
  'historico.datas_corrigidas': 'Corrigiu as datas ({n}): {motivo}',
  'historico.datas_criacao': 'criação',
  'historico.datas_entrada': 'entrada em {coluna}',
  'historico.wip.column': 'coluna',
  'historico.wip.group': 'grupo',
  'historico.wip.flow': 'fluxo',
  // metricas
  'metricas.devolucao': 'Devoluções',
  'metricas.devolucao_taxa': 'Taxa de devolução',
  'metricas.devolucao_nota':
    'Itens entregues no período que voltaram ao menos uma vez antes da entrega. A devolução não reinicia o lead time nem a idade.',
  'metricas.devolucao_entregues': '{com} de {total} entregues',
  'metricas.devolucao_por_coluna': 'Por coluna de origem',
  'metricas.devolucao_por_motivo': 'Por categoria',
  'metricas.devolucao_vazia': 'Nenhuma devolução no período.',
  'metricas.devolucao_cartoes': 'Cartões devolvidos',
  'metricas.devolucao_vezes': 'Vezes',
  'metricas.devolucao_ultimo': 'Último motivo',
  // erros da API
  'erro.rework_reason_required': 'A devolução pede categoria e motivo.',
  'erro.rework_after_delivery': 'Cartão entregue não volta: abra um cartão novo para o que foi achado.',
  'erro.rework_not_allowed': 'Este quadro não libera a volta como retrabalho.',
  'erro.rework_not_backward': 'Motivo de devolução só vale para um movimento de volta.',
} as const

export type ChaveF0 = keyof typeof ptF0

export const enF0: Record<ChaveF0, string> = {
  'mover.acima_do_wip': 'Over the WIP limit: the move goes through and is signalled.',
  'mover.passou_wip': '{chave} entered over the WIP limit of {onde} ({atual}/{max}). It is flagged on the card, the column and the history.',
  'mover.passou_wip_grupo': 'group {nome}',
  'mover.passou_wip_fluxo': 'the board’s flow',
  'cartao.acima_do_wip': 'Entered over the WIP limit; the limit is still exceeded',
  'cartao.acima_do_wip_selo': 'WIP+',
  'quadro.coluna_acima_do_wip': 'Over the WIP limit: finish something before pulling more',
  'estrutura.politica_wip': 'Product WIP policy',
  'estrutura.politica_wip_dica':
    'Applies to every board of the product. Signal: passing the WIP limit is allowed and flagged on the card, the column, the history and the bell. Block: a move over the WIP limit is refused (an expedite passes a full column).',
  'estrutura.politica_wip.signal': 'Signal',
  'estrutura.politica_wip.block': 'Block',
  'estrutura.politica_wip_so_admin': 'Only the master and administrators change the WIP policy.',
  'estrutura.liberar_volta': 'Allow moving back as rework (with a reason)',
  'estrutura.liberar_volta_dica':
    'On, whoever can move sends a card back to an earlier column with a category and a reason; lead time and age keep counting from the first commitment. A delivered card does not go back.',
  'mover.devolucao': 'Rework: needs a category and a reason.',
  'mover.para_frente_ou_devolver': 'Forward, or back as rework (with a reason). Out-of-order targets are disabled.',
  'mover.entregue_nao_volta': 'A delivered card does not go back.',
  'devolver.titulo': 'Send {chave} back to {coluna}',
  'devolver.texto': 'The rework is recorded on the move and counts in the rework rate. Lead time and age do not restart.',
  'devolver.categoria': 'Category',
  'devolver.motivo': 'Reason',
  'devolver.motivo_dica': 'What has to be redone, for whoever picks the card up again.',
  'devolver.confirmar': 'Send back',
  'devolver.feito': '{chave} sent back to {coluna}.',
  'devolucao.defect': 'Defect',
  'devolucao.acceptance_not_met': 'Acceptance criteria not met',
  'devolucao.requirement_changed': 'Requirement changed or missing',
  'devolucao.technical_impediment': 'Technical impediment',
  'devolucao.other': 'Other',
  'historico.devolucao': 'Sent back ({categoria}): {motivo}',
  'historico.acima_do_wip': 'Passed the WIP limit of {onde}',
  'historico.datas_corrigidas': 'Corrected the dates ({n}): {motivo}',
  'historico.datas_criacao': 'creation',
  'historico.datas_entrada': 'entry into {coluna}',
  'historico.wip.column': 'column',
  'historico.wip.group': 'group',
  'historico.wip.flow': 'flow',
  'metricas.devolucao': 'Rework',
  'metricas.devolucao_taxa': 'Rework rate',
  'metricas.devolucao_nota':
    'Items delivered in the period that were sent back at least once before delivery. A rework restarts neither lead time nor age.',
  'metricas.devolucao_entregues': '{com} of {total} delivered',
  'metricas.devolucao_por_coluna': 'By column it left',
  'metricas.devolucao_por_motivo': 'By category',
  'metricas.devolucao_vazia': 'No rework in the period.',
  'metricas.devolucao_cartoes': 'Cards sent back',
  'metricas.devolucao_vezes': 'Times',
  'metricas.devolucao_ultimo': 'Last reason',
  'erro.rework_reason_required': 'Sending a card back needs a category and a reason.',
  'erro.rework_after_delivery': 'A delivered card does not go back: open a new card for what was found.',
  'erro.rework_not_allowed': 'This board does not allow moving back as rework.',
  'erro.rework_not_backward': 'A rework reason only goes with a move back.',
}
