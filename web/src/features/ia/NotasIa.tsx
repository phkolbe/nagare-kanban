/**
 * As notas da IA que ficam (IA9): o resumo do cartao (NGK-195), o refinamento (NGK-197), o
 * resumo da semana (NGK-194), as causas dos bloqueios (NGK-196) e os alertas do fluxo
 * (NGK-198). Toda nota mostra a marca da IA, o modelo, quando e quem pediu (ou "automatico").
 */

import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { Aviso, Tag } from '@pampufa/ui'
import { Link } from 'react-router-dom'

import { useNagare } from '../../app/contexto'
import { nagare } from '../../api/nagare'
import { mensagemDeErro, useT } from '../../i18n'
import { BotaoIa, MarcaIa } from './comum'
import { chavesIa, postIa, type FuncaoIa, type NotaIa } from './ia'

export interface CartaoCitado {
  id: string
  key: string
  title: string
  note?: string
}

/** As notas de uma funcao num quadro ou num cartao, da mais nova para a mais antiga. */
export function useNotas(funcao: FuncaoIa, alvo: { quadroId?: string; cartaoId?: string }, limite = 10) {
  const { produto } = useNagare()
  const chave = alvo.cartaoId ? `cartao:${alvo.cartaoId}` : `quadro:${alvo.quadroId}`
  return useQuery({
    queryKey: chavesIa.notas(produto, chave, funcao),
    queryFn: () => {
      const busca = new URLSearchParams({ function: funcao, limit: String(limite) })
      if (alvo.cartaoId) busca.set('card_id', alvo.cartaoId)
      else if (alvo.quadroId) busca.set('board_id', alvo.quadroId)
      return nagare<{ items: NotaIa[] }>(produto, `/ai/notes?${busca}`)
    },
  })
}

/** Pede uma nota nova e atualiza a lista. */
export function useNovaNota<T = NotaIa>(funcao: FuncaoIa, alvo: { quadroId?: string; cartaoId?: string }, caminho: string) {
  const { produto } = useNagare()
  const cliente = useQueryClient()
  const chave = alvo.cartaoId ? `cartao:${alvo.cartaoId}` : `quadro:${alvo.quadroId}`
  return useMutation({
    mutationFn: (corpo: unknown = {}) => postIa<T>(produto, caminho, corpo),
    onSuccess: () => {
      void cliente.invalidateQueries({ queryKey: chavesIa.notas(produto, chave, funcao) })
      void cliente.invalidateQueries({ queryKey: chavesIa.estado(produto) })
    },
  })
}

/** "Feito pela IA · modelo · quando · por Fulano" (ou "automatico"). */
export function CabecaDaNota({ nota }: { nota: NotaIa }) {
  const { t } = useT()
  return (
    <div className="ng-ia-sugestoes">
      <MarcaIa modelo={nota.model} quando={nota.created_at} />
      <span className="mini">{nota.automatic ? t('ia.nota.automatica') : t('ia.nota.por', { nome: nota.created_by_name ?? '—' })}</span>
    </div>
  )
}

/** Uma lista de cartoes citados pela IA, cada um com o link e o comentario dela. */
export function CartoesCitados({ cartoes }: { cartoes: CartaoCitado[] }) {
  const { rotaDoCartao } = useNagare()
  if (cartoes.length === 0) return null
  return (
    <ul>
      {cartoes.map((c) => (
        <li key={c.key}>
          <Link to={rotaDoCartao(c.key)}>{c.key}</Link> {c.title}
          {c.note ? ` — ${c.note}` : ''}
        </li>
      ))}
    </ul>
  )
}

function Lista({ titulo, itens }: { titulo: string; itens: string[] }) {
  if (itens.length === 0) return null
  return (
    <>
      <h4>{titulo}</h4>
      <ul>
        {itens.map((x) => (
          <li key={x}>{x}</li>
        ))}
      </ul>
    </>
  )
}

/** NGK-195: em que pe esta, o que foi decidido e o que falta. */
export function ResumoDoCartao({ cartaoId }: { cartaoId: string }) {
  const { t } = useT()
  const notas = useNotas('card_summary', { cartaoId }, 1)
  const resumir = useNovaNota('card_summary', { cartaoId }, `/ai/cards/${cartaoId}/summary`)
  const nota = notas.data?.items[0]
  const d = (nota?.data ?? {}) as { where_it_stands?: string; decided?: string[]; missing?: string[] }
  return (
    <>
      <div className="ng-ia-acoes">
        <BotaoIa onClick={() => resumir.mutate({})} ocupado={resumir.isPending}>
          {nota ? t('ia.resumo.atualizar') : t('ia.resumo.botao')}
        </BotaoIa>
      </div>
      {resumir.isError && <Aviso tipo="erro">{mensagemDeErro(resumir.error, t)}</Aviso>}
      {nota && (
        <section className="ng-ia-bloco" aria-label={t('ia.funcao.card_summary')}>
          <CabecaDaNota nota={nota} />
          {d.where_it_stands && <p className="ng-ia-texto">{d.where_it_stands}</p>}
          <Lista titulo={t('ia.resumo.decidido')} itens={d.decided ?? []} />
          <Lista titulo={t('ia.resumo.falta')} itens={d.missing ?? []} />
        </section>
      )}
    </>
  )
}

interface DadosRefino {
  questions?: string[]
  missing?: string[]
  size?: string | null
  current_size?: string | null
  ready?: boolean
}

/** NGK-197: perguntas abertas, o que falta e o tamanho; o tamanho so muda com o clique. */
export function RefinoDoCartao({
  cartaoId,
  quadroId,
  tamanhoAtual,
  editavel,
  aoUsarTamanho,
}: {
  cartaoId: string
  quadroId: string
  tamanhoAtual: string | null
  editavel: boolean
  aoUsarTamanho: (tamanho: string) => void
}) {
  const { t } = useT()
  const notas = useNotas('refinement', { cartaoId }, 1)
  const refinar = useNovaNota('refinement', { cartaoId }, `/ai/boards/${quadroId}/refinement`)
  const nota = notas.data?.items[0]
  return (
    <>
      {editavel && (
        <div className="ng-ia-acoes">
          <BotaoIa onClick={() => refinar.mutate({ card_id: cartaoId })} ocupado={refinar.isPending}>
            {nota ? t('ia.refino.atualizar') : t('ia.refino.botao')}
          </BotaoIa>
        </div>
      )}
      {refinar.isError && <Aviso tipo="erro">{mensagemDeErro(refinar.error, t)}</Aviso>}
      {nota && <NotaDeRefino nota={nota} tamanhoAtual={tamanhoAtual} podeAplicar={editavel} aoUsarTamanho={aoUsarTamanho} />}
    </>
  )
}

export function NotaDeRefino({
  nota,
  tamanhoAtual,
  podeAplicar,
  aoUsarTamanho,
  comCartao,
}: {
  nota: NotaIa
  tamanhoAtual?: string | null
  podeAplicar?: boolean
  aoUsarTamanho?: (tamanho: string) => void
  comCartao?: CartaoCitado
}) {
  const { t } = useT()
  const { rotaDoCartao } = useNagare()
  const d = nota.data as DadosRefino
  const atual = tamanhoAtual === undefined ? (d.current_size ?? null) : tamanhoAtual
  return (
    <section className="ng-ia-bloco" aria-label={comCartao ? comCartao.key : t('ia.funcao.refinement')}>
      {comCartao && (
        <h4>
          <Link to={rotaDoCartao(comCartao.key)}>{comCartao.key}</Link> {comCartao.title}
        </h4>
      )}
      <CabecaDaNota nota={nota} />
      <div className="ng-ia-sugestoes">
        <Tag cor={d.ready ? 'verde' : 'amarelo'}>{d.ready ? t('ia.refino.pronto') : t('ia.refino.nao_pronto')}</Tag>
        {d.size && (
          <span>
            {t('ia.refino.tamanho')}: {atual ? `${atual.toUpperCase()} → ` : ''}
            <strong>{d.size.toUpperCase()}</strong>
          </span>
        )}
        {podeAplicar && aoUsarTamanho && d.size && d.size !== atual && (
          <button className="btn sm" type="button" onClick={() => aoUsarTamanho(d.size as string)}>
            {t('ia.refino.usar_tamanho', { tamanho: d.size.toUpperCase() })}
          </button>
        )}
      </div>
      <Lista titulo={t('ia.refino.perguntas')} itens={d.questions ?? []} />
      <Lista titulo={t('ia.refino.falta')} itens={d.missing ?? []} />
    </section>
  )
}
