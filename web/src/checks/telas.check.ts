/**
 * Verificacoes das telas do Nagare (modulo Tarefas) — `npm run check` em `web/`.
 *
 * As decisoes da tela vivem em funcoes puras (regras do quadro, fases, textos) e aqui sao
 * CHAMADAS com dados no formato real da API do Nagare.
 */

import { confirmaSempre, filtrarCancelados, podeAbrirDeNovo, podeCancelar, type CartaoCancelado } from '../features/cartao/cancelar'
import { createElement } from 'react'
import { renderToStaticMarkup } from 'react-dom/server'
import { Router } from 'react-router-dom'

import { horasEmTexto, minutosDeTexto } from '../features/cartao/horas'
import { periodoPadrao, textoNoPrazo } from '../features/metricas/PainelPessoas'
import { baseDoSozinho, exemploDeChave, modoDoCaminho, montarRota, ProvedorNagare, rotaDoCartao } from '../app/contexto'
import { CartaoMini } from '../features/quadro/CartaoMini'
import { ProvedorIdiomaFixo } from '../i18n'
import { ehSoDoNagare } from '../componentes/Atalhos'
import { CLASSES, type Cartao, type Coluna, type SituacaoWip } from '../api/tipos'
import { travaDoUsuario } from '../features/admin/travas'
import { eficienciaDosTotais } from '../features/cartao/eficiencia'
import { soAlterados } from '../features/cartao/edicao'
import { CAMINHOS_DO_CARTAO } from '../features/cartao/IconeDoCartao'
import CSS_DO_NAGARE from '../nagare.css'
import { janela } from '../features/metricas/consultas'
import {
  alertasDoQuadro,
  alternarFixado,
  ASSUNTOS,
  assuntosComAlerta,
  ajudaDoPainel,
  escreverEndereco,
  fixadosValidos,
  lerEndereco,
  nomeDoAssunto,
  nomeDoPainel,
  ondeTrava,
  PAINEIS,
  paineisDoAssunto,
  sinalDaChegada,
  sinalDaTendencia,
  sinalDaTrava,
  sinalDoLeadTime,
} from '../features/metricas/assuntos'
import { buscaDoIndicador, formatarIndicador, valorKmm } from '../features/metricas/formato'
import { filtrarDaCaixa, opcoesDaCaixa, proximoIndice, textoDeBusca } from '../componentes/listaComFiltro'
import { itensDePessoas, itensDeProjetos, itensDeQuadros, itensDoTrocadorDeQuadro, podeCriarProjeto, projetoInicial } from '../features/projetos/listas'
import type { Projeto, Quadro, Vinculo } from '../api/tipos'
import { melhorLinha, rebalancear } from '../features/simulador/tipos'
import { eixoRedondo, passoRedondo } from '../graficos/escalas'
import { criteriosDaSaida } from '../features/quadro/politicas'
import { rotaDoLinkAntigo } from '../sozinho/linksAntigos'
import { tokenVencido, vencimentoDoToken } from '../api/sessaoLocal'
import { ErroApi } from '@pampufa/ui'
import { ehFalhaDeRede, JANELA_DA_RECARGA_MS, lerMarca, passoDaFalha, textoDaMarca } from '../sozinho/conexao'
import { temaEfetivo } from '../sozinho/tema'
import { alvoDoLink, destino, partesComLinks, vaiAoInicio } from '../sozinho/suite'
import { nomeDosDados } from '../sozinho/SeletorDeDados'
import { NAGARES } from '../features/admin/AdminIntegracoes'
import { enderecoDoSino, proximaPaginaDoSino, relatoriosNaoLidos } from '../sozinho/Sino'
import {
  buscaDosParametros,
  formatarValor,
  motivoDoFechado,
  parametrosDaBusca,
  periodoVizinho,
  prontoParaPedir,
  proximoNoFuturo,
  textoDaVariacao,
  tomDaVariacao,
} from '../features/relatorios/formato'
import {
  corpoDaEmissao,
  enderecoDoLink,
  idiomaDoNavegador,
  linksAtivos,
  MODELOS_COM_LINK,
  OPCOES_DE_VALIDADE,
  parametrosDoRep09,
  situacaoDoErroPublico,
  VALIDADE_PADRAO,
} from '../features/relatorios/emitidos'
import {
  abrirImpacto,
  alternarQuadro,
  corpoDoRascunho,
  limiteDeLote,
  MAXIMO_DE_QUADROS,
  mudancaNoPeriodo,
  quadrosEscolhidos,
  rascunhoPronto,
} from '../features/relatorios/impacto'
import { TRILHO, bloqueioDoItem, itensDoTrilho } from '../sozinho/trilho'
import {
  dataErrada,
  datasInformadas,
  diasDesde,
  erroDasFases,
  fasePosicionada,
  fasesComData,
  motivosDoMovimento,
  mudarDeLugar,
  paraEditar,
  paraGravar,
  passaDoLimite,
  portfolioLigado,
  projetosDaFase,
  type FaseDoPortfolio,
  type MudancaDeFase,
  type ProjetoNoPortfolio,
} from '../features/portfolio/regras'
import { indiceDaSeta, tabDoGrupo } from '../componentes/setasNoGrupo'
import {
  CHAVES_MONTADAS as CHAVES_DO_STATUS,
  commitCurto as commitCurtoDoStatus,
  corDoEstado as corDoEstadoDoStatus,
  intervaloEmTexto,
  latenciaEmTexto,
  localParaIso,
  servicosDoGrupo,
  situacaoInicial,
} from '../features/admin/status'
import { faseDoCartao } from '../features/projetos/fase'
import { corpoDaAgenda, ESCOLHA_PADRAO, horaDaAgenda, nomeDoDia, podeNaAgenda } from '../features/relatorios/agenda'
import {
  alternarCampo,
  camposEscolhidos,
  clientesDosProjetos,
  MAXIMO_DE_FILTROS,
  parametrosDoFiltro,
  removerFiltro,
  salvarFiltro,
} from '../features/relatorios/listaLivre'
import { consultaDeMencao, inserirMencao, mencoesNoTexto, partesComMencoes, sugestoes } from '../features/cartao/mencoes'
import {
  alvoPelaAltura,
  aplicarLugar,
  compararNaColuna,
  contarFiltros,
  destinosAFrente,
  destinosDoMenu,
  faixasDeGrupo,
  filtrarNaTela,
  FILTROS_VAZIOS,
  gravarFiltros,
  ICONE_DA_CLASSE,
  lerFiltros,
  lugarAoSoltar,
  lugarPeloTeclado,
  ordenarColunas,
  parametrosDaVisao,
  providenciaDo,
  situacaoDoPrazo,
  temMarcaDaClasse,
  tempoDoCartao,
  colunasDeEntrada,
  regrasDo,
  validarDestino,
} from '../features/quadro/regras'
import { CATALOGOS, pt, type Chave } from '../i18n/mensagens'
import { FAIXAS_SAUDE, mostraSelo, podeMexerNaSaude } from '../features/projetos/saude'
import { itensDeCasos, rotuloDoCaso, SEM_CASO, termoDaBusca, vinculoDoCartao, vinculoDoCaso } from '../features/cartao/casos'
import { moverTipo, opcoesDeTipo, rotuloDoTipo, tipoInicial } from '../features/cartao/tiposDeCartao'
import type { CasoDoSrAdv, TipoDeCartao } from '../api/tipos'
import { chaveDoErro, interpolar, traducao } from '../i18n/texto'
import { deveRecarregar, marcarArrasto, quandoPuder, segundosDesde } from '../features/quadro/atualizacao'
import { aindaRola, direcaoDaRoda, type Medidas } from '../componentes/rolagemDosPopups'
import {
  ambienteAtual,
  ambienteAtualDaAba,
  camposDoGatilho,
  chaveDoEstado,
  chaveDoTipo,
  comV,
  corDoEstado,
  diaEMes,
  entregaVazia,
  filtrarVinculos,
  lerMapaDeAmbientes,
  linhaDoTempo,
  ordenarVinculos,
  propostasAbertas,
  seloDaProposta,
  seloDoAmbiente,
  textoDoAmbiente,
  textoDoMapa,
  tiposPresentes,
  trocarPosicao,
  urlDoHook,
} from '../features/devops/entrega'
import type { Ambiente, AmbienteDoCartao, EntregaDoCartao, Proposta, VinculoDeEntrega } from '../api/tipos'
import { comEsteira } from '../features/cartao/eficiencia'
import {
  acoesDoItem,
  camposDosLimites,
  chaveDigitada,
  chaveDoTipoDeEspera,
  commitCurto,
  corDaEspera,
  corpoDaDependencia,
  corpoDosLimites,
  duracaoCurta,
  FORM_DE_DEPENDENCIA_VAZIO,
  mostrarContador,
  nomeDaEspera,
  nomeDoItem,
  ordenarDependencias,
  textoDaCobertura,
  textoDaEspera,
  textoDoLimite,
} from '../features/devops/ondeEspera'
import { CATEGORIAS_BLOQUEIO, FONTES_INTEGRACAO, TIPOS_DE_DEPENDENCIA, TIPOS_DE_ESPERA, type Dependencia } from '../api/tipos'
import { GATILHOS_DE_REGRA } from '../api/tipos'
import { chaveDoMotivo, corDoNivel, fatiasDasFases, FASES, melhorou, valorDora } from '../features/metricas/entrega'
import { flagDoPainel, painelLigado, semSemanaFechada } from '../features/metricas/consultas'
import {
  API_DOS_PAINEIS_F5,
  arcosDoFluxo,
  eixoDoXmr,
  fraseDaSugestao,
  lerListaDePadroes,
  limitesDesenhados,
  MARCOS,
  nomeDoCaminho,
  parcelasDosAutores,
  REGRAS_XMR,
  rotuloDosLimites,
  semMudancas,
  SERIES_XMR,
  seriesComPiora,
  TIPOS_DE_SUGESTAO,
  type AlertaXmr,
  type Sugestao,
} from '../features/metricas/inteligencia'
import {
  acoesDaMudanca,
  camposDoMapa,
  chaveDaContagem,
  chaveDaSeveridade,
  chaveDoEstadoDaMudanca,
  chaveDoMotivoSemCartao,
  contaComoFalha,
  corDaSeveridade,
  corpoDoAjuste,
  corpoDoMapa,
  larguraDoSla,
  lerRepositorios,
  MOTIVOS_SEM_CARTAO,
  tomDoSla,
} from '../features/devops/demanda'
import { SEVERIDADES, TIPOS_DE_FABRICA, TIPOS_PUBLICADOS, type RegraDeSeveridade, type Severidade } from '../api/tipos'

let falhas = 0
let total = 0

function confere(nome: string, obtido: unknown, esperado: unknown): void {
  total += 1
  if (JSON.stringify(obtido) !== JSON.stringify(esperado)) {
    falhas += 1
    console.error(`FALHOU  ${nome}\n  obtido:   ${JSON.stringify(obtido)}\n  esperado: ${JSON.stringify(esperado)}`)
  }
}

// ----------------------------------------------------------------- o fluxo do modelo providencias
function coluna(
  id: string,
  position: number,
  segment: Coluna['segment'],
  kind: Coluna['kind'],
  extra: Partial<Coluna> = {},
): Coluna {
  return {
    id,
    board_id: 'q1',
    group_id: null,
    name: id,
    position,
    segment,
    kind,
    wip_min: null,
    wip_max: null,
    is_commitment_point: false,
    is_delivery_point: false,
    color: null,
    description: null,
    ...extra,
  }
}
const colunas = [
  coluna('fazendo', 2, 'downstream', 'activity', { wip_max: 3, group_id: 'g1' }),
  coluna('entrada', 0, 'upstream', 'queue'),
  coluna('a-fazer', 1, 'downstream', 'queue', { is_commitment_point: true, group_id: 'g1' }),
  coluna('aguardando', 3, 'downstream', 'queue'),
  coluna('entregue', 4, 'downstream', 'done', { is_delivery_point: true }),
]
function wip(contagens: Record<string, number>, grupo = 0, maxGrupo: number | null = null): SituacaoWip {
  return {
    board_id: 'q1',
    columns: Object.fromEntries(
      colunas.map((c) => [c.id, { count: contagens[c.id] ?? 0, min: null, max: c.wip_max, state: 'ok' as const, label: null }]),
    ),
    groups: { g1: { count: grupo, min: null, max: maxGrupo, state: 'ok', label: null } },
    flow: { count: 0, min: null, max: null, state: 'ok', label: null },
  }
}
function cartao(extra: Partial<Cartao> = {}): Cartao {
  return { column_id: 'entrada', envelope_state: 'opened', service_class: 'standard', tags: [], custom_fields: {}, ...extra } as Cartao
}

confere('ordem do fluxo: montante e depois posicao', ordenarColunas(colunas).map((c) => c.id), [
  'entrada',
  'a-fazer',
  'fazendo',
  'aguardando',
  'entregue',
])
confere('para frente pode', validarDestino(cartao(), 'a-fazer', colunas, wip({})), { estado: 'ok' })
confere('para tras nao', validarDestino(cartao({ column_id: 'fazendo' }), 'entrada', colunas, wip({})).motivo, 'mover.para_tras')
confere('mesma coluna: muda a ordem (NGK-129)', validarDestino(cartao(), 'entrada', colunas, wip({})), {
  estado: 'ok',
  motivo: 'mover.reordenar',
})
confere(
  'lacrado muda de ordem na propria coluna',
  validarDestino(cartao({ envelope_state: 'sealed' }), 'entrada', colunas, wip({})).estado,
  'ok',
)

// Politicas explicitas por coluna (NGK-159, PE3): so para a frente, so com o quadro valendo.
{
  const comPolitica = colunas.map((c) => (c.id === 'entrada' ? { ...c, exit_criteria: ['Entendido', 'Priorizado'] } : c))
  const quadro = (policies_active: boolean) => ({ policies_active }) as Quadro
  confere('sai da coluna com criterios: mostra os criterios', criteriosDaSaida(quadro(true), comPolitica, cartao(), 'a-fazer'), [
    'Entendido',
    'Priorizado',
  ])
  confere('quadro sem politica valendo: nada a marcar', criteriosDaSaida(quadro(false), comPolitica, cartao(), 'a-fazer'), [])
  confere('coluna sem criterios: nenhum passo a mais', criteriosDaSaida(quadro(true), comPolitica, cartao({ column_id: 'a-fazer' }), 'fazendo'), [])
  confere('para tras nao pede criterio', criteriosDaSaida(quadro(true), comPolitica, cartao({ column_id: 'a-fazer' }), 'entrada'), [])
  confere(
    'todo texto das politicas existe nas duas linguas',
    Object.keys(CATALOGOS['pt-BR']).filter((chave) => chave.startsWith('politica.') && !(chave in CATALOGOS.en)),
    [],
  )
}

// Saude da previsao do projeto (NGK-151, SP3–SP5): quem mexe, quando o selo aparece e os textos.
{
  const dono = { owner_id: 'u-dono' }
  confere('o dono mexe na saude', podeMexerNaSaude({ id: 'u-dono', role: 'editor' }, dono), true)
  confere('o administrador mexe na saude', podeMexerNaSaude({ id: 'outro', role: 'administrator' }, dono), true)
  confere('o master mexe na saude', podeMexerNaSaude({ id: 'outro', role: 'master' }, { owner_id: null }), true)
  confere('outro editor nao mexe', podeMexerNaSaude({ id: 'outro', role: 'editor' }, dono), false)
  confere('projeto sem dono: so o administrador', podeMexerNaSaude({ id: 'u-dono', role: 'editor' }, { owner_id: null }), false)
  const base = { chance: 72, p85_date: null, target_date: '2027-02-03', open_count: 4, start_date: null, computed_at: null }
  confere('selo com a rodada feita', mostraSelo({ ...base, enabled: true, band: 'yellow' }), true)
  confere('sem selo antes da rodada', mostraSelo({ ...base, enabled: true, band: null }), false)
  confere('sem selo desligada', mostraSelo({ ...base, enabled: false, band: null }), false)
  confere('sem selo sem a flag', mostraSelo(null), false)
  confere(
    'todo texto da saude existe nas duas linguas',
    [
      ...FAIXAS_SAUDE.map((f) => `saude.faixa.${f}`),
      'flag.forecast_health',
      'flag.forecast_health.dica',
      ...Object.keys(CATALOGOS['pt-BR']).filter((chave) => chave.startsWith('saude.')),
    ].filter((chave) => !(chave in CATALOGOS['pt-BR'] && chave in CATALOGOS.en)),
    [],
  )
}

// Ordem na coluna (NGK-129): sempre pelos vizinhos visiveis.
{
  const ids = (...lista: string[]) => lista.map((id) => ({ id }))
  const abcd = ids('A', 'B', 'C', 'D')
  confere('Alt+seta para cima: antes do vizinho de cima', lugarPeloTeclado(abcd, 'C', 'cima'), { before_card_id: 'B' })
  confere('Alt+seta para baixo: depois do vizinho de baixo', lugarPeloTeclado(abcd, 'B', 'baixo'), { after_card_id: 'C' })
  confere('Alt+Shift+seta para cima: antes do primeiro', lugarPeloTeclado(abcd, 'D', 'topo'), { before_card_id: 'A' })
  confere('Alt+Shift+seta para baixo: depois do ultimo', lugarPeloTeclado(abcd, 'A', 'fim'), { after_card_id: 'D' })
  confere(
    'nas pontas o teclado nao faz nada',
    [lugarPeloTeclado(abcd, 'A', 'cima'), lugarPeloTeclado(abcd, 'A', 'topo'), lugarPeloTeclado(abcd, 'D', 'baixo'), lugarPeloTeclado(abcd, 'D', 'fim')],
    [null, null, null, null],
  )
  confere('com filtro (C escondido), D sobe para antes de B', lugarPeloTeclado(ids('A', 'B', 'D'), 'D', 'cima'), { before_card_id: 'B' })
  confere('soltar na metade de cima de B', lugarAoSoltar(abcd, 'D', 'B', true), { before_card_id: 'B' })
  confere('soltar na metade de baixo de B', lugarAoSoltar(abcd, 'A', 'B', false), { after_card_id: 'B' })
  confere(
    'soltar onde ja esta nao grava',
    [lugarAoSoltar(abcd, 'B', 'C', true), lugarAoSoltar(abcd, 'B', 'A', false), lugarAoSoltar(abcd, 'B', 'B', true)],
    [null, null, null],
  )
  confere('soltar no vazio da celula: depois do ultimo', lugarAoSoltar(abcd, 'A', null, true), { after_card_id: 'D' })
  confere('o ultimo solto no vazio fica onde esta', lugarAoSoltar(abcd, 'D', null, true), null)
  const meios = [
    { id: 'A', meio: 100 },
    { id: 'B', meio: 200 },
    { id: 'C', meio: 300 },
  ]
  confere('no vao entre A e B: antes de B', alvoPelaAltura(meios, 150), { alvoId: 'B', antes: true })
  confere('acima de todos: antes do primeiro', alvoPelaAltura(meios, 10), { alvoId: 'A', antes: true })
  confere('no vazio embaixo: depois do ultimo', alvoPelaAltura(meios, 900), { alvoId: 'C', antes: false })
  confere('celula sem outros cartoes', alvoPelaAltura([], 50), { alvoId: null, antes: true })

  const naColuna = (id: string, position: number, column_id = 'x') => ({ id, key: `K-${id}`, position, column_id })
  const coluna = [naColuna('A', 0), naColuna('B', 1), naColuna('C', 2), naColuna('Z', 0, 'outra')]
  const ordem = (lista: ReturnType<typeof naColuna>[]) =>
    lista.filter((c) => c.column_id === 'x').sort(compararNaColuna).map((c) => c.id)
  confere('a tela antecipa a ordem nova (antes)', ordem(aplicarLugar(coluna, 'C', { before_card_id: 'A' })), ['C', 'A', 'B'])
  confere('a tela antecipa a ordem nova (depois)', ordem(aplicarLugar(coluna, 'A', { after_card_id: 'B' })), ['B', 'A', 'C'])
  confere(
    'a outra coluna nao muda',
    aplicarLugar(coluna, 'C', { before_card_id: 'A' }).find((c) => c.id === 'Z')?.position,
    0,
  )
  confere('empate de posicao: a chave decide', [naColuna('B', 0), naColuna('A', 0)].sort(compararNaColuna).map((c) => c.id), ['A', 'B'])

  confere(
    'marca da classe: so sem raias e nunca no Padrao',
    [temMarcaDaClasse('expedite', false), temMarcaDaClasse('expedite', true), temMarcaDaClasse('standard', false)],
    [true, false, false],
  )
  confere('icones das classes', ICONE_DA_CLASSE, { expedite: '⚡', fixed_date: '📅', intangible: '◌' })
}

// Reports, onda 4 (NGK-122): os extras.
{
  confere(
    'REP-15 fechado para quem nao administra; o resto fechado e o plano',
    [
      motivoDoFechado({ available: false, admin_only: true }, 'editor'),
      motivoDoFechado({ available: false, admin_only: true }, 'administrator'),
      motivoDoFechado({ available: false }, 'editor'),
      motivoDoFechado({ available: true, admin_only: true }, 'master'),
    ],
    ['papel', 'plano', 'plano', null],
  )
  // NGK-137 (DVO-16): a trilha de auditoria abre para master, administradores e auditores.
  confere(
    'REP-17 fechado para quem nao e auditor; aberto pela marca',
    [
      motivoDoFechado({ available: false, auditor_only: true }, 'editor'),
      motivoDoFechado({ available: false, auditor_only: true }, 'editor', true),
      motivoDoFechado({ available: false, auditor_only: true }, 'administrator'),
      motivoDoFechado({ available: true, auditor_only: true }, 'viewer', true),
    ],
    ['auditoria', 'plano', 'plano', null],
  )

  // REP-07: a lista livre de cartoes.
  confere(
    'os filtros da lista vao e voltam pela URL',
    parametrosDaBusca(new URLSearchParams('period=month&board_id=q1&column_id=c1&client=SR&service_class=expedite&tag=api&date_field=delivered&fields=card,tags')),
    {
      period: 'month',
      board_id: 'q1',
      column_id: 'c1',
      client: 'SR',
      service_class: 'expedite',
      tag: 'api',
      date_field: 'delivered',
      fields: 'card,tags',
    },
  )
  confere(
    'a lista nao precisa de quadro',
    [prontoParaPedir({ scope: 'cards' }, { period: 'week' }), prontoParaPedir({ scope: 'cards' }, { period: 'custom' })],
    [true, false],
  )
  confere('sem escolha, as colunas padrao', camposEscolhidos(undefined), ['card', 'column', 'project', 'service_class', 'assignee', 'created', 'delivered'])
  confere('colunas na ordem fixa, sem as desconhecidas', camposEscolhidos('lead_time,card,nada,tags'), ['card', 'tags', 'lead_time'])
  confere('ligar uma coluna', alternarCampo('card,tags', 'board'), 'card,board,tags')
  confere('desligar uma coluna', alternarCampo('card,tags', 'tags'), 'card')
  confere('a tabela nunca fica sem coluna', alternarCampo('card', 'card'), 'card')
  confere('os clientes dos projetos, sem repetir', clientesDosProjetos([{ client_name: 'Zeta' }, { client_name: 'Alfa' }, { client_name: 'Zeta' }, {}]), ['Alfa', 'Zeta'])

  const p = { period: 'month' as const, board_id: 'q1', tag: 'api', fields: 'card,tags' }
  const um = salvarFiltro([], 'API', p)
  confere('salvar guarda o nome, os filtros e as colunas', um, [{ name: 'API', params: { period: 'month', board_id: 'q1', tag: 'api', fields: 'card,tags' } }])
  confere('o mesmo nome substitui no lugar', salvarFiltro([...(um ?? []), { name: 'Outro', params: {} }], 'api', { period: 'week' })?.map((f) => f.name), ['api', 'Outro'])
  confere('nome vazio nao salva', salvarFiltro([], '  ', p), null)
  const cheia = Array.from({ length: MAXIMO_DE_FILTROS }, (_, i) => ({ name: `F${i}`, params: {} }))
  confere('com 20 salvos, um nome novo nao cabe', salvarFiltro(cheia, 'Novo', p), null)
  confere('com 20 salvos, o mesmo nome ainda substitui', salvarFiltro(cheia, 'F3', p)?.length, MAXIMO_DE_FILTROS)
  confere('apagar um salvo', removerFiltro(um ?? [], 'API'), [])
  confere('reabrir um salvo', parametrosDoFiltro({ name: 'x', params: { tag: 'api', fields: 'card' } }), { period: 'week', tag: 'api', fields: 'card' })

  // REP-14: a coluna da homologacao vai para o emitido e para a agenda.
  confere(
    'emitir o REP-14 leva a coluna escolhida',
    corpoDaEmissao('homologation_acceptance', { period: 'month', board_id: 'q1', column_id: 'c9' }),
    { template: 'homologation_acceptance', period: 'month', board_id: 'q1', column_id: 'c9' },
  )
  confere(
    'agendar o REP-14 leva a coluna escolhida',
    corpoDaAgenda('homologation_acceptance', { period: 'week', board_id: 'q1', column_id: 'c9' }, ESCOLHA_PADRAO),
    { template: 'homologation_acceptance', cadence: 'weekly', hour: 8, weekday: 0, board_id: 'q1', column_id: 'c9' },
  )
}

// Agenda dos relatorios (NGK-121, R25, R33).
{
  confere('a agenda padrao: toda segunda as 8h', ESCOLHA_PADRAO, { cadence: 'weekly', weekday: 0, day: 1, hour: 8 })
  confere(
    'corpo semanal leva o dia da semana e o escopo',
    corpoDaAgenda('delivery_review', { period: 'week', board_id: 'q1', date: '2026-11-02' }, { cadence: 'weekly', weekday: 2, day: 1, hour: 9 }),
    { template: 'delivery_review', cadence: 'weekly', hour: 9, weekday: 2, board_id: 'q1' },
  )
  confere(
    'corpo mensal leva o dia do mes e os projetos em lista',
    corpoDaAgenda('hours', { period: 'month', project_ids: 'p1,p2' }, { cadence: 'monthly', weekday: 0, day: 5, hour: 8 }),
    { template: 'hours', cadence: 'monthly', hour: 8, day: 5, project_ids: ['p1', 'p2'] },
  )
  confere('dias da semana na lingua da tela', [nomeDoDia(0, 'pt-BR'), nomeDoDia(6, 'en')], ['segunda-feira', 'Sunday'])
  confere('hora com dois digitos', [horaDaAgenda(8), horaDaAgenda(17)], ['08:00', '17:00'])
  const dono = { owner: { id: 'u1', name: 'Ana' } }
  confere('o dono pausa e muda', podeNaAgenda(dono, { id: 'u1', role: 'editor' }), { pausar: true, mudar: true })
  confere('o administrador so pausa a dos outros', podeNaAgenda(dono, { id: 'u2', role: 'administrator' }), { pausar: true, mudar: false })
  confere('os demais nem pausam', podeNaAgenda(dono, { id: 'u3', role: 'viewer' }), { pausar: false, mudar: false })
}

// Mencao em comentario (NGK-126, R29).
{
  const pessoas = [
    { id: 'u1', name: 'Yuki Tanaka' },
    { id: 'u2', name: 'João Silva' },
    { id: 'u3', name: 'Ana' },
    { id: 'u4', name: 'Ana Paula' },
  ]
  confere('@ no comeco abre a lista', consultaDeMencao('@yu', 3), { inicio: 0, termo: 'yu' })
  confere('@ depois de espaco abre', consultaDeMencao('oi @jo', 6), { inicio: 3, termo: 'jo' })
  confere('e-mail nao abre a lista', consultaDeMencao('paulo@grupo', 11), null)
  confere('quebra de linha fecha a lista', consultaDeMencao('@yu\nok', 6), null)
  confere('so o @ lista todos', sugestoes(pessoas, '').map((p) => p.id), ['u1', 'u2', 'u3', 'u4'])
  confere('sem acento acha o João', sugestoes(pessoas, 'joao').map((p) => p.id), ['u2'])
  confere('o sobrenome tambem acha', sugestoes(pessoas, 'tan').map((p) => p.id), ['u1'])
  confere('nome com espaco continua achando', sugestoes(pessoas, 'Ana P').map((p) => p.id), ['u4'])
  confere('escolher troca o @termo pelo @Nome', inserirMencao('oi @yu tudo', 3, 6, 'Yuki Tanaka'), {
    texto: 'oi @Yuki Tanaka  tudo',
    cursor: 16,
  })
  confere(
    'apagar o @Nome desfaz o aviso',
    mencoesNoTexto('so @Ana aqui', [pessoas[2]!, pessoas[0]!]),
    ['u3'],
  )
  confere(
    'destaque: o nome mais longo vence',
    partesComMencoes('oi @Ana Paula e @Ana!', ['Ana', 'Ana Paula']),
    [
      { texto: 'oi ', mencao: false },
      { texto: '@Ana Paula', mencao: true },
      { texto: ' e ', mencao: false },
      { texto: '@Ana', mencao: true },
      { texto: '!', mencao: false },
    ],
  )
}
confere(
  'lacrado nao se move',
  validarDestino(cartao({ envelope_state: 'sealed' }), 'a-fazer', colunas, wip({})).motivo,
  'mover.lacrado',
)
// OH1 (NGK-245): cartao de projeto em espera nao muda de coluna; so de ordem na propria.
{
  const espera = regrasDo({ allow_rework: true }, [{ id: 'p-parado' }])
  const parado = (extra: Partial<Cartao> = {}) => cartao({ column_id: 'a-fazer', project_id: 'p-parado', ...extra })
  const motivo = (c: Cartao, destino: string) => validarDestino(c, destino, colunas, wip({}), espera).motivo
  confere('em espera: nem para frente', motivo(parado(), 'fazendo'), 'mover.projeto_em_espera')
  confere('em espera: nem para tras', motivo(parado(), 'entrada'), 'mover.projeto_em_espera')
  confere('em espera: nem o lacrado', motivo(parado({ envelope_state: 'sealed' }), 'fazendo'), 'mover.projeto_em_espera')
  confere('em espera: a ordem na coluna segue livre', motivo(parado(), 'a-fazer'), 'mover.reordenar')
  confere('em espera: o cartao de outro projeto anda', validarDestino(cartao({ project_id: 'p-ativo' }), 'a-fazer', colunas, wip({}), espera), {
    estado: 'ok',
  })
  confere('em espera: o cartao sem projeto anda', validarDestino(cartao(), 'a-fazer', colunas, wip({}), espera), { estado: 'ok' })
  confere('em espera: a entrada e a primeira coluna', colunasDeEntrada(colunas).map((c) => c.id), ['entrada'])
  const comEnvelope = [coluna('lacrados', -1, 'upstream', 'envelope'), ...colunas]
  confere('em espera: a entrada inclui os envelopes', colunasDeEntrada(comEnvelope).map((c) => c.id), ['lacrados', 'entrada'])
  confere('em espera: o erro da API tem texto', chaveDoErro('project_on_hold', 409), 'erro.project_on_hold')
}
// DV5 (NGK-132): sob a politica `block` do produto vale a regra de antes.
const barrar = { politica: 'block' as const, volta: false }
confere('coluna cheia recusa (block)', validarDestino(cartao({ column_id: 'a-fazer' }), 'fazendo', colunas, wip({ fazendo: 3 }), barrar), {
  estado: 'invalido',
  motivo: 'mover.coluna_cheia',
})
confere(
  'urgente passa na coluna cheia, com aviso (block)',
  validarDestino(cartao({ column_id: 'a-fazer', service_class: 'expedite' }), 'fazendo', colunas, wip({ fazendo: 3 }), barrar),
  { estado: 'aviso', motivo: 'mover.expedite_passa' },
)
// DV4 (NGK-132): por padrao o WIP so sinaliza; a coluna e o grupo cheios deixam passar com aviso.
confere('coluna cheia passa e sinaliza (signal)', validarDestino(cartao({ column_id: 'a-fazer' }), 'fazendo', colunas, wip({ fazendo: 3 })), {
  estado: 'aviso',
  motivo: 'mover.acima_do_wip',
})
confere('grupo cheio passa e sinaliza (signal)', validarDestino(cartao(), 'a-fazer', colunas, wip({}, 4, 4)), {
  estado: 'aviso',
  motivo: 'mover.acima_do_wip',
})
confere('regras do quadro: padrao sinaliza e nao volta', regrasDo({}), { politica: 'signal', volta: false })
confere('regras do quadro: block e volta', regrasDo({ wip_policy: 'block', allow_rework: true }), { politica: 'block', volta: true })
// DV6 (NGK-132): com a volta liberada, para tras vira devolucao; entregue nao volta.
const volta = { politica: 'signal' as const, volta: true }
confere('volta liberada: para tras e devolucao', validarDestino(cartao({ column_id: 'fazendo' }), 'a-fazer', colunas, wip({}), volta), {
  estado: 'aviso',
  motivo: 'mover.devolucao',
  devolucao: true,
})
confere(
  'volta liberada: devolucao para coluna cheia continua devolucao',
  validarDestino(cartao({ column_id: 'aguardando' }), 'fazendo', colunas, wip({ fazendo: 3 }), volta).devolucao,
  true,
)
confere(
  'volta liberada sob block: coluna cheia recusa a devolucao',
  validarDestino(cartao({ column_id: 'aguardando' }), 'fazendo', colunas, wip({ fazendo: 3 }), { politica: 'block', volta: true }).motivo,
  'mover.coluna_cheia',
)
confere(
  'entregue nao volta (coluna de entrega)',
  validarDestino(cartao({ column_id: 'entregue' }), 'fazendo', colunas, wip({}), volta).motivo,
  'mover.entregue_nao_volta',
)
confere(
  'entregue nao volta (data de entrega)',
  validarDestino(cartao({ column_id: 'aguardando', delivered_at: '2026-12-01T00:00:00Z' }), 'fazendo', colunas, wip({}), volta).motivo,
  'mover.entregue_nao_volta',
)
confere('volta liberada: menu mostra as anteriores', destinosDoMenu(cartao({ column_id: 'fazendo' }), colunas, volta).map((c) => c.id), [
  'entrada',
  'a-fazer',
  'aguardando',
  'entregue',
])
confere('entregue: menu sem devolucao', destinosDoMenu(cartao({ column_id: 'entregue' }), colunas, volta).map((c) => c.id), [])
confere(
  'ultima vaga avisa',
  validarDestino(cartao({ column_id: 'a-fazer' }), 'fazendo', colunas, wip({ fazendo: 2 })).motivo,
  'mover.no_limite',
)
confere(
  'grupo cheio recusa quem vem de fora (block)',
  validarDestino(cartao(), 'a-fazer', colunas, wip({}, 4, 4), barrar).motivo,
  'mover.grupo_cheio',
)
confere(
  'dentro do mesmo grupo o grupo nao conta',
  validarDestino(cartao({ column_id: 'a-fazer' }), 'fazendo', colunas, wip({ fazendo: 0 }, 4, 4)).estado,
  'ok',
)
confere('menu de mover: so a frente', destinosAFrente(cartao({ column_id: 'fazendo' }), colunas).map((c) => c.id), [
  'aguardando',
  'entregue',
])
confere('faixas de grupo contiguas', faixasDeGrupo(ordenarColunas(colunas)), [
  { grupoId: null, inicio: 0, tamanho: 1 },
  { grupoId: 'g1', inicio: 1, tamanho: 2 },
  { grupoId: null, inicio: 3, tamanho: 2 },
])

// ----------------------------------------------------------------- filtros na URL
const filtros = lerFiltros(new URLSearchParams('projeto=p1&classe=expedite,fixed_date&bloqueado=1&q=extrato&cartao=c9'))
confere(
  'le os filtros',
  [filtros.projeto, filtros.classes, filtros.bloqueado, filtros.texto],
  ['p1', ['expedite', 'fixed_date'], true, 'extrato'],
)
confere('conta os filtros ativos', contarFiltros(filtros), 4)
confere(
  'grava sem apagar o resto da URL (o cartao aberto)',
  gravarFiltros(new URLSearchParams('cartao=c9&segmento=upstream'), { ...FILTROS_VAZIOS, tipo: 'failure' }).toString(),
  'cartao=c9&segmento=upstream&tipo=failure',
)
confere('servidor filtra o resto; a classe filtra na tela', parametrosDaVisao(filtros), {
  project_id: 'p1',
  is_blocked: true,
  q: 'extrato',
})
confere(
  'classe filtra na tela',
  filtrarNaTela([cartao({ service_class: 'standard' }), cartao({ service_class: 'expedite' })], filtros).map(
    (c) => c.service_class,
  ),
  ['expedite'],
)

// ----------------------------------------------------------------- sinais do cartao
// Selo "12 d" e barra (24/11/2026): verde ate 70% do SLE, ambar ate o SLE, vermelho alem.
confere('tempo sem idade', tempoDoCartao(null, 25), null)
confere('tempo sem SLE: selo neutro', tempoDoCartao(10.4, null), { dias: 10, situacao: 'neutro', fracao: null, pct: null })
confere('tempo: 12 de 25 dias e 48%', tempoDoCartao(12, 25)?.pct, 48)
confere(
  'tempo: ok, atencao (70% e no SLE), risco (alem)',
  [tempoDoCartao(17, 25), tempoDoCartao(17.5, 25), tempoDoCartao(25, 25), tempoDoCartao(25.4, 25)].map((x) => x?.situacao),
  ['ok', 'atencao', 'atencao', 'risco'],
)
confere(
  'prazo vencido, proximo, em dia',
  [
    situacaoDoPrazo('2026-10-16', '2026-10-17'),
    situacaoDoPrazo('2026-10-20T00:00:00Z', '2026-10-17'),
    situacaoDoPrazo('2026-11-30', '2026-10-17'),
    situacaoDoPrazo(null, '2026-10-17'),
  ],
  ['vencido', 'proximo', 'em_dia', null],
)
// O cartao de verdade, desenhado (PPLAT-562): todo cartao com prazo mostra a data e o aviso, em
// qualquer classe e formato; ate a rc.30 so a "Data fixa" mostrava, e um prazo real passou batido.
{
  const HOJE = '2026-12-23'
  const NAVEGADOR = { createHref: String, go: () => undefined, push: () => undefined, replace: () => undefined }
  const FORMATOS = { completo: {}, compacto: { compacto: true }, lacrado: {} } as const
  type Formato = keyof typeof FORMATOS
  /** O que quem ve e quem ouve recebem: a cor e a dica do selo, a data, e o trecho lido pelo leitor de tela. */
  const prazoDesenhado = (extra: Partial<Cartao>, formato: Formato = 'completo') => {
    const dados = cartao({
      id: 'c1',
      key: 'TST-1',
      title: 'Contestar',
      due_date: null,
      ...(formato === 'lacrado' ? { envelope_state: 'sealed' as const } : {}),
      ...extra,
    })
    const mini = createElement(CartaoMini, {
      cartao: dados,
      sleDias: null,
      hoje: HOJE,
      podeArrastar: false,
      abrir: () => undefined,
      menuMover: () => undefined,
      ...FORMATOS[formato],
    })
    const idioma = createElement(ProvedorIdiomaFixo, { idioma: 'pt-BR', children: mini })
    const nagare = createElement(ProvedorNagare, { modo: 'sozinho', produto: 'nagare', nomeProduto: 'Nagare', children: idioma })
    const html = renderToStaticMarkup(createElement(Router, { location: '/', navigator: NAVEGADOR, children: nagare }))
    const selo = /<span class="ng-prazo ([^"]*)" title="([^"]*)">([^<]*)<\/span>/.exec(html)
    const lido = /class="visualmente-oculto">([^<]*)</.exec(html)?.[1] ?? ''
    return { selo: selo ? selo.slice(1, 4) : null, lido: /(?:Prazo vencido|Vence em até 3 dias|No prazo|Prazo): [\d/]+/.exec(lido)?.[0] ?? null }
  }
  const casos = {
    vencido: ['2026-12-22', { selo: ['vencido', 'Prazo vencido', '22/12/2026'], lido: 'Prazo vencido: 22/12/2026' }],
    'vence hoje': ['2026-12-23', { selo: ['proximo', 'Vence em até 3 dias', '23/12/2026'], lido: 'Vence em até 3 dias: 23/12/2026' }],
    'vence em 3 dias': ['2026-12-26T00:00:00Z', { selo: ['proximo', 'Vence em até 3 dias', '26/12/2026'], lido: 'Vence em até 3 dias: 26/12/2026' }],
    'em dia': ['2026-12-27', { selo: ['em_dia', 'No prazo', '27/12/2026'], lido: 'No prazo: 27/12/2026' }],
    'sem prazo': [null, { selo: null, lido: null }],
  } as const
  for (const service_class of CLASSES)
    for (const formato of Object.keys(FORMATOS) as Formato[])
      for (const [nome, [due_date, esperado]] of Object.entries(casos))
        confere(`prazo no cartao: ${service_class}, ${formato}, ${nome} (PPLAT-562)`, prazoDesenhado({ service_class, due_date }, formato), esperado)
  // No compacto a linha quebra em vez de cortar a data na borda (decisao do Paulo, 24/12/2026).
  confere(
    'compacto: a linha quebra quando nao cabe (PPLAT-562)',
    /\.ng-cartao\.compacto \.ng-cartao-topo \{[^}]*flex-wrap: (\w+)/.exec(CSS_DO_NAGARE)?.[1],
    'wrap',
  )
  // O entregue mostra so a data, sem aviso, em toda classe (decisao do Paulo, 23/12/2026).
  const delivered_at = '2026-12-21T10:00:00Z'
  for (const service_class of CLASSES)
    for (const formato of ['completo', 'compacto'] as const) {
      for (const due_date of ['2026-12-22', '2026-12-24', '2027-01-30']) {
        const dia = due_date.split('-').reverse().join('/')
        confere(`prazo do entregue: ${service_class}, ${formato}, ${due_date} (PPLAT-562)`, prazoDesenhado({ service_class, due_date, delivered_at }, formato), {
          selo: ['entregue', 'Prazo', dia],
          lido: `Prazo: ${dia}`,
        })
      }
      confere(`entregue sem prazo: ${service_class}, ${formato} (PPLAT-562)`, prazoDesenhado({ service_class, delivered_at }, formato), { selo: null, lido: null })
    }
}
const daProvidencia = cartao({
  tags: ['providencia', 'resolvido-na-origem'],
  custom_fields: { pampufa: { providencia_id: 'p', servico: 'financeiro', tipo: 'extrato_atrasado', url: 'http://gw/x' } },
})
confere('cartao de providencia (NG8/NG11)', providenciaDo(daProvidencia), {
  url: 'http://gw/x',
  servico: 'financeiro',
  tipo: 'extrato_atrasado',
  resolvidaNaOrigem: true,
})
confere('cartao comum nao e providencia', providenciaDo(cartao()), null)
confere(
  'fases do projeto',
  [
    faseDoCartao({ envelope_state: 'sealed', committed_at: null, delivered_at: null }),
    faseDoCartao({ envelope_state: 'opened', committed_at: null, delivered_at: null }),
    faseDoCartao({ envelope_state: 'opened', committed_at: 'x', delivered_at: null }),
    faseDoCartao({ envelope_state: 'opened', committed_at: 'x', delivered_at: 'y' }),
  ],
  ['lacrados', 'descoberta', 'andamento', 'entregues'],
)

// ----------------------------------------------------------------- portugues e ingles (17/10/2026)
const chaves = Object.keys(pt) as Chave[]
const marcas = (texto: string) => (texto.match(/\{\w+\}/g) ?? []).sort()
confere('ingles tem toda chave do portugues', chaves.filter((c) => !(c in CATALOGOS.en)), [])
confere('nenhum texto vazio', chaves.filter((c) => !CATALOGOS.en[c].trim() || !pt[c].trim()), [])
confere(
  'mesmos marcadores nas duas linguas',
  chaves.filter((c) => JSON.stringify(marcas(pt[c])) !== JSON.stringify(marcas(CATALOGOS.en[c]))),
  [],
)
confere(
  'interpola',
  interpolar('Mover {chave} para {coluna}', { chave: 'SRADV-101', coluna: 'Fazendo' }),
  'Mover SRADV-101 para Fazendo',
)
confere('marcador sem valor fica', interpolar('{a} e {b}', { a: 1 }), '1 e {b}')
confere('texto em portugues', traducao('pt-BR').t('mover.entregue', { chave: 'SRADV-101' }), 'SRADV-101 entregue.')
confere('texto em ingles', traducao('en').t('mover.entregue', { chave: 'SRADV-101' }), 'SRADV-101 delivered.')
confere(
  'data de negocio sem fuso',
  [traducao('pt-BR').data('2026-10-17'), traducao('en').data('2026-10-17')],
  ['17/10/2026', '10/17/2026'],
)
confere('erro pelo codigo da API', chaveDoErro('flow_locked', 409), 'erro.flow_locked')
{
  const erro = (codigo: string) => new ErroApi({ title: 'x', status: 400, codigo } as ConstructorParameters<typeof ErroApi>[0])
  confere('previsao sem semana fechada tem texto proprio (KAWA-103)', chaveDoErro('forecast_failed', 400), 'erro.forecast_failed')
  confere(
    'so o forecast_failed vira aviso; outra falha continua erro (KAWA-103)',
    [semSemanaFechada(erro('forecast_failed')), semSemanaFechada(erro('outro')), semSemanaFechada(new TypeError('x')), semSemanaFechada(null)],
    [true, false, false, false],
  )
}
confere('erro do pampufa pelo codigo', chaveDoErro('nagare.responsavel_sem_papel', 422), 'erro.nagare.responsavel_sem_papel')
confere('403 sem traducao', chaveDoErro('algo_novo', 403), 'erro.forbidden')
confere('codigo desconhecido usa a mensagem do servidor', chaveDoErro('algo_novo', 409), null)

// ----------------------------------------------------------------- N3: dois modos
confere('modo pelo caminho', [modoDoCaminho('/grupo-sr/sr-adv/tarefas'), modoDoCaminho('/quadro/1'), modoDoCaminho('/nagare/kanban/metricas')], [
  'plataforma',
  'sozinho',
  'sozinho',
])
confere('chave de exemplo pela sigla do produto (SR GJ 4.6)', ['sr-gj', 'sr-adv', 'batoom', 'nagare'].map(exemploDeChave), ['SRGJ', 'SRADV', 'BATOOM', 'PROJ'])
confere('base do Nagare sozinho', [baseDoSozinho('/nagare/kanban/quadro'), baseDoSozinho('/quadro'), baseDoSozinho('/nagarex'), baseDoSozinho('/nagare/board')], ['/nagare/kanban', '', '', '/nagare'])
confere('rotas nos dois modos', [montarRota('plataforma', 'sr-adv', 'quadro/1'), montarRota('sozinho', 'nagare', 'quadro/1'), montarRota('sozinho', 'nagare', ''), montarRota('sozinho', 'nagare', 'admin/usuarios'), montarRota('sozinho', 'nagare', 'metricas/q1')], [
  '/sr-adv/tarefas/quadro/1',
  '/board/1',
  '/',
  '/admin/users',
  '/metrics/q1',
])
confere(
  'endereco do cartao pela chave (24/11/2026)',
  [
    rotaDoCartao('sozinho', 'nagare', 'PPLAT-404'),
    rotaDoCartao('sozinho', 'sr-adv', 'SRADV-101'),
    rotaDoCartao('plataforma', 'sr-adv', 'SRADV-101'),
    montarRota('sozinho', 'nagare', 'cartao/PPLAT-404'),
  ],
  ['/card/PPLAT-404', '/sr-adv/card/SRADV-101', '/sr-adv/tarefas/cartao/SRADV-101', '/card/PPLAT-404'],
)
confere('links da tela antiga', ['#/board/abc', '#/metrics/q1', '#/admin/plans', '#/login', '#/x'].map(rotaDoLinkAntigo), [
  '/board/abc',
  '/metrics/q1',
  '/admin/plans',
  '/sign-in',
  null,
])
confere('tema efetivo', [temaEfetivo('system', true), temaEfetivo('system', false), temaEfetivo('dark', false)], ['dark', 'light', 'dark'])
confere(
  'trilho: plano e papel',
  [
    bloqueioDoItem({ flag: 'simulator', capacidade: 'simulator_boards' }, { simulator: false }, { simulator_boards: true }),
    bloqueioDoItem({ flag: 'simulator', capacidade: 'simulator_boards' }, { simulator: true }, {}),
    bloqueioDoItem({ capacidade: 'manage_users' }, {}, { manage_users: true }),
  ],
  ['plano', 'papel', null],
)
confere('simulador e admin so no Nagare sozinho', ['g s', 'g a', 'g m', 'g b', '/', 'Enter'].map(ehSoDoNagare), [true, true, false, false, false, false])
// NGK-149: o Portfolio so aparece com a flag ligada; desligado, o menu e o de sempre, sem cadeado.
confere(
  'o trilho tem as seis telas (Reports desde 24/11/2026), e o portfolio so ligado (NGK-149)',
  ([{}, { project_portfolio: false }, { project_portfolio: true }] as Record<string, boolean>[]).map((flags) => itensDoTrilho(flags).map((i) => i.caminho)),
  [
    ['quadro', 'projetos', 'metricas', 'relatorios', 'simulador', 'admin'],
    ['quadro', 'projetos', 'metricas', 'relatorios', 'simulador', 'admin'],
    ['quadro', 'projetos', 'portfolio', 'metricas', 'relatorios', 'simulador', 'admin'],
  ],
)

// ----------------------------------------------------------------- N3: metricas
confere('janela de 90 dias', janela('90d', '2026-10-17', null), { from: '2026-07-19', to: '2026-10-17' })
confere('janela "tudo" desde a criacao do quadro', janela('all', '2026-10-17', '2026-06-18T10:00:00Z'), { from: '2026-06-18', to: '2026-10-17' })
// NGK-123: periodo livre de/ate; lado vazio cai no padrao e datas trocadas se desviram
confere('periodo livre', janela('custom', '2026-11-30', null, { de: '2026-11-01', ate: '2026-11-15' }), { from: '2026-11-01', to: '2026-11-15' })
confere('periodo livre so com o fim', janela('custom', '2026-11-30', null, { ate: '2026-11-15' }), { from: '2026-09-01', to: '2026-11-15' })
confere('periodo livre trocado', janela('custom', '2026-11-30', null, { de: '2026-11-20', ate: '2026-11-02' }), { from: '2026-11-02', to: '2026-11-20' })
const tPt = traducao('pt-BR')
confere('indicador em dias', formatarIndicador(34.75, 'days', tPt.numero), { valor: '35', unidade: 'd' })
confere('indicador curto com decimal', formatarIndicador(4.24, 'cards/week', tPt.numero), { valor: '4,2', unidade: '/sem' })
confere('indicador percentual', formatarIndicador(28.25, 'percent', tPt.numero), { valor: '28%', unidade: '' })
confere('indicador vazio', formatarIndicador(null, 'days', tPt.numero), { valor: '—', unidade: '' })
confere('KMM: percentis', valorKmm({ p50: 31.1, p85: 55.3 }, tPt.numero), 'P50 31,1 · P85 55,3')
confere('KMM: mix', valorKmm([{ key: 'standard', label: 'Padrão', pct: 71.2 }], tPt.numero), 'Padrão 71%')
confere('KMM: vazio', valorKmm(null, tPt.numero), '—')
confere('escala redonda', eixoRedondo(0, 47).marcas, [0, 10, 20, 30, 40, 50])
confere('passo redondo', [passoRedondo(7), passoRedondo(230), passoRedondo(0)], [2, 50, 1])

// ----------------------------------------------------------------- N3: simulador
const linha = (nome: string, p85: number | null, vazao: number) => ({ name: nome, avg_wip: 1, delivered: 1, lead_time_avg: 1, lead_time_p85: p85, flow_efficiency_pct: 1, throughput_per_week: vazao })
confere(
  'melhor configuracao: menor p85 entre as que mantem a vazao',
  melhorLinha([linha('livre', 22, 8.3), linha('justo', 14, 8.1), linha('apertado', 9, 0.9), linha('sem dados', null, 9)]),
  1,
)
confere('mix rebalanceado soma 100', Object.values(rebalancear({ expedite: 8, standard: 70, fixed_date: 12, intangible: 10 }, 'expedite', 30)).reduce((a, b) => a + b, 0), 100)
confere('mix rebalanceado guarda a escolha', rebalancear({ expedite: 8, standard: 70, fixed_date: 12, intangible: 10 }, 'expedite', 30).expedite, 30)

// ----------------------------------------------------------------- N3: eficiencia do cartao (aba Historico)
// A conta e da API (o Kawa, KAWA-104): a tela so passa os totais adiante.
const totaisDoFluxo = { touch_seconds: 3 * 86_400, wait_seconds: 2 * 86_400, envelope_seconds: 86_400, flow_efficiency_pct: 60 }
confere('eficiencia: os totais da API, com o envelope a parte', eficienciaDosTotais(totaisDoFluxo), {
  trabalhoS: 3 * 86_400,
  esperaS: 2 * 86_400,
  envelopeS: 86_400,
  pct: 60,
})
confere('eficiencia sem tempo medido', eficienciaDosTotais({ touch_seconds: 0, wait_seconds: 0, envelope_seconds: 0, flow_efficiency_pct: null }).pct, null)

// ----------------------------------------------------------------- N3: administracao (travas da tela antiga)
const master = { id: 'm1', role: 'master' }
confere(
  'travas',
  [
    travaDoUsuario(master, { id: 'm1', role: 'master', is_active: true }, 2),
    travaDoUsuario({ id: 'a1', role: 'administrator' }, { id: 'm1', role: 'master', is_active: true }, 2),
    travaDoUsuario(master, { id: 'm2', role: 'master', is_active: true }, 1),
    travaDoUsuario(master, { id: 'e1', role: 'editor', is_active: true }, 1),
  ],
  ['admin.trava_voce', 'admin.trava_master', 'admin.trava_ultimo_master', null],
)

// Horas (GJ-4) e a leitura por pessoa (D45)
confere('horas em texto', [horasEmTexto(90), horasEmTexto(60), horasEmTexto(45)], ['1h30', '1h', '45min'])
confere('minutos do que se digita', ['1:30', '1h30', '1,5', '45min', '2', 'abc', '25:00'].map(minutosDeTexto), [90, 90, 90, 45, 120, null, null])
confere('no prazo', [textoNoPrazo({ on_time: 2, late: 1 }), textoNoPrazo({ on_time: 0, late: 0 })], ['2 de 3 (67%)', '—'])
confere('periodo padrao: do dia 1 a hoje', periodoPadrao(new Date(2026, 10, 6)), { de: '2026-11-01', ate: '2026-11-06' })

// ------------------------------------------- listas com filtro e numeros clicaveis (regra geral de 09/11/2026)
{
  const itens = [
    { id: 'p1', nome: 'SRA · Ação Cível' },
    { id: 'p2', nome: 'GJ · Gestão Jurídica', detalhe: 'sarah@exemplo.com' },
    { id: 'p3', nome: 'LOJ · Loja Batoom' },
  ]
  confere('lista: texto de busca', textoDeBusca('  Gestão   JURÍDICA '), 'gestao juridica')
  confere('lista: filtro sem acento e em qualquer ordem', filtrarDaCaixa(itens, 'civel acao').map((i) => i.id), ['p1'])
  confere('lista: filtro pelo detalhe', filtrarDaCaixa(itens, 'sarah').map((i) => i.id), ['p2'])
  confere('lista: opcao vazia so sem filtro', [opcoesDaCaixa(itens, '', true).length, opcoesDaCaixa(itens, 'loja', true).length, opcoesDaCaixa(itens, '', false).length], [4, 1, 3])
  confere('lista: setas param nas pontas', [proximoIndice(0, -1, 3), proximoIndice(2, 1, 3), proximoIndice(1, 1, 3), proximoIndice(0, 1, 0)], [0, 2, 2, 0])

  const projeto = (id: string, archived = false) => ({ id, key: id.toUpperCase(), name: `Projeto ${id}`, archived }) as Projeto
  const projetos = [projeto('a'), projeto('b', true), projeto('c')]
  confere('projetos: sem arquivado nem o excluido', itensDeProjetos(projetos, '', 'c').map((i) => i.nome), ['A · Projeto a'])
  confere('projetos: o escolhido arquivado continua', itensDeProjetos(projetos, 'b').map((i) => i.id), ['a', 'b', 'c'])
  const quadro = (id: string, archived = false, read_only = false) => ({ id, name: `Quadro ${id}`, archived, read_only }) as Quadro
  const quadros = [quadro('q1'), quadro('q2', true), quadro('q3', false, true)]
  confere('quadros: so os que recebem cartao', itensDeQuadros(quadros).map((i) => i.id), ['q1'])
  confere('trocador: so leitura no detalhe', itensDoTrocadorDeQuadro(quadros, 'só leitura').map((i) => [i.id, i.detalhe]), [['q1', null], ['q3', 'só leitura']])
  confere(
    'pessoas: e-mail no detalhe e o atual fora da lista',
    itensDePessoas([{ id: 'u1', name: 'Sarah', email: 's@x.com' }], { id: 'u9', nome: 'Antiga' }),
    [{ id: 'u1', nome: 'Sarah', detalhe: 's@x.com' }, { id: 'u9', nome: 'Antiga' }],
  )
  const eu = (manage_boards: boolean, multi_project = true) => ({ capabilities: { manage_boards }, flags: { multi_project } })
  confere(
    'novo projeto pelo +: gere quadros, usa projetos e nao e cadastro de fora',
    [podeCriarProjeto(eu(true), null), podeCriarProjeto(eu(false), null), podeCriarProjeto(eu(true, false), null), podeCriarProjeto(eu(true), { projects_new_url: 'https://x' })],
    [true, false, false, false],
  )
  // PPLAT-453: o cartao novo criado dentro de um modulo ja traz o projeto do modulo.
  const vinculoDe = (project_id: string) => ({ link: { project_id } }) as Pick<Vinculo, 'link'>
  const multi = { flags: { multi_project: true } }
  confere(
    'cartao novo: projeto do modulo quando o vinculo existe e o projeto esta ativo',
    [
      projetoInicial(multi, vinculoDe('a'), projetos),
      projetoInicial(null, vinculoDe('c'), projetos),
      projetoInicial(multi, vinculoDe('b'), projetos),
      projetoInicial(multi, vinculoDe('z'), projetos),
      projetoInicial(multi, vinculoDe('a'), undefined),
      projetoInicial(multi, { link: null }, projetos),
      projetoInicial(multi, undefined, projetos),
      projetoInicial({ flags: { multi_project: false } }, vinculoDe('a'), projetos),
    ],
    ['a', 'c', '', '', '', '', '', ''],
  )

  const filtros = { projeto: 'p1', classe: 'expedite' as const, segmento: 'unified' as const }
  confere('indicador WIP abre o quadro com os filtros', buscaDoIndicador('wip', filtros), 'segmento=unified&projeto=p1&classe=expedite')
  confere('indicador de falha filtra o tipo', buscaDoIndicador('failure_demand', { ...filtros, classe: '' }), 'segmento=unified&projeto=p1&tipo=failure')
  confere('indicador de prazos filtra a data fixa', buscaDoIndicador('due_date_performance', filtros), 'segmento=unified&projeto=p1&classe=fixed_date')
  confere('tempos e vazao nao tem lista', [buscaDoIndicador('p50', filtros), buscaDoIndicador('throughput', filtros)], [null, null])
  confere('o filtro do indicador o quadro le de volta', lerFiltros(new URLSearchParams(buscaDoIndicador('failure_demand', filtros)!)).tipo, 'failure')
}

// ----------------------------------------------- R5-D: tipos por produto e o caso do SR Adv
{
  const tPt = traducao('pt-BR').t
  const juridicos: TipoDeCartao[] = [
    { key: 'prazo', name: 'Prazo', position: 0, archived: false, builtin: false },
    { key: 'peticao', name: 'Petição', position: 1, archived: false, builtin: false },
    { key: 'feature', name: null, position: 5, archived: true, builtin: false },
    { key: 'audiencia', name: 'Audiência', position: 2, archived: false, builtin: false },
  ]
  confere('tipo com nome do produto', rotuloDoTipo('peticao', juridicos, tPt), 'Petição')
  confere('tipo sem nome: o rotulo das telas', rotuloDoTipo('feature', juridicos, tPt), 'Funcionalidade')
  confere('tipo desconhecido: a chave', rotuloDoTipo('reuniao', juridicos, tPt), 'reuniao')
  confere('sem lista: a padrao', rotuloDoTipo('debt', undefined, tPt), 'Dívida técnica')
  confere(
    'opcoes: em uso na ordem, sem os arquivados',
    opcoesDeTipo(juridicos, null, tPt).map((o) => o.valor),
    ['prazo', 'peticao', 'audiencia'],
  )
  confere(
    'o tipo arquivado do cartao continua na lista',
    opcoesDeTipo(juridicos, 'feature', tPt).map((o) => o.texto),
    ['Prazo', 'Petição', 'Audiência', 'Funcionalidade (arquivado)'],
  )
  confere('tipo fora da lista continua', opcoesDeTipo(juridicos, 'velho', tPt).at(-1), { valor: 'velho', texto: 'velho' })
  confere('cartao novo: o primeiro em uso', [tipoInicial(juridicos), tipoInicial(undefined)], ['prazo', 'feature'])
  confere('subir e descer', [moverTipo(['a', 'b', 'c'], 'c', -1), moverTipo(['a', 'b', 'c'], 'a', -1)], [['a', 'c', 'b'], ['a', 'b', 'c']])

  const caso: CasoDoSrAdv = {
    id: 'c1',
    codigo: 'Caso 07',
    titulo: null,
    rotulo: 'Revisional · Maria Silva',
    cliente_id: 'p1',
    cliente_nome: 'Maria Silva',
    numero_processo: '1000123-45.2026.8.26.0100',
    situacao: 'ativo',
  }
  confere('rotulo do caso: codigo e titulo (ou rotulo)', [rotuloDoCaso(caso), rotuloDoCaso({ ...caso, titulo: 'Laudêmio' })], [
    'Caso 07 · Revisional · Maria Silva',
    'Caso 07 · Laudêmio',
  ])
  // Como o SR Adv manda de verdade: o rotulo ja traz o codigo.
  confere('rotulo do caso sem repetir o codigo', rotuloDoCaso({ ...caso, rotulo: 'Caso 07 · Revisional · Maria Silva' }),
    'Caso 07 · Revisional · Maria Silva')
  confere('o cliente vem do caso', vinculoDoCaso(caso), {
    case_id: 'c1',
    case_label: 'Caso 07 · Revisional · Maria Silva',
    client_id: 'p1',
    client_name: 'Maria Silva',
  })
  confere(
    'itens: cliente e processo no detalhe; encerrado marcado; o do cartao fica',
    itensDeCasos([caso, { ...caso, id: 'c2', situacao: 'encerrado', numero_processo: null }], { ...SEM_CASO, case_id: 'c9', case_label: 'Caso 09' }, 'encerrado'),
    [
      { id: 'c9', nome: 'Caso 09', detalhe: null },
      { id: 'c1', nome: 'Caso 07 · Revisional · Maria Silva', detalhe: 'Maria Silva · 1000123-45.2026.8.26.0100' },
      { id: 'c2', nome: 'Caso 07 · Revisional · Maria Silva', detalhe: 'Maria Silva · encerrado' },
    ],
  )
  confere('cartao sem caso', vinculoDoCartao({}), SEM_CASO)
  confere('busca sem espaco sobrando', termoDaBusca('  maria   silva '), 'maria silva')

  const porCaso = lerFiltros(new URLSearchParams('caso=c1&cartao=x'))
  confere('o quadro le o caso da URL', porCaso.caso, 'c1')
  confere('o servidor filtra pelo caso', parametrosDaVisao(porCaso).case_id, 'c1')
  confere('o caso conta como filtro', contarFiltros(porCaso), 1)
  confere('o caso volta para a URL', gravarFiltros(new URLSearchParams(), { ...FILTROS_VAZIOS, caso: 'c1' }).toString(), 'caso=c1')
}

// Atualizacao automatica do quadro (23/11/2026).
confere('a primeira versao so guarda', deveRecarregar(null, 'v1'), false)
confere('versao igual nao recarrega', deveRecarregar('v1', 'v1'), false)
confere('versao nova recarrega', deveRecarregar('v1', 'v2'), true)
confere('sem resposta nao recarrega', deveRecarregar('v1', undefined), false)
confere('segundos em passos de 5', [segundosDesde(0, 3_999), segundosDesde(0, 5_000), segundosDesde(0, 14_000), segundosDesde(0, 61_000), segundosDesde(10_000, 0)], [0, 5, 10, 60, 0])
{
  const vezes: string[] = []
  quandoPuder(() => vezes.push('livre'))
  confere('sem arrasto, recarrega na hora', vezes, ['livre'])
  marcarArrasto(true)
  quandoPuder(() => vezes.push('primeira'))
  quandoPuder(() => vezes.push('segunda'))
  confere('durante o arrasto, espera', vezes, ['livre'])
  marcarArrasto(false)
  confere('ao soltar, recarrega uma vez (a ultima pedida)', vezes, ['livre', 'segunda'])
  marcarArrasto(false)
  confere('soltar de novo nao repete', vezes, ['livre', 'segunda'])
}

{
  // Sessao local (24/11/2026): a tela le o vencimento do token e vai ao login sozinha.
  const token = (exp: number) =>
    `cabeca.${btoa(JSON.stringify({ sub: 'u1', exp })).replace(/\+/g, '-').replace(/\//g, '_').replace(/=+$/, '')}.assinatura`
  const agora = Date.UTC(2026, 10, 24, 18, 46) // ms
  confere('vencimento do token em ms', vencimentoDoToken(token(1795000000)), 1795000000 * 1000)
  confere(
    'token vencido, valido, sem exp e ilegivel',
    [tokenVencido(token(agora / 1000 - 1), agora), tokenVencido(token(agora / 1000 + 3600), agora), tokenVencido('a.e30.b', agora), tokenVencido('lixo', agora), tokenVencido(null, agora)],
    [true, false, false, false, false],
  )
}

{
  // Reports, onda 1 (24/11/2026): parametros na URL, periodos vizinhos e valores por unidade.
  const p = parametrosDaBusca(new URLSearchParams('period=month&board_id=b1&lixo=x'))
  confere('parametros da busca', p, { period: 'month', board_id: 'b1' })
  confere('periodo desconhecido vira semana', parametrosDaBusca(new URLSearchParams('period=ano')).period, 'week')
  confere('busca em ordem fixa, sem vazios', buscaDosParametros({ board_id: 'b1', period: 'week', date: '' }), '?period=week&board_id=b1')
  confere(
    'pronto para pedir',
    [
      prontoParaPedir({ scope: 'board' }, { period: 'week' }),
      prontoParaPedir({ scope: 'board' }, { period: 'week', board_id: 'b' }),
      prontoParaPedir({ scope: 'project' }, { period: 'week' }),
      prontoParaPedir({ scope: 'projects' }, { period: 'custom', from: '2026-11-01' }),
      prontoParaPedir({ scope: 'none' }, { period: 'month' }),
    ],
    [false, true, false, false, true],
  )
  const semana = { period: { kind: 'week' as const, from: '2026-11-16', to: '2026-11-22', label: '', timezone: 'UTC' } }
  const mes = { period: { kind: 'month' as const, from: '2026-01-01', to: '2026-01-31', label: '', timezone: 'UTC' } }
  const livre = { period: { kind: 'custom' as const, from: '2026-11-01', to: '2026-11-10', label: '', timezone: 'UTC' } }
  confere('semana anterior e seguinte', [periodoVizinho(semana, -1), periodoVizinho(semana, 1)], [{ date: '2026-11-09' }, { date: '2026-11-23' }])
  confere('mes anterior atravessa o ano', periodoVizinho(mes, -1), { date: '2025-12-01' })
  confere('intervalo livre do mesmo tamanho', periodoVizinho(livre, -1), { from: '2026-10-22', to: '2026-10-31' })
  confere('proximo no futuro', [proximoNoFuturo(semana, '2026-11-22'), proximoNoFuturo(semana, '2026-11-25')], [true, false])
  const f = {
    numero: (v: number, casas = 0) => v.toFixed(casas).replace('.', ','),
    data: (iso: string | null | undefined) => (iso ? iso.slice(8, 10) + '/' + iso.slice(5, 7) : '—'),
    dataHora: (iso: string | null | undefined) => (iso ? 'dh' : '—'),
    dias: 'd',
    horas: 'h',
    porSemana: '/sem',
  }
  confere(
    'valores por unidade',
    [
      formatarValor(4.5, 'days', f),
      formatarValor(36.3, 'days', f),
      formatarValor(85, 'percent', f),
      formatarValor(4.52, 'cards/week', f),
      formatarValor(3.25, 'hours', f),
      formatarValor(0.83, 'ratio', f),
      formatarValor(null, 'count', f),
      formatarValor({ key: 'NGR-1', title: 'Fazer' }, 'card', f),
      formatarValor('2026-11-20', 'date', f),
    ],
    ['4,5 d', '36 d', '85%', '4,5/sem', '3,3 h', '0,83', '—', 'NGR-1 — Fazer', '20/11'],
  )
  confere('variacao em texto', [textoDaVariacao(12.4, f.numero), textoDaVariacao(-3.5, f.numero), textoDaVariacao(null, f.numero)], ['+12%', '−3,5%', ''])
  confere(
    'tom da variacao',
    [
      tomDaVariacao({ trend_pct: 10, higher_is_better: true }),
      tomDaVariacao({ trend_pct: 10, higher_is_better: false }),
      tomDaVariacao({ trend_pct: -5, higher_is_better: false }),
      tomDaVariacao({ trend_pct: 10, higher_is_better: null }),
      tomDaVariacao({ trend_pct: null, higher_is_better: true }),
    ],
    ['bom', 'ruim', 'bom', 'neutro', 'neutro'],
  )
  confere(
    'contador do item Reports: so avisos de relatorio nao lidos, pela contagem do servidor',
    [
      relatoriosNaoLidos({ report_issued: 2, report_scheduled: 3, card_blocked: 4 }),
      relatoriosNaoLidos({ card_blocked: 1 }),
      relatoriosNaoLidos(undefined),
    ],
    [5, 0, 0],
  )
  confere(
    'sino: nao lidos e lidos de 10 em 10 (NGK-130)',
    [enderecoDoSino('unread', 0), enderecoDoSino('read', 20)],
    ['/notifications?state=unread&limit=10&offset=0', '/notifications?state=read&limit=10&offset=20'],
  )
  const pagina = (n: number, mais: boolean) => ({
    items: Array.from({ length: n }, (_, i) => ({
      id: String(i),
      product_id: 'nagare',
      kind: 'card_blocked',
      title: 'x',
      body: null,
      link: null,
      created_at: '2026-11-30T10:00:00Z',
      read_at: null,
    })),
    total: 0,
    has_more: mais,
    unread: 0,
  })
  confere(
    'sino: a proxima pagina comeca depois do que ja veio, mesmo se um aviso saiu da lista',
    [
      proximaPaginaDoSino(pagina(10, true), [pagina(10, true)]),
      proximaPaginaDoSino(pagina(9, true), [pagina(10, true), pagina(9, true)]),
      proximaPaginaDoSino(pagina(3, false), [pagina(10, true), pagina(3, false)]),
    ],
    [10, 19, undefined],
  )
  const itemReports = TRILHO.find((i) => i.caminho === 'relatorios')
  confere('item Reports no trilho, fechado sem plano ou sem papel', [
    itemReports ? bloqueioDoItem(itemReports, { reports: false }, { read_reports: true }) : 'sem item',
    itemReports ? bloqueioDoItem(itemReports, { reports: true }, { read_reports: false }) : 'sem item',
    itemReports ? bloqueioDoItem(itemReports, { reports: true }, { read_reports: true }) : 'sem item',
  ], ['plano', 'papel', null])
  confere('rota dos Reports em ingles', montarRota('sozinho', 'nagare', 'relatorios/hours'), '/reports/hours')
}

{
  // Reports, onda 2 (25/11/2026): emitir, link de cliente, pagina do cliente e o atalho do REP-09.
  confere(
    'corpo da emissao: o modelo e os parametros da tela, sem os vazios',
    corpoDaEmissao('hours', { period: 'month', date: '2026-10-01', project_ids: 'p1,p2', board_id: '' }),
    { template: 'hours', period: 'month', date: '2026-10-01', project_ids: 'p1,p2' },
  )
  confere('rotas dos emitidos em ingles', [montarRota('sozinho', 'nagare', 'relatorios/emitidos'), montarRota('sozinho', 'nagare', 'relatorios/emitidos/abc')], [
    '/reports/issued',
    '/reports/issued/abc',
  ])
  confere(
    'endereco do link de cliente, com e sem a base /nagare/kanban',
    [enderecoDoLink('https://sr03:8443', '/nagare/kanban', 'a-b_c'), enderecoDoLink('http://localhost:8770/', '', 'x y')],
    ['https://sr03:8443/nagare/kanban/r/a-b_c', 'http://localhost:8770/r/x%20y'],
  )
  confere(
    'o que dizer ao cliente quando o link nao abre',
    [
      situacaoDoErroPublico(410, 'report_link_expired'),
      situacaoDoErroPublico(410, 'report_link_revoked'),
      situacaoDoErroPublico(404, 'report_link_not_found'),
      situacaoDoErroPublico(429, 'too_many_requests'),
      situacaoDoErroPublico(403, 'feature_disabled'),
    ],
    ['vencido', 'revogado', 'inexistente', 'limite', 'erro'],
  )
  confere('REP-09 da previsao recem-registrada: os 30 dias ate hoje', parametrosDoRep09('q1', '2026-11-25'), {
    period: 'custom',
    from: '2026-10-27',
    to: '2026-11-25',
    board_id: 'q1',
  })
  confere(
    'lingua da pagina do cliente antes do relatorio chegar',
    [idiomaDoNavegador('en', 'pt-BR'), idiomaDoNavegador(null, 'pt-PT'), idiomaDoNavegador('xx', 'de-DE'), idiomaDoNavegador(null, undefined)],
    ['en', 'pt-BR', 'en', 'en'],
  )
  confere('links ativos', linksAtivos([{ state: 'active' }, { state: 'expired' }, { state: 'revoked' }, { state: 'active' }]), 2)
  confere('so REP-02 e REP-03 vao para o cliente; 7 dias por padrao', [MODELOS_COM_LINK, OPCOES_DE_VALIDADE.includes(VALIDADE_PADRAO), VALIDADE_PADRAO], [
    ['project_status', 'hours'],
    true,
    7,
  ])
}

// NGK-131: falha de conexao na entrada e na abertura (uma recarga automatica, depois explica).
{
  const agora = Date.UTC(2026, 11, 2, 15, 0)
  const erroApi = (status: number) => new ErroApi({ title: 'x', status, codigo: 'x' } as ConstructorParameters<typeof ErroApi>[0])
  confere(
    'falha de rede e so o fetch que nao chegou ao servidor',
    [ehFalhaDeRede(new TypeError('Failed to fetch')), ehFalhaDeRede(erroApi(401)), ehFalhaDeRede(erroApi(500)), ehFalhaDeRede(new SyntaxError('json')), ehFalhaDeRede('x')],
    [true, false, false, false, false],
  )
  const entrar = lerMarca(textoDaMarca('entrar', agora, 'ana@x.com'), agora + 1000)
  confere('marca da entrada guarda o e-mail e nunca a senha', [entrar, JSON.parse(textoDaMarca('entrar', agora, 'ana@x.com'))], [
    { motivo: 'entrar', em: agora, email: 'ana@x.com' },
    { motivo: 'entrar', em: agora, email: 'ana@x.com' },
  ])
  confere('marca da sessao sem e-mail', lerMarca(textoDaMarca('sessao', agora, 'ana@x.com'), agora), { motivo: 'sessao', em: agora })
  confere(
    'marca vencida, do futuro, de outro motivo ou estragada nao conta',
    [
      lerMarca(textoDaMarca('entrar', agora), agora + JANELA_DA_RECARGA_MS + 1),
      lerMarca(textoDaMarca('entrar', agora), agora - 1),
      lerMarca(JSON.stringify({ motivo: 'outro', em: agora }), agora),
      lerMarca('{lixo', agora),
      lerMarca(null, agora),
    ],
    [null, null, null, null, null],
  )
  confere('marca no limite da janela ainda conta', lerMarca(textoDaMarca('sessao', agora), agora + JANELA_DA_RECARGA_MS)?.motivo, 'sessao')
  const marca = lerMarca(textoDaMarca('entrar', agora), agora)
  confere(
    'primeira falha de rede recarrega; com a marca recente explica; erro da API segue o caminho de sempre',
    [
      passoDaFalha(new TypeError('Failed to fetch'), null),
      passoDaFalha(new TypeError('Failed to fetch'), marca),
      passoDaFalha(erroApi(401), null),
      passoDaFalha(erroApi(429), marca),
      passoDaFalha(new SyntaxError('json'), null),
    ],
    ['recarregar', 'explicar', null, null, 'explicar'],
  )
  confere(
    'textos da falha de conexao em pt e en, sem reaproveitar erro.rede',
    (['entrar.sem_conexao', 'entrar.recarregar', 'entrar.testando', 'entrar.conexao_voltou', 'sessao.sem_conexao'] as const).map(
      (chave) => [traducao('pt-BR').t(chave) !== chave, traducao('en').t(chave) !== chave, traducao('pt-BR').t(chave) !== traducao('pt-BR').t('erro.rede')],
    ),
    Array.from({ length: 5 }, () => [true, true, true]),
  )
}

{
  // NGK-138: popup aberto segura a roda; a rolagem so passa para dentro do popup enquanto ele rola.
  const lista: Medidas = { overflowX: 'hidden', overflowY: 'auto', scrollTop: 0, scrollLeft: 0, scrollHeight: 600, scrollWidth: 300, clientHeight: 360, clientWidth: 300 }
  confere(
    'lista do popup rola para baixo no topo, para no fim e volta para cima',
    [
      aindaRola(lista, 0, 100),
      aindaRola(lista, 0, -100),
      aindaRola({ ...lista, scrollTop: 240 }, 0, 100),
      aindaRola({ ...lista, scrollTop: 239.5 }, 0, 100),
      aindaRola({ ...lista, scrollTop: 240 }, 0, -100),
    ],
    [true, false, false, false, true],
  )
  confere(
    'titulo, rodape e corpo que cabe nao rolam: a roda para ali',
    [
      aindaRola({ ...lista, overflowY: 'visible' }, 0, 100),
      aindaRola({ ...lista, overflowY: 'hidden' }, 0, 100),
      aindaRola({ ...lista, scrollHeight: 361 }, 0, 100),
    ],
    [false, false, false],
  )
  const tabela: Medidas = { ...lista, overflowX: 'auto', scrollWidth: 900 }
  confere(
    'para o lado so rola o que tem rolagem lateral; Shift + roda vai para o lado',
    [aindaRola(tabela, 100, 0), aindaRola(lista, 100, 0), aindaRola({ ...tabela, scrollLeft: 600 }, 100, 0), direcaoDaRoda(0, 120, true), direcaoDaRoda(30, 120, true), direcaoDaRoda(0, 120, false)],
    [true, false, false, [120, 0], [30, 120], [0, 120]],
  )
}

// ----------------------------------------------------------------- F1 DevOps (NGK-133): selos e aba Entrega
{
  const pt = traducao('pt-BR')
  const en = traducao('en')
  confere(
    'dia e mes do selo na lingua da tela',
    [diaEMes('2026-12-03T14:00:00Z', 'pt-BR', 'UTC'), diaEMes('2026-12-03T14:00:00Z', 'en', 'UTC'), diaEMes(null, 'pt-BR'), diaEMes('xx', 'pt-BR')],
    ['03/12', '12/03', '—', '—'],
  )
  confere('versao com v', [comV('1.4.2'), comV('v1.4.2'), comV('abc123'), comV(null)], ['v1.4.2', 'v1.4.2', 'abc123', null])

  const noQuadro = {
    environments: [
      { key: 'dev', name: 'Desenvolvimento', since: '2026-12-01T10:00:00Z', is_production: false },
      { key: 'hml', name: 'Homologação', since: '2026-12-03T10:00:00Z', is_production: false },
    ],
    proposal: null,
  }
  confere(
    'ambiente atual: o ultimo na ordem; sem data ou sem dado, nenhum',
    [
      ambienteAtual(noQuadro)?.key,
      ambienteAtual({ environments: [...noQuadro.environments, { key: 'prod', name: 'Produção', since: null, is_production: true }], proposal: null })?.key,
      ambienteAtual({ environments: [], proposal: null }),
      ambienteAtual(null),
    ],
    ['hml', 'hml', null, null],
  )
  confere(
    'selo do ambiente no quadro',
    [seloDoAmbiente(noQuadro.environments[1]!, pt, 'UTC'), seloDoAmbiente(noQuadro.environments[1]!, en, 'UTC'), seloDoAmbiente({ key: 'prod', since: null }, pt)],
    ['hml desde 03/12', 'hml since 12/03', 'prod'],
  )

  const amb = (key: string, name: string, extra: Partial<AmbienteDoCartao> = {}): AmbienteDoCartao => ({
    key,
    name,
    is_production: false,
    url: null,
    since: null,
    version: null,
    result: null,
    ...extra,
  })
  const hml = amb('hml', 'Homologação', { since: '2026-12-03T12:00:00Z', version: '1.4.2', result: 'success' })
  const prod = amb('prod', 'Produção', { is_production: true })
  const prodFalhou = amb('prod', 'Produção', { is_production: true, since: '2026-12-05T12:00:00Z', version: '1.4.3', result: 'failure' })
  confere(
    'selo do ambiente na aba: desde e versao; producao sem deploy com traco; falha dita',
    [textoDoAmbiente(hml, pt, 'UTC'), textoDoAmbiente(prod, pt, 'UTC'), textoDoAmbiente(prodFalhou, pt, 'UTC'), textoDoAmbiente(hml, en, 'UTC')],
    ['Homologação desde 03/12 · v1.4.2', 'Produção —', 'Produção: deploy falhou em 05/12 · v1.4.3', 'Homologação since 12/03 · v1.4.2'],
  )
  confere('ambiente atual da aba ignora o deploy que falhou', [ambienteAtualDaAba([hml, prodFalhou])?.key, ambienteAtualDaAba([prod])], ['hml', null])

  const proposta = (id: string, kind: Proposta['kind'], extra: Partial<Proposta> = {}): Proposta => ({
    id,
    card_id: 'c1',
    card_key: 'NGK-133',
    to_column_id: 'col-hml',
    to_column_name: 'Na homologação',
    kind,
    state: 'open',
    reason: null,
    event_type: null,
    created_at: '2026-12-03T10:00:00Z',
    ...extra,
  })
  confere(
    'selo da proposta: puxar com botao, devolucao pede motivo, esperando vaga sem botao, fechada some',
    [
      seloDaProposta(proposta('p1', 'forward')),
      seloDaProposta(proposta('p2', 'rework')),
      seloDaProposta(proposta('p3', 'wait_slot')),
      seloDaProposta(proposta('p4', 'forward', { state: 'accepted' })),
      seloDaProposta(null),
    ],
    [
      { texto: 'entrega.selo_puxar', botao: 'entrega.mover', tom: 'puxar' },
      { texto: 'entrega.selo_devolver', botao: 'entrega.devolver', tom: 'devolver' },
      { texto: 'entrega.selo_vaga', botao: null, tom: 'vaga' },
      null,
      null,
    ],
  )
  confere('texto do selo puxar', pt.t('entrega.selo_puxar', { coluna: 'Na homologação' }), 'pronto para puxar → Na homologação')
  confere(
    'propostas abertas, as mais antigas primeiro',
    propostasAbertas([
      proposta('b', 'forward', { created_at: '2026-12-04T10:00:00Z' }),
      proposta('x', 'forward', { state: 'dismissed' }),
      proposta('a', 'rework', { created_at: '2026-12-02T10:00:00Z' }),
    ]).map((p) => p.id),
    ['a', 'b'],
  )

  const vinculo = (id: string, kind: VinculoDeEntrega['kind'], quando: string): VinculoDeEntrega => ({
    id,
    kind,
    external_id: id,
    title: null,
    url: null,
    state: null,
    environment: null,
    first_seen_at: quando,
    last_event_at: quando,
  })
  const vinculos = [
    vinculo('dep', 'deployment', '2026-12-03T00:00:00Z'),
    vinculo('c1', 'commit', '2026-12-01T00:00:00Z'),
    vinculo('pr', 'pr', '2026-12-01T00:00:00Z'),
    vinculo('c2', 'commit', '2026-12-02T00:00:00Z'),
  ]
  confere('vinculos pelo tipo e, no tipo, o mais recente primeiro', ordenarVinculos(vinculos).map((v) => v.id), ['pr', 'c2', 'c1', 'dep'])
  confere('tipos presentes com contagem', tiposPresentes(vinculos), [
    { tipo: 'pr', quantos: 1 },
    { tipo: 'commit', quantos: 2 },
    { tipo: 'deployment', quantos: 1 },
  ])
  confere('filtro por tipo; vazio mostra todos', [filtrarVinculos(vinculos, 'commit').map((v) => v.id), filtrarVinculos(vinculos, '').length], [['c2', 'c1'], 4])
  confere(
    'nomes dos tipos e estados existem; o desconhecido fica como veio',
    [
      chaveDoTipo('pr'),
      chaveDoTipo('novo'),
      chaveDoEstado('merged'),
      chaveDoEstado('queued'),
      ['pr', 'branch', 'commit', 'pipeline', 'deployment', 'incident', 'vulnerability', 'feature_flag', 'dependency'].every((x) => chaveDoTipo(x)! in CATALOGOS.en),
    ],
    ['entrega.tipo.pr', null, 'entrega.estado.merged', null, true],
  )
  confere('cor do estado', ['merged', 'failure', 'open', 'closed', null].map(corDoEstado), ['verde', 'vermelho', 'azul', 'cinza', 'cinza'])
  confere(
    'linha do tempo: o mais recente em cima',
    linhaDoTempo([
      { id: '1', time: '2026-12-01T00:00:00Z', type: 't', kind: 'k', title: 'a', url: null, actor: null, actor_kind: null, integration: null },
      { id: '2', time: '2026-12-03T00:00:00Z', type: 't', kind: 'k', title: 'b', url: null, actor: null, actor_kind: null, integration: null },
    ]).map((e) => e.id),
    ['2', '1'],
  )
  const vazia: EntregaDoCartao = { environments: [prod], links: [], timeline: [], proposals: [] }
  confere(
    'aba sem dado nenhum explica como ligar; um deploy, vinculo ou proposta aberta ja conta',
    [
      entregaVazia(vazia),
      entregaVazia({ ...vazia, environments: [hml] }),
      entregaVazia({ ...vazia, links: [vinculos[0]!] }),
      entregaVazia({ ...vazia, proposals: [proposta('x', 'forward', { state: 'dismissed' })] }),
      entregaVazia({ ...vazia, proposals: [proposta('y', 'forward')] }),
    ],
    [true, false, false, true, false],
  )

  // Administracao › DevOps
  confere(
    'mapa de ambientes: "nome = chave", ":" e "->"; linhas ruins numeradas',
    [lerMapaDeAmbientes('homologacao = hml\n\nproduction: prod\nstaging -> hml'), lerMapaDeAmbientes('so-nome\nok=1\n= vazio')],
    [
      { mapa: { homologacao: 'hml', production: 'prod', staging: 'hml' }, erros: [] },
      { mapa: { ok: '1' }, erros: [1, 3] },
    ],
  )
  confere('mapa ida e volta', lerMapaDeAmbientes(textoDoMapa({ homologacao: 'hml', production: 'prod' })).mapa, { homologacao: 'hml', production: 'prod' })
  confere(
    'URL do hook com o servidor',
    [urlDoHook('/nagare/kanban/api/v1/hooks/i1/github', 'https://nagare.exemplo/'), urlDoHook('https://outro/x', 'https://nagare.exemplo')],
    ['https://nagare.exemplo/nagare/kanban/api/v1/hooks/i1/github', 'https://outro/x'],
  )
  const ambientes: Ambiente[] = [
    { id: 'a', key: 'dev', name: 'Dev', position: 0, is_production: false, url: null },
    { id: 'b', key: 'hml', name: 'Hml', position: 1, is_production: false, url: null },
    { id: 'c', key: 'prod', name: 'Prod', position: 2, is_production: true, url: null },
  ]
  confere(
    'subir e descer ambiente grava so as posicoes que mudam; nas pontas, nada',
    [trocarPosicao(ambientes, 'c', -1), trocarPosicao(ambientes, 'a', -1), trocarPosicao([...ambientes].reverse(), 'a', 1)],
    [
      [
        { id: 'c', position: 1 },
        { id: 'b', position: 2 },
      ],
      [],
      [
        { id: 'b', position: 0 },
        { id: 'a', position: 1 },
      ],
    ],
  )
  confere(
    'filtro da regra: ambiente no deploy, branch no codigo e na esteira',
    [camposDoGatilho('deployment_succeeded'), camposDoGatilho('change_merged'), camposDoGatilho('pipeline_failed')],
    [
      { ambiente: true, branch: false },
      { ambiente: false, branch: true },
      { ambiente: false, branch: true },
    ],
  )
}

// ----------------------------------------------------------------- F2 DevOps (NGK-134): onde o dev espera
{
  const pt = traducao('pt-BR')
  const en = traducao('en')
  confere(
    'duracao curta em pt e en',
    [duracaoCurta(30, pt), duracaoCurta(720, pt), duracaoCurta(3 * 3600, pt), duracaoCurta(3 * 3600 + 300, en), duracaoCurta(2 * 86_400 + 4 * 3600, pt), duracaoCurta(86_400, en), duracaoCurta(null, pt)],
    ['< 1 min', '12 min', '3 h', '3 h 5 min', '2 d 4 h', '1 d', '—'],
  )
  confere(
    'limite da espera: horas, desligado (null) e na hora (dependencia)',
    [textoDoLimite(4, pt), textoDoLimite(null, pt), textoDoLimite(0, pt), textoDoLimite(null, en), textoDoLimite(0, en)],
    ['4 h', 'desligado', 'na hora', 'off', 'at once'],
  )
  confere(
    'linha da espera: aberta conta ha quanto tempo; resolvida, quanto durou',
    [
      textoDaEspera({ state: 'open', seconds: 5 * 3600, limit_hours: 4 }, pt),
      textoDaEspera({ state: 'resolved', seconds: 1800, limit_hours: null }, pt),
      textoDaEspera({ state: 'open', seconds: 600, limit_hours: 24 }, en),
    ],
    ['esperando há 5 h · limite: 4 h', 'durou 30 min · limite: desligado', 'waiting for 10 min · limit: 24 h'],
  )
  confere(
    'nome e tipo da espera; cor: bloqueando, aberta, resolvida, solta',
    [
      nomeDaEspera({ kind: 'review', title: 'PR 12', subject: 'org/repo#12' }, pt),
      nomeDaEspera({ kind: 'review', title: null, subject: 'org/repo#12' }, pt),
      nomeDaEspera({ kind: 'pipeline', title: null, subject: null }, pt),
      [
        corDaEspera({ state: 'open', blocking: true }),
        corDaEspera({ state: 'open', blocking: false }),
        corDaEspera({ state: 'resolved', blocking: false }),
        corDaEspera({ state: 'released', blocking: false }),
      ],
    ],
    ['PR 12', 'org/repo#12', 'Esteira vermelha', ['vermelho', 'amarelo', 'verde', 'cinza']],
  )
  confere('commit curto', [commitCurto('a1b2c3d4e5f6a7b8'), commitCurto('v1.2'), commitCurto(null)], ['a1b2c3d', 'v1.2', null])

  // a fatia da esteira no Historico: sai do trabalho, limitada a ele; o % nao muda
  const base = { trabalhoS: 3 * 86_400, esperaS: 2 * 86_400, envelopeS: 0, pct: 60 }
  confere(
    'fatia da esteira: dentro do trabalho, limitada a ele, % igual',
    [comEsteira(base, 86_400), comEsteira(base, 10 * 86_400), comEsteira(base, null)],
    [
      { trabalhoS: 2 * 86_400, esperaS: 2 * 86_400, envelopeS: 0, pct: 60, esteiraS: 86_400 },
      { trabalhoS: 0, esperaS: 2 * 86_400, envelopeS: 0, pct: 60, esteiraS: 3 * 86_400 },
      { ...base, esteiraS: 0 },
    ],
  )

  // Depende de: o corpo por tipo, os obrigatorios e os formatos
  const form = FORM_DE_DEPENDENCIA_VAZIO
  confere(
    'dependencia de cartao: a chave em maiusculas; sem chave, falta',
    [corpoDaDependencia({ ...form, chave: ' ngk-12 ' }).corpo, corpoDaDependencia(form).erros],
    [{ kind: 'card', card_key: 'NGK-12' }, { chave: 'falta' }],
  )
  confere(
    'dependencia de PR: repositorio e numero (so digitos, aceita #); link http/https',
    [
      corpoDaDependencia({ ...form, tipo: 'pr', repositorio: 'org/api', numero: '#42', url: 'https://git/x/42', chave: 'IGNORADA' }).corpo,
      corpoDaDependencia({ ...form, tipo: 'pr', repositorio: '', numero: '4a2', url: 'ftp://x' }).erros,
    ],
    [
      { kind: 'pr', repository: 'org/api', number: '42', url: 'https://git/x/42' },
      { repositorio: 'falta', numero: 'numero', url: 'url' },
    ],
  )
  confere(
    'dependencia de deploy: ambiente obrigatorio; servico, versao e descricao opcionais',
    [
      corpoDaDependencia({ ...form, tipo: 'deployment', ambiente: 'hml', servico: 'pagamentos', versao: '2.1', rotulo: 'API de pagamentos' }).corpo,
      corpoDaDependencia({ ...form, tipo: 'deployment' }).erros,
    ],
    [{ kind: 'deployment', environment: 'hml', service: 'pagamentos', version: '2.1', label: 'API de pagamentos' }, { ambiente: 'falta' }],
  )
  const dep = (id: string, state: Dependencia['state'], created_at: string): Dependencia => ({
    id,
    side: 'depends_on',
    card_id: 'c1',
    card_key: 'NGK-1',
    card_title: null,
    kind: 'pr',
    label: id,
    url: null,
    target_card: null,
    repository: null,
    number: null,
    environment: null,
    service: null,
    version: null,
    state,
    created_at,
    resolved_at: null,
    resolved_by_event: false,
  })
  confere(
    'dependencias: abertas primeiro, as mais antigas primeiro',
    ordenarDependencias([dep('r', 'resolved', '2026-12-01'), dep('b', 'open', '2026-12-03'), dep('a', 'open', '2026-12-02')]).map((d) => d.id),
    ['a', 'b', 'r'],
  )

  // Sem cartao
  confere('contador so com algo pendente', [mostrarContador(3), mostrarContador(0), mostrarContador(undefined)], [true, false, false])
  confere(
    'nome do item: titulo, senao o identificador',
    [nomeDoItem({ title: ' Ajuste ', external_id: 'org/api#7' }), nomeDoItem({ title: null, external_id: 'feature/x' })],
    ['Ajuste', 'feature/x'],
  )
  confere(
    'acoes do item: pendente cria, liga e ignora; ignorado restaura; com cartao, nada',
    [acoesDoItem({ card_id: null, resolution: null }), acoesDoItem({ card_id: null, resolution: 'ignored' }), acoesDoItem({ card_id: 'c1', resolution: 'linked' })],
    [['criar', 'ligar', 'ignorar'], ['restaurar'], []],
  )
  confere(
    '% do trabalho com cartao; sem item, traco',
    [
      textoDaCobertura({ with_card: 3, total: 4, pct: 75 }, pt.numero),
      textoDaCobertura({ with_card: 2, total: 3, pct: 66.7 }, en.numero),
      textoDaCobertura({ with_card: 0, total: 0, pct: null }, pt.numero),
    ],
    ['75%', '66.7%', '—'],
  )
  confere('chave digitada em maiusculas', chaveDigitada('  ngk-134 '), 'NGK-134')

  // limites de espera
  const limites = {
    board_id: 'q1',
    pipeline_hours: 4,
    review_hours: null,
    approval_hours: 48,
    defaults: { pipeline_hours: 4, review_hours: 24, approval_hours: 24 },
  }
  const campos = camposDosLimites(limites)
  confere('limites no formulario: desligado traz o padrao para religar', campos, {
    pipeline: { horas: '4', desligado: false },
    review: { horas: '24', desligado: true },
    approval: { horas: '48', desligado: false },
  })
  confere('limites no corpo do PUT: null quando desligado', corpoDosLimites(campos).corpo, { pipeline_hours: 4, review_hours: null, approval_hours: 48 })
  confere(
    'limites fora de 1 a 720 ou quebrados nao vao',
    [
      corpoDosLimites({ ...campos, pipeline: { horas: '0', desligado: false }, approval: { horas: '721', desligado: false } }).erros,
      corpoDosLimites({ ...campos, pipeline: { horas: '1.5', desligado: false } }).erros,
      corpoDosLimites({ ...campos, pipeline: { horas: 'abc', desligado: true } }).erros,
    ],
    [['pipeline', 'approval'], ['pipeline'], null],
  )

  // os textos que as telas montam pelo nome existem nas duas linguas
  const montadas: string[] = [
    ...TIPOS_DE_ESPERA.map((k) => chaveDoTipoDeEspera(k)),
    ...['open', 'resolved', 'released'].map((k) => `espera.estado.${k}`),
    ...TIPOS_DE_DEPENDENCIA.map((k) => `dependencia.tipo.${k}`),
    ...['open', 'resolved'].map((k) => `dependencia.estado.${k}`),
    ...['pr', 'branch', 'deployment'].map((k) => `semcartao.tipo.${k}`),
    ...['pipeline', 'review', 'approval'].map((k) => `limites.${k}`),
    ...CATEGORIAS_BLOQUEIO.map((c) => `bloqueio.categoria.${c}`),
    ...FONTES_INTEGRACAO.flatMap((f) => [`devops.fonte.${f}`, `devops.fonte.${f}.dica`]),
    ...['devops_dev_feedback', 'devops_unlinked_work', 'devops_dependencies'].flatMap((f) => [`flag.${f}`, `flag.${f}.dica`]),
    'metricas.esteira',
    'metricas.esteira_pct',
  ]
  confere(
    'textos montados pelo nome (tipos, estados, categorias, fontes, flags)',
    montadas.filter((chave) => !(chave in CATALOGOS['pt-BR'] && chave in CATALOGOS.en)),
    [],
  )
  confere('categoria nova do bloqueio', [pt.t('bloqueio.categoria.review'), en.t('bloqueio.categoria.approval')], ['Revisão', 'Approval'])
  confere(
    'fatia da esteira nas metricas',
    [pt.t('metricas.esteira_pct', { pct: 30 }), en.t('metricas.esteira_pct', { pct: 30 })],
    ['esteira: 30% do toque', 'pipeline: 30% of touch time'],
  )
  confere('rota da tela Sem cartao nos dois modos', [montarRota('sozinho', 'nagare', 'sem-cartao/q1'), montarRota('plataforma', 'sr-adv', 'sem-cartao/q1')], [
    '/no-card/q1',
    '/sr-adv/tarefas/sem-cartao/q1',
  ])
}

// ----------------------------------------------------------------- F3 DevOps (NGK-135): entrega e DORA
{
  const pt = traducao('pt-BR')
  const en = traducao('en')
  const num = (v: number, casas = 1) => v.toFixed(casas)
  const rot = { porSemana: '/sem', dias: 'd', horas: 'h' }
  confere(
    'valor DORA por unidade',
    [
      valorDora(0.7, 'per_week', num, rot),
      valorDora(3.25, 'days', num, rot),
      valorDora(18, 'hours', num, rot),
      valorDora(72, 'hours', num, rot),
      valorDora(50, 'percent', num, rot),
      valorDora(null, 'percent', num, rot),
    ],
    [
      { valor: '0.7', unidade: '/sem' },
      { valor: '3.3', unidade: 'd' },
      { valor: '18', unidade: 'h' },
      { valor: '3.0', unidade: 'd' },
      { valor: '50%', unidade: '' },
      { valor: '—', unidade: '' },
    ],
  )
  confere('cor do nivel DORA', (['elite', 'high', 'medium', 'low', null] as const).map(corDoNivel), ['verde', 'azul', 'amarelo', 'vermelho', 'cinza'])
  confere(
    'so a frequencia melhora subindo',
    [
      melhorou({ key: 'deployment_frequency', value: 3, previous: 2 }),
      melhorou({ key: 'change_lead_time', value: 3, previous: 2 }),
      melhorou({ key: 'change_failure_rate', value: 10, previous: 20 }),
      melhorou({ key: 'recovery_time', value: 5, previous: 5 }),
      melhorou({ key: 'deployment_rework_rate', value: 5, previous: null }),
    ],
    [true, false, true, null, null],
  )
  confere(
    'barra das fases em % do total, sem as vazias',
    fatiasDasFases([
      { key: 'discovery', mean: 1 },
      { key: 'build', mean: 2 },
      { key: 'wait', mean: 1 },
      { key: 'validation', mean: 0 },
      { key: 'release', mean: null },
    ]),
    [
      { fase: 'discovery', pct: 25 },
      { fase: 'build', pct: 50 },
      { fase: 'wait', pct: 25 },
    ],
  )
  confere('barra vazia sem tempo', fatiasDasFases([{ key: 'build', mean: 0 }]), [])
  confere('o painel Entrega segue a flag propria', flagDoPainel('delivery'), 'devops_delivery_metrics')
  confere(
    'a liberacao da flag escolhe o ambiente, nao a branch',
    camposDoGatilho('feature_released'),
    { ambiente: true, branch: false },
  )
  confere('cor do estado da flag', ['released', 'partial', 'rolledback'].map(corDoEstado), ['verde', 'amarelo', 'vermelho'])
  confere('estado da flag traduzido', [pt.t(chaveDoEstado('partial')!), en.t(chaveDoEstado('rolledback')!)], ['parcial', 'rolled back'])
  confere('motivo da falha', [chaveDoMotivo('rework'), chaveDoMotivo(null)], ['dora.motivo.rework', null])
  const montadas: string[] = [
    ...GATILHOS_DE_REGRA.map((g) => `devops.gatilho.${g}`),
    ...['success', 'failure', 'rolledback'].map((r) => `dora.resultado.${r}`),
    ...['failure', 'rolledback', 'rework'].map((r) => `dora.motivo.${r}`),
    ...['launchdarkly', 'unleash', 'openfeature'].flatMap((f) => [`devops.fonte.${f}`, `devops.fonte.${f}.dica`]),
    'flag.devops_delivery_metrics',
    'flag.devops_delivery_metrics.dica',
  ]
  confere(
    'textos da F3 montados pelo nome',
    montadas.filter((chave) => !(chave in CATALOGOS['pt-BR'] && chave in CATALOGOS.en)),
    [],
  )
  confere('fases na ordem do fluxo', FASES, ['discovery', 'build', 'wait', 'validation', 'release'])
  confere('nota de versao nas duas linguas', [pt.t('cartao.campo.nota_de_versao'), en.t('cartao.campo.nota_de_versao')], ['Nota de versão', 'Release note'])
}

// ----------------------------------------------------------------- NGK-142: navegacao das metricas
{
  // MT3: nenhum painel da pagina antiga some; cada assunto tem painel e fecha as linhas sem buraco
  // F5 (NGK-137): Inteligencia entra logo depois de Riscos, com tres paineis
  confere('nove assuntos na ordem', ASSUNTOS, ['indicadores', 'fluxo', 'tempo', 'entrega', 'demanda', 'riscos', 'inteligencia', 'pessoas', 'maturidade'])
  confere('vinte e dois paineis (F4: SLA de seguranca em Riscos; F5: tres em Inteligencia; NGK-150: descarte em Demanda)', PAINEIS.length, 22)
  confere('todo assunto tem painel', ASSUNTOS.filter((a) => paineisDoAssunto(a).length === 0), [])
  confere(
    'os paineis de meia largura vao em pares',
    ASSUNTOS.filter((a) => PAINEIS.filter((p) => p.assunto === a && !p.largo).length % 2 !== 0),
    [],
  )
  confere('sem projeto, a demanda por projeto sai do indice', paineisDoAssunto('demanda', (p) => p !== 'demanda-projeto'), ['mix', 'descarte'])
  const textos = [
    ...ASSUNTOS.map(nomeDoAssunto),
    ...PAINEIS.flatMap((p) => [nomeDoPainel(p.id), ajudaDoPainel(p.id, 'mostra'), ajudaDoPainel(p.id, 'ler'), ajudaDoPainel(p.id, 'fazer')]),
  ]
  confere('nome e "como ler" de todo painel nas duas linguas', textos.filter((c) => !(c in CATALOGOS['pt-BR'] && c in CATALOGOS.en)), [])

  // MT5: o endereco guarda filtros, assunto e painel; o link mexido cai no padrao
  const padrao = { periodo: '90d' as const, projeto: '', classe: '' as const, segmento: 'unified' as const }
  const filtros = { ...padrao, periodo: '30d' as const, projeto: 'p1', classe: 'expedite' as const, segmento: 'downstream' as const }
  const busca = escreverEndereco(filtros, padrao, { painel: 'cfd' })
  confere('link do painel com os filtros', busca, '?periodo=30d&projeto=p1&classe=expedite&segmento=downstream&painel=cfd')
  confere('ida e volta do endereco', lerEndereco(new URLSearchParams(busca), padrao, ['unified', 'downstream']), {
    filtros,
    foco: { painel: 'cfd', assunto: 'fluxo' },
  })
  confere('padrao nao entra no link', escreverEndereco(padrao, padrao, { assunto: 'riscos' }), '?assunto=riscos')
  confere('nada a guardar, sem busca', escreverEndereco(padrao, padrao), '')
  confere(
    'periodo livre so com datas validas',
    lerEndereco(new URLSearchParams('periodo=custom&de=2026-11-01&ate=x'), padrao, ['unified']).filtros,
    { ...padrao, periodo: 'custom', de: '2026-11-01' },
  )
  confere(
    'link mexido cai no padrao',
    lerEndereco(new URLSearchParams('periodo=7d&classe=vip&segmento=upstream&painel=nada&assunto=outro'), padrao, ['unified']),
    { filtros: padrao, foco: {} },
  )

  // MT8: os fixados guardados que ainda existem, sem repetir; o alfinete liga e desliga
  confere('fixados velhos saem', fixadosValidos(['cfd', 'velho', 'cfd', 'dora']), ['cfd', 'dora'])
  confere('fixar e tirar', [alternarFixado(['cfd'], 'vazao'), alternarFixado(['cfd', 'vazao'], 'cfd')], [['cfd', 'vazao'], ['vazao']])

  // MT7: os alertas que a API ja da
  const metrica = (value: number | null, trend_pct: number | null = null, higher_is_better: boolean | null = false) => ({
    value,
    unit: 'days',
    trend_pct,
    sample_size: 10,
    previous_value: null,
    low_confidence: false,
    label: null,
    description: null,
    higher_is_better,
  })
  const idade = {
    series: [{ key: 'cards', label: null, points: [{ x: 'a', y: 30, over_sle: true }, { x: 'b', y: 2, over_sle: false }] }],
    categories: [
      { id: 'c1', name: 'Em construção', count: 4, wip_max: 3 },
      { id: 'c2', name: 'Revisão', count: 1, wip_max: 2 },
      { id: 'c3', name: 'Backlog', count: 9, wip_max: null },
    ],
    percentiles: {},
    x_label: null,
    y_label: null,
    unit: null,
    sample_size: 2,
    low_confidence: false,
    meta: {},
  }
  const resumo = { metrics: { net_flow: metrica(5) }, percentiles: {}, sample_size: 10, low_confidence: false }
  const alertas = alertasDoQuadro({ idade, resumo, porProjeto: true })
  confere('alertas de SLE, WIP e chegada', alertas, [
    { tipo: 'sle', painel: 'idade', n: 1 },
    { tipo: 'wip', painel: 'idade', n: 1, colunas: ['Em construção'] },
    { tipo: 'chegada', painel: 'demanda-projeto', n: 5 },
  ])
  confere('sem projeto, a chegada leva ao CFD', alertasDoQuadro({ resumo, porProjeto: false }).map((a) => a.painel), ['cfd'])
  confere('saldo zero nao alerta', alertasDoQuadro({ resumo: { ...resumo, metrics: { net_flow: metrica(0) } }, porProjeto: true }), [])

  // MT2: o sinal de cada pergunta
  confere('lead time acima do SLE e problema', sinalDoLeadTime(metrica(12, -20), 10), 'perigo')
  confere('lead time melhorando e bom', sinalDoLeadTime(metrica(8, -20), 10), 'bom')
  confere('piora pequena e estavel', sinalDaTendencia(metrica(8, 5)), 'neutro')
  confere('piora de 10% acende', sinalDaTendencia(metrica(8, 10)), 'alerta')
  confere('vazao caindo acende', sinalDaTendencia(metrica(3, -15, true)), 'alerta')
  confere('sem tendencia e estavel', sinalDaTendencia(metrica(3, null, true)), 'neutro')
  const colunas = [
    { column_name: 'Em construção', avg_days_per_card: 5, share_of_lead_time_pct: 40, kind: 'activity' },
    { column_name: 'Aguardando publicação', avg_days_per_card: 3, share_of_lead_time_pct: 31, kind: 'queue' },
    { column_name: 'Próximos', avg_days_per_card: 1, share_of_lead_time_pct: 8, kind: 'queue' },
  ]
  confere('onde trava e a espera mais longa', ondeTrava(colunas)?.column_name, 'Aguardando publicação')
  confere('sem coluna de espera, a mais longa', ondeTrava(colunas.slice(0, 1))?.column_name, 'Em construção')
  confere('sem colunas, nada', ondeTrava([]), null)
  confere('espera de 30% do lead time acende', sinalDaTrava(ondeTrava(colunas), undefined), 'alerta')
  confere('chegando mais do que sai acende', [sinalDaChegada(metrica(3)), sinalDaChegada(metrica(-2)), sinalDaChegada(undefined)], ['alerta', 'bom', 'neutro'])
  confere(
    'indice marca o assunto dos alertas e das perguntas',
    [...assuntosComAlerta(alertas, [{ assunto: 'tempo', sinal: 'perigo' }, { assunto: 'entrega', sinal: 'bom' }])].sort(),
    ['demanda', 'fluxo', 'tempo'],
  )
}

// ----------------------------------------------------------------- F4 DevOps (NGK-136): falha e seguranca
{
  // Conta na taxa de falha de mudanca: so ligado a deploy de producao; sai quando todas descartadas.
  confere(
    'conta como falha como o servidor',
    [
      contaComoFalha(true, []),
      contaComoFalha(true, ['recent', 'dismissed']),
      contaComoFalha(true, ['dismissed', 'dismissed']),
      contaComoFalha(true, ['confirmed']),
      contaComoFalha(false, ['confirmed']),
    ],
    [true, true, false, true, false],
  )
  const deploy = { id: 'd', environment: 'prod', service: null, version: '1', commit: null, deployed_at: '2026-12-10T10:00:00Z', is_production: true }
  confere(
    'a frase da contagem',
    [
      chaveDaContagem({ deployment: null, counts_as_failure: false, changes: [] }),
      chaveDaContagem({ deployment: { ...deploy, is_production: false }, counts_as_failure: false, changes: [] }),
      chaveDaContagem({ deployment: deploy, counts_as_failure: true, changes: [] }),
      chaveDaContagem({ deployment: deploy, counts_as_failure: false, changes: [] }),
    ],
    ['f4.sem_deploy', 'f4.nao_producao', 'f4.conta_como_falha', 'f4.todas_descartadas'],
  )
  confere('recente confirma ou descarta; decidida desfaz', [acoesDaMudanca('recent'), acoesDaMudanca('confirmed'), acoesDaMudanca('dismissed')], [
    ['confirmed', 'dismissed'],
    ['recent'],
    ['recent'],
  ])
  // "Mudancas recentes", nunca "suspeitos" (decisao do Paulo, 10/12/2026).
  confere(
    'os nomes da tela',
    [CATALOGOS['pt-BR']['f4.mudancas_recentes'], CATALOGOS['pt-BR']['f4.mudanca.confirmed'], CATALOGOS['pt-BR']['f4.mudanca.dismissed'], CATALOGOS.en['f4.mudancas_recentes']],
    ['Mudanças recentes', 'Causa confirmada', 'Descartado', 'Recent changes'],
  )
  confere(
    'nenhum texto fala em suspeito',
    (Object.keys(CATALOGOS['pt-BR']) as Chave[]).filter((c) => c.startsWith('f4.') && /suspeit|suspect/i.test(CATALOGOS['pt-BR'][c] + CATALOGOS.en[c])),
    [],
  )
  confere('cor da severidade', SEVERIDADES.map(corDaSeveridade), ['vermelho', 'vermelho', 'amarelo', 'azul', 'cinza'])
  confere('motivo sem cartao conhecido e desconhecido', [chaveDoMotivoSemCartao('severity'), chaveDoMotivoSemCartao('outro'), chaveDoMotivoSemCartao(null)], [
    'f4.sem_cartao.severity',
    null,
    null,
  ])
  confere('tom do SLA como o SLE', [tomDoSla({ percent: 20, breached: false }), tomDoSla({ percent: 80, breached: false }), tomDoSla({ percent: 120, breached: true }), tomDoSla({ percent: null, breached: false })], [
    'ok',
    'atencao',
    'estourou',
    'sem',
  ])
  confere('barra do SLA presa entre 0 e 100', [larguraDoSla(150), larguraDoSla(-3), larguraDoSla(null), larguraDoSla(42)], [100, 0, 0, 42])
  // O mapa padrao (Paulo, 10/12/2026): 2 / 7 / 30 / 90 dias; baixa e informativa so contam.
  const padrao: Record<Severidade, RegraDeSeveridade> = {
    critical: { service_class: 'expedite', days: 2, card: true },
    high: { service_class: 'fixed_date', days: 7, card: true },
    medium: { service_class: 'standard', days: 30, card: true },
    low: { service_class: 'standard', days: 90, card: false },
    info: { service_class: 'standard', days: null, card: false },
  }
  const campos = camposDoMapa(padrao)
  confere('mapa ida e volta', corpoDoMapa(campos).mapa, padrao)
  confere('prazo invalido aponta a severidade', corpoDoMapa({ ...campos, high: { ...campos.high, dias: '0' }, low: { ...campos.low, dias: '2.5' } }).erros, ['high', 'low'])
  confere('repositorios por linha ou virgula, sem repetir', lerRepositorios(' a/b \nc/d, a/b\n\n'), ['a/b', 'c/d'])
  const corpo = corpoDoAjuste({
    is_default: true,
    failure_enabled: true,
    failure_board_id: '',
    failure_column_id: 'c1',
    failure_environments: [],
    failure_without_environment: true,
    failure_min_severity: null,
    security_enabled: true,
    security_board_id: 'q1',
    security_column_id: '',
    repositories: ['a/b'],
    security_map: padrao,
  })
  confere('ajuste sem quadro nao leva coluna; lista vazia e producao', [corpo.failure_board_id, corpo.failure_column_id, corpo.failure_environments, corpo.security_column_id], [null, null, null, null])
  const montadas: string[] = [
    ...SEVERIDADES.map((s) => chaveDaSeveridade(s)),
    ...(['recent', 'confirmed', 'dismissed'] as const).map((e) => chaveDoEstadoDaMudanca(e)),
    ...MOTIVOS_SEM_CARTAO.map((m) => `f4.sem_cartao.${m}`),
    ...['open', 'fixed', 'dismissed'].map((e) => `f4.achado.${e}`),
    ...['resolved', 'fixed', 'confirmed', 'dismissed'].map((e) => `entrega.estado.${e}`),
    ...['pagerduty', 'opsgenie', 'sentry', 'alertmanager', 'dependabot', 'snyk', 'trivy', 'codeql'].flatMap((f) => [`devops.fonte.${f}`, `devops.fonte.${f}.dica`]),
    'dora.motivo.incident',
    'mt.painel.seguranca',
    ...['mostra', 'ler', 'fazer'].map((x) => `mt.ajuda.seguranca.${x}`),
    'flag.devops_failure_demand',
    'flag.devops_failure_demand.dica',
    'flag.devops_security_demand',
    'flag.devops_security_demand.dica',
  ]
  confere(
    'textos da F4 montados pelo nome',
    montadas.filter((chave) => !(chave in CATALOGOS['pt-BR'] && chave in CATALOGOS.en)),
    [],
  )
  confere('as fontes da F4 no seletor', ['pagerduty', 'opsgenie', 'sentry', 'alertmanager', 'dependabot', 'snyk', 'trivy', 'codeql'].filter((f) => !(FONTES_INTEGRACAO as string[]).includes(f)), [])
  confere('o painel de seguranca segue a flag propria', flagDoPainel('security'), 'devops_security_demand')
  confere('o SLA de seguranca fica em Riscos', paineisDoAssunto('riscos'), ['bloqueios', 'devolucao', 'seguranca'])
}

// ----------------------------------------------------------------- NGK-137: F5 DevOps, a inteligencia do fluxo
{
  const trPt = traducao('pt-BR')
  const trEn = traducao('en')

  // MT9: cada painel na sua flag, e so com a flag ligada de fato
  confere(
    'os tres paineis da Inteligencia e as suas flags',
    Object.entries(API_DOS_PAINEIS_F5).map(([painel, api]) => [painel, api, flagDoPainel(api)]),
    [
      ['agentes', 'ai-agents', 'devops_ai_agents'],
      ['fluxo-real', 'real-flow', 'devops_flow_insights'],
      ['piora', 'flow-signals', 'devops_flow_insights'],
    ],
  )
  confere(
    'flag DevOps ausente nao liga o painel; as outras ligam',
    [
      painelLigado({}, 'ai-agents'),
      painelLigado({ devops_ai_agents: true }, 'ai-agents'),
      painelLigado({ devops_ai_agents: true }, 'real-flow'),
      painelLigado({ devops_flow_insights: true }, 'flow-signals'),
      painelLigado({}, 'cfd'),
      painelLigado({ metrics_advanced: false }, 'cfd'),
    ],
    [false, true, false, true, true, false],
  )
  confere(
    'a Inteligencia tem os tres paineis largos, na ordem',
    PAINEIS.filter((p) => p.assunto === 'inteligencia').map((p) => [p.id, p.largo]),
    [
      ['agentes', true],
      ['fluxo-real', true],
      ['piora', true],
    ],
  )
  confere('o evento da piora do fluxo nas assinaturas', (TIPOS_PUBLICADOS as readonly string[]).includes('dev.nagare.flow.degraded'), true)
  confere('a mudança do cartão existe, mas não vem marcada', [TIPOS_PUBLICADOS, TIPOS_DE_FABRICA].map((l) => (l as readonly string[]).includes('dev.nagare.card.updated')), [true, false])

  // MT7: a piora do fluxo nos alertas do topo, um alerta so com as series que pioraram
  const alertaXmr = (series: AlertaXmr['series'], rule: AlertaXmr['rule']): AlertaXmr => ({
    series,
    rule,
    week: '2026-11-30',
    episode_week: '2026-11-23',
    value: 2,
    centre: 6,
    limit: 3,
    provisional: true,
    why: { column_id: 'c1', column: 'Em construção', cards: [], count: 3 },
  })
  const sinais = { alerts: [alertaXmr('wip_age', 'run_of_eight'), alertaXmr('throughput', 'beyond_limit'), alertaXmr('wip_age', 'beyond_limit')] }
  const comPiora = alertasDoQuadro({ porProjeto: true, sinais })
  confere('alerta da piora: quantos sinais e as series na ordem dos graficos', comPiora, [
    { tipo: 'piora', painel: 'piora', n: 3, series: ['throughput', 'wip_age'] },
  ])
  confere('sem sinal, sem alerta de piora', [alertasDoQuadro({ porProjeto: true, sinais: { alerts: [] } }), alertasDoQuadro({ porProjeto: true })], [[], []])
  confere(
    'frase do alerta de piora',
    trPt.t('mt.alerta.piora', { series: seriesComPiora(sinais).map((s) => trPt.t(`f5.xmr.piorou.${s}`)).join(' · ') }),
    'Piora do fluxo: vazão semanal caiu · idade do WIP subiu',
  )
  confere('a piora marca a Inteligencia no indice', [...assuntosComAlerta(comPiora, [])], ['inteligencia'])

  // DVO-17: o estado vazio e a parte de cada autor
  confere(
    'sem mudanca de codigo, estado vazio',
    [semMudancas({ changes: { total: 0 } } as never), semMudancas({ changes: { total: 3 } } as never), semMudancas(undefined)],
    [true, false, true],
  )
  confere('parte de cada autor, agente primeiro', parcelasDosAutores({ human: 3, agent: 1, bot: 0 }), [
    { tipo: 'agent', n: 1, pct: 25 },
    { tipo: 'human', n: 3, pct: 75 },
    { tipo: 'bot', n: 0, pct: 0 },
  ])
  confere('sem mudancas, nenhuma parte', parcelasDosAutores({ human: 0, agent: 0, bot: 0 }).map((p) => p.pct), [0, 0, 0])
  confere('lista de padroes: um por linha, sem vazio nem repetido', lerListaDePadroes(' Claude \n\nclaude\nCopilot\r\n*[bot]'), ['Claude', 'Copilot', '*[bot]'])

  // DVO-18: uma frase por tipo de sugestao
  const sugestao = (extra: Partial<Sugestao>): Sugestao => ({ kind: 'unused_column', column_id: 'c', column: 'Revisão', cards: 4, examples: [], ...extra })
  confere(
    'frase de cada sugestao',
    [
      fraseDaSugestao(sugestao({ kind: 'unused_column', of: 4 }), trPt),
      fraseDaSugestao(sugestao({ kind: 'unused_column', column: 'Em análise', upstream: true }), trPt),
      fraseDaSugestao(sugestao({ kind: 'rarely_used', cards: 9, of: 10, share: 10 }), trPt),
      fraseDaSugestao(sugestao({ kind: 'hidden_step', column: 'Em construção', after: 'merged', cards: 3, days_p50: 3 }), trPt),
      fraseDaSugestao(sugestao({ kind: 'hidden_step', column: 'Em construção', after: 'staging', cards: 5, days_p50: 12 }), trPt),
      fraseDaSugestao(sugestao({ kind: 'early_start', column: 'Em construção', cards: 6 }), trPt),
      fraseDaSugestao(sugestao({ kind: 'frequent_return', column: 'Homologação', to_column: 'Em construção', cards: 3, of: 10, share: 30 }), trPt),
    ],
    [
      'Ninguém entrou em Revisão no período: 4 cartões passaram direto. Se ela não é mais uma etapa, considere tirá-la.',
      'Ninguém entrou em Em análise no período: 4 cartões passaram direto. Se ela não é mais uma etapa, considere tirá-la. Antes do compromisso, pode ser uma coluna opcional por política.',
      '9 de 10 cartões pularam Revisão (10% entraram).',
      'Em Em construção, 3 cartões ficaram em mediana 3,0 dias depois do merge até sair: parece uma etapa de espera de publicação que o quadro não desenha.',
      'Em Em construção, 5 cartões ficaram em mediana 12 dias depois do deploy fora de produção até sair: parece uma etapa de validação/homologação que o quadro não desenha.',
      'O trabalho de 6 cartões começou (primeiro commit) antes do compromisso em Em construção: o quadro diz que começou depois.',
      '30% dos cartões que passaram por Homologação voltaram para Em construção (3 de 10): um ciclo de correção que o quadro não mostra.',
    ],
  )
  confere(
    'cada marco tem a sua frase de etapa escondida',
    MARCOS.map((after) => fraseDaSugestao(sugestao({ kind: 'hidden_step', after, days_p50: 2 }), trEn).split(':')[0]),
    [
      'In Revisão, 4 cards stayed a median of 2.0 days after the merge until they left',
      'In Revisão, 4 cards stayed a median of 2.0 days after the deploy outside production until they left',
      'In Revisão, 4 cards stayed a median of 2.0 days after the deploy to production until they left',
      'In Revisão, 4 cards stayed a median of 2.0 days after the release until they left',
    ],
  )
  const colunasDoFluxo = [
    { id: 'a', name: 'Próximos' },
    { id: 'b', name: 'Em construção' },
    { id: 'c', name: 'Homologação' },
    { id: 'd', name: 'Concluído' },
  ]
  confere('caminho pelo nome das colunas', nomeDoCaminho({ columns: ['a', 'b', 'd'] }, colunasDoFluxo), 'Próximos → Em construção → Concluído')
  confere(
    'arcos: saltos e voltas, sem os passos para a frente, mais grossos com mais cartoes',
    arcosDoFluxo(colunasDoFluxo, [
      { from: 'a', to: 'b', count: 10, cards: 10, kind: 'forward' },
      { from: 'b', to: 'd', count: 4, cards: 4, kind: 'skip' },
      { from: 'c', to: 'b', count: 2, cards: 2, kind: 'back' },
      { from: 'x', to: 'b', count: 9, cards: 9, kind: 'back' },
    ]),
    [
      { de: 1, para: 3, cartoes: 4, tipo: 'skip', espessura: 7 },
      { de: 2, para: 1, cartoes: 2, tipo: 'back', espessura: 4.3 },
    ],
  )

  // DVO-19: os limites que o grafico desenha e o rotulo dos provisorios
  const limites = { centre: 2, upper: 5, lower: -1, mr_bar: 1.1, mr_upper: 3.6, provisional: true, baseline: 9 }
  confere('rotulo dos limites provisorios', rotuloDosLimites(limites, 20, trPt), 'limites provisórios (9 de 20 semanas)')
  confere(
    'limites fixos e sem limites nao tem rotulo',
    [rotuloDosLimites({ ...limites, provisional: false, baseline: 20 }, 20, trPt), rotuloDosLimites(null, 20, trPt)],
    [null, null],
  )
  confere(
    'vazao e idade sem limite de baixo negativo; chegada − saida pode',
    [
      limitesDesenhados({ series: 'throughput', limits: limites }),
      limitesDesenhados({ series: 'net_flow', limits: limites }),
      limitesDesenhados({ series: 'wip_age', limits: null }),
    ],
    [{ centro: 2, superior: 5, inferior: null }, { centro: 2, superior: 5, inferior: -1 }, null],
  )
  confere(
    'o eixo cabe os pontos e os limites',
    eixoDoXmr({ series: 'net_flow', limits: limites, points: [{ week: 'w', value: 7, moving_range: null, signals: [] }] }).dominio,
    [-2, 8],
  )

  // todo texto montado pelo nome existe nas duas linguas
  const montadas: string[] = [
    ...['devops_ai_agents', 'devops_flow_insights'].flatMap((f) => [`flag.${f}`, `flag.${f}.dica`]),
    ...TIPOS_DE_SUGESTAO.map((k) => `f5.sug.titulo.${k}`),
    ...MARCOS.map((m) => `f5.sug.hidden_step.${m}`),
    ...SERIES_XMR.flatMap((s) => [`f5.xmr.serie.${s}`, `f5.xmr.nota.${s}`, `f5.xmr.piorou.${s}`]),
    ...REGRAS_XMR.map((r) => `f5.xmr.regra.${r}`),
    ...['agent', 'human', 'bot', 'mixed'].map((k) => `f5.ag.tipo.${k}`),
  ]
  confere('textos da F5 montados pelo nome', montadas.filter((chave) => !(chave in CATALOGOS['pt-BR'] && chave in CATALOGOS.en)), [])
}

// ----------------------------------------------------------------- status page (NGK-146)
{
  confere(
    'intervalo dos loops em texto',
    [intervaloEmTexto(5), intervaloEmTexto(600), intervaloEmTexto(3600), intervaloEmTexto(5400)],
    ['5 s', '10 min', '1 h', '1 h 30 min'],
  )
  confere('latencia em texto', [latenciaEmTexto(12.6), latenciaEmTexto(0.3), latenciaEmTexto(null)], ['13 ms', '<1 ms', '—'])
  confere('commit curto do status', [commitCurtoDoStatus('4fcbb04d1e2a9f'), commitCurtoDoStatus(null)], ['4fcbb04', '—'])
  confere(
    'cor de cada estado',
    (['operational', 'degraded', 'outage', 'off', 'starting'] as const).map((e) => corDoEstadoDoStatus(e)),
    ['verde', 'amarelo', 'vermelho', 'cinza', 'azul'],
  )
  confere('estado inicial do incidente e da manutencao', [situacaoInicial('incident'), situacaoInicial('maintenance')], ['investigating', 'scheduled'])
  confere('datetime-local vazio vira null', localParaIso(''), null)
  confere('datetime-local vira ISO', typeof localParaIso('2026-12-20T02:00'), 'string')
  const servicos = [
    { key: 'api', group: 'core' as const, state: 'operational' as const, latency_ms: null, checked_at: null, detail: {} },
    { key: 'sle_notices', group: 'loop' as const, state: 'off' as const, latency_ms: null, checked_at: null, detail: {} },
    { key: 'database', group: 'core' as const, state: 'operational' as const, latency_ms: 1, checked_at: null, detail: {} },
  ]
  confere('servicos do grupo na ordem da API', servicosDoGrupo(servicos, 'core').map((s) => s.key), ['api', 'database'])
  confere('aba Status so para quem tem status_page', bloqueioDoItem({ capacidade: 'status_page' }, {}, { status_page: false }), 'papel')
  confere(
    'textos da status page montados pelo nome',
    CHAVES_DO_STATUS.filter((chave) => !(chave in CATALOGOS['pt-BR'] && chave in CATALOGOS.en)),
    [],
  )
}

// ----------------------------------------------------------------- acessibilidade (NGK-168)
{
  confere(
    'setas nas abas: anda, volta ao comeco e vai as pontas',
    [indiceDaSeta('ArrowRight', 0, 3), indiceDaSeta('ArrowRight', 2, 3), indiceDaSeta('ArrowLeft', 0, 3), indiceDaSeta('ArrowUp', 1, 3), indiceDaSeta('Home', 2, 3), indiceDaSeta('End', 0, 3)],
    [1, 0, 2, 0, 0, 2],
  )
  confere('outras teclas nao mexem nas abas', [indiceDaSeta('Enter', 1, 3), indiceDaSeta('a', 1, 3)], [null, null])
  confere('so o escolhido entra no Tab', [tabDoGrupo(true), tabDoGrupo(false)], [0, -1])
  confere(
    'todo texto da acessibilidade existe nas duas linguas',
    Object.keys(CATALOGOS['pt-BR']).filter((chave) => chave.startsWith('a11y.') && !(chave in CATALOGOS.en)),
    [],
  )
}

// ----------------------------------------------------------------- REP-19, relatorio de impacto (NGK-206)
{
  confere(
    'REP-19 abre nos ultimos 90 dias, em Intervalo, com o quadro padrao',
    abrirImpacto(new URLSearchParams(''), '2026-12-19', 'q1'),
    { period: 'custom', from: '2026-09-20', to: '2026-12-19', date: undefined, board_ids: 'q1' },
  )
  confere(
    'REP-19 nao mexe no que veio na URL',
    abrirImpacto(new URLSearchParams('period=month&board_ids=q2'), '2026-12-19', 'q1'),
    {},
  )
  confere('REP-19 sem quadro padrao: so o periodo', Object.keys(abrirImpacto(new URLSearchParams(''), '2026-12-19', undefined)), ['period', 'from', 'to', 'date'])
  confere('quadros escolhidos sem repetir', quadrosEscolhidos(' q1,q2,,q1 '), ['q1', 'q2'])
  confere('marcar e desmarcar quadro', [alternarQuadro(undefined, 'q1'), alternarQuadro('q1', 'q2'), alternarQuadro('q1,q2', 'q1'), alternarQuadro('q1', 'q1')], [
    'q1',
    'q1,q2',
    'q2',
    undefined,
  ])
  const vinte = Array.from({ length: MAXIMO_DE_QUADROS }, (_, i) => `q${i}`).join(',')
  confere('o 21o quadro nao entra', alternarQuadro(vinte, 'outro'), vinte)
  confere('limite de lote', [limiteDeLote(''), limiteDeLote(' 0 '), limiteDeLote('25'), limiteDeLote('-1'), limiteDeLote('2.5'), limiteDeLote('10001'), limiteDeLote('abc')], [
    undefined,
    '0',
    '25',
    null,
    null,
    null,
    null,
  ])
  confere(
    'data da mudanca dentro do Intervalo, como a API',
    [
      mudancaNoPeriodo({ period: 'custom', from: '2026-11-01', to: '2026-12-18', change_date: '2026-12-01' }),
      mudancaNoPeriodo({ period: 'custom', from: '2026-11-01', to: '2026-12-18', change_date: '2026-11-01' }),
      mudancaNoPeriodo({ period: 'custom', from: '2026-11-01', to: '2026-12-18', change_date: '2026-12-18' }),
      mudancaNoPeriodo({ period: 'custom', from: '2026-11-01', to: '2026-12-18', change_date: '2026-12-19' }),
      mudancaNoPeriodo({ period: 'month', change_date: '2020-01-01' }),
      mudancaNoPeriodo({ period: 'custom', from: '2026-11-01', to: '2026-12-18' }),
    ],
    [true, false, true, false, true, true],
  )
  confere(
    'parametros do REP-19 vao e voltam pela URL',
    parametrosDaBusca(new URLSearchParams('period=custom&from=2026-11-01&to=2026-12-18&board_ids=q1,q2&change_date=2026-12-01&bulk_threshold=0')),
    { period: 'custom', from: '2026-11-01', to: '2026-12-18', board_ids: 'q1,q2', change_date: '2026-12-01', bulk_threshold: '0' },
  )
  confere(
    'o REP-19 so pede com quadros',
    [prontoParaPedir({ scope: 'boards' }, { period: 'month' }), prontoParaPedir({ scope: 'boards' }, { period: 'month', board_ids: 'q1' })],
    [false, true],
  )
  confere(
    'emitir o REP-19 leva os quadros, a mudanca e o limite',
    corpoDaEmissao('impact', { period: 'custom', from: '2026-11-01', to: '2026-12-18', board_ids: 'q1,q2', change_date: '2026-12-01', bulk_threshold: '0' }),
    { template: 'impact', period: 'custom', from: '2026-11-01', to: '2026-12-18', board_ids: 'q1,q2', change_date: '2026-12-01', bulk_threshold: '0' },
  )
  confere(
    'rascunho de caso: titulo e rotulo de cada quadro obrigatorios',
    [rascunhoPronto('Caso', ['q1', 'q2'], { q1: 'Vendas', q2: ' ' }), rascunhoPronto(' ', ['q1'], { q1: 'Vendas' }), rascunhoPronto('Caso', ['q1'], { q1: 'Vendas' })],
    [false, false, true],
  )
  confere(
    'rascunho de caso leva o periodo resolvido do relatorio',
    corpoDoRascunho(' Grupo SR ', ['q1'], { q1: ' Plataforma ' }, { change_date: '2026-12-01', bulk_threshold: '0' }, { period: { kind: 'month', from: '2026-11-01', to: '2026-11-30', label: 'nov', timezone: 'UTC' } }),
    { title: 'Grupo SR', boards: [{ board_id: 'q1', label: 'Plataforma' }], from: '2026-11-01', to: '2026-11-30', change_date: '2026-12-01', bulk_threshold: 0 },
  )
  confere(
    'rascunho sem mudanca nem limite nao manda os campos',
    Object.keys(corpoDoRascunho('Caso', ['q1'], { q1: 'A' }, {}, { period: { kind: 'custom', from: '2026-11-01', to: '2026-11-30', label: '', timezone: 'UTC' } })),
    ['title', 'boards', 'from', 'to'],
  )
  confere(
    'todo texto do relatorio de impacto existe nas duas linguas',
    Object.keys(CATALOGOS['pt-BR']).filter((chave) => chave.startsWith('impacto.') && !(chave in CATALOGOS.en)),
    [],
  )
}

// NGK-209 (ED1): o Salvar manda so o que mudou, num PATCH so.
{
  const base = {
    title: 'Corrigir login',
    description: null,
    due_date: '2026-12-20T00:00:00Z',
    tags: ['login', 'mobile'],
    custom_fields: { a: '1' },
    size: null,
  } as unknown as Parameters<typeof soAlterados>[0]
  confere('rascunho vazio nao manda nada', soAlterados(base, {}), {})
  confere(
    'campo que voltou ao valor de antes sai do PATCH',
    soAlterados(base, { title: 'Corrigir login', description: null, size: null, tags: ['login', 'mobile'] }),
    {},
  )
  confere('o prazo compara so a data', soAlterados(base, { due_date: '2026-12-20' }), {})
  confere(
    'so os campos que mudaram vao no PATCH',
    soAlterados(base, { title: 'Corrigir login no celular', due_date: null, tags: ['login'], custom_fields: { a: '1', b: '2' } }),
    { title: 'Corrigir login no celular', due_date: null, tags: ['login'], custom_fields: { a: '1', b: '2' } },
  )
  confere(
    'todo texto do modo edicao existe nas duas linguas',
    Object.keys(CATALOGOS['pt-BR']).filter((chave) => (chave.startsWith('edicao.') || chave.startsWith('a11y.edi')) && !(chave in CATALOGOS.en)),
    [],
  )
}

// NGK-210 (CB1, CB2): cada acao e link do topo do cartao tem o seu icone, desenhado.
{
  confere(
    'os icones do topo do cartao',
    Object.keys(CAMINHOS_DO_CARTAO).sort(),
    ['abortar', 'abrir', 'arquivar', 'descartar', 'editar', 'envelope', 'link', 'mover'],
  )
  confere(
    'todo icone do cartao tem desenho',
    Object.entries(CAMINHOS_DO_CARTAO).filter(([, d]) => !d.startsWith('M')).map(([nome]) => nome),
    [],
  )
}

// NGK-211: o X de fechar a gaveta responde no botao inteiro. O cabecalho do cartao
// (`.ng-gaveta-topo`, com position relative desde o NGK-210) vem depois do X no HTML; sem z-index
// no X, cobria quase todo o botao e so uma tira de cima e da direita fechava a gaveta. Aqui nao ha
// navegador para medir o ponto (elementFromPoint), entao a conferencia e a das camadas no CSS:
// o X tem z-index, acima de tudo o que fica no topo do cartao.
{
  const semComentarios = CSS_DO_NAGARE.replace(/\/\*[\s\S]*?\*\//g, '')
  /** As declaracoes de cada regra cujo seletor menciona a classe (fora de @media, dentro tambem). */
  const regrasCom = (classe: string) =>
    [...semComentarios.matchAll(/([^{}]+)\{([^{}]*)\}/g)]
      .filter(([, seletor]) => seletor!.split(',').some((s) => new RegExp(`\\.${classe}(?![\\w-])`).test(s)))
      .map(([, seletor, corpo]) => ({
        seletor: seletor!.trim(),
        z: Number(/(?:^|;)\s*z-index\s*:\s*(-?\d+)/.exec(corpo!)?.[1] ?? 0),
        posicionada: /(?:^|;)\s*position\s*:\s*(relative|absolute|sticky|fixed)/.test(corpo!),
      }))
  const doX = regrasCom('ng-fechar-gaveta')
  const zDoX = Math.max(0, ...doX.map((r) => r.z))
  confere('o X da gaveta e posicionado e tem z-index (NGK-211)', [doX.some((r) => r.posicionada), zDoX >= 1], [true, true])
  confere(
    'nada do topo do cartao fica por cima do X da gaveta (NGK-211)',
    ['ng-gaveta-topo', 'ng-topo-links', 'ng-gaveta-chips', 'ng-chips-com-links']
      .flatMap(regrasCom)
      .filter((r) => r.posicionada && r.z >= zDoX)
      .filter((r) => !/ng-fechar-gaveta/.test(r.seletor))
      .map((r) => r.seletor),
    [],
  )
}

// PPLAT-568: cancelar com motivo e confirmar o fechamento, so nas tarefas da Pampufa.
{
  const entregue = { kind: 'done' as const }
  const fazendo = { kind: 'activity' as const }
  confere(
    'entregar sempre confirma no produto; no Nagare sozinho e nas outras colunas vale o quadro (PPLAT-568)',
    [confirmaSempre(true, entregue), confirmaSempre(true, fazendo), confirmaSempre(false, entregue), confirmaSempre(true, undefined)],
    [true, false, false, false],
  )
  const pede = (motivo: string, nota: string, confirmo: boolean, judicial: boolean) => podeCancelar({ motivo, nota, confirmo }, judicial)
  confere(
    'cancelar pede motivo; texto so com Outro e em prazo judicial, que ainda pede a confirmacao (PPLAT-568)',
    [
      pede('', 'texto', true, false),
      pede('duplicate', '', false, false),
      pede('other', '  ', false, false),
      pede('other', 'virou outra', false, false),
      pede('duplicate', '', true, true),
      pede('duplicate', 'ja respondida', false, true),
      pede('duplicate', 'ja respondida', true, true),
    ],
    [false, true, false, true, false, false, true],
  )
  confere(
    'abrir de novo so para a tarefa que saiu sem ser entregue, e so no produto (PPLAT-568)',
    [
      podeAbrirDeNovo({ archived: true, delivered_at: null }, true),
      podeAbrirDeNovo({ archived: true, delivered_at: '2026-12-24T00:00:00Z' }, true),
      podeAbrirDeNovo({ archived: false, delivered_at: null }, true),
      podeAbrirDeNovo({ archived: true, delivered_at: null }, false),
    ],
    [true, false, false, false],
  )
  const item = (key: string, title: string, note: string | null) =>
    ({ id: key, key, title, note, reason_name: 'Duplicada', by: 'Joana', column_name: 'Entrada', due_date: null, exit_kind: 'discarded', reason: 'duplicate', at: null, next_card: null }) as CartaoCancelado
  const lista = [item('SRADV-1', 'Petição inicial', null), item('SRADV-2', 'Contrato', 'já está na outra')]
  confere(
    'a busca das canceladas ignora acento e olha titulo, motivo, texto e pessoa (PPLAT-568)',
    ['peticao', 'duplicada joana', 'JA ESTA', 'nada disso', ''].map((b) => filtrarCancelados(lista, b).map((i) => i.key)),
    [['SRADV-1'], ['SRADV-1', 'SRADV-2'], ['SRADV-2'], [], ['SRADV-1', 'SRADV-2']],
  )
}

// ----------------------------------------------------------------- NGK-149: o portfolio
{
  const fase = (id: string, position: number, extra: Partial<FaseDoPortfolio> = {}): FaseDoPortfolio => ({
    id,
    key: id,
    name: null,
    label: id,
    status: 'active',
    position,
    limit_max: null,
    is_commitment: false,
    is_delivery: false,
    count: 0,
    on_hold_count: 0,
    over: false,
    ...extra,
  })
  const ideia = fase('ideia', 0, { status: 'discovery' })
  const validacao = fase('validacao', 1, { status: 'discovery', limit_max: 3, count: 3 })
  const construcao = fase('construcao', 2, { is_commitment: true, limit_max: 5, count: 4 })
  const noAr = fase('no-ar', 3, { is_delivery: true })
  const encerrado = fase('encerrado', 4, { status: 'closed' })
  const fases = [ideia, validacao, construcao, noAr, encerrado]

  confere('portfolio so com a flag na resposta (NGK-149)', ([undefined, null, {}, { project_portfolio: false }, { project_portfolio: true }] as (Record<string, boolean> | null | undefined)[]).map((f) => portfolioLigado(f)), [
    false,
    false,
    false,
    false,
    true,
  ])
  confere('o limite conta o projeto que chega (NGK-149)', fases.map(passaDoLimite), [false, true, false, false, false])
  confere(
    'o motivo: encerrar, voltar e passar do limite (NGK-149)',
    [
      motivosDoMovimento(ideia, validacao),
      motivosDoMovimento(ideia, construcao),
      motivosDoMovimento(noAr, construcao),
      motivosDoMovimento(noAr, validacao),
      motivosDoMovimento(noAr, encerrado),
      motivosDoMovimento(encerrado, noAr),
    ],
    [['limite'], [], ['voltar'], ['voltar', 'limite'], ['fechar'], ['voltar']],
  )
  const projeto = (id: string, status: string, phase_id: string) => ({ id, status, phase_id }) as ProjetoNoPortfolio
  confere(
    'na fase, quem espera vai para o fim (NGK-149)',
    projetosDaFase([projeto('a', 'on_hold', 'ideia'), projeto('b', 'discovery', 'ideia'), projeto('c', 'active', 'no-ar')], 'ideia').map((p) => p.id),
    ['b', 'a'],
  )
  confere(
    'dias pelo calendario (NGK-149)',
    [new Date(2026, 11, 27, 23, 50), new Date(2026, 11, 28, 0, 10), new Date(2026, 11, 29)].map((d) => diasDesde(d.toISOString(), new Date(2026, 11, 28, 0, 20))),
    [1, 0, 0],
  )
  const encerrado2 = fase('outro-fim', 5, { status: 'closed' })
  confere(
    'datas ate a fase do projeto, sem os outros encerramentos (NGK-149)',
    [fasesComData(fases, 'validacao'), fasesComData([...fases, encerrado2], 'outro-fim')].map((l) => l.map((f) => f.id)),
    [
      ['ideia', 'validacao'],
      ['ideia', 'validacao', 'construcao', 'no-ar', 'outro-fim'],
    ],
  )
  confere(
    'data errada: no futuro ou antes da fase anterior; a que falta nao conta (NGK-149)',
    [
      dataErrada(fases, { ideia: '2026-10-01', construcao: '2026-11-01' }, '2026-12-28'),
      dataErrada(fases, { ideia: '2026-11-02', construcao: '2026-11-01' }, '2026-12-28'),
      dataErrada(fases, { ideia: '2026-12-29' }, '2026-12-28'),
      dataErrada(fases, { ideia: '', construcao: '2026-12-28' }, '2026-12-28'),
    ],
    [null, { fase: 'construcao', erro: 'ordem' }, { fase: 'ideia', erro: 'futuro' }, null],
  )
  const linha = (kind: string, to_phase_id: string, at: string, recorded_at: string, informed: boolean) =>
    ({ kind, to_phase_id, at, recorded_at, informed }) as MudancaDeFase
  const historia = [
    linha('moved', 'no-ar', '2026-12-20', '2026-12-20', false),
    linha('positioned', 'construcao', '2026-12-10', '2026-12-10', false),
    linha('positioned', 'ideia', '2026-10-01', '2026-12-10', true),
  ]
  confere('datas informadas e a fase posicionada saem da historia (NGK-149)', [datasInformadas(historia, (i) => i), fasePosicionada(historia), fasePosicionada([])], [
    { ideia: '2026-10-01' },
    'construcao',
    null,
  ])
  const editadas = paraEditar(fases)
  confere('fases: gravar sem mexer nao renomeia a de partida (NGK-149)', paraGravar(editadas).map((f) => [f.name, f.limit_max]), [
    [null, null],
    [null, 3],
    [null, 5],
    [null, null],
    [null, null],
  ])
  const com = (i: number, campos: object) => editadas.map((f, j) => (j === i ? { ...f, ...campos } : f))
  confere(
    'fases: o que impede gravar (NGK-149)',
    [
      erroDasFases(editadas),
      erroDasFases(com(0, { nome: ' ' })),
      erroDasFases(com(0, { nome: 'Validacao' })),
      erroDasFases(editadas.slice(0, 4)),
      erroDasFases(mudarDeLugar(editadas, 4, 0)),
      erroDasFases(com(2, { compromisso: false })),
      erroDasFases(com(3, { entrega: false })),
      erroDasFases(mudarDeLugar(editadas, 2, 3)),
    ],
    [null, 'nome', 'repetido', 'encerrar', 'ordem', 'compromisso', 'entrega', 'entrega_antes'],
  )
  confere('mudar de lugar nao sai da lista (NGK-149)', [mudarDeLugar([1, 2, 3], 0, -1), mudarDeLugar([1, 2, 3], 2, 1)], [
    [1, 2, 3],
    [1, 3, 2],
  ])
}

// NGK-251: a suite no canto, os dados na barra de cima e os links entre as ferramentas.
{
  const ci = { id: 'ci', url: '/ci/' }
  confere(
    'suite: volta para onde a pessoa estava, e so dentro da ferramenta',
    [
      destino(ci, {}),
      destino(ci, { ci: '/ci/#/t/1-34' }),
      destino(ci, { ci: 'https://evil.test/' }),
      destino(ci, { ci: '//evil.test/' }),
      destino(ci, { ci: 7 }),
      destino({ id: 'd', url: 'https://d.example/' }, { d: 'https://d.example/x' }),
    ],
    ['/ci/', '/ci/#/t/1-34', '/ci/', '/ci/', '/ci/', 'https://d.example/'],
  )
  confere('entrada: a pagina da suite, a nao ser que se va a um lugar certo (NGK-254)', [null, '', '/', '/board', '/board/1', '/card/NGK-1'].map(vaiAoInicio), [true, true, true, true, false, false])
  const casa = 'https://sr03:8443'
  const fora = { target: '_blank', rel: 'noreferrer' }
  confere(
    'suite: link da casa na mesma aba, de fora em outra',
    [alvoDoLink(`${casa}/ci/#/t/1`, casa), alvoDoLink('/ci/', casa), alvoDoLink('https://github.com/x', casa), alvoDoLink('https://sr03/ci/', casa), alvoDoLink('http://[', casa)],
    [{}, {}, fora, fora, fora],
  )
  const links = (texto: string) => partesComLinks(texto).flatMap((p) => p.url ?? [])
  confere('comentario: os enderecos viram link, sem a pontuacao', links(`Decidido.\n${casa}/nagare/decisions/D-12\nVer [o PR](https://github.com/a/b/pull/4), e (https://x.test/a_(b)).`), [
    `${casa}/nagare/decisions/D-12`,
    'https://github.com/a/b/pull/4',
    'https://x.test/a_(b)',
  ])
  confere('comentario: so http vira link', links('javascript:alert(1) ftp://x https:// http://'), [])
  const texto = `a ${casa}/b, **c**`
  confere('comentario: nada do texto se perde', partesComLinks(texto).map((p) => p.texto).join(''), texto)
  const dado = (id: string, name?: string) => nomeDosDados({ id, project: name ? { id: '1', key: 'K', name } : null }, 'Nagare')
  confere('dados: de quem sao, sem o nome do projeto', [dado('nagare'), dado('sr-adv', 'Providências · SR Adv'), dado('batoom', 'Loja'), dado('x')], ['Nagare', 'SR Adv', 'Loja', 'x'])
  confere('integracoes: todo Nagare tem nome, o que traz e o que recebe', NAGARES.filter((id) => ['nome', 'traz', 'recebe'].some((c) => !(`integ.${id}.${c}` in pt))), [])
}

if (falhas > 0) throw new Error(`${falhas} de ${total} verificacoes falharam.`)
console.log(`${total} verificacoes das telas do Nagare passaram.`)
