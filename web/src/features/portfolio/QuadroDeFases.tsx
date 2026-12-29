/**
 * O quadro em que o proprio projeto anda (NGK-149). Com o mouse arrasta-se o projeto para outra
 * fase; no toque e no teclado, o botao Mover abre a mesma janela. No celular as fases empilham.
 */

import { useMemo, useRef, useState } from 'react'
import { DndContext, DragOverlay, MouseSensor, useDraggable, useDroppable, useSensor, useSensors, type DragEndEvent, type DragStartEvent } from '@dnd-kit/core'
import { Tag } from '@pampufa/ui'

import { useT } from '../../i18n'
import { useDia, useTempo } from './partes'
import { diasDesde, projetosDaFase, type FaseDoPortfolio, type Portfolio, type ProjetoNoPortfolio } from './regras'

interface Acoes {
  abrir: (p: ProjetoNoPortfolio) => void
  mover: (p: ProjetoNoPortfolio, faseId?: string) => void
}

export function QuadroDeFases({ portfolio, abrir, mover }: { portfolio: Portfolio } & Acoes) {
  const { t } = useT()
  const sensores = useSensors(useSensor(MouseSensor, { activationConstraint: { distance: 6 } }))
  const [arrastado, setArrastado] = useState<ProjetoNoPortfolio | null>(null)
  const acabouDeArrastar = useRef(false)
  const projeto = (id: unknown) => portfolio.projects.find((p) => p.id === id)
  const fase = (id: unknown) => portfolio.phases.find((f) => f.id === id)

  const fim = () => {
    setArrastado(null)
    acabouDeArrastar.current = true
    window.setTimeout(() => (acabouDeArrastar.current = false), 0)
  }
  const soltar = (e: DragEndEvent) => {
    const p = projeto(e.active.id)
    fim()
    // Em espera, o projeto guarda a fase: soltar em fase aberta nao faz nada (a janela diz o porque).
    if (p && e.over && e.over.id !== p.phase_id) mover(p, String(e.over.id))
  }
  const acessibilidade = useMemo(
    () => ({
      screenReaderInstructions: { draggable: t('portfolio.instrucoes') },
      announcements: {
        onDragStart: ({ active }: { active: { id: unknown } }) => t('portfolio.pegou', { projeto: projeto(active.id)?.name ?? '' }),
        onDragOver: ({ active, over }: { active: { id: unknown }; over: { id: unknown } | null }) =>
          over ? t('portfolio.sobre', { projeto: projeto(active.id)?.name ?? '', fase: fase(over.id)?.label ?? '' }) : undefined,
        onDragEnd: ({ active, over }: { active: { id: unknown }; over: { id: unknown } | null }) =>
          over
            ? t('portfolio.soltou', { projeto: projeto(active.id)?.name ?? '', fase: fase(over.id)?.label ?? '' })
            : t('portfolio.cancelou', { projeto: projeto(active.id)?.name ?? '' }),
        onDragCancel: ({ active }: { active: { id: unknown } }) => t('portfolio.cancelou', { projeto: projeto(active.id)?.name ?? '' }),
      },
    }),
    [t, portfolio],
  )

  return (
    <DndContext
      sensors={sensores}
      accessibility={acessibilidade}
      onDragStart={(e: DragStartEvent) => setArrastado(projeto(e.active.id) ?? null)}
      onDragEnd={soltar}
      onDragCancel={fim}
    >
      <div className="ng-pf-quadro" role="region" aria-label={t('portfolio.quadro')} tabIndex={0}>
        {portfolio.phases.map((f) => (
          <Fase
            key={f.id}
            fase={f}
            projetos={projetosDaFase(portfolio.projects, f.id)}
            podeMover={portfolio.can_edit}
            abrir={(p) => !acabouDeArrastar.current && abrir(p)}
            mover={mover}
          />
        ))}
      </div>
      <DragOverlay dropAnimation={null}>
        {arrastado && (
          <div className="ng-sombra">
            <span className="ng-chave">{arrastado.key}</span> {arrastado.name}
          </div>
        )}
      </DragOverlay>
    </DndContext>
  )
}

function Fase({ fase, projetos, podeMover, abrir, mover }: { fase: FaseDoPortfolio; projetos: ProjetoNoPortfolio[]; podeMover: boolean } & Acoes) {
  const { t } = useT()
  const { setNodeRef, isOver } = useDroppable({ id: fase.id })
  const contagem =
    fase.limit_max !== null
      ? t('portfolio.n_de', { n: fase.count, limite: fase.limit_max })
      : fase.count === 1
        ? t('portfolio.um_projeto')
        : t('portfolio.n_projetos', { n: fase.count })
  return (
    <section ref={setNodeRef} className={`ng-pf-fase${isOver ? ' alvo' : ''}${fase.over ? ' acima' : ''}`} aria-label={fase.label}>
      <header>
        <h2>{fase.label}</h2>
        <p className="mini">
          {contagem}
          {fase.on_hold_count > 0 && <> {t('portfolio.n_em_espera', { n: fase.on_hold_count })}</>}
        </p>
        {(fase.over || fase.is_commitment || fase.is_delivery) && (
          <p className="ng-pf-etiquetas">
            {fase.over && <Tag cor="vermelho">{t('portfolio.acima')}</Tag>}
            {fase.is_commitment && <Tag titulo={t('portfolio.compromisso_dica')}>{t('portfolio.compromisso')}</Tag>}
            {fase.is_delivery && <Tag titulo={t('portfolio.entrega_dica')}>{t('portfolio.entrega')}</Tag>}
          </p>
        )}
      </header>
      {projetos.length === 0 ? (
        <p className="mini ng-pf-vazia">{t('portfolio.vazia')}</p>
      ) : (
        <ul>
          {projetos.map((p) => (
            <Projeto key={p.id} projeto={p} podeMover={podeMover} abrir={abrir} mover={mover} />
          ))}
        </ul>
      )}
    </section>
  )
}

function Projeto({ projeto: p, podeMover, abrir, mover }: { projeto: ProjetoNoPortfolio; podeMover: boolean } & Acoes) {
  const { t } = useT()
  const tempo = useTempo()
  const dia = useDia()
  // So os ouvintes do mouse: os atributos de botao do dnd-kit prometeriam um arrasto pelo teclado.
  const { listeners, setNodeRef, isDragging } = useDraggable({ id: p.id, disabled: !podeMover })
  const emEspera = p.status === 'on_hold'
  return (
    <li
      ref={setNodeRef}
      {...listeners}
      className={`ng-pf-projeto${isDragging ? ' arrastando' : ''}${emEspera ? ' em-espera' : ''}${podeMover ? ' movel' : ''}`}
      style={{ borderLeftColor: p.color ?? undefined }}
    >
      <button type="button" className="ng-pf-nome" onClick={() => abrir(p)}>
        <span className="ng-chave">{p.key}</span> {p.name}
      </button>
      <span className="mini" title={p.phase_since ? dia(p.phase_since) : undefined}>
        {!p.phase_since
          ? t('portfolio.sem_data')
          : diasDesde(p.phase_since) === 0
            ? t('portfolio.na_fase_hoje')
            : t('portfolio.na_fase_ha', { tempo: tempo(p.phase_since) })}
      </span>
      <span className="mini">
        {t('portfolio.em_andamento_n', { n: p.in_flight_count })} · {t('portfolio.entregues_n', { n: p.delivered_count })}
      </span>
      <span className="ng-pf-pe">
        {emEspera && <Tag cor="amarelo">{t('projeto.situacao.on_hold')}</Tag>}
        {(p.status === 'done' || p.status === 'cancelled') && <Tag>{t(`projeto.situacao.${p.status}`)}</Tag>}
        {podeMover && (
          <button type="button" className="link" aria-label={t('portfolio.mover_nome', { projeto: p.name })} onClick={() => mover(p)}>
            {t('portfolio.mover')}
          </button>
        )}
      </span>
    </li>
  )
}
