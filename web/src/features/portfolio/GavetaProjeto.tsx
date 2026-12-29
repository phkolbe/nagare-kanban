/** Um projeto no portfolio (NGK-149): a fase, as datas, o que esta em andamento e a historia. */

import { useState } from 'react'
import { Link } from 'react-router-dom'
import { Carregando, ErroDeApi, Tag } from '@pampufa/ui'

import { useNagare } from '../../app/contexto'
import { Gaveta } from '../../componentes/Sobreposicao'
import { useT } from '../../i18n'
import { TextoDaEspera } from '../projetos/EmEspera'
import { diaLocal } from '../projetos/listas'
import { useHistoria } from './consultas'
import { JanelaCorrigirDatas } from './JanelaPosicionar'
import { CartoesEmAndamento, useDia } from './partes'
import { datasInformadas, fasePosicionada, type MudancaDeFase, type Portfolio, type ProjetoNoPortfolio } from './regras'

export function GavetaProjeto({
  projeto,
  portfolio,
  mover,
  esperar,
  posicionar,
  fechar,
}: {
  projeto: ProjetoNoPortfolio
  portfolio: Portfolio
  mover: () => void
  esperar: () => void
  posicionar: () => void
  fechar: () => void
}) {
  const { t } = useT()
  const { rota } = useNagare()
  const dia = useDia()
  const historia = useHistoria(projeto.id)
  const [corrigir, setCorrigir] = useState(false)
  const h = historia.data
  const p = h?.project ?? projeto
  const fase = portfolio.phases.find((f) => f.id === (h ? h.phase?.id : projeto.phase_id)) ?? null
  const posicionadaEm = h ? fasePosicionada(h.history) : null
  const corrigivel = posicionadaEm !== null && portfolio.phases.some((f) => f.id === posicionadaEm)
  // Sem data: ou ainda nao chegou la, ou passou por la sem ninguem informar quando.
  const passou = (marca: 'is_commitment' | 'is_delivery') => {
    const ponto = portfolio.phases.find((f) => f[marca])
    return Boolean(fase && ponto && fase.status !== 'closed' && fase.position >= ponto.position)
  }
  const marco = (instante: string | null, ja: boolean) => (instante ? dia(instante) : t(ja ? 'portfolio.nao_informada' : 'portfolio.ainda_nao'))

  return (
    <Gaveta titulo={p.name} fechar={fechar}>
      <h2 className="ng-pf-gaveta-titulo">
        <span className="ng-chave">{p.key}</span> {p.name}
      </h2>
      <p className="ng-pf-etiquetas">
        <Tag cor="azul">{fase?.label ?? t('portfolio.sem_fase')}</Tag>
        <Tag cor={p.status === 'on_hold' ? 'amarelo' : 'cinza'}>{t(`projeto.situacao.${p.status}`)}</Tag>
        <Link className="link" to={rota(`projetos/${p.id}`)}>
          {t('portfolio.abrir_projeto')}
        </Link>
      </p>
      {p.status === 'on_hold' && (
        <p className="mini">
          <TextoDaEspera desde={p.on_hold_since} motivo={p.on_hold_reason} />
        </p>
      )}
      {portfolio.can_edit && (
        <div className="acoes">
          {fase ? (
            <button type="button" className="btn sm" onClick={mover}>
              {t('portfolio.mover')}
            </button>
          ) : (
            <button type="button" className="btn sm" onClick={posicionar}>
              {t('portfolio.posicionar')}
            </button>
          )}
          {fase?.status !== 'closed' && p.status !== 'done' && p.status !== 'cancelled' && (
            <button type="button" className="btn sm sec" onClick={esperar}>
              {t(p.status === 'on_hold' ? 'portfolio.voltar_espera' : 'portfolio.em_espera')}
            </button>
          )}
        </div>
      )}
      {fase && (
        <dl className="ng-pf-datas-lidas">
          <div>
            <dt>{t('portfolio.desde')}</dt>
            <dd>{p.phase_since ? dia(p.phase_since) : t('portfolio.nao_informada')}</dd>
          </div>
          <div>
            <dt>{t('portfolio.data_compromisso')}</dt>
            <dd>{marco(p.phase_committed_at, passou('is_commitment'))}</dd>
          </div>
          <div>
            <dt>{t('portfolio.data_entrega')}</dt>
            <dd>{marco(p.phase_delivered_at, passou('is_delivery'))}</dd>
          </div>
        </dl>
      )}
      {portfolio.can_edit && corrigivel && fase && (
        <button type="button" className="link" onClick={() => setCorrigir(true)}>
          {t('portfolio.corrigir_datas')}
        </button>
      )}
      {historia.isPending ? (
        <Carregando texto={t('comum.carregando')} />
      ) : historia.isError ? (
        <ErroDeApi erro={historia.error} />
      ) : (
        <>
          <h3 className="ng-subtitulo">
            {t('portfolio.em_andamento')} <span className="mini">({historia.data.cards_in_progress.length})</span>
          </h3>
          {historia.data.cards_in_progress.length === 0 ? (
            <p className="mini">{t('portfolio.sem_andamento')}</p>
          ) : (
            <CartoesEmAndamento cartoes={historia.data.cards_in_progress} />
          )}
          <h3 className="ng-subtitulo">{t('portfolio.historia')}</h3>
          {historia.data.history.length === 0 ? (
            <p className="mini">{t('portfolio.sem_historia')}</p>
          ) : (
            <ul className="ng-linha-do-tempo">
              {historia.data.history.map((linha) => (
                <Linha key={linha.id} linha={linha} />
              ))}
            </ul>
          )}
        </>
      )}
      {corrigir && h && posicionadaEm && (
        <JanelaCorrigirDatas
          projeto={p}
          fases={portfolio.phases}
          posicionadaEm={posicionadaEm}
          iniciais={datasInformadas(h.history, diaLocal)}
          fechar={() => setCorrigir(false)}
        />
      )}
    </Gaveta>
  )
}

function Linha({ linha }: { linha: MudancaDeFase }) {
  const { t, dataHora } = useT()
  const dia = useDia()
  const para = linha.to_phase ?? '—'
  const semData = linha.kind === 'positioned' && !linha.informed
  const texto =
    linha.kind === 'moved'
      ? linha.from_phase
        ? t('portfolio.h.moved', { de: linha.from_phase, para })
        : t('portfolio.h.moved_sem_origem', { para })
      : linha.kind === 'outcome'
        ? t('portfolio.h.outcome', { fim: t(linha.status === 'cancelled' ? 'portfolio.fim.cancelled' : 'portfolio.fim.done') })
        : semData
          ? t('portfolio.h.positioned_sem_data', { para })
          : t(`portfolio.h.${linha.kind}`, { para })
  const encerrou = linha.kind === 'moved' && (linha.status === 'done' || linha.status === 'cancelled')
  return (
    <li>
      {/* A data informada e um dia; a registrada tem hora. */}
      <time className="mini" dateTime={linha.at}>
        {linha.informed ? dia(linha.at) : dataHora(linha.at)}
      </time>
      <div>
        {texto}
        {encerrou && <> · {t(linha.status === 'cancelled' ? 'portfolio.fim.cancelled' : 'portfolio.fim.done')}</>}{' '}
        {linha.is_backward && <Tag>{t('portfolio.h.voltou')}</Tag>} {linha.over_limit && <Tag cor="amarelo">{t('portfolio.acima')}</Tag>}{' '}
        {linha.informed && <Tag cor="azul">{t('portfolio.informada')}</Tag>}
        {linha.reason && <div className="mini">“{linha.reason}”</div>}
        {linha.actor_name && <div className="mini">{linha.actor_name}</div>}
      </div>
    </li>
  )
}
