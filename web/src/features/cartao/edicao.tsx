/**
 * O modo edicao do cartao (NGK-209, decisoes-nagare §30, ED1–ED6, 19/12/2026).
 *
 * - ED1: a aba Detalhes abre so para leitura (as caixas cinza travadas de sempre), com Editar em
 *   cima (junto de Mover) e no rodape fixo da gaveta. Editando, o rodape mostra Salvar e Cancelar.
 *   Nada e gravado ate Salvar, que manda so o que mudou num PATCH so; Cancelar volta ao que estava.
 * - ED2: sair com alteracao nao salva (o X, o Esc, o clique fora da gaveta, outra aba do cartao,
 *   Mover, Arquivar, um link, fechar ou recarregar a pagina) pergunta Salvar, Descartar ou
 *   Continuar editando. Fechar ou recarregar a pagina so tem a pergunta do proprio navegador.
 * - ED3: vale para a aba Detalhes e os campos personalizados; comentarios, tarefas, bloqueios e
 *   horas seguem gravando pelos proprios botoes.
 *
 * O cartao que chega do servidor enquanto se edita (o quadro confere a versao a cada ~10 s) segue
 * aparecendo nos campos que a pessoa nao mexeu: o rascunho guarda so o que ela mudou.
 */

import { useCallback, useEffect, useRef, useState, type MouseEvent as EventoDoMouse, type RefObject } from 'react'
import { useQueryClient } from '@tanstack/react-query'

import { useNagare } from '../../app/contexto'
import { chaves } from '../../api/nagare'
import type { CartaoDetalhe } from '../../api/tipos'
import { anunciar } from '../../componentes/anunciar'
import { Janela } from '../../componentes/Sobreposicao'
import { useT } from '../../i18n'
import { useAcaoNoCartao } from './acoes'
import { IconeDoCartao } from './IconeDoCartao'

/** O que a aba Detalhes muda no cartao. */
export type CamposDoCartao = Partial<
  Pick<
    CartaoDetalhe,
    | 'title'
    | 'description'
    | 'project_id'
    | 'service_class'
    | 'assignee_id'
    | 'requester'
    | 'size'
    | 'value_area'
    | 'demand_type'
    | 'due_date'
    | 'tags'
    | 'custom_fields'
    | 'release_note'
    | 'case_id'
    | 'case_label'
    | 'client_id'
    | 'client_name'
    | 'cod_value'
    | 'cod_urgency'
    | 'cod_weekly'
  >
>

const igual = (a: unknown, b: unknown) => JSON.stringify(a ?? null) === JSON.stringify(b ?? null)

/** So os campos do rascunho que ficaram diferentes do cartao (o prazo compara so a data). */
export function soAlterados(cartao: CartaoDetalhe, rascunho: CamposDoCartao): CamposDoCartao {
  const original = cartao as unknown as Record<string, unknown>
  return Object.fromEntries(
    Object.entries(rascunho).filter(([campo, valor]) => {
      const antes = campo === 'due_date' && typeof original[campo] === 'string' ? (original[campo] as string).slice(0, 10) : original[campo]
      return !igual(valor, antes)
    }),
  ) as CamposDoCartao
}

export interface EdicaoDoCartao {
  editando: boolean
  /** Ha alteracao que ainda nao foi salva. */
  alterado: boolean
  salvando: boolean
  /** O cartao com o rascunho por cima: e o que os campos mostram. */
  visivel: CartaoDetalhe
  /** Salvar foi tentado com o titulo vazio. */
  tituloFaltando: boolean
  /** Muda a cada entrada e saida da edicao: os campos remontam com o valor certo. */
  rodada: number
  editar: () => void
  mudar: (campos: CamposDoCartao) => void
  cancelar: () => void
  salvar: () => Promise<boolean>
  /** Faz `continuar` ja, ou depois da pergunta quando ha alteracao nao salva (ED2). */
  sair: (continuar: () => void) => void
  /** Para o `onClickCapture` de uma area com botoes e links que levam para fora da edicao. */
  guardarClique: (e: EventoDoMouse<HTMLElement>) => void
  /** O que espera a resposta da pergunta (`null`: sem pergunta aberta). */
  pendente: (() => void) | null
  responder: (resposta: 'salvar' | 'descartar' | 'continuar') => void
  /** O botao Editar do rodape, que recebe o foco ao salvar ou cancelar (NGK-168). */
  refEditar: RefObject<HTMLButtonElement>
}

export function useEdicaoDoCartao(cartao: CartaoDetalhe): EdicaoDoCartao {
  const { t } = useT()
  const produto = useNagare().produto
  const queryClient = useQueryClient()
  const acao = useAcaoNoCartao<CartaoDetalhe>(cartao)
  const [editando, setEditando] = useState(false)
  const [rascunho, setRascunho] = useState<CamposDoCartao>({})
  const [tituloFaltando, setTituloFaltando] = useState(false)
  const [rodada, setRodada] = useState(0)
  const [pendente, setPendente] = useState<(() => void) | null>(null)
  const refEditar = useRef<HTMLButtonElement>(null)
  // Um clique que a pergunta segurou e esta sendo refeito: passa direto.
  const liberado = useRef(false)
  const focarEditar = useRef(false)

  const alterados = soAlterados(cartao, rascunho)
  const alterado = editando && Object.keys(alterados).length > 0

  // Outro cartao na mesma tela: comeca do zero.
  useEffect(() => {
    setEditando(false)
    setRascunho({})
    setTituloFaltando(false)
    setPendente(null)
  }, [cartao.id])

  // Fora da edicao o foco volta ao Editar do rodape: o Salvar ou o Cancelar que tinham o foco sumiram.
  useEffect(() => {
    if (!editando && focarEditar.current) {
      focarEditar.current = false
      refEditar.current?.focus()
    }
  }, [editando])

  const terminar = useCallback(() => {
    focarEditar.current = true
    setEditando(false)
    setRascunho({})
    setTituloFaltando(false)
    setRodada((r) => r + 1)
  }, [])

  const editar = useCallback(() => {
    setRascunho({})
    setTituloFaltando(false)
    setRodada((r) => r + 1)
    setEditando(true)
    anunciar(t('a11y.editando'))
  }, [t])

  const mudar = useCallback((campos: CamposDoCartao) => {
    setRascunho((antes) => ({ ...antes, ...campos }))
    if ('title' in campos && campos.title) setTituloFaltando(false)
  }, [])

  const cancelar = useCallback(() => {
    terminar()
    anunciar(t('a11y.edicao_cancelada'))
  }, [terminar, t])

  const salvar = useCallback(async (): Promise<boolean> => {
    if ('title' in alterados && !alterados.title) {
      setTituloFaltando(true)
      anunciar(t('edicao.titulo_obrigatorio'))
      return false
    }
    if (Object.keys(alterados).length === 0) {
      terminar()
      return true
    }
    try {
      const atualizado = await acao.mutateAsync({ caminho: `/cards/${cartao.id}`, metodo: 'PATCH', corpo: alterados })
      queryClient.setQueryData<CartaoDetalhe>(chaves.cartao(produto, cartao.id), (antes) => (antes ? { ...antes, ...atualizado } : antes))
      terminar()
      // Gravou tudo de uma vez: o leitor de tela ouve (WCAG 4.1.3, NGK-168).
      anunciar(t('a11y.salvo'))
      return true
    } catch {
      // O aviso do erro ja aparece pelo `useAcaoNoCartao`; o rascunho fica para tentar de novo.
      return false
    }
  }, [alterados, acao, cartao.id, produto, queryClient, terminar, t])

  const sair = useCallback(
    (continuar: () => void) => {
      if (alterado) {
        setPendente(() => continuar)
        return
      }
      if (editando) {
        setEditando(false)
        setRascunho({})
        setTituloFaltando(false)
        setRodada((r) => r + 1)
      }
      continuar()
    },
    [alterado, editando],
  )

  /** Refaz o clique que a pergunta segurou, deixando-o passar pelas guardas. */
  const refazer = (alvo: HTMLElement) => () => {
    liberado.current = true
    try {
      alvo.click()
    } finally {
      liberado.current = false
    }
  }

  const guardarClique = (e: EventoDoMouse<HTMLElement>) => {
    if (!alterado || liberado.current) return
    const alvo = (e.target as Element).closest<HTMLElement>('button:not([disabled]), a[href]')
    if (!alvo || !e.currentTarget.contains(alvo)) return
    e.preventDefault()
    e.stopPropagation()
    setPendente(() => refazer(alvo))
  }

  // ED2: um link em qualquer lugar da tela (abrir em pagina, voltar ao quadro, o menu) e fechar ou
  // recarregar a pagina tambem perguntam enquanto ha alteracao nao salva.
  useEffect(() => {
    if (!alterado) return
    const noLink = (e: MouseEvent) => {
      if (liberado.current || e.button !== 0 || e.ctrlKey || e.metaKey || e.shiftKey || e.altKey) return
      const link = (e.target as Element | null)?.closest?.<HTMLAnchorElement>('a[href]')
      if (!link || link.target === '_blank' || link.closest('[data-pergunta-edicao]')) return
      e.preventDefault()
      e.stopPropagation()
      setPendente(() => refazer(link))
    }
    const antesDeSair = (e: BeforeUnloadEvent) => {
      e.preventDefault()
      // Navegadores antigos so perguntam com o `returnValue` preenchido.
      e.returnValue = ''
    }
    document.addEventListener('click', noLink, true)
    window.addEventListener('beforeunload', antesDeSair)
    return () => {
      document.removeEventListener('click', noLink, true)
      window.removeEventListener('beforeunload', antesDeSair)
    }
  }, [alterado])

  const responder = (resposta: 'salvar' | 'descartar' | 'continuar') => {
    const continuar = pendente
    setPendente(null)
    if (resposta === 'continuar' || !continuar) return
    if (resposta === 'descartar') {
      terminar()
      focarEditar.current = false
      continuar()
      return
    }
    void salvar().then((ok) => {
      if (ok) {
        focarEditar.current = false
        continuar()
      }
    })
  }

  return {
    editando,
    alterado,
    salvando: acao.isPending,
    visivel: editando ? ({ ...cartao, ...rascunho } as CartaoDetalhe) : cartao,
    tituloFaltando,
    rodada,
    editar,
    mudar,
    cancelar,
    salvar,
    sair,
    guardarClique,
    pendente,
    responder,
    refEditar,
  }
}

/** A pergunta ao sair com alteracao nao salva (ED2). O Esc e o X sao "Continuar editando". */
export function PerguntaAoSair({ edicao }: { edicao: EdicaoDoCartao }) {
  const { t } = useT()
  if (!edicao.pendente) return null
  return (
    <Janela
      titulo={t('edicao.pergunta_titulo')}
      fechar={() => edicao.responder('continuar')}
      largura={440}
      rodape={
        <div className="ng-pergunta-edicao" data-pergunta-edicao="">
          <button type="button" className="btn" autoFocus disabled={edicao.salvando} onClick={() => edicao.responder('salvar')}>
            {t('comum.salvar')}
          </button>
          <button type="button" className="btn sec" onClick={() => edicao.responder('descartar')}>
            {t('edicao.descartar')}
          </button>
          <button type="button" className="btn ghost" onClick={() => edicao.responder('continuar')}>
            {t('edicao.continuar')}
          </button>
        </div>
      }
    >
      <p>{t('edicao.pergunta_texto')}</p>
    </Janela>
  )
}

/** O rodape fixo da aba Detalhes (ED1): Editar, ou Salvar e Cancelar. */
export function RodapeDaEdicao({ edicao }: { edicao: EdicaoDoCartao }) {
  const { t } = useT()
  return (
    <div className="ng-rodape-edicao">
      {edicao.editando ? (
        <>
          <button type="button" className="btn" disabled={edicao.salvando} onClick={() => void edicao.salvar()}>
            {edicao.salvando ? t('edicao.salvando') : t('comum.salvar')}
          </button>
          <button type="button" className="btn ghost" disabled={edicao.salvando} onClick={edicao.cancelar}>
            {t('comum.cancelar')}
          </button>
          {edicao.alterado && <span className="mini ng-rodape-edicao-aviso">{t('edicao.nao_salvo')}</span>}
        </>
      ) : (
        <button type="button" className="btn sec" ref={edicao.refEditar} onClick={edicao.editar}>
          <IconeDoCartao nome="editar" />
          {t('comum.editar')}
        </button>
      )}
    </div>
  )
}
