/**
 * Descarte e aborto (NGK-150, UP7, UP8): a taxa de descarte do upstream (descartados ÷
 * (descartados + comprometidos)) e a de aborto depois do compromisso (abortados ÷ (abortados +
 * entregues)) no periodo, os motivos agrupados e os cartoes que sairam. Descartar no upstream e
 * decisao boa e barata; abortar depois do compromisso e a cara.
 */

import { Carregando, ErroDeApi } from '@pampufa/ui'

import { useT } from '../../i18n'
import type { TaxasDeDescarte } from '../upstream/consultas'
import { useMetrica, type FiltrosMetricas } from './consultas'

export function PainelDescarte({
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
  const leitura = useMetrica<TaxasDeDescarte>(quadroId, 'discard', filtros, hoje, criacao, ligado)
  if (!ligado) return null
  if (leitura.isPending) return <Carregando texto={t('comum.carregando')} />
  if (leitura.isError) return <ErroDeApi erro={leitura.error} />
  const d = leitura.data
  const pct = (v: number | null) => (v == null ? '—' : `${numero(v, v < 10 ? 1 : 0)}%`)
  return (
    <>
      <div className="ng-par" style={{ flexWrap: 'wrap', alignItems: 'flex-start', gap: '8px 48px' }}>
        <div>
          <h3 className="ng-subtitulo" aria-level={4}>{t('metricas.descarte_taxa')}</h3>
          <p className="ng-indicador-valor">{pct(d.discard_rate_pct)}</p>
          <p className="mini">{t('metricas.descarte_conta', { descartados: d.discarded, comprometidos: d.committed })}</p>
        </div>
        <div>
          <h3 className="ng-subtitulo" aria-level={4}>{t('metricas.aborto_taxa')}</h3>
          <p className="ng-indicador-valor">{pct(d.abort_rate_pct)}</p>
          <p className="mini">{t('metricas.aborto_conta', { abortados: d.aborted, entregues: d.delivered })}</p>
        </div>
        {d.reasons.length > 0 && (
          <div>
            <h3 className="ng-subtitulo" aria-level={4}>{t('metricas.descarte_motivos')}</h3>
            <ul className="mini">
              {d.reasons.map((r) => (
                <li key={`${r.kind}-${r.reason}`}>
                  {t(`descarte.saida.${r.kind}`)} · {r.name} — {r.count}×
                </li>
              ))}
            </ul>
          </div>
        )}
      </div>
      {d.low_confidence && <p className="mini">{t('metricas.descarte_pouca_amostra')}</p>}
      {d.cards.length === 0 ? (
        <p className="mini">{t('metricas.descarte_vazio')}</p>
      ) : (
        <div className="tabela-rolagem">
          <table>
            <caption className="visualmente-oculto">{t('metricas.descarte_cartoes')}</caption>
            <thead>
              <tr>
                <th scope="col">{t('metricas.descarte_cartoes')}</th>
                <th scope="col">{t('metricas.descarte_saida')}</th>
                <th scope="col">{t('metricas.descarte_motivo')}</th>
                <th scope="col">{t('metricas.descarte_quando')}</th>
              </tr>
            </thead>
            <tbody>
              {d.cards.map((c) => (
                <tr key={c.id}>
                  <td>
                    <b>{c.key}</b> {c.title}
                  </td>
                  <td>{t(`descarte.saida.${c.kind}`)}</td>
                  <td>
                    {c.reason_name}
                    {c.note && <div className="mini">{c.note}</div>}
                  </td>
                  <td>{data(c.exited_at)}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </>
  )
}
