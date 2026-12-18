/**
 * NGK-191: cartoes parecidos e possiveis duplicados (abertos e entregues), e a resposta a "ja
 * fizemos algo assim?". So leitura: vai sem clique de confirmacao, marcado como feito pela IA.
 */

import { useMutation } from '@tanstack/react-query'
import { Link } from 'react-router-dom'
import { Aviso, Tag } from '@pampufa/ui'

import { useNagare } from '../../app/contexto'
import { mensagemDeErro, useT } from '../../i18n'
import { BotaoIa, MarcaIa } from './comum'
import { postIa } from './ia'

export interface Parecido {
  id: string
  key: string
  title: string
  board_name: string
  column_name: string
  delivered: boolean
  kind: 'duplicate' | 'similar'
  reason: string
}

export interface RespostaParecidos {
  matches: Parecido[]
  answer: string | null
  searched: number
  ai: { model: string } | null
}

/** A chamada, para o novo cartao conferir duplicados ao criar. */
export function useParecidos(quadroId: string, cartaoId?: string) {
  const produto = useNagare().produto
  return useMutation({
    mutationFn: (texto?: { titulo: string; descricao?: string | null }) =>
      postIa<RespostaParecidos>(
        produto,
        '/ai/similar',
        cartaoId ? { card_id: cartaoId } : { board_id: quadroId, title: texto?.titulo ?? '', description: texto?.descricao ?? null },
      ),
  })
}

/** A lista do que a IA achou. */
export function ListaDeParecidos({ resposta }: { resposta: RespostaParecidos }) {
  const { t } = useT()
  const { rotaDoCartao } = useNagare()
  if (resposta.matches.length === 0) {
    return (
      <section className="ng-ia-bloco" aria-label={t('ia.funcao.similar')}>
        {resposta.ai && <MarcaIa modelo={resposta.ai.model} />}
        <p>{resposta.answer || t('ia.parecidos.nada')}</p>
      </section>
    )
  }
  return (
    <section className="ng-ia-bloco" aria-label={t('ia.funcao.similar')}>
      {resposta.ai && <MarcaIa modelo={resposta.ai.model} />}
      {resposta.answer && <p>{resposta.answer}</p>}
      <ul className="ng-ia-parecidos">
        {resposta.matches.map((m) => (
          <li key={m.id}>
            <Tag cor={m.kind === 'duplicate' ? 'amarelo' : 'azul'}>{t(`ia.parecidos.${m.kind}`)}</Tag>{' '}
            <Link to={rotaDoCartao(m.key)} target="_blank" rel="noreferrer">
              {m.key}
            </Link>{' '}
            {m.title}{' '}
            <span className="mini">
              · {m.board_name} › {m.column_name}
              {m.delivered ? ` · ${t('ia.parecidos.entregue')}` : ''}
            </span>
            {m.reason && <div className="mini">{m.reason}</div>}
          </li>
        ))}
      </ul>
    </section>
  )
}

export function ParecidosComIa({
  quadroId,
  cartaoId,
  titulo,
  descricao,
}: {
  quadroId: string
  cartaoId?: string
  titulo?: string
  descricao?: string | null
}) {
  const { t } = useT()
  const buscar = useParecidos(quadroId, cartaoId)
  return (
    <>
      <BotaoIa
        onClick={() => buscar.mutate({ titulo: titulo ?? '', descricao })}
        ocupado={buscar.isPending}
        desabilitado={!cartaoId && (titulo ?? '').trim().length < 3}
      >
        {t('ia.parecidos.botao')}
      </BotaoIa>
      {buscar.isError && <Aviso tipo="erro">{mensagemDeErro(buscar.error, t)}</Aviso>}
      {buscar.data && <ListaDeParecidos resposta={buscar.data} />}
    </>
  )
}
