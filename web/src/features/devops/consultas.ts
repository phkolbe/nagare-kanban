/**
 * F1 DevOps (NGK-133): consultas e acoes da entrega do cartao (aba Entrega e selos do quadro) e
 * da Administracao › DevOps, pelo contrato da API (`/cards/{id}/delivery`, `/proposals`,
 * `/integrations`, `/environments`, `/boards/{id}/event-rules`, `/subscriptions`).
 * F2 (NGK-134): `/cards/{id}/ci`, `/cards/{id}/waits`, `/cards/{id}/dependencies`,
 * `/boards/{id}/wait-limits` e `/unlinked-work`.
 */

import { useMutation, useQuery, useQueryClient, type QueryKey } from '@tanstack/react-query'

import { useNagare } from '../../app/contexto'
import { chaves, consulta, nagare } from '../../api/nagare'
import type {
  AjustesDevopsProjetos,
  Ambiente,
  Assinatura,
  CaixaSemCartao,
  DependenciasDoCartao,
  EntregaDoCartao,
  Espera,
  EsteiraDoCartao,
  Incidente,
  Integracao,
  LimitesDeEspera,
  Proposta,
  RegraDeEvento,
  ResultadoMovimento,
} from '../../api/tipos'
import { useAvisos } from '../../componentes/Avisos'
import { mensagemDeErro, useT, type Chave } from '../../i18n'
import { useRecarregarQuadro } from '../quadro/consultas'
import type { Devolucao } from '../quadro/DevolverCartao'
import type { PadroesSalvos } from '../metricas/inteligencia'

/** A aba Entrega do cartao (so com a flag `devops_events`). */
export function useEntrega(cartaoId: string, ligada = true) {
  const produto = useNagare().produto
  return useQuery({
    queryKey: chaves.entrega(produto, cartaoId),
    queryFn: () => nagare<EntregaDoCartao>(produto, `/cards/${encodeURIComponent(cartaoId)}/delivery`),
    enabled: ligada,
  })
}

/**
 * Aceita uma proposta: o servidor move o cartao (o mesmo `MoveResult` do mover) e a tela refaz o
 * quadro, o cartao e a aba Entrega. A devolucao proposta leva categoria e motivo.
 */
export function useAceitarProposta(quadroId: string) {
  const produto = useNagare().produto
  const avisar = useAvisos()
  const { t } = useT()
  const recarregar = useRecarregarQuadro()
  return useMutation({
    // `criterios` (NGK-159, PE3): os criterios de saida que a pessoa marcou na confirmacao.
    mutationFn: ({ proposta, devolucao, criterios }: { proposta: Proposta; devolucao?: Devolucao; criterios?: string[] }) =>
      nagare<ResultadoMovimento>(produto, `/proposals/${encodeURIComponent(proposta.id)}/accept`, {
        metodo: 'POST',
        corpo: devolucao
          ? { rework_category: devolucao.categoria, rework_reason: devolucao.motivo }
          : criterios
            ? { policy_checked: criterios }
            : {},
      }),
    onSuccess: (resultado, { proposta }) => {
      const dados = { chave: proposta.card_key, coluna: proposta.to_column_name }
      if (resultado.delivered) avisar(t('mover.entregue', dados), 'ok')
      else avisar(t(resultado.is_rework ? 'devolver.feito' : 'entrega.movido', dados), 'ok')
      // DV4: o WIP so sinaliza; o movimento valeu e a tela conta qual limite passou.
      for (const e of resultado.wip_breaches ?? []) {
        const onde = e.scope === 'group' ? t('mover.passou_wip_grupo', { nome: e.name }) : e.scope === 'flow' ? t('mover.passou_wip_fluxo') : e.name
        avisar(t('mover.passou_wip', { chave: proposta.card_key, onde, atual: e.count, max: e.max }), 'info')
      }
    },
    onError: (erro) => avisar(mensagemDeErro(erro, t), 'erro'),
    onSettled: (_r, _e, { proposta }) => recarregar(quadroId, proposta.card_id),
  })
}

export function useDescartarProposta(quadroId: string) {
  const produto = useNagare().produto
  const avisar = useAvisos()
  const { t } = useT()
  const recarregar = useRecarregarQuadro()
  return useMutation({
    mutationFn: (proposta: Proposta) =>
      nagare<{ ok: boolean }>(produto, `/proposals/${encodeURIComponent(proposta.id)}/dismiss`, { metodo: 'POST' }),
    onSuccess: (_r, proposta) => avisar(t('entrega.descartada', { chave: proposta.card_key }), 'ok'),
    onError: (erro) => avisar(mensagemDeErro(erro, t), 'erro'),
    onSettled: (_r, _e, proposta) => recarregar(quadroId, proposta.card_id),
  })
}

// ----------------------------------------------------------------- Administracao › DevOps

export function useIntegracoes() {
  const produto = useNagare().produto
  return useQuery({ queryKey: chaves.integracoes(produto), queryFn: () => nagare<Integracao[]>(produto, '/integrations') })
}

export function useAmbientes(ligada = true) {
  const produto = useNagare().produto
  return useQuery({ queryKey: chaves.ambientes(produto), queryFn: () => nagare<Ambiente[]>(produto, '/environments'), enabled: ligada })
}

export function useRegrasDeEvento(quadroId: string) {
  const produto = useNagare().produto
  return useQuery({
    queryKey: chaves.regrasDeEvento(produto, quadroId),
    queryFn: () => nagare<RegraDeEvento[]>(produto, `/boards/${encodeURIComponent(quadroId)}/event-rules`),
    enabled: Boolean(quadroId),
  })
}

export function useAssinaturas(ligada = true) {
  const produto = useNagare().produto
  return useQuery({ queryKey: chaves.assinaturas(produto), queryFn: () => nagare<Assinatura[]>(produto, '/subscriptions'), enabled: ligada })
}

type Metodo = 'POST' | 'PUT' | 'PATCH' | 'DELETE'

/**
 * Uma gravacao da Administracao › DevOps: chama a API, refaz a lista (`refazer`) e avisa. O
 * resultado volta para quem chamou (o token e o segredo que aparecem uma vez so).
 */
export function useGravarDevops<T = unknown>(refazer: (produto: string) => QueryKey, sucesso: Chave | null = 'admin.salvo') {
  const produto = useNagare().produto
  const queryClient = useQueryClient()
  const avisar = useAvisos()
  const { t } = useT()
  return useMutation({
    mutationFn: ({ caminho, metodo, corpo }: { caminho: string; metodo: Metodo; corpo?: unknown }) => nagare<T>(produto, caminho, { metodo, corpo }),
    onSuccess: () => {
      if (sucesso) avisar(t(sucesso), 'ok')
    },
    onError: (erro) => avisar(mensagemDeErro(erro, t), 'erro'),
    onSettled: () => void queryClient.invalidateQueries({ queryKey: refazer(produto) }),
  })
}

// ----------------------------------------------------------------- F5 (NGK-137): agentes de IA

/** Os padroes de agente e bot do produto (Administracao › DevOps; flag `devops_ai_agents`). */
export function usePadroesDeAgente(ligada = true) {
  const produto = useNagare().produto
  return useQuery({
    queryKey: chaves.padroesDeAgente(produto),
    queryFn: () => nagare<PadroesSalvos>(produto, '/devops/agent-patterns'),
    enabled: ligada,
  })
}

// ----------------------------------------------------------------- F2 (NGK-134): onde o dev espera

/** A secao Esteira da aba Entrega e a fatia da esteira no Historico (flag `devops_dev_feedback`). */
export function useEsteira(cartaoId: string, ligada = true) {
  const produto = useNagare().produto
  return useQuery({
    queryKey: chaves.esteira(produto, cartaoId),
    queryFn: () => nagare<EsteiraDoCartao>(produto, `/cards/${encodeURIComponent(cartaoId)}/ci`),
    enabled: ligada,
  })
}

/** A secao Esperas da aba Entrega (flag `devops_dev_feedback`). */
export function useEsperas(cartaoId: string, ligada = true) {
  const produto = useNagare().produto
  return useQuery({
    queryKey: chaves.esperas(produto, cartaoId),
    queryFn: () => nagare<Espera[]>(produto, `/cards/${encodeURIComponent(cartaoId)}/waits`),
    enabled: ligada,
  })
}

/** A secao Depende de da aba Entrega (flag `devops_dependencies`). */
export function useDependencias(cartaoId: string, ligada = true) {
  const produto = useNagare().produto
  return useQuery({
    queryKey: chaves.dependencias(produto, cartaoId),
    queryFn: () => nagare<DependenciasDoCartao>(produto, `/cards/${encodeURIComponent(cartaoId)}/dependencies`),
    enabled: ligada,
  })
}

/** Os limites de espera de um quadro (Administracao › DevOps). */
export function useLimitesDeEspera(quadroId: string) {
  const produto = useNagare().produto
  return useQuery({
    queryKey: chaves.limitesDeEspera(produto, quadroId),
    queryFn: () => nagare<LimitesDeEspera>(produto, `/boards/${encodeURIComponent(quadroId)}/wait-limits`),
    enabled: Boolean(quadroId),
  })
}

/** O "N sem cartao" da barra do quadro (flag `devops_unlinked_work`). */
export function useContagemSemCartao(ligada = true) {
  const produto = useNagare().produto
  return useQuery({
    queryKey: chaves.contagemSemCartao(produto),
    queryFn: () => nagare<{ pending: number }>(produto, '/unlinked-work/count'),
    enabled: ligada,
    staleTime: 60_000,
  })
}

/** A caixa Sem cartao, com o WIP real do quadro de onde a tela foi aberta. */
export function useCaixaSemCartao(quadroId: string, ignorados: boolean) {
  const produto = useNagare().produto
  return useQuery({
    queryKey: chaves.caixaSemCartao(produto, quadroId, ignorados),
    queryFn: () => nagare<CaixaSemCartao>(produto, `/unlinked-work${consulta({ board_id: quadroId, ignored: ignorados })}`),
    placeholderData: (anterior) => anterior,
  })
}

/**
 * Uma acao num item Sem cartao (criar cartao, ligar, ignorar, restaurar): refaz a caixa, o
 * contador e o quadro (o cartao novo cai no Backlog). O aviso de sucesso fica com quem chamou.
 */
export function useAcaoSemCartao<T = unknown>(quadroId: string) {
  const produto = useNagare().produto
  const queryClient = useQueryClient()
  const avisar = useAvisos()
  const { t } = useT()
  const recarregar = useRecarregarQuadro()
  return useMutation({
    mutationFn: ({ caminho, corpo }: { caminho: string; corpo?: unknown }) => nagare<T>(produto, caminho, { metodo: 'POST', corpo: corpo ?? {} }),
    onError: (erro) => avisar(mensagemDeErro(erro, t), 'erro'),
    onSettled: () => {
      void queryClient.invalidateQueries({ queryKey: chaves.semCartao(produto) })
      recarregar(quadroId)
    },
  })
}

// ----------------------------------------------------------------- F4 (NGK-136): falha e seguranca

/**
 * Confirma uma mudanca recente como causa do incidente, descarta ou desfaz (`recent`). Refaz a
 * aba Entrega dos cartoes abertos (o de falha e o da mudanca mostram o mesmo incidente).
 */
export function useDecidirMudanca() {
  const produto = useNagare().produto
  const queryClient = useQueryClient()
  const avisar = useAvisos()
  const { t } = useT()
  return useMutation({
    mutationFn: ({ incidente, cartao, decisao }: { incidente: string; cartao: string; decisao: 'confirmed' | 'dismissed' | 'recent' }) =>
      nagare<Incidente>(produto, `/incidents/${encodeURIComponent(incidente)}/changes/${encodeURIComponent(cartao)}`, {
        metodo: 'POST',
        corpo: { decision: decisao },
      }),
    onError: (erro) => avisar(mensagemDeErro(erro, t), 'erro'),
    onSettled: () => void queryClient.invalidateQueries({ queryKey: ['nagare', produto, 'cartao'] }),
  })
}

/** Administracao › DevOps: a configuracao de falha e seguranca de cada projeto. */
export function useAjustesDevopsProjetos(ligada = true) {
  const produto = useNagare().produto
  return useQuery({
    queryKey: chaves.ajustesProjetos(produto),
    queryFn: () => nagare<AjustesDevopsProjetos>(produto, '/devops/project-settings'),
    enabled: ligada,
  })
}
