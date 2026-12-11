/**
 * SLA de seguranca (F4 DevOps, NGK-136, DVO-15; flag `devops_security_demand`): o prazo de
 * correcao de cada severidade lido como o SLE, nos projetos do quadro — dos achados fechados no
 * periodo, quantos no prazo e o P50/P85 dos dias; dos abertos, quantos vencidos; e os abertos
 * mais perto do prazo. No assunto Riscos (MT3).
 */

import { Carregando, ErroDeApi, Tag } from '@pampufa/ui'

import type { SlaDeSeguranca } from '../../api/tipos'
import { useT } from '../../i18n'
import { chaveDaSeveridade, corDaSeveridade, larguraDoSla, tomDoSla } from '../devops/demanda'
import { useMetrica, type FiltrosMetricas } from './consultas'

export function PainelSeguranca({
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
  const leitura = useMetrica<SlaDeSeguranca>(quadroId, 'security', filtros, hoje, criacao, ligado)
  if (!ligado) return null
  if (leitura.isPending) return <Carregando texto={t('comum.carregando')} />
  if (leitura.isError) return <ErroDeApi erro={leitura.error} />
  const d = leitura.data
  const linhas = d.by_severity.filter((l) => l.found + l.closed + l.open > 0)
  if (linhas.length === 0) return <p className="mini">{t('f4.sla_painel_vazio')}</p>
  const dias = (v: number | null) => (v == null ? '—' : t('f4.dias', { n: numero(v, v < 10 ? 1 : 0) }))
  return (
    <div className={leitura.isFetching ? 'ocupado' : undefined}>
      <p>
        {t('f4.sla_resumo', {
          fechados: d.closed,
          pct: d.in_sla_rate == null ? '—' : `${numero(d.in_sla_rate, 0)}%`,
          abertos: d.open,
          vencidos: d.overdue,
        })}{' '}
        {d.small_sample && <Tag cor="amarelo">{t('metricas.pouca_confianca')}</Tag>}
      </p>
      <div className="tabela-rolagem">
        <table>
          <thead>
            <tr>
              <th>{t('f4.coluna_severidade')}</th>
              <th className="num">{t('f4.coluna_prazo')}</th>
              <th className="num">{t('f4.coluna_achados')}</th>
              <th className="num">{t('f4.coluna_fechados')}</th>
              <th className="num">{t('f4.coluna_no_prazo')}</th>
              <th className="num">P50</th>
              <th className="num">P85</th>
              <th className="num">{t('f4.coluna_abertos')}</th>
              <th className="num">{t('f4.coluna_vencidos')}</th>
            </tr>
          </thead>
          <tbody>
            {linhas.map((l) => (
              <tr key={l.severity}>
                <td>
                  <Tag cor={corDaSeveridade(l.severity)}>{t(chaveDaSeveridade(l.severity))}</Tag>
                </td>
                <td className="num">{l.sla_days.length ? l.sla_days.map((n) => t('f4.dias', { n })).join(', ') : '—'}</td>
                <td className="num">{l.found}</td>
                <td className="num">{l.closed}</td>
                <td className="num">{l.in_sla_rate == null ? '—' : `${numero(l.in_sla_rate, 0)}%`}</td>
                <td className="num">{dias(l.p50_days)}</td>
                <td className="num">{dias(l.p85_days)}</td>
                <td className="num">{l.open}</td>
                <td className={`num${l.overdue ? ' ng-ruim' : ''}`}>{l.overdue}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      {d.open_items.length > 0 && (
        <>
          <h4 className="ng-subtitulo-menor">{t('f4.mais_perto')}</h4>
          <ul className="ng-mudancas">
            {d.open_items.slice(0, 8).map((a) => (
              <li key={a.id} className="ng-mudanca">
                <Tag cor={corDaSeveridade(a.severity)}>{t(chaveDaSeveridade(a.severity))}</Tag>
                <span className="ng-vinculo-nome">
                  {a.card && <b className="mono">{a.card.key} </b>}
                  {a.identifier || a.rule} {a.package && <span className="mono mini">{a.package}</span>}
                  <span className="mini"> · {a.repository ?? '—'}</span>
                </span>
                <span style={{ minWidth: 120 }}>
                  <div className={`ng-sla-barra ${tomDoSla(a.sla)}`} aria-hidden="true">
                    <span style={{ width: `${larguraDoSla(a.sla.percent)}%` }} />
                  </div>
                  <span className="mini">
                    {a.sla.percent == null ? '—' : `${numero(a.sla.percent, 0)}%`} · {a.sla.due_at ? data(a.sla.due_at) : '—'}
                  </span>
                </span>
              </li>
            ))}
          </ul>
        </>
      )}
    </div>
  )
}
