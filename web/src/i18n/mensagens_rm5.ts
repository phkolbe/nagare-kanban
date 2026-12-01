/**
 * Textos do que as Metricas ganharam no NGK-123 (RM-05, 30/11/2026): periodo livre, vazao por
 * dia/semana/mes, linha do SLE na dispersao, mais indicadores, demanda por projeto, mix por tipo
 * de demanda e tipo de cartao e os prazos. Juntos em `mensagens.ts`, com a mesma exigencia: toda
 * chave existe em portugues e em ingles.
 */

export const ptRm5 = {
  'metricas.periodo.custom': 'Intervalo',
  'metricas.de': 'De',
  'metricas.ate': 'Até',
  'metricas.mais_indicadores': 'Mais indicadores',
  'metricas.mais_indicadores_nota':
    'Os outros números que a API calcula para o mesmo período e filtros: tempos de toque e de espera, entrada, fluxo líquido, idade do WIP, bloqueios e a variabilidade da vazão.',
  'metricas.vazao_por': 'Agrupar a vazão por',
  'metricas.vazao.day': 'Dia',
  'metricas.vazao.week': 'Semana',
  'metricas.vazao.month': 'Mês',
  'metricas.sle_linha': 'SLE',
  'metricas.demanda_projeto': 'Demanda por projeto',
  'metricas.demanda_projeto_nota':
    'Por projeto, no período: quantos cartões entraram, quantos foram entregues e quantos estão em andamento agora. Projeto que recebe muito e entrega pouco está acumulando fila.',
  'metricas.entraram': 'Entraram',
  'metricas.em_andamento': 'Em andamento',
  'metricas.entregues_titulo': 'Entregues',
  'metricas.projeto': 'Projeto',
  'metricas.sem_demanda_projeto': 'Nenhum cartão entrou, saiu ou está em andamento no período.',
  'metricas.mix_tipo': 'Tipo de demanda',
  'metricas.mix_tipo_nota':
    'O que foi entregue: demanda de valor (novo), de falha (retrabalho por defeito) e manutenção. Falha alta consome a capacidade que iria para valor.',
  'metricas.mix_area': 'Tipo de cartão',
  'metricas.mix_area_nota': 'O que foi entregue, pelo tipo de cartão do produto.',
  'metricas.prazos_titulo': 'Prazos da data fixa',
  'metricas.prazos_nota':
    'Cartões de classe data fixa entregues no período: quantos chegaram até o prazo e quanto atrasaram os que passaram.',
  'metricas.com_prazo': 'Com prazo',
  'metricas.no_prazo': 'No prazo',
  'metricas.atrasados': 'Atrasados',
  'metricas.atraso_medio': 'Atraso médio',
  'metricas.pior_atraso': 'Pior atraso',
  'metricas.sem_prazos': 'Nenhuma entrega de data fixa no período.',
}

export type ChaveRm5 = keyof typeof ptRm5

export const enRm5: Record<ChaveRm5, string> = {
  'metricas.periodo.custom': 'Custom',
  'metricas.de': 'From',
  'metricas.ate': 'To',
  'metricas.mais_indicadores': 'More indicators',
  'metricas.mais_indicadores_nota':
    'The other figures the API works out for the same period and filters: touch and wait time, arrivals, net flow, WIP age, blockers and throughput variability.',
  'metricas.vazao_por': 'Group throughput by',
  'metricas.vazao.day': 'Day',
  'metricas.vazao.week': 'Week',
  'metricas.vazao.month': 'Month',
  'metricas.sle_linha': 'SLE',
  'metricas.demanda_projeto': 'Demand by project',
  'metricas.demanda_projeto_nota':
    'Per project, in the period: how many cards arrived, how many were delivered and how many are in progress now. A project that takes in a lot and delivers little is piling up a queue.',
  'metricas.entraram': 'Arrived',
  'metricas.em_andamento': 'In progress',
  'metricas.entregues_titulo': 'Delivered',
  'metricas.projeto': 'Project',
  'metricas.sem_demanda_projeto': 'No card arrived, left or is in progress in the period.',
  'metricas.mix_tipo': 'Demand type',
  'metricas.mix_tipo_nota':
    'What was delivered: value demand (new), failure demand (rework caused by a defect) and maintenance. High failure eats the capacity meant for value.',
  'metricas.mix_area': 'Card type',
  'metricas.mix_area_nota': "What was delivered, by the product's card type.",
  'metricas.prazos_titulo': 'Fixed-date deadlines',
  'metricas.prazos_nota':
    'Fixed-date cards delivered in the period: how many made the deadline and how late the others were.',
  'metricas.com_prazo': 'With a deadline',
  'metricas.no_prazo': 'On time',
  'metricas.atrasados': 'Late',
  'metricas.atraso_medio': 'Average lateness',
  'metricas.pior_atraso': 'Worst lateness',
  'metricas.sem_prazos': 'No fixed-date delivery in the period.',
}
