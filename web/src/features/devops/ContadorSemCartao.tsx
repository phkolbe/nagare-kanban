/**
 * O "N sem cartao" da barra do quadro (F2 DevOps, NGK-134, DVO-07; flag `devops_unlinked_work`):
 * so aparece com algo pendente e abre a tela Sem cartao do quadro.
 */

import { Link } from 'react-router-dom'

import { useNagare } from '../../app/contexto'
import { useT } from '../../i18n'
import { useContagemSemCartao } from './consultas'
import { mostrarContador } from './ondeEspera'

export function ContadorSemCartao({ quadroId }: { quadroId: string }) {
  const { t, numero } = useT()
  const { rota } = useNagare()
  const contagem = useContagemSemCartao()
  const pendentes = contagem.data?.pending
  if (!mostrarContador(pendentes)) return null
  return (
    <Link className="ng-pilula ng-sem-cartao" to={rota(`sem-cartao/${quadroId}`)} title={t('semcartao.contador_dica')}>
      {t('semcartao.contador', { n: numero(pendentes ?? 0) })}
    </Link>
  )
}
