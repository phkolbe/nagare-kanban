/**
 * NGK-190: escrever o cartao com IA. A pessoa cola o pedido (e-mail, mensagem, anotacoes) e a IA
 * propoe titulo, descricao com criterios de aceite, tipo, classe e tamanho. Nada se grava sozinho
 * (IA9): a proposta aparece marcada como feita pela IA e so vale quando a pessoa clica em usar.
 * Num cartao que ja existe, o texto e opcional e a IA reescreve o que o cartao ja diz.
 */

import { useState } from 'react'
import { useMutation } from '@tanstack/react-query'
import { Aviso } from '@pampufa/ui'

import { useNagare } from '../../app/contexto'
import type { ClasseServico } from '../../api/tipos'
import { mensagemDeErro, useT, type Chave } from '../../i18n'
import { rotuloDoTipo } from '../cartao/tiposDeCartao'
import { useTiposDeCartao } from '../quadro/consultas'
import { BotaoIa, MarcaIa } from './comum'
import { postIa } from './ia'

export interface PropostaCartao {
  title: string
  description: string
  value_area: string | null
  service_class: ClasseServico
  demand_type: 'value' | 'failure' | 'maintenance'
  size: string | null
  tags: string[]
}

interface RespostaEscrever {
  proposal: PropostaCartao
  questions: string[]
  ai: { model: string; at: string }
}

export function EscreverComIa({
  quadroId,
  cartaoId,
  aberto: abertoInicial = false,
  rotuloUsar,
  aoUsar,
}: {
  quadroId: string
  /** Reescrever este cartao em vez de escrever um novo. */
  cartaoId?: string
  aberto?: boolean
  rotuloUsar: Chave
  aoUsar: (proposta: PropostaCartao) => void
}) {
  const { t } = useT()
  const produto = useNagare().produto
  const tipos = useTiposDeCartao()
  const [aberto, setAberto] = useState(abertoInicial)
  const [texto, setTexto] = useState('')
  const escrever = useMutation({
    mutationFn: () =>
      postIa<RespostaEscrever>(produto, '/ai/write-card', cartaoId ? { card_id: cartaoId, text: texto } : { board_id: quadroId, text: texto }),
  })
  const resposta = escrever.data
  const podePedir = cartaoId ? true : texto.trim().length >= 3

  if (!aberto) {
    return <BotaoIa onClick={() => setAberto(true)}>{t(cartaoId ? 'ia.escrever.reescrever' : 'ia.escrever.abrir')}</BotaoIa>
  }
  return (
    <div className="ng-ia-painel">
      <label className="campo">
        <span>{t(cartaoId ? 'ia.escrever.o_que_mudar' : 'ia.escrever.cole')}</span>
        <textarea rows={cartaoId ? 3 : 6} value={texto} maxLength={20000} onChange={(e) => setTexto(e.target.value)} />
      </label>
      <div className="ng-ia-acoes">
        <BotaoIa onClick={() => escrever.mutate()} ocupado={escrever.isPending} desabilitado={!podePedir}>
          {t('ia.escrever.escrever')}
        </BotaoIa>
        <button className="btn ghost" type="button" onClick={() => (escrever.reset(), setAberto(false))}>
          {t('comum.cancelar')}
        </button>
      </div>
      {escrever.isError && <Aviso tipo="erro">{mensagemDeErro(escrever.error, t)}</Aviso>}
      {resposta && (
        <section className="ng-ia-bloco" aria-label={t('ia.escrever.proposta')}>
          <MarcaIa modelo={resposta.ai.model} />
          <h4>{resposta.proposal.title}</h4>
          <div className="ng-ia-texto">{resposta.proposal.description}</div>
          <p className="mini">
            {[
              resposta.proposal.value_area ? rotuloDoTipo(resposta.proposal.value_area, tipos.data?.items, t) : null,
              t(`classe.${resposta.proposal.service_class}` as Chave),
              t(`tipo_demanda.${resposta.proposal.demand_type}` as Chave),
              resposta.proposal.size ? `${t('cartao.campo.tamanho')} ${resposta.proposal.size.toUpperCase()}` : null,
            ]
              .filter(Boolean)
              .join(' · ')}
          </p>
          {resposta.questions.length > 0 && (
            <>
              <strong>{t('ia.escrever.falta_saber')}</strong>
              <ul>
                {resposta.questions.map((q) => (
                  <li key={q}>{q}</li>
                ))}
              </ul>
            </>
          )}
          <div className="ng-ia-acoes">
            <button
              className="btn"
              type="button"
              onClick={() => {
                aoUsar(resposta.proposal)
                escrever.reset()
                setAberto(false)
              }}
            >
              {t(rotuloUsar)}
            </button>
            <button className="btn ghost" type="button" onClick={() => escrever.reset()}>
              {t('ia.descartar')}
            </button>
          </div>
        </section>
      )}
    </div>
  )
}
