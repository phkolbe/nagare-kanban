/**
 * Comentarios do cartao (Ctrl/Cmd+Enter envia). Os da integracao (resolvido na origem) tambem.
 *
 * Mencao (NGK-126, R29): nos quadros do Nagare sozinho, digitar `@` abre a lista das pessoas
 * (setas, Enter ou Tab escolhem, Esc fecha); a escolhida entra como `@Nome` e recebe o aviso no
 * sino. As mencoes aparecem destacadas nos comentarios.
 */

import { useEffect, useId, useMemo, useRef, useState } from 'react'

import { PRODUTO_SOZINHO, useNagare } from '../../app/contexto'
import type { CartaoDetalhe } from '../../api/tipos'
import { anunciar } from '../../componentes/anunciar'
import { useT } from '../../i18n'
import { alvoDoLink, partesComLinks } from '../../sozinho/suite'
import { usePessoas } from '../quadro/consultas'
import { useAcaoNoCartao } from './acoes'
import {
  consultaDeMencao,
  inserirMencao,
  mencoesNoTexto,
  partesComMencoes,
  sugestoes,
  type Mencionavel,
} from './mencoes'

export function AbaComentarios({ cartao, podeComentar }: { cartao: CartaoDetalhe; podeComentar: boolean }) {
  const { t, dataHora } = useT()
  const { modo, produto } = useNagare()
  const pessoas = usePessoas()
  const [texto, setTexto] = useState('')
  const [cursor, setCursor] = useState(0)
  const [escolhidas, setEscolhidas] = useState<Mencionavel[]>([])
  const [destaque, setDestaque] = useState(0)
  const [fechada, setFechada] = useState(false)
  const campo = useRef<HTMLTextAreaElement>(null)
  const acao = useAcaoNoCartao(cartao)

  const todas: Mencionavel[] = useMemo(
    () =>
      (pessoas.data?.people ?? [])
        // O simulador nao e uma pessoa lendo o quadro: o servidor nunca o avisa.
        .filter((p) => p.name && !p.roles.includes('simulator'))
        .map((p) => ({ id: p.id, name: p.name })),
    [pessoas.data],
  )
  // A mencao so avisa nos quadros do Nagare sozinho (R27); la fora a lista nem abre.
  const mencionaAqui = produto === PRODUTO_SOZINHO && todas.length > 0
  const consulta = mencionaAqui && !fechada ? consultaDeMencao(texto, cursor) : null
  const lista = consulta ? sugestoes(todas, consulta.termo) : []
  // O rotulo do campo e so o "Novo comentario" (o <label> envolve tambem a lista e a dica) e a
  // pessoa destacada pelas setas e lida pelo aria-activedescendant (WCAG 4.1.2, NGK-168).
  const idCampo = useId()
  const sugeridas = lista.length
  useEffect(() => {
    if (sugeridas > 0) anunciar(sugeridas === 1 ? t('a11y.sugestao') : t('a11y.sugestoes', { n: sugeridas }))
  }, [sugeridas, t])

  const escolher = (pessoa: Mencionavel) => {
    if (!consulta) return
    const novo = inserirMencao(texto, consulta.inicio, cursor, pessoa.name)
    setTexto(novo.texto)
    setCursor(novo.cursor)
    setEscolhidas((atual) => (atual.some((p) => p.id === pessoa.id) ? atual : [...atual, pessoa]))
    setDestaque(0)
    requestAnimationFrame(() => {
      campo.current?.focus()
      campo.current?.setSelectionRange(novo.cursor, novo.cursor)
    })
  }

  const enviar = () => {
    const corpo = texto.trim()
    if (!corpo) return
    acao.mutate(
      { caminho: `/cards/${cartao.id}/comments`, metodo: 'POST', corpo: { body: corpo, mentions: mencoesNoTexto(corpo, escolhidas) } },
      {
        onSuccess: () => {
          setTexto('')
          setEscolhidas([])
          anunciar(t('a11y.comentario_enviado'))
        },
      },
    )
  }
  const comentarios = [...cartao.comments].sort((a, b) => b.created_at.localeCompare(a.created_at))
  const nomes = todas.map((p) => p.name)
  return (
    <div>
      {podeComentar && !cartao.archived && (
        <form
          onSubmit={(e) => {
            e.preventDefault()
            enviar()
          }}
        >
          <label className="campo ng-campo-mencao">
            <span id={`${idCampo}-rotulo`}>{t('comentario.novo')}</span>
            <textarea
              ref={campo}
              aria-labelledby={`${idCampo}-rotulo`}
              aria-describedby={`${idCampo}-dica`}
              rows={3}
              value={texto}
              maxLength={8000}
              aria-autocomplete={mencionaAqui ? 'list' : undefined}
              aria-controls={lista.length > 0 ? 'ng-mencao-lista' : undefined}
              aria-activedescendant={lista.length > 0 ? `${idCampo}-pessoa-${Math.min(destaque, lista.length - 1)}` : undefined}
              onChange={(e) => {
                setTexto(e.target.value)
                setCursor(e.target.selectionStart ?? e.target.value.length)
                setFechada(false)
                setDestaque(0)
              }}
              onSelect={(e) => setCursor(e.currentTarget.selectionStart ?? 0)}
              onKeyDown={(e) => {
                if (lista.length > 0) {
                  if (e.key === 'ArrowDown' || e.key === 'ArrowUp') {
                    e.preventDefault()
                    const passo = e.key === 'ArrowDown' ? 1 : -1
                    setDestaque((d) => (d + passo + lista.length) % lista.length)
                    return
                  }
                  if (e.key === 'Enter' || e.key === 'Tab') {
                    if (!(e.ctrlKey || e.metaKey)) {
                      e.preventDefault()
                      escolher(lista[Math.min(destaque, lista.length - 1)]!)
                      return
                    }
                  }
                  if (e.key === 'Escape') {
                    e.preventDefault()
                    e.stopPropagation()
                    setFechada(true)
                    return
                  }
                }
                if (e.key === 'Enter' && (e.ctrlKey || e.metaKey)) {
                  e.preventDefault()
                  enviar()
                }
              }}
            />
            {lista.length > 0 && (
              <ul className="popover ng-mencao-lista" id="ng-mencao-lista" role="listbox" aria-label={t('comentario.mencionar')}>
                {lista.map((p, i) => (
                  <li
                    key={p.id}
                    id={`${idCampo}-pessoa-${i}`}
                    role="option"
                    aria-selected={i === destaque}
                    className={i === destaque ? 'ativo' : undefined}
                    onMouseDown={(e) => {
                      e.preventDefault()
                      escolher(p)
                    }}
                  >
                    {p.name}
                  </li>
                ))}
              </ul>
            )}
            <small className="mini" id={`${idCampo}-dica`}>
              {mencionaAqui ? t('comentario.atalho_mencao') : t('comentario.atalho')}
            </small>
          </label>
          <button className="btn sm" type="submit" disabled={!texto.trim() || acao.isPending}>
            {t('comentario.enviar')}
          </button>
        </form>
      )}
      {comentarios.length === 0 ? (
        <p className="mini">{t('comentario.nenhum')}</p>
      ) : (
        <ul className="ng-comentarios">
          {comentarios.map((c) => (
            <li key={c.id}>
              <div className="mini">
                <b>{c.author_name ?? t('comentario.sistema')}</b> · {dataHora(c.created_at)}
              </div>
              <p>
                {partesComMencoes(c.body, nomes).map((parte, i) =>
                  parte.mencao ? (
                    <span key={i} className="ng-mencao">
                      {parte.texto}
                    </span>
                  ) : modo === 'sozinho' ? (
                    // NGK-251: a decisao e o teste citados no comentario abrem com um clique.
                    partesComLinks(parte.texto).map((p, j) =>
                      p.url ? (
                        <a key={`${i}-${j}`} href={p.url} {...alvoDoLink(p.url)}>
                          {p.texto}
                        </a>
                      ) : (
                        p.texto
                      ),
                    )
                  ) : (
                    parte.texto
                  ),
                )}
              </p>
            </li>
          ))}
        </ul>
      )}
    </div>
  )
}
