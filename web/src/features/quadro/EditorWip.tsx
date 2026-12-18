/**
 * Selo de WIP (coluna, grupo ou fluxo) e o editor dos limites. WIP segue editavel com o fluxo
 * travado (NG13): e politica, nao estrutura.
 */

import { useRef, useState } from 'react'
import { useMutation } from '@tanstack/react-query'

import { useNagare } from '../../app/contexto'
import { nagare } from '../../api/nagare'
import type { CelulaWip } from '../../api/tipos'
import { useAvisos } from '../../componentes/Avisos'
import { mensagemDeErro, useT } from '../../i18n'
import { useRecarregarQuadro } from './consultas'

export type AlvoWip =
  | { tipo: 'coluna'; id: string; quadroId: string }
  | { tipo: 'grupo'; id: string; quadroId: string }
  | { tipo: 'fluxo'; quadroId: string }

export function SeloWip({ celula, compacto = false }: { celula: CelulaWip; compacto?: boolean }) {
  const { t } = useT()
  const limite = celula.max ?? '∞'
  const dica = t(`wip.${celula.state}`, { atual: celula.count, max: celula.max ?? '∞', min: celula.min ?? 0 })
  // A situacao (acima, no limite, abaixo) aparece pela cor e pela dica: o leitor de tela ouve o
  // texto dela no lugar do "5/3" (WCAG 1.4.1 e 1.3.1, NGK-168).
  return (
    <span className={`ng-wip ${celula.state}${compacto ? ' compacto' : ''}`} title={dica}>
      <span aria-hidden="true">
        {celula.count}/{limite}
      </span>
      <span className="visualmente-oculto">{dica}</span>
    </span>
  )
}

export function EditorWip({
  alvo,
  celula,
  podeEditar,
}: {
  alvo: AlvoWip
  celula: CelulaWip
  podeEditar: boolean
}) {
  const { t } = useT()
  const produto = useNagare().produto
  const avisar = useAvisos()
  const recarregar = useRecarregarQuadro()
  const [aberto, setAberto] = useState(false)
  const botao = useRef<HTMLButtonElement>(null)
  // Ao fechar (Esc, Cancelar, Salvar) o foco volta ao selo que abriu (WCAG 2.4.3, NGK-168).
  const fechar = () => {
    setAberto(false)
    botao.current?.focus()
  }
  const [minimo, setMinimo] = useState(celula.min?.toString() ?? '')
  const [maximo, setMaximo] = useState(celula.max?.toString() ?? '')
  const caminho =
    alvo.tipo === 'coluna' ? `/columns/${alvo.id}` : alvo.tipo === 'grupo' ? `/groups/${alvo.id}` : `/boards/${alvo.quadroId}`
  const gravar = useMutation({
    mutationFn: () =>
      nagare(produto, caminho, {
        metodo: 'PATCH',
        corpo: { wip_min: minimo === '' ? null : Number(minimo), wip_max: maximo === '' ? null : Number(maximo) },
      }),
    onSuccess: () => {
      fechar()
      avisar(t('wip.gravado'), 'ok')
      recarregar(alvo.quadroId)
    },
    onError: (erro) => avisar(mensagemDeErro(erro, t), 'erro'),
  })

  if (!podeEditar) return <SeloWip celula={celula} />
  return (
    <span className="ng-wip-editor">
      <button
        type="button"
        className="ng-wip-botao"
        ref={botao}
        aria-expanded={aberto}
        aria-label={`${t('wip.editar')}: ${t(`wip.${celula.state}`, { atual: celula.count, max: celula.max ?? '∞', min: celula.min ?? 0 })}`}
        onClick={(e) => {
          e.stopPropagation()
          setMinimo(celula.min?.toString() ?? '')
          setMaximo(celula.max?.toString() ?? '')
          setAberto(!aberto)
        }}
      >
        <SeloWip celula={celula} />
      </button>
      {aberto && (
        <form
          className="popover ng-wip-pop"
          onClick={(e) => e.stopPropagation()}
          onKeyDown={(e) => {
            if (e.key !== 'Escape') return
            e.stopPropagation()
            fechar()
          }}
          onSubmit={(e) => {
            e.preventDefault()
            gravar.mutate()
          }}
        >
          <div className="popover-titulo">{t(`wip.titulo_${alvo.tipo}`)}</div>
          <div className="ng-linha-campos">
            <label className="campo">
              <span>{t('wip.minimo')}</span>
              <input type="number" min={0} value={minimo} onChange={(e) => setMinimo(e.target.value)} />
            </label>
            <label className="campo">
              <span>{t('wip.maximo')}</span>
              <input type="number" min={0} value={maximo} autoFocus onChange={(e) => setMaximo(e.target.value)} />
            </label>
          </div>
          <p className="mini">{t('wip.vazio_sem_limite')}</p>
          <div className="acoes">
            <button className="btn sm" type="submit" disabled={gravar.isPending}>
              {t('comum.salvar')}
            </button>
            <button className="btn sm ghost" type="button" onClick={fechar}>
              {t('comum.cancelar')}
            </button>
          </div>
        </form>
      )}
    </span>
  )
}
