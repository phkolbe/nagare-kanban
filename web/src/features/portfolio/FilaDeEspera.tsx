/** O que espera uma pessoa (NGK-149, PF13): as colunas marcadas e os bloqueados, de todos os quadros. */

import { useState } from 'react'
import { Link } from 'react-router-dom'
import { Aviso, Carregando, ErroDeApi, Tag, Vazio } from '@pampufa/ui'

import { useNagare } from '../../app/contexto'
import { useT } from '../../i18n'
import { useProjetos } from '../quadro/consultas'
import { useFila } from './consultas'
import { useDia, useTempo } from './partes'

const PAGINA = 100

export function FilaDeEspera() {
  const { t, eu } = useT()
  const { rota } = useNagare()
  const dia = useDia()
  const tempo = useTempo()
  const [projeto, setProjeto] = useState('')
  const [quantos, setQuantos] = useState(PAGINA)
  const fila = useFila(projeto, quantos)
  const projetos = useProjetos()
  const podeMarcar = Boolean(eu?.capabilities.manage_boards)

  if (fila.isPending) return <Carregando texto={t('comum.carregando')} />
  if (fila.isError) return <ErroDeApi erro={fila.error} />
  const { items, total, has_more, marked_columns } = fila.data
  return (
    <>
      {marked_columns === 0 && (
        <Aviso tipo="info">
          {t('fila.sem_marca')} {podeMarcar && t('fila.como_marcar')}
        </Aviso>
      )}
      <section className="card">
        <div className="ng-pf-fila-topo">
          <h2 className="ng-subtitulo" aria-live="polite">
            {total === 0 ? t('fila.nada') : total === 1 ? t('fila.um') : t('fila.contagem', { n: total })}
          </h2>
          <label className="campo">
            <span>{t('fila.projeto')}</span>
            <select
              value={projeto}
              onChange={(e) => {
                setProjeto(e.target.value)
                setQuantos(PAGINA)
              }}
            >
              <option value="">{t('fila.todos')}</option>
              {(projetos.data?.items ?? []).map((p) => (
                <option key={p.id} value={p.id}>
                  {p.key} · {p.name}
                </option>
              ))}
            </select>
          </label>
        </div>
        <p className="mini">{t('fila.descricao')}</p>
        {items.length === 0 ? (
          <Vazio titulo={t('fila.nada')} />
        ) : (
          <ol className="ng-pf-fila">
            {items.map((c) => (
              <li key={c.card_id}>
                <span className="ng-pf-fila-tempo" title={t('fila.desde', { quando: dia(c.waiting_since) })}>
                  <b>{tempo(c.waiting_since)}</b>
                  <span className="mini">{t('fila.desde', { quando: dia(c.waiting_since) })}</span>
                </span>
                <span className="ng-pf-fila-cartao">
                  <Link to={`${rota(`quadro/${c.board_id}`)}?cartao=${c.card_id}`}>
                    <span className="ng-chave">{c.key}</span> {c.envelope_state === 'sealed' ? t('cartao.lacrado') : c.title}
                  </Link>
                  <span className="mini">
                    {c.project ? c.project.name : t('fila.sem_projeto')} · {c.board_name} · {c.column_name}
                    {c.assignee_name && <> · {c.assignee_name}</>}
                  </span>
                  {c.is_blocked && c.blocked_reason && <span className="mini">“{c.blocked_reason}”</span>}
                </span>
                <span className="ng-pf-etiquetas">
                  {c.is_blocked && <Tag cor="vermelho">{t('fila.bloqueado')}</Tag>}
                  {c.project?.on_hold && <Tag cor="amarelo">{t('fila.projeto_em_espera')}</Tag>}
                </span>
              </li>
            ))}
          </ol>
        )}
        {has_more && (
          <button type="button" className="btn sm sec" disabled={fila.isFetching} onClick={() => setQuantos(quantos + PAGINA)}>
            {t('fila.mais')}
          </button>
        )}
      </section>
    </>
  )
}
