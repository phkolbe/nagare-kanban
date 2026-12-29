/**
 * O portfolio (NGK-149, decisoes-nagare §38): os projetos por fase e o que espera uma pessoa. So
 * no Nagare sozinho, e so com a flag `project_portfolio` ligada. `?projeto=<id>` abre a historia.
 */

import { useState } from 'react'
import { Link, NavLink, useSearchParams } from 'react-router-dom'
import { Cabecalho, Carregando, ErroDeApi, Tag, Vazio } from '@pampufa/ui'

import { useNagare } from '../../app/contexto'
import { useT } from '../../i18n'
import { usePortfolio, usePortfolioLigado } from './consultas'
import { EditorFases } from './EditorFases'
import { FilaDeEspera } from './FilaDeEspera'
import { GavetaProjeto } from './GavetaProjeto'
import { JanelaEspera } from './JanelaEspera'
import { JanelaMover } from './JanelaMover'
import { JanelaPosicionar } from './JanelaPosicionar'
import { QuadroDeFases } from './QuadroDeFases'
import type { Portfolio, ProjetoNoPortfolio } from './regras'

export function TelaPortfolio({ fila = false }: { fila?: boolean }) {
  const { t, eu } = useT()
  const { rota } = useNagare()
  const ligado = usePortfolioLigado()
  const portfolio = usePortfolio()
  const [editar, setEditar] = useState(false)
  if (!eu) return <Carregando texto={t('comum.carregando')} />
  return (
    <>
      <Cabecalho
        kicker={t('quadro.kicker')}
        titulo={t('portfolio.titulo')}
        descricao={t('portfolio.descricao')}
        acoes={
          !fila && portfolio.data?.can_edit ? (
            <button type="button" className="btn sm sec" onClick={() => setEditar(true)}>
              {t('portfolio.editar')}
            </button>
          ) : undefined
        }
      />
      {!ligado ? (
        <section className="card">
          <Vazio titulo={t('portfolio.desligado')} />
          <p>
            <Link className="link" to={rota('projetos')}>
              {t('portfolio.ir_projetos')}
            </Link>
          </p>
        </section>
      ) : (
        <>
          <nav className="abas" aria-label={t('portfolio.telas')}>
            <NavLink end to={rota('portfolio')}>
              {t('portfolio.aba.fases')}
            </NavLink>
            <NavLink to={rota('portfolio/espera')}>{t('portfolio.aba.fila')}</NavLink>
          </nav>
          {fila ? (
            <FilaDeEspera />
          ) : portfolio.isPending ? (
            <Carregando texto={t('comum.carregando')} />
          ) : portfolio.isError ? (
            <ErroDeApi erro={portfolio.error} />
          ) : (
            <PorFase portfolio={portfolio.data} />
          )}
        </>
      )}
      {editar && portfolio.data && <EditorFases portfolio={portfolio.data} fechar={() => setEditar(false)} />}
    </>
  )
}

function PorFase({ portfolio }: { portfolio: Portfolio }) {
  const { t } = useT()
  const [busca, setBusca] = useSearchParams()
  const [movendo, setMovendo] = useState<{ projeto: ProjetoNoPortfolio; destino?: string } | null>(null)
  const [posicionando, setPosicionando] = useState<string | null>(null)
  const [pulados, setPulados] = useState<string[]>([])
  const [esperando, setEsperando] = useState<ProjetoNoPortfolio | null>(null)
  const todos = [...portfolio.projects, ...portfolio.to_place]
  const aberto = todos.find((p) => p.id === busca.get('projeto'))
  const abrir = (id: string | null) =>
    setBusca(
      (atual) => {
        const nova = new URLSearchParams(atual)
        if (id) nova.set('projeto', id)
        else nova.delete('projeto')
        return nova
      },
      { replace: true },
    )
  const semFase = portfolio.to_place
  const atual = semFase.find((p) => p.id === posicionando)
  // O proximo sem fase, sem voltar aos que a pessoa pulou nesta passada.
  const seguinte = semFase.find((p) => p.id !== posicionando && !pulados.includes(p.id))
  const parar = () => {
    setPosicionando(null)
    setPulados([])
  }

  return (
    <>
      {semFase.length > 0 && (
        <section className="card ng-pf-sem-fase" aria-label={t('portfolio.a_posicionar')}>
          <h2>
            {t('portfolio.a_posicionar')} <span className="mini">({semFase.length})</span>
          </h2>
          <p className="mini">{t(portfolio.can_edit ? 'portfolio.a_posicionar_texto' : 'portfolio.a_posicionar_leitura')}</p>
          <ul>
            {semFase.map((p) => (
              <li key={p.id}>
                <button type="button" className="ng-pf-nome" onClick={() => abrir(p.id)}>
                  <span className="ng-chave">{p.key}</span> {p.name}
                </button>
                <Tag cor={p.status === 'on_hold' ? 'amarelo' : 'cinza'}>{t(`projeto.situacao.${p.status}`)}</Tag>
                {portfolio.can_edit && (
                  <button
                    type="button"
                    className="btn sm sec"
                    aria-label={t('portfolio.posicionar_nome', { projeto: p.name })}
                    onClick={() => setPosicionando(p.id)}
                  >
                    {t('portfolio.posicionar')}
                  </button>
                )}
              </li>
            ))}
          </ul>
        </section>
      )}
      <QuadroDeFases portfolio={portfolio} abrir={(p) => abrir(p.id)} mover={(projeto, destino) => setMovendo({ projeto, destino })} />
      {aberto && (
        <GavetaProjeto
          key={aberto.id}
          projeto={aberto}
          portfolio={portfolio}
          mover={() => setMovendo({ projeto: aberto })}
          esperar={() => setEsperando(aberto)}
          posicionar={() => setPosicionando(aberto.id)}
          fechar={() => abrir(null)}
        />
      )}
      {movendo && (
        <JanelaMover projeto={movendo.projeto} portfolio={portfolio} destinoInicial={movendo.destino} fechar={() => setMovendo(null)} />
      )}
      {atual && (
        <JanelaPosicionar
          key={atual.id}
          projeto={atual}
          portfolio={portfolio}
          proximo={
            seguinte
              ? () => {
                  setPulados([...pulados, atual.id])
                  setPosicionando(seguinte.id)
                }
              : null
          }
          fechar={parar}
        />
      )}
      {esperando && <JanelaEspera projeto={esperando} portfolio={portfolio} fechar={() => setEsperando(null)} />}
    </>
  )
}
