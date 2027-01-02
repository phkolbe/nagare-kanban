# Notas da versão do Nagare Kanban

O que entrou em cada versão publicada. A versão vem do `pyproject.toml`, a fonte única, e a tag
da imagem é `v` + a mesma versão em semver: `2.0.0rc10` no pyproject vira a tag `v2.0.0-rc.10`
(NGK-146). A tela **Admin › Status** do Nagare sozinho mostra estas notas e destaca a versão
que está no ar.

Como manter:

- Junte cada mudança em **Não publicado** no mesmo commit que a faz. Escreva uma linha, do ponto de
  vista de quem usa, com o cartão entre parênteses.
- Na hora de publicar, troque **Não publicado** pela versão e pela data (`## [2.0.0-rc.11] — 2026-12-15`).
  Suba a versão no `pyproject.toml` e no `web/package.json` (o `tools/conferir_versao.py` confere
  os dois) e só então crie a tag.
- O devops (CLI, ações de CI e relay) tem versão e tag próprias (`devops-v*`) e fica fora daqui.

## [Não publicado]

## [2.0.0-rc.41] — 2027-01-01

- **A lista do que espera uma pessoa diz o que pesa em cada cartão** (NDEC-102): o custo do atraso, os cartões que dependem
  dele e quem é o responsável. É o que o Decisions usa para pôr a fila em ordem.

## [2.0.0-rc.40] — 2027-01-01

- **O Release entra na suíte** (NREL-103): a vez de publicar aparece na troca de ferramenta do canto superior esquerdo e em
  Admin, Integrações, para todo mundo que entra com o login do Nagare.

## [2.0.0-rc.39] — 2027-01-01

- **A fila do CI sabe o que pesa em cada cartão** (NCI-115): quando mudam a classe de serviço, o custo do atraso, o prazo ou
  quem depende do cartão, o Kanban avisa quem assina `dev.nagare.card.updated`. Os avisos do cartão também levam esses dados e
  o limite da coluna. Os canais que já recebem todos os avisos não recebem este: ele só vai para quem o pede.

## [2.0.0-rc.38] — 2027-01-01

- **O login leva à página da suíte** (NGK-254), onde ela existe: o que espera você, a estrada das entregas, o score e o
  status. Ela também abre o canto superior esquerdo de todas as ferramentas, em Início.
- **Link de cartão aberto sem login volta ao cartão** (NGK-254), e não ao quadro.

## [2.0.0-rc.37] — 2026-12-31

- **Um endereço só para a suíte** (NGK-252): `/nagare/<ferramenta>/`. O Kanban passa para `/nagare/kanban/`, com a API em
  `/nagare/kanban/api/v1` e o MCP em `/nagare/kanban/mcp`. Os links dos avisos, dos relatórios e dos cartões já saem com o
  endereço novo. Se o antigo ainda abre, quem decide é cada ambiente.

## [2.0.0-rc.36] — 2026-12-31

- **O canto superior esquerdo troca de ferramenta** (NGK-251): Kanban, CI, Decisions e Senhas, com o mesmo menu em
  todas. Aparece o que está instalado, ligado e que a pessoa pode abrir, e cada uma volta na tela em que se estava.
- **Os dados da Pampufa passam para a barra de cima** (NGK-251), ao lado da busca, só para quem abre mais de um.
- **Admin, Integrações** (NGK-251): os outros Nagares, o que cada um troca com o Kanban, e ligar e desligar. A do CI
  vale nos dois lados: a chave é a mesma da tela dele.
- **Endereço num comentário vira link** (NGK-251), e o que é desta casa abre na mesma aba.
- **O tema é um só** (NGK-251): escolhido aqui, vale nas outras ferramentas.
- **No celular, a barra de cima cabe na tela** (NGK-251).

## [2.0.0-rc.35] — 2026-12-30

- **O cartão que só existia para decidir se conclui sozinho** (PPLAT-593): quando a decisão é tomada na Pampufa,
  ele vai para Entregue com um comentário dizendo o que foi decidido, por quem e por quê. Cartão de trabalho continua
  como antes: ganha o aviso e espera alguém entregar.
- **Link Senhas no Admin** (NCI-113), para a guarda de senhas da suíte.

## [2.0.0-rc.34] — 2026-12-28

- **Portfólio: os próprios projetos andam por fases** (NGK-149), de Ideia a Encerrado, numa tela nova. O administrador
  muda os nomes, a ordem, o limite de cada fase e onde ficam o compromisso e a entrega. A fase decide a situação do
  projeto. Só no Nagare sozinho, no plano Enterprise ou no add-on Portfólio e dependências.
- **Nasce desligado, e o administrador liga em Projetos** (NGK-149). Ao ligar, a tela ajuda a dizer em que fase cada
  projeto está, com as datas reais de quem souber; elas ficam marcadas como informadas. Desligado, nada muda.
- **Passar do limite de uma fase pede um motivo e marca a fase** (NGK-149). O administrador pode trocar para não deixar
  passar. Voltar de fase e encerrar também pedem motivo.
- **Encerrar um projeto só sem cartão em andamento** (NGK-149): a janela lista os que faltam. O backlog pode ficar.
- **Projeto em espera guarda a fase e libera a vaga** (NGK-149), e volta para a mesma fase.
- **Cada projeto tem a história das fases** (NGK-149): quando, quem e por quê.
- **O que espera uma pessoa, numa fila só** (NGK-149): os cartões das colunas marcadas em Estrutura do quadro e os
  bloqueados, de todos os projetos, do que espera há mais tempo ao mais novo.
- **O Claude faz o mesmo pelo MCP** (NGK-149): dez ferramentas novas, que só aparecem com o portfólio ligado.

## [2.0.0-rc.33] — 2026-12-28

- **Projeto em espera pausa de verdade** (NGK-245). Enquanto a situação for Em espera, nenhum cartão do projeto
  muda de coluna, em nenhuma direção: nem arrastando, nem pelo menu Mover, nem pela API, nem pelo Claude. Ao tentar,
  a tela explica que é preciso voltar o projeto para Ativo. Vale também nas Tarefas da Pampufa. Os cartões dos
  outros projetos do mesmo quadro seguem andando.
- **O que continua livre na pausa** (NGK-245): criar demanda na primeira coluna do quadro, editar, comentar, mudar a
  ordem dentro da coluna, arquivar, descartar e cancelar. O cartão só não troca de projeto. O tempo segue contando.
- **O quadro mostra desde quando e por que o projeto está em espera** (NGK-245), numa faixa discreta. O motivo é
  opcional e se escreve ao pôr o projeto em espera. Projetos que já estavam assim aparecem sem a data.
- **Merge, implantação e outros eventos não movem cartão de projeto em espera** (NGK-245). O histórico do cartão conta
  "Não moveu: projeto em espera".
- **Na pausa o sino não avisa prazo** (NGK-245). Quando o projeto volta, sai um aviso só, com os cartões que passaram
  do prazo, para o dono do projeto e os administradores.

## [2.0.0-rc.32] — 2026-12-24

- **Nas Tarefas da Pampufa dá para cancelar uma tarefa, com o motivo** (PPLAT-568), em qualquer coluna antes de
  Entregue. Quem move a tarefa pode cancelar. O motivo sai de uma lista, e o texto só é obrigatório em "Outro" e
  nas tarefas de prazo judicial, que também mostram o prazo e pedem uma confirmação. A tarefa sai do quadro, não
  conta como entregue e fica em **Canceladas**, com quem cancelou, quando e por quê.
- **Uma tarefa cancelada não volta: abre-se uma nova a partir dela** (PPLAT-568). A nova leva o texto, o
  responsável, o prazo e as tarefas da primeira e conta por que a primeira foi cancelada.
- **Cancelar a tarefa cancela a providência, e cancelar a providência cancela a tarefa** (PPLAT-568).
- **Entregar uma tarefa da Pampufa sempre pede confirmação** (PPLAT-568), mesmo com "não perguntar de novo".
- **O custo do atraso e a triagem passam a valer nos produtos da Pampufa** (PPLAT-568). No Nagare sozinho nada muda.

## [2.0.0-rc.31] — 2026-12-24

- **Todo cartão com prazo mostra a data no quadro, em qualquer classe** (PPLAT-562), com o amarelo de
  "vence em até 3 dias" e o vermelho de "prazo vencido". Antes só a classe Data fixa mostrava, e um cartão
  Padrão com prazo vencido passava em branco. Vale para o cartão completo, o compacto, o envelope lacrado e o
  leitor de tela.
- **O cartão entregue mostra só a data, sem aviso**, também na Data fixa: o vermelho fica para o prazo que
  ainda pede ação (PPLAT-562).
- **No cartão compacto a data do prazo não é mais cortada na borda** (PPLAT-562): quando os selos não cabem numa
  linha, a data, o tempo e o responsável descem para uma segunda.

## [2.0.0-rc.30] — 2026-12-23

- **A coerência com a Lei de Little só aparece com 8 entregas ou mais no período** (KAWA-110). Com menos, a tela diz que
  houve pouco trabalho entregue. Antes, um quadro com uma única entrega mostrava milhões. Nesses quadros, a maturidade
  (KMM) deixa de contar essa medida como coletada.
- **Num período passado, o cartão que ainda não tinha começado mostra a idade desde a chegada ao quadro,** e não 0
  (KAWA-110). A média e a mediana de idade desses períodos sobem. O período até hoje não muda.

## [2.0.0-rc.29] — 2026-12-23

- **Na Pampufa, o menu de Tarefas mostra o grupo CRM · Deai** para quem tem papel do CRM no produto (DEAI-119).
  No Nagare sozinho, nada muda.

## [2.0.0-rc.28] — 2026-12-23

- **Todos os números das Métricas, do Impacto e do custo do atraso passam a sair do pacote Kawa**
  (KAWA-106). Três coisas mudam, de propósito:
  - **Quadro sem SLE mostra "—" no atendimento do SLE**, no resumo, na dispersão e na distribuição.
    Antes mostrava 0,0 %, como se uma promessa tivesse sido quebrada.
  - **Os percentis de tempo podem mudar na quarta casa decimal:** no máximo 0,0001 dia, uns 9
    segundos. Antes, cada lead time era arredondado antes da conta; agora só o resultado é.
  - **O tempo por coluna da Previsão** (repetir a história do quadro) **e do relatório "onde o trabalho
    espera"** sai das datas dos movimentos, como nos painéis. Só muda num quadro em que os segundos
    guardados não batiam com as datas.

## [2.0.0-rc.27] — 2026-12-22

- **A gaveta do cartão passa a contar o tempo como as Métricas** (KAWA-104): o tempo por coluna e a
  eficiência do cartão vêm da mesma conta dos painéis, feita pelo pacote Kawa. Em alguns cartões o
  número muda, de propósito:
  - **O tempo sai das datas dos movimentos.** Antes, dos segundos guardados em cada movimento, que
    podiam não bater com as datas.
  - **O relógio para quando o cartão sai:** na entrega, no descarte e no aborto. Antes, o cartão
    descartado seguia contando tempo na coluna em que parou.
  - **O envelope só entra na eficiência quando o quadro o conta** nas métricas. Antes, a tela sempre
    o somava, e a eficiência na gaveta podia ser menor que a do painel.
  - Na API do cartão, o lead time da descoberta parte da abertura do envelope, salvo quando o quadro o
    conta. Antes, partia sempre da criação.
- Nenhum número das Métricas, da Previsão, do Impacto ou dos relatórios muda (KAWA-104).
- Interno (KAWA-104, M2 do Kawa): permanências, lead times e a contagem de descartes e abortos vêm do
  pacote Kawa 0.2.0; a leitura do banco fica no `flow/adapter.py`, e importar o cálculo do fluxo não
  carrega mais o banco.

## [2.0.0-rc.26] — 2026-12-22

- Correção (KAWA-103): num quadro ainda sem semana fechada com entrega, a Previsão explica que usa só
  semanas inteiras, de segunda a domingo, em vez de mostrar uma mensagem de erro em inglês; e a
  pergunta "Quando termina?" mostra "—" com o motivo, em vez de ficar em "…". Desde a rc.25, um quadro
  novo só ganha previsão quando fecha a primeira semana com entrega.
- Complemento da nota da rc.25: as semanas sem entrega no começo da janela agora contam na previsão.
  Um quadro que ficou parado há umas 12 semanas vê um "quantos" menor.

## [2.0.0-rc.25] — 2026-12-22

- **Alguns números mudam de propósito** (KAWA-103): o motor de fluxo passa a calcular com o pacote
  Kawa 0.1.0, com uma regra só para semana, percentil e sorteio. Os exemplos abaixo são do quadro
  de referência dos testes; no seu quadro, o tamanho da mudança depende das suas entregas.
- **Semana, nas Métricas.** Antes: semana em UTC. Agora: começa na segunda-feira 00h no fuso do
  workspace, e o dia e o mês seguem o mesmo fuso. Em São Paulo, mudam de semana só as entregas e
  chegadas de domingo das 21h à meia-noite (no exemplo, 1 de 168 entregas e 5 de 206 chegadas).
- **Período, nas Métricas.** Antes: a janela "de 01/06 a 30/11" abria e fechava à meia-noite de UTC.
  Agora: à meia-noite do fuso, e o que aconteceu entre 21h e meia-noite do último dia conta.
- **Amostra da Previsão.** Antes: janelas de 7 dias contadas para trás desde a última entrega.
  Agora: semanas inteiras do calendário, até a última fechada, com a mesma média (7,25 por semana no
  exemplo). Vale também para a saúde da previsão do projeto.
- **"Quantos em 42 dias", na Previsão.** Antes: 42, 37, 33 e 29 itens (50, 70, 85 e 95 %). Agora:
  42, 35, 30 e 26. A previsão fica mais conservadora porque a amostra mostra as semanas fracas.
- **"Quando", na Previsão.** Antes: 5, 5, 6 e 7 semanas (50, 70, 85 e 95 %). Agora: 5, 6, 6 e 7.
- Correção (KAWA-D8): pedir mais semanas de amostra do que o quadro tem de história não inventa
  semanas, e a semana vazia depois da primeira entrega conta como amostra.
- Não mudam: o simulador, a fórmula dos percentis das Métricas e a base do SLE de cada painel. O
  histograma do "quantos" pode variar um pouco quando o prazo não é de semanas inteiras.
- Interno, sem mudança para quem usa (KAWA-101): testes de referência fixam os números do motor, e
  duas ferramentas medem a latência por painel e a memória (`tools/medir_motor.py` e
  `tools/medir_paineis_http.py`).

## [2.0.0-rc.24] — 2026-12-20

- Correção (NGK-211): o X de fechar a gaveta volta a responder no botão inteiro. Desde a rc.23 o
  cabeçalho do cartão cobria quase todo o X e só um canto fechava a gaveta.

## [2.0.0-rc.23] — 2026-12-19

- Cabeçalho do cartão mais claro (NGK-210): cada ação tem ícone e texto (Mover, Editar, Arquivar,
  Abrir envelope, e Descartar ou Abortar em vermelho); Abrir em página e Copiar link viram ícones
  ao lado do X, com dica; as abas do cartão passam a ser sublinhadas, com a contagem em selo e uma
  bolinha vermelha em Bloqueios quando há bloqueio aberto.

## [2.0.0-rc.22] — 2026-12-19

- Correções (NGK-208): a versão do quadro, que as telas conferem a cada 10 segundos, não muda
  mais sem nada ter mudado (no PostgreSQL ela dependia da ordem em que o banco lia as colunas, e a
  tela recarregava à toa); e a trilha de mudança para auditoria (REP-17) e o aviso de cadeia
  quebrada no sino saem em português.
- Salvar e Cancelar no cartão (NGK-209): a aba Detalhes abre só para leitura, com as caixas cinza
  travadas, e um botão **Editar** em cima (junto de Mover) e no rodapé, que fica grudado na borda de
  baixo da gaveta e da página do cartão. Editando, o rodapé mostra **Salvar** e **Cancelar**: nada é
  gravado até Salvar, que grava tudo de uma vez, só o que mudou; Cancelar volta ao que estava. Sair
  com alteração não salva (o X, o Esc, o clique fora da gaveta, outra aba, Mover, Arquivar, um link)
  pergunta Salvar, Descartar alterações ou Continuar editando; fechar ou recarregar a página tem o
  aviso do próprio navegador. O clique fora da gaveta do cartão agora a fecha. Comentários,
  tarefas, bloqueios e horas continuam gravando pelos próprios botões.
## [2.0.0-rc.21] — 2026-12-19

- Tela do relatório de impacto (NGK-206): o relatório de impacto do NGK-201 vira o **REP-19** em
  Relatórios. Quem lê métricas escolhe os quadros (até 20), o período (abre nos últimos 90 dias) e,
  se quiser, a data de uma mudança, e vê os números do estudo de caso: entregas contadas, SLE
  cumprido desde o compromisso, lead time do sistema e do cliente, onde o trabalho espera, vazão
  antes e depois da mudança, WIP e demanda de falha. Mostra também o que ficou de fora (minutos de
  carga em lote, só quantas entregas, nunca quais) e deixa ajustar o limite em *Avançado* (0
  desliga o filtro). Imprime, exporta para Excel e CSV e emite cópia congelada, mas não se agenda.
  Com `impact_cases` ligada, o master e o administrador criam dali um rascunho de caso, com título
  e rótulos dos quadros escritos por eles. Nenhum cartão nem pessoa é nomeado. O MCP passa os novos
  parâmetros em `get_report` e `issue_report`. Flag `impact_report`, no Business.

## [2.0.0-rc.20] — 2026-12-19

- Saúde da previsão do projeto (NGK-151): toda noite o Nagare roda, sozinho, o Monte Carlo de cada
  projeto com data-alvo (ativo ou em descoberta) e diz com que chance todos os cartões abertos ficam
  prontos até lá, pela vazão das últimas 12 semanas dos quadros do projeto. Um selo pequeno no projeto
  e na lista de projetos mostra a chance e a data de 85% ("72% · 85% em 03/02"), com a cor só num
  ponto: verde a partir de 85%, amarelo abaixo, vermelho abaixo de 50%. Ao clicar, abre a previsão do
  dia. O sino avisa só quando o projeto entra no vermelho, uma vez por entrada, para o dono do projeto
  e os administradores. Gravar ou mudar a data-alvo recalcula na hora. O dono do projeto ou o
  administrador desliga por projeto. Flag `forecast_health`, no Business (add-on Métricas e previsão),
  ligada no Nagare sozinho e desligada nos produtos da Pampufa. O MCP ganha
  `get_project_forecast_health` e `set_project_forecast_health` (91). Migração ng_0025.

## [2.0.0-rc.19] — 2026-12-19

- Políticas explícitas por coluna (NGK-159): cada coluna pode ter até cinco critérios de saída, frases
  curtas que dizem quando um cartão pode sair dela, escritos em Estrutura › Políticas das colunas. As
  sete colunas padrão oferecem uma sugestão pronta, com um clique por coluna, que o administrador
  edita ou apaga. No quadro, só um ⓘ discreto no cabeçalho da coluna mostra a lista (ao passar o mouse
  ou clicar); os cartões não mudam. Mover para fora de uma coluna com política lista os critérios para
  marcar, sem travar: sair sem marcar tudo vira exceção de política, registrada no histórico do cartão
  e no REP-13. Coluna sem critério não ganha passo a mais. Na API, o movimento aceita `policy_checked`
  e o que não é declarado conta como exceção; movimentos automáticos nunca contam. O MCP ganha
  `get_exit_criteria_suggestions` (89). Flag `explicit_policies`, no Team, e cada quadro liga as suas.
  Migração ng_0024.
- Mover ou reordenar cartões num quadro com o custo do atraso ligado não falha mais: a triagem do
  upstream, guardada junto com a visão do quadro, quebrava a atualização otimista da tela.

## [2.0.0-rc.18] — 2026-12-18

- Custo do atraso e descarte com motivo no upstream (NGK-150): cada opção do upstream recebe o custo
  do atraso, numa escala simples (valor para o cliente × urgência) ou, se o administrador mudar o
  produto, em R$ por semana. Com o tamanho, o Nagare calcula o CD3 (custo do atraso ÷ duração; a
  duração é a mediana do lead time do quadro para aquele tamanho, ou a tabela do produto enquanto há
  pouco histórico). Os cartões do upstream mostram o selo do CD3, o quadro ordena o upstream por ele
  (só na tela) e o painel Triagem dá a ordem para a reunião de reposição. Tirar um cartão do quadro
  pede um motivo da lista do produto: descartado antes do compromisso, abortado depois; desarquivar
  desfaz. As taxas de descarte e de aborto entram em Métricas › Demanda, no KMM (ML4) e no relatório
  REP-18; o MCP ganha quatro ferramentas (88). Flag `cost_of_delay`, no Business. Migração ng_0023.

## [2.0.0-rc.17] — 2026-12-18

- IA com a chave do cliente (Admin › IA): o administrador escolhe o provedor — Anthropic (Claude, pelo
  SDK oficial) ou compatível com OpenAI (OpenAI, Gemini, Groq, OpenRouter, Ollama, LM Studio) —, cola
  a chave (guardada cifrada, nunca mostrada de volta), ajusta o modelo de cada função, vê o que vai
  para o provedor (nomes de pessoas trocados por papéis; comentários opcionais), o limite de pedidos
  por pessoa por dia (50) e os tetos do mês em dólar e em tokens, com aviso no sino aos 70% e
  desligamento no teto; painel de uso por dia, função e pessoa com o custo estimado. Flag `ai`, no
  Enterprise e no add-on IA (NGK-189).
- Escrever o cartão com IA: no novo cartão, "Escrever com IA" recebe o pedido colado (texto solto ou
  e-mail) e propõe título, descrição com critérios de aceite, tipo, classe, demanda e tamanho, com o
  que falta saber; na aba IA do cartão, "Reescrever com IA". Nada muda sem o clique da pessoa, e o
  histórico do cartão conta que a IA ajudou (`ai_assist`) (NGK-190).
- Classificação com IA: "Sugerir tipo e classe" no novo cartão e na aba IA mostra só o que muda no
  tipo, na classe de serviço e na demanda (falha, valor ou manutenção), com o porquê; a pessoa aceita
  com um clique (NGK-192).
- Cartões parecidos com IA: "Já fizemos algo assim?" lista cartões abertos e entregues sobre o mesmo
  trabalho, os possíveis duplicados primeiro; ao criar, o Nagare confere sozinho e, achando um
  duplicado, mostra e pede "Criar mesmo assim". Uma busca local escolhe os candidatos e, sem nenhum
  perto, nada vai para a IA (NGK-191).
- Resumo do cartão com IA: na aba IA, "Resumir o cartão" conta em que pé está, o que foi decidido e o
  que falta, lendo os movimentos, os bloqueios e (se o administrador deixou) os comentários; o resumo
  fica no cartão com a marca da IA (NGK-195).
- Pergunte ao quadro: o botão "✦ IA" do quadro abre o painel da IA; em "Perguntar", a resposta aponta
  os cartões e os painéis das Métricas e sugere limites de WIP, que só mudam com o clique em
  "Aplicar" (NGK-193).
- Resumo da semana: entregue, parado, métricas e o que precisa de decisão, guardado no quadro com o
  histórico; "Gerar agora" no painel e, se o administrador ligar, sozinho no dia e hora marcados
  (segunda, 8h, por padrão), avisando no sino (NGK-194).
- Causa provável dos bloqueios: a IA agrupa os bloqueios do período pela causa, diz o que travou o
  fluxo e sugere uma ação por grupo (NGK-196).
- Refinamento com IA: para os cartões do upstream (ou um cartão, na aba IA), as perguntas abertas, o
  que falta e um tamanho, que só vai para o cartão com o clique (NGK-197).
- Alerta de anomalia no fluxo: a rodada automática da IA (nova linha na página de status) explica no
  sino os sinais do XmR (vazão, idade do WIP, chegada maior que a saída) e um tipo de cartão
  envelhecendo acima do SLE, cada episódio uma vez; sem a IA, sai o aviso simples. Com ela ligada, o
  aviso de piora do fluxo deixa o sino para ela (NGK-198).
- MCP remoto com login: com a flag `mcp_server` e a chave Admin › IA › MCP remoto ligadas (ela nasce
  desligada), o Nagare sozinho serve as mesmas ferramentas do MCP em `/nagare/mcp`. A pessoa cola o
  endereço no Claude (Conectores › Adicionar conector personalizado) ou no Claude Code e entra com o
  e-mail e a senha na página do próprio Nagare (registro dinâmico, PKCE, consentimento). Cada
  ferramenta roda com o papel de quem entrou; o administrador vê e revoga os acessos. Nada é
  publicado em diretório (NGK-188).

## [2.0.0-rc.16] — 2026-12-18

- Relatório de impacto (`GET /impact-report` e a ferramenta MCP `get_impact_report`): os números de um
  estudo de caso para quaisquer quadros e período — SLE cumprido desde o compromisso, lead time do
  cliente e do sistema (p50, p85), onde o trabalho espera, vazão antes e depois de uma data de mudança,
  idade do WIP e demanda de falha —, só com as entregas de datas confiáveis (fora dos minutos de carga,
  salvo hora redonda e cartão corrigido). Flag `impact_report`, no Business (NGK-201).
- Página pública de casos (`/impact-cases`, `GET /public/cases` e sete ferramentas MCP): o administrador
  publica um relatório de impacto como caso, com o rótulo de cada quadro, texto e citação; os números
  congelam na publicação e nenhum nome de cartão, pessoa ou quadro sai. Flag `impact_cases`, no
  Business, desligada por padrão; tabela nova `impact_cases` (migração `ng_0020`) (NGK-202).

## [2.0.0-rc.15] — 2026-12-18

- Em tela estreita (até 900 px, como no zoom de 200%), o botão ☰ à esquerda da busca abre o menu
  principal por cima; Esc e o clique fora fecham e o foco volta ao botão, e o menu fechado sai do Tab
  (NGK-199).

## [2.0.0-rc.14] — 2026-12-18

- Acessibilidade (WCAG 2.2 AA) sem mudar o visual: foco preso nas janelas e devolvido ao fechar, Esc em
  menus e popovers, setas nas abas e grupos de opções, idioma e título da aba por tela, cartão do
  quadro com os estados para o leitor de tela, arrasto, reordenação, filtros, "Salvo" e relatório
  atualizado anunciados, erros de campo ligados ao campo, botões de linha e "Copiar" com o nome do
  item, gráficos com os valores em texto e títulos em ordem (NGK-168).

## [2.0.0-rc.13] — 2026-12-18

- Corrigir as datas reais de um cartão pela API (`PATCH /cards/{id}/timeline` e a ferramenta MCP
  `correct_card_timeline`): criação e movimentos, com compromisso, entrega, envelope e tempo em
  cada coluna recalculados; só master e administrador, com motivo no histórico e na trilha (NGK-144).

## [2.0.0-rc.12] — 2026-12-14

- Cada requisição, fora as sondas (`/api/v1/health` e `/metrics`), deixa uma linha `http` no log,
  o mesmo evento dos serviços da plataforma: método, rota, status, produto, duração e o `trace_id`.
  Antes o Nagare só escrevia na partida e em erro, e um dia sem erro não deixava nada no Loki. Os
  avisos do sino e a agenda dos relatórios passam a escrever no log do Nagare também (NGK-147).

## [2.0.0-rc.11] — 2026-12-13

- A descrição do plano Enterprise diz o que ele entrega: portfólio, dependências entre times,
  segurança como demanda com SLA de correção e trilha de auditoria. Saiu a promessa de SSO e SLAs
  de suporte, que nunca existiram (NGK-119).
- Status page do Nagare sozinho, em **Admin › Status**, só para master e administradores. Mostra o
  estado geral; a API, o banco, as rotinas de fundo, a Pampufa (JWKS e webhooks) e as integrações
  DevOps, com estado, latência e hora da checagem; a versão, o commit e as datas; os incidentes e as
  manutenções programadas, registrados na própria tela; e estas notas da versão. A página se atualiza
  sozinha (NGK-146).
- `GET /versao` no contrato comum da plataforma (`servico`, `versao`, `commit`, `data_build`,
  `no_ar_desde`, `ambiente`). A imagem recebe a versão, o commit e a data do build vindos da tag
  (NGK-146).
- Cada rotina de fundo registra a última execução e o último erro (NGK-146).
- Versão única no `pyproject.toml`: o backend, o `web/package.json` e a tag da imagem acompanham
  esse número (NGK-146).

## [2.0.0-rc.10] — 2026-12-11

- Os sinais do fluxo sem uma semana inteira não quebram mais o gráfico XmR da piora do fluxo
  (NGK-137).

## [2.0.0-rc.9] — 2026-12-11

- F3 DevOps, entrega e DORA: frequência de deploy, lead time de mudança, falha e recuperação
  (NGK-135).
- F4 DevOps: a falha ligada à causa e a segurança tratada como demanda (NGK-136).
- F5 DevOps: agentes de IA no fluxo, fluxo real contra o quadro desenhado, piora do fluxo (XmR) e a
  trilha de mudança para auditoria, selada numa cadeia de hash (NGK-137, DVO-16).
- Navegação da página de Métricas por perguntas, com índice lateral (NGK-142).
- Título do quadro em duas linhas fixas e escolha de língua só no topo (NGK-143).
- Horas por caso e hora lançada sem tarefa; cartão mantido por outro serviço (CONS-2, CONS-3).
- `@pampufa/ui` v0.28.0 (PPLAT-447).

## [2.0.0-rc.8] — 2026-12-09

- `@pampufa/ui` v0.27.0: ícone e cor escolhidos na tela Produtos (PPLAT-472).

## [2.0.0-rc.7] — 2026-12-07

- F2 DevOps, "onde o dev espera": esperas por pipeline, revisão, aprovação e dependência viram
  bloqueio no cartão (NGK-134).
- Ações de CI e o `nagare-relay` para quem tem a esteira numa rede fechada (NGK-141).

## [2.0.0-rc.6] — 2026-12-06

- Só uma falha devolve o cartão: o evento de avanço não propõe mais uma volta (NGK-133).

## [2.0.0-rc.5] — 2026-12-06

- CLI em português e merge sem PR ligado pelo commit (NGK-133).

## [2.0.0-rc.4] — 2026-12-06

- O cartão novo traz o projeto do módulo (PPLAT-453).

## [2.0.0-rc.3] — 2026-12-06

- F1 DevOps: a base dos eventos, a aba Entrega no cartão e as assinaturas de saída (NGK-133).
- Telas carregadas em partes, sob demanda (NGK-127).

## [2.0.0-rc.2] — 2026-12-06

- WIP como sinal, com política por produto, e a volta registrada como devolução (NGK-132).
- A entrada se recupera sozinha de uma falha de conexão (NGK-131).
- Correções: o campo de cor mostra a cor escolhida e o popup aberto segura a roda do mouse
  (NGK-138, NGK-139).

## [2.0.0-rc.1] — 2026-12-01

- Área de Reports do Nagare sozinho: catálogo, emissão, link de cliente e agenda dos relatórios,
  com aviso no sino (NGK-121, NGK-122).
- Avisos do sino: cartão bloqueado, cartão que passou do SLE e menção em comentário. O sino mostra
  só os não lidos e apaga os lidos depois de 30 dias (NGK-126, NGK-130).
- MCP completo, com 56 ferramentas (NGK-125). Paginação opcional das listas (NGK-124).
- As Métricas mostram o que a API já calculava (NGK-123). Ordem dos cartões na coluna e marca da
  classe de serviço (NGK-129).
- Página própria do cartão, com o endereço pela chave. O Nagare sozinho fica sob `/nagare`, com as
  funcionalidades em inglês na URL.
- Tipos de cartão por produto, cartão ligado ao caso do SR Adv, horas por projeto e fuso, plano e
  flags separados por produto.
- Imagem também para amd64 (A-IMP-15).

## [1.0.0] — 2026-08-18

- Primeira versão do Nagare Kanban: quadro com montante e jusante, políticas de WIP, histórico de
  movimentos, métricas de fluxo, previsão probabilística e simulador de cenários.
