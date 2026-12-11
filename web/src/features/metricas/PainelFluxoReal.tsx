/**
 * Fluxo real × quadro desenhado (F5 DevOps, NGK-137, DVO-18; flag `devops_flow_insights`): o
 * caminho que os cartoes de fato fizeram pelas colunas no periodo (mineracao de processo sobre
 * os movimentos e os eventos de entrega), contra o quadro desenhado, e o que isso sugere. So
 * sugere: nada muda no quadro, e as sugestoes ficam so aqui (nada no editor da estrutura,
 * decisao do Paulo de 10/12/2026).
 */

import { useId } from 'react'
import { Link } from 'react-router-dom'
import { Aviso, Carregando, ErroDeApi, Tag } from '@pampufa/ui'

import { useNagare } from '../../app/contexto'
import { Figura } from '../../graficos/Figura'
import { useT } from '../../i18n'
import { useMetrica, type FiltrosMetricas } from './consultas'
import {
  arcosDoFluxo,
  fraseDaSugestao,
  nomeDoCaminho,
  type CartaoDeExemplo,
  type ColunaDoFluxoReal,
  type FluxoReal,
} from './inteligencia'

export function PainelFluxoReal({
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
  const { t, numero, idioma } = useT()
  const leitura = useMetrica<FluxoReal>(quadroId, 'real-flow', filtros, hoje, criacao, ligado)
  if (!ligado) return null
  if (leitura.isPending) return <Carregando texto={t('comum.carregando')} />
  if (leitura.isError) return <ErroDeApi erro={leitura.error} />
  const d = leitura.data
  const tr = { t, numero, idioma }
  const dias = (v: number | null) => (v == null ? '—' : t('f5.dias', { n: numero(v, v < 10 ? 1 : 0) }))
  return (
    <div className={`ng-f5${leitura.isFetching ? ' ocupado' : ''}`}>
      <p className="ng-f5-destaque">
        <span aria-hidden="true">💡</span> {t('f5.fr.so_sugere')}
      </p>
      {d.enough_sample ? (
        <p className="mini">{t('f5.fr.cartoes_moveram', { n: d.sample_size })}</p>
      ) : (
        <Aviso tipo="info">{t('f5.fr.amostra_pequena', { n: d.sample_size, min: d.min_cards })}</Aviso>
      )}

      <DiagramaDoFluxo dados={d} />

      <div className="tabela-rolagem">
        <table>
          <thead>
            <tr>
              <th>{t('f5.fr.col.coluna')}</th>
              <th className="num">{t('f5.fr.col.entraram')}</th>
              <th className="num">{t('f5.fr.col.direto')}</th>
              <th className="num">{t('f5.fr.col.uso')}</th>
              <th className="num">{t('f5.fr.col.dias')}</th>
              <th className="num">{t('f5.fr.col.cartoes')}</th>
            </tr>
          </thead>
          <tbody>
            {d.columns.map((c) => (
              <tr key={c.id}>
                <td>
                  {c.name ?? '?'} {c.is_commitment_point && <Tag cor="azul">{t('quadro.compromisso')}</Tag>}
                </td>
                <td className="num">{numero(c.entered, 0)}</td>
                <td className="num">{numero(c.crossed_without_stopping, 0)}</td>
                <td className="num">{c.use_share == null ? '—' : `${numero(c.use_share, 0)}%`}</td>
                <td className="num">{dias(c.days_p50)}</td>
                <td className="num">{numero(c.cards, 0)}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>

      <h3 className="ng-subtitulo">{t('f5.fr.variantes')}</h3>
      {d.variants.length === 0 ? (
        <p className="mini">{t('f5.fr.variantes_vazio')}</p>
      ) : (
        <ol className="ng-f5-caminhos">
          {d.variants.map((v, i) => (
            <li key={i}>
              <span className="ng-f5-caminho">{nomeDoCaminho(v, d.columns)}</span>
              <span className="mini ng-f5-caminho-pct">{t('f5.fr.variante', { pct: numero(v.share ?? 0, 0), n: numero(v.count, 0) })}</span>
            </li>
          ))}
        </ol>
      )}

      <h3 className="ng-subtitulo">{t('f5.fr.sugestoes')}</h3>
      <p className="mini">{t('f5.fr.sugestoes_nota', { min: d.min_evidence })}</p>
      {!d.enough_sample ? (
        <p className="mini">{t('f5.fr.sugestoes_amostra')}</p>
      ) : d.suggestions.length === 0 ? (
        <p className="mini">{t('f5.fr.sem_sugestoes')}</p>
      ) : (
        <ul className="ng-f5-sugestoes">
          {d.suggestions.map((s, i) => (
            <li key={`${s.kind}-${s.column_id}-${s.after ?? s.to_column_id ?? i}`}>
              <Tag cor="amarelo">{t(`f5.sug.titulo.${s.kind}`)}</Tag>
              <p>{fraseDaSugestao(s, tr)}</p>
              <Exemplos cartoes={s.examples} />
            </li>
          ))}
        </ul>
      )}
    </div>
  )
}

/** As chaves dos cartoes de exemplo, cada uma abrindo o cartao. */
export function Exemplos({ cartoes, rotulo }: { cartoes: (CartaoDeExemplo & { age_days?: number | null })[]; rotulo?: string }) {
  const { t, numero } = useT()
  const { rotaDoCartao } = useNagare()
  if (cartoes.length === 0) return null
  return (
    <p className="mini ng-f5-exemplos">
      {rotulo ?? t('f5.fr.exemplos')}{' '}
      {cartoes.map((c, i) => (
        <span key={c.id}>
          {i > 0 && ', '}
          {c.key ? (
            <Link to={rotaDoCartao(c.key)} title={c.title ?? undefined}>
              {c.key}
            </Link>
          ) : (
            <span title={c.title ?? undefined}>{c.title ?? '?'}</span>
          )}
          {c.age_days != null && <> ({t('f5.xmr.idade', { n: numero(c.age_days, 1) })})</>}
        </span>
      ))}
    </p>
  )
}

const CAIXA = { minima: 96, altura: 62, folga: 18, margem: 8 }

/**
 * As colunas do quadro em fila, cada uma com quantos entraram e quantos passaram direto; os
 * saltos em arcos por cima e as voltas por baixo, mais grossos com mais cartoes. Em tela
 * estreita a fila rola de lado (nada quebra).
 */
function DiagramaDoFluxo({ dados }: { dados: FluxoReal }) {
  const { t, numero } = useT()
  const id = useId().replace(/:/g, '')
  const colunas = dados.columns
  const arcos = arcosDoFluxo(colunas, dados.graph)
  const saltos = arcos.filter((a) => a.tipo === 'skip')
  const voltas = arcos.filter((a) => a.tipo === 'back')
  const alcance = (lista: typeof arcos) => Math.max(0, ...lista.map((a) => Math.abs(a.para - a.de)))
  const alturaDoArco = (lista: typeof arcos) => (lista.length ? 22 + 12 * Math.min(5, alcance(lista)) : CAIXA.margem)
  const acima = alturaDoArco(saltos)
  const abaixo = alturaDoArco(voltas)
  const altura = acima + CAIXA.altura + abaixo
  const nomeDe = (c: ColunaDoFluxoReal | undefined) => c?.name ?? '?'
  const descricaoDoArco = (a: (typeof arcos)[number]) =>
    t('f5.fr.aresta', {
      tipo: t(a.tipo === 'skip' ? 'f5.fr.salto' : 'f5.fr.volta'),
      de: nomeDe(colunas[a.de]),
      para: nomeDe(colunas[a.para]),
      n: numero(a.cartoes, 0),
    })
  const itens = [
    ...colunas.map((c) =>
      t('f5.fr.coluna_item', { coluna: nomeDe(c), entraram: numero(c.entered, 0), direto: numero(c.crossed_without_stopping, 0) }),
    ),
    ...arcos.map(descricaoDoArco),
  ]
  return (
    <Figura
      titulo={t('f5.fr.colunas')}
      nota={arcos.length ? t('f5.fr.colunas_nota') : t('f5.fr.sem_arcos')}
      legenda={[
        { chave: 'skip', rotulo: t('f5.fr.salto'), cor: 'var(--amber)', forma: 'quadrado' },
        { chave: 'back', rotulo: t('f5.fr.volta'), cor: 'var(--red)', forma: 'quadrado' },
        { chave: 'compromisso', rotulo: t('f5.fr.compromisso'), cor: 'var(--navy)', forma: 'quadrado' },
      ]}
      vazio={colunas.length === 0}
      itens={itens}
    >
      {({ largura, foco, focar }) => {
        const n = colunas.length
        const livre = (largura - 2 * CAIXA.margem - CAIXA.folga * (n - 1)) / Math.max(1, n)
        const caixa = Math.max(CAIXA.minima, livre)
        const total = Math.max(largura, 2 * CAIXA.margem + n * caixa + CAIXA.folga * (n - 1))
        const x = (i: number) => CAIXA.margem + i * (caixa + CAIXA.folga)
        const centro = (i: number) => x(i) + caixa / 2
        const caracteres = Math.max(6, Math.floor((caixa - 12) / 6.8))
        const cortar = (texto: string) => (texto.length > caracteres ? `${texto.slice(0, caracteres - 1)}…` : texto)
        const baseDasCaixas = acima + CAIXA.altura
        const caminho = (a: (typeof arcos)[number]) => {
          const desvio = 8
          const alto = (a.tipo === 'skip' ? acima : abaixo) - 6
          const subida = Math.min(alto, 14 + 12 * Math.abs(a.para - a.de))
          if (a.tipo === 'skip') {
            const x1 = centro(a.de) + desvio
            const x2 = centro(a.para) - desvio
            return `M${x1},${acima}Q${(x1 + x2) / 2},${acima - 2 * subida} ${x2},${acima}`
          }
          const x1 = centro(a.de) - desvio
          const x2 = centro(a.para) + desvio
          return `M${x1},${baseDasCaixas}Q${(x1 + x2) / 2},${baseDasCaixas + 2 * subida} ${x2},${baseDasCaixas}`
        }
        return (
          <div className="ng-f5-rolagem">
            <svg width={total} height={altura} role="img" aria-label={t('f5.fr.colunas')}>
              <defs>
                <marker id={`${id}-salto`} viewBox="0 0 10 10" refX="9" refY="5" markerWidth="8" markerHeight="8" markerUnits="userSpaceOnUse" orient="auto">
                  <path d="M0,0L10,5L0,10Z" fill="var(--amber)" />
                </marker>
                <marker id={`${id}-volta`} viewBox="0 0 10 10" refX="9" refY="5" markerWidth="8" markerHeight="8" markerUnits="userSpaceOnUse" orient="auto">
                  <path d="M0,0L10,5L0,10Z" fill="var(--red)" />
                </marker>
                <marker id={`${id}-segue`} viewBox="0 0 10 10" refX="9" refY="5" markerWidth="7" markerHeight="7" markerUnits="userSpaceOnUse" orient="auto">
                  <path d="M0,0L10,5L0,10Z" fill="var(--muted)" />
                </marker>
              </defs>
              {colunas.slice(0, -1).map((c, i) => (
                <line
                  key={`segue-${c.id}`}
                  x1={x(i) + caixa + 2}
                  x2={x(i + 1) - 2}
                  y1={acima + CAIXA.altura / 2}
                  y2={acima + CAIXA.altura / 2}
                  stroke="var(--muted)"
                  strokeWidth={1.2}
                  markerEnd={`url(#${id}-segue)`}
                />
              ))}
              {arcos.map((a, k) => (
                <path
                  key={`${a.tipo}-${a.de}-${a.para}`}
                  d={caminho(a)}
                  fill="none"
                  stroke={a.tipo === 'skip' ? 'var(--amber)' : 'var(--red)'}
                  strokeWidth={a.espessura}
                  strokeLinecap="round"
                  opacity={foco === null || foco === n + k ? 0.9 : 0.3}
                  markerEnd={`url(#${id}-${a.tipo === 'skip' ? 'salto' : 'volta'})`}
                  onMouseEnter={() => focar(n + k)}
                  onMouseLeave={() => focar(null)}
                >
                  <title>{descricaoDoArco(a)}</title>
                </path>
              ))}
              {colunas.map((c, i) => (
                <g key={c.id} onMouseEnter={() => focar(i)} onMouseLeave={() => focar(null)} opacity={foco === null || foco === i || foco >= n ? 1 : 0.55}>
                  <title>{itens[i]}</title>
                  <rect
                    x={x(i)}
                    y={acima}
                    width={caixa}
                    height={CAIXA.altura}
                    rx={6}
                    fill="var(--card)"
                    stroke={c.is_commitment_point ? 'var(--navy)' : 'var(--line)'}
                    strokeWidth={c.is_commitment_point ? 2.2 : 1}
                  />
                  <text x={centro(i)} y={acima + 18} textAnchor="middle" className="ng-f5-caixa-nome">
                    {cortar(nomeDe(c))}
                  </text>
                  <text x={centro(i)} y={acima + 36} textAnchor="middle" className="ng-eixo">
                    {t('f5.fr.entraram', { n: numero(c.entered, 0) })}
                  </text>
                  <text x={centro(i)} y={acima + 52} textAnchor="middle" className="ng-eixo">
                    {t('f5.fr.direto', { n: numero(c.crossed_without_stopping, 0) })}
                  </text>
                </g>
              ))}
            </svg>
          </div>
        )
      }}
    </Figura>
  )
}
