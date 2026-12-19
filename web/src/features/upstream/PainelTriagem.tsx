/**
 * O painel de Triagem (NGK-150, UP3): as opcoes do upstream em ordem de CD3 (custo do atraso ÷
 * duracao), para a reuniao de reposicao. Le so; o custo do atraso se informa no cartao.
 */

import { Carregando, ErroDeApi, Vazio } from '@pampufa/ui'

import { TAMANHOS } from '../../api/tipos'
import { Gaveta } from '../../componentes/Sobreposicao'
import { useT } from '../../i18n'
import { textoDoCd3 } from './CustoNoCartao'
import { useTriagem, type OpcaoDaTriagem } from './consultas'

export function PainelTriagem({
  quadroId,
  fechar,
  abrirCartao,
}: {
  quadroId: string
  fechar: () => void
  abrirCartao: (id: string) => void
}) {
  const { t, numero } = useT()
  const triagem = useTriagem(quadroId)
  const dinheiro = triagem.data?.mode === 'money'
  const linha = (item: OpcaoDaTriagem) => (
    <tr key={item.id}>
      <td className="num">{item.rank ?? '—'}</td>
      <td>
        <button type="button" className="link" onClick={() => abrirCartao(item.id)}>
          <b>{item.key}</b> {item.title}
        </button>
      </td>
      <td>{item.column_name}</td>
      <td className="num">{item.size ? item.size.toUpperCase() : '—'}</td>
      <td className="num">{item.cod === null ? '—' : numero(item.cod, dinheiro ? 2 : 0)}</td>
      <td className="num">{item.duration_days === null ? '—' : numero(item.duration_days, 1)}</td>
      <td className="num">
        {item.cd3 === null ? (
          <span className="mini">{item.missing === 'size' ? t('custo.falta_tamanho_curto') : t('custo.falta_custo_curto')}</span>
        ) : (
          <b>{textoDoCd3(item.cd3, numero)}</b>
        )}
      </td>
    </tr>
  )
  return (
    <Gaveta titulo={t('triagem.titulo')} fechar={fechar}>
      <div className="ng-triagem">
        <h2>{t('triagem.titulo')}</h2>
        <p className="mini">{t(dinheiro ? 'triagem.descricao_dinheiro' : 'triagem.descricao_escala')}</p>
        {triagem.isPending ? (
          <Carregando texto={t('comum.carregando')} />
        ) : triagem.isError ? (
          <ErroDeApi erro={triagem.error} />
        ) : triagem.data.items.length === 0 ? (
          <Vazio titulo={t('triagem.vazio')} />
        ) : (
          <>
            <div className="tabela-rolagem">
              <table className="ng-tabela">
                <caption className="visualmente-oculto">{t('triagem.titulo')}</caption>
                <thead>
                  <tr>
                    <th scope="col">#</th>
                    <th scope="col">{t('triagem.col.cartao')}</th>
                    <th scope="col">{t('triagem.col.coluna')}</th>
                    <th scope="col">{t('triagem.col.tamanho')}</th>
                    <th scope="col">{t(dinheiro ? 'triagem.col.custo_dinheiro' : 'triagem.col.custo_pontos')}</th>
                    <th scope="col">{t('triagem.col.duracao')}</th>
                    <th scope="col">CD3</th>
                  </tr>
                </thead>
                <tbody>{triagem.data.items.map(linha)}</tbody>
              </table>
            </div>
            <p className="mini">
              {t('triagem.duracoes')}{' '}
              {TAMANHOS.map((x) => {
                const d = triagem.data.durations[x]
                return t(d.source === 'history' ? 'triagem.duracao_historico' : 'triagem.duracao_tabela', {
                  tamanho: x.toUpperCase(),
                  dias: numero(d.days, 1),
                  n: d.sample,
                })
              }).join(' · ')}
            </p>
          </>
        )}
      </div>
    </Gaveta>
  )
}
