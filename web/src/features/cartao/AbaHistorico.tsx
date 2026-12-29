/**
 * Linha do tempo do cartao: movimentos e eventos (flag `card_history`). Com `devops_dev_feedback`
 * (F2, NGK-134), a barra de eficiencia ganha a fatia da esteira, dentro do trabalho.
 */

import { useQuery } from '@tanstack/react-query'
import { Carregando, ErroDeApi } from '@pampufa/ui'

import { useNagare } from '../../app/contexto'
import { chaves, nagare } from '../../api/nagare'
import type { CartaoDetalhe, Historico } from '../../api/tipos'
import { comEsteira, eficienciaDosTotais } from './eficiencia'
import { useEsteira } from '../devops/consultas'
import { useT, type Chave } from '../../i18n'
import { nomeDoMotivo, useMotivos } from '../upstream/consultas'
import { useNoProduto } from './cancelar'

const EVENTOS = new Set([
  'created',
  'moved',
  'updated',
  'blocked',
  'unblocked',
  'opened_envelope',
  'archived',
  'commented',
  'task_added',
  'task_completed',
])

/** NGK-144: a linha "updated"/"timeline" guarda `{reason, changes: [{what, to?, before, after}]}`. */
type Correcao = { reason: string; changes: { what: string; to?: string | null; before?: string | null; after?: string | null }[] }

function lerCorrecao(valor: string | null): Correcao {
  try {
    const dado = JSON.parse(valor ?? '{}') as Partial<Correcao>
    return { reason: dado.reason ?? '', changes: Array.isArray(dado.changes) ? dado.changes : [] }
  } catch {
    return { reason: '', changes: [] }
  }
}

/** As datas que a pessoa corrigiu (criacao e movimentos); compromisso, entrega e abertura sao recalculados. */
function datasPedidas(correcao: Correcao) {
  return correcao.changes.filter((c) => c.what === 'created_at' || c.what === 'movement')
}

export function AbaHistorico({ cartao }: { cartao: CartaoDetalhe }) {
  const { t, dataHora, numero, eu } = useT()
  const produto = useNagare().produto
  const motivos = useMotivos()
  const noProduto = useNoProduto()
  const historico = useQuery({
    queryKey: chaves.historico(produto, cartao.id),
    queryFn: () => nagare<Historico>(produto, `/cards/${cartao.id}/history`),
  })
  const esteira = useEsteira(cartao.id, eu?.flags.devops_dev_feedback === true)
  if (historico.isPending) return <Carregando texto={t('comum.carregando')} />
  if (historico.isError) return <ErroDeApi erro={historico.error} />

  /** A coluna em que o cartao estava num instante: a do ultimo movimento ate ali. */
  const colunaEm = (quando: string) =>
    historico.data.movements.filter((m) => m.moved_at <= quando).sort((a, b) => a.moved_at.localeCompare(b.moved_at)).at(-1)
      ?.to_column_name ?? null
  /** NGK-129: mudanca de ordem na coluna ("updated"/"position", lugares contados de 1). */
  const textoDoEvento = (e: Historico['events'][number]) => {
    if (e.event_type === 'updated' && e.field === 'position') {
      const coluna = colunaEm(e.created_at)
      const lugares = { de: e.old_value ?? '?', para: e.new_value ?? '?' }
      return coluna ? t('historico.reordenou', { ...lugares, coluna }) : t('historico.reordenou_sem_coluna', lugares)
    }
    // DV4 (NGK-132): passou do WIP ("updated"/"wip_exceeded": o escopo e "Nome (contagem/max)").
    if (e.event_type === 'updated' && e.field === 'wip_exceeded') {
      const escopo = e.old_value === 'group' || e.old_value === 'flow' ? e.old_value : 'column'
      return t('historico.acima_do_wip', { onde: `${t(`historico.wip.${escopo}`)} ${e.new_value ?? ''}` })
    }
    // OH3 (NGK-245): um movimento automatico que nao aconteceu (a causa vai no detalhe).
    if (e.event_type === 'updated' && e.field === 'not_moved_on_hold') {
      return t('historico.nao_moveu_espera', { coluna: e.new_value ?? '?' })
    }
    // NGK-144: correcao das datas reais (o motivo e quantas datas mudaram).
    if (e.event_type === 'updated' && e.field === 'timeline') {
      const correcao = lerCorrecao(e.new_value)
      return t('historico.datas_corrigidas', { n: String(datasPedidas(correcao).length), motivo: correcao.reason })
    }
    // NGK-150 (UP5): saiu do quadro com motivo (old_value) e observacao (new_value).
    if (e.event_type === 'archived' && (e.field === 'discarded' || e.field === 'aborted')) {
      const chave = e.old_value ?? ''
      const motivo = motivos.data?.items.find((m) => m.key === chave) ?? { key: chave, name: null }
      const nome = nomeDoMotivo(motivo, t)
      if (noProduto) {
        return e.new_value ? t('historico.cancelada_com_nota', { motivo: nome, nota: e.new_value }) : t('historico.cancelada', { motivo: nome })
      }
      return e.new_value
        ? t(`historico.${e.field}_com_nota`, { motivo: nome, nota: e.new_value })
        : t(`historico.${e.field}`, { motivo: nome })
    }
    // PPLAT-568: aberta de novo num cartao novo (nos dois, um aponta para o outro).
    if (e.event_type === 'updated' && (e.field === 'opened_from' || e.field === 'opened_again')) {
      return t(`historico.${e.field}`, { chave: e.new_value ?? '' })
    }
    // IA9 (NGK-190): a pessoa aplicou uma proposta da IA (o valor e a funcao).
    if (e.event_type === 'updated' && e.field === 'ai_assist') {
      return t('historico.ia_aplicada', { funcao: t(`ia.funcao.${e.new_value ?? ''}` as Chave) })
    }
    return EVENTOS.has(e.event_type)
      ? t(`historico.evento.${e.event_type}` as Chave, { campo: e.field ?? '', valor: e.new_value ?? '' })
      : e.event_type
  }

  /** NGK-144: o antes e o depois da criacao e de cada movimento corrigido. */
  const detalheDoEvento = (e: Historico['events'][number]) => {
    if (e.event_type === 'updated' && e.field === 'not_moved_on_hold') return e.old_value
    if (e.event_type !== 'updated' || e.field !== 'timeline') return null
    return (
      datasPedidas(lerCorrecao(e.new_value))
        .map((c) => {
          const qual = c.what === 'created_at' ? t('historico.datas_criacao') : t('historico.datas_entrada', { coluna: c.to ?? '?' })
          return `${qual}: ${c.before ? dataHora(c.before) : '—'} → ${c.after ? dataHora(c.after) : '—'}`
        })
        .join('; ') || null
    )
  }

  const linhas = [
    ...historico.data.movements.map((m) => ({
      id: `m-${m.id}`,
      quando: m.moved_at,
      quem: m.moved_by_name,
      texto: m.from_column_name
        ? t(m.is_backward ? 'historico.voltou' : 'historico.moveu', { de: m.from_column_name, para: m.to_column_name ?? '' })
        : t('historico.entrou', { para: m.to_column_name ?? '' }),
      nota: m.note,
      // DV6 (NGK-132): a devolucao conta a categoria e o motivo de quem devolveu.
      // NGK-159 (PE3): a saida sem marcar todos os criterios conta quais ficaram de fora.
      detalhe: m.rework_category
        ? t('historico.devolucao', { categoria: t(`devolucao.${m.rework_category}`), motivo: m.rework_reason ?? '' })
        : m.policy_unmet?.length
          ? t('historico.policy_exception', { coluna: m.from_column_name ?? '', criterios: m.policy_unmet.join('; ') })
          : null,
    })),
    ...historico.data.events
      .filter((e) => e.event_type !== 'moved')
      .map((e) => ({
        id: `e-${e.id}`,
        quando: e.created_at,
        quem: e.actor_name,
        texto: textoDoEvento(e),
        nota: null as string | null,
        detalhe: detalheDoEvento(e),
      })),
  ].sort((a, b) => b.quando.localeCompare(a.quando))

  if (linhas.length === 0) return <p className="mini">{t('historico.vazio')}</p>
  // A esteira conta como trabalho (o % nao muda): so separa a fatia dentro do trabalho.
  const ef = comEsteira(eficienciaDosTotais(historico.data.totals), esteira.data?.pipeline_seconds)
  const dias = (s: number) => numero(s / 86_400, 1)
  const total = ef.trabalhoS + ef.esteiraS + ef.esperaS + ef.envelopeS || 1
  return (
    <>
      {ef.pct !== null && (
        <div className="ng-eficiencia-cartao">
          <div className="ng-subtitulo" role="heading" aria-level={3}>
            {t('historico.eficiencia', { pct: numero(ef.pct, 0) })}
          </div>
          <div className="ng-barra-eficiencia" aria-hidden="true">
            <span className="trabalho" style={{ width: `${(ef.trabalhoS / total) * 100}%` }} />
            {ef.esteiraS > 0 && <span className="esteira" style={{ width: `${(ef.esteiraS / total) * 100}%` }} />}
            <span className="espera" style={{ width: `${(ef.esperaS / total) * 100}%` }} />
            <span className="envelope" style={{ width: `${(ef.envelopeS / total) * 100}%` }} />
          </div>
          <p className="mini" title={ef.esteiraS > 0 ? t('historico.esteira_dica') : undefined}>
            {ef.esteiraS > 0
              ? t('historico.tempos_esteira', { trabalho: dias(ef.trabalhoS), esteira: dias(ef.esteiraS), espera: dias(ef.esperaS), envelope: dias(ef.envelopeS) })
              : t('historico.tempos', { trabalho: dias(ef.trabalhoS), espera: dias(ef.esperaS), envelope: dias(ef.envelopeS) })}
            {ef.esteiraS > 0 && <span className="visualmente-oculto"> {t('historico.esteira_dica')}</span>}
          </p>
        </div>
      )}
    <ol className="ng-linha-do-tempo">
      {linhas.map((linha) => (
        <li key={linha.id}>
          <time className="mini">{dataHora(linha.quando)}</time>
          <div>
            {linha.texto}
            {linha.quem && <span className="mini"> — {linha.quem}</span>}
            {linha.detalhe && <div className="mini ng-devolucao">{linha.detalhe}</div>}
            {linha.nota && <div className="mini">“{linha.nota}”</div>}
          </div>
        </li>
      ))}
    </ol>
    </>
  )
}
