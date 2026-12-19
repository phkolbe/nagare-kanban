/**
 * Metricas de fluxo de um quadro (paridade com a tela antiga, N3): 9 indicadores, CFD,
 * dispersao, vazao, idade do WIP, eficiencia de fluxo, distribuicao, bloqueios, mix de classes,
 * Lei de Little, a previsao Monte Carlo (18/10/2026) e o KMM. Cada painel diz como ler e o que
 * e saudavel. Os textos que vem da API ja chegam na lingua da pessoa.
 *
 * NGK-123 (RM-05, 30/11/2026): o que a API ja calculava e nenhuma tela mostrava — periodo livre,
 * vazao por dia/semana/mes, linha do SLE na dispersao, mais indicadores do resumo, demanda por
 * projeto, mix por tipo de demanda e tipo de cartao e os prazos da data fixa.
 *
 * NGK-142 (RM-28, MT1–MT15, 09/12/2026): a navegacao. No alto, seis perguntas com o numero, a
 * tendencia e o sinal, e os alertas do quadro; abaixo, os paineis numa pagina so, em oito
 * assuntos recolhiveis, com o indice lateral que acompanha a leitura, os filtros fixos ao rolar,
 * o endereco por painel, o "Como ler este grafico" e os paineis fixados pela pessoa.
 *
 * NGK-137 (F5 DevOps, 10/12/2026): o nono assunto, Inteligencia (agentes de IA no fluxo, fluxo
 * real × quadro desenhado e piora do fluxo), cada painel atras da sua flag (Business), e a piora
 * do fluxo nos alertas do topo.
 */

import { useEffect, useId, useState, type CSSProperties, type ReactNode } from 'react'
import { Link, Navigate, useHref, useNavigate, useParams, useSearchParams } from 'react-router-dom'
import { Aviso, Cabecalho, Carregando, ErroDeApi, Tag, hojeISO } from '@pampufa/ui'

import { useNagare } from '../../app/contexto'
import { CLASSES, type ClasseServico, type SegmentoVisao } from '../../api/tipos'
import { CaixaDeLista } from '../../componentes/CaixaDeLista'
import {
  AreaEmpilhada,
  Barras,
  BarrasHorizontais,
  COR_CLASSE,
  Dispersao,
  FORMA_CLASSE,
  Histograma,
  Medidor,
  PontosPorColuna,
  Rosca,
  corDoCfd,
  type Percentil,
} from '../../graficos/Graficos'
import { ms } from '../../graficos/escalas'
import { anunciar } from '../../componentes/anunciar'
import { textoDoTitulo } from '../../componentes/tituloDaPagina'
import { useT, type Chave } from '../../i18n'
import { itensDoTrocadorDeQuadro } from '../projetos/listas'
import { useProjetos, useQuadro, useQuadros, useVinculo } from '../quadro/consultas'
import { useAssuntosRecolhidos, usePaineisFixados } from '../quadro/visualizacao'
import { SeloAtualizado } from '../quadro/SeloAtualizado'
import { PainelPessoas } from './PainelPessoas'
import {
  flagDoPainel,
  painelLigado,
  PERIODOS,
  useMetrica,
  type FiltrosMetricas,
  type Kmm,
  type Periodo,
  type Painel,
  type Resumo,
  type Series,
  type ValorMetrica,
} from './consultas'
import type { PainelEntregaDora } from './entrega'
import { buscaDoIndicador, formatarIndicador } from './formato'
import { Assunto, ContextoNavegacao, IndiceLateral, MenuDosAssuntos, MolduraPainel, useLeitura, type Navegacao } from './Navegacao'
import {
  alertasDoQuadro,
  alternarFixado,
  assuntoDoPainel,
  assuntosComAlerta,
  ehAssunto,
  escreverEndereco,
  fixadosValidos,
  idDoAssunto,
  idDoPainel,
  lerEndereco,
  PAINEIS,
  type AssuntoId,
  type Foco,
  type PainelId,
} from './assuntos'
import type { SinaisDoFluxo } from './inteligencia'
import { PainelAgentes } from './PainelAgentes'
import { PainelDevolucao } from './PainelDevolucao'
import { PainelDescarte } from './PainelDescarte'
import { PainelFluxoReal } from './PainelFluxoReal'
import { PainelPiora } from './PainelPiora'
import { PainelEntrega } from './PainelEntrega'
import { PainelSeguranca } from './PainelSeguranca'
import { PainelKmm } from './PainelKmm'
import { Alertas, Perguntas, perguntasDoFluxo } from './Perguntas'
import { PainelPrevisao } from './PainelPrevisao'

const TOM_PERCENTIL: Record<string, Percentil['tom']> = { p50: 'info', p70: 'sucesso', p85: 'alerta', p95: 'perigo' }

export function TelaMetricas() {
  const { quadroId } = useParams()
  const quadros = useQuadros()
  const vinculo = useVinculo()
  const { t } = useT()
  if (quadroId) return <MetricasDoQuadro key={quadroId} quadroId={quadroId} />
  if (quadros.isPending || vinculo.isPending) return <Carregando texto={t('comum.carregando')} />
  if (quadros.isError) return <ErroDeApi erro={quadros.error} />
  const padrao = vinculo.data?.link?.board_id ?? quadros.data.items.find((q) => !q.archived)?.id
  return padrao ? <Navigate to={padrao} replace /> : <Aviso tipo="info">{t('quadro.sem_quadro')}</Aviso>
}

const INDICADORES: { chave: string; rotulo: Chave; avancado: boolean; principal?: boolean }[] = [
  { chave: 'p50', rotulo: 'metricas.lead_p50', avancado: false, principal: true },
  { chave: 'customer_lead_time_p85', rotulo: 'metricas.lead_p85', avancado: false },
  { chave: 'system_lead_time', rotulo: 'metricas.ciclo', avancado: false },
  { chave: 'throughput', rotulo: 'metricas.vazao', avancado: false, principal: true },
  { chave: 'wip', rotulo: 'metricas.wip', avancado: false, principal: true },
  { chave: 'flow_efficiency', rotulo: 'metricas.eficiencia', avancado: true },
  { chave: 'due_date_performance', rotulo: 'metricas.prazos', avancado: false },
  { chave: 'sle_attainment', rotulo: 'metricas.sle', avancado: true },
  { chave: 'failure_demand', rotulo: 'metricas.falha', avancado: false },
]

/** NGK-123: o resto do resumo (o rotulo e a dica vem da API, na lingua da pessoa). */
const MAIS_INDICADORES = [
  'discovery_lead_time',
  'touch_time',
  'wait_time',
  'delivered',
  'arrival_rate',
  'net_flow',
  'avg_wip',
  'average_age',
  'oldest_age',
  'blocked_time',
  'blocked_cards',
  'throughput_variability',
  'littles_law_coherence',
  'rework_rate',
] as const

type Agrupamento = 'day' | 'week' | 'month'
const AGRUPAMENTOS: Agrupamento[] = ['day', 'week', 'month']

const COR_TIPO_DEMANDA: Record<string, string> = { value: 'var(--green)', failure: 'var(--red)', maintenance: 'var(--amber)' }

interface Mix {
  key: string
  label: string
  count: number
  pct: number | null
}

interface DemandaMeta {
  delivered_total?: number
  service_class_mix?: { key: string; count: number }[]
  demand_type_mix?: Mix[]
  value_area_mix?: Mix[]
  per_project?: { project_id: string | null; name: string; key: string | null; created: number; delivered: number; wip: number }[]
  due_date_performance?: {
    total: number
    on_time: number
    late: number
    pct: number | null
    mean_lateness_days: number | null
    worst_lateness_days: number | null
  }
}

function MetricasDoQuadro({ quadroId }: { quadroId: string }) {
  const { t, eu, numero, data, idioma } = useT()
  const { rota } = useNagare()
  const navegar = useNavigate()
  const quadros = useQuadros()
  const quadro = useQuadro(quadroId)
  const projetos = useProjetos()
  const hoje = hojeISO()
  const flags = eu?.flags ?? {}
  const segmentos: SegmentoVisao[] = [
    ...(flags.unified_flow !== false ? (['unified'] as const) : []),
    ...(flags.upstream_board !== false ? (['upstream'] as const) : []),
    ...(flags.downstream_board !== false ? (['downstream'] as const) : []),
  ]
  const padrao: FiltrosMetricas = { periodo: '90d', projeto: '', classe: '', segmento: segmentos[0] ?? 'unified' }
  // NGK-142 (MT5): os filtros, o assunto e o painel vivem no endereco; o link de um painel abre
  // a pagina nele, com os mesmos filtros.
  const [busca, setBusca] = useSearchParams()
  const [inicial] = useState(() => lerEndereco(busca, padrao, segmentos))
  const [filtros, setFiltros] = useState<FiltrosMetricas>(inicial.filtros)
  const [foco, setFoco] = useState<Foco>(inicial.foco)
  const enderecoAtual = escreverEndereco(filtros, padrao, foco)
  useEffect(() => {
    const agora = busca.toString()
    if (enderecoAtual.replace(/^\?/, '') !== agora) setBusca(new URLSearchParams(enderecoAtual), { replace: true })
  }, [enderecoAtual, busca, setBusca])

  const [cfdEntregues, setCfdEntregues] = useState(true)
  const [agrupamento, setAgrupamento] = useState<Agrupamento>('week')
  const criacao = quadro.data?.created_at ?? null
  const ligado = (p: Painel) => painelLigado(flags, p) && quadro.isSuccess
  const m = <T,>(p: Painel) => useMetrica<T>(quadroId, p, filtros, hoje, criacao, ligado(p))
  const resumo = m<Resumo>('summary')
  const vazao = useMetrica<Series>(quadroId, 'throughput', filtros, hoje, criacao, ligado('throughput'), { period: agrupamento })
  const distribuicao = m<Series>('distribution')
  const cfd = m<Series>('cfd')
  const dispersao = m<Series>('scatter')
  const idade = m<Series>('aging')
  const eficiencia = m<Series>('flow-efficiency')
  const bloqueios = m<Series>('blockers')
  const demanda = m<Series>('demand')
  const little = m<Series>('littles-law')
  const kmm = m<Kmm>('kmm')
  const doraLigado = flags.devops_delivery_metrics === true
  const dora = useMetrica<PainelEntregaDora>(quadroId, 'delivery', filtros, hoje, criacao, doraLigado && quadro.isSuccess)
  // F5 (NGK-137): os sinais da piora do fluxo tambem alimentam os alertas do topo; so com a flag.
  const sinais = useMetrica<SinaisDoFluxo>(quadroId, 'flow-signals', filtros, hoje, criacao, ligado('flow-signals'))

  // Meus paineis (MT8) e os assuntos recolhidos: da pessoa, em qualquer aparelho.
  const [fixadosGuardados, setFixados] = usePaineisFixados()
  const [recolhidosGuardados, setRecolhidos] = useAssuntosRecolhidos()
  const fixados = fixadosValidos(fixadosGuardados)
  const recolhidos = new Set(recolhidosGuardados.filter(ehAssunto))
  const porProjeto = flags.multi_project !== false
  const visivel = (p: PainelId) => p !== 'demanda-projeto' || porProjeto

  // A rolagem ate o alvo: tenta de novo enquanto o assunto abre e os paineis carregam.
  const [alvo, setAlvo] = useState<{ id: string; vez: number } | null>(null)
  useEffect(() => {
    if (!alvo) return
    let tentativas = 0
    let mexeu = false
    const parar = () => {
      mexeu = true
    }
    window.addEventListener('wheel', parar, { passive: true })
    window.addEventListener('touchmove', parar, { passive: true })
    window.addEventListener('keydown', parar)
    const temporizadores: number[] = []
    const rolar = (suave: boolean) => {
      const el = document.getElementById(alvo.id)
      if (!el) {
        if (tentativas++ < 20) temporizadores.push(window.setTimeout(() => rolar(suave), 50))
        return
      }
      if (!mexeu) el.scrollIntoView({ behavior: suave ? 'smooth' : 'auto', block: 'start' })
      // O foco fica no botao que levou ate la: o leitor de tela ouve o nome do destino (WCAG 4.1.3, NGK-168).
      if (suave) {
        const titulo = el.querySelector('h2, h3')
        if (titulo) anunciar(textoDoTitulo(titulo))
      }
    }
    rolar(true)
    // os paineis acima mudam de altura ao carregar: acerta de novo, se a pessoa nao rolou
    temporizadores.push(window.setTimeout(() => rolar(false), 900), window.setTimeout(() => rolar(false), 2200))
    return () => {
      temporizadores.forEach((n) => window.clearTimeout(n))
      window.removeEventListener('wheel', parar)
      window.removeEventListener('touchmove', parar)
      window.removeEventListener('keydown', parar)
    }
  }, [alvo])
  const ir = (destino: { assunto?: AssuntoId; painel?: PainelId }) => {
    const assunto = destino.painel ? assuntoDoPainel(destino.painel) : destino.assunto
    if (!assunto) return
    if (recolhidos.has(assunto)) setRecolhidos(recolhidosGuardados.filter((a) => a !== assunto))
    setFoco(destino.painel ? { painel: destino.painel } : { assunto })
    setAlvo({ id: destino.painel ? idDoPainel(destino.painel) : idDoAssunto(assunto), vez: Date.now() })
  }
  // O link de um painel ou assunto abre a pagina nele (e abre o assunto, se estiver recolhido).
  const [chegou, setChegou] = useState(false)
  useEffect(() => {
    if (chegou || !quadro.isSuccess) return
    setChegou(true)
    if (inicial.foco.assunto) ir(inicial.foco)
    // so na chegada, quando a pagina ja tem os assuntos
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [quadro.isSuccess])

  // A barra dos filtros fica fixa ao rolar, logo abaixo da barra de cima (tambem fixa); as duas
  // alturas afastam a rolagem e o indice.
  const [barra, setBarra] = useState<HTMLDivElement | null>(null)
  const [alturas, setAlturas] = useState({ topo: 61, barra: 56 })
  useEffect(() => {
    if (!barra || typeof ResizeObserver === 'undefined') return
    const topo = document.querySelector<HTMLElement>('.topbar')
    const medir = () => {
      const fixo = topo && getComputedStyle(topo).position === 'sticky' ? Math.ceil(topo.getBoundingClientRect().height) : 0
      const propria = Math.ceil(barra.getBoundingClientRect().height)
      setAlturas((antes) => (antes.topo === fixo && antes.barra === propria ? antes : { topo: fixo, barra: propria }))
    }
    medir()
    const observador = new ResizeObserver(medir)
    observador.observe(barra)
    if (topo) observador.observe(topo)
    return () => observador.disconnect()
  }, [barra])
  const [conteudo, setConteudo] = useState<HTMLDivElement | null>(null)
  const atual = useLeitura(conteudo, `${quadro.isSuccess}|${[...recolhidos].join()}|${porProjeto}`)
  const hrefDaPagina = useHref(rota(`metricas/${quadroId}`))

  if (quadro.isPending) return <Carregando texto={t('comum.carregando')} />
  if (quadro.isError) return <ErroDeApi erro={quadro.error} />
  const q = quadro.data
  const dias = (v: number) => `${numero(v, v < 10 ? 1 : 0)} ${t('unidade.dias')}`
  const percentis = (s: Series | undefined): Percentil[] =>
    Object.entries(s?.percentiles ?? {}).map(([chave, valor]) => ({ rotulo: `P${chave.slice(1)}`, valor, tom: TOM_PERCENTIL[chave] ?? 'info' }))
  const classes = CLASSES.map((c) => ({ chave: c, rotulo: t(`classe.${c}`), cor: COR_CLASSE[c]!, forma: FORMA_CLASSE[c] }))

  const perguntas = perguntasDoFluxo({ sleDias: q.sle_days, resumo: resumo.data, eficiencia: eficiencia.data, bloqueios: bloqueios.data, dora: dora.data, doraLigado })
  const alertas = alertasDoQuadro({ idade: idade.data, resumo: resumo.data, porProjeto, sinais: ligado('flow-signals') ? sinais.data : undefined })
  const navegacao: Navegacao = {
    enderecoDoPainel: (painel) => `${window.location.origin}${hrefDaPagina}${escreverEndereco(filtros, padrao, { painel })}`,
    fixados,
    alternarFixado: (painel) => setFixados(alternarFixado(fixados, painel)),
    recolhidos,
    alternarAssunto: (assunto) =>
      setRecolhidos(recolhidos.has(assunto) ? recolhidosGuardados.filter((a) => a !== assunto) : [...recolhidosGuardados.filter(ehAssunto), assunto]),
    ir,
    visivel,
    comAlerta: assuntosComAlerta(alertas, perguntas),
    atual,
  }
  const mudarFiltros = (novos: FiltrosMetricas) => {
    setFiltros(novos)
    setFoco({})
  }

  return (
    <ContextoNavegacao.Provider value={navegacao}>
    <div className="ng-metricas" style={{ '--ng-topo': `${alturas.topo}px`, '--ng-barra-fixa': `${alturas.barra}px` } as CSSProperties}>
      <Cabecalho
        kicker={t('metricas.kicker')}
        titulo={q.name}
        acoes={
          <>
            <SeloAtualizado quadroId={quadroId} />
            <CaixaDeLista
              compacto
              rotulo={t('quadro.trocar')}
              itens={itensDoTrocadorDeQuadro(quadros.data?.items ?? [], t('quadro.so_leitura'))}
              valor={quadroId}
              aoMudar={(id) => navegar(`${rota(`metricas/${id}`)}${escreverEndereco(filtros, padrao, foco)}`)}
            />
          </>
        }
      />
      <div className="ng-barra ng-barra-metricas ng-barra-fixa" ref={setBarra}>
        <MenuDosAssuntos />
        <div className="abas" role="group" aria-label={t('metricas.periodo')}>
          {PERIODOS.map((p) => (
            <button key={p.chave} type="button" aria-pressed={filtros.periodo === p.chave} onClick={() => mudarFiltros({ ...filtros, periodo: p.chave as Periodo })}>
              {t(`metricas.periodo.${p.chave}`)}
            </button>
          ))}
        </div>
        {filtros.periodo === 'custom' && (
          <span className="ng-periodo-livre">
            <label className="mini">
              {t('metricas.de')} <input type="date" value={filtros.de ?? ''} max={hoje} onChange={(e) => mudarFiltros({ ...filtros, de: e.target.value })} />
            </label>
            <label className="mini">
              {t('metricas.ate')} <input type="date" value={filtros.ate ?? ''} max={hoje} onChange={(e) => mudarFiltros({ ...filtros, ate: e.target.value })} />
            </label>
          </span>
        )}
        {porProjeto && (
          <select aria-label={t('filtros.projeto')} value={filtros.projeto} onChange={(e) => mudarFiltros({ ...filtros, projeto: e.target.value })}>
            <option value="">{t('metricas.todos_projetos')}</option>
            {(projetos.data?.items ?? []).map((p) => (
              <option key={p.id} value={p.id}>
                {p.key} · {p.name}
              </option>
            ))}
          </select>
        )}
        {flags.service_classes !== false && (
          <select aria-label={t('filtros.classe')} value={filtros.classe} onChange={(e) => mudarFiltros({ ...filtros, classe: e.target.value as ClasseServico | '' })}>
            <option value="">{t('metricas.todas_classes')}</option>
            {CLASSES.map((c) => (
              <option key={c} value={c}>
                {t(`classe.${c}`)}
              </option>
            ))}
          </select>
        )}
        {segmentos.length > 1 && (
          <div className="abas" role="group" aria-label={t('quadro.segmento')}>
            {segmentos.map((s) => (
              <button key={s} type="button" aria-pressed={filtros.segmento === s} onClick={() => mudarFiltros({ ...filtros, segmento: s })}>
                {t(`segmento.${s}`)}
              </button>
            ))}
          </div>
        )}
        <span className="ng-pilula" title={t('metricas.envelope_dica')}>
          {q.count_envelope_in_metrics ? t('metricas.envelope_contado') : t('metricas.envelope_fora')}
          <span className="visualmente-oculto">: {t('metricas.envelope_dica')}</span>
        </span>
      </div>

      <div className="ng-metricas-corpo">
        <IndiceLateral />
        <div className="ng-metricas-conteudo" ref={setConteudo}>
          <Perguntas
            dados={{ quadroId, sleDias: q.sle_days, resumo: resumo.data, eficiencia: eficiencia.data, bloqueios: bloqueios.data, kmm: kmm.data, dora: dora.data, flags }}
            perguntas={perguntas}
            ir={ir}
          />
          <Alertas alertas={alertas} ir={ir} />
          <p className="mini">{t('metricas.cada_painel')}</p>

          <Assunto assunto="indicadores">
            <MolduraPainel painel="principais" largo>
              {flags.metrics_basic === false ? (
                <Bloqueado flag="metrics_basic" />
              ) : resumo.isPending ? (
                <Carregando texto={t('comum.carregando')} />
              ) : resumo.isError ? (
                <ErroDeApi erro={resumo.error} />
              ) : (
                <div className="ng-indicadores">
                  {INDICADORES.map((ind) => {
                    const fechado = ind.avancado && flags.metrics_advanced === false
                    const valor: ValorMetrica | undefined =
                      ind.chave === 'p50'
                        ? {
                            value: resumo.data.percentiles.p50 ?? null,
                            unit: 'days',
                            trend_pct: null,
                            sample_size: resumo.data.sample_size,
                            previous_value: null,
                            low_confidence: resumo.data.low_confidence,
                            label: null,
                            description: t('metricas.lead_p50_dica'),
                            higher_is_better: false,
                          }
                        : resumo.data.metrics[ind.chave]
                    const buscaDoInd = buscaDoIndicador(ind.chave, filtros)
                    return (
                      <Indicador
                        key={ind.chave}
                        rotulo={t(ind.rotulo)}
                        valor={valor}
                        principal={ind.principal}
                        fechado={fechado}
                        para={buscaDoInd === null ? undefined : `${rota(`quadro/${quadroId}`)}?${buscaDoInd}`}
                      />
                    )
                  })}
                </div>
              )}
            </MolduraPainel>
            <MolduraPainel painel="mais-indicadores" largo>
              {flags.metrics_basic === false ? (
                <Bloqueado flag="metrics_basic" />
              ) : !resumo.data ? (
                <Carregando texto={t('comum.carregando')} />
              ) : (
                <>
                  <p className="mini">{t('metricas.mais_indicadores_nota')}</p>
                  <div className="ng-indicadores">
                    {MAIS_INDICADORES.filter((chave) => resumo.data.metrics[chave]).map((chave) => {
                      const valor = resumo.data.metrics[chave]!
                      return <Indicador key={chave} rotulo={valor.label ?? chave} valor={valor} fechado={false} />
                    })}
                  </div>
                </>
              )}
            </MolduraPainel>
          </Assunto>

          <Assunto assunto="fluxo">
            <PainelDe api="cfd" painel="cfd" consulta={cfd} unico>
              {(d) => {
                // Uma cor por etapa na ordem do fluxo; a entrega num neutro (18/10/2026).
                const familia = (s: (typeof d.series)[number]) =>
                  s.is_delivery_point || s.column_kind === 'done' ? 'entrega' : s.segment === 'upstream' ? 'upstream' : 'downstream'
                const cores = new Map<string, string>()
                d.series.filter((s) => familia(s) !== 'entrega').forEach((s, i) => cores.set(s.key, corDoCfd(i)))
                const entrega = d.series.find((s) => familia(s) === 'entrega')
                const comprometidas = d.series.filter((s) => familia(s) === 'downstream')
                // Entregues do periodo (18/10/2026): a faixa da entrega comeca em zero no inicio da
                // janela, como na leitura padrao do CFD, e cresce na inclinacao da vazao; a chave
                // "Mostrar entregues" tira a faixa para ver so o trabalho em andamento.
                const valores = (s: (typeof d.series)[number]) => {
                  const v = s.points.map((p) => Number(p.y) || 0)
                  if (familia(s) !== 'entrega') return v
                  const base = v[0] ?? 0
                  return v.map((n) => Math.max(0, n - base))
                }
                const rotulo = (s: (typeof d.series)[number]) =>
                  familia(s) === 'entrega' ? t('metricas.cfd_entregue_periodo', { nome: s.label ?? s.key }) : (s.label ?? s.key)
                const visiveis = d.series.filter((s) => cfdEntregues || familia(s) !== 'entrega')
                const series = [...visiveis].reverse()
                const x = (d.series[0]?.points ?? []).map((p) => ms(String(p.t ?? p.x)))
                // Lei de Little no cursor: vazao das ultimas 4 semanas (entregas acumuladas na data
                // menos as de 28 dias antes, ou desde o inicio da janela), WIP comprometido (do ponto
                // de compromisso ate antes da entrega) e lead time = WIP / vazao. Contas lineares,
                // feitas uma vez por desenho.
                const acumuladas = entrega?.points.map((p) => Number(p.y) || 0) ?? []
                const wip = x.map((_, i) => comprometidas.reduce((soma, s) => soma + (Number(s.points[i]?.y) || 0), 0))
                const QUATRO_SEMANAS = 28 * 86_400_000
                let inicio = 0
                const little = x.map((agora, i) => {
                  while (inicio < i && x[inicio]! < agora - QUATRO_SEMANAS) inicio += 1
                  const semanas = (agora - x[inicio]!) / (7 * 86_400_000)
                  if (!entrega || semanas <= 0) return null
                  const vazao = ((acumuladas[i] ?? 0) - (acumuladas[inicio] ?? 0)) / semanas
                  const lead = vazao > 0 ? (wip[i]! / vazao) * 7 : null
                  return t('metricas.cfd_little', {
                    vazao: numero(vazao, 1),
                    wip: numero(wip[i]!, 0),
                    lead: lead === null ? '—' : dias(lead),
                  })
                })
                // A linha do compromisso: no topo da primeira etapa comprometida (as series vao de baixo para cima).
                const limite = comprometidas[0] ? { chave: comprometidas[0].key, rotulo: t('quadro.compromisso') } : undefined
                return (
                  <AreaEmpilhada
                    titulo={t('metricas.cfd')}
                    limite={limite}
                    extra={(i) => little[i] ?? null}
                    nota={t('metricas.cfd_nota')}
                    acoes={
                      <label className="ng-alternar mini">
                        <input type="checkbox" checked={cfdEntregues} onChange={(e) => setCfdEntregues(e.target.checked)} />
                        {t('metricas.cfd_mostrar_entregues')}
                      </label>
                    }
                    x={x}
                    rotuloY={d.y_label ?? undefined}
                    formatarX={(v) => data(new Date(v).toISOString())}
                    series={series.map((s) => ({
                      chave: s.key,
                      rotulo: rotulo(s),
                      valores: valores(s),
                      cor: cores.get(s.key) ?? 'var(--ng-cfd-entrega)',
                    }))}
                    tabela={{
                      colunas: [t('metricas.data'), ...visiveis.map(rotulo)],
                      linhas: x.map((v, i) => [data(new Date(v).toISOString()), ...visiveis.map((s) => valores(s)[i] ?? 0)]),
                    }}
                  />
                )
              }}
            </PainelDe>
            <PainelDe api="aging" painel="idade" consulta={idade} unico>
              {(d) => {
                const colunas = (d.categories as { id: string; name: string; count?: number; wip_max?: number | null }[]).map((c) => ({
                  id: c.id,
                  nome: c.name,
                  sub: c.wip_max ? `${c.count ?? 0}/${c.wip_max}` : String(c.count ?? 0),
                }))
                const pontos = (d.series.find((s) => s.key === 'cards')?.points ?? []).map((p) => ({
                  coluna: String(p.column_id ?? p.x),
                  y: Number(p.y),
                  grupo: String(p.service_class ?? 'standard'),
                  rotulo: `${String(p.key ?? '')} ${String(p.title ?? '')}`.trim(),
                }))
                return (
                  <PontosPorColuna
                    titulo={t('metricas.idade')}
                    nota={t('metricas.idade_nota')}
                    colunas={colunas}
                    pontos={pontos}
                    referencias={percentis(d)}
                    grupos={classes}
                    formatarY={dias}
                    rotuloY={d.y_label ?? undefined}
                    tabela={{ colunas: [t('metricas.cartao'), t('metricas.coluna'), t('metricas.dias')], linhas: pontos.map((p) => [p.rotulo, colunas.find((c) => c.id === p.coluna)?.nome ?? '', numero(p.y, 1)]) }}
                  />
                )
              }}
            </PainelDe>
            <PainelDe api="littles-law" painel="little" consulta={little} unico>
              {(d) => {
                const meta = d.meta as {
                  coherence_ratio?: number
                  stable?: boolean
                  verdict?: string
                  avg_wip?: number
                  throughput_per_week?: number
                  avg_system_lead_time_days?: number
                }
                if (meta.coherence_ratio == null) return <p className="mini">{t('metricas.little_vazio')}</p>
                return (
                  <Medidor
                    titulo={t('metricas.little')}
                    nota={t('metricas.little_nota')}
                    valor={meta.coherence_ratio}
                    min={0}
                    max={2}
                    alvo={1}
                    rotuloAlvo={t('a11y.alvo', { valor: `${numero(1, 0)}×` })}
                    rotuloValor={`${numero(meta.coherence_ratio, 2)}×`}
                    tom={meta.stable ? 'sucesso' : 'alerta'}
                    rodape={
                      <div>
                        {meta.verdict && <p>{meta.verdict}</p>}
                        <dl className="ng-numeros">
                          <div>
                            <dt>{t('metricas.wip_medio')}</dt>
                            <dd>{numero(meta.avg_wip ?? 0, 1)}</dd>
                          </div>
                          <div>
                            <dt>{t('metricas.vazao_semana')}</dt>
                            <dd>{numero(meta.throughput_per_week ?? 0, 1)}</dd>
                          </div>
                          <div>
                            <dt>{t('metricas.ciclo_medio')}</dt>
                            <dd>{dias(meta.avg_system_lead_time_days ?? 0)}</dd>
                          </div>
                        </dl>
                      </div>
                    }
                  />
                )
              }}
            </PainelDe>
            <PainelDe api="flow-efficiency" painel="eficiencia" consulta={eficiencia}>
              {(d) => {
                const meta = d.meta as {
                  flow_efficiency?: number
                  touch_days?: number
                  wait_days?: number
                  envelope_days?: number
                  include_envelope?: boolean
                  interpretation?: string
                  by_column?: { column_name: string; avg_days_per_card: number; share_of_lead_time_pct: number; kind: string }[]
                  /** NGK-134 (DVO-04): CI time inside the touch time; only with `devops_dev_feedback`. */
                  pipeline_days?: number
                  pipeline_share_of_touch_pct?: number | null
                }
                const entregues = d.sample_size || 1
                const esteira = meta.pipeline_days ?? 0
                const series = [
                  { chave: 'touch', rotulo: t('metricas.toque'), cor: 'var(--green)' },
                  ...(esteira > 0 ? [{ chave: 'pipeline', rotulo: t('metricas.esteira'), cor: 'var(--ng-esteira, #5b8def)' }] : []),
                  { chave: 'wait', rotulo: t('metricas.espera'), cor: 'var(--amber)' },
                  ...(meta.include_envelope ? [{ chave: 'envelope', rotulo: t('metricas.envelope'), cor: 'var(--gold)' }] : []),
                ]
                const colunas = [...(meta.by_column ?? [])].sort((a, b) => b.avg_days_per_card - a.avg_days_per_card).slice(0, 10)
                return (
                  <div className="ng-duas">
                    <BarrasHorizontais
                      titulo={t('metricas.eficiencia_titulo')}
                      nota={
                        <>
                          {t('metricas.eficiencia_nota')}
                          {meta.interpretation && (
                            <>
                              {' '}
                              <b>{meta.interpretation}</b>
                            </>
                          )}
                        </>
                      }
                      series={series}
                      formatarValor={dias}
                      linhas={[
                        {
                          rotulo: t('metricas.item_medio'),
                          segmentos: [
                            { chave: 'touch', valor: ((meta.touch_days ?? 0) - esteira) / entregues },
                            ...(esteira > 0 ? [{ chave: 'pipeline', valor: esteira / entregues }] : []),
                            { chave: 'wait', valor: (meta.wait_days ?? 0) / entregues },
                            ...(meta.include_envelope ? [{ chave: 'envelope', valor: (meta.envelope_days ?? 0) / entregues }] : []),
                          ],
                          nota:
                            esteira > 0
                              ? `${t('metricas.toque_pct', { pct: numero(meta.flow_efficiency ?? 0, 0) })} · ${t('metricas.esteira_pct', { pct: numero(meta.pipeline_share_of_touch_pct ?? 0, 0) })}`
                              : t('metricas.toque_pct', { pct: numero(meta.flow_efficiency ?? 0, 0) }),
                        },
                      ]}
                    />
                    <BarrasHorizontais
                      titulo={t('metricas.onde_acumula')}
                      nota={t('metricas.onde_acumula_nota')}
                      series={[{ chave: 'dias', rotulo: t('metricas.dias_por_cartao'), cor: 'var(--ng-rampa-b)' }]}
                      formatarValor={dias}
                      linhas={colunas.map((c) => ({
                        rotulo: c.column_name,
                        segmentos: [{ chave: 'dias', valor: c.avg_days_per_card }],
                        nota: t('metricas.do_lead_time', { pct: numero(c.share_of_lead_time_pct, 0) }),
                      }))}
                      tabela={{ colunas: [t('metricas.coluna'), t('metricas.dias_por_cartao'), '%'], linhas: colunas.map((c) => [c.column_name, numero(c.avg_days_per_card, 1), numero(c.share_of_lead_time_pct, 0)]) }}
                    />
                  </div>
                )
              }}
            </PainelDe>
          </Assunto>

          <Assunto assunto="tempo">
            <PainelDe api="scatter" painel="dispersao" consulta={dispersao} unico>
              {(d) => {
                // NGK-123: a linha do SLE do quadro (a serie "sle" da API) junto dos percentis.
                const sle = Number(d.series.find((s) => s.key === 'sle')?.points[0]?.y)
                const referencias: Percentil[] = [
                  ...percentis(d),
                  ...(Number.isFinite(sle) && sle > 0 ? [{ rotulo: `${t('metricas.sle_linha')} ${numero(sle, 0)}`, valor: sle, tom: 'destaque' }] : []),
                ]
                const pontos = (d.series.find((s) => s.mark === 'dot')?.points ?? []).map((p) => ({
                  x: ms(String(p.x)),
                  y: Number(p.y),
                  grupo: String(p.service_class ?? 'standard'),
                  rotulo: `${String(p.key ?? '')} ${String(p.title ?? '')}`.trim(),
                }))
                return (
                  <Dispersao
                    titulo={t('metricas.dispersao')}
                    nota={t('metricas.dispersao_nota')}
                    pontos={pontos}
                    grupos={classes}
                    percentis={referencias}
                    formatarX={(v) => data(new Date(v).toISOString())}
                    formatarY={dias}
                    rotuloY={d.y_label ?? undefined}
                    tabela={{ colunas: [t('metricas.cartao'), t('metricas.entregue'), t('metricas.dias')], linhas: pontos.map((p) => [p.rotulo, data(new Date(p.x).toISOString()), numero(p.y, 1)]) }}
                  />
                )
              }}
            </PainelDe>
            <PainelDe api="distribution" painel="distribuicao" consulta={distribuicao} unico>
              {(d) => {
                const faixasDeValor = (d.series[0]?.points ?? []).map((p) => ({ de: Number(p.x), ate: Number(p.x_end ?? p.x), contagem: Number(p.y) }))
                return (
                  <Histograma
                    titulo={t('metricas.distribuicao')}
                    nota={t('metricas.distribuicao_nota')}
                    faixasDeValor={faixasDeValor}
                    marcadores={percentis(d).map((p) => ({ rotulo: p.rotulo, valor: p.valor, destaque: p.rotulo === 'P85' }))}
                    formatarX={(v) => numero(v, 0)}
                    rotuloY={d.y_label ?? undefined}
                    tabela={{ colunas: [t('metricas.faixa_dias'), t('metricas.itens')], linhas: faixasDeValor.map((f) => [`${numero(f.de, 0)}–${numero(f.ate, 0)}`, f.contagem]) }}
                  />
                )
              }}
            </PainelDe>
            <MolduraPainel painel="previsao" largo unico>
              <PainelPrevisao quadroId={quadroId} projetoId={filtros.projeto} />
            </MolduraPainel>
          </Assunto>

          <Assunto assunto="entrega">
            <PainelDe api="throughput" painel="vazao" consulta={vazao} unico>
              {(d) => {
                const barras = d.series.find((s) => s.mark === 'bar') ?? d.series[0]
                const media = d.series.find((s) => s !== barras)
                const mes = new Intl.DateTimeFormat(idioma, { month: 'short', year: '2-digit', timeZone: 'UTC' })
                const rotuloX = (x: string) => (agrupamento === 'month' ? mes.format(new Date(`${x.slice(0, 10)}T00:00:00Z`)) : data(x).slice(0, 5))
                const itens = (barras?.points ?? []).map((p) => ({ rotulo: rotuloX(String(p.x)), valor: Number(p.y) || 0 }))
                return (
                  <Barras
                    titulo={t('metricas.vazao_titulo')}
                    nota={t('metricas.vazao_nota')}
                    acoes={
                      <div className="abas" role="group" aria-label={t('metricas.vazao_por')}>
                        {AGRUPAMENTOS.map((a) => (
                          <button key={a} type="button" aria-pressed={agrupamento === a} onClick={() => setAgrupamento(a)}>
                            {t(`metricas.vazao.${a}`)}
                          </button>
                        ))}
                      </div>
                    }
                    itens={itens}
                    legendaBarras={barras?.label ?? undefined}
                    linha={media ? { rotulo: media.label ?? '', valores: media.points.map((p) => (p.y == null ? null : Number(p.y))) } : undefined}
                    rotuloY={d.y_label ?? undefined}
                    formatarValor={(v) => numero(v, v % 1 ? 1 : 0)}
                    tabela={{ colunas: [t('metricas.periodo'), barras?.label ?? ''], linhas: itens.map((i) => [i.rotulo, i.valor]) }}
                  />
                )
              }}
            </PainelDe>
            {/* F3 DevOps (NGK-135): so com a flag (Business); sem ela, bloqueado pelo plano (MT9). */}
            <MolduraPainel painel="dora" largo>
              {doraLigado ? (
                <PainelEntrega quadroId={quadroId} filtros={filtros} hoje={hoje} criacao={criacao} ligado={quadro.isSuccess} />
              ) : (
                <Bloqueado flag="devops_delivery_metrics" />
              )}
            </MolduraPainel>
          </Assunto>

          <Assunto assunto="demanda">
            <PainelDe api="demand" painel="mix" consulta={demanda}>
              {(d) => {
                const meta = d.meta as DemandaMeta
                const prazos = meta.due_date_performance
                const total = numero(meta.delivered_total ?? 0, 0)
                const mix = (linhas: Mix[] | undefined, cor: (m: Mix, i: number) => string) =>
                  (linhas ?? []).map((f, i) => ({ chave: f.key, rotulo: f.label, valor: f.count, cor: cor(f, i) }))
                return (
                  <div className="ng-tres">
                  <Rosca
                    titulo={t('metricas.mix')}
                    nota={t('metricas.mix_nota')}
                    valorCentro={numero(meta.delivered_total ?? 0, 0)}
                    rotuloCentro={t('metricas.entregues')}
                    fatias={(meta.service_class_mix ?? []).map((f) => ({
                      chave: f.key,
                      rotulo: t(`classe.${f.key as ClasseServico}`),
                      valor: f.count,
                      cor: COR_CLASSE[f.key] ?? 'var(--navy)',
                      forma: FORMA_CLASSE[f.key],
                    }))}
                  />
                  <Rosca
                    titulo={t('metricas.mix_tipo')}
                    nota={t('metricas.mix_tipo_nota')}
                    valorCentro={total}
                    rotuloCentro={t('metricas.entregues')}
                    fatias={mix(meta.demand_type_mix, (f) => COR_TIPO_DEMANDA[f.key] ?? 'var(--navy)')}
                  />
                  <Rosca
                    titulo={t('metricas.mix_area')}
                    nota={t('metricas.mix_area_nota')}
                    valorCentro={total}
                    rotuloCentro={t('metricas.entregues')}
                    fatias={mix(meta.value_area_mix, (_, i) => corDoCfd(i))}
                  />
                  <section className="ng-prazos" aria-label={t('metricas.prazos_titulo')}>
                    <h3 className="ng-subtitulo">{t('metricas.prazos_titulo')}</h3>
                    <p className="mini">{t('metricas.prazos_nota')}</p>
                    {!prazos || prazos.total === 0 ? (
                      <p className="mini">{t('metricas.sem_prazos')}</p>
                    ) : (
                      <dl className="ng-numeros">
                        <div>
                          <dt>{t('metricas.com_prazo')}</dt>
                          <dd>{numero(prazos.total, 0)}</dd>
                        </div>
                        <div>
                          <dt>{t('metricas.no_prazo')}</dt>
                          <dd>
                            {numero(prazos.on_time, 0)}
                            {prazos.pct != null && <span className="mini"> ({numero(prazos.pct, 0)}%)</span>}
                          </dd>
                        </div>
                        <div>
                          <dt>{t('metricas.atrasados')}</dt>
                          <dd>{numero(prazos.late, 0)}</dd>
                        </div>
                        <div>
                          <dt>{t('metricas.atraso_medio')}</dt>
                          <dd>{prazos.mean_lateness_days == null ? '—' : dias(prazos.mean_lateness_days)}</dd>
                        </div>
                        <div>
                          <dt>{t('metricas.pior_atraso')}</dt>
                          <dd>{prazos.worst_lateness_days == null ? '—' : dias(prazos.worst_lateness_days)}</dd>
                        </div>
                      </dl>
                    )}
                  </section>
                  </div>
                )
              }}
            </PainelDe>
            {porProjeto && (
              <PainelDe api="demand" painel="demanda-projeto" consulta={demanda} unico>
              {(d) => {
                const porProjeto = (d.meta as DemandaMeta).per_project ?? []
                const rotulo = (p: (typeof porProjeto)[number]) => (p.key ? `${p.key} · ${p.name}` : p.name)
                return (
                  <BarrasHorizontais
                    titulo={t('metricas.demanda_projeto')}
                    nota={t('metricas.demanda_projeto_nota')}
                    series={[
                      { chave: 'created', rotulo: t('metricas.entraram'), cor: 'var(--ng-rampa-b)' },
                      { chave: 'delivered', rotulo: t('metricas.entregues_titulo'), cor: 'var(--green)' },
                      { chave: 'wip', rotulo: t('metricas.em_andamento'), cor: 'var(--amber)' },
                    ]}
                    larguraRotulo={220}
                    larguraNota={130}
                    formatarValor={(v) => numero(v, 0)}
                    linhas={porProjeto.map((p) => ({
                      rotulo: rotulo(p),
                      segmentos: [
                        { chave: 'created', valor: p.created },
                        { chave: 'delivered', valor: p.delivered },
                        { chave: 'wip', valor: p.wip },
                      ],
                      nota: `${numero(p.created, 0)} → ${numero(p.delivered, 0)} · ${numero(p.wip, 0)}`,
                    }))}
                    textoVazio={t('metricas.sem_demanda_projeto')}
                    tabela={{
                      colunas: [t('metricas.projeto'), t('metricas.entraram'), t('metricas.entregues_titulo'), t('metricas.em_andamento')],
                      linhas: porProjeto.map((p) => [rotulo(p), p.created, p.delivered, p.wip]),
                    }}
                  />
                )
              }}
              </PainelDe>
            )}
            {/* NGK-150 (UP8): so com a flag (Business); sem ela, bloqueado pelo plano (MT9). */}
            <MolduraPainel painel="descarte" largo>
              {flags.cost_of_delay === true ? (
                <PainelDescarte quadroId={quadroId} filtros={filtros} hoje={hoje} criacao={criacao} ligado={ligado('discard')} />
              ) : (
                <Bloqueado flag="cost_of_delay" />
              )}
            </MolduraPainel>
          </Assunto>

          <Assunto assunto="riscos">
            <PainelDe api="blockers" painel="bloqueios" consulta={bloqueios} unico>
              {(d) => {
                const pareto = ((d.meta as { pareto?: { category: string; label: string; days: number; count: number; share_pct: number }[] }).pareto ?? [])
                return (
                  <BarrasHorizontais
                    titulo={t('metricas.bloqueios')}
                    nota={t('metricas.bloqueios_nota')}
                    series={[{ chave: 'dias', rotulo: t('metricas.dias_bloqueado'), cor: 'var(--red)' }]}
                    formatarValor={dias}
                    linhas={pareto.map((p) => ({
                      rotulo: t(`bloqueio.categoria.${p.category}` as Chave),
                      segmentos: [{ chave: 'dias', valor: p.days }],
                      nota: `${numero(p.share_pct, 0)}% · ${p.count}×`,
                    }))}
                    textoVazio={t('metricas.sem_bloqueios')}
                    tabela={{ colunas: [t('bloqueio.categoria'), t('metricas.dias'), t('metricas.vezes')], linhas: pareto.map((p) => [t(`bloqueio.categoria.${p.category}` as Chave), numero(p.days, 1), p.count]) }}
                  />
                )
              }}
            </PainelDe>
            <MolduraPainel painel="devolucao" largo={false}>
              {flags[flagDoPainel('rework')] === false ? (
                <Bloqueado flag={flagDoPainel('rework')} />
              ) : (
                <PainelDevolucao quadroId={quadroId} filtros={filtros} hoje={hoje} criacao={criacao} ligado={ligado('rework')} />
              )}
            </MolduraPainel>
            {/* F4 DevOps (NGK-136, DVO-15): so com a flag (Enterprise); sem ela, bloqueado pelo plano (MT9). */}
            <MolduraPainel painel="seguranca" largo>
              {flags.devops_security_demand === true ? (
                <PainelSeguranca quadroId={quadroId} filtros={filtros} hoje={hoje} criacao={criacao} ligado={quadro.isSuccess} />
              ) : (
                <Bloqueado flag="devops_security_demand" />
              )}
            </MolduraPainel>
          </Assunto>

          {/* F5 DevOps (NGK-137): cada painel com a sua flag (Business); sem ela, bloqueado pelo plano (MT9). */}
          <Assunto assunto="inteligencia">
            <MolduraPainel painel="agentes" largo>
              {painelLigado(flags, 'ai-agents') ? (
                <PainelAgentes quadroId={quadroId} filtros={filtros} hoje={hoje} criacao={criacao} ligado={quadro.isSuccess} />
              ) : (
                <Bloqueado flag={flagDoPainel('ai-agents')} />
              )}
            </MolduraPainel>
            <MolduraPainel painel="fluxo-real" largo>
              {painelLigado(flags, 'real-flow') ? (
                <PainelFluxoReal quadroId={quadroId} filtros={filtros} hoje={hoje} criacao={criacao} ligado={quadro.isSuccess} />
              ) : (
                <Bloqueado flag={flagDoPainel('real-flow')} />
              )}
            </MolduraPainel>
            <MolduraPainel painel="piora" largo>
              {painelLigado(flags, 'flow-signals') ? (
                <PainelPiora quadroId={quadroId} filtros={filtros} hoje={hoje} criacao={criacao} ligado={quadro.isSuccess} />
              ) : (
                <Bloqueado flag={flagDoPainel('flow-signals')} />
              )}
            </MolduraPainel>
          </Assunto>

          <Assunto assunto="pessoas">
            <MolduraPainel painel="pessoas" largo>
              <PainelPessoas />
            </MolduraPainel>
          </Assunto>

          <Assunto assunto="maturidade">
            <MolduraPainel painel="kmm" largo>
              {flags.kmm_dashboard === false ? (
                <Bloqueado flag="kmm_dashboard" />
              ) : kmm.isPending ? (
                <Carregando texto={t('comum.carregando')} />
              ) : kmm.isError ? (
                <ErroDeApi erro={kmm.error} />
              ) : (
                <PainelKmm kmm={kmm.data} />
              )}
            </MolduraPainel>
          </Assunto>
        </div>
      </div>
    </div>
    </ContextoNavegacao.Provider>
  )
}

function Indicador({
  rotulo,
  valor,
  principal,
  fechado,
  para,
}: {
  rotulo: string
  valor: ValorMetrica | undefined
  principal?: boolean
  fechado: boolean
  /** Regra geral de 09/11/2026: o indicador que conta cartoes abre o quadro filtrado. */
  para?: string
}) {
  const { t, numero } = useT()
  const idDica = useId()
  if (fechado) {
    return (
      <div className="ng-indicador fechado" title={t('metricas.plano_avancado')}>
        <div className="ng-indicador-rotulo">{rotulo}</div>
        <div className="ng-indicador-valor" aria-hidden="true">
          🔒
        </div>
        <div className="mini">{t('metricas.plano_avancado')}</div>
      </div>
    )
  }
  const { valor: texto, unidade } = formatarIndicador(valor?.value, valor?.unit ?? '', numero, {
    dias: t('unidade.dias'),
    porSemana: t('unidade.por_semana'),
  })
  const melhora = valor?.trend_pct != null && valor.higher_is_better != null ? (valor.trend_pct > 0) === valor.higher_is_better : null
  const classe = `ng-indicador${principal ? ' principal' : ''}${para ? ' clicavel' : ''}`
  const dica = [valor?.description, para ? t('metricas.abrir_no_quadro') : null].filter(Boolean).join(' · ') || undefined
  const corpo = (
    <>
      <div className="ng-indicador-rotulo">
        {rotulo}
        {principal && <Tag cor="azul">{t('metricas.lei_de_little')}</Tag>}
      </div>
      <div className="ng-indicador-valor">
        {texto}
        {unidade && <span className="ng-indicador-unidade">{unidade}</span>}
      </div>
      {valor?.value == null ? (
        <div className="mini">{t('metricas.sem_entregas')}</div>
      ) : (
        <div className="mini ng-indicador-pe">
          {valor.trend_pct != null && (
            <span className={melhora === null ? '' : melhora ? 'ng-bom' : 'ng-ruim'}>
              {valor.trend_pct > 0 ? '▲' : valor.trend_pct < 0 ? '▼' : '•'} {numero(Math.abs(valor.trend_pct), 0)}%
              {melhora !== null && <span className="visualmente-oculto"> ({t(melhora ? 'a11y.melhorou' : 'a11y.piorou')})</span>}
            </span>
          )}
          <span>n={valor.sample_size}</span>
          {valor.low_confidence && <Tag cor="amarelo">{t('metricas.pouca_confianca')}</Tag>}
        </div>
      )}
    </>
  )
  // A descricao (WCAG 1.3.1, NGK-168): no link, como descricao dele; no bloco, como texto oculto.
  return para ? (
    <Link className={classe} to={para} title={dica} aria-describedby={dica ? idDica : undefined}>
      {corpo}
      {dica && (
        <span id={idDica} hidden>
          {dica}
        </span>
      )}
    </Link>
  ) : (
    <div className={classe} title={dica}>
      {corpo}
      {dica && <span className="visualmente-oculto"> {dica}</span>}
    </div>
  )
}

/** Painel bloqueado pelo plano: diz qual recurso falta, sem tela de compra. */
export function Bloqueado({ flag }: { flag: string }) {
  const { t, eu } = useT()
  const { modo, rota } = useNagare()
  const navegar = useNavigate()
  return (
    <div className="ng-bloqueado">
      <span aria-hidden="true">🔒</span>
      <p>{t('metricas.bloqueado', { recurso: t(`flag.${flag}` as Chave) })}</p>
      {modo === 'sozinho' && eu?.capabilities.manage_plans_flags && (
        <button type="button" className="link" onClick={() => navegar(rota('admin/flags'))}>
          {t('admin.flags')}
        </button>
      )}
    </div>
  )
}

function PainelDe({
  api,
  painel,
  consulta,
  unico = false,
  children,
}: {
  api: Painel
  painel: PainelId
  consulta: { isPending: boolean; isError: boolean; error: unknown; data?: Series; refetch: () => unknown; isFetching: boolean }
  /** O painel e um grafico so (o titulo dele nao se repete sob o nome do painel). */
  unico?: boolean
  children: (dados: Series) => ReactNode
}) {
  const { t, eu } = useT()
  const flag = flagDoPainel(api)
  let corpo: ReactNode
  if (eu?.flags[flag] === false) corpo = <Bloqueado flag={flag} />
  else if (consulta.isPending) corpo = <Carregando texto={t('comum.carregando')} />
  else if (consulta.isError)
    corpo = (
      <>
        <ErroDeApi erro={consulta.error} />
        <button type="button" className="btn sm ghost" onClick={() => consulta.refetch()}>
          {t('comum.tentar_de_novo')}
        </button>
      </>
    )
  else corpo = children(consulta.data!)
  const largo = PAINEIS.find((p) => p.id === painel)?.largo ?? false
  return (
    <MolduraPainel painel={painel} largo={largo} unico={unico && eu?.flags[flag] !== false} ocupado={consulta.isFetching}>
      {corpo}
    </MolduraPainel>
  )
}
