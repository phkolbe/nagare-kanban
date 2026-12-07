import { montarAplicacao } from '@pampufa/ui'

import { AppPlataforma } from './AppPlataforma'

/**
 * Dentro da Pampufa, a montagem e a do @pampufa/ui (login unico, /grupo-sr), com a telemetria do navegador
 * (Grafana Faro e OpenTelemetry): por isso fica num bloco proprio, que o Nagare sozinho nunca baixa (NGK-127).
 */
export function montarPlataforma() {
  montarAplicacao(<AppPlataforma />)
}
