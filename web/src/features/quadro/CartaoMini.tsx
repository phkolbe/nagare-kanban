/**
 * O cartao no quadro: classe, chave, prazo, titulo, projeto, tarefas, tempo e responsavel.
 *
 * E um link de verdade para a pagina do cartao (24/11/2026): o clique normal abre a gaveta, mas
 * Ctrl+clique (ou Cmd, Shift) e o clique do meio abrem a pagina em outra aba, e o menu do botao
 * direito do navegador oferece "Copiar endereco do link".
 */

import { useDraggable, useDroppable } from '@dnd-kit/core'
import { useId, type KeyboardEvent, type MouseEvent, type SyntheticEvent } from 'react'
import { useHref } from 'react-router-dom'

import { useNagare } from '../../app/contexto'
import type { Cartao, ClasseServico, MarcaDaClasse, Proposta } from '../../api/tipos'
import { useT } from '../../i18n'
import { ambienteAtual, seloDaProposta, seloDoAmbiente } from '../devops/entrega'
import { ICONE_DA_CLASSE, prazoNoCartao, providenciaDo, type Direcao } from './regras'
import { BarraDoTempo, SeloDoTempo, useTempoDoCartao } from './TempoDoCartao'
import type { OpcaoDaTriagem } from '../upstream/consultas'
import { SeloCd3 } from '../upstream/CustoNoCartao'

/** Iniciais so com letras: "Admin (demo)" vira "AD", nao "A(". */
export function iniciaisDe(nome: string): string {
  const palavras = nome.match(/\p{L}+/gu) ?? []
  return ((palavras[0]?.[0] ?? '') + (palavras.length > 1 ? (palavras[palavras.length - 1]?.[0] ?? '') : '')).toUpperCase()
}

/**
 * Setas entre os cartoes (paridade com a tela antiga): para cima e para baixo na mesma celula;
 * para os lados, a celula vizinha da mesma raia (o cartao na mesma altura, ou o ultimo dela).
 */
export function focarVizinho(atual: HTMLElement, tecla: string): boolean {
  const celula = atual.closest<HTMLElement>('.ng-celula')
  if (!celula) return false
  const daCelula = [...celula.querySelectorAll<HTMLElement>('.ng-cartao')]
  const posicao = daCelula.indexOf(atual)
  if (tecla === 'ArrowUp' || tecla === 'ArrowDown') {
    const alvo = daCelula[posicao + (tecla === 'ArrowDown' ? 1 : -1)]
    alvo?.focus()
    return Boolean(alvo)
  }
  const passo = tecla === 'ArrowRight' ? 1 : -1
  const grade = celula.parentElement
  let coluna = Number(celula.dataset.coluna) + passo
  while (grade && coluna >= 0) {
    const vizinha = grade.querySelector<HTMLElement>(`.ng-celula[data-coluna="${coluna}"][data-linha="${celula.dataset.linha}"]`)
    if (!vizinha) return false
    const cartoes = [...vizinha.querySelectorAll<HTMLElement>('.ng-cartao')]
    if (cartoes.length > 0) {
      ;(cartoes[Math.min(posicao, cartoes.length - 1)] ?? cartoes[0])!.focus()
      return true
    }
    coluna += passo
  }
  return false
}

export function CartaoMini({
  cartao,
  sleDias,
  hoje,
  podeArrastar,
  compacto = false,
  marcaDaClasse = null,
  insercao = null,
  abrir,
  menuMover,
  reordenar,
  aceitarProposta,
  triagem = null,
}: {
  cartao: Cartao
  sleDias: number | null
  hoje: string
  podeArrastar: boolean
  /** Formato compacto (18/10/2026): titulo numa linha; chave, projeto, tarefas e responsavel numa linha so. */
  compacto?: boolean
  /** A marca da classe (NGK-129): selo ou icone; `null` com raias ligadas ou no Padrao. */
  marcaDaClasse?: MarcaDaClasse | null
  /** A linha que mostra onde o cartao arrastado vai cair na coluna (NGK-129). */
  insercao?: 'antes' | 'depois' | null
  abrir: () => void
  /** Abre o menu de mover pelo teclado (tecla `m`). */
  menuMover: () => void
  /** Muda a ordem na coluna pelo teclado (Alt+setas, Alt+Shift+setas; NGK-129). */
  reordenar?: (direcao: Direcao) => void
  /** F1 DevOps (NGK-133): o clique no selo "pronto para puxar"; sem ele (leitor), so o selo. */
  aceitarProposta?: (proposta: Proposta) => void
  /** NGK-150 (UP3): o CD3 do cartao do upstream; sem ele (downstream ou flag desligada), nada. */
  triagem?: OpcaoDaTriagem | null
}) {
  const { t, data } = useT()
  const { rotaDoCartao } = useNagare()
  const endereco = useHref(rotaDoCartao(cartao.key))
  const lacrado = cartao.envelope_state === 'sealed'
  // O lacrado tambem se arrasta, mas so para mudar de lugar na propria coluna (NGK-129).
  const { attributes, listeners, setNodeRef, isDragging } = useDraggable({
    id: cartao.id,
    data: { cartao },
    disabled: !podeArrastar,
  })
  // O cartao tambem e alvo: soltar sobre ele poe o arrastado antes ou depois dele.
  const { setNodeRef: setAlvo } = useDroppable({
    id: `cartao:${cartao.id}`,
    data: { colunaId: cartao.column_id, cartaoId: cartao.id, classe: cartao.service_class },
    disabled: !podeArrastar,
  })
  // Em qualquer classe (PPLAT-562): um prazo que nao aparece no quadro vira prazo perdido.
  const prazo = prazoNoCartao(cartao, hoje)
  const tempo = useTempoDoCartao(cartao.age_days, sleDias)
  const providencia = providenciaDo(cartao)
  // O nome do link e so "Cartao chave: titulo"; os estados que a tela mostra por simbolo, cor e
  // dica (bloqueado, WIP, prazo, tempo, tarefas, responsavel) vao para o leitor de tela como
  // descricao (WCAG 1.3.1 e 1.4.1, NGK-168).
  const idEstados = useId()
  const estados = [
    cartao.is_blocked ? t('cartao.bloqueado_desde', { quando: data(cartao.blocked_since) }) : null,
    cartao.over_wip ? t('cartao.acima_do_wip') : null,
    prazo ? `${t(`prazo.${prazo}`)}: ${data(cartao.due_date)}` : null,
    !lacrado && tempo ? tempo.dica : null,
    !lacrado && cartao.task_total ? `${t('cartao.tarefas')}: ${cartao.task_done ?? 0}/${cartao.task_total}` : null,
    !lacrado && cartao.assignee_name ? t('a11y.responsavel', { nome: cartao.assignee_name }) : null,
    cartao.project_key ? t('a11y.projeto', { projeto: cartao.project_key }) : null,
  ]
    .filter(Boolean)
    .join('. ')
  const descricao = [estados ? idEstados : null, attributes['aria-describedby']].filter(Boolean).join(' ')

  const tecla = (e: KeyboardEvent<HTMLElement>) => {
    // Alt+setas sobe e desce uma casa; Alt+Shift+setas leva ao topo ou ao fim. Sem Alt+Home: no
    // Chrome do Windows ele abre a pagina inicial (decisao do Paulo, 29/11/2026).
    if (e.altKey && reordenar && (e.key === 'ArrowUp' || e.key === 'ArrowDown')) {
      e.preventDefault()
      const sobe = e.key === 'ArrowUp'
      reordenar(e.shiftKey ? (sobe ? 'topo' : 'fim') : sobe ? 'cima' : 'baixo')
      return
    }
    if (['ArrowUp', 'ArrowDown', 'ArrowLeft', 'ArrowRight'].includes(e.key)) {
      if (e.altKey) return
      if (focarVizinho(e.currentTarget, e.key)) e.preventDefault()
    } else if (e.key === 'Enter') {
      // Ctrl+Enter (ou Cmd, Shift) segue o link: a pagina do cartao em outra aba ou janela.
      if (e.ctrlKey || e.metaKey || e.shiftKey) return
      e.preventDefault()
      abrir()
    } else if (e.key === 'm' && podeArrastar && !lacrado) {
      e.preventDefault()
      menuMover()
    }
  }

  // O clique simples abre a gaveta; com modificador o navegador segue o link (outra aba). O clique
  // do meio nem chega aqui (vira `auxclick`) e o navegador ja abre o link em outra aba.
  const clicar = (e: MouseEvent<HTMLAnchorElement>) => {
    if (e.button !== 0 || e.ctrlKey || e.metaKey || e.shiftKey || e.altKey) return
    e.preventDefault()
    abrir()
  }

  return (
    <a
      ref={(el) => {
        setNodeRef(el)
        setAlvo(el)
      }}
      href={endereco}
      draggable={false}
      data-cartao={cartao.id}
      className={`ng-cartao classe-${cartao.service_class}${isDragging ? ' arrastando' : ''}${lacrado ? ' lacrado' : ''}${compacto ? ' compacto' : ''}${insercao ? ` insercao-${insercao}` : ''}`}
      title={compacto && !lacrado ? cartao.title : undefined}
      {...attributes}
      {...listeners}
      // Sem o `role="button"` do dnd-kit: e um link (o leitor de tela anuncia e o menu copia).
      role={undefined}
      // Do dnd-kit tambem saem o aria-disabled (quem so le ouvia "indisponivel" num cartao que
      // abre), o aria-roledescription "draggable" e o aria-pressed do arrasto (NGK-168).
      aria-disabled={undefined}
      aria-roledescription={undefined}
      aria-pressed={undefined}
      aria-describedby={descricao || undefined}
      tabIndex={0}
      aria-label={t('cartao.rotulo', { chave: cartao.key, titulo: lacrado ? t('cartao.lacrado') : cartao.title })}
      onClick={clicar}
      onKeyDown={tecla}
    >
      {estados && (
        <span id={idEstados} className="visualmente-oculto">
          {estados}
        </span>
      )}
      {lacrado ? (
        // Envelope lacrado (18/10/2026): uma linha so, sem o conteudo; o projeto e o prazo ajudam a achar.
        <div className="ng-cartao-topo" title={t('cartao.lacrado')}>
          <span className="ng-envelope" aria-hidden="true">
            ✉
          </span>
          <span className="ng-chave">{cartao.key}</span>
          {marcaDaClasse && <MarcaDaClasseNoCartao classe={cartao.service_class} marca={marcaDaClasse} />}
          {cartao.project_key && (
            <span className="ng-projeto" style={{ borderColor: cartao.project_color ?? undefined }}>
              {cartao.project_key}
            </span>
          )}
          {cartao.is_blocked && (
            <span className="ng-sinal bloqueado" title={t('cartao.bloqueado_desde', { quando: data(cartao.blocked_since) })}>
              ⛔
            </span>
          )}
          {cartao.over_wip && (
            <span className="ng-sinal acima-do-wip" title={t('cartao.acima_do_wip')}>
              {t('cartao.acima_do_wip_selo')}
            </span>
          )}
          {triagem && <SeloCd3 item={triagem} />}
          {prazo && (
            <span className={`ng-prazo ${prazo}`} title={t(`prazo.${prazo}`)}>
              {data(cartao.due_date)}
            </span>
          )}
        </div>
      ) : compacto ? (
        <div className="ng-cartao-topo">
          <span className="ng-chave">{cartao.key}</span>
          {marcaDaClasse && <MarcaDaClasseNoCartao classe={cartao.service_class} marca={marcaDaClasse} />}
          {cartao.project_key && (
            <span className="ng-projeto" style={{ borderColor: cartao.project_color ?? undefined }}>
              {cartao.project_key}
            </span>
          )}
          {cartao.is_blocked && (
            <span className="ng-sinal bloqueado" title={t('cartao.bloqueado_desde', { quando: data(cartao.blocked_since) })}>
              ⛔
            </span>
          )}
          {cartao.over_wip && (
            <span className="ng-sinal acima-do-wip" title={t('cartao.acima_do_wip')}>
              {t('cartao.acima_do_wip_selo')}
            </span>
          )}
          {triagem && <SeloCd3 item={triagem} />}
          {cartao.task_total ? (
            <span className="ng-tarefas" title={t('cartao.tarefas')}>
              ☑ {cartao.task_done ?? 0}/{cartao.task_total}
            </span>
          ) : null}
          {/* Juntos: sem espaco na linha, descem os tres (a data nunca e cortada, PPLAT-562). */}
          <span className="ng-compacto-fim">
            {prazo && (
              <span className={`ng-prazo ${prazo}`} title={t(`prazo.${prazo}`)}>
                {data(cartao.due_date)}
              </span>
            )}
            {tempo && <SeloDoTempo {...tempo} />}
            {cartao.assignee_name && (
              <span className="ng-avatar" title={cartao.assignee_name} aria-hidden="true">
                {iniciaisDe(cartao.assignee_name)}
              </span>
            )}
          </span>
        </div>
      ) : (
        <div className="ng-cartao-topo">
          <span className="ng-chave">{cartao.key}</span>
          {marcaDaClasse && <MarcaDaClasseNoCartao classe={cartao.service_class} marca={marcaDaClasse} />}
          {cartao.is_blocked && (
            <span className="ng-sinal bloqueado" title={t('cartao.bloqueado_desde', { quando: data(cartao.blocked_since) })}>
              ⛔
            </span>
          )}
          {cartao.over_wip && (
            <span className="ng-sinal acima-do-wip" title={t('cartao.acima_do_wip')}>
              {t('cartao.acima_do_wip_selo')}
            </span>
          )}
          {triagem && <SeloCd3 item={triagem} />}
          {prazo && (
            <span className={`ng-prazo ${prazo}`} title={t(`prazo.${prazo}`)}>
              {data(cartao.due_date)}
            </span>
          )}
        </div>
      )}
      {!lacrado && <div className="ng-titulo">{cartao.title}</div>}
      {cartao.delivery && <SelosDeEntrega cartao={cartao} aceitar={aceitarProposta} />}
      {!lacrado && !compacto && (
        <div className="ng-cartao-pe">
          {cartao.project_key && (
            <span className="ng-projeto" style={{ borderColor: cartao.project_color ?? undefined }}>
              {cartao.project_key}
            </span>
          )}
          {providencia && (
            <span className={`ng-providencia${providencia.resolvidaNaOrigem ? ' resolvida' : ''}`}>
              {providencia.resolvidaNaOrigem ? t('cartao.resolvida_na_origem') : t('cartao.providencia')}
            </span>
          )}
          {cartao.task_total ? (
            <span className="ng-tarefas" title={t('cartao.tarefas')}>
              ☑ {cartao.task_done ?? 0}/{cartao.task_total}
            </span>
          ) : null}
          <span className="ng-espaco" />
          {tempo && <SeloDoTempo {...tempo} />}
          {cartao.assignee_name && (
            <span className="ng-avatar" title={cartao.assignee_name} aria-hidden="true">
              {iniciaisDe(cartao.assignee_name)}
            </span>
          )}
        </div>
      )}
      {!lacrado && tempo && <BarraDoTempo tempo={tempo.tempo} />}
    </a>
  )
}

/** O selo (nome) ou o icone (com dica) da classe de servico (NGK-129); o Padrao nao tem marca. */
export function MarcaDaClasseNoCartao({ classe, marca }: { classe: ClasseServico; marca: MarcaDaClasse }) {
  const { t } = useT()
  const nome = t(`classe.${classe}`)
  const icone = ICONE_DA_CLASSE[classe]
  if (!icone) return null
  if (marca === 'icon') {
    return (
      <span className={`ng-marca-classe icone classe-${classe}`} title={t('cartao.classe_dica', { classe: nome })} aria-label={t('cartao.classe_dica', { classe: nome })} role="img">
        {icone}
      </span>
    )
  }
  return (
    <span className={`ng-marca-classe selo classe-${classe}`} title={t('cartao.classe_dica', { classe: nome })}>
      {nome}
    </span>
  )
}

/** Nao deixa o clique no botao do selo abrir a gaveta, seguir o link nem comecar o arrasto. */
function segurar(e: SyntheticEvent) {
  e.stopPropagation()
}

/**
 * F1 DevOps (NGK-133): o ambiente atual ("hml desde 03/12") e a proposta aberta ("pronto para
 * puxar → Na homologação" com o botao de mover; "esperando vaga" sem botao).
 */
function SelosDeEntrega({ cartao, aceitar }: { cartao: Cartao; aceitar?: (proposta: Proposta) => void }) {
  const tr = useT()
  const { t } = tr
  const ambiente = ambienteAtual(cartao.delivery)
  const proposta = cartao.delivery?.proposal ?? null
  const selo = seloDaProposta(proposta)
  if (!ambiente && !selo) return null
  return (
    <div className="ng-cartao-entrega">
      {ambiente && (
        <span className={`ng-sinal ng-selo-ambiente${ambiente.is_production ? ' producao' : ''}`} title={t('entrega.selo_ambiente_dica', { ambiente: ambiente.name, quando: tr.dataHora(ambiente.since) })}>
          {seloDoAmbiente(ambiente, tr)}
        </span>
      )}
      {selo && proposta && (
        <span className={`ng-sinal ng-selo-proposta ${selo.tom}`} title={proposta.reason ?? undefined}>
          {t(selo.texto, { coluna: proposta.to_column_name })}
          {selo.botao && aceitar && (
            <button
              type="button"
              className="ng-selo-botao"
              aria-label={t('entrega.mover_para', { chave: cartao.key, coluna: proposta.to_column_name })}
              onPointerDown={segurar}
              onKeyDown={segurar}
              onClick={(e) => {
                e.preventDefault()
                e.stopPropagation()
                aceitar(proposta)
              }}
            >
              {t(selo.botao)}
            </button>
          )}
        </span>
      )}
    </div>
  )
}
