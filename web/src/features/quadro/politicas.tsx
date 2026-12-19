/**
 * Politicas explicitas por coluna no quadro (NGK-159, decisoes-nagare §27, PE3 e PE4).
 *
 * Sem burocracia (PS3): no cabecalho so um ⓘ discreto nas colunas que tem criterios, que abre a
 * lista ao passar o mouse ou ao clicar; os cartoes nao mudam. Ao mover para a frente, saindo de
 * uma coluna com criterios, a confirmacao de mover mostra os criterios para marcar, sem travar.
 */

import { useRef, useState } from 'react'

import type { Cartao, Coluna, Quadro } from '../../api/tipos'
import { usePopoverPeloTeclado } from '../../componentes/popoverPeloTeclado'
import { useT } from '../../i18n'
import { ordenarColunas } from './regras'

/**
 * Os criterios de saida que a confirmacao deve mostrar: so para a frente, so num quadro com as
 * politicas valendo e so se a coluna de onde o cartao sai tem criterios. Vazio: nada a mais.
 */
export function criteriosDaSaida(quadro: Quadro | undefined, colunas: readonly Coluna[], cartao: Cartao, destinoId: string): string[] {
  if (!quadro?.policies_active) return []
  const ordem = ordenarColunas(colunas)
  const origem = ordem.findIndex((c) => c.id === cartao.column_id)
  const destino = ordem.findIndex((c) => c.id === destinoId)
  if (origem < 0 || destino <= origem) return []
  return ordem[origem]!.exit_criteria ?? []
}

/** O ⓘ do cabecalho da coluna (PE4): passa o mouse e ve; clica e fixa; Esc fecha. */
export function PoliticaNoCabecalho({ coluna, criterios }: { coluna: Coluna; criterios: string[] }) {
  const { t } = useT()
  const [fixo, setFixo] = useState(false)
  const [sobre, setSobre] = useState(false)
  const envoltorio = useRef<HTMLSpanElement>(null)
  const aberto = fixo || sobre
  const fechar = () => {
    setFixo(false)
    setSobre(false)
  }
  usePopoverPeloTeclado(fixo, fechar, envoltorio)
  return (
    <span
      className="ng-politica-icone"
      ref={envoltorio}
      // O cabecalho tem a descricao como `title`: aqui ela nao aparece por cima da lista.
      title=""
      onMouseEnter={() => setSobre(true)}
      onMouseLeave={() => setSobre(false)}
      onBlur={(e) => {
        if (!e.currentTarget.contains(e.relatedTarget as Node | null)) setFixo(false)
      }}
    >
      <button
        type="button"
        className="ng-politica-botao"
        aria-expanded={aberto}
        aria-label={t('politica.icone', { coluna: coluna.name })}
        onClick={(e) => {
          e.stopPropagation()
          setFixo(!fixo)
        }}
      >
        <span aria-hidden="true">ⓘ</span>
      </button>
      {aberto && (
        <div className="popover ng-politica-pop" role="note" onClick={(e) => e.stopPropagation()}>
          <div className="popover-titulo">{t('politica.para_sair', { coluna: coluna.name })}</div>
          <ul>
            {criterios.map((c) => (
              <li key={c}>{c}</li>
            ))}
          </ul>
        </div>
      )}
    </span>
  )
}
