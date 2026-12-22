/**
 * Textos da navegacao da pagina de Metricas (NGK-142, RM-28, MT1–MT15, 09/12/2026): os oito
 * assuntos, o nome de cada painel, as seis perguntas do topo, os alertas, o indice, "Meus
 * paineis" e o "Como ler este grafico" (o que mostra, como ler e o que fazer quando aponta
 * problema) de cada painel. Juntos em `mensagens.ts`, com a mesma exigencia: toda chave existe
 * em portugues e em ingles.
 */

export const ptMt = {
  // assuntos
  'mt.assunto.indicadores': 'Indicadores',
  'mt.assunto.fluxo': 'Fluxo',
  'mt.assunto.tempo': 'Tempo e previsão',
  'mt.assunto.entrega': 'Entrega',
  'mt.assunto.demanda': 'Demanda',
  'mt.assunto.riscos': 'Riscos',
  'mt.assunto.pessoas': 'Pessoas',
  'mt.assunto.maturidade': 'Maturidade',
  // paineis
  'mt.painel.principais': 'Indicadores principais',
  'mt.painel.mais-indicadores': 'Mais indicadores',
  'mt.painel.cfd': 'Fluxo cumulativo (CFD)',
  'mt.painel.little': 'Lei de Little',
  'mt.painel.idade': 'Idade do WIP',
  'mt.painel.eficiencia': 'Eficiência e onde acumula',
  'mt.painel.dispersao': 'Dispersão do lead time',
  'mt.painel.distribuicao': 'Distribuição do lead time',
  'mt.painel.previsao': 'Previsão Monte Carlo',
  'mt.painel.vazao': 'Vazão',
  'mt.painel.dora': 'Entrega e DORA',
  'mt.painel.mix': 'Mix da demanda e prazos',
  'mt.painel.demanda-projeto': 'Demanda por projeto',
  'mt.painel.bloqueios': 'Bloqueios',
  'mt.painel.devolucao': 'Devolução',
  'mt.painel.seguranca': 'SLA de segurança',
  'mt.painel.pessoas': 'Pessoas, projetos e clientes',
  'mt.painel.kmm': 'Maturidade Kanban (KMM)',
  // indice, assuntos e ferramentas de cada painel
  'mt.indice': 'Assuntos',
  'mt.indice_dica': 'Ir a um assunto ou painel da página',
  'mt.meus_paineis': 'Meus painéis',
  'mt.meus_paineis_vazio': 'Fixe um painel pelo alfinete dele para ele aparecer aqui, em qualquer aparelho.',
  'mt.tem_alerta': 'tem alerta',
  'mt.recolher_assunto': 'Recolher {assunto}',
  'mt.abrir_assunto': 'Abrir {assunto}',
  'mt.recolhido': '{n} painéis recolhidos. Abra o assunto para ver.',
  'mt.como_ler': 'Como ler este gráfico',
  'mt.como_ler.mostra': 'O que mostra',
  'mt.como_ler.ler': 'Como ler',
  'mt.como_ler.fazer': 'Quando aponta problema',
  'mt.copiar_link': 'Copiar o link deste painel, com os filtros',
  'mt.link_copiado': 'Link copiado: {url}',
  'mt.link_nao_copiado': 'Não deu para copiar. O link é: {url}',
  'mt.fixar': 'Fixar em Meus painéis',
  'mt.desafixar': 'Tirar de Meus painéis',
  'mt.fora_do_plano': 'fora do plano',
  // as seis perguntas
  'mt.perguntas': 'O fluxo em seis perguntas',
  'mt.pergunta_ir': 'Ir para {assunto}',
  'mt.p.tempo': 'Quanto tempo leva?',
  'mt.p.tempo.pe': '85% das entregas',
  'mt.p.tempo.sle': '85% das entregas · SLE {sle}',
  'mt.p.ritmo': 'Estamos no ritmo?',
  'mt.p.ritmo.pe': 'entregas por semana',
  'mt.p.trava': 'Onde trava?',
  'mt.p.trava.pe': '{dias} por cartão · {pct}% do lead time',
  'mt.p.trava.bloqueio': 'Bloqueio: {categoria} ({pct}%)',
  'mt.p.trava.sem_bloqueio': 'Sem bloqueio no período',
  'mt.p.entra': 'O que entra?',
  'mt.p.entra.valor': '{chegam} × {saem}',
  'mt.p.entra.pe': 'chegam × saem por semana',
  'mt.p.entra.saldo': 'saldo {saldo} no período',
  'mt.p.termina': 'Quando termina?',
  'mt.p.termina.pe': '{n} em andamento, a 85%',
  'mt.p.termina.vazio': 'Nada em andamento',
  'mt.p.termina.sem_semana': 'Sem semana fechada com entrega',
  'mt.p.entrega': 'Entrega e maturidade',
  'mt.p.entrega.deploys': 'deploys em produção por semana',
  'mt.p.entrega.kmm': 'KMM nível {nivel}',
  'mt.p.entrega.kmm_vazio': 'KMM sem nível ainda',
  'mt.p.entrega.dora_fora': 'DORA fora do plano',
  'mt.sem_dados': 'Sem dados no período',
  'mt.tendencia': '{seta} {pct}% contra o período anterior',
  'mt.sem_tendencia': 'Sem comparação',
  'mt.sinal.bom': 'Bom',
  'mt.sinal.alerta': 'Atenção',
  'mt.sinal.perigo': 'Problema',
  'mt.sinal.neutro': 'Estável',
  // alertas
  'mt.alertas': 'Alertas do quadro',
  'mt.alerta.sle': '{n} cartões em andamento passaram do SLE',
  'mt.alerta.wip': 'Acima do limite de WIP: {colunas}',
  'mt.alerta.chegada': 'Chegou mais do que saiu: +{n} cartões no período',
  'mt.alerta.ver': 'Ver o painel',
  // como ler: indicadores
  'mt.ajuda.principais.mostra':
    'Os nove números do fluxo no período: lead time (P50 e P85), ciclo, vazão, WIP, eficiência, prazos, SLE e demanda de falha, cada um com a tendência contra o período anterior do mesmo tamanho.',
  'mt.ajuda.principais.ler':
    '▲ e ▼ comparam com o período anterior: verde é melhora, vermelho é piora. O n diz quantos cartões entraram na conta; com poucos, a etiqueta avisa. Os marcados com Lei de Little andam juntos: lead time = WIP ÷ vazão.',
  'mt.ajuda.principais.fazer':
    'Lead time subindo com WIP alto: pare de começar e termine o que já está em andamento. Vazão caindo: veja em Fluxo onde o trabalho para. Os indicadores que contam cartões abrem o quadro filtrado.',
  'mt.ajuda.mais-indicadores.mostra':
    'O resto do resumo: descoberta, toque, espera, entregues, chegada, saldo do fluxo, WIP médio, idades, bloqueios, variação da vazão, coerência da Lei de Little e retrabalho.',
  'mt.ajuda.mais-indicadores.ler':
    'Cada número traz a própria explicação ao passar o mouse. Compare a chegada com a vazão e o toque com a espera.',
  'mt.ajuda.mais-indicadores.fazer':
    'Espera muito maior que o toque: o trabalho fica parado entre etapas (veja Eficiência e onde acumula). Saldo positivo por semanas seguidas: a fila cresce; combine a entrada com quem pede.',
  // como ler: fluxo
  'mt.ajuda.cfd.mostra':
    'Quantos cartões estavam em cada etapa a cada dia. A faixa de cima é o que entrou; a de baixo, o que foi entregue no período.',
  'mt.ajuda.cfd.ler':
    'A distância vertical entre as faixas é o WIP; a horizontal, o tempo de passagem. Faixas paralelas são fluxo estável. Passe o mouse num dia para ver a Lei de Little daquela data.',
  'mt.ajuda.cfd.fazer':
    'Faixa que engorda: a etapa seguinte não dá conta; limite o WIP antes dela. Faixa da entrega plana: nada sai; procure o bloqueio. Chegada mais inclinada que a entrega: a fila cresce.',
  'mt.ajuda.little.mostra': 'Se o fluxo do período obedece à Lei de Little: o WIP médio dividido pela vazão, comparado com o lead time medido.',
  'mt.ajuda.little.ler':
    'Perto de 1× o fluxo está estável e as previsões valem. Longe de 1× o sistema mudou no período (WIP crescendo, cartões velhos saindo de uma vez).',
  'mt.ajuda.little.fazer': 'Longe de 1×: estabilize o WIP antes de confiar nas previsões, e veja na Idade do WIP os cartões mais antigos.',
  'mt.ajuda.idade.mostra':
    'Cada cartão em andamento na coluna onde está, pela idade em dias, com as faixas de percentil do lead time e o WIP de cada coluna (atual/limite).',
  'mt.ajuda.idade.ler':
    'Ponto acima da faixa P85 já demora mais que 85% dos entregues. O número sob a coluna mostra se ela passou do limite.',
  'mt.ajuda.idade.fazer':
    'Cartão acima do P85 ou do SLE: trate primeiro (ajuda, divisão ou desbloqueio). Coluna acima do limite: pare de puxar para ela até baixar.',
  'mt.ajuda.eficiencia.mostra': 'Quanto do tempo de um item médio é trabalho (toque) e quanto é espera, e em que colunas o tempo acumula.',
  'mt.ajuda.eficiencia.ler':
    'Eficiência de 15% a 40% é comum; abaixo disso o item passa mais tempo parado do que sendo trabalhado. As colunas do alto da lista são as que mais seguram o lead time.',
  'mt.ajuda.eficiencia.fazer':
    'Ataque a coluna de espera do alto da lista: lotes menores, puxar mais cedo e limite de WIP na etapa anterior.',
  // como ler: tempo e previsao
  'mt.ajuda.dispersao.mostra': 'Cada cartão entregue, na data da entrega, pelos dias que levou, com as linhas dos percentis e do SLE.',
  'mt.ajuda.dispersao.ler':
    '85% dos pontos ficam abaixo da linha P85. Pontos acima do SLE furaram o nível de serviço combinado. A cor e a forma são a classe de serviço.',
  'mt.ajuda.dispersao.fazer':
    'Muitos pontos acima do SLE: reveja o SLE ou o que trava (assunto Fluxo). Pontos altos isolados: abra o cartão e veja por que demorou.',
  'mt.ajuda.distribuicao.mostra': 'Quantos cartões levaram cada faixa de dias, com os percentis marcados.',
  'mt.ajuda.distribuicao.ler':
    'Uma cauda longa à direita é normal no trabalho do conhecimento; o P85 é a promessa mais usada. Duas corcovas indicam tipos de trabalho diferentes misturados.',
  'mt.ajuda.distribuicao.fazer':
    'Cauda muito longa: procure os itens que ficaram bloqueados ou esperando. Duas corcovas: separe por classe nos filtros.',
  'mt.ajuda.previsao.mostra': 'Monte Carlo com a vazão semanal do quadro: quando terminam N itens, ou quantos cabem até uma data.',
  'mt.ajuda.previsao.ler': 'Cada nível é a chance de terminar até ali; 85% é o recomendado para prometer. Com pouca amostra, a previsão avisa.',
  'mt.ajuda.previsao.fazer':
    'Data longe demais: reduza o escopo ou aumente a vazão (menos WIP, menos bloqueio). Registre a previsão para conferir depois no relatório de previsto × realizado.',
  // como ler: entrega
  'mt.ajuda.vazao.mostra': 'Quantos cartões foram entregues por dia, semana ou mês, com a média.',
  'mt.ajuda.vazao.ler': 'Barras parecidas são entrega previsível; altos e baixos fortes indicam entrega em lote.',
  'mt.ajuda.vazao.fazer': 'Períodos zerados: procure o que segurou (bloqueio, publicação). Entrega em lote: publique menor e mais vezes.',
  'mt.ajuda.dora.mostra':
    'As métricas DORA (frequência de deploy, lead time de mudança, falha de mudança, recuperação e retrabalho de deploy), o caminho da ideia à produção por fase, o lote e os deploys em produção.',
  'mt.ajuda.dora.ler':
    'O nível (elite, alto, médio, baixo) segue o DORA, e o "antes" mostra o período anterior. As fases mostram onde o tempo vai entre a ideia e a produção.',
  'mt.ajuda.dora.fazer':
    'Lead time de mudança alto com espera de publicação grande: publique mais vezes. Falha de mudança alta: reforce os testes antes da produção.',
  // como ler: demanda
  'mt.ajuda.mix.mostra': 'De que classe, tipo de demanda e área foi o que se entregou, e como foram os cartões com data fixa.',
  'mt.ajuda.mix.ler':
    'Muita urgência ou muita demanda de falha tira espaço do trabalho de valor. Nos prazos, veja quantos chegaram no dia e o atraso médio.',
  'mt.ajuda.mix.fazer':
    'Urgência acima do combinado: reveja a política de classes. Demanda de falha alta: invista na causa. Prazos perdidos: puxe os de data fixa mais cedo.',
  'mt.ajuda.demanda-projeto.mostra': 'Por projeto, quantos cartões entraram, quantos foram entregues e quantos estão em andamento no período.',
  'mt.ajuda.demanda-projeto.ler':
    'Entrada maior que a entrega faz a fila do projeto crescer. Muito em andamento com pouca entrega é trabalho começado demais.',
  'mt.ajuda.demanda-projeto.fazer':
    'Combine com quem pede, por projeto, quanto entra por semana, e segure novos começos onde o andamento já está alto.',
  // como ler: riscos
  'mt.ajuda.bloqueios.mostra': 'Os dias bloqueados por categoria, do maior para o menor (Pareto).',
  'mt.ajuda.bloqueios.ler': 'As primeiras categorias somam a maior parte do tempo perdido; o número ao lado diz quantas vezes aconteceu.',
  'mt.ajuda.bloqueios.fazer':
    'Ataque a primeira categoria: dependência de fora pede acordo com o terceiro; ambiente ou acesso pede ação da equipe.',
  'mt.ajuda.seguranca.mostra': 'Os achados de segurança dos projetos do quadro e o prazo de correção de cada severidade, lido como o SLE: do achado ao corrigido (ou à entrega do cartão).',
  'mt.ajuda.seguranca.ler': 'Quanto mais perto de 100% no prazo, melhor. Os vencidos e os mais perto do prazo vêm listados embaixo.',
  'mt.ajuda.seguranca.fazer': 'Puxe primeiro os vencidos e os críticos; se uma severidade vive estourando, reveja o prazo dela ou a capacidade reservada para segurança.',
  'mt.ajuda.devolucao.mostra': 'Quantos cartões entregues voltaram para trás no fluxo (retrabalho), e por quê.',
  'mt.ajuda.devolucao.ler': 'Taxa baixa é qualidade na primeira passagem. As categorias mostram de onde vem a volta.',
  'mt.ajuda.devolucao.fazer':
    'Taxa subindo: combine critérios de pronto mais claros na etapa que devolve e trate a categoria mais comum.',
  // como ler: pessoas e maturidade
  'mt.ajuda.pessoas.mostra': 'Horas lançadas, entregas, prazos, andamento e chegada por pessoa, por projeto e por cliente.',
  'mt.ajuda.pessoas.ler':
    'Este painel tem o próprio período (o padrão é o mês corrente, o que a fatura cobra) e não segue os filtros do topo.',
  'mt.ajuda.pessoas.fazer':
    'Pessoa com muito em andamento e pouca entrega: reduza o WIP dela. Projeto com horas e sem entrega: veja o que trava nele.',
  'mt.ajuda.kmm.mostra': 'O nível de maturidade Kanban (KMM) que as métricas do quadro já sustentam e o que falta para o próximo.',
  'mt.ajuda.kmm.ler': 'Cada nível lista as práticas medidas, e as que faltam aparecem marcadas. As ações sugeridas são o caminho mais curto.',
  'mt.ajuda.kmm.fazer': 'Siga as ações do próximo nível, uma de cada vez, e confira de novo depois de algumas semanas.',
} as const

export const enMt: Record<keyof typeof ptMt, string> = {
  'mt.assunto.indicadores': 'Indicators',
  'mt.assunto.fluxo': 'Flow',
  'mt.assunto.tempo': 'Time and forecast',
  'mt.assunto.entrega': 'Delivery',
  'mt.assunto.demanda': 'Demand',
  'mt.assunto.riscos': 'Risks',
  'mt.assunto.pessoas': 'People',
  'mt.assunto.maturidade': 'Maturity',
  'mt.painel.principais': 'Key indicators',
  'mt.painel.mais-indicadores': 'More indicators',
  'mt.painel.cfd': 'Cumulative flow (CFD)',
  'mt.painel.little': "Little's Law",
  'mt.painel.idade': 'WIP age',
  'mt.painel.eficiencia': 'Efficiency and where work piles up',
  'mt.painel.dispersao': 'Lead time scatterplot',
  'mt.painel.distribuicao': 'Lead time distribution',
  'mt.painel.previsao': 'Monte Carlo forecast',
  'mt.painel.vazao': 'Throughput',
  'mt.painel.dora': 'Delivery and DORA',
  'mt.painel.mix': 'Demand mix and due dates',
  'mt.painel.demanda-projeto': 'Demand by project',
  'mt.painel.bloqueios': 'Blockers',
  'mt.painel.devolucao': 'Rework',
  'mt.painel.seguranca': 'Security SLA',
  'mt.painel.pessoas': 'People, projects and clients',
  'mt.painel.kmm': 'Kanban maturity (KMM)',
  'mt.indice': 'Subjects',
  'mt.indice_dica': 'Go to a subject or panel of the page',
  'mt.meus_paineis': 'My panels',
  'mt.meus_paineis_vazio': 'Pin a panel with its pin to see it here, on any device.',
  'mt.tem_alerta': 'has an alert',
  'mt.recolher_assunto': 'Collapse {assunto}',
  'mt.abrir_assunto': 'Expand {assunto}',
  'mt.recolhido': '{n} panels collapsed. Expand the subject to see them.',
  'mt.como_ler': 'How to read this chart',
  'mt.como_ler.mostra': 'What it shows',
  'mt.como_ler.ler': 'How to read it',
  'mt.como_ler.fazer': 'When it points to a problem',
  'mt.copiar_link': 'Copy the link to this panel, with the filters',
  'mt.link_copiado': 'Link copied: {url}',
  'mt.link_nao_copiado': 'Could not copy. The link is: {url}',
  'mt.fixar': 'Pin to My panels',
  'mt.desafixar': 'Unpin from My panels',
  'mt.fora_do_plano': 'not in the plan',
  'mt.perguntas': 'The flow in six questions',
  'mt.pergunta_ir': 'Go to {assunto}',
  'mt.p.tempo': 'How long does it take?',
  'mt.p.tempo.pe': '85% of deliveries',
  'mt.p.tempo.sle': '85% of deliveries · SLE {sle}',
  'mt.p.ritmo': 'Are we on pace?',
  'mt.p.ritmo.pe': 'deliveries per week',
  'mt.p.trava': 'Where does it get stuck?',
  'mt.p.trava.pe': '{dias} per card · {pct}% of lead time',
  'mt.p.trava.bloqueio': 'Blocker: {categoria} ({pct}%)',
  'mt.p.trava.sem_bloqueio': 'No blockers in the period',
  'mt.p.entra': 'What comes in?',
  'mt.p.entra.valor': '{chegam} × {saem}',
  'mt.p.entra.pe': 'arrive × leave per week',
  'mt.p.entra.saldo': 'net {saldo} in the period',
  'mt.p.termina': 'When will it finish?',
  'mt.p.termina.pe': '{n} in progress, at 85%',
  'mt.p.termina.vazio': 'Nothing in progress',
  'mt.p.termina.sem_semana': 'No finished week with a delivery',
  'mt.p.entrega': 'Delivery and maturity',
  'mt.p.entrega.deploys': 'production deploys per week',
  'mt.p.entrega.kmm': 'KMM level {nivel}',
  'mt.p.entrega.kmm_vazio': 'No KMM level yet',
  'mt.p.entrega.dora_fora': 'DORA not in the plan',
  'mt.sem_dados': 'No data in the period',
  'mt.tendencia': '{seta} {pct}% against the previous period',
  'mt.sem_tendencia': 'No comparison',
  'mt.sinal.bom': 'Good',
  'mt.sinal.alerta': 'Watch',
  'mt.sinal.perigo': 'Problem',
  'mt.sinal.neutro': 'Steady',
  'mt.alertas': 'Board alerts',
  'mt.alerta.sle': '{n} cards in progress are past the SLE',
  'mt.alerta.wip': 'Over the WIP limit: {colunas}',
  'mt.alerta.chegada': 'More came in than went out: +{n} cards in the period',
  'mt.alerta.ver': 'See the panel',
  'mt.ajuda.principais.mostra':
    'The nine flow numbers of the period: lead time (P50 and P85), cycle time, throughput, WIP, efficiency, due dates, SLE and failure demand, each with its trend against the previous period of the same length.',
  'mt.ajuda.principais.ler':
    '▲ and ▼ compare with the previous period: green is better, red is worse. n is how many cards went into the number; with few, the tag warns. The ones marked Little’s Law move together: lead time = WIP ÷ throughput.',
  'mt.ajuda.principais.fazer':
    'Lead time rising with high WIP: stop starting and finish what is in progress. Throughput falling: look in Flow for where work stops. Indicators that count cards open the filtered board.',
  'mt.ajuda.mais-indicadores.mostra':
    'The rest of the summary: discovery, touch, wait, delivered, arrivals, net flow, average WIP, ages, blockers, throughput variability, Little’s Law coherence and rework.',
  'mt.ajuda.mais-indicadores.ler': 'Each number explains itself on hover. Compare arrivals with throughput, and touch with wait.',
  'mt.ajuda.mais-indicadores.fazer':
    'Wait far above touch: work sits between steps (see Efficiency and where work piles up). Net flow positive for weeks: the queue grows; agree on the intake with the requesters.',
  'mt.ajuda.cfd.mostra': 'How many cards were in each step on each day. The top band is what came in; the bottom one, what was delivered in the period.',
  'mt.ajuda.cfd.ler':
    'The vertical distance between bands is WIP; the horizontal one, the time through. Parallel bands mean a stable flow. Hover a day to see Little’s Law on that date.',
  'mt.ajuda.cfd.fazer':
    'A band that widens: the next step cannot keep up; limit WIP before it. A flat delivery band: nothing leaves; look for the blocker. Arrivals steeper than deliveries: the queue grows.',
  'mt.ajuda.little.mostra': 'Whether the period’s flow obeys Little’s Law: average WIP divided by throughput, against the measured lead time.',
  'mt.ajuda.little.ler':
    'Close to 1× the flow is stable and forecasts hold. Far from 1× the system changed in the period (WIP growing, old cards leaving at once).',
  'mt.ajuda.little.fazer': 'Far from 1×: stabilise WIP before trusting forecasts, and check the oldest cards in WIP age.',
  'mt.ajuda.idade.mostra':
    'Each card in progress, in its column, by age in days, with the lead time percentile bands and each column’s WIP (current/limit).',
  'mt.ajuda.idade.ler': 'A dot above the P85 band already takes longer than 85% of delivered work. The number under a column shows whether it is over its limit.',
  'mt.ajuda.idade.fazer':
    'A card above P85 or the SLE: deal with it first (help, split or unblock). A column over its limit: stop pulling into it until it drops.',
  'mt.ajuda.eficiencia.mostra': 'How much of an average item’s time is work (touch) and how much is waiting, and in which columns time piles up.',
  'mt.ajuda.eficiencia.ler':
    'Efficiency of 15% to 40% is common; below that an item spends more time waiting than being worked on. The columns at the top of the list hold the lead time the most.',
  'mt.ajuda.eficiencia.fazer': 'Attack the waiting column at the top: smaller batches, pull earlier and a WIP limit on the step before.',
  'mt.ajuda.dispersao.mostra': 'Each delivered card, on its delivery date, by the days it took, with the percentile and SLE lines.',
  'mt.ajuda.dispersao.ler':
    '85% of the dots sit below the P85 line. Dots above the SLE broke the agreed service level. Colour and shape are the class of service.',
  'mt.ajuda.dispersao.fazer':
    'Many dots above the SLE: review the SLE or what gets stuck (Flow subject). Isolated high dots: open the card and see why it took long.',
  'mt.ajuda.distribuicao.mostra': 'How many cards took each range of days, with the percentiles marked.',
  'mt.ajuda.distribuicao.ler':
    'A long tail to the right is normal in knowledge work; P85 is the most used promise. Two humps mean different kinds of work mixed together.',
  'mt.ajuda.distribuicao.fazer': 'A very long tail: look for items that sat blocked or waiting. Two humps: split by class in the filters.',
  'mt.ajuda.previsao.mostra': 'Monte Carlo on the board’s weekly throughput: when N items will be done, or how many fit by a date.',
  'mt.ajuda.previsao.ler': 'Each level is the chance of finishing by then; 85% is the recommended one to promise. With few samples, the forecast warns.',
  'mt.ajuda.previsao.fazer':
    'A date too far: cut the scope or raise throughput (less WIP, fewer blockers). Record the forecast to check it later in the forecast × actual report.',
  'mt.ajuda.vazao.mostra': 'How many cards were delivered per day, week or month, with the average.',
  'mt.ajuda.vazao.ler': 'Similar bars mean predictable delivery; strong ups and downs mean batch delivery.',
  'mt.ajuda.vazao.fazer': 'Empty periods: look for what held work (blockers, publishing). Batch delivery: release smaller and more often.',
  'mt.ajuda.dora.mostra':
    'The DORA metrics (deployment frequency, change lead time, change failure rate, recovery time and deployment rework), the path from idea to production by phase, the batch and the production deploys.',
  'mt.ajuda.dora.ler':
    'The level (elite, high, medium, low) follows DORA, and "before" shows the previous period. The phases show where time goes between the idea and production.',
  'mt.ajuda.dora.fazer':
    'High change lead time with a long wait to publish: deploy more often. High change failure rate: strengthen the tests before production.',
  'mt.ajuda.mix.mostra': 'Which class, demand type and area the delivered work had, and how the fixed-date cards went.',
  'mt.ajuda.mix.ler': 'Too much expedite or failure demand takes room from value work. In the due dates, see how many arrived on time and the average delay.',
  'mt.ajuda.mix.fazer':
    'Expedite above the agreement: review the class policy. High failure demand: invest in the cause. Missed dates: pull fixed-date work earlier.',
  'mt.ajuda.demanda-projeto.mostra': 'Per project, how many cards came in, how many were delivered and how many are in progress in the period.',
  'mt.ajuda.demanda-projeto.ler': 'More in than out makes the project’s queue grow. Much in progress with little delivered is too much work started.',
  'mt.ajuda.demanda-projeto.fazer': 'Agree with the requesters, per project, how much comes in per week, and hold new starts where work in progress is already high.',
  'mt.ajuda.bloqueios.mostra': 'Blocked days per category, from largest to smallest (Pareto).',
  'mt.ajuda.bloqueios.ler': 'The first categories add up to most of the lost time; the number beside each says how many times it happened.',
  'mt.ajuda.bloqueios.fazer': 'Attack the first category: an outside dependency needs an agreement with the third party; environment or access needs team action.',
  'mt.ajuda.seguranca.mostra': 'The security findings of the board’s projects and the fix deadline of each severity, read as the SLE: from the finding to the fix (or the card’s delivery).',
  'mt.ajuda.seguranca.ler': 'The closer to 100% within the deadline, the better. The overdue ones and those nearest to it are listed below.',
  'mt.ajuda.seguranca.fazer': 'Pull the overdue and critical ones first; if a severity keeps missing, review its deadline or the capacity kept for security.',
  'mt.ajuda.devolucao.mostra': 'How many delivered cards went backwards in the flow (rework), and why.',
  'mt.ajuda.devolucao.ler': 'A low rate is quality on the first pass. The categories show where the returns come from.',
  'mt.ajuda.devolucao.fazer': 'A rising rate: agree on clearer done criteria at the step that sends work back, and deal with the most common category.',
  'mt.ajuda.pessoas.mostra': 'Logged hours, deliveries, due dates, work in progress and arrivals per person, per project and per client.',
  'mt.ajuda.pessoas.ler': 'This panel has its own period (by default the current month, what the invoice charges) and does not follow the filters at the top.',
  'mt.ajuda.pessoas.fazer':
    'A person with much in progress and little delivered: lower their WIP. A project with hours and no deliveries: see what gets stuck in it.',
  'mt.ajuda.kmm.mostra': 'The Kanban maturity level (KMM) the board’s metrics already support, and what is missing for the next one.',
  'mt.ajuda.kmm.ler': 'Each level lists the measured practices, with the missing ones marked. The suggested actions are the shortest path.',
  'mt.ajuda.kmm.fazer': 'Follow the next level’s actions one at a time, and check again after a few weeks.',
}
