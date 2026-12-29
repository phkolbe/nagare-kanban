import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'

import { useNagare } from '../../app/contexto'
import { consulta, nagare } from '../../api/nagare'
import { useT } from '../../i18n'
import { portfolioLigado, type CartaoNaFila, type HistoriaDoProjeto, type Portfolio } from './regras'

export const chavesDoPortfolio = {
  tudo: (produto: string) => ['nagare', produto, 'portfolio'] as const,
  situacao: (produto: string) => ['nagare', produto, 'portfolio', 'situacao'] as const,
  fases: (produto: string) => ['nagare', produto, 'portfolio', 'fases'] as const,
  historia: (produto: string, id: string) => ['nagare', produto, 'portfolio', 'historia', id] as const,
  fila: (produto: string, projeto: string, quantos: number) => ['nagare', produto, 'portfolio', 'fila', projeto, quantos] as const,
  colunas: (produto: string, quadro: string) => ['nagare', produto, 'portfolio', 'colunas', quadro] as const,
}

export function usePortfolioLigado(): boolean {
  return portfolioLigado(useT().eu?.flags)
}

/** Se o plano oferece o portfolio e se esta pessoa pode ligar (pergunta so no Nagare sozinho). */
export function useSituacaoDoPortfolio(perguntar: boolean) {
  const produto = useNagare().produto
  return useQuery({
    queryKey: chavesDoPortfolio.situacao(produto),
    queryFn: () => nagare<{ available: boolean; enabled: boolean; can_switch: boolean }>(produto, '/portfolio/status'),
    enabled: perguntar,
    staleTime: 60_000,
  })
}

export function usePortfolio() {
  const produto = useNagare().produto
  const ligado = usePortfolioLigado()
  return useQuery({
    queryKey: chavesDoPortfolio.fases(produto),
    queryFn: () => nagare<Portfolio>(produto, '/portfolio'),
    enabled: ligado,
    staleTime: 15_000,
  })
}

/** O portfolio nas telas de Projetos: nada quando desligado, nem o que ficou guardado de antes. */
export function usePortfolioNosProjetos(): Portfolio | undefined {
  const ligado = usePortfolioLigado()
  const { data } = usePortfolio()
  return ligado ? data : undefined
}

export function useHistoria(projetoId: string) {
  const produto = useNagare().produto
  return useQuery({
    queryKey: chavesDoPortfolio.historia(produto, projetoId),
    queryFn: () => nagare<HistoriaDoProjeto>(produto, `/projects/${encodeURIComponent(projetoId)}/phase-history`),
  })
}

export interface Fila {
  items: CartaoNaFila[]
  total: number
  has_more: boolean
  marked_columns: number
}

export function useFila(projetoId: string, quantos: number) {
  const produto = useNagare().produto
  return useQuery({
    queryKey: chavesDoPortfolio.fila(produto, projetoId, quantos),
    queryFn: () => nagare<Fila>(produto, `/portfolio/waiting${consulta({ project_id: projetoId, limit: quantos })}`),
    placeholderData: (anterior) => anterior,
    staleTime: 15_000,
  })
}

/** Grava no portfolio e refaz o que as telas mostram (projetos, quadros em espera, fases). */
export function useGravarNoPortfolio<T = unknown>(depois?: (resposta: T) => void) {
  const produto = useNagare().produto
  const queryClient = useQueryClient()
  return useMutation({
    mutationFn: ({ caminho, metodo, corpo }: { caminho: string; metodo: 'POST' | 'PUT' | 'PATCH'; corpo: unknown }) =>
      nagare<T>(produto, caminho, { metodo, corpo }),
    onSuccess: async (resposta) => {
      await queryClient.invalidateQueries({ queryKey: ['nagare', produto] })
      depois?.(resposta)
    },
  })
}
