import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'

import { useNagare } from '../../app/contexto'
import { chaves, consulta, nagare } from '../../api/nagare'
import type {
  Cartao,
  Lista,
  LugarNaColuna,
  Pessoas,
  Projeto,
  Quadro,
  ResultadoMovimento,
  ResultadoReordem,
  SegmentoVisao,
  TiposDeCartao,
  Vinculo,
  VisaoQuadro,
} from '../../api/tipos'
import { useAvisos } from '../../componentes/Avisos'
import { mensagemDeErro, useT } from '../../i18n'
import type { Devolucao } from './DevolverCartao'
import { aplicarLugar, parametrosDaVisao, type Filtros } from './regras'

export function useQuadros() {
  const produto = useNagare().produto
  return useQuery({
    queryKey: chaves.quadros(produto),
    queryFn: () => nagare<Lista<Quadro>>(produto, '/boards?kind=operational'),
    staleTime: 30_000,
  })
}

export function useQuadro(id: string) {
  const produto = useNagare().produto
  return useQuery({
    queryKey: chaves.quadro(produto, id),
    queryFn: () => nagare<Quadro>(produto, `/boards/${encodeURIComponent(id)}`),
  })
}

export function useVisao(id: string, segmento: SegmentoVisao, filtros: Filtros) {
  const produto = useNagare().produto
  const busca = consulta({ segment: segmento, ...parametrosDaVisao(filtros) })
  return useQuery({
    queryKey: chaves.visao(produto, id, busca),
    queryFn: () => nagare<VisaoQuadro>(produto, `/boards/${encodeURIComponent(id)}/view${busca}`),
    placeholderData: (anterior) => anterior,
  })
}

export function useVinculo() {
  const produto = useNagare().produto
  return useQuery({
    queryKey: chaves.vinculo(produto),
    queryFn: () => nagare<Vinculo>(produto, '/integration/product'),
    staleTime: 60_000,
  })
}

/** SR GJ 4.3: cria agora o quadro do produto (o mesmo que recebe as providencias). */
export function useCriarQuadroDoProduto() {
  const { produto, nomeProduto } = useNagare()
  const queryClient = useQueryClient()
  return useMutation({
    mutationFn: () =>
      nagare<Vinculo>(produto, '/integration/product/board', { metodo: 'POST', corpo: { produto_nome: nomeProduto } }),
    onSuccess: (vinculo) => {
      queryClient.setQueryData(chaves.vinculo(produto), vinculo)
      void queryClient.invalidateQueries({ queryKey: chaves.quadros(produto) })
      void queryClient.invalidateQueries({ queryKey: chaves.projetos(produto) })
    },
  })
}

export function useProjetos() {
  const produto = useNagare().produto
  return useQuery({
    queryKey: chaves.projetos(produto),
    queryFn: () => nagare<Lista<Projeto>>(produto, '/projects'),
    staleTime: 30_000,
  })
}

/** Os tipos de cartao do produto (PPLAT-312), arquivados inclusive. */
export function useTiposDeCartao() {
  const produto = useNagare().produto
  return useQuery({
    queryKey: chaves.tipos(produto),
    queryFn: () => nagare<TiposDeCartao>(produto, '/card-types'),
    staleTime: 60_000,
  })
}

/** Quem pode receber cartao no produto: as pessoas `nagare.*` da Pampufa (17/10/2026). */
export function usePessoas() {
  const produto = useNagare().produto
  return useQuery({
    queryKey: chaves.pessoas(produto),
    queryFn: () => nagare<Pessoas>(produto, '/integration/people'),
    staleTime: 60_000,
  })
}

/** Refaz o que um cartao mexido muda: as visoes do quadro, o cartao e os projetos. */
export function useRecarregarQuadro() {
  const produto = useNagare().produto
  const queryClient = useQueryClient()
  return (quadroId: string, cartaoId?: string) => {
    void queryClient.invalidateQueries({ queryKey: chaves.visoes(produto, quadroId) })
    void queryClient.invalidateQueries({ queryKey: chaves.quadro(produto, quadroId) })
    void queryClient.invalidateQueries({ queryKey: chaves.projetos(produto) })
    if (cartaoId) void queryClient.invalidateQueries({ queryKey: chaves.cartao(produto, cartaoId) })
  }
}

/**
 * Move um cartao: a tela ja mostra no destino (otimista) e desfaz se o servidor recusar
 * (WIP cheio, para tras, envelope lacrado...), com a mensagem na lingua da tela.
 */
export function useMover(quadroId: string) {
  const produto = useNagare().produto
  const queryClient = useQueryClient()
  const avisar = useAvisos()
  const { t } = useT()
  const recarregar = useRecarregarQuadro()
  return useMutation({
    // `criterios` (NGK-159, PE3): os criterios de saida que a pessoa marcou na confirmacao.
    mutationFn: ({ cartao, destino, devolucao, criterios }: { cartao: Cartao; destino: string; devolucao?: Devolucao; criterios?: string[] }) =>
      nagare<ResultadoMovimento>(produto, `/cards/${cartao.id}/move`, {
        metodo: 'POST',
        corpo: devolucao
          ? { to_column_id: destino, rework_category: devolucao.categoria, rework_reason: devolucao.motivo }
          : criterios
            ? { to_column_id: destino, policy_checked: criterios }
            : { to_column_id: destino },
      }),
    onMutate: async ({ cartao, destino }) => {
      await queryClient.cancelQueries({ queryKey: chaves.visoes(produto, quadroId) })
      const antes = queryClient.getQueriesData<VisaoQuadro>({ queryKey: chaves.visoes(produto, quadroId) })
      // A triagem do upstream (NGK-150) mora debaixo da mesma chave e nao tem `cards`: so mexe na visao.
      queryClient.setQueriesData<VisaoQuadro>({ queryKey: chaves.visoes(produto, quadroId) }, (visao) =>
        visao?.cards
          ? { ...visao, cards: visao.cards.map((c) => (c.id === cartao.id ? { ...c, column_id: destino } : c)) }
          : visao,
      )
      return { antes }
    },
    onError: (erro, _variaveis, contexto) => {
      for (const [chave, dados] of contexto?.antes ?? []) queryClient.setQueryData(chave, dados)
      avisar(mensagemDeErro(erro, t), 'erro')
    },
    onSuccess: (resultado, { cartao }) => {
      if (resultado.delivered) avisar(t('mover.entregue', { chave: cartao.key }), 'ok')
      else if (resultado.committed) avisar(t('mover.compromissado', { chave: cartao.key }), 'ok')
      if (resultado.is_rework) {
        const coluna = resultado.card.column_id
        const nome = queryClient
          .getQueriesData<VisaoQuadro>({ queryKey: chaves.visoes(produto, quadroId) })
          .flatMap(([, v]) => v?.columns ?? [])
          .find((c) => c.id === coluna)?.name
        avisar(t('devolver.feito', { chave: cartao.key, coluna: nome ?? '' }), 'ok')
      }
      // DV4 (NGK-132): o WIP so sinaliza; o movimento valeu e a tela conta qual limite passou.
      const estouros = resultado.wip_breaches ?? []
      for (const e of estouros) {
        const onde = e.scope === 'group' ? t('mover.passou_wip_grupo', { nome: e.name }) : e.scope === 'flow' ? t('mover.passou_wip_fluxo') : e.name
        avisar(t('mover.passou_wip', { chave: cartao.key, onde, atual: e.count, max: e.max }), 'info')
      }
      // NGK-159 (PE3): saiu sem marcar todos os criterios; valeu, e fica como excecao de politica.
      const semMarcar = resultado.policy_unmet ?? []
      if (semMarcar.length > 0) {
        const origem = queryClient
          .getQueriesData<VisaoQuadro>({ queryKey: chaves.visoes(produto, quadroId) })
          .flatMap(([, v]) => v?.columns ?? [])
          .find((c) => c.id === cartao.column_id)?.name
        avisar(t('politica.excecao_feita', { chave: cartao.key, coluna: origem ?? '', n: semMarcar.length }), 'info')
      }
      if (estouros.length === 0 && semMarcar.length === 0 && resultado.warnings.length > 0 && !resultado.is_rework) avisar(t('mover.com_aviso'), 'info')
    },
    onSettled: (_r, _e, { cartao }) => recarregar(quadroId, cartao.id),
  })
}

/**
 * Muda a ordem de um cartao na propria coluna (NGK-129): a tela ja mostra no lugar novo e
 * desfaz se o servidor recusar (o vizinho saiu da coluna, leitor...). Nao e movimento: nao ha
 * aviso de WIP nem de compromisso.
 */
export function useReordenar(quadroId: string) {
  const produto = useNagare().produto
  const queryClient = useQueryClient()
  const avisar = useAvisos()
  const { t } = useT()
  const recarregar = useRecarregarQuadro()
  return useMutation({
    mutationFn: ({ cartao, lugar }: { cartao: Cartao; lugar: LugarNaColuna }) =>
      nagare<ResultadoReordem>(produto, `/cards/${cartao.id}/reorder`, { metodo: 'POST', corpo: lugar }),
    onMutate: async ({ cartao, lugar }) => {
      await queryClient.cancelQueries({ queryKey: chaves.visoes(produto, quadroId) })
      const antes = queryClient.getQueriesData<VisaoQuadro>({ queryKey: chaves.visoes(produto, quadroId) })
      queryClient.setQueriesData<VisaoQuadro>({ queryKey: chaves.visoes(produto, quadroId) }, (visao) =>
        visao?.cards ? { ...visao, cards: aplicarLugar(visao.cards, cartao.id, lugar) } : visao,
      )
      return { antes }
    },
    onError: (erro, _variaveis, contexto) => {
      for (const [chave, dados] of contexto?.antes ?? []) queryClient.setQueryData(chave, dados)
      avisar(mensagemDeErro(erro, t), 'erro')
    },
    onSettled: (_r, _e, { cartao }) => recarregar(quadroId, cartao.id),
  })
}

/** Grava uma politica do quadro (WIP do fluxo, SLE, confirmar movimentos...). */
export function useAlterarQuadro(quadroId: string) {
  const produto = useNagare().produto
  const avisar = useAvisos()
  const { t } = useT()
  const recarregar = useRecarregarQuadro()
  return useMutation({
    mutationFn: (corpo: Partial<Quadro>) =>
      nagare<Quadro>(produto, `/boards/${encodeURIComponent(quadroId)}`, { metodo: 'PATCH', corpo }),
    onError: (erro) => avisar(mensagemDeErro(erro, t), 'erro'),
    onSuccess: () => recarregar(quadroId),
  })
}
