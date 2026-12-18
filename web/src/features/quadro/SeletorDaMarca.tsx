/**
 * A escolha da marca da classe de servico no cartao (NGK-129, decisao do Paulo de 29/11/2026):
 * selo com o nome (padrao) ou icone com dica. E da pessoa e vale em qualquer aparelho; aparece
 * nas ferramentas do quadro e, no Nagare sozinho, tambem no menu da pessoa.
 */

import type { MarcaDaClasse } from '../../api/tipos'
import { useT } from '../../i18n'
import { setasNoGrupo, tabDoGrupo } from '../../componentes/setasNoGrupo'

export function SeletorDaMarca({ marca, trocar }: { marca: MarcaDaClasse; trocar: (nova: MarcaDaClasse) => void }) {
  const { t } = useT()
  return (
    <span className="ng-alternar" title={t('quadro.marca_classe_dica')}>
      {t('quadro.marca_classe')}
      <span className="abas ng-abas-mini" role="radiogroup" aria-label={t('quadro.marca_classe')} onKeyDown={setasNoGrupo}>
        {(['badge', 'icon'] as const).map((m) => (
          <button key={m} type="button" role="radio" aria-checked={marca === m} aria-selected={marca === m} tabIndex={tabDoGrupo(marca === m)} onClick={() => trocar(m)}>
            {t(m === 'badge' ? 'quadro.marca_selo' : 'quadro.marca_icone')}
          </button>
        ))}
      </span>
    </span>
  )
}
