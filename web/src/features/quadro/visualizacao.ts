/**
 * Como a pessoa ve o quadro (decisao de 18/10/2026): o formato das ferramentas (barra recolhivel
 * ou painel flutuante) e da pessoa, guardado no usuario do Nagare (`preferences.board_toolbar`,
 * vale em qualquer aparelho), assim como a marca da classe no cartao (`class_mark`, NGK-129); a barra aberta ou fechada e os cartoes compactos ficam neste
 * navegador; a tela cheia esconde tudo acima do minimapa (tecla `f`, `Esc` volta).
 */

import { useCallback, useEffect, useState } from 'react'
import { useMutation, useQueryClient } from '@tanstack/react-query'

import { useNagare } from '../../app/contexto'
import { chaves, nagare } from '../../api/nagare'
import type { Eu, FormatoFerramentas, MarcaDaClasse } from '../../api/tipos'
import { useT } from '../../i18n'

type Preferencias = NonNullable<Eu['preferences']>

/** Uma preferencia da tela que e da pessoa (`PATCH /auth/me`), valendo em qualquer aparelho. */
function usePreferencia<K extends keyof Preferencias>(
  chave: K,
  padrao: NonNullable<Preferencias[K]>,
): [NonNullable<Preferencias[K]>, (novo: NonNullable<Preferencias[K]>) => void] {
  const { eu } = useT()
  const { produto } = useNagare()
  const queryClient = useQueryClient()
  const valor = (eu?.preferences?.[chave] ?? padrao) as NonNullable<Preferencias[K]>
  const gravar = useMutation({
    mutationFn: (novo: NonNullable<Preferencias[K]>) =>
      nagare<Eu>(produto, '/auth/me', { metodo: 'PATCH', corpo: { preferences: { [chave]: novo } } }),
    onMutate: (novo) => {
      // Troca na hora; a resposta confirma (ou desfaz, se falhar).
      const antes = queryClient.getQueryData<Eu>(chaves.eu(produto))
      if (antes) {
        const preferencias = { board_toolbar: 'bar', ...antes.preferences, [chave]: novo } as Preferencias
        queryClient.setQueryData(chaves.eu(produto), { ...antes, preferences: preferencias })
      }
      return { antes }
    },
    onError: (_erro, _novo, contexto) => {
      if (contexto?.antes) queryClient.setQueryData(chaves.eu(produto), contexto.antes)
    },
    onSuccess: (atualizado) => {
      queryClient.setQueryData(chaves.eu(produto), atualizado)
      // A preferencia e da pessoa: vale nos outros produtos tambem.
      void queryClient.invalidateQueries({ predicate: (q) => q.queryKey[2] === 'eu' && q.queryKey[1] !== produto })
    },
  })
  return [valor, (novo) => gravar.mutate(novo)]
}

export function useFormatoFerramentas(): [FormatoFerramentas, (novo: FormatoFerramentas) => void] {
  return usePreferencia('board_toolbar', 'bar')
}

/** Selo ou icone da classe no cartao sem raias (NGK-129); o padrao e o selo. */
export function useMarcaDaClasse(): [MarcaDaClasse, (nova: MarcaDaClasse) => void] {
  return usePreferencia('class_mark', 'badge')
}

/** Os filtros salvos da lista livre de cartoes (REP-07, R39): a lista inteira de uma vez. */
export function useFiltrosSalvos(): [NonNullable<Preferencias['saved_card_lists']>, (novos: NonNullable<Preferencias['saved_card_lists']>) => void] {
  return usePreferencia('saved_card_lists', [])
}

/** NGK-142 (MT8): os paineis das Metricas fixados pela pessoa ("Meus paineis"), em qualquer aparelho. */
export function usePaineisFixados(): [string[], (novos: string[]) => void] {
  return usePreferencia('metrics_pins', [])
}

/** NGK-142: os assuntos das Metricas que a pessoa recolheu; na primeira vez, todos abertos. */
export function useAssuntosRecolhidos(): [string[], (novos: string[]) => void] {
  return usePreferencia('metrics_collapsed', [])
}

/** Um liga/desliga lembrado neste navegador. */
export function useLigadoNoNavegador(chave: string, padrao: boolean): [boolean, (valor: boolean) => void] {
  const [valor, setValor] = useState(() => {
    try {
      const guardado = window.localStorage.getItem(chave)
      return guardado === null ? padrao : guardado === '1'
    } catch {
      return padrao
    }
  })
  const trocar = useCallback(
    (novo: boolean) => {
      setValor(novo)
      try {
        window.localStorage.setItem(chave, novo ? '1' : '0')
      } catch {
        /* sem armazenamento: vale nesta pagina */
      }
    },
    [chave],
  )
  return [valor, trocar]
}

function digitando(alvo: EventTarget | null): boolean {
  const el = alvo as HTMLElement | null
  return Boolean(el && (el.isContentEditable || ['INPUT', 'TEXTAREA', 'SELECT'].includes(el.tagName)))
}

/**
 * Atalhos de tecla da visualizacao, fora de campos: `f` alterna a tela cheia, `v` as
 * ferramentas, `Esc` sai da tela cheia (sem fechar uma janela aberta por cima).
 */
export function useTeclasDaVisualizacao({ alternarTelaCheia, sairDaTelaCheia, alternarFerramentas }: {
  alternarTelaCheia: () => void
  sairDaTelaCheia: () => void
  alternarFerramentas: () => void
}) {
  useEffect(() => {
    const tecla = (e: KeyboardEvent) => {
      if (e.ctrlKey || e.metaKey || e.altKey || digitando(e.target)) return
      if (e.key === 'f') {
        e.preventDefault()
        alternarTelaCheia()
      } else if (e.key === 'v') {
        e.preventDefault()
        alternarFerramentas()
      } else if (e.key === 'Escape' && !document.querySelector('[role="dialog"]')) {
        sairDaTelaCheia()
      }
    }
    window.addEventListener('keydown', tecla)
    return () => window.removeEventListener('keydown', tecla)
  }, [alternarTelaCheia, sairDaTelaCheia, alternarFerramentas])
}

/** A tela cheia marca o documento (`html.ng-tela-cheia`); o CSS esconde o resto. */
export function useTelaCheia(): [boolean, (valor: boolean) => void] {
  const [cheia, setCheia] = useState(false)
  useEffect(() => {
    document.documentElement.classList.toggle('ng-tela-cheia', cheia)
    return () => document.documentElement.classList.remove('ng-tela-cheia')
  }, [cheia])
  return [cheia, setCheia]
}
