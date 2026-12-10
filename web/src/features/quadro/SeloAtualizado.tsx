/**
 * "Atualizado agora" / "Atualizado há 15 s" no topo do quadro e das metricas (23/11/2026). Traz
 * tambem a forma curta ("↻ 15 s"), que so a linha do titulo do quadro mostra em tela estreita
 * (NGK-143); fora dela fica escondida.
 */

import { useT } from '../../i18n'
import { useAtualizacaoAutomatica, useSegundosDesde } from './atualizacao'

export function SeloAtualizado({ quadroId }: { quadroId: string }) {
  const { t } = useT()
  const conferidoEm = useAtualizacaoAutomatica(quadroId)
  const segundos = useSegundosDesde(conferidoEm)
  if (segundos === null) return null
  return (
    <span className="mini ng-selo-atualizado" title={t('atualizacao.dica')} aria-live="off">
      <span className="ng-so-largo">{segundos === 0 ? t('atualizacao.agora') : t('atualizacao.ha', { segundos })}</span>
      <span className="ng-so-estreito">{segundos === 0 ? t('atualizacao.curto_agora') : t('atualizacao.curto_ha', { segundos })}</span>
    </span>
  )
}
