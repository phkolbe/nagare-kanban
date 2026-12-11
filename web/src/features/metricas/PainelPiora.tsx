/**
 * Piora do fluxo (F5 DevOps, NGK-137, DVO-19; flag `devops_flow_insights`): os graficos de
 * comportamento do processo (XmR, Wheeler) da vazao semanal, da idade media do WIP e da chegada
 * menos a saida, com o centro e os limites naturais, e os sinais ativos na ultima semana inteira,
 * cada um com o porque (a coluna e os cartoes). O sino e o canal da equipe ouvem cada episodio
 * uma vez (o servidor avisa; a tela so mostra).
 */

import { Carregando, ErroDeApi, Tag } from '@pampufa/ui'

import { caminhoDeLinha, linear } from '../../graficos/escalas'
import { Figura } from '../../graficos/Figura'
import { useT } from '../../i18n'
import { useMetrica, type FiltrosMetricas } from './consultas'
import {
  eixoDoXmr,
  limitesDesenhados,
  rotuloDosLimites,
  SERIES_XMR,
  type AlertaXmr,
  type GraficoXmr,
  type SinaisDoFluxo,
} from './inteligencia'
import { Exemplos } from './PainelFluxoReal'

const M = { esq: 40, dir: 12, topo: 10, base: 24 }
const ALTURA = 200
const FAIXA_AMPLITUDE = 52

export function PainelPiora({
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
  const { t } = useT()
  const leitura = useMetrica<SinaisDoFluxo>(quadroId, 'flow-signals', filtros, hoje, criacao, ligado)
  if (!ligado) return null
  if (leitura.isPending) return <Carregando texto={t('comum.carregando')} />
  if (leitura.isError) return <ErroDeApi erro={leitura.error} />
  const d = leitura.data
  const porSerie = new Map(d.charts.map((g) => [g.series, g]))
  return (
    <div className={`ng-f5${leitura.isFetching ? ' ocupado' : ''}`}>
      <h3 className="ng-subtitulo">{t('f5.xmr.sinais_ativos')}</h3>
      {d.alerts.length === 0 ? (
        <p className="mini">{t('f5.xmr.sem_sinais')}</p>
      ) : (
        <ul className="ng-f5-sinais">
          {d.alerts.map((a) => (
            <SinalAtivo key={`${a.series}-${a.rule}`} alerta={a} />
          ))}
        </ul>
      )}
      <p className="mini">{t('f5.xmr.aviso')}</p>
      <div className="ng-f5-xmr">
        {SERIES_XMR.map((serie) => {
          const g = porSerie.get(serie)
          return g ? <GraficoDeComportamento key={serie} grafico={g} minimo={d.min_points} base={d.baseline_points} /> : null
        })}
      </div>
    </div>
  )
}

function SinalAtivo({ alerta: a }: { alerta: AlertaXmr }) {
  const { t, numero, data } = useT()
  const valor = (v: number | null) => (v == null ? '—' : numero(v, Number.isInteger(v) ? 0 : 1))
  const porque =
    a.why.column == null
      ? t('f5.xmr.porque_vazio')
      : a.series === 'net_flow'
        ? t('f5.xmr.porque_chegada', { n: a.why.count, coluna: a.why.column })
        : t('f5.xmr.porque', { coluna: a.why.column, n: a.why.count })
  return (
    <li className="ng-f5-sinal">
      <p>
        <b>{t('f5.xmr.alerta', { serie: t(`f5.xmr.serie.${a.series}`), regra: t(`f5.xmr.regra.${a.rule}`) })}</b>{' '}
        <span className="mini">
          · {t('f5.xmr.semana', { semana: data(a.week) })}
          {a.episode_week !== a.week && <> · {t('f5.xmr.desde', { semana: data(a.episode_week) })}</>}
        </span>{' '}
        {a.provisional && <Tag cor="amarelo">{t('f5.xmr.provisorio')}</Tag>}
      </p>
      <p className="mini">{t('f5.xmr.valores', { valor: valor(a.value), centro: valor(a.centre), limite: valor(a.limit) })}</p>
      <p className="mini">{porque}</p>
      <Exemplos cartoes={a.why.cards} />
    </li>
  )
}

/** Um grafico de individuos (X) com a faixa da amplitude movel (mR) embaixo. */
function GraficoDeComportamento({ grafico: g, minimo, base }: { grafico: GraficoXmr; minimo: number; base: number }) {
  const { t, numero, data } = useT()
  const titulo = t(`f5.xmr.serie.${g.series}`)
  const formatar = (v: number) => numero(v, Number.isInteger(v) ? 0 : 1)
  const regras = (p: GraficoXmr['points'][number]) => p.signals.map((r) => t(`f5.xmr.regra.${r}`)).join('; ')
  const linhas = limitesDesenhados(g)
  const provisorio = rotuloDosLimites(g.limits, base, { t })
  const rotuloLimites = provisorio ?? (g.limits ? t('f5.xmr.fixos', { n: g.limits.baseline }) : null)
  const pontos = g.points
  const valores = pontos.map((p) => p.value)
  const amplitudes = pontos.map((p) => p.moving_range)
  const tetoDaAmplitude = Math.max(1, g.limits?.mr_upper ?? 0, ...amplitudes.filter((v): v is number => v != null))
  const { dominio, marcas } = eixoDoXmr(g)
  const altura = ALTURA + FAIXA_AMPLITUDE + 8
  return (
    <Figura
      titulo={titulo}
      nota={t(`f5.xmr.nota.${g.series}`)}
      acoes={rotuloLimites ? <span className={`mini ng-f5-limites${provisorio ? ' provisorio' : ''}`}>{rotuloLimites}</span> : undefined}
      legenda={[
        { chave: 'centro', rotulo: t('f5.xmr.centro'), cor: 'var(--navy)', forma: 'quadrado' },
        { chave: 'limites', rotulo: t('f5.xmr.limites'), cor: 'var(--amber)', forma: 'quadrado' },
        { chave: 'sinal', rotulo: t('f5.xmr.sinal'), cor: 'var(--red)', forma: 'circulo' },
      ]}
      vazio={!g.enough_sample || !linhas}
      textoVazio={t('f5.xmr.faltam', { min: minimo, n: pontos.length })}
      itens={pontos.map((p) => {
        const texto = t('f5.xmr.ponto', { semana: data(p.week), valor: p.value == null ? '—' : formatar(p.value) })
        const extra = [p.moving_range == null ? null : `${t('f5.xmr.amplitude')} ${formatar(p.moving_range)}`, p.signals.length ? regras(p) : null]
        return [texto, ...extra.filter(Boolean)].join(' · ')
      })}
      tabela={{
        colunas: [t('f5.xmr.col.semana'), t('f5.xmr.col.valor'), t('f5.xmr.col.amplitude'), t('f5.xmr.col.sinais')],
        linhas: pontos.map((p) => [data(p.week), p.value == null ? '—' : formatar(p.value), p.moving_range == null ? '—' : formatar(p.moving_range), regras(p) || '—']),
      }}
    >
      {({ largura, foco, focar }) => {
        if (!linhas) return null
        const n = pontos.length
        const sx = linear([0, Math.max(1, n - 1)], [M.esq + 8, largura - M.dir - 8])
        const sy = linear(dominio, [ALTURA - M.base, M.topo])
        const topoAmplitude = ALTURA + 8
        const sm = linear([0, tetoDaAmplitude], [topoAmplitude + FAIXA_AMPLITUDE - 4, topoAmplitude + 12])
        const passo = n > 1 ? sx(1) - sx(0) : largura - M.esq - M.dir
        const barra = Math.max(2, Math.min(14, passo * 0.6))
        const rotulos = Math.max(1, Math.ceil(n / 5))
        return (
          <svg width={largura} height={altura} role="img" aria-label={titulo}>
            <g className="ng-eixo" aria-hidden="true">
              {marcas.map((m) => (
                <g key={m}>
                  <line x1={M.esq} x2={largura - M.dir} y1={sy(m)} y2={sy(m)} className="ng-grade-linha" />
                  <text x={M.esq - 6} y={sy(m)} dy="0.32em" textAnchor="end">
                    {formatar(m)}
                  </text>
                </g>
              ))}
            </g>
            {/* a area de foco de cada semana (mouse) */}
            {pontos.map((p, i) => (
              <rect
                key={`foco-${p.week}`}
                x={sx(i) - passo / 2}
                y={M.topo}
                width={Math.max(1, passo)}
                height={topoAmplitude + FAIXA_AMPLITUDE - M.topo}
                fill="transparent"
                onMouseEnter={() => focar(i)}
                onMouseLeave={() => focar(null)}
              />
            ))}
            <line x1={M.esq} x2={largura - M.dir} y1={sy(linhas.centro)} y2={sy(linhas.centro)} stroke="var(--navy)" strokeWidth={1.4} opacity={0.85}>
              <title>{`${t('f5.xmr.centro')} ${formatar(linhas.centro)}`}</title>
            </line>
            {[linhas.superior, linhas.inferior].map((v, i) =>
              v == null ? null : (
                <line key={i} className="ng-referencia" x1={M.esq} x2={largura - M.dir} y1={sy(v)} y2={sy(v)} stroke="var(--amber)">
                  <title>{`${t('f5.xmr.limites')} ${formatar(v)}`}</title>
                </line>
              ),
            )}
            {foco !== null && foco < n && <line className="ng-mira" x1={sx(foco)} x2={sx(foco)} y1={M.topo} y2={topoAmplitude + FAIXA_AMPLITUDE - 4} />}
            <path
              d={caminhoDeLinha(valores.map((v, i) => (v == null ? null : { x: sx(i), y: sy(v) })))}
              fill="none"
              stroke="var(--ng-rampa-b)"
              strokeWidth={1.5}
            />
            {pontos.map((p, i) => {
              if (p.value == null) return null
              const sinal = p.signals.length > 0
              return (
                <circle
                  key={p.week}
                  cx={sx(i)}
                  cy={sy(p.value)}
                  r={sinal ? 5 : foco === i ? 4.5 : 3.2}
                  fill={sinal ? 'var(--red)' : 'var(--card)'}
                  stroke={sinal ? 'var(--red)' : 'var(--ng-rampa-b)'}
                  strokeWidth={1.5}
                  onMouseEnter={() => focar(i)}
                  onMouseLeave={() => focar(null)}
                >
                  <title>{[t('f5.xmr.ponto', { semana: data(p.week), valor: formatar(p.value) }), regras(p)].filter(Boolean).join(' · ')}</title>
                </circle>
              )
            })}
            {pontos.map((p, i) =>
              i % rotulos === 0 ? (
                <text key={`x-${p.week}`} className="ng-eixo" x={sx(i)} y={ALTURA - 6} textAnchor="middle" aria-hidden="true">
                  {data(p.week).slice(0, 5)}
                </text>
              ) : null,
            )}
            {/* a faixa da amplitude movel: o salto de uma semana para a outra e o limite dele */}
            <text className="ng-eixo" x={M.esq} y={topoAmplitude + 6} aria-hidden="true">
              {t('f5.xmr.amplitude')}
            </text>
            <line x1={M.esq} x2={largura - M.dir} y1={sm(0)} y2={sm(0)} className="ng-grade-linha" />
            {g.limits && g.limits.mr_upper > 0 && (
              <line className="ng-referencia" x1={M.esq} x2={largura - M.dir} y1={sm(g.limits.mr_upper)} y2={sm(g.limits.mr_upper)} stroke="var(--amber)" />
            )}
            {pontos.map((p, i) =>
              p.moving_range == null ? null : (
                <rect
                  key={`mr-${p.week}`}
                  x={sx(i) - barra / 2}
                  y={sm(p.moving_range)}
                  width={barra}
                  height={Math.max(0, sm(0) - sm(p.moving_range))}
                  fill={p.signals.includes('moving_range') ? 'var(--red)' : 'var(--ng-rampa-a)'}
                />
              ),
            )}
          </svg>
        )
      }}
    </Figura>
  )
}
