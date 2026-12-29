/**
 * Dizer em que fase esta um projeto que ja existia (NGK-149, PF11), com as datas reais que a
 * pessoa souber. A mesma janela corrige depois as datas informadas (`corrigir`).
 */

import { useState } from 'react'
import { Aviso } from '@pampufa/ui'

import { useAvisos } from '../../componentes/Avisos'
import { Janela } from '../../componentes/Sobreposicao'
import { mensagemDeErro, useT } from '../../i18n'
import { useGravarNoPortfolio, useHistoria } from './consultas'
import { ComoTerminou } from './JanelaMover'
import { CartoesEmAndamento, OpcoesDeFase, hojeLocal, useDia } from './partes'
import { dataErrada, fasesComData, type FaseDoPortfolio, type Fim, type Portfolio, type ProjetoNoPortfolio } from './regras'

function CamposDeData({
  fases,
  datas,
  mudar,
}: {
  fases: FaseDoPortfolio[]
  datas: Record<string, string>
  mudar: (datas: Record<string, string>) => void
}) {
  const { t } = useT()
  const hoje = hojeLocal()
  const errada = dataErrada(fases, datas, hoje)
  const nome = fases.find((f) => f.id === errada?.fase)?.label ?? ''
  return (
    <fieldset className="ng-pf-datas">
      <legend>{t('portfolio.datas')}</legend>
      <p className="mini" id="ng-pf-datas-dica">
        {t('portfolio.datas_dica')}
      </p>
      {fases.map((f) => (
        <label key={f.id}>
          <span>{f.label}</span>
          <input
            type="date"
            max={hoje}
            value={datas[f.id] ?? ''}
            aria-describedby="ng-pf-datas-dica"
            aria-invalid={errada?.fase === f.id || undefined}
            onChange={(e) => mudar({ ...datas, [f.id]: e.target.value })}
          />
        </label>
      ))}
      <div aria-live="polite">
        {errada && <Aviso tipo="erro">{t(errada.erro === 'futuro' ? 'portfolio.data_futuro' : 'portfolio.data_ordem', { fase: nome })}</Aviso>}
      </div>
    </fieldset>
  )
}

const soPreenchidas = (fases: FaseDoPortfolio[], datas: Record<string, string>) =>
  Object.fromEntries(fases.filter((f) => datas[f.id]).map((f) => [f.id, datas[f.id]!]))

export function JanelaPosicionar({
  projeto,
  portfolio,
  proximo,
  fechar,
}: {
  projeto: ProjetoNoPortfolio
  portfolio: Portfolio
  /** O proximo sem fase, para posicionar todos em sequencia (`null`: este e o ultimo). */
  proximo: (() => void) | null
  fechar: () => void
}) {
  const { t } = useT()
  const dia = useDia()
  const avisar = useAvisos()
  const [faseId, setFaseId] = useState(projeto.suggested_phase_id ?? portfolio.phases[0]!.id)
  const [datas, setDatas] = useState<Record<string, string>>({})
  const [fim, setFim] = useState<Fim>(projeto.status === 'cancelled' ? 'cancelled' : 'done')
  const fase = portfolio.phases.find((f) => f.id === faseId)!
  const comData = fasesComData(portfolio.phases, faseId)
  const jaEncerrado = projeto.status === 'done' || projeto.status === 'cancelled'
  const historia = useHistoria(projeto.id)
  const faltam = fase.status === 'closed' && !jaEncerrado ? (historia.data?.cards_in_progress ?? []) : []
  const gravar = useGravarNoPortfolio(() => {
    avisar(t('portfolio.posicionou', { projeto: projeto.name, fase: fase.label }), 'ok')
    if (proximo) proximo()
    else fechar()
  })
  const impede = faltam.length > 0 || dataErrada(comData, datas, hojeLocal()) !== null
  const restam = portfolio.to_place.length

  return (
    <Janela
      titulo={t('portfolio.posicionar_titulo', { projeto: projeto.name })}
      fechar={fechar}
      rodape={
        <>
          <button className="btn" type="submit" form="form-posicionar" disabled={gravar.isPending || impede}>
            {t(proximo ? 'portfolio.salvar_proximo' : 'comum.salvar')}
          </button>
          {proximo && (
            <button className="btn sec" type="button" disabled={gravar.isPending} onClick={proximo}>
              {t('portfolio.pular')}
            </button>
          )}
          <button className="btn ghost" type="button" onClick={fechar}>
            {t('comum.fechar')}
          </button>
        </>
      }
    >
      <p className="mini">
        <span className="ng-chave">{projeto.key}</span>{' '}
        {t('portfolio.pistas', {
          situacao: t(`projeto.situacao.${projeto.status}`),
          andamento: projeto.in_flight_count,
          entregues: projeto.delivered_count,
          criado: projeto.created_at ? dia(projeto.created_at) : '—',
        })}{' '}
        {restam > 1 ? t('portfolio.posicionar_falta', { n: restam }) : t('portfolio.posicionar_ultimo')}.
      </p>
      <form
        id="form-posicionar"
        noValidate
        onSubmit={(e) => {
          e.preventDefault()
          if (impede) return
          gravar.mutate({
            caminho: `/projects/${projeto.id}/position`,
            metodo: 'POST',
            corpo: {
              phase_id: faseId,
              dates: soPreenchidas(comData, datas),
              ...(fase.status === 'closed' ? { outcome: fim } : {}),
            },
          })
        }}
      >
        <label className="campo">
          <span>{t('portfolio.fase')}</span>
          <select value={faseId} autoFocus onChange={(e) => setFaseId(e.target.value)}>
            <OpcoesDeFase fases={portfolio.phases} />
          </select>
        </label>
        {fase.status === 'closed' && <ComoTerminou fim={fim} mudar={setFim} />}
        <div aria-live="polite">
          {faltam.length > 0 && (
            <Aviso tipo="alerta">{faltam.length === 1 ? t('portfolio.falta_um') : t('portfolio.faltam', { n: faltam.length })}</Aviso>
          )}
        </div>
        {faltam.length > 0 ? <CartoesEmAndamento cartoes={faltam} /> : <CamposDeData fases={comData} datas={datas} mudar={setDatas} />}
      </form>
      {gravar.isError && <Aviso tipo="erro">{mensagemDeErro(gravar.error, t)}</Aviso>}
    </Janela>
  )
}

export function JanelaCorrigirDatas({
  projeto,
  fases,
  posicionadaEm,
  iniciais,
  fechar,
}: {
  projeto: ProjetoNoPortfolio
  fases: FaseDoPortfolio[]
  posicionadaEm: string
  iniciais: Record<string, string>
  fechar: () => void
}) {
  const { t } = useT()
  const avisar = useAvisos()
  const [datas, setDatas] = useState(iniciais)
  const comData = fasesComData(fases, posicionadaEm)
  const impede = dataErrada(comData, datas, hojeLocal()) !== null
  const gravar = useGravarNoPortfolio(() => {
    avisar(t('portfolio.corrigiu_datas'), 'ok')
    fechar()
  })
  return (
    <Janela
      titulo={t('portfolio.corrigir_datas')}
      fechar={fechar}
      rodape={
        <>
          <button className="btn" type="submit" form="form-corrigir-datas" disabled={gravar.isPending || impede}>
            {t('comum.salvar')}
          </button>
          <button className="btn ghost" type="button" onClick={fechar}>
            {t('comum.cancelar')}
          </button>
        </>
      }
    >
      <form
        id="form-corrigir-datas"
        noValidate
        onSubmit={(e) => {
          e.preventDefault()
          if (!impede)
            gravar.mutate({
              caminho: `/projects/${projeto.id}/phase-dates`,
              metodo: 'PUT',
              corpo: { dates: soPreenchidas(comData, datas) },
            })
        }}
      >
        <CamposDeData fases={comData} datas={datas} mudar={setDatas} />
      </form>
      {gravar.isError && <Aviso tipo="erro">{mensagemDeErro(gravar.error, t)}</Aviso>}
    </Janela>
  )
}
