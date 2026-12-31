/**
 * A aba Entrega do cartao (F1 DevOps, NGK-133; flag `devops_events`): onde o cartao esta
 * implantado, os vinculos (PR, branch, commit, esteira, deploy...), as propostas abertas com
 * "Mover" e "Descartar" e a linha do tempo dos eventos. Sem dado nenhum, conta como ligar uma
 * integracao.
 *
 * F2 (NGK-134): com `devops_dev_feedback`, as secoes Esteira e Esperas; com `devops_dependencies`,
 * Depende de (ver `EntregaF2.tsx`). Elas aparecem mesmo sem dado de entrega.
 *
 * F4 (NGK-136): o incidente do cartao de falha com as mudancas recentes, os incidentes de que o
 * cartao e mudanca recente e o achado de seguranca com o prazo (ver `EntregaF4.tsx`).
 */

import { useState } from 'react'
import { Link } from 'react-router-dom'
import { Carregando, ErroDeApi, Tag } from '@pampufa/ui'

import { useNagare } from '../../app/contexto'
import type { CartaoDetalhe, Coluna, EventoDeEntrega, Quadro, TipoDeVinculo } from '../../api/tipos'
import { useT } from '../../i18n'
import { alvoDoLink } from '../../sozinho/suite'
import { usePedirProposta } from '../devops/AceitarProposta'
import { useDescartarProposta, useEntrega } from '../devops/consultas'
import {
  ambienteAtualDaAba,
  chaveDoEstado,
  chaveDoTipo,
  corDoEstado,
  entregaVazia,
  filtrarVinculos,
  linhaDoTempo,
  propostasAbertas,
  seloDaProposta,
  textoDoAmbiente,
  tiposPresentes,
} from '../devops/entrega'
import { SecaoDependencias, SecaoEsperas, SecaoEsteira } from './EntregaF2'
import { SecaoAchado, SecaoIncidente, SecaoMudancaDe } from './EntregaF4'

export function AbaEntrega({
  cartao,
  quadro,
  colunas,
  podeMover,
}: {
  cartao: CartaoDetalhe
  quadro: Quadro
  colunas: Coluna[]
  /** Tambem quem inclui, resolve e remove dependencias (F2). */
  podeMover: boolean
}) {
  const { t, idioma, dataHora, eu, numero } = useT()
  const { modo, rota } = useNagare()
  const entrega = useEntrega(cartao.id)
  const proposta = usePedirProposta(quadro.id, quadro, colunas)
  const descartar = useDescartarProposta(quadro.id)
  const [tipo, setTipo] = useState<TipoDeVinculo | ''>('')
  // F2 (NGK-134): as secoes novas, cada uma com a sua flag.
  const f2 = (
    <>
      {eu?.flags.devops_dev_feedback === true && (
        <>
          <SecaoEsteira cartao={cartao} />
          <SecaoEsperas cartao={cartao} />
        </>
      )}
      {eu?.flags.devops_dependencies === true && <SecaoDependencias cartao={cartao} editavel={podeMover} />}
    </>
  )

  if (entrega.isPending) return <Carregando texto={t('comum.carregando')} />
  if (entrega.isError) return <ErroDeApi erro={entrega.error} />
  const d = entrega.data

  if (entregaVazia(d)) {
    return (
      <div className="ng-entrega">
        <div className="ng-entrega-vazia ng-entrega-secao">
          <p className="mini">{t('entrega.vazio', { chave: cartao.key })}</p>
          {modo === 'sozinho' && eu?.capabilities.manage_boards && (
            <p className="mini">
              <Link to={rota('admin/devops')}>{t('entrega.vazio_admin')}</Link>
            </p>
          )}
        </div>
        {f2}
      </div>
    )
  }

  // F4 (NGK-136): a API so manda estes com a flag ligada.
  const f4 = (
    <>
      {d.incident && <SecaoIncidente incidente={d.incident} podeDecidir={podeMover} />}
      {(d.recent_change_of ?? []).length > 0 && <SecaoMudancaDe incidentes={d.recent_change_of ?? []} cartaoId={cartao.id} podeDecidir={podeMover} />}
      {d.finding && <SecaoAchado achado={d.finding} />}
    </>
  )

  const atual = ambienteAtualDaAba(d.environments)
  const abertas = propostasAbertas(d.proposals)
  const tipos = tiposPresentes(d.links)
  const filtro = tipos.some((x) => x.tipo === tipo) ? tipo : ''
  const vinculos = filtrarVinculos(d.links, filtro)
  const eventos = linhaDoTempo(d.timeline)
  const quemFez = (e: EventoDeEntrega) =>
    [e.actor && (e.actor_kind && e.actor_kind !== 'human' ? `${e.actor} (${t(`entrega.ator.${e.actor_kind}`)})` : e.actor), e.integration]
      .filter(Boolean)
      .join(' · ')

  return (
    <div className="ng-entrega">
      {f4}
      <section className="ng-entrega-secao">
        <h3 className="ng-subtitulo">{t('entrega.ambientes')}</h3>
        {d.environments.length === 0 ? (
          <p className="mini">{t('entrega.sem_ambientes')}</p>
        ) : (
          <ul className="ng-ambientes">
            {d.environments.map((a) => (
              <li
                key={a.key}
                className={`ng-ambiente ${!a.since ? 'nao' : a.result === 'failure' ? 'falhou' : 'ok'}${atual?.key === a.key ? ' atual' : ''}`}
                title={atual?.key === a.key ? t('entrega.ambiente_atual') : undefined}
                aria-current={atual?.key === a.key ? 'true' : undefined}
              >
                <span>{textoDoAmbiente(a, { t, idioma })}</span>
                {atual?.key === a.key && <span className="visualmente-oculto"> ({t('entrega.ambiente_atual')})</span>}
                {a.url && (
                  <a href={a.url} target="_blank" rel="noreferrer" title={t('entrega.abrir_ambiente', { ambiente: a.name })} aria-label={t('entrega.abrir_ambiente', { ambiente: a.name })}>
                    ↗
                  </a>
                )}
              </li>
            ))}
          </ul>
        )}
      </section>

      {/* F3 (NGK-135, DVO-11): em producao nao e liberado ao cliente. */}
      {eu?.flags.devops_delivery_metrics === true && d.dates && (d.dates.production_at || d.dates.released_at || d.dates.flag_state) && (
        <section className="ng-entrega-secao">
          <h3 className="ng-subtitulo">{t('entrega.datas')}</h3>
          <dl className="ng-entrega-datas">
            <div>
              <dt>{t('entrega.em_producao')}</dt>
              <dd>{d.dates.production_at ? dataHora(d.dates.production_at) : '—'}</dd>
            </div>
            <div>
              <dt>{t('entrega.liberado')}</dt>
              <dd>
                {d.dates.released_at
                  ? dataHora(d.dates.released_at)
                  : d.dates.flag_state === 'partial'
                    ? t('entrega.liberacao_parcial')
                    : d.dates.flag_state === 'rolledback'
                      ? t('entrega.liberacao_desfeita')
                      : '—'}
              </dd>
            </div>
            {d.dates.deploy_to_release_days != null && (
              <div>
                <dt>{t('entrega.deploy_a_liberacao')}</dt>
                <dd>{t('entrega.dias', { n: numero(d.dates.deploy_to_release_days, 1) })}</dd>
              </div>
            )}
            {d.dates.change_lead_time_days != null && (
              <div>
                <dt>{t('entrega.lead_time_mudanca')}</dt>
                <dd>{t('entrega.dias', { n: numero(d.dates.change_lead_time_days, 1) })}</dd>
              </div>
            )}
          </dl>
        </section>
      )}

      {abertas.length > 0 && (
        <section className="ng-entrega-secao">
          <h3 className="ng-subtitulo">{t('entrega.propostas')}</h3>
          <ul className="ng-propostas">
            {abertas.map((p) => {
              const selo = seloDaProposta(p)
              if (!selo) return null
              return (
                <li key={p.id} className={`ng-proposta ${selo.tom}`}>
                  <div>
                    <b>{t(selo.texto, { coluna: p.to_column_name })}</b>
                    {p.reason && <div className="mini">{p.reason}</div>}
                    <div className="mini">{dataHora(p.created_at)}</div>
                  </div>
                  {podeMover && (
                    <div className="acoes">
                      {selo.botao && (
                        <button type="button" className="btn sm" disabled={proposta.ocupado} onClick={() => proposta.pedir(cartao, p)}>
                          {t(selo.botao)}
                        </button>
                      )}
                      <button type="button" className="btn sm ghost" disabled={descartar.isPending} title={t('entrega.descartar_dica')} onClick={() => descartar.mutate(p)}>
                        {t('entrega.descartar')}
                      </button>
                    </div>
                  )}
                </li>
              )
            })}
          </ul>
        </section>
      )}

      {f2}

      {d.links.length > 0 && (
        <section className="ng-entrega-secao">
          <h3 className="ng-subtitulo">{t('entrega.vinculos')}</h3>
          {tipos.length > 1 && (
            <div className="ng-filtro-vinculos" role="group" aria-label={t('entrega.filtrar_vinculos')}>
              <Tag aoClicar={() => setTipo('')} ativo={filtro === ''}>
                {t('entrega.todos', { n: d.links.length })}
              </Tag>
              {tipos.map((x) => {
                const nome = chaveDoTipo(x.tipo)
                return (
                  <Tag key={x.tipo} aoClicar={() => setTipo(x.tipo)} ativo={filtro === x.tipo}>
                    {nome ? t(nome) : x.tipo} ({x.quantos})
                  </Tag>
                )
              })}
            </div>
          )}
          <ul className="ng-vinculos">
            {vinculos.map((v) => {
              const nomeDoTipo = chaveDoTipo(v.kind)
              const nomeDoEstado = v.state ? chaveDoEstado(v.state) : null
              const rotulo = v.title || v.external_id
              return (
                <li key={v.id}>
                  <span className="ng-vinculo-tipo">{nomeDoTipo ? t(nomeDoTipo) : v.kind}</span>
                  <span className="ng-vinculo-nome">
                    {v.url ? (
                      <a href={v.url} {...alvoDoLink(v.url)}>
                        {rotulo}
                      </a>
                    ) : (
                      rotulo
                    )}
                    {v.title && <span className="mono mini"> {v.external_id}</span>}
                  </span>
                  {v.state && <Tag cor={corDoEstado(v.state)}>{nomeDoEstado ? t(nomeDoEstado) : v.state}</Tag>}
                  {v.environment && <Tag>{v.environment}</Tag>}
                  <time className="mini" dateTime={v.last_event_at}>
                    {dataHora(v.last_event_at)}
                  </time>
                </li>
              )
            })}
          </ul>
        </section>
      )}

      {eventos.length > 0 && (
        <section className="ng-entrega-secao">
          <h3 className="ng-subtitulo">{t('entrega.linha_do_tempo')}</h3>
          <ol className="ng-linha-do-tempo">
            {eventos.map((e) => {
              const quem = quemFez(e)
              return (
                <li key={e.id}>
                  <time className="mini" dateTime={e.time}>
                    {dataHora(e.time)}
                  </time>
                  <div>
                    {e.url ? (
                      <a href={e.url} {...alvoDoLink(e.url)}>
                        {e.title}
                      </a>
                    ) : (
                      e.title
                    )}
                    {quem && <span className="mini"> — {quem}</span>}
                  </div>
                </li>
              )
            })}
          </ol>
        </section>
      )}
      {proposta.janela}
    </div>
  )
}
