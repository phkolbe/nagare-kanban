/** Um projeto: envelopes lacrados, em descoberta, em andamento e entregues; nova demanda. */

import { useState } from 'react'
import { Link, useParams, useSearchParams } from 'react-router-dom'
import { useQuery } from '@tanstack/react-query'
import { Cabecalho, Carregando, ErroDeApi, Tag, Vazio } from '@pampufa/ui'

import { useNagare } from '../../app/contexto'
import { chaves, nagare } from '../../api/nagare'
import type { Cartao, ProjetoDetalhe } from '../../api/tipos'
import { useT, type Chave } from '../../i18n'
import { useAcaoNoCartao } from '../cartao/acoes'
import { usePortfolioNosProjetos } from '../portfolio/consultas'
import { TextoDaEspera } from './EmEspera'
import { FormProjeto } from './FormProjeto'
import { NovaDemanda } from './NovaDemanda'
import { JanelaSaude, LigarSaude, SeloSaude } from './SaudeDaPrevisao'
import { FASES, faseDoCartao, type Fase } from './fase'

export function TelaProjeto() {
  const { projetoId = '' } = useParams()
  const { produto, rota } = useNagare()
  const { t, eu, data } = useT()
  const [editar, setEditar] = useState(false)
  const [demanda, setDemanda] = useState(false)
  // NGK-151 (SP4): `?saude=1` (o link do aviso no sino) abre a previsao do dia.
  const [busca, setBusca] = useSearchParams()
  const saudeAberta = busca.get('saude') === '1'
  const abrirSaude = (aberta: boolean) =>
    setBusca(
      (atual) => {
        const nova = new URLSearchParams(atual)
        if (aberta) nova.set('saude', '1')
        else nova.delete('saude')
        return nova
      },
      { replace: true },
    )
  // NGK-149: a fase, so com o portfolio ligado (fora dele ficam os projetos de outro modulo).
  const portfolio = usePortfolioNosProjetos()
  const projeto = useQuery({
    queryKey: chaves.projeto(produto, projetoId),
    queryFn: () => nagare<ProjetoDetalhe>(produto, `/projects/${encodeURIComponent(projetoId)}`),
  })
  if (projeto.isPending) return <Carregando texto={t('comum.carregando')} />
  if (projeto.isError) return <ErroDeApi erro={projeto.error} />
  const p = projeto.data
  const capacidades = eu?.capabilities ?? {}
  const noPortfolio = [...(portfolio?.projects ?? []), ...(portfolio?.to_place ?? [])].find((x) => x.id === p.id)
  const fase = portfolio?.phases.find((f) => f.id === noPortfolio?.phase_id && portfolio.projects.includes(noPortfolio))
  const porFase = new Map<Fase, Cartao[]>(FASES.map((f) => [f, []]))
  for (const cartao of p.cards) porFase.get(faseDoCartao(cartao))!.push(cartao)

  return (
    <>
      <Cabecalho
        kicker={`${t('projetos.titulo')} · ${p.key}`}
        titulo={p.name}
        descricao={p.description ?? undefined}
        acoes={
          <>
            <Link className="btn sm ghost" to={rota('projetos')}>
              {t('projetos.voltar')}
            </Link>
            {capacidades.manage_cards && eu?.flags.envelope !== false && (
              <button type="button" className="btn sm" onClick={() => setDemanda(true)}>
                {t('demanda.nova')}
              </button>
            )}
            {capacidades.manage_boards && (
              <button type="button" className="btn sm sec" onClick={() => setEditar(true)}>
                {t('comum.editar')}
              </button>
            )}
          </>
        }
      />
      <p className="mini">
        {p.status === 'on_hold' ? (
          <>
            <Tag cor="amarelo">{t('projeto.situacao.on_hold')}</Tag>{' '}
            {(p.on_hold_since || p.on_hold_reason) && (
              <>
                <TextoDaEspera desde={p.on_hold_since} motivo={p.on_hold_reason} />
                {(p.started_at || p.target_date) && ' ·'}
              </>
            )}
          </>
        ) : (
          <Tag>{t(`projeto.situacao.${p.status}`)}</Tag>
        )}{' '}
        {noPortfolio && (
          <Link className="link" title={t('portfolio.ver_historia')} to={`${rota('portfolio')}?projeto=${p.id}`}>
            {t('portfolio.fase')}: {fase?.label ?? t('portfolio.sem_fase')}
          </Link>
        )}{' '}
        {p.started_at && t('projeto.iniciado', { quando: data(p.started_at) })}{' '}
        {p.target_date && t('projeto.alvo_em', { quando: data(p.target_date) })}{' '}
        <SeloSaude saude={p.forecast_health} abrir={() => abrirSaude(true)} />
        <LigarSaude projeto={p} />
      </p>
      {p.cards.length === 0 ? (
        <section className="card">
          <Vazio titulo={t('projeto.sem_cartoes')} />
        </section>
      ) : (
        FASES.map((fase) => {
          const cartoes = porFase.get(fase) ?? []
          if (cartoes.length === 0) return null
          return (
            <section key={fase} className="card">
              <h2 className="ng-subtitulo">
                {t(`projeto.fase.${fase}` as Chave)} <span className="mini">({cartoes.length})</span>
              </h2>
              <ul className="ng-demandas">
                {cartoes.map((cartao) => (
                  <LinhaDemanda key={cartao.id} cartao={cartao} podeAbrir={Boolean(capacidades.manage_cards)} />
                ))}
              </ul>
            </section>
          )
        })
      )}
      {editar && <FormProjeto projeto={p} fechar={() => setEditar(false)} />}
      {demanda && <NovaDemanda projeto={p} fechar={() => setDemanda(false)} />}
      {saudeAberta && p.forecast_health && <JanelaSaude projeto={p} fechar={() => abrirSaude(false)} />}
    </>
  )
}

function LinhaDemanda({ cartao, podeAbrir }: { cartao: Cartao; podeAbrir: boolean }) {
  const { t, data } = useT()
  const { rota } = useNagare()
  const lacrado = cartao.envelope_state === 'sealed'
  const abrirEnvelope = useAcaoNoCartao(cartao, 'cartao.envelope_aberto')
  return (
    <li className={`ng-demanda classe-${cartao.service_class}`}>
      <span className="ng-chave">{cartao.key}</span>
      <Link to={`${rota(`quadro/${cartao.board_id}`)}?cartao=${cartao.id}`}>
        {lacrado ? t('cartao.lacrado') : cartao.title}
      </Link>
      <span className="mini">{t(`classe.${cartao.service_class}`)}</span>
      {cartao.is_blocked && <Tag cor="vermelho">{t('cartao.bloqueado')}</Tag>}
      {cartao.due_date && <span className="mini">{t('cartao.prazo_em', { quando: data(cartao.due_date) })}</span>}
      {cartao.assignee_name && <span className="mini">{cartao.assignee_name}</span>}
      {lacrado && podeAbrir && (
        <button
          type="button"
          className="btn sm sec"
          disabled={abrirEnvelope.isPending}
          onClick={() => abrirEnvelope.mutate({ caminho: `/cards/${cartao.id}/open-envelope`, metodo: 'POST' })}
        >
          {t('cartao.abrir_envelope')}
        </button>
      )}
    </li>
  )
}
