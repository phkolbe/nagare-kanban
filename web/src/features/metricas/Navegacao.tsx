/**
 * As pecas da navegacao das Metricas (NGK-142, MT1–MT15): a moldura de cada painel (nome,
 * "Como ler este grafico", copiar o link com os filtros e fixar em "Meus paineis"), o assunto
 * recolhivel e o indice dos assuntos, que fica na lateral e vira um menu na barra fixa quando a
 * tela e estreita. O estado (filtros, fixados, recolhidos, onde a leitura esta) vem da tela por
 * contexto.
 */

import { createContext, useContext, useEffect, useId, useRef, useState, type ReactNode } from 'react'

import { useAvisos } from '../../componentes/Avisos'
import { NivelDoTituloDaFigura } from '../../graficos/Figura'
import { copiar } from '../../componentes/copiar'
import { useT } from '../../i18n'
import {
  ajudaDoPainel,
  ASSUNTOS,
  idDoAssunto,
  idDoPainel,
  nomeDoAssunto,
  nomeDoPainel,
  paineisDoAssunto,
  type AssuntoId,
  type PainelId,
} from './assuntos'

export interface Navegacao {
  /** O endereco completo da pagina aberta neste painel, com os filtros de agora. */
  enderecoDoPainel: (painel: PainelId) => string
  fixados: PainelId[]
  alternarFixado: (painel: PainelId) => void
  recolhidos: ReadonlySet<AssuntoId>
  alternarAssunto: (assunto: AssuntoId) => void
  /** Leva a leitura ate o assunto ou o painel (abre o assunto se estiver recolhido). */
  ir: (alvo: { assunto?: AssuntoId; painel?: PainelId }) => void
  /** Os paineis que a tela mostra (ex.: demanda por projeto so com `multi_project`). */
  visivel: (painel: PainelId) => boolean
  comAlerta: ReadonlySet<AssuntoId>
  atual: { assunto: AssuntoId | null; painel: PainelId | null }
}

export const ContextoNavegacao = createContext<Navegacao | null>(null)

function useNavegacao(): Navegacao {
  const nav = useContext(ContextoNavegacao)
  if (!nav) throw new Error('ContextoNavegacao ausente')
  return nav
}

/**
 * A caixa de um painel. `unico`: o painel e um grafico so, e o titulo do grafico (o mesmo nome)
 * fica so para o leitor de tela, para o nome nao aparecer duas vezes.
 */
export function MolduraPainel({
  painel,
  largo,
  unico = false,
  ocupado = false,
  children,
}: {
  painel: PainelId
  largo: boolean
  unico?: boolean
  ocupado?: boolean
  children: ReactNode
}) {
  const { t } = useT()
  const nav = useNavegacao()
  const avisar = useAvisos()
  const [ajuda, setAjuda] = useState(false)
  const idAjuda = useId()
  const fixado = nav.fixados.includes(painel)
  const nome = t(nomeDoPainel(painel))
  return (
    <section
      id={idDoPainel(painel)}
      data-painel={painel}
      className={`card ng-painel ng-moldura${largo ? ' largo' : ''}${unico ? ' unico' : ''}${ocupado ? ' ocupado' : ''}`}
      aria-label={nome}
    >
      <header className="ng-moldura-topo">
        <h3 className="ng-moldura-nome">{nome}</h3>
        <span className="ng-moldura-ferramentas">
          <button
            type="button"
            className={`ng-ferramenta${ajuda ? ' ativa' : ''}`}
            aria-expanded={ajuda}
            aria-controls={idAjuda}
            title={t('mt.como_ler')}
            aria-label={t('mt.como_ler')}
            onClick={() => setAjuda(!ajuda)}
          >
            <span aria-hidden="true">ⓘ</span>
          </button>
          <button
            type="button"
            className="ng-ferramenta"
            title={t('mt.copiar_link')}
            aria-label={t('mt.copiar_link')}
            onClick={() => {
              const url = nav.enderecoDoPainel(painel)
              void copiar(url).then((ok) => avisar(t(ok ? 'mt.link_copiado' : 'mt.link_nao_copiado', { url }), ok ? 'ok' : 'info'))
            }}
          >
            <span aria-hidden="true">🔗</span>
          </button>
          <button
            type="button"
            className={`ng-ferramenta${fixado ? ' ativa' : ''}`}
            aria-pressed={fixado}
            title={t(fixado ? 'mt.desafixar' : 'mt.fixar')}
            aria-label={t(fixado ? 'mt.desafixar' : 'mt.fixar')}
            onClick={() => nav.alternarFixado(painel)}
          >
            <span aria-hidden="true">📌</span>
          </button>
        </span>
      </header>
      {ajuda && (
        <dl className="ng-como-ler" id={idAjuda}>
          {(['mostra', 'ler', 'fazer'] as const).map((parte) => (
            <div key={parte}>
              <dt>{t(`mt.como_ler.${parte}`)}</dt>
              <dd>{t(ajudaDoPainel(painel, parte))}</dd>
            </div>
          ))}
        </dl>
      )}
      <div className="ng-moldura-corpo">
        {/* O nome do painel e h3: os graficos e subtitulos de dentro sao h4 (WCAG 1.3.1, NGK-168). */}
        <NivelDoTituloDaFigura.Provider value={4}>{children}</NivelDoTituloDaFigura.Provider>
      </div>
    </section>
  )
}

/** Um assunto: o titulo abre e recolhe; recolhido, os paineis nem montam (e nao consultam). */
export function Assunto({ assunto, children }: { assunto: AssuntoId; children: ReactNode }) {
  const { t } = useT()
  const nav = useNavegacao()
  const aberto = !nav.recolhidos.has(assunto)
  const nome = t(nomeDoAssunto(assunto))
  const idCorpo = useId()
  const quantos = paineisDoAssunto(assunto, nav.visivel).length
  return (
    <section id={idDoAssunto(assunto)} data-assunto={assunto} className={`ng-assunto${aberto ? '' : ' recolhido'}`} aria-label={nome}>
      <h2 className="ng-assunto-titulo">
        <button
          type="button"
          aria-expanded={aberto}
          aria-controls={idCorpo}
          title={t(aberto ? 'mt.recolher_assunto' : 'mt.abrir_assunto', { assunto: nome })}
          onClick={() => nav.alternarAssunto(assunto)}
        >
          <span className="ng-assunto-seta" aria-hidden="true">
            ▸
          </span>
          {nome}
          {nav.comAlerta.has(assunto) && <span className="ng-ponto-alerta" role="img" title={t('mt.tem_alerta')} aria-label={t('mt.tem_alerta')} />}
        </button>
      </h2>
      <div id={idCorpo}>
        {aberto ? <div className="ng-paineis">{children}</div> : <p className="mini ng-assunto-recolhido">{t('mt.recolhido', { n: quantos })}</p>}
      </div>
    </section>
  )
}

/** A lista do indice (a mesma na lateral e no menu da tela estreita). */
function ListaDoIndice({ aoIr }: { aoIr?: () => void }) {
  const { t } = useT()
  const nav = useNavegacao()
  const ir = (alvo: { assunto?: AssuntoId; painel?: PainelId }) => {
    nav.ir(alvo)
    aoIr?.()
  }
  return (
    <>
      <p className="ng-indice-grupo">{t('mt.meus_paineis')}</p>
      {nav.fixados.length === 0 ? (
        <p className="mini ng-indice-vazio">{t('mt.meus_paineis_vazio')}</p>
      ) : (
        <ul className="ng-indice-paineis">
          {nav.fixados.map((p) => (
            <li key={p}>
              <button type="button" aria-current={nav.atual.painel === p ? 'true' : undefined} onClick={() => ir({ painel: p })}>
                <span aria-hidden="true">📌</span> {t(nomeDoPainel(p))}
              </button>
            </li>
          ))}
        </ul>
      )}
      <p className="ng-indice-grupo">{t('mt.indice')}</p>
      <ul className="ng-indice-assuntos">
        {ASSUNTOS.map((a) => {
          const atual = nav.atual.assunto === a
          return (
            <li key={a} className={atual ? 'atual' : undefined}>
              <button type="button" className="ng-indice-assunto" aria-current={atual ? 'location' : undefined} onClick={() => ir({ assunto: a })}>
                <span>{t(nomeDoAssunto(a))}</span>
                {nav.comAlerta.has(a) && <span className="ng-ponto-alerta" role="img" title={t('mt.tem_alerta')} aria-label={t('mt.tem_alerta')} />}
              </button>
              {atual && !nav.recolhidos.has(a) && (
                <ul className="ng-indice-paineis">
                  {paineisDoAssunto(a, nav.visivel).map((p) => (
                    <li key={p}>
                      <button type="button" aria-current={nav.atual.painel === p ? 'true' : undefined} onClick={() => ir({ painel: p })}>
                        {t(nomeDoPainel(p))}
                      </button>
                    </li>
                  ))}
                </ul>
              )}
            </li>
          )
        })}
      </ul>
    </>
  )
}

/** O indice fixo na lateral (tela larga). */
export function IndiceLateral() {
  const { t } = useT()
  return (
    <nav className="ng-indice" aria-label={t('mt.indice')}>
      <ListaDoIndice />
    </nav>
  )
}

/** Na tela estreita, o indice vira o botao "Assuntos" na barra fixa, com o assunto da vez. */
export function MenuDosAssuntos() {
  const { t } = useT()
  const nav = useNavegacao()
  const [aberto, setAberto] = useState(false)
  const caixa = useRef<HTMLDivElement>(null)
  const botao = useRef<HTMLButtonElement>(null)
  const idLista = useId()
  // Pelo teclado (WCAG 2.4.3, NGK-168): ao abrir, o foco entra na lista; Esc ou a escolha
  // fecham e devolvem o foco ao botao.
  const fechar = () => {
    setAberto(false)
    botao.current?.focus()
  }
  useEffect(() => {
    if (!aberto) return
    caixa.current?.querySelector<HTMLElement>('.ng-menu-assuntos-lista a[href], .ng-menu-assuntos-lista button')?.focus()
    const fora = (e: MouseEvent) => {
      if (caixa.current && !caixa.current.contains(e.target as Node)) setAberto(false)
    }
    const tecla = (e: KeyboardEvent) => {
      if (e.key !== 'Escape') return
      setAberto(false)
      if (caixa.current?.contains(document.activeElement)) botao.current?.focus()
    }
    document.addEventListener('mousedown', fora)
    document.addEventListener('keydown', tecla)
    return () => {
      document.removeEventListener('mousedown', fora)
      document.removeEventListener('keydown', tecla)
    }
  }, [aberto])
  return (
    <div className="ng-menu-assuntos" ref={caixa}>
      <button ref={botao} type="button" className="ng-pilula" aria-expanded={aberto} aria-controls={aberto ? idLista : undefined} title={t('mt.indice_dica')} onClick={() => setAberto(!aberto)}>
        {nav.atual.assunto ? t(nomeDoAssunto(nav.atual.assunto)) : t('mt.indice')}
        {nav.comAlerta.size > 0 && (
          <>
            <span className="ng-ponto-alerta" aria-hidden="true" />
            <span className="visualmente-oculto"> ({t('mt.tem_alerta')})</span>
          </>
        )}
        <span aria-hidden="true">▾</span>
      </button>
      {aberto && (
        <nav id={idLista} className="ng-menu-assuntos-lista" aria-label={t('mt.indice')}>
          <ListaDoIndice aoIr={fechar} />
        </nav>
      )}
    </div>
  )
}

/**
 * Onde a leitura esta (scrollspy): o assunto e o painel que cruzam a faixa logo abaixo da barra
 * fixa. Observa os elementos marcados com `data-assunto` e `data-painel` dentro de `raiz`.
 */
export function useLeitura(raiz: HTMLElement | null, versao: unknown): { assunto: AssuntoId | null; painel: PainelId | null } {
  const [atual, setAtual] = useState<{ assunto: AssuntoId | null; painel: PainelId | null }>({ assunto: null, painel: null })
  useEffect(() => {
    if (!raiz || typeof IntersectionObserver === 'undefined') return
    const visiveis = new Map<Element, boolean>()
    const escolher = () => {
      const dentro = [...visiveis].filter(([, sim]) => sim).map(([el]) => el as HTMLElement)
      const primeiro = (atributo: string) => dentro.filter((el) => el.dataset[atributo]).sort((a, b) => a.getBoundingClientRect().top - b.getBoundingClientRect().top)[0]
      const assunto = (primeiro('assunto')?.dataset.assunto ?? null) as AssuntoId | null
      const painel = (primeiro('painel')?.dataset.painel ?? null) as PainelId | null
      setAtual((antes) => (antes.assunto === assunto && antes.painel === painel ? antes : { assunto: assunto ?? antes.assunto, painel }))
    }
    const observador = new IntersectionObserver(
      (entradas) => {
        for (const e of entradas) visiveis.set(e.target, e.isIntersecting)
        escolher()
      },
      // a faixa entre 25% e 45% da altura da janela: o que a pessoa esta lendo
      { rootMargin: '-25% 0px -55% 0px' },
    )
    raiz.querySelectorAll('[data-assunto], [data-painel]').forEach((el) => observador.observe(el))
    return () => observador.disconnect()
  }, [raiz, versao])
  return atual
}
