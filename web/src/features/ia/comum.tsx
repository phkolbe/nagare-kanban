/**
 * Pecas comuns da IA: a marca do que a IA escreveu (IA9) e o botao que chama uma funcao.
 */

import type { ReactNode } from 'react'

import { useT } from '../../i18n'

/** "Feito pela IA · modelo": vai em tudo que a IA escreveu, proposta ou resposta. */
export function MarcaIa({ modelo, quando }: { modelo?: string | null; quando?: string | null }) {
  const { t, dataHora } = useT()
  return (
    <span className="ng-ia-marca">
      <span aria-hidden="true">✦</span>
      {t('ia.feito_pela_ia')}
      {modelo ? ` · ${modelo}` : ''}
      {quando ? ` · ${dataHora(quando)}` : ''}
    </span>
  )
}

/** O botao discreto que chama a IA ("✦ Escrever com IA"). */
export function BotaoIa({
  children,
  onClick,
  ocupado,
  desabilitado,
  tipo = 'button',
}: {
  children: ReactNode
  onClick?: () => void
  ocupado?: boolean
  desabilitado?: boolean
  tipo?: 'button' | 'submit'
}) {
  const { t } = useT()
  return (
    <button className="btn ghost ng-ia-botao" type={tipo} onClick={onClick} disabled={ocupado || desabilitado} aria-busy={ocupado}>
      <span aria-hidden="true">✦</span>
      {ocupado ? t('ia.pensando') : children}
    </button>
  )
}
