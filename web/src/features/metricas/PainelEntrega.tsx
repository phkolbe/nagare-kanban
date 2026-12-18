/**
 * Entrega e DORA (F3 DevOps, NGK-135; flag `devops_delivery_metrics`): as cinco metricas DORA
 * ao lado das de fluxo, o lead time do cliente da ideia a producao dividido em fases, o fluxo
 * por tipo de cartao, o lote e a janela de publicacao, o deploy contra a liberacao e os deploys
 * em producao, cada um com as suas notas de versao (DVO-12; o Nagare nao as publica).
 */

import { useState } from 'react'
import { useQuery } from '@tanstack/react-query'
import { Aviso, Carregando, ErroDeApi, Tag } from '@pampufa/ui'

import { useNagare } from '../../app/contexto'
import { consulta, nagare } from '../../api/nagare'
import { useAvisos } from '../../componentes/Avisos'
import { copiar } from '../../componentes/copiar'
import { Janela } from '../../componentes/Sobreposicao'
import { useT } from '../../i18n'
import { useMetrica, type FiltrosMetricas } from './consultas'
import {
  chaveDoMotivo,
  COR_DA_FASE,
  corDoNivel,
  fatiasDasFases,
  melhorou,
  valorDora,
  type DeployDoPainel,
  type FalhaPorGrupo,
  type IndicadorDora,
  type PainelEntregaDora,
} from './entrega'

export function PainelEntrega({
  quadroId,
  filtros,
  hoje,
  criacao,
  ligado,
}: {
  quadroId: string
  filtros: FiltrosMetricas
  hoje: string
  criacao: string | null
  ligado: boolean
}) {
  const { t, numero, data } = useT()
  const leitura = useMetrica<PainelEntregaDora>(quadroId, 'delivery', filtros, hoje, criacao, ligado)
  const [notas, setNotas] = useState<DeployDoPainel | null>(null)
  if (!ligado) return null
  const dias = (v: number | null | undefined) => (v == null ? '—' : `${numero(v, v < 10 ? 1 : 0)} ${t('unidade.dias')}`)

  let corpo
  if (leitura.isPending) corpo = <Carregando texto={t('comum.carregando')} />
  else if (leitura.isError) corpo = <ErroDeApi erro={leitura.error} />
  else {
    const d = leitura.data
    const fatias = fatiasDasFases(d.end_to_end.phases)
    const nome = Object.fromEntries(d.end_to_end.phases.map((f) => [f.key, f.label]))
    corpo = (
      <>
        {!d.has_production && <Aviso tipo="info">{t('dora.sem_producao')}</Aviso>}

        <div className="ng-dora">
          {d.dora.kpis.map((k) => (
            <IndicadorDoDora key={k.key} k={k} />
          ))}
        </div>
        <p className="mini">{d.dora.note}</p>
        {d.dora.unlinked_production_deploys > 0 && <p className="mini">{t('dora.sem_cartao', { n: d.dora.unlinked_production_deploys })}</p>}

        {/* F4 (NGK-136, DVO-14): a demanda de falha e a falha de mudanca por classe e tipo. */}
        <DemandaDeFalhaDoPainel d={d} />

        <h3 className="ng-subtitulo" aria-level={4}>{t('dora.ponta_a_ponta')}</h3>
        <p className="mini">{t('dora.ponta_a_ponta_nota')}</p>
        {d.end_to_end.delivered === 0 ? (
          <p className="mini">{t('dora.ponta_vazia')}</p>
        ) : (
          <>
            <p>
              <b>{t('dora.lead_cliente', { p50: dias(d.end_to_end.total.p50), p85: dias(d.end_to_end.total.p85) })}</b>{' '}
              <span className="mini">{t('dora.chegaram', { n: d.end_to_end.delivered, producao: d.end_to_end.in_production })}</span>
            </p>
            <div className="ng-fases" role="img" aria-label={fatias.map((f) => `${nome[f.fase]} ${numero(f.pct, 0)}%`).join(', ')}>
              {fatias.map((f) => (
                <span key={f.fase} style={{ width: `${f.pct}%`, background: COR_DA_FASE[f.fase] }} title={`${nome[f.fase]} · ${numero(f.pct, 0)}%`}>
                  {f.pct >= 12 ? nome[f.fase] : ''}
                </span>
              ))}
            </div>
            <div className="tabela-rolagem">
              <table>
                <thead>
                  <tr>
                    <th>{t('dora.fase')}</th>
                    <th className="num">P50</th>
                    <th className="num">P85</th>
                    <th className="num">{t('dora.media')}</th>
                    <th className="num">{t('dora.por_evento')}</th>
                  </tr>
                </thead>
                <tbody>
                  {d.end_to_end.phases.map((f) => (
                    <tr key={f.key}>
                      <td>
                        <span className="ng-fase-cor" style={{ background: COR_DA_FASE[f.key] }} aria-hidden="true" /> {f.label}
                      </td>
                      <td className="num">{dias(f.p50)}</td>
                      <td className="num">{dias(f.p85)}</td>
                      <td className="num">{dias(f.mean)}</td>
                      <td className="num">
                        {f.from_events}/{f.sample_size}
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
            {d.by_type.length > 0 && (
              <>
                <h3 className="ng-subtitulo" aria-level={4}>{t('dora.por_tipo')}</h3>
                <div className="tabela-rolagem">
                  <table>
                    <thead>
                      <tr>
                        <th>{t('dora.tipo')}</th>
                        <th className="num">{t('dora.cartoes')}</th>
                        <th className="num">%</th>
                        <th className="num">P50</th>
                        <th className="num">P85</th>
                      </tr>
                    </thead>
                    <tbody>
                      {d.by_type.map((x) => (
                        <tr key={x.key}>
                          <td>{x.label}</td>
                          <td className="num">{x.count}</td>
                          <td className="num">{x.share_pct == null ? '—' : `${numero(x.share_pct, 0)}%`}</td>
                          <td className="num">{dias(x.p50)}</td>
                          <td className="num">{dias(x.p85)}</td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
              </>
            )}
          </>
        )}

        <div className="ng-par" style={{ flexWrap: 'wrap', alignItems: 'flex-start', gap: '8px 32px' }}>
          <div>
            <h3 className="ng-subtitulo" aria-level={4}>{t('dora.lote')}</h3>
            {d.batch.deploys === 0 ? (
              <p className="mini">{t('dora.lote_vazio')}</p>
            ) : (
              <>
                <p className="mini">
                  {t('dora.lote_resumo', {
                    deploys: d.batch.deploys,
                    p50: d.batch.size.p50 == null ? '—' : numero(d.batch.size.p50, 1),
                    max: d.batch.max ?? '—',
                  })}
                </p>
                {d.batch.wait_column && (
                  <p className="mini">
                    {t('dora.espera_publicacao', { coluna: d.batch.wait_column.name ?? '?', p50: dias(d.batch.wait.p50), p85: dias(d.batch.wait.p85) })}
                  </p>
                )}
                <p className="mini">{d.batch.reading}</p>
                {d.batch.waits.filter((w) => (w.days ?? 0) > 0).length > 0 && (
                  <ul className="mini">
                    {d.batch.waits
                      .filter((w) => (w.days ?? 0) > 0)
                      .slice(0, 5)
                      .map((w) => (
                        <li key={w.card_id}>
                          <b>{w.key}</b> {w.title} — {dias(w.days)}
                        </li>
                      ))}
                  </ul>
                )}
              </>
            )}
          </div>
          <div>
            <h3 className="ng-subtitulo" aria-level={4}>{t('dora.deploy_nao_e_liberacao')}</h3>
            {d.release.released.length === 0 && d.release.waiting.length === 0 ? (
              <p className="mini">{t('dora.liberacao_vazia')}</p>
            ) : (
              <>
                {d.release.released.length > 0 && (
                  <p className="mini">{t('dora.liberados', { n: d.release.released.length, p50: dias(d.release.p50) })}</p>
                )}
                {d.release.waiting.length > 0 && (
                  <ul className="mini">
                    {d.release.waiting.map((w) => (
                      <li key={w.card_id}>
                        <b>{w.key}</b> {w.title} — {t(w.flag_state === 'rolledback' ? 'dora.flag_desfeita' : 'dora.flag_parcial')}
                      </li>
                    ))}
                  </ul>
                )}
              </>
            )}
          </div>
        </div>

        <h3 className="ng-subtitulo" aria-level={4}>{t('dora.deploys')}</h3>
        {d.deployments.length === 0 ? (
          <p className="mini">{t('dora.deploys_vazio')}</p>
        ) : (
          <div className="tabela-rolagem">
            <table>
              <thead>
                <tr>
                  <th>{t('dora.quando')}</th>
                  <th>{t('dora.versao')}</th>
                  <th>{t('dora.resultado')}</th>
                  <th>{t('dora.cartoes')}</th>
                  <th aria-label={t('estrutura.acoes')} />
                </tr>
              </thead>
              <tbody>
                {d.deployments.slice(0, 30).map((x) => {
                  const motivo = chaveDoMotivo(x.failure_reason)
                  return (
                    <tr key={x.id}>
                      <td>
                        {data(x.deployed_at)}
                        <div className="mini">{x.environment}</div>
                      </td>
                      <td className="mono" style={{ whiteSpace: 'nowrap' }}>
                        {[x.service, x.version].filter(Boolean).join(' ') || '—'}
                      </td>
                      <td>
                        <Tag cor={x.failed ? 'vermelho' : 'verde'}>{t(`dora.resultado.${x.result}`)}</Tag>
                        {motivo && <div className="mini">{t(motivo)}</div>}
                        {x.recovered_at && <div className="mini">{t('dora.recuperado', { quando: data(x.recovered_at) })}</div>}
                      </td>
                      <td className="mini">{x.cards.join(', ') || '—'}</td>
                      <td>
                        <button
                          type="button"
                          className="btn sm ghost"
                          style={{ whiteSpace: 'nowrap' }}
                          aria-label={t('a11y.acao_de', { acao: t('dora.notas'), nome: [x.service, x.version].filter(Boolean).join(' ') || data(x.deployed_at) })}
                          onClick={() => setNotas(x)}
                        >
                          {t('dora.notas')}
                        </button>
                      </td>
                    </tr>
                  )
                })}
              </tbody>
            </table>
          </div>
        )}
      </>
    )
  }
  return (
    // NGK-142: a caixa, o nome e as ferramentas vem da moldura do painel (MolduraPainel).
    <div className={`ng-entrega-dora${leitura.isFetching ? ' ocupado' : ''}`}>
      {corpo}
      {notas && <NotasDeVersao deploy={notas} fechar={() => setNotas(null)} />}
    </div>
  )
}

function IndicadorDoDora({ k }: { k: IndicadorDora }) {
  const { t, numero } = useT()
  const { valor, unidade } = valorDora(k.value, k.unit, numero, { porSemana: t('unidade.por_semana'), dias: t('unidade.dias'), horas: t('dora.horas') })
  const anterior = valorDora(k.previous, k.unit, numero, { porSemana: t('unidade.por_semana'), dias: t('unidade.dias'), horas: t('dora.horas') })
  const bom = melhorou(k)
  return (
    <div className="ng-indicador">
      <div className="ng-indicador-rotulo">{k.label}</div>
      <div className="ng-indicador-valor">
        {valor}
        {unidade && <span className="ng-indicador-unidade">{unidade}</span>}
      </div>
      <div className="mini ng-indicador-pe">
        {k.level_label && <Tag cor={corDoNivel(k.level)}>{k.level_label}</Tag>}
        <span>n={k.sample_size}</span>
        {k.low_confidence && <Tag cor="amarelo">{t('metricas.pouca_confianca')}</Tag>}
      </div>
      {k.previous != null && (
        <div className={`mini ${bom === null ? '' : bom ? 'ng-bom' : 'ng-ruim'}`}>
          {t('dora.antes', { valor: `${anterior.valor}${anterior.unidade ? ` ${anterior.unidade}` : ''}` })}
          {bom !== null && <span className="visualmente-oculto"> ({t(bom ? 'a11y.melhorou' : 'a11y.piorou')})</span>}
        </div>
      )}
    </div>
  )
}

function NotasDeVersao({ deploy, fechar }: { deploy: DeployDoPainel; fechar: () => void }) {
  const { t } = useT()
  const { produto } = useNagare()
  const avisar = useAvisos()
  const notas = useQuery({
    queryKey: ['nagare', produto, 'notas-de-versao', deploy.id],
    queryFn: () => nagare<{ markdown: string }>(produto, `/deployments/${encodeURIComponent(deploy.id)}/release-notes${consulta({ format: 'json' })}`),
    staleTime: 60_000,
  })
  return (
    <Janela
      titulo={t('dora.notas_titulo', { versao: [deploy.service, deploy.version].filter(Boolean).join(' ') || deploy.environment || '' })}
      fechar={fechar}
      largura={640}
      rodape={
        <>
          <button
            type="button"
            className="btn"
            disabled={!notas.isSuccess}
            onClick={() => notas.data && void copiar(notas.data.markdown).then((ok) => avisar(t(ok ? 'devops.copiado' : 'devops.nao_copiado'), ok ? 'ok' : 'info'))}
          >
            {t('dora.copiar_markdown')}
          </button>
          <button type="button" className="btn sec" onClick={fechar}>
            {t('comum.fechar')}
          </button>
        </>
      }
    >
      <p className="mini">{t('dora.notas_nota')}</p>
      {notas.isPending ? (
        <Carregando texto={t('comum.carregando')} />
      ) : notas.isError ? (
        <ErroDeApi erro={notas.error} />
      ) : (
        <pre className="ng-notas-de-versao">{notas.data.markdown}</pre>
      )}
    </Janela>
  )
}

function horasOuDias(valor: number | null | undefined, numero: (v: number, casas?: number) => string, t: ReturnType<typeof useT>['t']): string {
  if (valor == null) return '—'
  if (valor >= 48) return `${numero(valor / 24, 1)} ${t('unidade.dias')}`
  return `${numero(valor, valor < 10 ? 1 : 0)} ${t('dora.horas')}`
}

function DemandaDeFalhaDoPainel({ d }: { d: PainelEntregaDora }) {
  const { t, numero, data } = useT()
  const falhas = d.dora.kpis.find((k) => k.key === 'change_failure_rate')
  const demanda = d.failure_demand
  const grupos: [string, string, FalhaPorGrupo[] | undefined][] = [
    [t('f4.falha_por_classe'), t('f4.coluna_classe'), falhas?.by_class],
    [t('f4.falha_por_tipo'), t('f4.coluna_tipo'), falhas?.by_type],
  ]
  if (!demanda && !grupos.some(([, , linhas]) => (linhas ?? []).some((l) => l.failed > 0))) return null
  return (
    <>
      <h3 className="ng-subtitulo" aria-level={4}>{t('f4.demanda_falha')}</h3>
      {!demanda || demanda.incidents === 0 ? (
        <p className="mini">{t('f4.demanda_vazia')}</p>
      ) : (
        <>
          <p className="mini">
            {t('f4.demanda_resumo', {
              n: demanda.incidents,
              cartao: demanda.with_card,
              deploy: demanda.tied_to_deploy,
              causa: demanda.confirmed_cause,
            })}{' '}
            {demanda.recovered > 0 &&
              t('f4.demanda_recuperacao', {
                p50: horasOuDias(demanda.recovery_hours, numero, t),
                p85: horasOuDias(demanda.recovery_p85_hours, numero, t),
                n: demanda.recovered,
              })}{' '}
            {demanda.open > 0 && t('f4.demanda_abertos', { n: demanda.open })}
          </p>
          <ul className="mini">
            {demanda.items.slice(0, 8).map((i) => (
              <li key={i.id}>
                {data(i.detected_at)} · <b>{i.card ?? '—'}</b> {i.title}
                {i.environment && <span> · {i.environment}</span>}
                {i.recovered_at && <span> · {t('dora.recuperado', { quando: data(i.recovered_at) })}</span>}
              </li>
            ))}
          </ul>
        </>
      )}
      <div className="ng-par" style={{ flexWrap: 'wrap', alignItems: 'flex-start', gap: '8px 32px' }}>
        {grupos.map(([titulo, coluna, linhas]) =>
          (linhas ?? []).length === 0 ? null : (
            <div key={titulo} className="tabela-rolagem">
              <h4 className="ng-subtitulo-menor">{titulo}</h4>
              <table>
                <thead>
                  <tr>
                    <th>{coluna}</th>
                    <th className="num">{t('f4.coluna_mudancas')}</th>
                    <th className="num">{t('f4.coluna_falharam')}</th>
                    <th className="num">{t('f4.coluna_taxa')}</th>
                    <th className="num">{t('f4.coluna_recuperacao')}</th>
                  </tr>
                </thead>
                <tbody>
                  {(linhas ?? []).map((l) => (
                    <tr key={l.key}>
                      <td>{l.label}</td>
                      <td className="num">{l.changes}</td>
                      <td className="num">{l.failed}</td>
                      <td className="num">{l.rate == null ? '—' : `${numero(l.rate, 0)}%`}</td>
                      <td className="num">{horasOuDias(l.recovery_hours, numero, t)}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          ),
        )}
      </div>
    </>
  )
}
