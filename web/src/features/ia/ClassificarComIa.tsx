/**
 * NGK-192: a IA sugere o tipo do cartao, a classe de servico e se a demanda e de falha, de valor
 * ou de manutencao; a pessoa aceita com um clique (IA9). Mostra so o que muda.
 */

import { useMutation } from '@tanstack/react-query'
import { Aviso } from '@pampufa/ui'

import { useNagare } from '../../app/contexto'
import type { ClasseServico } from '../../api/tipos'
import { mensagemDeErro, useT, type Chave } from '../../i18n'
import { rotuloDoTipo } from '../cartao/tiposDeCartao'
import { useTiposDeCartao } from '../quadro/consultas'
import { BotaoIa, MarcaIa } from './comum'
import { postIa } from './ia'

export interface Classificacao {
  value_area: string | null
  service_class: ClasseServico | null
  demand_type: 'value' | 'failure' | 'maintenance' | null
}

interface RespostaClassificar {
  suggestion: Classificacao
  reason: string
  ai: { model: string }
}

const CAMPOS = ['value_area', 'service_class', 'demand_type'] as const

export function ClassificarComIa({
  quadroId,
  cartaoId,
  titulo,
  descricao,
  atual,
  podeAplicar = true,
  aoAplicar,
}: {
  quadroId: string
  cartaoId?: string
  titulo?: string
  descricao?: string | null
  /** A classificacao de agora: a sugestao mostra so o que muda. */
  atual: Classificacao
  podeAplicar?: boolean
  aoAplicar: (mudancas: Partial<Classificacao>) => void
}) {
  const { t } = useT()
  const produto = useNagare().produto
  const tipos = useTiposDeCartao()
  const classificar = useMutation({
    mutationFn: () =>
      postIa<RespostaClassificar>(
        produto,
        '/ai/classify',
        cartaoId ? { card_id: cartaoId } : { board_id: quadroId, title: titulo ?? '', description: descricao ?? null },
      ),
  })
  const r = classificar.data
  const mudancas: Partial<Classificacao> = {}
  if (r) {
    for (const campo of CAMPOS) {
      const valor = r.suggestion[campo]
      if (valor && valor !== atual[campo]) Object.assign(mudancas, { [campo]: valor })
    }
  }
  const rotulo = (campo: (typeof CAMPOS)[number], valor: string) =>
    campo === 'value_area'
      ? rotuloDoTipo(valor, tipos.data?.items, t)
      : t(`${campo === 'service_class' ? 'classe' : 'tipo_demanda'}.${valor}` as Chave)
  const nomeDoCampo = { value_area: 'cartao.campo.area', service_class: 'cartao.campo.classe', demand_type: 'cartao.campo.tipo' } as const

  return (
    <>
      <BotaoIa onClick={() => classificar.mutate()} ocupado={classificar.isPending} desabilitado={!cartaoId && (titulo ?? '').trim().length < 3}>
        {t('ia.classificar.botao')}
      </BotaoIa>
      {classificar.isError && <Aviso tipo="erro">{mensagemDeErro(classificar.error, t)}</Aviso>}
      {r && (
        <section className="ng-ia-bloco" aria-label={t('ia.funcao.classify')}>
          <MarcaIa modelo={r.ai.model} />
          {Object.keys(mudancas).length === 0 ? (
            <p>{t('ia.classificar.igual')}</p>
          ) : (
            <ul>
              {CAMPOS.filter((c) => mudancas[c]).map((c) => (
                <li key={c}>
                  {t(nomeDoCampo[c])}: {atual[c] ? `${rotulo(c, atual[c] as string)} → ` : ''}
                  <strong>{rotulo(c, mudancas[c] as string)}</strong>
                </li>
              ))}
            </ul>
          )}
          {r.reason && <p className="mini">{r.reason}</p>}
          <div className="ng-ia-acoes">
            {podeAplicar && Object.keys(mudancas).length > 0 && (
              <button
                className="btn"
                type="button"
                onClick={() => {
                  aoAplicar(mudancas)
                  classificar.reset()
                }}
              >
                {t('ia.classificar.aceitar')}
              </button>
            )}
            <button className="btn ghost" type="button" onClick={() => classificar.reset()}>
              {t('ia.descartar')}
            </button>
          </div>
        </section>
      )}
    </>
  )
}
