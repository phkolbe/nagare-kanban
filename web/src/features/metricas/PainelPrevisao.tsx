/**
 * Previsao Monte Carlo nas metricas (decisao de 18/10/2026): as duas perguntas do simulador,
 * "quando termino N itens?" e "quantos cabem ate a data?", pela vazao semanal do proprio quadro
 * (`GET /boards/{id}/metrics/forecast`). So leitura: nao grava execucao, vale para quem le as
 * metricas e respeita a flag `monte_carlo`. Os mesmos padroes do simulador (40 itens, daqui a 60
 * dias), para as duas telas darem a mesma resposta.
 *
 * Reports, onda 2 (25/11/2026, decisao R15): no Nagare sozinho, quem emite relatorios
 * (`issue_reports`) tem o botao **Registrar previsao**, que guarda a previsao mostrada para o
 * REP-09 (previsto x realizado) conferir depois contra as entregas.
 */

import { useState } from 'react'
import { Link } from 'react-router-dom'
import { useMutation, useQuery } from '@tanstack/react-query'
import { Aviso, Carregando, ErroDeApi, hojeISO } from '@pampufa/ui'

import { useNagare } from '../../app/contexto'
import { consulta, nagare } from '../../api/nagare'
import { mensagemDeErro, useT } from '../../i18n'
import { parametrosDoRep09 } from '../relatorios/emitidos'
import { buscaDosParametros } from '../relatorios/formato'
import { MonteCarlo } from '../simulador/ResultadoDoRun'
import { emDias, type ResultadoMonteCarlo } from '../simulador/tipos'
import { semSemanaFechada } from './consultas'
import { Bloqueado } from './TelaMetricas'
import { setasNoGrupo, tabDoGrupo } from '../../componentes/setasNoGrupo'

type Pergunta = 'when' | 'how_many'

interface Pedido {
  pergunta: Pergunta
  backlog: number
  dataAlvo: string
  /** F3 DevOps (NGK-135, DVO-13): o "quando" ate estar em producao. */
  producao: boolean
}

/** O que o servidor devolve a mais com `to_production` (DVO-13). */
export interface PrevisaoAteProducao {
  levels: { confidence: number; days: number | null; date: string }[]
  publication: { p50: number | null; p85: number | null; mean: number | null; sample_size: number; low_confidence: boolean }
  has_production: boolean
  pending: number
  pending_oldest_days: number | null
}

export function PainelPrevisao({ quadroId, projetoId }: { quadroId: string; projetoId?: string }) {
  const { t, eu } = useT()
  const { produto, modo, rota } = useNagare()
  const hoje = hojeISO()
  const daqui60 = new Date(`${hoje}T00:00:00Z`)
  daqui60.setUTCDate(daqui60.getUTCDate() + 60)
  const [rascunho, setRascunho] = useState<Pedido>({ pergunta: 'when', backlog: 40, dataAlvo: daqui60.toISOString().slice(0, 10), producao: false })
  const [pedido, setPedido] = useState<Pedido>(rascunho)
  const ligado = eu?.flags.monte_carlo !== false
  const temProducao = eu?.flags.devops_delivery_metrics === true
  const previsao = useQuery({
    queryKey: ['nagare', produto, 'previsao', quadroId, pedido],
    queryFn: () =>
      nagare<ResultadoMonteCarlo & { production?: PrevisaoAteProducao }>(
        produto,
        `/boards/${quadroId}/metrics/forecast${consulta(
          pedido.pergunta === 'when'
            ? { question: 'when', backlog_size: pedido.backlog, to_production: temProducao && pedido.producao ? 'true' : undefined }
            : { question: 'how_many', days: emDias(pedido.dataAlvo, hoje) },
        )}`,
      ),
    enabled: ligado,
    staleTime: 60_000,
  })
  // Registrar previsao (REP-09): so no Nagare sozinho, com os Reports no plano e para quem emite.
  const podeRegistrar = modo === 'sozinho' && eu?.flags.reports !== false && Boolean(eu?.capabilities.issue_reports)
  const registrar = useMutation({
    mutationFn: () =>
      nagare(produto, '/forecasts/records', {
        metodo: 'POST',
        corpo: {
          board_id: quadroId,
          project_id: projetoId || null,
          question: pedido.pergunta,
          ...(pedido.pergunta === 'when' ? { backlog_size: pedido.backlog } : { days: emDias(pedido.dataAlvo, hoje) }),
        },
      }),
  })

  return (
    // NGK-142: a caixa, o nome e as ferramentas vem da moldura do painel (MolduraPainel).
    <div className={`ng-previsao${previsao.isFetching ? ' ocupado' : ''}`}>
      <div className="ng-figura-topo">
        <h3>{t('previsao.titulo')}</h3>
      </div>
      <p className="mini ng-figura-nota">{t('previsao.nota')}</p>
      {!ligado ? (
        <Bloqueado flag="monte_carlo" />
      ) : (
        <>
          <form
            className="ng-linha-campos ng-previsao-pedido"
            onSubmit={(e) => {
              e.preventDefault()
              setPedido(rascunho)
              registrar.reset()
            }}
          >
            <div className="abas" role="radiogroup" aria-label={t('previsao.pergunta')} onKeyDown={setasNoGrupo}>
              {(['when', 'how_many'] as const).map((p) => (
                <button
                  key={p}
                  type="button"
                  role="radio"
                  aria-checked={rascunho.pergunta === p}
                  tabIndex={tabDoGrupo(rascunho.pergunta === p)}
                  onClick={() => setRascunho({ ...rascunho, pergunta: p })}
                >
                  {t(p === 'when' ? 'simulador.quando' : 'simulador.quantos')}
                </button>
              ))}
            </div>
            {rascunho.pergunta === 'when' ? (
              <label className="campo ng-campo-curto">
                <span>{t('simulador.backlog')}</span>
                <input
                  type="number"
                  min={1}
                  value={rascunho.backlog}
                  onChange={(e) => setRascunho({ ...rascunho, backlog: Math.max(1, Number(e.target.value) || 1) })}
                />
              </label>
            ) : (
              <label className="campo ng-campo-curto">
                <span>{t('simulador.data_alvo')}</span>
                <input type="date" min={hoje} value={rascunho.dataAlvo} onChange={(e) => setRascunho({ ...rascunho, dataAlvo: e.target.value })} />
              </label>
            )}
            {temProducao && rascunho.pergunta === 'when' && (
              <label className="ng-alinhar-baixo ng-caixa-de-marcar">
                <input type="checkbox" checked={rascunho.producao} onChange={(e) => setRascunho({ ...rascunho, producao: e.target.checked })} />{' '}
                {t('previsao.ate_producao')}
              </label>
            )}
            <button type="submit" className="btn sm ng-alinhar-baixo">
              {t('previsao.prever')}
            </button>
          </form>
          {previsao.isPending ? (
            <Carregando texto={t('comum.carregando')} />
          ) : semSemanaFechada(previsao.error) ? (
            <Aviso tipo="info">{mensagemDeErro(previsao.error, t)}</Aviso>
          ) : previsao.isError ? (
            <ErroDeApi erro={previsao.error} />
          ) : (
            <>
              <MonteCarlo r={previsao.data} />
              {previsao.data.production && <AteProducao p={previsao.data.production} />}
              {podeRegistrar && (
                <div className="ng-previsao-registrar">
                  <button
                    type="button"
                    className="btn sm"
                    title={t('previsao.dica_registrar')}
                    disabled={registrar.isPending || registrar.isSuccess}
                    onClick={() => registrar.mutate()}
                  >
                    {registrar.isPending ? t('previsao.registrando') : t('previsao.registrar')}
                  </button>
                  {registrar.isSuccess && (
                    <span className="mini" role="status">
                      {t('previsao.registrada')}{' '}
                      <Link to={`${rota('relatorios/forecast_review')}${buscaDosParametros(parametrosDoRep09(quadroId, hoje))}`}>{t('previsao.ver_rep09')}</Link>
                    </span>
                  )}
                  {registrar.isError && (
                    <span className="ng-ruim mini" role="alert">
                      {mensagemDeErro(registrar.error, t)}
                    </span>
                  )}
                </div>
              )}
            </>
          )}
        </>
      )}
    </div>
  )
}

/** DVO-13: quando os itens estao em producao, somando o tempo real de publicacao do quadro. */
function AteProducao({ p }: { p: PrevisaoAteProducao }) {
  const { t, numero, data } = useT()
  const dias = (v: number | null) => (v == null ? '—' : `${numero(v, v < 10 ? 1 : 0)} ${t('unidade.dias')}`)
  return (
    <div className="ng-previsao-producao">
      <h4>{t('previsao.producao_titulo')}</h4>
      {!p.has_production && <p className="mini">{t('previsao.sem_producao')}</p>}
      <ul className="ng-previsao-niveis">
        {p.levels.map((n) => (
          <li key={n.confidence}>
            <b>{n.confidence}%</b> {data(n.date)} <span className="mini">({dias(n.days)})</span>
          </li>
        ))}
      </ul>
      <p className="mini">
        {t('previsao.publicacao', { p50: dias(p.publication.p50), p85: dias(p.publication.p85), n: p.publication.sample_size })}
        {p.pending > 0 && <> {t('previsao.publicacao_pendente', { n: p.pending, dias: dias(p.pending_oldest_days) })}</>}
      </p>
    </div>
  )
}
