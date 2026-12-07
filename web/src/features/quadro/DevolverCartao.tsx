/**
 * A devolucao (DV6, NGK-132): num quadro que libera a volta, o cartao vai para uma coluna
 * anterior com categoria e motivo. O motivo e obrigatorio (decisao do Paulo, 06/12/2026); a
 * janela ja e a confirmacao, entao o `confirm_moves` nao pergunta de novo.
 */

import { useState } from 'react'

import { CATEGORIAS_DEVOLUCAO, type Cartao, type CategoriaDevolucao, type Coluna } from '../../api/tipos'
import { Janela } from '../../componentes/Sobreposicao'
import { useT } from '../../i18n'

export interface Devolucao {
  categoria: CategoriaDevolucao
  motivo: string
}

export function DevolverCartao({
  cartao,
  destino,
  fechar,
  devolver,
  motivoInicial = '',
}: {
  cartao: Cartao
  destino: Coluna
  fechar: () => void
  devolver: (devolucao: Devolucao) => void
  /** A devolucao proposta por evento (F1 DevOps, NGK-133) ja vem com o motivo da proposta. */
  motivoInicial?: string
}) {
  const { t } = useT()
  const [categoria, setCategoria] = useState<CategoriaDevolucao | ''>('')
  const [motivo, setMotivo] = useState(motivoInicial)
  const pronto = categoria !== '' && motivo.trim() !== ''
  const enviar = () => {
    if (categoria === '' || !pronto) return
    devolver({ categoria, motivo: motivo.trim() })
  }
  return (
    <Janela
      titulo={t('devolver.titulo', { chave: cartao.key, coluna: destino.name })}
      fechar={fechar}
      largura={460}
      rodape={
        <>
          <button className="btn" type="button" disabled={!pronto} onClick={enviar}>
            {t('devolver.confirmar')}
          </button>
          <button className="btn ghost" type="button" onClick={fechar}>
            {t('comum.cancelar')}
          </button>
        </>
      }
    >
      <form
        onSubmit={(e) => {
          e.preventDefault()
          enviar()
        }}
      >
        <p className="mini">{t('devolver.texto')}</p>
        <label className="campo">
          <span>{t('devolver.categoria')}</span>
          <select value={categoria} autoFocus required onChange={(e) => setCategoria(e.target.value as CategoriaDevolucao | '')}>
            <option value="">—</option>
            {CATEGORIAS_DEVOLUCAO.map((c) => (
              <option key={c} value={c}>
                {t(`devolucao.${c}`)}
              </option>
            ))}
          </select>
        </label>
        <label className="campo">
          <span>{t('devolver.motivo')}</span>
          <textarea
            rows={3}
            maxLength={2000}
            required
            value={motivo}
            placeholder={t('devolver.motivo_dica')}
            onChange={(e) => setMotivo(e.target.value)}
          />
        </label>
      </form>
    </Janela>
  )
}
