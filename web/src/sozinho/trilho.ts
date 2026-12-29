/** O trilho do Nagare sozinho e quando um item fica fechado (puro). */

import type { NomeIcone } from '@pampufa/ui'

import type { Chave } from '../i18n/mensagens'

export interface ItemDoTrilho {
  caminho: string
  rotulo: Chave
  icone: NomeIcone
  flag?: string
  capacidade?: string
  /** So aparece com a flag ligada: desligada, o item some em vez de mostrar o cadeado (NGK-149). */
  soLigado?: boolean
}

export const TRILHO: ItemDoTrilho[] = [
  { caminho: 'quadro', rotulo: 'menu.quadro', icone: 'quadro' },
  { caminho: 'projetos', rotulo: 'menu.projetos', icone: 'pasta', flag: 'multi_project' },
  { caminho: 'portfolio', rotulo: 'menu.portfolio', icone: 'maleta', flag: 'project_portfolio', soLigado: true },
  { caminho: 'metricas', rotulo: 'menu.metricas', icone: 'grafico', flag: 'metrics_basic' },
  { caminho: 'relatorios', rotulo: 'menu.relatorios', icone: 'relatorio', flag: 'reports', capacidade: 'read_reports' },
  { caminho: 'simulador', rotulo: 'menu.simulador', icone: 'painel', flag: 'simulator', capacidade: 'simulator_boards' },
  { caminho: 'admin', rotulo: 'menu.admin', icone: 'engrenagem', capacidade: 'manage_users' },
]

/** Os itens que esta pessoa ve no trilho. */
export function itensDoTrilho(flags: Record<string, boolean>): ItemDoTrilho[] {
  return TRILHO.filter((item) => !item.soLigado || (item.flag !== undefined && flags[item.flag] === true))
}

/** Por que um item do trilho esta fechado (plano ou papel), ou `null` se esta aberto. */
export function bloqueioDoItem(
  item: Pick<ItemDoTrilho, 'flag' | 'capacidade'>,
  flags: Record<string, boolean>,
  capacidades: Record<string, boolean>,
): 'plano' | 'papel' | null {
  if (item.flag && flags[item.flag] === false) return 'plano'
  if (item.capacidade && !capacidades[item.capacidade]) return 'papel'
  return null
}
