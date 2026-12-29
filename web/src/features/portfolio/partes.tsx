/** Pecas pequenas das telas do portfolio (NGK-149). */

import { Link } from 'react-router-dom'

import { useNagare } from '../../app/contexto'
import { useT } from '../../i18n'
import { diaLocal } from '../projetos/listas'
import { diasDesde, type CartaoEmAndamento, type FaseDoPortfolio } from './regras'

const NA_LISTA = 12

export function useTempo() {
  const { t } = useT()
  return (instante: string) => {
    const n = diasDesde(instante)
    return n === 0 ? t('portfolio.hoje') : n === 1 ? t('portfolio.um_dia') : t('portfolio.n_dias', { n })
  }
}

/** Um instante como dia, no fuso de quem olha. */
export function useDia() {
  const { data } = useT()
  return (instante: string) => data(diaLocal(instante))
}

export function hojeLocal(): string {
  return diaLocal(new Date().toISOString())
}

/** Os cartoes que seguram o encerramento, com o link de cada um. */
export function CartoesEmAndamento({ cartoes }: { cartoes: CartaoEmAndamento[] }) {
  const { t } = useT()
  const { rota } = useNagare()
  return (
    <ul className="ng-pf-cartoes">
      {cartoes.slice(0, NA_LISTA).map((c) => (
        <li key={c.id}>
          <Link to={`${rota(`quadro/${c.board_id}`)}?cartao=${c.id}`}>
            <span className="ng-chave">{c.key}</span> {c.title}
          </Link>
          <span className="mini">
            {c.board_name} · {c.column_name}
          </span>
        </li>
      ))}
      {cartoes.length > NA_LISTA && <li className="mini">{t('portfolio.mais_cartoes', { n: cartoes.length - NA_LISTA })}</li>}
    </ul>
  )
}

export function OpcoesDeFase({ fases }: { fases: FaseDoPortfolio[] }) {
  return (
    <>
      {fases.map((f) => (
        <option key={f.id} value={f.id}>
          {f.label}
        </option>
      ))}
    </>
  )
}
