/**
 * Aceitar uma proposta (F1 DevOps, NGK-133), no quadro (o selo do cartao) e na aba Entrega: com
 * as mesmas perguntas do arrastar. A devolucao proposta abre a janela da devolucao do NGK-132
 * (categoria e motivo, com o motivo da proposta ja escrito); a proposta para frente pergunta antes
 * quando o quadro pede (`confirm_moves`); "esperando vaga" nao tem botao.
 */

import { useState, type ReactNode } from 'react'

import type { Cartao, Coluna, Proposta, Quadro } from '../../api/tipos'
import { useAlterarQuadro } from '../quadro/consultas'
import { DevolverCartao } from '../quadro/DevolverCartao'
import { ConfirmarMovimento } from '../quadro/TelaQuadro'
import { useAceitarProposta } from './consultas'

/** A coluna de destino da proposta (para o titulo das janelas), mesmo fora da visao carregada. */
function colunaDaProposta(proposta: Proposta, colunas: Coluna[]): Coluna {
  return colunas.find((c) => c.id === proposta.to_column_id) ?? ({ id: proposta.to_column_id, name: proposta.to_column_name } as Coluna)
}

export function usePedirProposta(
  quadroId: string,
  quadro: Quadro | undefined,
  colunas: Coluna[],
): { pedir: (cartao: Cartao, proposta: Proposta) => void; janela: ReactNode; ocupado: boolean } {
  const aceitar = useAceitarProposta(quadroId)
  const alterarQuadro = useAlterarQuadro(quadroId)
  const [confirmar, setConfirmar] = useState<{ cartao: Cartao; proposta: Proposta } | null>(null)
  const [devolver, setDevolver] = useState<{ cartao: Cartao; proposta: Proposta } | null>(null)

  const pedir = (cartao: Cartao, proposta: Proposta) => {
    if (proposta.kind === 'wait_slot' || proposta.state !== 'open') return
    if (proposta.kind === 'rework') setDevolver({ cartao, proposta })
    else if (quadro?.confirm_moves) setConfirmar({ cartao, proposta })
    else aceitar.mutate({ proposta })
  }

  const janela = (
    <>
      {confirmar && (
        <ConfirmarMovimento
          cartao={confirmar.cartao}
          destino={colunaDaProposta(confirmar.proposta, colunas)}
          fechar={() => setConfirmar(null)}
          confirmar={(naoPerguntar) => {
            const { proposta } = confirmar
            setConfirmar(null)
            if (naoPerguntar) alterarQuadro.mutate({ confirm_moves: false })
            aceitar.mutate({ proposta })
          }}
        />
      )}
      {devolver && (
        <DevolverCartao
          cartao={devolver.cartao}
          destino={colunaDaProposta(devolver.proposta, colunas)}
          motivoInicial={devolver.proposta.reason ?? ''}
          fechar={() => setDevolver(null)}
          devolver={(devolucao) => {
            const { proposta } = devolver
            setDevolver(null)
            aceitar.mutate({ proposta, devolucao })
          }}
        />
      )}
    </>
  )
  return { pedir, janela, ocupado: aceitar.isPending }
}
