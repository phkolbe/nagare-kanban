/**
 * As fases do portfolio (NGK-149, PF5 e PF6): renomear, tirar, acrescentar, mudar a ordem, o
 * limite de cada uma e o que acontece quando ele passa. Grava a lista inteira de uma vez.
 */

import { useState } from 'react'
import { Aviso } from '@pampufa/ui'

import { useAvisos } from '../../componentes/Avisos'
import { Janela } from '../../componentes/Sobreposicao'
import { anunciar } from '../../componentes/anunciar'
import { mensagemDeErro, useT } from '../../i18n'
import { useGravarNoPortfolio } from './consultas'
import { erroDasFases, mudarDeLugar, paraEditar, paraGravar, type FaseEditada, type Portfolio, type SituacaoDaFase } from './regras'

const SITUACOES: SituacaoDaFase[] = ['discovery', 'active', 'closed']
const MAXIMO = 12

export function EditorFases({ portfolio, fechar }: { portfolio: Portfolio; fechar: () => void }) {
  const { t } = useT()
  const avisar = useAvisos()
  const [fases, setFases] = useState(() => paraEditar(portfolio.phases))
  const [politica, setPolitica] = useState(portfolio.limit_policy)
  const erro = erroDasFases(fases)
  const pronto = () => {
    avisar(t('portfolio.ed.salvou'), 'ok')
    fechar()
  }
  const gravarPolitica = useGravarNoPortfolio(pronto)
  const gravar = useGravarNoPortfolio(() => {
    if (politica === portfolio.limit_policy) pronto()
    else gravarPolitica.mutate({ caminho: '/portfolio/settings', metodo: 'PATCH', corpo: { limit_policy: politica } })
  })
  const mudar = (chave: string, campos: Partial<FaseEditada>) =>
    setFases((atuais) => atuais.map((f) => (f.chave === chave ? { ...f, ...campos } : f)))
  const marcar = (chave: string, campo: 'compromisso' | 'entrega') =>
    setFases((atuais) => atuais.map((f) => ({ ...f, [campo]: f.chave === chave })))
  const andar = (i: number, passo: -1 | 1) => {
    setFases(mudarDeLugar(fases, i, i + passo))
    anunciar(t('a11y.item_posicao', { nome: fases[i]!.nome, n: i + passo + 1, total: fases.length }))
  }
  const acrescentar = () => {
    // Entra no fim das abertas, antes dos encerramentos.
    const fim = fases.findIndex((f) => f.status === 'closed')
    const nova: FaseEditada = {
      chave: `nova-${Date.now()}`,
      id: null,
      nome: '',
      padrao: null,
      status: 'active',
      limite: '',
      compromisso: false,
      entrega: false,
      projetos: 0,
    }
    setFases(fim < 0 ? [...fases, nova] : [...fases.slice(0, fim), nova, ...fases.slice(fim)])
  }
  const falha = gravar.error ?? gravarPolitica.error
  const ocupado = gravar.isPending || gravarPolitica.isPending

  return (
    <Janela
      titulo={t('portfolio.editar_titulo')}
      fechar={fechar}
      largura={860}
      rodape={
        <>
          <button
            className="btn"
            type="button"
            disabled={ocupado || erro !== null}
            onClick={() => gravar.mutate({ caminho: '/portfolio/phases', metodo: 'PUT', corpo: { phases: paraGravar(fases) } })}
          >
            {t('comum.salvar')}
          </button>
          <button className="btn ghost" type="button" onClick={fechar}>
            {t('comum.cancelar')}
          </button>
        </>
      }
    >
      <ol className="ng-pf-editor">
        {fases.map((f, i) => {
          const nome = f.nome.trim() || t('portfolio.ed.nova')
          return (
            <li key={f.chave}>
              <label className="ng-pf-ed-nome">
                <span>{t('portfolio.ed.nome')}</span>
                <input
                  value={f.nome}
                  maxLength={80}
                  autoFocus={f.id === null && !f.nome}
                  placeholder={t('portfolio.ed.nova')}
                  onChange={(e) => mudar(f.chave, { nome: e.target.value })}
                />
              </label>
              <label>
                <span>{t('portfolio.ed.situacao')}</span>
                <select
                  value={f.status}
                  disabled={f.projetos > 0}
                  title={f.projetos > 0 ? t('portfolio.ed.com_projeto') : undefined}
                  onChange={(e) => {
                    const status = e.target.value as SituacaoDaFase
                    mudar(f.chave, { status, ...(status === 'active' ? {} : { compromisso: false, entrega: false }) })
                  }}
                >
                  {SITUACOES.map((s) => (
                    <option key={s} value={s}>
                      {t(`portfolio.ed.situacao.${s}`)}
                    </option>
                  ))}
                </select>
              </label>
              <label className="ng-pf-ed-limite">
                <span>{t('portfolio.ed.limite')}</span>
                <input
                  type="number"
                  min={1}
                  max={999}
                  inputMode="numeric"
                  value={f.status === 'closed' ? '' : f.limite}
                  disabled={f.status === 'closed'}
                  placeholder={t('portfolio.ed.sem_limite')}
                  onChange={(e) => {
                    const n = Math.min(999, Math.floor(Number(e.target.value)))
                    mudar(f.chave, { limite: n >= 1 ? String(n) : '' })
                  }}
                />
              </label>
              <span className="ng-pf-ed-pontos">
                <label className="ng-alternar">
                  <input
                    type="radio"
                    name="ng-pf-compromisso"
                    checked={f.compromisso}
                    disabled={f.status !== 'active'}
                    onChange={() => marcar(f.chave, 'compromisso')}
                  />
                  {t('portfolio.ed.compromisso')}
                </label>
                <label className="ng-alternar">
                  <input
                    type="radio"
                    name="ng-pf-entrega"
                    checked={f.entrega}
                    disabled={f.status !== 'active'}
                    onChange={() => marcar(f.chave, 'entrega')}
                  />
                  {t('portfolio.ed.entrega')}
                </label>
              </span>
              <span className="ng-pf-ed-acoes">
                <button type="button" className="btn sm ghost" disabled={i === 0} aria-label={t('portfolio.ed.subir', { fase: nome })} onClick={() => andar(i, -1)}>
                  <span aria-hidden="true">↑</span>
                </button>
                <button
                  type="button"
                  className="btn sm ghost"
                  disabled={i === fases.length - 1}
                  aria-label={t('portfolio.ed.descer', { fase: nome })}
                  onClick={() => andar(i, 1)}
                >
                  <span aria-hidden="true">↓</span>
                </button>
                <button
                  type="button"
                  className="btn sm ghost"
                  disabled={f.projetos > 0}
                  title={f.projetos > 0 ? t('portfolio.ed.com_projeto') : undefined}
                  aria-label={t('portfolio.ed.tirar', { fase: nome })}
                  onClick={() => setFases(fases.filter((x) => x.chave !== f.chave))}
                >
                  <span aria-hidden="true">×</span>
                </button>
              </span>
            </li>
          )
        })}
      </ol>
      {fases.some((f) => f.projetos > 0) && <p className="mini">{t('portfolio.ed.com_projeto')}</p>}
      {fases.length < MAXIMO && (
        <button type="button" className="btn sm sec" onClick={acrescentar}>
          {t('portfolio.ed.acrescentar')}
        </button>
      )}
      <label className="campo ng-pf-politica">
        <span>{t('portfolio.ed.politica')}</span>
        <select value={politica} onChange={(e) => setPolitica(e.target.value as Portfolio['limit_policy'])}>
          <option value="signal">{t('portfolio.ed.politica.signal')}</option>
          <option value="block">{t('portfolio.ed.politica.block')}</option>
        </select>
      </label>
      <div aria-live="polite">{erro && <Aviso tipo="erro">{t(`portfolio.ed.erro.${erro}`)}</Aviso>}</div>
      {falha && <Aviso tipo="erro">{mensagemDeErro(falha, t)}</Aviso>}
    </Janela>
  )
}
