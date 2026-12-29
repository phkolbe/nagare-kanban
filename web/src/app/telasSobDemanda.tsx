/**
 * Telas carregadas so quando abertas (graficos, simulador, administracao, Reports e, desde o NGK-127, projetos,
 * regras, consolidado e o editor da estrutura): o bloco inicial fica com o quadro e o cartao.
 */

import { lazy, Suspense, type ComponentProps, type ComponentType, type ReactNode } from 'react'

import { Esperando } from '../componentes/Esperando'

function sobDemanda<C extends ComponentType<any>>(carregar: () => Promise<C>, espera: ReactNode = <Esperando />) {
  const Tela = lazy(() => carregar().then((c) => ({ default: c })))
  return function TelaSobDemanda(props: ComponentProps<C>) {
    return (
      <Suspense fallback={espera}>
        <Tela {...props} />
      </Suspense>
    )
  }
}

export const TelaMetricas = sobDemanda(() => import('../features/metricas/TelaMetricas').then((m) => m.TelaMetricas))
export const TelaSimulador = sobDemanda(() => import('../features/simulador/TelaSimulador').then((m) => m.TelaSimulador))
export const TelaRelatorios = sobDemanda(() => import('../features/relatorios/TelaRelatorios').then((m) => m.TelaRelatorios))
export const TelaEmitidos = sobDemanda(() => import('../features/relatorios/TelaEmitidos').then((m) => m.TelaEmitidos))
export const TelaAgendamentos = sobDemanda(() => import('../features/relatorios/TelaAgendamentos').then((m) => m.TelaAgendamentos))
export const PaginaDoCliente = sobDemanda(() => import('../features/relatorios/PaginaDoCliente').then((m) => m.PaginaDoCliente))
export const TelaAdmin = sobDemanda(() => import('../features/admin/TelaAdmin').then((m) => m.TelaAdmin))
export const TelaProjetos = sobDemanda(() => import('../features/projetos/TelaProjetos').then((m) => m.TelaProjetos))
export const TelaProjeto = sobDemanda(() => import('../features/projetos/TelaProjeto').then((m) => m.TelaProjeto))
// NGK-149: so com o portfolio ligado.
export const TelaPortfolio = sobDemanda(() => import('../features/portfolio/TelaPortfolio').then((m) => m.TelaPortfolio))
export const TelaRegras = sobDemanda(() => import('../features/regras/TelaRegras').then((m) => m.TelaRegras))
export const TelaConsolidado = sobDemanda(() => import('../features/consolidado/TelaConsolidado').then((m) => m.TelaConsolidado))
// F2 DevOps (NGK-134): a caixa Sem cartao, aberta pelo contador da barra do quadro.
export const TelaSemCartao = sobDemanda(() => import('../features/devops/TelaSemCartao').then((m) => m.TelaSemCartao))
// Janela sobre o quadro: enquanto carrega, nada (o quadro continua na tela).
export const EditorEstrutura = sobDemanda(() => import('../features/estrutura/EditorEstrutura').then((m) => m.EditorEstrutura), null)
