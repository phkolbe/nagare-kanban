/**
 * O painel "✦ IA" do quadro: perguntar ao quadro (NGK-193), o resumo da semana (NGK-194), a
 * causa provavel dos bloqueios (NGK-196), o refinamento do upstream (NGK-197) e os alertas do
 * fluxo explicados (NGK-198). Abre pela barra do quadro ou pelo link do sino (`?ia=semana`).
 *
 * IA9: resposta e aviso saem sozinhos, marcados como feitos pela IA; o limite de WIP sugerido
 * e o tamanho do cartao so mudam com o clique de quem pode.
 */

import { useState } from 'react'
import { useMutation } from '@tanstack/react-query'
import { Aviso, Tag } from '@pampufa/ui'
import { Link } from 'react-router-dom'

import { useNagare } from '../../app/contexto'
import { nagare } from '../../api/nagare'
import { useAvisos } from '../../componentes/Avisos'
import { setasNoGrupo, tabDoGrupo } from '../../componentes/setasNoGrupo'
import { Gaveta } from '../../componentes/Sobreposicao'
import { mensagemDeErro, useT, type Chave } from '../../i18n'
import { useRecarregarQuadro } from '../quadro/consultas'
import { BotaoIa, MarcaIa } from './comum'
import { postIa, useIa, type FuncaoIa, type NotaIa } from './ia'
import { CabecaDaNota, CartoesCitados, NotaDeRefino, useNotas, useNovaNota, type CartaoCitado } from './NotasIa'

export const ABAS_IA_DO_QUADRO = ['perguntar', 'semana', 'bloqueios', 'refinamento', 'alertas'] as const
export type AbaIaDoQuadro = (typeof ABAS_IA_DO_QUADRO)[number]

const FUNCAO_DA_ABA: Record<AbaIaDoQuadro, FuncaoIa> = {
  perguntar: 'ask_board',
  semana: 'weekly_summary',
  bloqueios: 'blocker_causes',
  refinamento: 'refinement',
  alertas: 'anomaly',
}

/** As abas que a pessoa ve: so as de funcao ligada (PS3). */
export function useAbasIaDoQuadro(): AbaIaDoQuadro[] {
  const ia = useIa()
  return ABAS_IA_DO_QUADRO.filter((aba) => ia.liga(FUNCAO_DA_ABA[aba]))
}

export function PainelIaDoQuadro({
  quadroId,
  aba,
  trocarAba,
  fechar,
  podePoliticas,
  podeEditar,
}: {
  quadroId: string
  aba: AbaIaDoQuadro
  trocarAba: (aba: AbaIaDoQuadro) => void
  fechar: () => void
  podePoliticas: boolean
  podeEditar: boolean
}) {
  const { t } = useT()
  const abas = useAbasIaDoQuadro()
  const atual = abas.includes(aba) ? aba : abas[0]
  return (
    <Gaveta titulo={t('ia.quadro.titulo')} fechar={fechar}>
      <div className="ng-ia-painel ng-ia-quadro">
        <h2>
          <span aria-hidden="true">✦ </span>
          {t('ia.quadro.titulo')}
        </h2>
        <div className="abas" role="tablist" aria-label={t('ia.quadro.titulo')} onKeyDown={setasNoGrupo}>
          {abas.map((nome) => (
            <button
              key={nome}
              type="button"
              role="tab"
              id={`ia-aba-${nome}`}
              aria-selected={atual === nome}
              aria-controls="ia-aba-painel"
              tabIndex={tabDoGrupo(atual === nome)}
              onClick={() => trocarAba(nome)}
            >
              {t(`ia.quadro.aba.${nome}`)}
            </button>
          ))}
        </div>
        <div role="tabpanel" id="ia-aba-painel" aria-labelledby={`ia-aba-${atual}`} className="ng-ia-painel">
          {atual === 'perguntar' && <Perguntar quadroId={quadroId} podePoliticas={podePoliticas} />}
          {atual === 'semana' && <Semana quadroId={quadroId} />}
          {atual === 'bloqueios' && <Bloqueios quadroId={quadroId} />}
          {atual === 'refinamento' && <Refinamento quadroId={quadroId} podeEditar={podeEditar} />}
          {atual === 'alertas' && <Alertas quadroId={quadroId} />}
        </div>
      </div>
    </Gaveta>
  )
}

// ----------------------------------------------------------------- NGK-193: perguntar ao quadro

interface SugestaoWip {
  column_id: string
  column: string
  current: number | null
  suggested: number
  reason: string
}

interface RespostaPergunta {
  question: string
  answer: string
  cards: CartaoCitado[]
  charts: string[]
  wip_suggestions: SugestaoWip[]
  ai: { model: string; at: string }
}

function Perguntar({ quadroId, podePoliticas }: { quadroId: string; podePoliticas: boolean }) {
  const { t } = useT()
  const { produto, rota } = useNagare()
  const avisar = useAvisos()
  const recarregar = useRecarregarQuadro()
  const [pergunta, setPergunta] = useState('')
  const [aplicados, setAplicados] = useState<string[]>([])
  const perguntar = useMutation({
    mutationFn: (texto: string) => postIa<RespostaPergunta>(produto, '/ai/ask', { board_id: quadroId, question: texto }),
    onSuccess: () => setAplicados([]),
  })
  const aplicarWip = useMutation({
    mutationFn: (s: SugestaoWip) => nagare(produto, `/columns/${s.column_id}`, { metodo: 'PATCH', corpo: { wip_max: s.suggested } }),
    onSuccess: (_r, s) => {
      setAplicados((atual) => [...atual, s.column_id])
      avisar(t('wip.gravado'), 'ok')
      recarregar(quadroId)
    },
    onError: (erro) => avisar(mensagemDeErro(erro, t), 'erro'),
  })
  const r = perguntar.data
  const exemplos = ['ia.perguntar.ex1', 'ia.perguntar.ex2', 'ia.perguntar.ex3'] as const
  return (
    <>
      <form
        className="ng-ia-form"
        onSubmit={(e) => {
          e.preventDefault()
          if (pergunta.trim().length >= 3) perguntar.mutate(pergunta.trim())
        }}
      >
        <label className="campo">
          <span>{t('ia.perguntar.rotulo')}</span>
          <textarea rows={3} value={pergunta} maxLength={2000} onChange={(e) => setPergunta(e.target.value)} />
        </label>
        <div className="ng-ia-sugestoes">
          {exemplos.map((ex) => (
            <button key={ex} type="button" className="btn sm ghost" onClick={() => setPergunta(t(ex))}>
              {t(ex)}
            </button>
          ))}
        </div>
        <div className="ng-ia-acoes">
          <BotaoIa tipo="submit" ocupado={perguntar.isPending} desabilitado={pergunta.trim().length < 3}>
            {t('ia.perguntar.botao')}
          </BotaoIa>
        </div>
      </form>
      {perguntar.isError && <Aviso tipo="erro">{mensagemDeErro(perguntar.error, t)}</Aviso>}
      {r && (
        <section className="ng-ia-bloco" aria-label={t('ia.perguntar.resposta')} aria-live="polite">
          <MarcaIa modelo={r.ai.model} quando={r.ai.at} />
          <p className="ng-ia-texto">{r.answer}</p>
          {r.cards.length > 0 && (
            <>
              <h4>{t('ia.perguntar.cartoes')}</h4>
              <CartoesCitados cartoes={r.cards} />
            </>
          )}
          {r.charts.length > 0 && (
            <div className="ng-ia-sugestoes">
              <span className="mini">{t('ia.perguntar.graficos')}</span>
              {r.charts.map((p) => (
                <Link key={p} className="btn sm ghost" to={`${rota(`metricas/${quadroId}`)}?painel=${p}`}>
                  {t(`mt.painel.${p}` as Chave)}
                </Link>
              ))}
            </div>
          )}
          {r.wip_suggestions.length > 0 && (
            <>
              <h4>{t('ia.perguntar.wip')}</h4>
              <ul>
                {r.wip_suggestions.map((s) => (
                  <li key={s.column_id}>
                    <strong>{s.column}</strong>: {s.current ?? '∞'} → <strong>{s.suggested}</strong>
                    {s.reason ? ` — ${s.reason}` : ''}{' '}
                    {podePoliticas &&
                      (aplicados.includes(s.column_id) ? (
                        <Tag cor="verde">{t('ia.aplicado_curto')}</Tag>
                      ) : (
                        <button className="btn sm" type="button" disabled={aplicarWip.isPending} onClick={() => aplicarWip.mutate(s)}>
                          {t('ia.perguntar.aplicar_wip')}
                        </button>
                      ))}
                  </li>
                ))}
              </ul>
            </>
          )}
          <div className="ng-ia-acoes">
            <button className="btn ghost" type="button" onClick={() => perguntar.reset()}>
              {t('ia.descartar')}
            </button>
          </div>
        </section>
      )}
    </>
  )
}

// ----------------------------------------------------------------- NGK-194: resumo da semana

interface DadosSemana {
  headline?: string
  delivered?: CartaoCitado[]
  stuck?: CartaoCitado[]
  metrics?: string[]
  decisions?: string[]
}

function NotaDaSemana({ nota }: { nota: NotaIa }) {
  const { t } = useT()
  const d = nota.data as DadosSemana
  return (
    <section className="ng-ia-bloco" aria-label={nota.title}>
      <h4>{nota.title}</h4>
      <CabecaDaNota nota={nota} />
      {d.headline && <p className="ng-ia-texto">{d.headline}</p>}
      {(d.delivered?.length ?? 0) > 0 && (
        <>
          <h4>{t('ia.semana.entregue')}</h4>
          <CartoesCitados cartoes={d.delivered ?? []} />
        </>
      )}
      {(d.stuck?.length ?? 0) > 0 && (
        <>
          <h4>{t('ia.semana.parado')}</h4>
          <CartoesCitados cartoes={d.stuck ?? []} />
        </>
      )}
      {(d.metrics?.length ?? 0) > 0 && (
        <>
          <h4>{t('ia.semana.metricas')}</h4>
          <ul>
            {d.metrics?.map((m) => (
              <li key={m}>{m}</li>
            ))}
          </ul>
        </>
      )}
      {(d.decisions?.length ?? 0) > 0 && (
        <>
          <h4>{t('ia.semana.decisoes')}</h4>
          <ul>
            {d.decisions?.map((m) => (
              <li key={m}>{m}</li>
            ))}
          </ul>
        </>
      )}
    </section>
  )
}

/** A nota mais nova aberta e as anteriores recolhidas (o historico fica no quadro). */
function Historico({ notas, render }: { notas: NotaIa[]; render: (nota: NotaIa) => JSX.Element }) {
  const { t, dataHora } = useT()
  const [primeira, ...antigas] = notas
  if (!primeira) return <p className="mini">{t('ia.nota.nenhuma')}</p>
  return (
    <>
      {render(primeira)}
      {antigas.length > 0 && (
        <details>
          <summary>{t('ia.nota.anteriores', { n: antigas.length })}</summary>
          <div className="ng-ia-painel">
            {antigas.map((n) => (
              <details key={n.id}>
                <summary>
                  {n.title} · {dataHora(n.created_at)}
                </summary>
                {render(n)}
              </details>
            ))}
          </div>
        </details>
      )}
    </>
  )
}

function Semana({ quadroId }: { quadroId: string }) {
  const { t } = useT()
  const notas = useNotas('weekly_summary', { quadroId })
  const gerar = useNovaNota('weekly_summary', { quadroId }, `/ai/boards/${quadroId}/weekly-summary`)
  return (
    <>
      <p className="mini">{t('ia.semana.intro')}</p>
      <div className="ng-ia-acoes">
        <BotaoIa onClick={() => gerar.mutate({})} ocupado={gerar.isPending}>
          {t('ia.semana.gerar')}
        </BotaoIa>
      </div>
      {gerar.isError && <Aviso tipo="erro">{mensagemDeErro(gerar.error, t)}</Aviso>}
      <Historico notas={notas.data?.items ?? []} render={(n) => <NotaDaSemana nota={n} />} />
    </>
  )
}

// ----------------------------------------------------------------- NGK-196: causa dos bloqueios

interface DadosBloqueios {
  groups?: { cause: string; cards: CartaoCitado[]; action: string }[]
  flow?: string
  days?: number
  blockers?: number
}

function NotaDeBloqueios({ nota }: { nota: NotaIa }) {
  const { t } = useT()
  const d = nota.data as DadosBloqueios
  return (
    <section className="ng-ia-bloco" aria-label={nota.title}>
      <h4>{nota.title}</h4>
      <CabecaDaNota nota={nota} />
      {d.flow && (
        <>
          <h4>{t('ia.bloqueios.travou')}</h4>
          <p className="ng-ia-texto">{d.flow}</p>
        </>
      )}
      {(d.groups ?? []).map((g) => (
        <div key={g.cause}>
          <h4>{g.cause}</h4>
          <CartoesCitados cartoes={g.cards} />
          {g.action && (
            <p>
              <span className="mini">{t('ia.bloqueios.acao')}:</span> {g.action}
            </p>
          )}
        </div>
      ))}
      {(d.groups ?? []).length === 0 && <p className="mini">{t('ia.bloqueios.nenhum', { n: d.blockers ?? 0 })}</p>}
    </section>
  )
}

function Bloqueios({ quadroId }: { quadroId: string }) {
  const { t } = useT()
  const [dias, setDias] = useState(30)
  const notas = useNotas('blocker_causes', { quadroId })
  const analisar = useNovaNota('blocker_causes', { quadroId }, `/ai/boards/${quadroId}/blocker-causes`)
  return (
    <>
      <p className="mini">{t('ia.bloqueios.intro')}</p>
      <div className="ng-ia-acoes">
        <label className="campo ng-ia-dias">
          <span>{t('ia.bloqueios.periodo')}</span>
          <select value={dias} onChange={(e) => setDias(Number(e.target.value))}>
            {[14, 30, 60, 90].map((d) => (
              <option key={d} value={d}>
                {t('ia.bloqueios.dias', { n: d })}
              </option>
            ))}
          </select>
        </label>
        <BotaoIa onClick={() => analisar.mutate({ days: dias })} ocupado={analisar.isPending}>
          {t('ia.bloqueios.botao')}
        </BotaoIa>
      </div>
      {analisar.isError && <Aviso tipo="erro">{mensagemDeErro(analisar.error, t)}</Aviso>}
      <Historico notas={notas.data?.items ?? []} render={(n) => <NotaDeBloqueios nota={n} />} />
    </>
  )
}

// ----------------------------------------------------------------- NGK-197: refinamento

function Refinamento({ quadroId, podeEditar }: { quadroId: string; podeEditar: boolean }) {
  const { t } = useT()
  const notas = useNotas('refinement', { quadroId }, 30)
  const preparar = useNovaNota<{ cards: NotaIa[] }>('refinement', { quadroId }, `/ai/boards/${quadroId}/refinement`)
  // uma nota por cartao: a mais nova de cada
  const porCartao = new Map<string, NotaIa>()
  for (const n of notas.data?.items ?? []) if (n.card_id && !porCartao.has(n.card_id)) porCartao.set(n.card_id, n)
  return (
    <>
      <p className="mini">{t('ia.refino.intro')}</p>
      {podeEditar && (
        <div className="ng-ia-acoes">
          <BotaoIa onClick={() => preparar.mutate({})} ocupado={preparar.isPending}>
            {t('ia.refino.quadro')}
          </BotaoIa>
        </div>
      )}
      {preparar.isError && <Aviso tipo="erro">{mensagemDeErro(preparar.error, t)}</Aviso>}
      {preparar.data && preparar.data.cards.length === 0 && <p className="mini">{t('ia.refino.sem_cartoes')}</p>}
      {porCartao.size === 0 ? (
        <p className="mini">{t('ia.nota.nenhuma')}</p>
      ) : (
        [...porCartao.values()].map((n) => {
          const card = (n.data as { card?: CartaoCitado }).card
          return <NotaDeRefino key={n.id} nota={n} comCartao={card} />
        })
      )}
    </>
  )
}

// ----------------------------------------------------------------- NGK-198: alertas do fluxo

function NotaDeAlerta({ nota }: { nota: NotaIa }) {
  const { t } = useT()
  const d = nota.data as { explanation?: string; held_back?: string; look_first?: string; ai?: boolean }
  return (
    <section className="ng-ia-bloco" aria-label={nota.title}>
      <h4>{nota.title}</h4>
      {d.ai ? <CabecaDaNota nota={nota} /> : <span className="mini">{t('ia.alerta.sem_ia')}</span>}
      {d.ai ? (
        <>
          {d.explanation && <p className="ng-ia-texto">{d.explanation}</p>}
          {d.held_back && (
            <>
              <h4>{t('ia.alerta.travou')}</h4>
              <p className="ng-ia-texto">{d.held_back}</p>
            </>
          )}
          {d.look_first && (
            <p>
              <span className="mini">{t('ia.alerta.olhar')}:</span> {d.look_first}
            </p>
          )}
        </>
      ) : (
        <p className="ng-ia-texto">{nota.body}</p>
      )}
    </section>
  )
}

function Alertas({ quadroId }: { quadroId: string }) {
  const { t } = useT()
  const notas = useNotas('anomaly', { quadroId }, 20)
  return (
    <>
      <p className="mini">{t('ia.alerta.intro')}</p>
      <Historico notas={notas.data?.items ?? []} render={(n) => <NotaDeAlerta nota={n} />} />
    </>
  )
}
