/**
 * A aba "IA" do cartao: as funcoes da IA sobre um cartao, uma secao por funcao ligada (PS3: so
 * aparece com a IA ligada, e cada secao so com a sua funcao). Proposta so vale com o clique de
 * quem pode editar o cartao (IA9); o historico do cartao conta que a IA ajudou.
 */

import type { CartaoDetalhe } from '../../api/tipos'
import { useT } from '../../i18n'
import { useAcaoNoCartao } from '../cartao/acoes'
import { ClassificarComIa } from './ClassificarComIa'
import { EscreverComIa } from './EscreverComIa'
import { ParecidosComIa } from './ParecidosComIa'
import { useIa, type FuncaoIa } from './ia'

/** As funcoes que moram na aba do cartao. */
export const FUNCOES_DO_CARTAO: FuncaoIa[] = ['write_card', 'classify', 'similar']

export function AbaIa({ cartao, editavel }: { cartao: CartaoDetalhe; editavel: boolean }) {
  const { t } = useT()
  const ia = useIa()
  const acao = useAcaoNoCartao<CartaoDetalhe>(cartao, 'ia.aplicado')

  return (
    <div className="ng-ia-painel">
      <p className="mini">{t('ia.aba.intro', { restam: String(ia.estado?.remaining_today ?? 0) })}</p>
      {ia.liga('write_card') && editavel && (
        <section className="ng-ia-secao" aria-labelledby="ia-sec-escrever">
          <h3 id="ia-sec-escrever" className="ng-subtitulo">
            {t('ia.funcao.write_card')}
          </h3>
          <EscreverComIa
            quadroId={cartao.board_id}
            cartaoId={cartao.id}
            rotuloUsar="ia.aplicar"
            aoUsar={(p) =>
              acao.mutate({
                caminho: `/cards/${cartao.id}`,
                metodo: 'PATCH',
                corpo: { title: p.title, description: p.description || null, ai_assist: 'write_card' },
              })
            }
          />
        </section>
      )}
      {ia.liga('classify') && editavel && (
        <section className="ng-ia-secao" aria-labelledby="ia-sec-classificar">
          <h3 id="ia-sec-classificar" className="ng-subtitulo">
            {t('ia.funcao.classify')}
          </h3>
          <div className="ng-ia-acoes">
            <ClassificarComIa
              quadroId={cartao.board_id}
              cartaoId={cartao.id}
              atual={{ value_area: cartao.value_area, service_class: cartao.service_class, demand_type: cartao.demand_type }}
              aoAplicar={(m) => acao.mutate({ caminho: `/cards/${cartao.id}`, metodo: 'PATCH', corpo: { ...m, ai_assist: 'classify' } })}
            />
          </div>
        </section>
      )}
      {ia.liga('similar') && (
        <section className="ng-ia-secao" aria-labelledby="ia-sec-parecidos">
          <h3 id="ia-sec-parecidos" className="ng-subtitulo">
            {t('ia.funcao.similar')}
          </h3>
          <div className="ng-ia-acoes">
            <ParecidosComIa quadroId={cartao.board_id} cartaoId={cartao.id} />
          </div>
        </section>
      )}
    </div>
  )
}
