/**
 * Cancelar e abrir de novo nos produtos da Pampufa (PPLAT-568, decisoes-nagare §34).
 *
 * Um cartao nunca volta: o cancelado fica com motivo, autor e data, e "abrir de novo" cria outro
 * cartao, ligado a ele. Fechar (entregar, arquivar, cancelar) sempre pede confirmacao nos
 * produtos. No Nagare sozinho nada disto aparece: la segue o Descartar/Abortar do NGK-150.
 */

import { useQuery } from '@tanstack/react-query'

import { PRODUTO_SOZINHO, useNagare } from '../../app/contexto'
import { chaves, nagare } from '../../api/nagare'
import type { Cartao, CartaoLigado, Coluna } from '../../api/tipos'

export interface CartaoCancelado {
  id: string
  key: string
  title: string
  column_name: string
  due_date: string | null
  exit_kind: 'discarded' | 'aborted'
  reason: string | null
  reason_name: string
  note: string | null
  at: string | null
  by: string | null
  next_card: CartaoLigado | null
}

/** A tela e de um produto da Pampufa (as tarefas dele), nao do Nagare sozinho. */
export function useNoProduto(): boolean {
  return useNagare().produto !== PRODUTO_SOZINHO
}

/** Entregar fecha a tarefa: nos produtos a confirmacao aparece mesmo com "nao perguntar". */
export function confirmaSempre(noProduto: boolean, destino: Pick<Coluna, 'kind'> | undefined): boolean {
  return noProduto && destino?.kind === 'done'
}

/** Cartao que saiu do quadro sem ser entregue: nos produtos, so abrindo outro. */
export function podeAbrirDeNovo(cartao: Pick<Cartao, 'archived' | 'delivered_at'>, noProduto: boolean): boolean {
  return noProduto && cartao.archived && !cartao.delivered_at
}

/** O que falta para cancelar: o motivo, o texto (com "Outro" e em prazo judicial) e o "confirmo". */
export function podeCancelar(
  { motivo, nota, confirmo }: { motivo: string; nota: string; confirmo: boolean },
  judicial: boolean,
): boolean {
  if (!motivo) return false
  if ((motivo === 'other' || judicial) && !nota.trim()) return false
  return !judicial || confirmo
}

export function useCancelados(quadroId: string) {
  const produto = useNagare().produto
  return useQuery({
    queryKey: [...chaves.visoes(produto, quadroId), 'cancelados'],
    queryFn: () => nagare<{ items: CartaoCancelado[]; total: number }>(produto, `/boards/${quadroId}/cancelled`),
  })
}

/** A busca da lista: chave, titulo, motivo, observacao e quem cancelou, sem acento nem caixa. */
export function filtrarCancelados(itens: CartaoCancelado[], busca: string): CartaoCancelado[] {
  const limpo = (texto: string) => texto.normalize('NFD').replace(/[\u0300-\u036f]/g, '').toLowerCase()
  const termos = limpo(busca).split(/\s+/).filter(Boolean)
  if (termos.length === 0) return itens
  return itens.filter((item) => {
    const alvo = limpo([item.key, item.title, item.reason_name, item.note ?? '', item.by ?? ''].join(' '))
    return termos.every((termo) => alvo.includes(termo))
  })
}
