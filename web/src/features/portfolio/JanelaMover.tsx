/**
 * Mover um projeto de fase (NGK-149, PF6 e PF7): solto pelo arrasto (a fase ja vem escolhida) ou
 * pelo botao Mover. A janela diz antes o que a API vai pedir: o motivo para voltar, encerrar ou
 * passar do limite, como o projeto terminou, e os cartoes que ainda seguram o encerramento.
 */

import { useState } from 'react'
import { Aviso, Carregando } from '@pampufa/ui'

import { useAvisos } from '../../componentes/Avisos'
import { Obrigatorio, conferirObrigatorios } from '../../componentes/Obrigatorio'
import { Janela } from '../../componentes/Sobreposicao'
import { mensagemDeErro, useT } from '../../i18n'
import { useGravarNoPortfolio, useHistoria } from './consultas'
import { CartoesEmAndamento, OpcoesDeFase } from './partes'
import { motivosDoMovimento, type Fim, type Portfolio, type ProjetoNoPortfolio } from './regras'

export function JanelaMover({
  projeto,
  portfolio,
  destinoInicial = '',
  fechar,
}: {
  projeto: ProjetoNoPortfolio
  portfolio: Portfolio
  destinoInicial?: string
  fechar: () => void
}) {
  const { t } = useT()
  const avisar = useAvisos()
  const [motivo, setMotivo] = useState('')
  const [fim, setFim] = useState<Fim>('done')
  // Em espera, so encerrar: o projeto guarda a fase ate voltar (vale tambem para o arrasto).
  const emEspera = projeto.status === 'on_hold'
  const opcoes = portfolio.phases.filter((f) => f.id !== projeto.phase_id && (!emEspera || f.status === 'closed'))
  const [destinoId, setDestinoId] = useState(opcoes.some((f) => f.id === destinoInicial) ? destinoInicial : '')
  const origem = portfolio.phases.find((f) => f.id === projeto.phase_id) ?? null
  const destino = portfolio.phases.find((f) => f.id === destinoId) ?? null
  const encerrando = destino?.status === 'closed'
  const porque = destino ? motivosDoMovimento(origem, destino) : []
  const bloqueado = porque.includes('limite') && portfolio.limit_policy === 'block'
  const historia = useHistoria(projeto.id)
  const jaEncerrado = origem?.status === 'closed'
  const faltam = encerrando && !jaEncerrado ? (historia.data?.cards_in_progress ?? []) : []
  const gravar = useGravarNoPortfolio(() => {
    avisar(t('portfolio.moveu', { projeto: projeto.name, fase: destino?.label ?? '' }), 'ok')
    fechar()
  })
  const impede = !destino || bloqueado || faltam.length > 0 || (encerrando && historia.isPending)

  return (
    <Janela
      titulo={t('portfolio.mover_titulo', { projeto: projeto.name })}
      fechar={fechar}
      rodape={
        <>
          <button className="btn" type="submit" form="form-mover-projeto" disabled={gravar.isPending || impede}>
            {t('portfolio.mover')}
          </button>
          <button className="btn ghost" type="button" onClick={fechar}>
            {t('comum.cancelar')}
          </button>
        </>
      }
    >
      <form
        id="form-mover-projeto"
        noValidate
        onSubmit={(e) => {
          e.preventDefault()
          if (impede || !conferirObrigatorios(e.currentTarget)) return
          if (porque.length > 0 && !motivo.trim()) return
          gravar.mutate({
            caminho: `/projects/${projeto.id}/phase`,
            metodo: 'POST',
            corpo: { phase_id: destinoId, reason: motivo.trim() || null, ...(encerrando ? { outcome: fim } : {}) },
          })
        }}
      >
        {emEspera && <Aviso tipo="info">{t('portfolio.porque.em_espera')}</Aviso>}
        <label className="campo">
          <span>
            {t('portfolio.para')}
            <Obrigatorio />
          </span>
          <select value={destinoId} required autoFocus={!destinoId} onChange={(e) => setDestinoId(e.target.value)}>
            <option value="" disabled>
              {t('portfolio.escolha_fase')}
            </option>
            <OpcoesDeFase fases={opcoes} />
          </select>
        </label>
        {/* O que a fase escolhida significa, lido quando ela muda. */}
        <div aria-live="polite">
          {destino && (
            <>
              {porque.includes('limite') && (
                <Aviso tipo={bloqueado ? 'erro' : 'alerta'}>
                  {t(bloqueado ? 'portfolio.porque.bloqueado' : 'portfolio.porque.limite', {
                    fase: destino.label,
                    n: destino.count,
                    limite: destino.limit_max ?? 0,
                  })}
                </Aviso>
              )}
              {encerrando && historia.isPending && <Carregando texto={t('comum.carregando')} />}
              {faltam.length > 0 ? (
                <Aviso tipo="alerta">
                  {faltam.length === 1 ? t('portfolio.falta_um') : t('portfolio.faltam', { n: faltam.length })}
                </Aviso>
              ) : (
                encerrando && <p className="mini">{t('portfolio.porque.fechar')}</p>
              )}
              {porque.includes('voltar') && <p className="mini">{t('portfolio.porque.voltar')}</p>}
              {!porque.includes('voltar') && destino.is_commitment && !projeto.phase_committed_at && (
                <p className="mini">{t('portfolio.porque.compromisso')}</p>
              )}
              {!porque.includes('voltar') && destino.is_delivery && !projeto.phase_delivered_at && (
                <p className="mini">{t('portfolio.porque.entrega')}</p>
              )}
            </>
          )}
        </div>
        {faltam.length > 0 && <CartoesEmAndamento cartoes={faltam} />}
        {encerrando && faltam.length === 0 && <ComoTerminou fim={fim} mudar={setFim} />}
        {destino && !bloqueado && faltam.length === 0 && (
          <label className="campo">
            <span>
              {t(porque.length > 0 ? 'portfolio.motivo' : 'portfolio.motivo_opcional')}
              {porque.length > 0 && <Obrigatorio />}
            </span>
            <input
              value={motivo}
              maxLength={500}
              required={porque.length > 0}
              // Só espaços não é motivo.
              pattern={porque.length > 0 ? '.*\\S.*' : undefined}
              autoFocus={destinoId === destinoInicial}
              onChange={(e) => setMotivo(e.target.value)}
            />
          </label>
        )}
      </form>
      {gravar.isError && <Aviso tipo="erro">{mensagemDeErro(gravar.error, t)}</Aviso>}
    </Janela>
  )
}

export function ComoTerminou({ fim, mudar }: { fim: Fim; mudar: (fim: Fim) => void }) {
  const { t } = useT()
  return (
    <fieldset className="ng-pf-fim">
      <legend>{t('portfolio.como_terminou')}</legend>
      {(['done', 'cancelled'] as const).map((f) => (
        <label key={f} className="ng-alternar">
          <input type="radio" name="fim-do-projeto" checked={fim === f} onChange={() => mudar(f)} />
          {t(`portfolio.fim.${f}`)}
        </label>
      ))}
    </fieldset>
  )
}
