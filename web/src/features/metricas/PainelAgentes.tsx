/**
 * Agentes de IA no fluxo (F5 DevOps, NGK-137, DVO-17; flag `devops_ai_agents`): quem escreveu o
 * codigo ligado aos cartoes (pessoa, agente ou bot), os cartoes de agentes contra os de pessoas
 * e a carga de revisao humana que os agentes criam. Sem nomes e sem ranking de pessoas (como o
 * REP-15): o painel conta tipos de autor. Os padroes que marcam um agente ficam em
 * Administracao › DevOps.
 */

import type { ReactNode } from 'react'
import { Link } from 'react-router-dom'
import { Carregando, ErroDeApi, Tag } from '@pampufa/ui'

import { useNagare } from '../../app/contexto'
import { eixoRedondo, faixas, linear } from '../../graficos/escalas'
import { Figura } from '../../graficos/Figura'
import { useT } from '../../i18n'
import { useMetrica, type FiltrosMetricas } from './consultas'
import {
  COR_DO_AUTOR,
  listaDePadroes,
  parcelasDosAutores,
  semMudancas,
  TIPOS_DE_AUTOR,
  type AgentesNoFluxo,
  type BlocoDeRevisao,
  type Percentis,
} from './inteligencia'

const M = { esq: 40, dir: 10, topo: 10, base: 26 }

export function PainelAgentes({
  quadroId,
  filtros,
  hoje,
  criacao,
  ligado,
}: {
  quadroId: string
  filtros: FiltrosMetricas
  hoje: string
  criacao: string | null
  ligado: boolean
}) {
  const { t, numero, eu } = useT()
  const { modo, rota } = useNagare()
  const leitura = useMetrica<AgentesNoFluxo>(quadroId, 'ai-agents', filtros, hoje, criacao, ligado)
  if (!ligado) return null
  if (leitura.isPending) return <Carregando texto={t('comum.carregando')} />
  if (leitura.isError) return <ErroDeApi erro={leitura.error} />
  const d = leitura.data
  const dias = (v: number | null | undefined) => (v == null ? '—' : t('f5.dias', { n: numero(v, v < 10 ? 1 : 0) }))
  const horas = (v: number | null | undefined) => (v == null ? '—' : t('f5.horas', { n: numero(v, v < 10 ? 1 : 0) }))
  const pouca = (p: Percentis) => (p.low_confidence ? <Tag cor="amarelo">{t('metricas.pouca_confianca')}</Tag> : null)
  const podeMudar = modo === 'sozinho' && Boolean(eu?.capabilities.manage_boards) && eu?.flags.devops_events === true
  const padroes = (
    <p className="mini">
      {t('f5.ag.padroes', {
        coautores: listaDePadroes(d.patterns.coauthors, t('f5.ag.nenhum')),
        logins: listaDePadroes(d.patterns.agent_logins, t('f5.ag.nenhum')),
      })}{' '}
      {podeMudar && <Link to={rota('admin/devops')}>{t('f5.ag.padroes_admin')}</Link>}
    </p>
  )

  if (semMudancas(d)) {
    return (
      <div className={leitura.isFetching ? 'ocupado' : undefined}>
        <p className="mini ng-figura-vazia">{t('f5.ag.vazio')}</p>
        {padroes}
      </div>
    )
  }

  const parcelas = parcelasDosAutores(d.changes.by_kind)
  const pr = TIPOS_DE_AUTOR.reduce((soma, tipo) => soma + (d.changes.by_type.pr[tipo] ?? 0), 0)
  const commit = TIPOS_DE_AUTOR.reduce((soma, tipo) => soma + (d.changes.by_type.commit[tipo] ?? 0), 0)
  const rev = d.review_load
  const linhasDaRevisao: { rotulo: string; valor: (b: BlocoDeRevisao) => ReactNode }[] = [
    { rotulo: t('f5.ag.rev.prs'), valor: (b) => numero(b.prs, 0) },
    { rotulo: t('f5.ag.rev.pediram'), valor: (b) => numero(b.asked_review, 0) },
    { rotulo: t('f5.ag.rev.revisoes'), valor: (b) => numero(b.human_reviews, 0) },
    { rotulo: t('f5.ag.rev.por_pr'), valor: (b) => (b.reviews_per_pr == null ? '—' : numero(b.reviews_per_pr, 1)) },
    {
      rotulo: t('f5.ag.rev.espera'),
      valor: (b) => (
        <>
          {horas(b.wait_hours.p50)} / {horas(b.wait_hours.p85)} {b.wait_hours.sample_size > 0 && pouca(b.wait_hours)}
        </>
      ),
    },
    { rotulo: t('f5.ag.rev.espera_total'), valor: (b) => horas(b.wait_hours.total) },
    { rotulo: t('f5.ag.rev.esperando'), valor: (b) => numero(b.waiting_now, 0) },
  ]

  return (
    <div className={`ng-f5${leitura.isFetching ? ' ocupado' : ''}`}>
      <p className="mini">{t('f5.ag.sem_nomes')}</p>
      <div className="ng-duas">
        <section aria-label={t('f5.ag.quem_escreveu')}>
          <h3 className="ng-subtitulo" aria-level={4}>
            {t('f5.ag.quem_escreveu')} {d.low_confidence && <Tag cor="amarelo">{t('metricas.pouca_confianca')}</Tag>}
          </h3>
          <p className="mini">{t('f5.ag.quem_escreveu_nota', { n: d.changes.total, pr, commit })}</p>
          <div
            className="ng-fases"
            role="img"
            aria-label={parcelas.map((p) => `${t(`f5.ag.tipo.${p.tipo}`)} ${numero(p.pct, 0)}%`).join(', ')}
          >
            {parcelas
              .filter((p) => p.n > 0)
              .map((p) => (
                <span key={p.tipo} style={{ width: `${p.pct}%`, background: COR_DO_AUTOR[p.tipo] }} title={`${t(`f5.ag.tipo.${p.tipo}`)} · ${numero(p.pct, 0)}%`}>
                  {p.pct >= 12 ? `${numero(p.pct, 0)}%` : ''}
                </span>
              ))}
          </div>
          <dl className="ng-numeros ng-f5-autores">
            {parcelas.map((p) => (
              <div key={p.tipo}>
                <dt>
                  <span className="ng-fase-cor" style={{ background: COR_DO_AUTOR[p.tipo] }} aria-hidden="true" /> {t(`f5.ag.tipo.${p.tipo}`)}
                </dt>
                <dd>{t('f5.ag.parcela', { n: numero(p.n, 0), pct: numero(p.pct, 0) })}</dd>
              </div>
            ))}
          </dl>
        </section>
        <MudancasPorSemana semanas={d.changes.weekly} />
      </div>

      <h3 className="ng-subtitulo" aria-level={4}>{t('f5.ag.grupos')}</h3>
      <p className="mini">{t('f5.ag.grupos_nota')}</p>
      <div className="tabela-rolagem">
        <table>
          <thead>
            <tr>
              <th>{t('f5.ag.col.grupo')}</th>
              <th className="num">{t('f5.ag.col.wip')}</th>
              <th className="num">{t('f5.ag.col.entregues')}</th>
              <th className="num">{t('f5.ag.col.lead')}</th>
              <th className="num">{t('f5.ag.col.devolucao')}</th>
            </tr>
          </thead>
          <tbody>
            {d.groups.map((g) => (
              <tr key={g.key}>
                <td>
                  <span className="ng-fase-cor" style={{ background: COR_DO_AUTOR[g.key] }} aria-hidden="true" /> {t(`f5.ag.tipo.${g.key}`)}
                </td>
                <td className="num">{numero(g.wip, 0)}</td>
                <td className="num">{numero(g.delivered, 0)}</td>
                <td className="num">
                  {g.delivered === 0 ? (
                    '—'
                  ) : (
                    <>
                      {dias(g.lead_time_days.p50)} / {dias(g.lead_time_days.p85)} {pouca(g.lead_time_days)}
                    </>
                  )}
                </td>
                <td className="num">
                  {g.rework_rate == null ? '—' : `${numero(g.rework_rate, 0)}%`}
                  {g.reworked > 0 && <span className="mini"> ({numero(g.reworked, 0)})</span>}
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      {d.delivered > 0 && <p className="mini">{t('f5.ag.sem_codigo', { n: d.delivered_without_code, total: d.delivered })}</p>}

      <h3 className="ng-subtitulo" aria-level={4}>{t('f5.ag.revisao')}</h3>
      <p className="mini">{t('f5.ag.revisao_nota')}</p>
      <p className="ng-f5-destaque">
        {rev.share_of_human_reviews == null
          ? t('f5.ag.sem_revisoes')
          : t('f5.ag.parcela_revisoes', {
              pct: numero(rev.share_of_human_reviews, 0),
              n: numero(rev.agent.human_reviews, 0),
              total: numero(rev.human_reviews_total, 0),
            })}
      </p>
      <div className="tabela-rolagem">
        <table>
          <thead>
            <tr>
              <th>{t('f5.ag.col.medida')}</th>
              <th className="num">
                <span className="ng-fase-cor" style={{ background: COR_DO_AUTOR.agent }} aria-hidden="true" /> {t('f5.ag.col.de_agentes')}
              </th>
              <th className="num">
                <span className="ng-fase-cor" style={{ background: COR_DO_AUTOR.human }} aria-hidden="true" /> {t('f5.ag.col.de_pessoas')}
              </th>
            </tr>
          </thead>
          <tbody>
            {linhasDaRevisao.map((l) => (
              <tr key={l.rotulo}>
                <td>{l.rotulo}</td>
                <td className="num">{l.valor(rev.agent)}</td>
                <td className="num">{l.valor(rev.human)}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      {padroes}
    </div>
  )
}

/** Barras empilhadas por semana: quantas mudancas de codigo de agentes, pessoas e bots. */
function MudancasPorSemana({ semanas }: { semanas: AgentesNoFluxo['changes']['weekly'] }) {
  const { t, numero, data } = useT()
  const altura = 200
  const total = (s: (typeof semanas)[number]) => TIPOS_DE_AUTOR.reduce((soma, tipo) => soma + (s[tipo] ?? 0), 0)
  const { dominio, marcas } = eixoRedondo(0, Math.max(1, ...semanas.map(total)), 4)
  const rotulo = (iso: string) => data(iso).slice(0, 5)
  const intervalo = Math.max(1, Math.ceil(semanas.length / 8))
  const nomes = Object.fromEntries(TIPOS_DE_AUTOR.map((tipo) => [tipo, t(`f5.ag.tipo.${tipo}`)]))
  return (
    <Figura
      titulo={t('f5.ag.por_semana')}
      nota={t('f5.ag.por_semana_nota')}
      legenda={TIPOS_DE_AUTOR.map((tipo) => ({ chave: tipo, rotulo: nomes[tipo]!, cor: COR_DO_AUTOR[tipo], forma: 'quadrado' as const }))}
      vazio={semanas.length === 0}
      itens={semanas.map((s) => `${data(s.week)}: ${TIPOS_DE_AUTOR.map((tipo) => `${nomes[tipo]} ${numero(s[tipo] ?? 0, 0)}`).join(', ')}`)}
      tabela={{
        colunas: [t('f5.ag.semana'), ...TIPOS_DE_AUTOR.map((tipo) => nomes[tipo]!)],
        linhas: semanas.map((s) => [data(s.week), ...TIPOS_DE_AUTOR.map((tipo) => s[tipo] ?? 0)]),
      }}
    >
      {({ largura, foco, focar }) => {
        const sy = linear(dominio, [altura - M.base, M.topo])
        const fx = faixas(semanas.length, [M.esq, largura - M.dir])
        return (
          <svg width={largura} height={altura} role="img" aria-label={t('f5.ag.por_semana')}>
            <g className="ng-eixo" aria-hidden="true">
              {marcas.map((m) => (
                <g key={m}>
                  <line x1={M.esq} x2={largura - M.dir} y1={sy(m)} y2={sy(m)} className="ng-grade-linha" />
                  <text x={M.esq - 6} y={sy(m)} dy="0.32em" textAnchor="end">
                    {numero(m, 0)}
                  </text>
                </g>
              ))}
            </g>
            {semanas.map((s, i) => {
              let base = 0
              return (
                <g key={s.week} onMouseEnter={() => focar(i)} onMouseLeave={() => focar(null)} opacity={foco === null || foco === i ? 1 : 0.45}>
                  {TIPOS_DE_AUTOR.map((tipo) => {
                    const valor = s[tipo] ?? 0
                    if (valor <= 0) return null
                    const y0 = sy(base)
                    base += valor
                    const y1 = sy(base)
                    return <rect key={tipo} x={fx.inicio(i)} y={y1} width={fx.largura} height={Math.max(0, y0 - y1)} fill={COR_DO_AUTOR[tipo]} />
                  })}
                  {i % intervalo === 0 && (
                    <text className="ng-eixo" x={fx.inicio(i) + fx.largura / 2} y={altura - 8} textAnchor="middle" aria-hidden="true">
                      {rotulo(s.week)}
                    </text>
                  )}
                </g>
              )
            })}
          </svg>
        )
      }}
    </Figura>
  )
}
