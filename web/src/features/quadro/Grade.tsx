/**
 * A grade do quadro: faixa de segmento, grupos, cabecalho das colunas e os cartoes, com raias
 * por classe de servico (flag `service_classes`). Arrastar mostra onde o cartao pode cair. Uma
 * linha fina marca o ponto de compromisso (entre o montante e a jusante) e a navegacao por
 * minimapa, setas e arrasto do fundo fica em `Navegacao.tsx` (18/10/2026).
 *
 * Ordem na coluna (NGK-129, 29/11/2026): soltar na propria coluna poe o cartao antes ou depois
 * do cartao sob o ponteiro (uma linha mostra onde), e Alt+setas (Alt+Shift: topo e fim) fazem o mesmo pelo
 * teclado. Sempre pelos vizinhos visiveis: com filtro ou raias, os escondidos nao trocam de lugar.
 */

import { useEffect, useMemo, useRef, useState } from 'react'
import {
  DndContext,
  DragOverlay,
  PointerSensor,
  pointerWithin,
  useDroppable,
  useSensor,
  useSensors,
  type CollisionDetection,
  type DragEndEvent,
  type DragMoveEvent,
  type DragOverEvent,
  type DragStartEvent,
  type Modifier,
} from '@dnd-kit/core'
import { hojeISO } from '@pampufa/ui'

import {
  CLASSES,
  type Cartao,
  type ClasseServico,
  type Coluna,
  type LugarNaColuna,
  type MarcaDaClasse,
  type Proposta,
  type Quadro,
  type VisaoQuadro,
} from '../../api/tipos'
import { useT } from '../../i18n'
import { anunciar } from '../../componentes/anunciar'
import { marcarArrasto } from './atualizacao'
import { CartaoMini } from './CartaoMini'
import { EditorWip, SeloWip } from './EditorWip'
import { MiniMapa, SetasDaGrade, useGradeNaTela, usePanoramica } from './Navegacao'
import { PoliticaNoCabecalho } from './politicas'
import {
  alvoPelaAltura,
  compararNaColuna,
  faixasDeGrupo,
  lugarAoSoltar,
  lugarPeloTeclado,
  ordenarColunas,
  regrasDo,
  temMarcaDaClasse,
  validarDestino,
  type Destino,
  type Direcao,
} from './regras'
import type { OpcaoDaTriagem } from '../upstream/consultas'

/**
 * O cartao e um link de verdade (24/11/2026). Ao soltar um arrasto o navegador ainda dispara o
 * clique no link; o dnd-kit so para a propagacao (a gaveta nao abre), mas o link navegaria.
 * Este ouvinte na janela, que roda antes do dnd-kit, cancela a navegacao desse clique.
 */
function engolirCliqueDoArrasto(): void {
  const engolir = (e: MouseEvent) => e.preventDefault()
  window.addEventListener('click', engolir, { capture: true, once: true })
  window.setTimeout(() => window.removeEventListener('click', engolir, { capture: true }), 0)
}

/** Sob o ponteiro, o cartao vence a celula: e ele que diz onde o arrastado cai na coluna. */
const colisao: CollisionDetection = (args) => {
  const sob = pointerWithin(args)
  const cartoes = sob.filter((c) => String(c.id).startsWith('cartao:'))
  return cartoes.length > 0 ? cartoes : sob
}

/**
 * A sombra do arrasto fica abaixo e a direita do ponteiro (NGK-129), nao sobre ele: assim a
 * linha que mostra onde o cartao cai na coluna nao fica escondida.
 */
const aoLadoDoPonteiro: Modifier = ({ activatorEvent, draggingNodeRect, transform }) => {
  const inicio = activatorEvent as PointerEvent | MouseEvent | null
  if (!inicio || !draggingNodeRect || typeof inicio.clientX !== 'number') return transform
  return {
    ...transform,
    x: transform.x + inicio.clientX - draggingNodeRect.left + 14,
    y: transform.y + inicio.clientY - draggingNodeRect.top + 14,
  }
}

/** A altura do ponteiro agora (o ponto de partida mais o quanto andou). */
function alturaDoPonteiro(e: DragMoveEvent | DragEndEvent): number | null {
  const inicio = e.activatorEvent as PointerEvent | MouseEvent | null
  return inicio && typeof inicio.clientY === 'number' ? inicio.clientY + e.delta.y : null
}

/** O meio de cada cartao na tela, na ordem dada, sem o arrastado. */
function meiosNaTela(lista: readonly Cartao[], arrastadoId: string): { id: string; meio: number }[] {
  return lista
    .filter((c) => c.id !== arrastadoId)
    .flatMap((c) => {
      const el = document.querySelector<HTMLElement>(`.ng-cartao[data-cartao="${c.id}"]`)
      if (!el) return []
      const r = el.getBoundingClientRect()
      return [{ id: c.id, meio: r.top + r.height / 2 }]
    })
}

export interface AcoesDaGrade {
  abrirCartao: (cartao: Cartao) => void
  menuMover: (cartao: Cartao) => void
  mover: (cartao: Cartao, destino: string) => void
  /** Muda o cartao de lugar na propria coluna (NGK-129). */
  reordenar: (cartao: Cartao, lugar: LugarNaColuna) => void
  novoCartao: (coluna: Coluna, classe?: ClasseServico) => void
  /** F1 DevOps (NGK-133): o clique no selo da proposta (com as perguntas do arrastar). */
  aceitarProposta?: (cartao: Cartao, proposta: Proposta) => void
}

export function Grade({
  visao,
  quadro,
  cartoes,
  raias,
  podeMover,
  podePoliticas,
  recolhidas,
  alternarRecolhida,
  compactos = false,
  marcaDaClasse = null,
  acoes,
  cd3 = null,
  ordenarPorCd3 = false,
}: {
  visao: VisaoQuadro
  /** O quadro inteiro (todas as colunas): a ordem do fluxo nao depende do segmento visto. */
  quadro: Quadro
  cartoes: Cartao[]
  raias: boolean
  podeMover: boolean
  podePoliticas: boolean
  recolhidas: Set<string>
  alternarRecolhida: (id: string) => void
  /** Cartoes compactos (18/10/2026): titulo numa linha e o resto numa linha so. */
  compactos?: boolean
  /** Selo ou icone da classe nos cartoes quando nao ha raias (NGK-129); `null` desliga. */
  marcaDaClasse?: MarcaDaClasse | null
  acoes: AcoesDaGrade
  /** NGK-150 (UP3): o CD3 dos cartoes do upstream, pelo id; `null` com a flag desligada. */
  cd3?: Map<string, OpcaoDaTriagem> | null
  /** NGK-150 (UP3): o upstream na ordem do CD3, so na tela (a ordem gravada nao muda). */
  ordenarPorCd3?: boolean
}) {
  const { t } = useT()
  // NGK-150: o selo do CD3 sai nos cartoes com custo; o "CD3 ?" (falta custo ou tamanho) so com a ordem por CD3.
  const triagemNaTela = (id: string) => {
    const opcao = cd3?.get(id)
    return opcao && (opcao.cd3 !== null || ordenarPorCd3) ? opcao : null
  }
  const colunas = useMemo(() => ordenarColunas(visao.columns), [visao.columns])
  const todasColunas = useMemo(() => ordenarColunas(quadro.columns ?? visao.columns), [quadro.columns, visao.columns])
  const [arrastado, setArrastado] = useState<Cartao | null>(null)
  const [sobre, setSobre] = useState<string | null>(null)
  const [insercao, setInsercao] = useState<{ cartaoId: string; lado: 'antes' | 'depois' } | null>(null)
  const focarDepois = useRef<string | null>(null)
  const acabouDeArrastar = useRef(false)
  const rolagem = useRef<HTMLDivElement>(null)
  const panoramica = usePanoramica(rolagem)
  const sensores = useSensors(useSensor(PointerSensor, { activationConstraint: { distance: 6 } }))
  const hoje = hojeISO()

  const destino: Record<string, Destino> = useMemo(() => {
    if (!arrastado) return {}
    return Object.fromEntries(
      colunas.map((c) => [c.id, validarDestino(arrastado, c.id, todasColunas, visao.wip, regrasDo(quadro, visao.projects_on_hold))]),
    )
  }, [arrastado, colunas, todasColunas, visao.wip, visao.projects_on_hold, quadro])

  const porColuna = useMemo(() => {
    const mapa = new Map<string, Cartao[]>()
    for (const c of cartoes) mapa.set(c.column_id, [...(mapa.get(c.column_id) ?? []), c])
    for (const lista of mapa.values()) lista.sort(compararNaColuna)
    if (ordenarPorCd3 && cd3) {
      // Maior CD3 primeiro; sem CD3 no fim, na ordem de sempre. So o upstream esta no mapa.
      const valor = (c: Cartao) => cd3.get(c.id)?.cd3 ?? null
      for (const lista of mapa.values()) {
        if (!lista.some((c) => cd3.has(c.id))) continue
        lista.sort((a, b) => {
          const va = valor(a)
          const vb = valor(b)
          if (va === null && vb === null) return compararNaColuna(a, b)
          if (va === null) return 1
          if (vb === null) return -1
          return vb - va || compararNaColuna(a, b)
        })
      }
    }
    return mapa
  }, [cartoes, cd3, ordenarPorCd3])

  // Depois de reordenar pelo teclado, o foco volta ao cartao no lugar novo.
  useEffect(() => {
    const id = focarDepois.current
    if (!id) return
    focarDepois.current = null
    document.querySelector<HTMLElement>(`.ng-cartao[data-cartao="${id}"]`)?.focus()
    // e o leitor de tela ouve a posicao nova (NGK-168)
    const cartao = cartoes.find((c) => c.id === id)
    if (cartao) {
      const lista = visiveisJunto(cartao)
      anunciar(t('a11y.posicao', { chave: cartao.key, n: lista.findIndex((c) => c.id === id) + 1, total: lista.length }))
    }
  }, [cartoes])

  /** Os cartoes que a pessoa ve na celula do cartao: a coluna dele, e a raia dele se houver raias. */
  const visiveisJunto = (cartao: Pick<Cartao, 'column_id' | 'service_class'>) =>
    (porColuna.get(cartao.column_id) ?? []).filter((c) => !raias || c.service_class === cartao.service_class)

  /**
   * Onde o arrastado cai se for solto agora na propria coluna: antes ou depois do cartao sob o
   * ponteiro; no vao entre dois ou no vazio da celula, pela altura (antes do de baixo, ou depois
   * do ultimo). `null` fora dela; `lugar` nulo quando nada muda.
   */
  const lugarDoArrasto = (e: DragMoveEvent | DragEndEvent, cartao: Cartao) => {
    const dados = e.over?.data.current as { colunaId?: string; cartaoId?: string; classe?: ClasseServico | null } | undefined
    if (!dados || dados.colunaId !== cartao.column_id) return null
    if (raias && dados.classe != null && dados.classe !== cartao.service_class) return null
    const visiveis = visiveisJunto(cartao)
    const y = alturaDoPonteiro(e)
    let alvo = dados.cartaoId ?? null
    let antes = true
    if (alvo && e.over?.rect && y !== null) antes = y < e.over.rect.top + e.over.rect.height / 2
    else if (!alvo && y !== null) ({ alvoId: alvo, antes } = alvoPelaAltura(meiosNaTela(visiveis, cartao.id), y))
    const lugar = lugarAoSoltar(visiveis, cartao.id, alvo, antes)
    return { lugar, alvo, antes }
  }

  const classesDasRaias: (ClasseServico | null)[] = raias ? CLASSES : [null]
  const gruposPorId = new Map(visao.groups.map((g) => [g.id, g]))
  const segmentos = [...new Set(colunas.map((c) => c.segment))]
  const unificado = visao.segment === 'unified' && segmentos.length > 1

  const largura = (c: Coluna) => (recolhidas.has(c.id) ? '44px' : 'minmax(248px, 1fr)')
  const modelo = colunas.map(largura).join(' ')
  // A linha do compromisso: na primeira coluna a jusante que vem logo depois do montante.
  const compromisso = colunas.findIndex((c, i) => i > 0 && c.segment === 'downstream' && colunas[i - 1]!.segment === 'upstream')
  const ultimaLinha = raias ? 3 + classesDasRaias.length * 2 : 4
  const contagem = useMemo(() => new Map([...porColuna].map(([id, lista]) => [id, lista.length])), [porColuna])
  useGradeNaTela(rolagem, `${unificado}-${raias}-${visao.groups.length}`)

  // Atualizacao automatica (23/11/2026): a recarga que chega durante o arrasto espera soltar.
  useEffect(() => () => marcarArrasto(false), [])
  const inicio = (e: DragStartEvent) => {
    marcarArrasto(true)
    setArrastado((e.active.data.current?.cartao as Cartao) ?? null)
  }
  const passar = (e: DragOverEvent) => setSobre((e.over?.data.current?.colunaId as string) ?? null)
  const andar = (e: DragMoveEvent) => {
    const cartao = e.active.data.current?.cartao as Cartao | undefined
    const r = cartao ? lugarDoArrasto(e, cartao) : null
    // A linha fica no topo ou na base do vizinho de referencia.
    const nova: typeof insercao = r?.lugar && r.alvo ? { cartaoId: r.alvo, lado: r.antes ? 'antes' : 'depois' } : null
    setInsercao((atual) => (atual?.cartaoId === nova?.cartaoId && atual?.lado === nova?.lado ? atual : nova))
  }
  const soltar = (e: DragEndEvent) => {
    const cartao = e.active.data.current?.cartao as Cartao | undefined
    const colunaId = e.over?.data.current?.colunaId as string | undefined
    const reordem = cartao ? lugarDoArrasto(e, cartao) : null
    setArrastado(null)
    setSobre(null)
    setInsercao(null)
    acabouDeArrastar.current = true
    window.setTimeout(() => (acabouDeArrastar.current = false), 0)
    engolirCliqueDoArrasto()
    if (cartao && colunaId && colunaId !== cartao.column_id) acoes.mover(cartao, colunaId)
    else if (cartao && reordem?.lugar) acoes.reordenar(cartao, reordem.lugar)
    marcarArrasto(false)
  }
  const reordenarPeloTeclado = (cartao: Cartao, direcao: Direcao) => {
    const lugar = lugarPeloTeclado(visiveisJunto(cartao), cartao.id, direcao)
    if (!lugar) return
    focarDepois.current = cartao.id
    acoes.reordenar(cartao, lugar)
  }
  const abrir = (cartao: Cartao) => {
    if (!acabouDeArrastar.current) acoes.abrirCartao(cartao)
  }

  // O que o leitor de tela ouve no arrasto e a instrucao de cada cartao, na lingua da tela (NGK-168).
  // Sem isso o dnd-kit falava em ingles, com o id interno, e mandava usar a barra de espaco, que
  // aqui nao arrasta: o teclado move pelo `m` e reordena pelo Alt+setas.
  const acessibilidade = useMemo(() => {
    const chave = (a: { data: { current?: Record<string, unknown> } }) => (a.data.current?.cartao as Cartao | undefined)?.key ?? ''
    const coluna = (o: { data: { current?: Record<string, unknown> } } | null) =>
      todasColunas.find((c) => c.id === (o?.data.current?.colunaId as string | undefined))?.name ?? null
    return {
      screenReaderInstructions: { draggable: t('a11y.cartao_instrucoes') },
      announcements: {
        onDragStart: ({ active }: { active: { data: { current?: Record<string, unknown> } } }) => t('a11y.arrasto_pegou', { chave: chave(active) }),
        onDragOver: ({ active, over }: { active: { data: { current?: Record<string, unknown> } }; over: { data: { current?: Record<string, unknown> } } | null }) => {
          const nome = coluna(over)
          return nome ? t('a11y.arrasto_sobre', { chave: chave(active), coluna: nome }) : undefined
        },
        onDragEnd: ({ active, over }: { active: { data: { current?: Record<string, unknown> } }; over: { data: { current?: Record<string, unknown> } } | null }) => {
          const nome = coluna(over)
          return nome ? t('a11y.arrasto_soltou', { chave: chave(active), coluna: nome }) : t('a11y.arrasto_cancelou', { chave: chave(active) })
        },
        onDragCancel: ({ active }: { active: { data: { current?: Record<string, unknown> } } }) => t('a11y.arrasto_cancelou', { chave: chave(active) }),
      },
    }
  }, [t, todasColunas])

  return (
    <DndContext
      accessibility={acessibilidade}
      sensors={sensores}
      collisionDetection={colisao}
      onDragStart={inicio}
      onDragOver={passar}
      onDragMove={andar}
      onDragEnd={soltar}
      onDragCancel={() => {
        setArrastado(null)
        setSobre(null)
        setInsercao(null)
        engolirCliqueDoArrasto()
        marcarArrasto(false)
      }}
    >
      <MiniMapa alvo={rolagem} colunas={colunas} contagem={contagem} recolhidas={recolhidas} />
      <div className="ng-grade-moldura">
      <div className="ng-grade-rolagem" ref={rolagem} {...panoramica}>
        <div className="ng-grade" style={{ gridTemplateColumns: modelo }}>
          {compromisso > 0 && (
            <div className="ng-compromisso" style={{ gridColumn: compromisso + 1, gridRow: `1 / ${ultimaLinha + 1}` }} aria-hidden="true" />
          )}
          {unificado &&
            segmentos.map((segmento) => {
              const doSegmento = colunas.filter((c) => c.segment === segmento)
              const primeira = colunas.indexOf(doSegmento[0]!) + 1
              return (
                <div
                  key={segmento}
                  className={`ng-faixa ${segmento}`}
                  style={{ gridColumn: `${primeira} / span ${doSegmento.length}`, gridRow: 1 }}
                >
                  {segmento === 'downstream' && compromisso > 0 && (
                    <span className="ng-faixa-compromisso" title={t('quadro.ponto_compromisso')}>
                      ◆ {t('quadro.compromisso')}
                    </span>
                  )}
                  {t(`segmento.${segmento}`)}
                </div>
              )
            })}
          {faixasDeGrupo(colunas).map((faixa) => {
            const grupo = faixa.grupoId ? gruposPorId.get(faixa.grupoId) : undefined
            const celula = faixa.grupoId ? visao.wip.groups[faixa.grupoId] : undefined
            return (
              <div
                key={`${faixa.inicio}-${faixa.grupoId ?? 'livre'}`}
                className={`ng-grupo${grupo ? '' : ' vazio'}${celula?.state === 'over' ? ' acima-do-wip' : ''}`}
                title={celula?.state === 'over' ? t('quadro.coluna_acima_do_wip') : undefined}
                style={{
                  gridColumn: `${faixa.inicio + 1} / span ${faixa.tamanho}`,
                  gridRow: 2,
                  borderColor: grupo?.color ?? undefined,
                }}
              >
                {grupo && (
                  <>
                    <span>{grupo.name}</span>
                    {celula && (
                      <EditorWip
                        alvo={{ tipo: 'grupo', id: grupo.id, quadroId: quadro.id }}
                        celula={celula}
                        podeEditar={podePoliticas}
                      />
                    )}
                  </>
                )}
              </div>
            )
          })}
          {colunas.map((coluna, indice) => (
            <CabecalhoColuna
              key={coluna.id}
              coluna={coluna}
              indice={indice}
              quadroId={quadro.id}
              recolhida={recolhidas.has(coluna.id)}
              alternar={() => alternarRecolhida(coluna.id)}
              wip={visao.wip.columns[coluna.id]}
              podePoliticas={podePoliticas}
              destino={destino[coluna.id]}
              criterios={quadro.policies_active ? (coluna.exit_criteria ?? []) : []}
            />
          ))}
          {classesDasRaias.map((classe, linha) => {
            const daRaia = (c: Cartao) => classe === null || c.service_class === classe
            const total = cartoes.filter(daRaia).length
            return [
              raias ? (
                <div
                  key={`raia-${classe}`}
                  className={`ng-raia classe-${classe}`}
                  style={{ gridRow: 4 + linha * 2, gridColumn: '1 / -1' }}
                >
                  {t(`classe.${classe ?? 'standard'}`)} <span className="mini">({total})</span>
                </div>
              ) : null,
              ...colunas.map((coluna, indice) => (
                <Celula
                  key={`${coluna.id}-${classe ?? 'todas'}`}
                  coluna={coluna}
                  classe={classe}
                  linha={raias ? 5 + linha * 2 : 4}
                  indice={indice}
                  recolhida={recolhidas.has(coluna.id)}
                  destino={sobre === coluna.id ? destino[coluna.id] : arrastado ? destino[coluna.id] : undefined}
                  podeCriar={podeMover && coluna.kind !== 'done'}
                  novo={() => acoes.novoCartao(coluna, classe ?? undefined)}
                >
                  {(porColuna.get(coluna.id) ?? []).filter(daRaia).map((cartao) => (
                    <CartaoMini
                      key={cartao.id}
                      cartao={cartao}
                      sleDias={quadro.sle_days}
                      hoje={hoje}
                      podeArrastar={podeMover}
                      compacto={compactos}
                      marcaDaClasse={marcaDaClasse && temMarcaDaClasse(cartao.service_class, raias) ? marcaDaClasse : null}
                      insercao={insercao?.cartaoId === cartao.id ? insercao.lado : null}
                      abrir={() => abrir(cartao)}
                      menuMover={() => acoes.menuMover(cartao)}
                      reordenar={podeMover ? (direcao) => reordenarPeloTeclado(cartao, direcao) : undefined}
                      aceitarProposta={podeMover && acoes.aceitarProposta ? (proposta) => acoes.aceitarProposta?.(cartao, proposta) : undefined}
                      triagem={triagemNaTela(cartao.id)}
                    />
                  ))}
                </Celula>
              )),
            ]
          })}
        </div>
      </div>
      <SetasDaGrade alvo={rolagem} chave={`${colunas.length}-${recolhidas.size}`} />
      </div>
      <DragOverlay dropAnimation={null} modifiers={[aoLadoDoPonteiro]}>
        {arrastado ? (
          <div className="ng-sombra">
            <span className="ng-chave">{arrastado.key}</span> {arrastado.title}
          </div>
        ) : null}
      </DragOverlay>
    </DndContext>
  )
}

function CabecalhoColuna({
  coluna,
  indice,
  quadroId,
  recolhida,
  alternar,
  wip,
  podePoliticas,
  destino,
  criterios,
}: {
  coluna: Coluna
  indice: number
  quadroId: string
  recolhida: boolean
  alternar: () => void
  wip: VisaoQuadro['wip']['columns'][string] | undefined
  podePoliticas: boolean
  destino: Destino | undefined
  /** NGK-159 (PE4): os criterios de saida da coluna, quando o quadro usa politicas. */
  criterios: string[]
}) {
  const { t } = useT()
  return (
    <div
      data-coluna={indice}
      className={`ng-cabecalho${recolhida ? ' recolhida' : ''}${destino ? ` alvo-${destino.estado}` : ''}${wip?.state === 'over' ? ' acima-do-wip' : ''}`}
      style={{ gridColumn: indice + 1, gridRow: 3, borderTopColor: coluna.color ?? undefined }}
      title={[coluna.description, wip?.state === 'over' ? t('quadro.coluna_acima_do_wip') : null].filter(Boolean).join(' — ') || undefined}
    >
      <button
        type="button"
        className="ng-recolher"
        aria-expanded={!recolhida}
        aria-label={recolhida ? t('quadro.expandir_coluna', { nome: coluna.name }) : t('quadro.recolher_coluna', { nome: coluna.name })}
        onClick={alternar}
      >
        {recolhida ? '›' : '‹'}
      </button>
      {!recolhida && (
        <>
          <div className="ng-cabecalho-nome">
            {coluna.is_commitment_point && (
              <span className="ng-ponto" title={t('quadro.ponto_compromisso')}>
                <span aria-hidden="true">◆</span>
                <span className="visualmente-oculto">{t('quadro.ponto_compromisso')}</span>
              </span>
            )}
            {coluna.is_delivery_point && (
              <span className="ng-ponto entrega" title={t('quadro.ponto_entrega')}>
                <span aria-hidden="true">✓</span>
                <span className="visualmente-oculto">{t('quadro.ponto_entrega')}</span>
              </span>
            )}
            <b>{coluna.name}</b>
            {coluna.description && <span className="visualmente-oculto">: {coluna.description}</span>}
            {criterios.length > 0 && <PoliticaNoCabecalho coluna={coluna} criterios={criterios} />}
          </div>
          <div className="ng-cabecalho-info">
            <span className="ng-tipo" title={t(`tipo_coluna.${coluna.kind}.dica`)}>
              {t(`tipo_coluna.${coluna.kind}`)}
              <span className="visualmente-oculto"> ({t(`tipo_coluna.${coluna.kind}.dica`)})</span>
            </span>
            {wip?.state === 'over' && <span className="visualmente-oculto">{t('quadro.coluna_acima_do_wip')}</span>}
            {wip && <EditorWip alvo={{ tipo: 'coluna', id: coluna.id, quadroId }} celula={wip} podeEditar={podePoliticas} />}
          </div>
        </>
      )}
      {recolhida && wip && <SeloWip celula={wip} compacto />}
    </div>
  )
}

function Celula({
  coluna,
  classe,
  linha,
  indice,
  recolhida,
  destino,
  podeCriar,
  novo,
  children,
}: {
  coluna: Coluna
  classe: ClasseServico | null
  linha: number
  indice: number
  recolhida: boolean
  destino: Destino | undefined
  podeCriar: boolean
  novo: () => void
  children: React.ReactNode
}) {
  const { t } = useT()
  const { setNodeRef } = useDroppable({ id: `${coluna.id}:${classe ?? 'todas'}`, data: { colunaId: coluna.id, classe } })
  return (
    <div
      ref={setNodeRef}
      data-coluna={indice}
      data-linha={linha}
      className={`ng-celula${recolhida ? ' recolhida' : ''}${destino ? ` alvo-${destino.estado}` : ''}`}
      style={{ gridColumn: indice + 1, gridRow: linha }}
      // A celula diz ao leitor de tela em que coluna (e raia) estao os cartoes (WCAG 1.3.1, NGK-168).
      role="group"
      aria-label={classe ? `${coluna.name} · ${t(`classe.${classe}`)}` : coluna.name}
      title={destino?.motivo ? t(destino.motivo) : undefined}
    >
      {!recolhida && children}
      {!recolhida && podeCriar && (
        <button type="button" className="ng-novo" aria-label={t('a11y.novo_cartao_em', { coluna: coluna.name })} onClick={novo}>
          + {t('quadro.novo_cartao')}
        </button>
      )}
    </div>
  )
}
