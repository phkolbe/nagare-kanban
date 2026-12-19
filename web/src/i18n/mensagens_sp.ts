/**
 * Textos da saude da previsao do projeto (NGK-151, decisoes-nagare §28, SP1–SP9). Juntos em
 * `mensagens.ts`, com a mesma exigencia: toda chave existe em portugues e em ingles.
 */

export const ptSp = {
  'flag.forecast_health': 'Saúde da previsão do projeto',
  'flag.forecast_health.dica':
    'Toda noite, um Monte Carlo de cada projeto com data-alvo: a chance de todos os cartões abertos ficarem prontos até lá, pela vazão das últimas 12 semanas dos quadros do projeto. Um selo verde, amarelo ou vermelho no projeto, e o sino quando fica vermelho.',

  // o selo (SP4)
  'saude.selo': '{chance} · 85% em {data}',
  'saude.selo_sem_data': '{chance}',
  'saude.selo_sem_dados': 'sem vazão',
  'saude.faixa.green': 'No prazo',
  'saude.faixa.yellow': 'Em risco',
  'saude.faixa.red': 'Fora do prazo',
  'saude.faixa.no_data': 'Sem vazão para prever',
  'saude.dica': '{faixa}: {chance} de chance de tudo ficar pronto até {alvo}. Abre a previsão do dia.',
  'saude.dica_sem_dados': 'Os quadros do projeto não entregaram nada nas últimas 12 semanas. Abre a previsão do dia.',

  // a janela (SP4)
  'saude.titulo': 'Saúde da previsão · {chave}',
  'saude.chance': '{chance} de chance de tudo ficar pronto até {alvo}',
  'saude.contexto':
    '{abertos} cartões abertos, pela vazão das últimas 12 semanas dos quadros do projeto. Calculada em {quando}.',
  'saude.contexto_um': '1 cartão aberto, pela vazão das últimas 12 semanas dos quadros do projeto. Calculada em {quando}.',
  'saude.nada_aberto': 'Nenhum cartão aberto: tudo o que o projeto tem já foi entregue.',
  'saude.sem_dados':
    'Os quadros do projeto não entregaram nada nas últimas 12 semanas, então ainda não há vazão para prever. A previsão volta sozinha quando houver entregas.',
  'saude.vazao': 'Vazão por semana (da mais antiga para a mais recente): {valores}',
  'saude.faixas': 'Verde a partir de 85%, amarelo abaixo, vermelho abaixo de 50%. O sino avisa só quando o projeto entra no vermelho.',
  'saude.ainda_nao': 'Ainda não calculada. Ela roda toda noite e quando a data-alvo muda.',
  'saude.recalcular': 'Calcular agora',
  'saude.desligar': 'Desligar neste projeto',
  'saude.desligar_dica': 'Some o selo, a rodada da noite e o aviso no sino deste projeto. Dá para religar depois.',
  'saude.desligada': 'Saúde da previsão desligada.',
  'saude.ligar': 'Ligar',
  'saude.ligar_dica': 'Volta o selo e a previsão de toda noite deste projeto.',

  'erro.forecast_health_off': 'A saúde da previsão está desligada neste projeto.',
  'erro.forecast_health_not_eligible': 'A saúde da previsão precisa de data-alvo e de um projeto ativo ou em descoberta.',
} as const

export type ChaveSp = keyof typeof ptSp

export const enSp: Record<ChaveSp, string> = {
  'flag.forecast_health': 'Project forecast health',
  'flag.forecast_health.dica':
    "Every night, a Monte Carlo of each project with a target date: the chance that all its open cards are done by then, from the last 12 weeks of the project's boards' throughput. A green, yellow or red badge on the project, and the bell when it turns red.",

  'saude.selo': '{chance} · 85% by {data}',
  'saude.selo_sem_data': '{chance}',
  'saude.selo_sem_dados': 'no throughput',
  'saude.faixa.green': 'On track',
  'saude.faixa.yellow': 'At risk',
  'saude.faixa.red': 'Off track',
  'saude.faixa.no_data': 'No throughput to forecast',
  'saude.dica': "{faixa}: {chance} chance that everything is done by {alvo}. Opens the day's forecast.",
  'saude.dica_sem_dados': "The project's boards delivered nothing in the last 12 weeks. Opens the day's forecast.",

  'saude.titulo': 'Forecast health · {chave}',
  'saude.chance': '{chance} chance that everything is done by {alvo}',
  'saude.contexto': "{abertos} open cards, from the last 12 weeks of the project's boards' throughput. Computed on {quando}.",
  'saude.contexto_um': "1 open card, from the last 12 weeks of the project's boards' throughput. Computed on {quando}.",
  'saude.nada_aberto': 'No open cards: everything the project has is delivered.',
  'saude.sem_dados':
    "The project's boards delivered nothing in the last 12 weeks, so there is no throughput to forecast yet. The forecast comes back by itself once there are deliveries.",
  'saude.vazao': 'Throughput per week (oldest to newest): {valores}',
  'saude.faixas': 'Green from 85%, yellow below, red below 50%. The bell tells only when the project turns red.',
  'saude.ainda_nao': 'Not computed yet. It runs every night and when the target date changes.',
  'saude.recalcular': 'Compute now',
  'saude.desligar': 'Switch off for this project',
  'saude.desligar_dica': "Removes this project's badge, night run and bell notice. It can be switched back on.",
  'saude.desligada': 'Forecast health switched off.',
  'saude.ligar': 'Switch on',
  'saude.ligar_dica': "Brings back this project's badge and nightly forecast.",

  'erro.forecast_health_off': 'The forecast health is switched off for this project.',
  'erro.forecast_health_not_eligible': 'The forecast health needs a target date and an active or discovery project.',
}
