/**
 * O alto do trilho (NGK-251, SU44): a ferramenta em que a pessoa esta e a troca para as outras,
 * igual em todos os Nagares. Sem outra ferramenta para abrir, e so a marca.
 */

import { useRef, useState } from 'react'
import { Icone } from '@pampufa/ui'

import { usePopoverPeloTeclado } from '../componentes/popoverPeloTeclado'
import { useT } from '../i18n'
import { destino, useFerramentas, useLembrarDaqui, type Ferramenta } from './suite'
import { useFecharFora } from './useFecharFora'

const Marca = ({ de, tamanho }: { de: Ferramenta; tamanho: number }) => <img src={de.mark} width={tamanho} height={tamanho} alt="" />

export function CantoDaSuite({ nomeEspaco }: { nomeEspaco: string }) {
  const { t } = useT()
  const ferramentas = useFerramentas()
  const [aberto, setAberto] = useState(false)
  const ref = useRef<HTMLDivElement>(null)
  useFecharFora(ref, aberto, () => setAberto(false))
  usePopoverPeloTeclado(aberto, () => setAberto(false), ref, true)
  useLembrarDaqui()
  const aqui = ferramentas.find((f) => f.id === 'kanban')

  if (!aqui || ferramentas.length < 2) {
    return (
      <div className="seletor">
        <div className="seletor-botao ng-marca-trilho">
          <span className="mark ng-marca-glifo" style={{ width: 40, height: 40, fontSize: 22 }} aria-hidden="true">
            流
          </span>
          <span className="rotulo">
            <b>Nagare</b>
            <span>{nomeEspaco}</span>
          </span>
        </div>
      </div>
    )
  }
  return (
    <div className="seletor" ref={ref}>
      <button
        type="button"
        className="seletor-botao"
        aria-label={t('suite.trocar_rotulo', { nome: aqui.name })}
        title={t('suite.trocar')}
        aria-haspopup="menu"
        aria-expanded={aberto}
        onClick={() => setAberto(!aberto)}
      >
        <Marca de={aqui} tamanho={40} />
        <span className="rotulo">
          <b>Nagare</b>
          <span>{aqui.name}</span>
        </span>
        <span className="rotulo seta">
          <Icone nome="trocar" tamanho={16} />
        </span>
      </button>
      {aberto && (
        <div className="popover seletor-lista ng-suite-lista" role="menu" aria-label={t('suite.trocar')}>
          <div className="popover-titulo" aria-hidden="true">
            {t('suite.trocar')}
          </div>
          {ferramentas.map((f) =>
            f === aqui ? (
              <button key={f.id} type="button" role="menuitemradio" aria-checked="true" onClick={() => setAberto(false)}>
                <Marca de={f} tamanho={28} />
                <span>{f.name}</span>
                <span className="marcado">
                  <Icone nome="check" tamanho={16} />
                </span>
              </button>
            ) : (
              <a key={f.id} role="menuitemradio" aria-checked="false" href={destino(f)}>
                <Marca de={f} tamanho={28} />
                <span>{f.id === 'passwords' ? t('admin.senhas') : f.id === 'home' ? t('suite.inicio') : f.name}</span>
              </a>
            ),
          )}
        </div>
      )}
    </div>
  )
}
