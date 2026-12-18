/**
 * Devolucoes (DV6, NGK-132): a taxa de devolucao do periodo (itens entregues que voltaram ao
 * menos uma vez antes da entrega), de que coluna sairam, por que e quais cartoes. A devolucao
 * nao reinicia o lead time nem a idade: o relogio segue desde o primeiro compromisso.
 */

import { Carregando, ErroDeApi } from '@pampufa/ui'

import type { CategoriaDevolucao } from '../../api/tipos'
import { useT } from '../../i18n'
import { useMetrica, type FiltrosMetricas } from './consultas'

interface LeituraDevolucao {
  delivered: number
  delivered_with_rework: number
  rate_pct: number | null
  previous_rate_pct: number | null
  reworks: number
  by_origin: { column_id: string; column: string | null; count: number }[]
  by_category: { category: CategoriaDevolucao; label: string; count: number }[]
  cards: {
    card_id: string
    card_key: string | null
    card_title: string | null
    count: number
    last_at: string | null
    last_from: string | null
    last_to: string | null
    last_category: CategoriaDevolucao | null
    last_reason: string | null
  }[]
  low_confidence: boolean
}

export function PainelDevolucao({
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
  const leitura = useMetrica<LeituraDevolucao>(quadroId, 'rework', filtros, hoje, criacao, ligado)
  if (!ligado) return null
  let corpo
  if (leitura.isPending) corpo = <Carregando texto={t('comum.carregando')} />
  else if (leitura.isError) corpo = <ErroDeApi erro={leitura.error} />
  else {
    const d = leitura.data
    corpo = (
      <>
        <p className="ng-indicador-valor">{d.rate_pct == null ? '—' : `${numero(d.rate_pct, 0)}%`}</p>
        <p className="mini">{t('metricas.devolucao_entregues', { com: d.delivered_with_rework, total: d.delivered })}</p>
        <p className="mini">{t('metricas.devolucao_nota')}</p>
        {d.reworks === 0 ? (
          <p className="mini">{t('metricas.devolucao_vazia')}</p>
        ) : (
          <>
            <div className="ng-par" style={{ flexWrap: 'wrap', alignItems: 'flex-start', gap: '8px 32px' }}>
              <div>
                <h3 className="ng-subtitulo" aria-level={4}>{t('metricas.devolucao_por_coluna')}</h3>
                <ul className="mini">
                  {d.by_origin.map((o) => (
                    <li key={o.column_id}>
                      {o.column ?? '?'} — {o.count}×
                    </li>
                  ))}
                </ul>
              </div>
              <div>
                <h3 className="ng-subtitulo" aria-level={4}>{t('metricas.devolucao_por_motivo')}</h3>
                <ul className="mini">
                  {d.by_category
                    .filter((c) => c.count > 0)
                    .map((c) => (
                      <li key={c.category}>
                        {t(`devolucao.${c.category}`)} — {c.count}×
                      </li>
                    ))}
                </ul>
              </div>
            </div>
            <h3 className="ng-subtitulo" aria-level={4}>{t('metricas.devolucao_cartoes')}</h3>
            <div className="tabela-rolagem">
              <table>
                <thead>
                  <tr>
                    <th>{t('metricas.devolucao_cartoes')}</th>
                    <th className="num">{t('metricas.devolucao_vezes')}</th>
                    <th>{t('metricas.devolucao_ultimo')}</th>
                  </tr>
                </thead>
                <tbody>
                  {d.cards.map((c) => (
                    <tr key={c.card_id}>
                      <td>
                        <b>{c.card_key}</b> {c.card_title}
                      </td>
                      <td className="num">{c.count}</td>
                      <td>
                        {c.last_category && t(`devolucao.${c.last_category}`)}
                        {c.last_reason && <div className="mini">{c.last_reason}</div>}
                        {c.last_at && (
                          <div className="mini">
                            {c.last_from} → {c.last_to} · {data(c.last_at)}
                          </div>
                        )}
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          </>
        )}
      </>
    )
  }
  return (
    // NGK-142: a caixa e o nome vem da moldura do painel; a taxa fica como subtitulo.
    <div className={leitura.isFetching ? 'ocupado' : undefined}>
      <h3 className="ng-subtitulo" aria-level={4}>{t('metricas.devolucao_taxa')}</h3>
      {corpo}
    </div>
  )
}
