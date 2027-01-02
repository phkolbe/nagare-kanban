/**
 * A area de Reports do Nagare sozinho (onda 1, 24/11/2026; plano no cofre:
 * `produtos/nagare/produto/plano-area-de-reports.md`).
 *
 * - `/nagare/kanban/reports`: o catalogo dos relatorios que a pessoa pode abrir.
 * - `/nagare/kanban/reports/<modelo>?period=...`: o relatorio ao vivo, com o periodo e o escopo na URL
 *   (o link pode ser copiado), imprimir e baixar a planilha (Excel ou CSV).
 * - Onda 2 (25/11/2026): o botao Emitir guarda o relatorio congelado e abre o emitido
 *   (`/nagare/kanban/reports/issued/<id>`, em `TelaEmitidos.tsx`); o catalogo mostra os ultimos.
 *
 * - Onda 4 (NGK-122, 30/11/2026): a lista livre de cartoes (REP-07) tem filtros proprios, escolha
 *   de colunas e filtros salvos nas preferencias da pessoa, e nao e emitida nem agendada; o
 *   aceite na homologacao (REP-14) escolhe a coluna da homologacao (padrao: a antes da entrega).
 *
 * - F5 DevOps (NGK-137, DVO-16, 11/12/2026): a trilha de mudanca para auditoria (REP-17) escolhe
 *   o deploy, confere a cadeia de hash e baixa o JSON com as entradas do livro.
 *
 * - NGK-206 (RI1–RI8, 19/12/2026): o relatorio de impacto (REP-19) escolhe um ou mais quadros, a
 *   data da mudanca e o limite de lote (Avancado); abre nos ultimos 90 dias; e emitido, nunca
 *   agendado; e quem administra, com a flag `impact_cases`, cria dali o rascunho de um caso.
 *
 * As Metricas servem para explorar; os Reports, para prestar contas de um periodo fechado.
 */

import { useEffect, useMemo, useRef, useState, type ReactNode, type RefObject } from 'react'
import { Link, useNavigate, useParams, useSearchParams } from 'react-router-dom'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { Aviso, Cabecalho, Carregando, ErroDeApi, Icone, hojeISO } from '@pampufa/ui'

import { useNagare } from '../../app/contexto'
import { consulta, nagare } from '../../api/nagare'
import { baixarLocal } from '../../api/sessaoLocal'
import { useProdutoSozinho } from '../../sozinho/produto'
import { anunciar } from '../../componentes/anunciar'
import { usePopoverPeloTeclado } from '../../componentes/popoverPeloTeclado'
import { Janela } from '../../componentes/Sobreposicao'
import { mensagemDeErro, useT } from '../../i18n'
import { useProjetos, useQuadro, useQuadros, useVinculo } from '../quadro/consultas'
import { useFiltrosSalvos } from '../quadro/visualizacao'
import { Documento } from './Documento'
import { corpoDaEmissao, type Emitido } from './emitidos'
import {
  abrirImpacto,
  alternarQuadro,
  corpoDoRascunho,
  limiteDeLote,
  MAXIMO_DE_QUADROS,
  mudancaNoPeriodo,
  quadrosEscolhidos,
  rascunhoPronto,
} from './impacto'
import { JanelaDeAgendar } from './TelaAgendamentos'
import { UltimosEmitidos } from './TelaEmitidos'
import {
  buscaDosParametros,
  motivoDoFechado,
  parametrosDaBusca,
  periodoVizinho,
  prontoParaPedir,
  proximoNoFuturo,
  type Documento as Doc,
  type ModeloDeRelatorio,
  type Parametros,
  type TipoDePeriodo,
} from './formato'
import {
  alternarCampo,
  CAMPOS_DA_LISTA,
  camposEscolhidos,
  clientesDosProjetos,
  MAXIMO_DE_FILTROS,
  parametrosDoFiltro,
  removerFiltro,
  salvarFiltro,
} from './listaLivre'

function useModelos() {
  const { produto } = useNagare()
  return useQuery({
    queryKey: ['nagare', produto, 'relatorios', 'modelos'],
    queryFn: () => nagare<{ items: ModeloDeRelatorio[] }>(produto, '/reports/templates'),
    staleTime: 60_000,
  })
}

export function TelaRelatorios() {
  const { modelo } = useParams()
  return modelo ? <TelaDoRelatorio key={modelo} modeloId={modelo} /> : <Catalogo />
}

function Catalogo() {
  const { t, eu } = useT()
  const { rota } = useNagare()
  const modelos = useModelos()
  return (
    <div className="ng-relatorios">
      <Cabecalho kicker="Nagare" titulo={t('relatorios.titulo')} />
      <p className="ng-relatorios-descricao">{t('relatorios.descricao')}</p>
      {modelos.isPending ? (
        <Carregando texto={t('comum.carregando')} />
      ) : modelos.isError ? (
        <ErroDeApi erro={modelos.error} />
      ) : (
        <ul className="ng-relatorios-catalogo">
          {modelos.data.items.map((m) => (
            <li key={m.id} className={`card ng-relatorio-modelo${m.available ? '' : ' fechado'}`}>
              <div className="mini">{m.code}</div>
              <h3>{m.available ? <Link to={rota(`relatorios/${m.id}`)}>{m.title}</Link> : m.title}</h3>
              <p>{m.description}</p>
              {!m.available && (
                <p className="mini">
                  <span aria-hidden="true">🔒</span>{' '}
                  {t(
                    (
                      {
                        papel: 'relatorios.so_administracao',
                        auditoria: 'auditoria.so_auditores',
                        plano: 'relatorios.indisponivel',
                      } as const
                    )[motivoDoFechado(m, eu?.role, eu?.is_auditor) ?? 'plano'],
                  )}
                </p>
              )}
            </li>
          ))}
        </ul>
      )}
      <UltimosEmitidos />
    </div>
  )
}

function TelaDoRelatorio({ modeloId }: { modeloId: string }) {
  const { t } = useT()
  const { produto, rota } = useNagare()
  const navegar = useNavigate()
  const [busca, setBusca] = useSearchParams()
  const modelos = useModelos()
  const quadros = useQuadros()
  const projetos = useProjetos()
  const vinculo = useVinculo()
  const { trocar } = useProdutoSozinho()
  const modelo = modelos.data?.items.find((m) => m.id === modeloId)
  const p = useMemo(() => parametrosDaBusca(busca), [busca])

  const mudar = (novo: Partial<Parametros>) => {
    setBusca(new URLSearchParams(buscaDosParametros({ ...p, ...novo }).slice(1)), { replace: true })
  }
  const abrirFiltro = (novo: Parametros) => setBusca(new URLSearchParams(buscaDosParametros(novo).slice(1)), { replace: true })

  // Quadro padrao, como nas Metricas: o do produto, senao o primeiro ativo.
  const quadroPadrao = vinculo.data?.link?.board_id ?? quadros.data?.items.find((q) => !q.archived)?.id
  useEffect(() => {
    if (modelo?.scope === 'board' && !p.board_id && quadroPadrao) mudar({ board_id: quadroPadrao })
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [modelo?.scope, p.board_id, quadroPadrao])
  // REP-19 (RI6): sem periodo na URL, os ultimos 90 dias em Intervalo; sem quadros, o padrao.
  useEffect(() => {
    if (modelo?.scope !== 'boards') return
    const novo = abrirImpacto(busca, hojeISO(), quadroPadrao)
    if (Object.keys(novo).length) mudar(novo)
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [modelo?.scope, quadroPadrao])

  const mudancaOk = mudancaNoPeriodo(p)
  const pronto = modelo ? prontoParaPedir(modelo, p) && mudancaOk : false
  const caminho = `/reports/${encodeURIComponent(modeloId)}${consulta({ ...p })}`
  const relatorio = useQuery({
    queryKey: ['nagare', produto, 'relatorios', modeloId, caminho],
    queryFn: () => nagare<Doc>(produto, caminho),
    enabled: pronto && Boolean(modelo?.available),
    placeholderData: (anterior) => anterior,
  })
  // Trocar filtro ou periodo refaz o relatorio no lugar: o leitor de tela ouve que mudou (WCAG 4.1.3, NGK-168).
  const atualizadoEm = relatorio.dataUpdatedAt
  const jaMostrou = useRef(false)
  useEffect(() => {
    if (!atualizadoEm) return
    if (!jaMostrou.current) {
      jaMostrou.current = true
      return
    }
    anunciar(t('a11y.relatorio_atualizado', { periodo: relatorio.data?.period?.label ?? '' }))
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [atualizadoEm])

  if (modelos.isPending) return <Carregando texto={t('comum.carregando')} />
  if (modelos.isError) return <ErroDeApi erro={modelos.error} />
  if (!modelo) return <Aviso tipo="erro">{t('erro.not_found')}</Aviso>

  const abrirProduto = (outro: string, quadroId: string) => {
    if (outro !== produto) trocar(outro)
    navegar(`${rota('relatorios/delivery_review')}${buscaDosParametros({ period: p.period, date: p.date, from: p.from, to: p.to, board_id: quadroId })}`)
  }
  const doc = relatorio.data
  const hoje = hojeISO()

  return (
    <div className="ng-relatorios">
      <div className="ng-relatorio-controles">
        <Link className="ng-relatorio-voltar mini" to={rota('relatorios')}>
          ‹ {t('relatorios.voltar')}
        </Link>
        <Cabecalho
          kicker={t('relatorios.titulo')}
          titulo={modelo.title}
          acoes={
            <AcoesDoRelatorio
              modeloId={modeloId}
              p={p}
              habilitado={Boolean(doc) && pronto}
              emitivel={modelo.issuable !== false}
              agendavel={modelo.schedulable !== false}
              json={modeloId === 'change_audit'}
              conferir={modeloId === 'change_audit' ? () => void relatorio.refetch() : undefined}
              extra={modelo.scope === 'boards' && doc && pronto ? <BotaoDoRascunho p={p} doc={doc} /> : undefined}
            />
          }
        />
        <div className="ng-barra ng-relatorio-barra">
          {modelo.scope === 'boards' && <SeletorDeQuadros valor={p.board_ids} mudar={(ids) => mudar({ board_ids: ids })} />}
          {(modelo.scope === 'board' || modelo.scope === 'cards') && (
            <select
              aria-label={t('relatorios.quadro')}
              value={p.board_id ?? ''}
              // A coluna escolhida e do quadro: trocar o quadro limpa a coluna.
              onChange={(e) => mudar({ board_id: e.target.value || undefined, column_id: undefined })}
            >
              <option value="" disabled={modelo.scope === 'board'}>
                {modelo.scope === 'board' ? t('relatorios.escolha_quadro') : t('listalivre.todos_quadros')}
              </option>
              {(quadros.data?.items ?? [])
                .filter((q) => !q.archived)
                .map((q) => (
                  <option key={q.id} value={q.id}>
                    {q.name}
                  </option>
                ))}
            </select>
          )}
          {modeloId === 'change_audit' && (
            <SeletorDeDeploy valor={p.deployment_id} mudar={(deploy) => mudar({ deployment_id: deploy })} />
          )}
          {modeloId === 'homologation_acceptance' && p.board_id && (
            <SeletorDeColuna
              quadroId={p.board_id}
              valor={p.column_id}
              mudar={(coluna) => mudar({ column_id: coluna })}
              vazio={t('aceite.coluna_padrao')}
              rotulo={t('aceite.coluna')}
            />
          )}
          {(modelo.scope === 'project' || modelo.scope === 'projects') && (
            <select
              aria-label={modelo.scope === 'project' ? t('relatorios.projeto') : t('relatorios.projetos')}
              value={(modelo.scope === 'project' ? p.project_id : p.project_ids) ?? ''}
              onChange={(e) => mudar(modelo.scope === 'project' ? { project_id: e.target.value } : { project_ids: e.target.value })}
            >
              <option value="" disabled={modelo.scope === 'project'}>
                {modelo.scope === 'project' ? t('relatorios.escolha_projeto') : t('relatorios.todos_projetos')}
              </option>
              {(projetos.data?.items ?? [])
                .filter((pr) => !pr.archived)
                .map((pr) => (
                  <option key={pr.id} value={pr.id}>
                    {pr.key} · {pr.name}
                  </option>
                ))}
            </select>
          )}
          <div className="abas" role="group" aria-label={t('relatorios.periodo')}>
            {(['week', 'month', 'custom'] as TipoDePeriodo[]).map((tipo) => (
              <button
                key={tipo}
                type="button"
                aria-pressed={p.period === tipo}
                onClick={() =>
                  mudar(
                    tipo === 'custom'
                      ? { period: tipo, date: undefined, from: doc?.period.from ?? p.from, to: doc?.period.to ?? p.to }
                      : { period: tipo, from: undefined, to: undefined, date: doc?.period.from },
                  )
                }
              >
                {t(tipo === 'week' ? 'relatorios.semana' : tipo === 'month' ? 'relatorios.mes' : 'relatorios.intervalo')}
              </button>
            ))}
          </div>
          {p.period === 'custom' ? (
            <>
              <label className="ng-relatorio-data">
                {t('relatorios.de')}
                <input type="date" value={p.from ?? ''} max={hoje} onChange={(e) => mudar({ from: e.target.value })} />
              </label>
              <label className="ng-relatorio-data">
                {t('relatorios.ate')}
                <input type="date" value={p.to ?? ''} max={hoje} onChange={(e) => mudar({ to: e.target.value })} />
              </label>
            </>
          ) : (
            doc && (
              <div className="ng-relatorio-navegar">
                <button type="button" className="btn sm ghost" aria-label={t('relatorios.anterior')} title={t('relatorios.anterior')} onClick={() => mudar(periodoVizinho(doc, -1))}>
                  ‹
                </button>
                <span>{doc.period.label}</span>
                <button
                  type="button"
                  className="btn sm ghost"
                  aria-label={t('relatorios.proximo')}
                  title={t('relatorios.proximo')}
                  disabled={proximoNoFuturo(doc, hoje)}
                  onClick={() => mudar(periodoVizinho(doc, 1))}
                >
                  ›
                </button>
              </div>
            )
          )}
          {modelo.scope === 'boards' && <ControlesDoImpacto p={p} mudar={mudar} mudancaOk={mudancaOk} hoje={hoje} />}
        </div>
        {modelo.scope === 'cards' && (
          <>
            <FiltrosDaLista p={p} mudar={mudar} />
            <FiltrosSalvos p={p} abrir={abrirFiltro} />
          </>
        )}
      </div>

      {!pronto ? (
        <Aviso tipo="info">
          {modelo.scope === 'project'
            ? t('relatorios.escolha_projeto')
            : modelo.scope === 'boards'
              ? mudancaOk
                ? t('impacto.escolha_quadros')
                : t('impacto.mudanca_fora')
              : t('relatorios.escolha_quadro')}
        </Aviso>
      ) : relatorio.isPending ? (
        <Carregando texto={t('comum.carregando')} />
      ) : relatorio.isError ? (
        <ErroDeApi erro={relatorio.error} />
      ) : (
        <div className={relatorio.isFetching ? 'ng-relatorio-ocupado' : undefined} aria-busy={relatorio.isFetching || undefined}>
          <Documento doc={relatorio.data} abrirProduto={modeloId === 'portfolio' ? abrirProduto : undefined} />
        </div>
      )}
    </div>
  )
}

function AcoesDoRelatorio({
  modeloId,
  p,
  habilitado,
  emitivel,
  agendavel = true,
  json = false,
  conferir,
  extra,
}: {
  modeloId: string
  p: Parametros
  habilitado: boolean
  emitivel: boolean
  /** o REP-19 e emitido, mas nunca agendado (RI5) */
  agendavel?: boolean
  /** o botao do rascunho de caso (REP-19, RI3) */
  extra?: ReactNode
  /** a trilha (REP-17) baixa tambem o JSON com as entradas do livro */
  json?: boolean
  /** a trilha (REP-17): conferir a cadeia de novo e reabrir o relatorio */
  conferir?: () => void
}) {
  const { t, eu } = useT()
  const { produto, rota } = useNagare()
  const navegar = useNavigate()
  const queryClient = useQueryClient()
  const [baixando, setBaixando] = useState(false)
  const [erro, setErro] = useState(false)
  const [agendando, setAgendando] = useState(false)
  // A lista livre (REP-07) so existe ao vivo: sem Emitir e sem Agendar.
  const podeEmitir = Boolean(eu?.capabilities.issue_reports) && emitivel
  const emitir = useMutation({
    mutationFn: () => nagare<Emitido>(produto, '/reports/issued', { metodo: 'POST', corpo: corpoDaEmissao(modeloId, p) }),
    onSuccess: (emitido) => {
      void queryClient.invalidateQueries({ queryKey: ['nagare', produto, 'emitidos'] })
      queryClient.setQueryData(['nagare', produto, 'emitidos', emitido.id], emitido)
      navegar(rota(`relatorios/emitidos/${emitido.id}`))
    },
  })

  const conferencia = useMutation({
    mutationFn: () => nagare<{ ok: boolean }>(produto, '/audit/check', { metodo: 'POST' }),
    onSuccess: () => conferir?.(),
  })

  const baixar = async (formato: 'xlsx' | 'csv' | 'json') => {
    setBaixando(true)
    setErro(false)
    try {
      const { arquivo, nome } = await baixarLocal(`/reports/${encodeURIComponent(modeloId)}/export${consulta({ ...p, format: formato })}`, {
        'X-Produto': produto,
      })
      const url = URL.createObjectURL(arquivo)
      const a = document.createElement('a')
      a.href = url
      a.download = nome
      document.body.appendChild(a)
      a.click()
      a.remove()
      setTimeout(() => URL.revokeObjectURL(url), 10_000)
    } catch {
      setErro(true)
    } finally {
      setBaixando(false)
    }
  }

  return (
    <div className="ng-relatorio-acoes">
      <button type="button" className="btn sm" disabled={!habilitado} title={t('relatorios.dica_imprimir')} onClick={() => window.print()}>
        <Icone nome="documento" tamanho={16} /> {t('relatorios.imprimir')}
      </button>
      <button type="button" className="btn sm ghost" disabled={!habilitado || baixando} onClick={() => baixar('xlsx')}>
        {baixando ? t('relatorios.baixando') : t('relatorios.excel')}
      </button>
      <button type="button" className="btn sm ghost" disabled={!habilitado || baixando} onClick={() => baixar('csv')}>
        {t('relatorios.csv')}
      </button>
      {json && (
        <button type="button" className="btn sm ghost" disabled={!habilitado || baixando} title={t('auditoria.dica_json')} onClick={() => baixar('json')}>
          {t('auditoria.json')}
        </button>
      )}
      {conferir && (
        <button type="button" className="btn sm" disabled={conferencia.isPending} title={t('auditoria.dica_conferir')} onClick={() => conferencia.mutate()}>
          {conferencia.isPending ? t('auditoria.conferindo') : t('auditoria.conferir')}
        </button>
      )}
      {conferencia.isError && (
        <span className="ng-ruim mini" role="alert">
          {mensagemDeErro(conferencia.error, t)}
        </span>
      )}
      {podeEmitir && (
        <button type="button" className="btn sm" disabled={!habilitado || emitir.isPending} title={t('relatorios.dica_emitir')} onClick={() => emitir.mutate()}>
          {emitir.isPending ? t('relatorios.emitindo') : t('relatorios.emitir')}
        </button>
      )}
      {podeEmitir && agendavel && (
        <button type="button" className="btn sm ghost" disabled={!habilitado} title={t('agenda.dica_agendar')} onClick={() => setAgendando(true)}>
          {t('agenda.agendar')}
        </button>
      )}
      {extra}
      {agendando && <JanelaDeAgendar modeloId={modeloId} p={p} fechar={() => setAgendando(false)} />}
      {emitir.isError && (
        <span className="ng-ruim mini" role="alert">
          {mensagemDeErro(emitir.error, t)}
        </span>
      )}
      {erro && (
        <span className="ng-ruim mini" role="alert">
          {t('relatorios.erro_planilha')}
        </span>
      )}
    </div>
  )
}

// ---------------------------------------------------------------------------
// REP-19, o relatorio de impacto (NGK-206, RI1–RI8)
// ---------------------------------------------------------------------------

/** Fecha o popover ao clicar fora dele (como o sino). */
function useFecharAoClicarFora(aberto: boolean, fechar: () => void, envoltorio: RefObject<HTMLElement>) {
  useEffect(() => {
    if (!aberto) return
    const clique = (e: MouseEvent) => {
      if (envoltorio.current && !envoltorio.current.contains(e.target as Node)) fechar()
    }
    document.addEventListener('mousedown', clique)
    return () => document.removeEventListener('mousedown', clique)
  }, [aberto, fechar, envoltorio])
}

/** Os quadros do relatorio (ate 20), num popover com caixas de marcar. */
function SeletorDeQuadros({ valor, mudar }: { valor: string | undefined; mudar: (ids: string | undefined) => void }) {
  const { t } = useT()
  const quadros = useQuadros()
  const [aberto, setAberto] = useState(false)
  const envoltorio = useRef<HTMLDivElement>(null)
  const fechar = () => setAberto(false)
  usePopoverPeloTeclado(aberto, fechar, envoltorio)
  useFecharAoClicarFora(aberto, fechar, envoltorio)
  const ativos = (quadros.data?.items ?? []).filter((q) => !q.archived)
  const escolhidos = quadrosEscolhidos(valor)
  const nomes = ativos.filter((q) => escolhidos.includes(q.id)).map((q) => q.name)
  const resumo = nomes.length === 0 ? t('impacto.escolha_quadros') : nomes.length === 1 ? nomes[0] : t('impacto.n_quadros', { n: nomes.length })
  const cheio = escolhidos.length >= MAXIMO_DE_QUADROS
  return (
    <div className="ng-impacto-pop" ref={envoltorio}>
      <button
        type="button"
        className="btn sm ghost ng-impacto-gatilho"
        aria-expanded={aberto}
        aria-haspopup="dialog"
        title={nomes.join(' · ') || undefined}
        onClick={() => setAberto(!aberto)}
      >
        <span className="visualmente-oculto">{t('impacto.quadros')}: </span>
        {resumo} <span aria-hidden="true">▾</span>
      </button>
      {aberto && (
        <div className="popover ng-impacto-caixa" role="dialog" aria-label={t('impacto.quadros')}>
          {ativos.length === 0 ? (
            <p className="mini">{t('impacto.nenhum_quadro')}</p>
          ) : (
            <fieldset className="ng-impacto-quadros">
              <legend className="visualmente-oculto">{t('impacto.quadros')}</legend>
              {ativos.map((q) => {
                const marcado = escolhidos.includes(q.id)
                return (
                  <label key={q.id}>
                    <input type="checkbox" checked={marcado} disabled={!marcado && cheio} onChange={() => mudar(alternarQuadro(valor, q.id))} /> {q.name}
                  </label>
                )
              })}
            </fieldset>
          )}
          {cheio && <p className="mini">{t('impacto.limite_quadros', { maximo: MAXIMO_DE_QUADROS })}</p>}
        </div>
      )}
    </div>
  )
}

/** A data da mudanca e o limite de lote (Avancado, RI4). */
function ControlesDoImpacto({
  p,
  mudar,
  mudancaOk,
  hoje,
}: {
  p: Parametros
  mudar: (novo: Partial<Parametros>) => void
  mudancaOk: boolean
  hoje: string
}) {
  const { t } = useT()
  const custom = p.period === 'custom'
  return (
    <>
      <label className="ng-relatorio-data" title={t('impacto.dica_mudanca')}>
        {t('impacto.mudanca')}
        <input
          type="date"
          value={p.change_date ?? ''}
          min={custom ? p.from : undefined}
          max={custom && p.to ? p.to : hoje}
          aria-invalid={!mudancaOk || undefined}
          onChange={(e) => mudar({ change_date: e.target.value || undefined })}
        />
      </label>
      {p.change_date && (
        <button type="button" className="btn sm ghost" aria-label={t('impacto.limpar_mudanca')} title={t('impacto.limpar_mudanca')} onClick={() => mudar({ change_date: undefined })}>
          ×
        </button>
      )}
      <Avancado valor={p.bulk_threshold} mudar={(limite) => mudar({ bulk_threshold: limite })} />
    </>
  )
}

function Avancado({ valor, mudar }: { valor: string | undefined; mudar: (limite: string | undefined) => void }) {
  const { t } = useT()
  const [aberto, setAberto] = useState(false)
  const [texto, setTexto] = useState(valor ?? '')
  useEffect(() => setTexto(valor ?? ''), [valor])
  const envoltorio = useRef<HTMLDivElement>(null)
  const fechar = () => setAberto(false)
  usePopoverPeloTeclado(aberto, fechar, envoltorio)
  useFecharAoClicarFora(aberto, fechar, envoltorio)
  const limite = limiteDeLote(texto)
  const aplicar = () => {
    if (limite === null) return
    if (limite !== valor) mudar(limite)
    setAberto(false)
  }
  return (
    <div className="ng-impacto-pop" ref={envoltorio}>
      <button type="button" className="btn sm ghost" aria-expanded={aberto} aria-haspopup="dialog" onClick={() => setAberto(!aberto)}>
        {t('impacto.avancado')}
        {valor !== undefined && (
          <span className="mini">
            {' '}
            · {t('impacto.limite_lote').toLowerCase()} {valor}
          </span>
        )}
      </button>
      {aberto && (
        <div className="popover ng-impacto-caixa ng-impacto-avancado" role="dialog" aria-label={t('impacto.avancado')}>
          <label className="campo">
            <span>{t('impacto.limite_lote')}</span>
            <input
              type="number"
              min={0}
              max={10000}
              step={1}
              inputMode="numeric"
              placeholder="10"
              value={texto}
              aria-invalid={limite === null || undefined}
              aria-describedby="ng-impacto-limite-dica"
              onChange={(e) => setTexto(e.target.value)}
              onKeyDown={(e) => {
                if (e.key === 'Enter') aplicar()
              }}
            />
          </label>
          <p id="ng-impacto-limite-dica" className="mini">
            {t('impacto.dica_limite_lote')}
          </p>
          {limite === null && (
            <p className="ng-ruim mini" role="alert">
              {t('impacto.limite_invalido')}
            </p>
          )}
          <div className="ng-impacto-rodape">
            <button type="button" className="btn sm" disabled={limite === null} onClick={aplicar}>
              {t('impacto.aplicar')}
            </button>
          </div>
        </div>
      )}
    </div>
  )
}

/** O rascunho de caso (RI3): so master e administradores, com a flag `impact_cases`. */
function BotaoDoRascunho({ p, doc }: { p: Parametros; doc: Doc }) {
  const { t, eu } = useT()
  const [aberto, setAberto] = useState(false)
  const administra = eu?.role === 'master' || eu?.role === 'administrator'
  if (!administra || !eu?.flags.impact_cases) return null
  return (
    <>
      <button type="button" className="btn sm ghost" title={t('impacto.dica_criar_caso')} onClick={() => setAberto(true)}>
        {t('impacto.criar_caso')}
      </button>
      {aberto && <JanelaDoRascunho p={p} doc={doc} fechar={() => setAberto(false)} />}
    </>
  )
}

function JanelaDoRascunho({ p, doc, fechar }: { p: Parametros; doc: Doc; fechar: () => void }) {
  const { t, data } = useT()
  const { produto } = useNagare()
  // Os quadros sao os do relatorio na tela (o escopo do Documento), com os nomes que ele mostrou.
  const quadros = ((doc.scope.boards as { id: string; name: string | null }[] | undefined) ?? []).filter((q) => q.id)
  const ids = quadros.map((q) => q.id)
  const [titulo, setTitulo] = useState('')
  const [rotulos, setRotulos] = useState<Record<string, string>>({})
  const [tentou, setTentou] = useState(false)
  const criar = useMutation({
    mutationFn: () => nagare<{ id: string; title: string }>(produto, '/impact-cases', { metodo: 'POST', corpo: corpoDoRascunho(titulo, ids, rotulos, p, doc) }),
  })
  const pronto = rascunhoPronto(titulo, ids, rotulos)
  const enviar = () => {
    setTentou(true)
    if (pronto) criar.mutate()
  }
  if (criar.isSuccess) {
    return (
      <Janela
        titulo={t('impacto.caso_titulo')}
        fechar={fechar}
        largura={480}
        rodape={
          <button type="button" className="btn sm" onClick={fechar}>
            {t('comum.fechar')}
          </button>
        }
      >
        <p role="status">{t('impacto.caso_criado', { titulo: criar.data.title })}</p>
      </Janela>
    )
  }
  return (
    <Janela
      titulo={t('impacto.caso_titulo')}
      fechar={fechar}
      largura={480}
      rodape={
        <>
          <button type="button" className="btn sm ghost" onClick={fechar}>
            {t('comum.cancelar')}
          </button>
          <button type="button" className="btn sm" disabled={criar.isPending} onClick={enviar}>
            {criar.isPending ? t('impacto.caso_criando') : t('impacto.caso_criar')}
          </button>
        </>
      }
    >
      <div className="ng-impacto-rascunho">
        <p className="mini">{t('impacto.dica_criar_caso')}</p>
        <p>
          {t('impacto.caso_periodo', { periodo: doc.period.label })}
          {typeof doc.scope.change_date === 'string' && ` · ${t('relatorios.mudanca_em', { data: data(doc.scope.change_date) })}`}
        </p>
        <label className="campo">
          <span>{t('impacto.caso_nome')}</span>
          <input type="text" required maxLength={200} value={titulo} aria-invalid={(tentou && !titulo.trim()) || undefined} onChange={(e) => setTitulo(e.target.value)} />
        </label>
        <p className="mini">{t('impacto.caso_explicacao')}</p>
        {quadros.map((q) => (
          <label key={q.id} className="campo">
            <span>{t('impacto.caso_rotulo', { quadro: q.name ?? q.id })}</span>
            <input
              type="text"
              required
              maxLength={120}
              value={rotulos[q.id] ?? ''}
              aria-invalid={(tentou && !(rotulos[q.id] ?? '').trim()) || undefined}
              onChange={(e) => setRotulos((r) => ({ ...r, [q.id]: e.target.value }))}
            />
          </label>
        ))}
        {tentou && !pronto && (
          <p className="ng-ruim mini" role="alert">
            {t('impacto.caso_falta')}
          </p>
        )}
        {criar.isError && (
          <p className="ng-ruim mini" role="alert">
            {mensagemDeErro(criar.error, t)}
          </p>
        )}
      </div>
    </Janela>
  )
}

interface DeployDaLista {
  id: string
  environment_key: string
  service: string | null
  version: string | null
  deployed_at: string
}

/** A trilha de um deploy so (REP-17): os ultimos deploys do produto; vazio, o periodo. */
function SeletorDeDeploy({ valor, mudar }: { valor: string | undefined; mudar: (deploy: string | undefined) => void }) {
  const { t, dataHora } = useT()
  const { produto } = useNagare()
  const deploys = useQuery({
    queryKey: ['nagare', produto, 'deploys', 'trilha'],
    queryFn: () => nagare<{ items: DeployDaLista[] }>(produto, `/deployments${consulta({ limit: 100 })}`),
    staleTime: 60_000,
  })
  return (
    <select aria-label={t('auditoria.deploy')} value={valor ?? ''} onChange={(e) => mudar(e.target.value || undefined)}>
      <option value="">{t('auditoria.todo_periodo')}</option>
      {(deploys.data?.items ?? []).map((d) => (
        <option key={d.id} value={d.id}>
          {dataHora(d.deployed_at)} · {d.environment_key}
          {d.service ? ` · ${d.service}` : ''}
          {d.version ? ` · ${d.version}` : ''}
        </option>
      ))}
    </select>
  )
}

/** Uma coluna do quadro (o filtro da lista livre e a homologacao do REP-14). */
function SeletorDeColuna({
  quadroId,
  valor,
  mudar,
  vazio,
  rotulo,
}: {
  quadroId: string
  valor: string | undefined
  mudar: (coluna: string | undefined) => void
  vazio: string
  rotulo: string
}) {
  const quadro = useQuadro(quadroId)
  const colunas = [...(quadro.data?.columns ?? [])].sort((a, b) => a.position - b.position)
  return (
    <select aria-label={rotulo} title={rotulo} value={valor ?? ''} onChange={(e) => mudar(e.target.value || undefined)}>
      <option value="">{vazio}</option>
      {colunas.map((c) => (
        <option key={c.id} value={c.id}>
          {c.name}
        </option>
      ))}
    </select>
  )
}

const CLASSES_DE_SERVICO = ['expedite', 'standard', 'fixed_date', 'intangible'] as const

/**
 * Os filtros da lista livre de cartoes (REP-07): projeto, cliente, classe, etiqueta, coluna,
 * criados ou entregues no periodo e as colunas da tabela.
 */
function FiltrosDaLista({ p, mudar }: { p: Parametros; mudar: (novo: Partial<Parametros>) => void }) {
  const { t } = useT()
  const projetos = useProjetos()
  const [etiqueta, setEtiqueta] = useState(p.tag ?? '')
  useEffect(() => setEtiqueta(p.tag ?? ''), [p.tag])
  const todos = projetos.data?.items ?? []
  const clientes = clientesDosProjetos(todos)
  const campos = camposEscolhidos(p.fields)
  const aplicarEtiqueta = () => {
    const valor = etiqueta.trim()
    if (valor !== (p.tag ?? '')) mudar({ tag: valor || undefined })
  }
  return (
    <div className="ng-barra ng-relatorio-barra ng-relatorio-filtros">
      <select aria-label={t('relatorios.projeto')} value={p.project_id ?? ''} onChange={(e) => mudar({ project_id: e.target.value || undefined })}>
        <option value="">{t('relatorios.todos_projetos')}</option>
        {todos
          .filter((pr) => !pr.archived)
          .map((pr) => (
            <option key={pr.id} value={pr.id}>
              {pr.key} · {pr.name}
            </option>
          ))}
      </select>
      <select aria-label={t('listalivre.cliente')} value={p.client ?? ''} onChange={(e) => mudar({ client: e.target.value || undefined })}>
        <option value="">{t('listalivre.todos_clientes')}</option>
        {clientes.map((c) => (
          <option key={c} value={c}>
            {c}
          </option>
        ))}
        {p.client && !clientes.includes(p.client) && <option value={p.client}>{p.client}</option>}
      </select>
      <select aria-label={t('listalivre.classe')} value={p.service_class ?? ''} onChange={(e) => mudar({ service_class: e.target.value || undefined })}>
        <option value="">{t('listalivre.todas_classes')}</option>
        {CLASSES_DE_SERVICO.map((c) => (
          <option key={c} value={c}>
            {t(`classe.${c}`)}
          </option>
        ))}
      </select>
      <input
        type="search"
        aria-label={t('listalivre.etiqueta')}
        placeholder={t('listalivre.etiqueta')}
        value={etiqueta}
        onChange={(e) => setEtiqueta(e.target.value)}
        onBlur={aplicarEtiqueta}
        onKeyDown={(e) => {
          if (e.key === 'Enter') aplicarEtiqueta()
        }}
      />
      {p.board_id && (
        <SeletorDeColuna
          quadroId={p.board_id}
          valor={p.column_id}
          mudar={(coluna) => mudar({ column_id: coluna })}
          vazio={t('listalivre.todas_colunas')}
          rotulo={t('listalivre.coluna')}
        />
      )}
      <select
        aria-label={t('listalivre.data')}
        value={p.date_field === 'delivered' ? 'delivered' : 'created'}
        onChange={(e) => mudar({ date_field: e.target.value === 'delivered' ? 'delivered' : undefined })}
      >
        <option value="created">{t('listalivre.criados')}</option>
        <option value="delivered">{t('listalivre.entregues')}</option>
      </select>
      <details className="ng-relatorio-campos">
        <summary>{t('listalivre.colunas')}</summary>
        <div className="ng-relatorio-campos-lista">
          {CAMPOS_DA_LISTA.map((c) => (
            <label key={c}>
              <input type="checkbox" checked={campos.includes(c)} onChange={() => mudar({ fields: alternarCampo(p.fields, c) })} /> {t(`listalivre.campo.${c}`)}
            </label>
          ))}
        </div>
      </details>
    </div>
  )
}

/** Os filtros salvos da pessoa (R39): salvar o que esta na tela com um nome, reabrir, apagar. */
function FiltrosSalvos({ p, abrir }: { p: Parametros; abrir: (novo: Parametros) => void }) {
  const { t } = useT()
  const [salvos, gravar] = useFiltrosSalvos()
  const [nome, setNome] = useState('')
  const [cheio, setCheio] = useState(false)
  const salvar = () => {
    const nova = salvarFiltro(salvos, nome, p)
    if (nova === null) {
      setCheio(Boolean(nome.trim()))
      return
    }
    setCheio(false)
    setNome('')
    gravar(nova)
  }
  return (
    <div className="ng-barra ng-relatorio-barra ng-relatorio-salvos">
      <input
        type="text"
        aria-label={t('listalivre.nome_do_filtro')}
        placeholder={t('listalivre.nome_do_filtro')}
        maxLength={80}
        value={nome}
        onChange={(e) => setNome(e.target.value)}
        onKeyDown={(e) => {
          if (e.key === 'Enter') salvar()
        }}
      />
      <button type="button" className="btn sm ghost" disabled={!nome.trim()} title={t('listalivre.dica_salvar')} onClick={salvar}>
        {t('listalivre.salvar_filtro')}
      </button>
      {cheio && (
        <span className="ng-ruim mini" role="alert">
          {t('listalivre.limite_de_filtros', { maximo: MAXIMO_DE_FILTROS })}
        </span>
      )}
      {salvos.length > 0 && <span className="mini">{t('listalivre.salvos')}</span>}
      {salvos.map((f) => (
        <span key={f.name} className="ng-relatorio-salvo">
          <button type="button" className="btn sm ghost" title={t('listalivre.abrir_filtro')} onClick={() => abrir(parametrosDoFiltro(f))}>
            {f.name}
          </button>
          <button
            type="button"
            className="btn sm ghost"
            aria-label={t('listalivre.apagar_filtro', { nome: f.name })}
            title={t('listalivre.apagar_filtro', { nome: f.name })}
            onClick={() => {
              if (window.confirm(t('listalivre.confirmar_apagar', { nome: f.name }))) gravar(removerFiltro(salvos, f.name))
            }}
          >
            ×
          </button>
        </span>
      ))}
    </div>
  )
}
