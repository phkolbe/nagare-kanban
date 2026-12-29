/** Por o projeto em espera e voltar dela (NGK-245 e NGK-149): a fase fica guardada. */

import { useState } from 'react'
import { Aviso } from '@pampufa/ui'

import { useAvisos } from '../../componentes/Avisos'
import { Obrigatorio, conferirObrigatorios } from '../../componentes/Obrigatorio'
import { Janela } from '../../componentes/Sobreposicao'
import { mensagemDeErro, useT } from '../../i18n'
import { useGravarNoPortfolio } from './consultas'
import { passaDoLimite, type Portfolio, type ProjetoNoPortfolio } from './regras'

export function JanelaEspera({
  projeto,
  portfolio,
  fechar,
}: {
  projeto: ProjetoNoPortfolio
  portfolio: Portfolio
  fechar: () => void
}) {
  const { t } = useT()
  const avisar = useAvisos()
  const [motivo, setMotivo] = useState('')
  // A direcao fica a do momento em que a janela abriu: gravar muda o projeto por baixo dela.
  const [voltando] = useState(projeto.status === 'on_hold')
  const fase = portfolio.phases.find((f) => f.id === projeto.phase_id) ?? null
  const cheia = voltando && fase !== null && passaDoLimite(fase)
  const bloqueado = cheia && portfolio.limit_policy === 'block'
  const gravar = useGravarNoPortfolio(() => {
    avisar(t(voltando ? 'portfolio.voltou_espera' : 'portfolio.foi_espera', { projeto: projeto.name }), 'ok')
    fechar()
  })
  const numeros = { fase: fase?.label ?? '', n: fase?.count ?? 0, limite: fase?.limit_max ?? 0 }
  return (
    <Janela
      titulo={t(voltando ? 'portfolio.voltar_espera_titulo' : 'portfolio.em_espera_titulo', { projeto: projeto.name })}
      fechar={fechar}
      rodape={
        <>
          <button className="btn" type="submit" form="form-espera" disabled={gravar.isPending || bloqueado}>
            {t(voltando ? 'portfolio.voltar_espera' : 'portfolio.em_espera')}
          </button>
          <button className="btn ghost" type="button" onClick={fechar}>
            {t('comum.cancelar')}
          </button>
        </>
      }
    >
      <form
        id="form-espera"
        noValidate
        onSubmit={(e) => {
          e.preventDefault()
          if (bloqueado || !conferirObrigatorios(e.currentTarget)) return
          gravar.mutate({
            caminho: `/projects/${projeto.id}`,
            metodo: 'PATCH',
            corpo: voltando
              ? { status: 'active', phase_reason: motivo.trim() || null }
              : { status: 'on_hold', on_hold_reason: motivo.trim() || null },
          })
        }}
      >
        <p>
          {!voltando
            ? t('portfolio.em_espera_texto')
            : fase
              ? t('portfolio.voltar_espera_texto', numeros)
              : t('portfolio.voltar_espera_sem_fase')}
        </p>
        {cheia && (
          <Aviso tipo={bloqueado ? 'erro' : 'alerta'}>
            {t(bloqueado ? 'portfolio.porque.bloqueado' : 'portfolio.porque.limite', numeros)}
          </Aviso>
        )}
        {!bloqueado && (
          <label className="campo">
            <span>
              {t(cheia ? 'portfolio.motivo' : 'portfolio.motivo_opcional')}
              {cheia && <Obrigatorio />}
            </span>
            <input
              value={motivo}
              maxLength={voltando ? 500 : 300}
              required={cheia}
              pattern={cheia ? '.*\\S.*' : undefined}
              autoFocus
              onChange={(e) => setMotivo(e.target.value)}
            />
          </label>
        )}
      </form>
      {gravar.isError && <Aviso tipo="erro">{mensagemDeErro(gravar.error, t)}</Aviso>}
    </Janela>
  )
}
