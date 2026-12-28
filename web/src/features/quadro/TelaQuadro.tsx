/**
 * Quadro do produto (modulo Tarefas, NG7): `/grupo-sr/<produto>/tarefas/quadro/<quadro>`.
 *
 * Sem quadro na URL abre o que recebe as providencias do produto (NG14). `?cartao=<id>` abre o
 * cartao na gaveta (o link que a caixa de providencias e o sino da Pampufa mostram).
 *
 * Mais espaco para os cartoes (18/10/2026): o titulo em duas linhas fixas (NGK-143, 10/12/2026:
 * titulo e acoes; busca, WIP do fluxo, selos e "Atualizado"), as ferramentas numa barra
 * recolhivel ou num painel flutuante (a escolha e da pessoa), cartoes compactos e a tela cheia.
 */

import { useCallback, useEffect, useRef, useMemo, useState, type ReactNode } from 'react'
import { Navigate, useNavigate, useParams, useSearchParams } from 'react-router-dom'
import { Aviso, Cabecalho, Carregando, ErroDeApi, Vazio } from '@pampufa/ui'

import { useNagare } from '../../app/contexto'
import type { Cartao, ClasseServico, Coluna, SegmentoVisao } from '../../api/tipos'
import { CaixaDeLista } from '../../componentes/CaixaDeLista'
import { Janela } from '../../componentes/Sobreposicao'
import { mensagemDeErro, useT } from '../../i18n'
import { SEM_CASO, vinculoDoCartao, type VinculoDoCaso } from '../cartao/casos'
import { confirmaSempre, useNoProduto } from '../cartao/cancelar'
import { PainelCanceladas } from '../cartao/CancelarTarefa'
import { GavetaCartao } from '../cartao/GavetaCartao'
import { ABAS_IA_DO_QUADRO, PainelIaDoQuadro, useAbasIaDoQuadro, type AbaIaDoQuadro } from '../ia/PainelIaDoQuadro'
import { usePedirProposta } from '../devops/AceitarProposta'
import { ContadorSemCartao } from '../devops/ContadorSemCartao'
import { useCd3DoQuadro, useCustoLigado } from '../upstream/consultas'
import { PainelTriagem } from '../upstream/PainelTriagem'
import { FaixaEmEspera } from '../projetos/EmEspera'
import { itensDoTrocadorDeQuadro } from '../projetos/listas'
import { EditorEstrutura } from '../../app/telasSobDemanda'
import { SeletorDaMarca } from './SeletorDaMarca'
import {
  useAlterarQuadro,
  useCriarQuadroDoProduto,
  useMover,
  useQuadro,
  useQuadros,
  useReordenar,
  useVinculo,
  useVisao,
} from './consultas'
import { EditorWip } from './EditorWip'
import { BotaoDeFiltros, BuscaDeCartoes, SeloDoCaso, SeloFiltrado } from './Filtros'
import { Grade } from './Grade'
import { NovoCartao } from './NovoCartao'
import { SeloAtualizado } from './SeloAtualizado'
import { DevolverCartao } from './DevolverCartao'
import { criteriosDaSaida } from './politicas'
import {
  destinosDoMenu,
  FILTROS_VAZIOS,
  filtrarNaTela,
  gravarFiltros,
  lerFiltros,
  ordenarColunas,
  paradoPelaEspera,
  providenciaDo,
  regrasDo,
  validarDestino,
} from './regras'
import {
  useFormatoFerramentas,
  useLigadoNoNavegador,
  useMarcaDaClasse,
  useTeclasDaVisualizacao,
  useTelaCheia,
} from './visualizacao'
import { setasNoGrupo, tabDoGrupo } from '../../componentes/setasNoGrupo'
import { anunciar, manterFocoNoCartao } from '../../componentes/anunciar'
import { usePopoverPeloTeclado } from '../../componentes/popoverPeloTeclado'

export function TelaQuadro() {
  const { quadroId } = useParams()
  const quadros = useQuadros()
  const vinculo = useVinculo()
  const criar = useCriarQuadroDoProduto()
  const { t, eu } = useT()
  const [busca] = useSearchParams()

  if (quadroId) return <QuadroDoProduto key={quadroId} quadroId={quadroId} />
  if (quadros.isPending || vinculo.isPending) return <Carregando texto={t('comum.carregando')} />
  if (quadros.isError) return <ErroDeApi erro={quadros.error} />
  const ativos = quadros.data.items.filter((q) => !q.archived)
  const padrao = vinculo.data?.link?.board_id ?? ativos.find((q) => !q.read_only)?.id ?? ativos[0]?.id
  if (!padrao) {
    return (
      <>
        <Cabecalho kicker={t('quadro.kicker')} titulo={t('quadro.titulo')} />
        <section className="card">
          {criar.isError && <Aviso tipo="erro">{mensagemDeErro(criar.error, t)}</Aviso>}
          {eu?.capabilities.manage_cards ? (
            <Vazio titulo={t('quadro.sem_quadro')}>
              {t('quadro.sem_quadro_dica')}
              <div className="acoes" style={{ justifyContent: 'center' }}>
                <button className="btn" type="button" disabled={criar.isPending} onClick={() => criar.mutate()}>
                  {criar.isPending ? t('comum.carregando') : t('quadro.criar')}
                </button>
              </div>
            </Vazio>
          ) : (
            <Vazio titulo={t('quadro.sem_quadro')}>{t('quadro.sem_quadro_leitor')}</Vazio>
          )}
        </section>
      </>
    )
  }
  const sufixo = busca.toString()
  return <Navigate to={`${padrao}${sufixo ? `?${sufixo}` : ''}`} replace />
}

function casoDoFiltro(caso: string, cartoes: Cartao[]): VinculoDoCaso | undefined {
  if (!caso) return undefined
  const deUm = cartoes.find((c) => c.case_id === caso)
  return deUm ? vinculoDoCartao(deUm) : { ...SEM_CASO, case_id: caso }
}

function chaveRecolhidas(quadroId: string) {
  return `nagare.recolhidas.${quadroId}`
}

function lerRecolhidas(quadroId: string): Set<string> {
  try {
    return new Set(JSON.parse(window.localStorage.getItem(chaveRecolhidas(quadroId)) ?? '[]') as string[])
  } catch {
    return new Set()
  }
}

function QuadroDoProduto({ quadroId }: { quadroId: string }) {
  const { rota } = useNagare()
  const { t, eu } = useT()
  const navegar = useNavigate()
  const [busca, setBusca] = useSearchParams()
  const filtros = lerFiltros(busca)
  const flags = eu?.flags ?? {}
  const segmentosLigados: SegmentoVisao[] = [
    ...(flags.unified_flow !== false ? (['unified'] as const) : []),
    ...(flags.upstream_board !== false ? (['upstream'] as const) : []),
    ...(flags.downstream_board !== false ? (['downstream'] as const) : []),
  ]
  const segmento = (busca.get('segmento') as SegmentoVisao | null) ?? segmentosLigados[0] ?? 'unified'
  const raias = flags.service_classes !== false && busca.get('raias') === 'classe'

  const quadros = useQuadros()
  const quadro = useQuadro(quadroId)
  const visao = useVisao(quadroId, segmento, filtros)
  const mover = useMover(quadroId)
  const reordenar = useReordenar(quadroId)
  const alterarQuadro = useAlterarQuadro(quadroId)
  // F1 DevOps (NGK-133): o selo "pronto para puxar" move com as mesmas perguntas do arrastar.
  const proposta = usePedirProposta(quadroId, quadro.data, ordenarColunas(quadro.data?.columns ?? visao.data?.columns ?? []))

  const [recolhidas, setRecolhidas] = useState(() => lerRecolhidas(quadroId))
  const [novo, setNovo] = useState<{ coluna: Coluna; classe?: ClasseServico } | null>(null)
  const [menu, setMenu] = useState<Cartao | null>(null)
  const [confirmar, setConfirmar] = useState<{ cartao: Cartao; destino: Coluna; criterios: string[] } | null>(null)
  const [devolver, setDevolver] = useState<{ cartao: Cartao; destino: Coluna } | null>(null)
  const [estrutura, setEstrutura] = useState(false)
  const [avisoMotivo, setAvisoMotivo] = useState<string | null>(null)
  const [formato, trocarFormato] = useFormatoFerramentas()
  const [marcaDaClasse, trocarMarcaDaClasse] = useMarcaDaClasse()
  const [barraAberta, setBarraAberta] = useLigadoNoNavegador('nagare.ferramentas.aberta', false)
  const [compactos, setCompactos] = useLigadoNoNavegador('nagare.cartoes.compactos', false)
  const [painelAberto, setPainelAberto] = useState(false)
  // NGK-150 (UP3): o CD3 no upstream, a ordem por ele (so na tela, neste navegador) e a Triagem.
  const custoLigado = useCustoLigado()
  const [ordenarPorCd3, setOrdenarPorCd3] = useLigadoNoNavegador('nagare.upstream.ordem_cd3', false)
  const cd3 = useCd3DoQuadro(quadroId)
  const triagemAberta = busca.get('triagem') === '1'
  const abrirTriagem = (aberta: boolean) =>
    setBusca(
      (b) => {
        const nova = new URLSearchParams(b)
        if (aberta) nova.set('triagem', '1')
        else nova.delete('triagem')
        return nova
      },
      { replace: true },
    )
  // PPLAT-568: as tarefas canceladas do quadro, so nos produtos da Pampufa.
  const noProduto = useNoProduto()
  const canceladasAbertas = noProduto && busca.get('canceladas') === '1'
  const abrirCanceladas = (abertas: boolean) =>
    setBusca(
      (b) => {
        const nova = new URLSearchParams(b)
        if (abertas) nova.set('canceladas', '1')
        else nova.delete('canceladas')
        return nova
      },
      { replace: true },
    )
  // A IA do quadro (NGK-193 a 198): aberta pelo botao ou pelo link do sino (`?ia=semana`).
  const abasIa = useAbasIaDoQuadro()
  const abaIa = busca.get('ia') as AbaIaDoQuadro | null
  const painelIa = abaIa && (ABAS_IA_DO_QUADRO as readonly string[]).includes(abaIa) && abasIa.length > 0 ? abaIa : null
  const abrirIa = (aba: AbaIaDoQuadro | null) =>
    setBusca(
      (b) => {
        const nova = new URLSearchParams(b)
        if (aba) nova.set('ia', aba)
        else nova.delete('ia')
        return nova
      },
      { replace: true },
    )
  const [telaCheia, setTelaCheia] = useTelaCheia()
  const ferramentasAbertas = formato === 'bar' ? barraAberta : painelAberto
  const alternarFerramentas = useCallback(
    () => (formato === 'bar' ? setBarraAberta(!barraAberta) : setPainelAberto((aberto) => !aberto)),
    [formato, barraAberta, setBarraAberta],
  )
  const alternarTelaCheia = useCallback(() => setTelaCheia(!telaCheia), [telaCheia, setTelaCheia])
  const sairDaTelaCheia = useCallback(() => setTelaCheia(false), [setTelaCheia])
  // Tela cheia (WCAG 2.4.3, NGK-168): o botao que a ligou some; o foco vai para "Sair" e, ao
  // sair, volta ao botao de tela cheia, so quando ele se perdeu (ficou no body ou num item oculto).
  const botaoTelaCheia = useRef<HTMLButtonElement>(null)
  const telaCheiaAntes = useRef(telaCheia)
  useEffect(() => {
    if (telaCheiaAntes.current === telaCheia) return
    telaCheiaAntes.current = telaCheia
    const quadro = window.requestAnimationFrame(() => {
      const ativo = document.activeElement as HTMLElement | null
      const perdido = !ativo || ativo === document.body || !ativo.isConnected || ativo.getClientRects().length === 0
      if (!perdido) return
      if (telaCheia) document.querySelector<HTMLElement>('.ng-sair-tela-cheia')?.focus()
      else botaoTelaCheia.current?.focus()
    })
    return () => window.cancelAnimationFrame(quadro)
  }, [telaCheia])
  useTeclasDaVisualizacao({ alternarTelaCheia, sairDaTelaCheia, alternarFerramentas })

  const alternarRecolhida = useCallback(
    (id: string) =>
      setRecolhidas((atual) => {
        const nova = new Set(atual)
        if (nova.has(id)) nova.delete(id)
        else nova.add(id)
        try {
          window.localStorage.setItem(chaveRecolhidas(quadroId), JSON.stringify([...nova]))
        } catch {
          /* sem armazenamento: vale so nesta pagina */
        }
        return nova
      }),
    [quadroId],
  )

  const cartoes = useMemo(() => filtrarNaTela(visao.data?.cards ?? [], filtros), [visao.data?.cards, filtros])
  // Filtrar ou buscar muda quantos cartoes aparecem: o leitor de tela ouve a contagem (NGK-168).
  const chaveDosFiltros = JSON.stringify(filtros)
  const filtrosAntes = useRef(chaveDosFiltros)
  const totalVisivel = useRef(cartoes.length)
  totalVisivel.current = cartoes.length
  useEffect(() => {
    if (filtrosAntes.current === chaveDosFiltros) return
    filtrosAntes.current = chaveDosFiltros
    const espera = window.setTimeout(() => anunciar(totalVisivel.current === 1 ? t('a11y.cartao_visivel') : t('a11y.cartoes_visiveis', { n: totalVisivel.current })), 600)
    return () => window.clearTimeout(espera)
  }, [chaveDosFiltros, t])
  const cartaoAberto = busca.get('cartao')

  const trocarBusca = (alterar: (b: URLSearchParams) => void) => {
    const nova = new URLSearchParams(busca)
    alterar(nova)
    setBusca(nova, { replace: true })
  }
  const abrirCartao = (cartao: Cartao) => trocarBusca((b) => b.set('cartao', cartao.id))
  const fecharCartao = () => trocarBusca((b) => b.delete('cartao'))

  if (quadro.isPending || (visao.isPending && !visao.data)) return <Carregando texto={t('comum.carregando')} />
  if (quadro.isError) return <ErroDeApi erro={quadro.error} />
  if (visao.isError) return <ErroDeApi erro={visao.error} />
  const q = quadro.data
  const v = visao.data!
  const capacidades = eu?.capabilities ?? {}
  const podeMover = Boolean(capacidades.manage_cards) && !q.read_only && q.kind === 'operational'
  const podePoliticas = Boolean(capacidades.manage_boards) && !q.read_only
  const todasColunas = ordenarColunas(q.columns ?? v.columns)
  const emEspera = v.projects_on_hold ?? []
  const regras = regrasDo(q, emEspera)

  const pedirMovimento = (cartao: Cartao, destinoId: string) => {
    const destino = todasColunas.find((c) => c.id === destinoId)
    // A propria coluna e mudanca de ordem (NGK-129), nao movimento: a grade chama `reordenar`.
    if (!destino || destinoId === cartao.column_id) return
    const veredito = validarDestino(cartao, destinoId, todasColunas, v.wip, regras)
    // Para tras, lacrado, mesma coluna: a regra e clara, nem vai ao servidor. WIP cheio vai:
    // o servidor tem a contagem atual (outra pessoa pode ter liberado a vaga).
    const doWip = veredito.motivo === 'mover.coluna_cheia' || veredito.motivo === 'mover.grupo_cheio'
    if (veredito.estado === 'invalido' && veredito.motivo && !doWip) {
      setAvisoMotivo(t(veredito.motivo))
      return
    }
    setAvisoMotivo(null)
    // NGK-159 (PE3): saindo de uma coluna com criterios, a confirmacao aparece para marca-los.
    const criterios = criteriosDaSaida(q, todasColunas, cartao, destinoId)
    if (veredito.devolucao) setDevolver({ cartao, destino })
    else if (q.confirm_moves || criterios.length > 0 || confirmaSempre(noProduto, destino)) setConfirmar({ cartao, destino, criterios })
    else mover.mutate({ cartao, destino: destinoId })
  }

  const segmentado = segmento !== (segmentosLigados[0] ?? 'unified')
  const limparTudo = () =>
    trocarBusca((b) => {
      const limpa = gravarFiltros(b, FILTROS_VAZIOS)
      for (const chave of [...b.keys()]) b.delete(chave)
      limpa.forEach((valor, chave) => b.set(chave, valor))
      b.delete('segmento')
    })
  const recolherTodas = () => {
    const todas = recolhidas.size === 0
    const nova = new Set(todas ? v.columns.map((c) => c.id) : [])
    try {
      window.localStorage.setItem(chaveRecolhidas(quadroId), JSON.stringify([...nova]))
    } catch {
      /* sem armazenamento */
    }
    setRecolhidas(nova)
  }
  const ferramentas = (
    <Ferramentas
      emPainel={formato === 'panel'}
      ver={
        <>
          {segmentosLigados.length > 1 && (
            <div className="abas" role="group" aria-label={t('quadro.segmento')}>
              {segmentosLigados.map((s) => (
                <button
                  key={s}
                  type="button"
                  aria-pressed={segmento === s}
                  onClick={() => trocarBusca((b) => (s === segmentosLigados[0] ? b.delete('segmento') : b.set('segmento', s)))}
                >
                  {t(`segmento.${s}`)}
                </button>
              ))}
            </div>
          )}
          {flags.service_classes !== false && (
            <label className="ng-alternar">
              <input
                type="checkbox"
                checked={raias}
                onChange={(e) => trocarBusca((b) => (e.target.checked ? b.set('raias', 'classe') : b.delete('raias')))}
              />
              {t('quadro.raias')}
            </label>
          )}
          <label className="ng-alternar">
            <input type="checkbox" checked={compactos} onChange={(e) => setCompactos(e.target.checked)} />
            {t('quadro.cartoes_compactos')}
          </label>
          {custoLigado && (
            <label className="ng-alternar" title={t('triagem.ordenar_dica')}>
              <input type="checkbox" checked={ordenarPorCd3} onChange={(e) => setOrdenarPorCd3(e.target.checked)} />
              {t('triagem.ordenar')}
            </label>
          )}
          {flags.service_classes !== false && (
            <SeletorDaMarca marca={marcaDaClasse} trocar={trocarMarcaDaClasse} />
          )}
        </>
      }
      filtrar={<BotaoDeFiltros filtros={filtros} cartoes={v.cards} />}
      politicas={
        <SleDoQuadro sle={q.sle_days} percentil={q.sle_percentile} podeEditar={podePoliticas} gravar={(dias) => alterarQuadro.mutate({ sle_days: dias })} />
      }
      estrutura={
        <>
          <button type="button" className="btn sm ghost" onClick={recolherTodas}>
            {recolhidas.size === 0 ? t('quadro.recolher_todas') : t('quadro.expandir_todas')}
          </button>
          {Boolean(capacidades.manage_boards) && (
            <button type="button" className="btn sm sec" onClick={() => setEstrutura(true)}>
              {t('quadro.editar_estrutura')}
            </button>
          )}
        </>
      }
      formato={
        <div className="abas ng-abas-mini" role="radiogroup" aria-label={t('quadro.formato_ferramentas')} onKeyDown={setasNoGrupo}>
          {(['bar', 'panel'] as const).map((f) => (
            <button
              key={f}
              type="button"
              role="radio"
              aria-checked={formato === f}
              tabIndex={tabDoGrupo(formato === f)}
              onClick={() => {
                if (f === formato) return
                setPainelAberto(f === 'panel')
                if (f === 'bar') setBarraAberta(true)
                trocarFormato(f)
              }}
            >
              {t(f === 'bar' ? 'quadro.formato_barra' : 'quadro.formato_painel')}
            </button>
          ))}
        </div>
      }
    />
  )

  return (
    <>
      {/* NGK-143 (10/12/2026): duas linhas de lugares fixos, que nunca quebram nem empurram os
          vizinhos. Linha 1: titulo (corta com …) e, a direita, trocador de quadro, Visualizacao e
          tela cheia. Linha 2: busca, WIP do fluxo, a vaga dos selos (mesma largura com ou sem selo)
          e "Atualizado ha …" com largura fixa. A lingua fica so na barra de cima. */}
      <div className="ng-quadro-topo">
        <div className="ng-quadro-topo-linha">
          <h1 className="ng-quadro-titulo">
            <span className="ng-quadro-nome" title={q.name}>
              {q.name}
            </span>
            {q.description && (
              <span className="ng-quadro-info" title={q.description} aria-hidden="true">
                ⓘ
              </span>
            )}
          </h1>
          {q.description && <p className="visualmente-oculto">{q.description}</p>}
          <div className="ng-quadro-topo-acoes">
            {/* Quadro e cadastro (cresce): o trocador filtra ao digitar (regra geral de 09/11/2026). */}
            <CaixaDeLista
              compacto
              rotulo={t('quadro.trocar')}
              itens={itensDoTrocadorDeQuadro(quadros.data?.items ?? [], t('quadro.so_leitura'))}
              valor={quadroId}
              aoMudar={(id) => navegar(rota(`quadro/${id}`))}
            />
            <PainelFlutuante aberto={formato === 'panel' && painelAberto} fechar={() => setPainelAberto(false)} conteudo={ferramentas}>
              <button
                type="button"
                className={`btn sm ${ferramentasAbertas ? '' : 'sec'}`}
                aria-expanded={ferramentasAbertas}
                aria-haspopup={formato === 'panel' ? 'dialog' : undefined}
                aria-label={t('quadro.visualizacao')}
                title={t('quadro.visualizacao_dica')}
                onClick={alternarFerramentas}
              >
                {/* Um item so no botao (inline-flex com vao): o rotulo some em tela estreita. */}
                <span>
                  ⚙ <span className="ng-so-largo">{t('quadro.visualizacao')} </span>
                  {ferramentasAbertas ? '▴' : '▾'}
                </span>
              </button>
            </PainelFlutuante>
            {custoLigado && (
              <button
                type="button"
                className={`btn sm ${triagemAberta ? '' : 'ghost'}`}
                aria-haspopup="dialog"
                aria-expanded={triagemAberta}
                aria-label={t('triagem.titulo')}
                title={t('triagem.dica')}
                onClick={() => abrirTriagem(!triagemAberta)}
              >
                <span>
                  ⇅ <span className="ng-so-largo">{t('triagem.botao')}</span>
                </span>
              </button>
            )}
            {noProduto && (
              <button
                type="button"
                className={`btn sm ${canceladasAbertas ? '' : 'ghost'}`}
                aria-haspopup="dialog"
                aria-expanded={canceladasAbertas}
                aria-label={t('canceladas.titulo')}
                title={t('canceladas.dica')}
                onClick={() => abrirCanceladas(!canceladasAbertas)}
              >
                <span>
                  ⊘ <span className="ng-so-largo">{t('canceladas.botao')}</span>
                </span>
              </button>
            )}
            {abasIa.length > 0 && (
              <button
                type="button"
                className={`btn sm ${painelIa ? '' : 'ghost'}`}
                aria-haspopup="dialog"
                aria-expanded={Boolean(painelIa)}
                aria-label={t('ia.quadro.botao')}
                title={t('ia.quadro.dica')}
                onClick={() => abrirIa(painelIa ? null : (abasIa[0] ?? null))}
              >
                <span>
                  ✦ <span className="ng-so-largo">{t('ia.quadro.botao')}</span>
                </span>
              </button>
            )}
            <button
              ref={botaoTelaCheia}
              type="button"
              className="btn sm ghost"
              aria-label={t('quadro.tela_cheia')}
              title={t('quadro.tela_cheia_dica')}
              onClick={() => setTelaCheia(true)}
            >
              ⛶
            </button>
          </div>
        </div>
        <div className="ng-quadro-topo-linha">
          <BuscaDeCartoes filtros={filtros} />
          {flags.wip_flow !== false && (
            <span className="ng-pilula ng-topo-wip">
              <span className="ng-so-largo">{t('quadro.wip_fluxo')}</span>
              <span className="ng-so-estreito">{t('quadro.wip_curto')}</span> <EditorWip alvo={{ tipo: 'fluxo', quadroId }} celula={v.wip.flow} podeEditar={podePoliticas} />
            </span>
          )}
          <div className="ng-topo-selos">
            <SeloDoCaso filtros={filtros} cartoes={cartoes} />
            {/* F2 DevOps (NGK-134): "N sem cartao", so com algo pendente. */}
            {flags.devops_unlinked_work === true && <ContadorSemCartao quadroId={quadroId} />}
            {!(formato === 'bar' && barraAberta) && (
              <SeloFiltrado filtros={filtros} total={cartoes.length} segmentado={segmentado} limpar={limparTudo} />
            )}
          </div>
          <span className="ng-topo-atualizado">
            <SeloAtualizado quadroId={quadroId} />
          </span>
        </div>
      </div>
      {formato === 'bar' && barraAberta && <div className="ng-barra ng-barra-ferramentas">{ferramentas}</div>}
      {telaCheia && (
        <button type="button" className="btn sm ng-sair-tela-cheia" onClick={sairDaTelaCheia} title={t('quadro.sair_tela_cheia_dica')}>
          <span aria-hidden="true">✕</span> {t('quadro.sair_tela_cheia')}
        </button>
      )}
      {q.read_only && <Aviso tipo="alerta">{t('quadro.aviso_so_leitura')}</Aviso>}
      {!q.read_only && q.product_board && q.flow_locked && podePoliticas && (
        <Aviso tipo="info">{t('quadro.aviso_travado')}</Aviso>
      )}
      {/* OH6 (NGK-245): com o quadro filtrado por um projeto, so a espera dele. */}
      <FaixaEmEspera projetos={filtros.projeto ? emEspera.filter((p) => p.id === filtros.projeto) : emEspera} />
      {avisoMotivo && (
        <Aviso tipo="alerta">
          {avisoMotivo}{' '}
          <button type="button" className="link" onClick={() => setAvisoMotivo(null)}>
            {t('comum.ok')}
          </button>
        </Aviso>
      )}

      {v.columns.length === 0 ? (
        <section className="card">
          <Vazio titulo={t('quadro.sem_colunas')}>{t('quadro.sem_colunas_dica')}</Vazio>
        </section>
      ) : (
        <Grade
          visao={v}
          quadro={q}
          cartoes={cartoes}
          raias={raias}
          podeMover={podeMover}
          podePoliticas={podePoliticas}
          recolhidas={recolhidas}
          alternarRecolhida={alternarRecolhida}
          compactos={compactos}
          marcaDaClasse={flags.service_classes !== false ? marcaDaClasse : null}
          cd3={cd3}
          ordenarPorCd3={ordenarPorCd3}
          acoes={{
            abrirCartao,
            menuMover: setMenu,
            mover: pedirMovimento,
            reordenar: (cartao, lugar) => reordenar.mutate({ cartao, lugar }),
            novoCartao: (coluna, classe) => setNovo({ coluna, classe }),
            aceitarProposta: proposta.pedir,
          }}
        />
      )}

      {novo && (
        <NovoCartao
          quadroId={quadroId}
          coluna={novo.coluna}
          colunas={todasColunas}
          classe={novo.classe}
          // Quadro filtrado por caso ("Tarefas deste caso"): o cartao novo ja nasce dele.
          caso={casoDoFiltro(filtros.caso, cartoes)}
          fechar={() => setNovo(null)}
          criado={(cartao) => {
            setNovo(null)
            abrirCartao(cartao)
          }}
        />
      )}

      {menu && (
        <Janela titulo={t('mover.titulo', { chave: menu.key })} fechar={() => setMenu(null)} largura={420}>
          {paradoPelaEspera(menu, regras) ? (
            <Aviso tipo="alerta">{t('mover.projeto_em_espera')}</Aviso>
          ) : (
            <p className="mini">{t(regras.volta ? 'mover.para_frente_ou_devolver' : 'mover.so_para_frente')}</p>
          )}
          <ul className="ng-lista-destinos">
            {(paradoPelaEspera(menu, regras) ? [] : destinosDoMenu(menu, todasColunas, regras)).map((coluna) => {
              const veredito = validarDestino(menu, coluna.id, todasColunas, v.wip, regras)
              return (
                <li key={coluna.id}>
                  <button
                    type="button"
                    className={`ng-destino ${veredito.estado}`}
                    disabled={veredito.estado === 'invalido'}
                    onClick={() => {
                      const cartao = menu
                      setMenu(null)
                      pedirMovimento(cartao, coluna.id)
                      // O cartao vai para outra celula: o foco o acompanha e o leitor ouve (NGK-168).
                      anunciar(t('a11y.cartao_movido', { chave: cartao.key, coluna: coluna.name }))
                      manterFocoNoCartao(cartao.id)
                    }}
                  >
                    <b>{coluna.name}</b>
                    {veredito.motivo && <span className="mini"> — {t(veredito.motivo)}</span>}
                  </button>
                </li>
              )
            })}
          </ul>
        </Janela>
      )}

      {confirmar && (
        <ConfirmarMovimento
          cartao={confirmar.cartao}
          destino={confirmar.destino}
          origem={todasColunas.find((c) => c.id === confirmar.cartao.column_id)}
          criterios={confirmar.criterios}
          fechar={() => setConfirmar(null)}
          confirmar={(naoPerguntar, marcados) => {
            const { cartao, destino, criterios } = confirmar
            setConfirmar(null)
            if (naoPerguntar) alterarQuadro.mutate({ confirm_moves: false })
            mover.mutate({ cartao, destino: destino.id, criterios: criterios.length > 0 ? (marcados ?? []) : undefined })
            manterFocoNoCartao(cartao.id)
          }}
        />
      )}

      {devolver && (
        <DevolverCartao
          cartao={devolver.cartao}
          destino={devolver.destino}
          fechar={() => setDevolver(null)}
          devolver={(devolucao) => {
            const { cartao, destino } = devolver
            setDevolver(null)
            mover.mutate({ cartao, destino: destino.id, devolucao })
            manterFocoNoCartao(cartao.id)
          }}
        />
      )}

      {proposta.janela}

      {estrutura && <EditorEstrutura quadro={q} fechar={() => setEstrutura(false)} />}

      {triagemAberta && custoLigado && (
        <PainelTriagem
          quadroId={quadroId}
          fechar={() => abrirTriagem(false)}
          abrirCartao={(id) => trocarBusca((b) => b.set('cartao', id))}
        />
      )}

      {canceladasAbertas && (
        <PainelCanceladas
          quadroId={quadroId}
          fechar={() => abrirCanceladas(false)}
          abrirCartao={(id) => trocarBusca((b) => b.set('cartao', id))}
        />
      )}

      {painelIa && (
        <PainelIaDoQuadro
          quadroId={quadroId}
          aba={painelIa}
          trocarAba={abrirIa}
          fechar={() => abrirIa(null)}
          podePoliticas={podePoliticas}
          podeEditar={podeMover}
        />
      )}

      {cartaoAberto && (
        <GavetaCartao
          cartaoId={cartaoAberto}
          quadro={q}
          colunas={todasColunas}
          wip={v.wip}
          podeEditar={podeMover}
          fechar={fecharCartao}
          mover={(cartao, destino) => pedirMovimento(cartao, destino)}
          idadeDias={v.cards.find((c) => c.id === cartaoAberto || c.key === cartaoAberto)?.age_days}
        />
      )}
    </>
  )
}

/**
 * Confirma o movimento quando o quadro pede (`confirm_moves`); tambem na pagina do cartao.
 *
 * NGK-159 (PE3): saindo para a frente de uma coluna com criterios de saida, eles aparecem para
 * marcar, mesmo que o quadro nao pergunte nos outros movimentos. Nao trava: sem marcar tudo, o
 * botao vira "Mover assim mesmo" e o movimento fica registrado como excecao de politica.
 */
export function ConfirmarMovimento({
  cartao,
  destino,
  fechar,
  confirmar,
  origem,
  criterios = [],
}: {
  cartao: Cartao
  destino: Coluna
  fechar: () => void
  confirmar: (naoPerguntar: boolean, marcados?: string[]) => void
  /** A coluna de onde o cartao sai (para o titulo dos criterios). */
  origem?: Coluna
  criterios?: string[]
}) {
  const { t, data } = useT()
  // PPLAT-568: nas tarefas da Pampufa, entregar fecha e nao volta: a pergunta diz isso e nao some.
  const entrega = confirmaSempre(useNoProduto(), destino)
  const [naoPerguntar, setNaoPerguntar] = useState(false)
  const [marcados, setMarcados] = useState<string[]>([])
  const comPolitica = criterios.length > 0
  const faltam = criterios.filter((c) => !marcados.includes(c)).length
  const alternar = (criterio: string, ligado: boolean) =>
    setMarcados((atual) => (ligado ? [...atual, criterio] : atual.filter((c) => c !== criterio)))
  return (
    <Janela
      titulo={entrega ? t('mover.entregar_titulo', { chave: cartao.key }) : t('mover.confirmar_titulo')}
      fechar={fechar}
      largura={440}
      rodape={
        <>
          <button
            className="btn"
            type="button"
            autoFocus={!comPolitica}
            onClick={() => (comPolitica ? confirmar(false, marcados) : confirmar(naoPerguntar))}
          >
            {comPolitica && faltam > 0 ? t('politica.mover_mesmo') : t(entrega ? 'mover.entregar' : 'mover.confirmar')}
          </button>
          <button className="btn ghost" type="button" onClick={fechar}>
            {t('comum.cancelar')}
          </button>
        </>
      }
    >
      <p>{t(entrega ? 'mover.entregar_texto' : 'mover.confirmar_texto', { chave: cartao.key, coluna: destino.name })}</p>
      {entrega && cartao.due_date && <p>{t('mover.entregar_prazo', { prazo: data(cartao.due_date) })}</p>}
      {entrega && providenciaDo(cartao) && <p>{t('mover.entregar_providencia')}</p>}
      {comPolitica ? (
        <fieldset className="ng-politica-marcar">
          <legend>{t('politica.marque', { coluna: origem?.name ?? '' })}</legend>
          {criterios.map((criterio, i) => (
            <label key={criterio} className="ng-alternar">
              <input
                type="checkbox"
                autoFocus={i === 0}
                checked={marcados.includes(criterio)}
                onChange={(e) => alternar(criterio, e.target.checked)}
              />
              {criterio}
            </label>
          ))}
          <p className="mini" aria-live="polite">
            {faltam > 0 ? t('politica.excecao_aviso') : '\u00a0'}
          </p>
        </fieldset>
      ) : entrega ? null : (
        <label className="ng-alternar">
          <input type="checkbox" checked={naoPerguntar} onChange={(e) => setNaoPerguntar(e.target.checked)} />
          {t('mover.nao_perguntar')}
        </label>
      )}
    </Janela>
  )
}

function SleDoQuadro({
  sle,
  percentil,
  podeEditar,
  gravar,
}: {
  sle: number | null
  percentil: number | null
  podeEditar: boolean
  gravar: (dias: number | null) => void
}) {
  const { t } = useT()
  const [editando, setEditando] = useState(false)
  const [dias, setDias] = useState(sle?.toString() ?? '')
  const texto = sle ? t('quadro.sle', { dias: sle, percentil: percentil ?? 85 }) : t('quadro.sem_sle')
  if (!podeEditar) return <span className="ng-pilula">{texto}</span>
  if (!editando) {
    return (
      <button type="button" className="ng-pilula" onClick={() => setEditando(true)} title={t('quadro.sle_dica')}>
        {texto}
      </button>
    )
  }
  return (
    <form
      className="ng-pilula"
      onSubmit={(e) => {
        e.preventDefault()
        gravar(dias === '' ? null : Math.max(1, Number(dias)))
        setEditando(false)
      }}
    >
      <label>
        {t('quadro.sle_rotulo')}{' '}
        <input type="number" min={1} value={dias} autoFocus onChange={(e) => setDias(e.target.value)} style={{ width: 60 }} />
      </label>
      <button className="btn sm" type="submit">
        {t('comum.salvar')}
      </button>
    </form>
  )
}

/**
 * As ferramentas do quadro, as mesmas nos dois formatos (18/10/2026): em linha na barra
 * recolhivel, ou em grupos com titulo no painel flutuante.
 */
function Ferramentas({
  emPainel,
  ver,
  filtrar,
  politicas,
  estrutura,
  formato,
}: {
  emPainel: boolean
  ver: ReactNode
  filtrar: ReactNode
  politicas: ReactNode
  estrutura: ReactNode
  formato: ReactNode
}) {
  const { t } = useT()
  const grupos: [string, ReactNode][] = [
    [t('quadro.ferramentas_ver'), ver],
    [t('quadro.ferramentas_filtrar'), filtrar],
    [t('quadro.ferramentas_politicas'), politicas],
    [t('quadro.ferramentas_estrutura'), estrutura],
    [t('quadro.formato_ferramentas'), formato],
  ]
  return (
    <div className={emPainel ? 'ng-ferramentas painel' : 'ng-ferramentas'}>
      {grupos.map(([titulo, conteudo]) => (
        <div key={titulo} className="ng-ferramentas-grupo" role="group" aria-label={titulo}>
          {emPainel && <div className="ng-ferramentas-titulo">{titulo}</div>}
          <div className="ng-ferramentas-itens">{conteudo}</div>
        </div>
      ))}
    </div>
  )
}

/** O painel flutuante das ferramentas: abre sob o botao e fecha ao clicar fora ou com Esc. */
function PainelFlutuante({
  aberto,
  fechar,
  conteudo,
  children,
}: {
  aberto: boolean
  fechar: () => void
  conteudo: ReactNode
  children: ReactNode
}) {
  const { t } = useT()
  const ref = useRef<HTMLDivElement>(null)
  // Ao abrir, o foco entra no painel; Esc fecha e devolve o foco ao botao (WCAG 2.4.3, NGK-168).
  usePopoverPeloTeclado(aberto, fechar, ref)
  useEffect(() => {
    if (!aberto) return
    const clique = (e: MouseEvent) => ref.current && !ref.current.contains(e.target as Node) && fechar()
    const tecla = (e: KeyboardEvent) => e.key === 'Escape' && fechar()
    document.addEventListener('mousedown', clique)
    document.addEventListener('keydown', tecla)
    return () => {
      document.removeEventListener('mousedown', clique)
      document.removeEventListener('keydown', tecla)
    }
  }, [aberto, fechar])
  return (
    <div className="ng-ferramentas-ancora" ref={ref}>
      {children}
      {aberto && (
        <div className="popover ng-ferramentas-painel" role="dialog" aria-label={t('quadro.visualizacao')}>
          {conteudo}
        </div>
      )}
    </div>
  )
}
