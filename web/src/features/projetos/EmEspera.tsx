/**
 * O projeto em espera nas telas (NGK-245, OH6): a frase "Em espera desde 28/12/2026 · motivo" e a
 * faixa discreta no alto do quadro. Quem ja estava em espera antes desta versao nao tem data: a
 * frase sai sem ela, em vez de inventar um dia.
 */

import { Link } from 'react-router-dom'

import { useNagare } from '../../app/contexto'
import type { ProjetoEmEspera } from '../../api/tipos'
import { useT } from '../../i18n'
import { diaLocal } from './listas'

/** Acima disto a faixa recolhe os projetos numa linha so (o quadro do produto pode ter muitos). */
const NA_FAIXA = 2

export function TextoDaEspera({ desde, motivo }: { desde: string | null | undefined; motivo: string | null | undefined }) {
  const { t, data } = useT()
  return (
    <>
      {desde ? t('espera.desde', { quando: data(diaLocal(desde)) }) : t('espera.sem_data')}
      {motivo && <> · {motivo}</>}
    </>
  )
}

export function FaixaEmEspera({ projetos }: { projetos: readonly ProjetoEmEspera[] }) {
  const { t } = useT()
  const { rota } = useNagare()
  if (projetos.length === 0) return null
  const linhas = projetos.map((p) => (
    <div key={p.id} className="ng-em-espera-linha">
      <Link to={rota(`projetos/${p.id}`)} title={p.name}>
        {p.name}
      </Link>{' '}
      <TextoDaEspera desde={p.since} motivo={p.reason} />
    </div>
  ))
  return (
    <section className="ng-em-espera" aria-label={t('espera.faixa')}>
      <span aria-hidden="true">⏸</span>
      {projetos.length <= NA_FAIXA ? (
        <div>{linhas}</div>
      ) : (
        <details>
          <summary>{t('espera.varios', { n: String(projetos.length) })}</summary>
          {linhas}
        </details>
      )}
    </section>
  )
}
