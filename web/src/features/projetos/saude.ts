/** Saude da previsao do projeto (NGK-151): a parte pura, sem React (conferida em `npm run check`). */

import type { Eu, Projeto, SaudePrevisao } from '../../api/tipos'

/** SP3: as faixas, na ordem do selo. */
export const FAIXAS_SAUDE: NonNullable<SaudePrevisao['band']>[] = ['green', 'yellow', 'red', 'no_data']

/** SP5: o dono do projeto ou o administrador (o master incluido). */
export function podeMexerNaSaude(eu: Pick<Eu, 'id' | 'role'> | null, projeto: Pick<Projeto, 'owner_id'>): boolean {
  if (!eu) return false
  return ['master', 'administrator'].includes(eu.role) || (Boolean(projeto.owner_id) && projeto.owner_id === eu.id)
}

/** O selo aparece com a flag ligada, a saude ligada no projeto e uma rodada feita. */
export function mostraSelo(saude: SaudePrevisao | null | undefined): boolean {
  return Boolean(saude?.enabled && saude.band)
}
