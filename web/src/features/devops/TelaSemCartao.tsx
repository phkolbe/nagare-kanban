/**
 * A tela Sem cartao (F2 DevOps, NGK-134, DVO-07; flag `devops_unlinked_work`): os PRs, branches
 * e deploys que nenhum cartao nomeia, o % do trabalho com cartao e o WIP real do quadro (os
 * cartoes em andamento mais os PRs abertos sem cartao, contra o limite declarado). Por item:
 * criar cartao (no Backlog do quadro de onde a tela foi aberta), ligar a um cartao pela chave ou
 * ignorar; o filtro Ignorados restaura. Rota `sem-cartao/<quadro>` (`no-card` no Nagare sozinho).
 */

import { useState } from 'react'
import { Link, Navigate, useNavigate, useParams } from 'react-router-dom'
import { Aviso, Cabecalho, Carregando, ErroDeApi, Tag, Vazio } from '@pampufa/ui'

import { useNagare } from '../../app/contexto'
import type { ItemSemCartao, Quadro, TipoSemCartao } from '../../api/tipos'
import { useAvisos } from '../../componentes/Avisos'
import { CaixaDeLista } from '../../componentes/CaixaDeLista'
import { Obrigatorio, conferirObrigatorios } from '../../componentes/Obrigatorio'
import { Janela } from '../../componentes/Sobreposicao'
import { useT, type Chave } from '../../i18n'
import { itensDoTrocadorDeQuadro } from '../projetos/listas'
import { useQuadro, useQuadros, useVinculo } from '../quadro/consultas'
import { useAcaoSemCartao, useCaixaSemCartao } from './consultas'
import { chaveDoEstado, corDoEstado } from './entrega'
import { acoesDoItem, chaveDigitada, nomeDoItem, textoDaCobertura } from './ondeEspera'

const TIPOS: TipoSemCartao[] = ['pr', 'branch', 'deployment']

export function TelaSemCartao() {
  const { quadroId } = useParams()
  const quadros = useQuadros()
  const vinculo = useVinculo()
  const { t, eu } = useT()
  // Sem o cabecalho, a tela ainda tem o h1 (WCAG 2.4.6, NGK-168).
  if (eu?.flags.devops_unlinked_work !== true) {
    return (
      <>
        <h1 className="visualmente-oculto">{t('semcartao.kicker')}</h1>
        <Aviso tipo="alerta">{t('semcartao.flag_desligada')}</Aviso>
      </>
    )
  }
  if (quadroId) return <SemCartaoDoQuadro key={quadroId} quadroId={quadroId} />
  if (quadros.isPending || vinculo.isPending) return <Carregando texto={t('comum.carregando')} />
  if (quadros.isError) return <ErroDeApi erro={quadros.error} />
  const padrao = vinculo.data?.link?.board_id ?? quadros.data.items.find((q) => !q.archived)?.id
  return padrao ? <Navigate to={padrao} replace /> : <Aviso tipo="info">{t('quadro.sem_quadro')}</Aviso>
}

function SemCartaoDoQuadro({ quadroId }: { quadroId: string }) {
  const { t, eu, numero, dataHora } = useT()
  const { rota, rotaDoCartao } = useNagare()
  const navegar = useNavigate()
  const quadros = useQuadros()
  const quadro = useQuadro(quadroId)
  const [ignorados, setIgnorados] = useState(false)
  const caixa = useCaixaSemCartao(quadroId, ignorados)
  const acao = useAcaoSemCartao<ItemSemCartao>(quadroId)
  const avisar = useAvisos()
  const [criar, setCriar] = useState<ItemSemCartao | null>(null)
  const [ligar, setLigar] = useState<ItemSemCartao | null>(null)
  const podeAgir = Boolean(eu?.capabilities.manage_cards)

  if (quadro.isPending) return <Carregando texto={t('comum.carregando')} />
  if (quadro.isError) return <ErroDeApi erro={quadro.error} />
  const q = quadro.data
  const d = caixa.data

  const ignorar = (item: ItemSemCartao) =>
    acao.mutate({ caminho: `/unlinked-work/${encodeURIComponent(item.id)}/ignore` }, { onSuccess: () => avisar(t('semcartao.ignorado'), 'ok') })
  const restaurar = (item: ItemSemCartao) =>
    acao.mutate({ caminho: `/unlinked-work/${encodeURIComponent(item.id)}/restore` }, { onSuccess: () => avisar(t('semcartao.restaurado'), 'ok') })

  return (
    <div className="ng-sem-cartao-tela">
      <Cabecalho
        kicker={t('semcartao.kicker')}
        titulo={q.name}
        descricao={d ? t('semcartao.descricao', { dias: d.days }) : undefined}
        acoes={
          <>
            <Link className="btn sm ghost" to={rota(`quadro/${quadroId}`)}>
              {t('semcartao.voltar')}
            </Link>
            <CaixaDeLista
              compacto
              rotulo={t('quadro.trocar')}
              itens={itensDoTrocadorDeQuadro(quadros.data?.items ?? [], t('quadro.so_leitura'))}
              valor={quadroId}
              aoMudar={(id) => navegar(rota(`sem-cartao/${id}`))}
            />
          </>
        }
      />

      {caixa.isPending ? (
        <Carregando texto={t('comum.carregando')} />
      ) : caixa.isError ? (
        <ErroDeApi erro={caixa.error} />
      ) : (
        d && (
          <>
            <section className="ng-indicadores" aria-label={t('semcartao.kicker')}>
              <div className="ng-indicador principal">
                <div className="ng-indicador-rotulo">{t('semcartao.cobertura')}</div>
                <div className="ng-indicador-valor">{textoDaCobertura(d.coverage, numero)}</div>
                <div className="mini">{t('semcartao.cobertura_detalhe', { com: numero(d.coverage.with_card), total: numero(d.coverage.total) })}</div>
              </div>
              {d.wip && (
                <div className={`ng-indicador principal${d.wip.over ? ' ng-wip-acima' : ''}`}>
                  <div className="ng-indicador-rotulo">
                    {t('semcartao.wip_real')}
                    {d.wip.over && <Tag cor="vermelho">{t('semcartao.wip_acima')}</Tag>}
                  </div>
                  <div className="ng-indicador-valor">
                    {numero(d.wip.real)}
                    <span className="ng-indicador-unidade">
                      {d.wip.declared != null ? t('semcartao.wip_declarado', { n: numero(d.wip.declared) }) : t('semcartao.wip_sem_limite')}
                    </span>
                  </div>
                  <div className="mini">
                    {t('semcartao.wip_detalhe', { cartoes: numero(d.wip.cards_in_progress), prs: numero(d.wip.open_prs_without_card) })}
                  </div>
                </div>
              )}
              <div className="ng-indicador">
                <div className="ng-indicador-rotulo">{t('semcartao.por_tipo')}</div>
                <div className="ng-sem-cartao-tipos">
                  {TIPOS.map((tipo) => (
                    <span key={tipo}>
                      <b>{numero(d.by_kind[tipo] ?? 0)}</b> {t(`semcartao.tipo.${tipo}` as Chave)}
                    </span>
                  ))}
                </div>
              </div>
            </section>

            <section className="card">
              <div className="ng-barra">
                <div className="abas ng-abas-mini" role="group" aria-label={t('semcartao.filtro')}>
                  <button type="button" aria-pressed={!ignorados} onClick={() => setIgnorados(false)}>
                    {t('semcartao.pendentes', { n: numero(d.pending) })}
                  </button>
                  <button type="button" aria-pressed={ignorados} onClick={() => setIgnorados(true)}>
                    {t('semcartao.ignorados')}
                  </button>
                </div>
              </div>
              {d.items.length === 0 ? (
                ignorados ? (
                  <Vazio titulo={t('semcartao.vazio_ignorados')} />
                ) : (
                  <Vazio titulo={t('semcartao.vazio')}>{t('semcartao.vazio_dica', { dias: d.days })}</Vazio>
                )
              ) : (
                <div className="tabela-rolagem">
                  <table className="ng-tabela">
                    <thead>
                      <tr>
                        <th>{t('semcartao.col.tipo')}</th>
                        <th>{t('semcartao.col.item')}</th>
                        <th>{t('semcartao.col.estado')}</th>
                        <th>{t('semcartao.col.quem')}</th>
                        <th>{t('semcartao.col.ultimo')}</th>
                        <th>{t('semcartao.col.eventos')}</th>
                        <th aria-label={t('estrutura.acoes')} />
                      </tr>
                    </thead>
                    <tbody>
                      {d.items.map((item) => {
                        const estado = item.state ? chaveDoEstado(item.state) : null
                        const acoes = acoesDoItem(item)
                        return (
                          <tr key={item.id}>
                            <td>{t(`semcartao.tipo.${item.kind}` as Chave)}</td>
                            <td>
                              {item.url ? (
                                <a href={item.url} target="_blank" rel="noreferrer">
                                  {nomeDoItem(item)}
                                </a>
                              ) : (
                                nomeDoItem(item)
                              )}
                              <div className="mini">
                                {[item.repository, item.title ? item.external_id : null].filter(Boolean).join(' · ')}
                                {item.card_key && (
                                  <>
                                    {' → '}
                                    <Link to={rotaDoCartao(item.card_key)}>{item.card_key}</Link>
                                  </>
                                )}
                                {item.resolution === 'ignored' && item.resolved_at && ` ${t('semcartao.ignorado_em', { quando: dataHora(item.resolved_at) })}`}
                              </div>
                            </td>
                            <td>
                              {item.state && <Tag cor={corDoEstado(item.state)}>{estado ? t(estado) : item.state}</Tag>}
                              {item.environment && <Tag>{item.environment}</Tag>}
                            </td>
                            <td className="mini">{item.actor ?? '—'}</td>
                            <td className="mini">{dataHora(item.last_event_at)}</td>
                            <td className="mini">{numero(item.events)}</td>
                            <td>
                              {podeAgir && acoes.length > 0 && (
                                <div className="acoes">
                                  {acoes.includes('criar') && (
                                    <button type="button" className="link" disabled={acao.isPending || q.read_only} aria-label={t('a11y.acao_de', { acao: t('semcartao.criar_cartao'), nome: nomeDoItem(item) })} onClick={() => setCriar(item)}>
                                      {t('semcartao.criar_cartao')}
                                    </button>
                                  )}
                                  {acoes.includes('ligar') && (
                                    <button type="button" className="link" disabled={acao.isPending} aria-label={t('a11y.acao_de', { acao: t('semcartao.ligar'), nome: nomeDoItem(item) })} onClick={() => setLigar(item)}>
                                      {t('semcartao.ligar')}
                                    </button>
                                  )}
                                  {acoes.includes('ignorar') && (
                                    <button type="button" className="link" disabled={acao.isPending} title={t('semcartao.ignorar_dica')} aria-label={t('a11y.acao_de', { acao: t('semcartao.ignorar'), nome: nomeDoItem(item) })} onClick={() => ignorar(item)}>
                                      {t('semcartao.ignorar')}
                                    </button>
                                  )}
                                  {acoes.includes('restaurar') && (
                                    <button type="button" className="link" disabled={acao.isPending} aria-label={t('a11y.acao_de', { acao: t('semcartao.restaurar'), nome: nomeDoItem(item) })} onClick={() => restaurar(item)}>
                                      {t('semcartao.restaurar')}
                                    </button>
                                  )}
                                </div>
                              )}
                            </td>
                          </tr>
                        )
                      })}
                    </tbody>
                  </table>
                </div>
              )}
            </section>
          </>
        )
      )}
      {criar && <CriarCartao item={criar} quadro={q} fechar={() => setCriar(null)} />}
      {ligar && <LigarCartao item={ligar} quadroId={quadroId} fechar={() => setLigar(null)} />}
    </div>
  )
}

/** Cria o cartao no Backlog (a primeira coluna) do quadro de onde a tela foi aberta. */
function CriarCartao({ item, quadro, fechar }: { item: ItemSemCartao; quadro: Quadro; fechar: () => void }) {
  const { t } = useT()
  const avisar = useAvisos()
  const acao = useAcaoSemCartao<{ item: ItemSemCartao; card: { key?: string } }>(quadro.id)
  const [titulo, setTitulo] = useState(nomeDoItem(item))
  return (
    <Janela
      titulo={t('semcartao.criar_titulo', { quadro: quadro.name })}
      fechar={fechar}
      largura={480}
      rodape={
        <>
          <button className="btn" type="submit" form="form-criar-sem-cartao" disabled={acao.isPending}>
            {t('semcartao.criar')}
          </button>
          <button className="btn ghost" type="button" onClick={fechar}>
            {t('comum.cancelar')}
          </button>
        </>
      }
    >
      <form
        id="form-criar-sem-cartao"
        noValidate
        onSubmit={(e) => {
          e.preventDefault()
          if (!conferirObrigatorios(e.currentTarget) || !titulo.trim()) return
          acao.mutate(
            { caminho: `/unlinked-work/${encodeURIComponent(item.id)}/card`, corpo: { board_id: quadro.id, title: titulo.trim() } },
            {
              onSuccess: (r) => {
                avisar(t('semcartao.criado', { chave: r.item.card_key ?? r.card.key ?? '' }), 'ok')
                fechar()
              },
            },
          )
        }}
      >
        <label className="campo">
          <span>
            {t('semcartao.titulo_do_cartao')}
            <Obrigatorio />
          </span>
          <input value={titulo} maxLength={500} required autoFocus onChange={(e) => setTitulo(e.target.value)} />
        </label>
        <p className="mini">{t('semcartao.criar_dica')}</p>
      </form>
    </Janela>
  )
}

/** Liga o item a um cartao existente pela chave; os eventos do item vao junto. */
function LigarCartao({ item, quadroId, fechar }: { item: ItemSemCartao; quadroId: string; fechar: () => void }) {
  const { t } = useT()
  const avisar = useAvisos()
  const acao = useAcaoSemCartao<{ item: ItemSemCartao; events: number }>(quadroId)
  const [chave, setChave] = useState('')
  return (
    <Janela
      titulo={t('semcartao.ligar_titulo', { item: nomeDoItem(item) })}
      fechar={fechar}
      largura={460}
      rodape={
        <>
          <button className="btn" type="submit" form="form-ligar-sem-cartao" disabled={acao.isPending}>
            {t('semcartao.ligar_botao')}
          </button>
          <button className="btn ghost" type="button" onClick={fechar}>
            {t('comum.cancelar')}
          </button>
        </>
      }
    >
      <form
        id="form-ligar-sem-cartao"
        noValidate
        onSubmit={(e) => {
          e.preventDefault()
          const lida = chaveDigitada(chave)
          if (!conferirObrigatorios(e.currentTarget) || !lida) return
          acao.mutate(
            { caminho: `/unlinked-work/${encodeURIComponent(item.id)}/link`, corpo: { card_key: lida } },
            {
              onSuccess: (r) => {
                avisar(t('semcartao.ligado', { chave: r.item.card_key ?? lida, n: r.events ?? 0 }), 'ok')
                fechar()
              },
            },
          )
        }}
      >
        <label className="campo">
          <span>
            {t('semcartao.chave')}
            <Obrigatorio />
          </span>
          <input className="mono" value={chave} maxLength={40} required autoFocus onChange={(e) => setChave(e.target.value)} />
        </label>
        <p className="mini">{t('semcartao.chave_dica')}</p>
      </form>
    </Janela>
  )
}
