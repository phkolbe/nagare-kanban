/**
 * Eficiencia de fluxo de um cartao (aba Historico, paridade com a tela antiga): quanto do tempo
 * ele passou em coluna de atividade (trabalho), de fila (espera) e no envelope. Puro: a conta e
 * da API, pelo Kawa, a mesma das Metricas (KAWA-104); a tela so mostra.
 */

import type { TotaisDoFluxo } from '../../api/tipos'

export interface Eficiencia {
  trabalhoS: number
  esperaS: number
  envelopeS: number
  /** Trabalho sobre trabalho e espera (0 a 100), ou `null` sem tempo medido; o envelope so entra
   * na conta quando o quadro o conta nas metricas. */
  pct: number | null
}

/** Os totais que a API ja calculou (`GET /cards/{id}/history`), com as mesmas regras das Metricas. */
export function eficienciaDosTotais(totais: TotaisDoFluxo): Eficiencia {
  return {
    trabalhoS: totais.touch_seconds,
    esperaS: totais.wait_seconds,
    envelopeS: totais.envelope_seconds,
    pct: totais.flow_efficiency_pct,
  }
}

export interface EficienciaComEsteira extends Eficiencia {
  /** O tempo de esteira dentro do trabalho (NGK-134, DVO-04); o `trabalhoS` fica sem ele. */
  esteiraS: number
}

/**
 * A fatia "esteira" (flag `devops_dev_feedback`): o tempo de CI do cartao, limitado ao tempo de
 * trabalho, sai do trabalho e vira uma fatia propria. A esteira conta como trabalho: o % nao muda.
 */
export function comEsteira(ef: Eficiencia, esteiraSegundos: number | null | undefined): EficienciaComEsteira {
  const esteiraS = Math.min(Math.max(0, esteiraSegundos ?? 0), ef.trabalhoS)
  return { ...ef, trabalhoS: ef.trabalhoS - esteiraS, esteiraS }
}
