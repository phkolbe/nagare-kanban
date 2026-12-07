/**
 * F1 DevOps (NGK-133): consultas e acoes da entrega do cartao (aba Entrega e selos do quadro) e
 * da Administracao › DevOps, pelo contrato da API (`/cards/{id}/delivery`, `/proposals`,
 * `/integrations`, `/environments`, `/boards/{id}/event-rules`, `/subscriptions`).
 */

import { useMutation, useQuery, useQueryClient, type QueryKey } from '@tanstack/react-query'

import { useNagare } from '../../app/contexto'
import { chaves, nagare } from '../../api/nagare'
import type {
  Ambiente,
  Assinatura,
  EntregaDoCartao,
  Integracao,
  Proposta,
  RegraDeEvento,
  ResultadoMovimento,
} from '../../api/tipos'
import { useAvisos } from '../../componentes/Avisos'
import { mensagemDeErro, useT, type Chave } from '../../i18n'
import { useRecarregarQuadro } from '../quadro/consultas'
import type { Devolucao } from '../quadro/DevolverCartao'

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
    mutationFn: ({ proposta, devolucao }: { proposta: Proposta; devolucao?: Devolucao }) =>
      nagare<ResultadoMovimento>(produto, `/proposals/${encodeURIComponent(proposta.id)}/accept`, {
        metodo: 'POST',
        corpo: devolucao ? { rework_category: devolucao.categoria, rework_reason: devolucao.motivo } : {},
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

type Metodo = 'POST' | 'PATCH' | 'DELETE'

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
