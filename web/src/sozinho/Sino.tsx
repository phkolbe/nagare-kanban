/**
 * O sino do Nagare sozinho (24/11/2026, decisao R23 do plano de Reports): os avisos da pessoa,
 * com o mesmo icone e o mesmo jeito do sino da Pampufa (classes `sino`, `contador`,
 * `sino-lista`). Cada novo tipo de aviso entra por pedido.
 *
 * NGK-130 (R43-R45 do Paulo, 30/11/2026): o sino mostra so os nao lidos; ler ou marcar como
 * lido (um ou todos) tira o aviso da lista. "Ver lidos" mostra os lidos guardados (o servidor
 * apaga o lido 30 dias depois da leitura), o lido mais recente primeiro; e so consulta.
 * As duas listas vem de 10 em 10, com "Ver mais".
 */

import { useEffect, useRef, useState } from 'react'
import { Link } from 'react-router-dom'
import { useInfiniteQuery, useMutation, useQueryClient } from '@tanstack/react-query'
import { Icone } from '@pampufa/ui'

import { PRODUTO_SOZINHO } from '../app/contexto'
import { nagare } from '../api/nagare'
import { useT } from '../i18n'
import { usePopoverPeloTeclado } from '../componentes/popoverPeloTeclado'

export interface AvisoDoSino {
  id: string
  product_id: string
  kind: string
  title: string
  body: string | null
  link: string | null
  created_at: string
  read_at: string | null
}

/** Uma pagina de `GET /notifications`: `unread` e `unread_by_kind` contam todos os nao lidos. */
export interface PaginaDoSino {
  items: AvisoDoSino[]
  total: number
  has_more: boolean
  unread: number
  unread_by_kind?: Record<string, number>
}

export type EstadoDoSino = 'unread' | 'read'

export const CHAVE_SINO = ['nagare', 'sino'] as const
export const AVISOS_POR_PAGINA = 10

/** O endereco de uma pagina do sino (os nao lidos ou os lidos). */
export function enderecoDoSino(estado: EstadoDoSino, offset: number): string {
  return `/notifications?state=${estado}&limit=${AVISOS_POR_PAGINA}&offset=${offset}`
}

/** A proxima pagina comeca depois de tudo o que ja veio; sem mais, `undefined`. */
export function proximaPaginaDoSino(ultima: PaginaDoSino, todas: PaginaDoSino[]): number | undefined {
  return ultima.has_more ? todas.reduce((soma, p) => soma + p.items.length, 0) : undefined
}

function useListaDoSino(estado: EstadoDoSino, ligada = true) {
  return useInfiniteQuery({
    queryKey: [...CHAVE_SINO, estado],
    queryFn: ({ pageParam }) => nagare<PaginaDoSino>(PRODUTO_SOZINHO, enderecoDoSino(estado, pageParam)),
    initialPageParam: 0,
    getNextPageParam: proximaPaginaDoSino,
    enabled: ligada,
    staleTime: estado === 'unread' ? 60_000 : 0,
    refetchInterval: estado === 'unread' ? 120_000 : false,
  })
}

/** Os avisos nao lidos da pessoa; o Shell tambem le daqui o contador do item Reports. */
export function useAvisosDoSino() {
  return useListaDoSino('unread')
}

/** Quantos avisos de relatorio ainda nao foram lidos (o contador do item Reports do menu). */
export function relatoriosNaoLidos(porTipo: Record<string, number> | undefined): number {
  return Object.entries(porTipo ?? {}).reduce((soma, [tipo, n]) => (tipo.startsWith('report') ? soma + n : soma), 0)
}

export function Sino() {
  const { t, dataHora } = useT()
  const queryClient = useQueryClient()
  const [aberto, setAberto] = useState(false)
  const [vendoLidos, setVendoLidos] = useState(false)
  const naoLidosQ = useAvisosDoSino()
  const lidosQ = useListaDoSino('read', aberto && vendoLidos)
  const ref = useRef<HTMLDivElement>(null)
  const fechar = () => {
    setAberto(false)
    setVendoLidos(false)
  }
  usePopoverPeloTeclado(aberto, fechar, ref)
  useEffect(() => {
    if (!aberto) return
    const clique = (e: MouseEvent) => {
      if (ref.current && !ref.current.contains(e.target as Node)) {
        setAberto(false)
        setVendoLidos(false)
      }
    }
    document.addEventListener('mousedown', clique)
    return () => document.removeEventListener('mousedown', clique)
  }, [aberto])

  const atualizar = () => queryClient.invalidateQueries({ queryKey: CHAVE_SINO })
  const lerUm = useMutation({
    mutationFn: (id: string) => nagare(PRODUTO_SOZINHO, `/notifications/${encodeURIComponent(id)}/read`, { metodo: 'POST' }),
    onSettled: atualizar,
  })
  const lerTodos = useMutation({
    mutationFn: () => nagare(PRODUTO_SOZINHO, '/notifications/read-all', { metodo: 'POST' }),
    onSettled: atualizar,
  })

  const naoLidos = naoLidosQ.data?.pages[0]?.unread ?? 0
  const lista = vendoLidos ? lidosQ : naoLidosQ
  const itens = (lista.data?.pages ?? []).flatMap((p) => p.items)
  return (
    <div className="ng-sino" ref={ref}>
      <button
        type="button"
        className="sino"
        aria-label={t('sino.rotulo', { quantos: naoLidos })}
        title={t('sino.titulo')}
        aria-haspopup="dialog"
        aria-expanded={aberto}
        onClick={() => (aberto ? fechar() : setAberto(true))}
      >
        <Icone nome="sino" />
        {naoLidos > 0 && <span className="contador">{naoLidos > 99 ? '99+' : naoLidos}</span>}
      </button>
      {aberto && (
        <div className="popover sino-lista" role="dialog" aria-label={vendoLidos ? t('sino.titulo_lidos') : t('sino.titulo')}>
          <div className="popover-titulo">{vendoLidos ? t('sino.titulo_lidos') : t('sino.titulo')}</div>
          {itens.length === 0 ? (
            <p className="mini" style={{ padding: '6px 14px 12px' }}>
              {lista.isLoading ? (
                <>
                  <span aria-hidden="true">…</span>
                  <span className="visualmente-oculto">{t('comum.carregando')}</span>
                </>
              ) : vendoLidos ? (
                t('sino.lidos_vazio')
              ) : (
                t('sino.vazio')
              )}
            </p>
          ) : (
            <ul>
              {itens.map((a) => (
                <li key={a.id} className={vendoLidos ? 'lido' : undefined}>
                  <div className="ng-sino-aviso">
                    {a.link ? (
                      <Link
                        to={a.link}
                        onClick={() => {
                          if (!a.read_at) lerUm.mutate(a.id)
                          fechar()
                        }}
                      >
                        {a.title}
                      </Link>
                    ) : (
                      <span>{a.title}</span>
                    )}
                    <div className="mini">
                      {a.body ? `${a.body} · ` : ''}
                      {dataHora(a.created_at)}
                      {a.read_at ? ` · ${t('sino.lido_em', { quando: dataHora(a.read_at) })}` : ''}
                    </div>
                  </div>
                  {!vendoLidos && (
                    <button
                      type="button"
                      className="ng-sino-ler"
                      title={t('sino.marcar_um')}
                      aria-label={`${t('sino.marcar_um')}: ${a.title}`}
                      disabled={lerUm.isPending && lerUm.variables === a.id}
                      onClick={(e) => {
                        // O aviso lido sai da lista: o foco vai ao proximo (ou ao anterior, ou ao rodape) (NGK-168).
                        const li = e.currentTarget.closest('li')
                        const vizinho = (li?.nextElementSibling ?? li?.previousElementSibling)?.querySelector<HTMLElement>('.ng-sino-ler')
                        const rodape = e.currentTarget.closest('.sino-lista')?.querySelector<HTMLElement>('.ng-sino-pe button:last-child')
                        lerUm.mutate(a.id, { onSettled: () => (vizinho ?? rodape)?.focus() })
                      }}
                    >
                      <Icone nome="check" />
                    </button>
                  )}
                </li>
              ))}
            </ul>
          )}
          {lista.hasNextPage && (
            <div className="ng-sino-mais">
              <button type="button" className="btn sm ghost" disabled={lista.isFetchingNextPage} onClick={() => lista.fetchNextPage()}>
                {t('sino.ver_mais')}
              </button>
            </div>
          )}
          <div className="popover-pe ng-sino-pe">
            {vendoLidos ? (
              <button type="button" className="btn sm ghost" onClick={() => setVendoLidos(false)}>
                {t('sino.voltar')}
              </button>
            ) : (
              <>
                {naoLidos > 0 && (
                  <button
                    type="button"
                    className="btn sm ghost"
                    onClick={(e) => {
                      // O botao some quando nao sobra aviso: o foco vai ao "ver lidos" (NGK-168).
                      const rodape = e.currentTarget.closest('.sino-lista')?.querySelector<HTMLElement>('.ng-sino-pe button:last-child')
                      lerTodos.mutate(undefined, { onSettled: () => rodape?.focus() })
                    }}
                  >
                    {t('sino.marcar_todos')}
                  </button>
                )}
                <button type="button" className="btn sm ghost" onClick={() => setVendoLidos(true)}>
                  {t('sino.ver_lidos')}
                </button>
              </>
            )}
          </div>
        </div>
      )}
    </div>
  )
}
