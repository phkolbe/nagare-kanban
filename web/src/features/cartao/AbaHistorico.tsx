/**
 * Linha do tempo do cartao: movimentos e eventos (flag `card_history`). Com `devops_dev_feedback`
 * (F2, NGK-134), a barra de eficiencia ganha a fatia da esteira, dentro do trabalho.
 */

import { useQuery } from '@tanstack/react-query'
import { Carregando, ErroDeApi } from '@pampufa/ui'

import { useNagare } from '../../app/contexto'
import { chaves, nagare } from '../../api/nagare'
import type { CartaoDetalhe, Coluna, Historico } from '../../api/tipos'
import { comEsteira, eficienciaDoCartao } from './eficiencia'
import { useEsteira } from '../devops/consultas'
import { useT, type Chave } from '../../i18n'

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

export function AbaHistorico({ cartao, colunas }: { cartao: CartaoDetalhe; colunas: Coluna[] }) {
  const { t, dataHora, numero, eu } = useT()
  const produto = useNagare().produto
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
    return EVENTOS.has(e.event_type)
      ? t(`historico.evento.${e.event_type}` as Chave, { campo: e.field ?? '', valor: e.new_value ?? '' })
      : e.event_type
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
      detalhe: m.rework_category
        ? t('historico.devolucao', { categoria: t(`devolucao.${m.rework_category}`), motivo: m.rework_reason ?? '' })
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
        detalhe: null as string | null,
      })),
  ].sort((a, b) => b.quando.localeCompare(a.quando))

  if (linhas.length === 0) return <p className="mini">{t('historico.vazio')}</p>
  // A esteira conta como trabalho (o % nao muda): so separa a fatia dentro do trabalho.
  const ef = comEsteira(
    eficienciaDoCartao(historico.data.movements, colunas, cartao.column_id, Boolean(cartao.delivered_at), Date.now()),
    esteira.data?.pipeline_seconds,
  )
  const dias = (s: number) => numero(s / 86_400, 1)
  const total = ef.trabalhoS + ef.esteiraS + ef.esperaS + ef.envelopeS || 1
  return (
    <>
      {ef.pct !== null && (
        <div className="ng-eficiencia-cartao">
          <div className="ng-subtitulo">{t('historico.eficiencia', { pct: numero(ef.pct, 0) })}</div>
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
