/**
 * Cancelar a tarefa com motivo e abrir de novo num cartao novo (PPLAT-568): o botao e a janela,
 * a faixa do cartao cancelado e a lista de canceladas do quadro. So nos produtos da Pampufa.
 */

import { useState } from 'react'
import { Link } from 'react-router-dom'
import { Aviso, Carregando, ErroDeApi, Vazio } from '@pampufa/ui'

import { useNagare } from '../../app/contexto'
import type { Cartao, CartaoDetalhe, CartaoLigado } from '../../api/tipos'
import { useAvisos } from '../../componentes/Avisos'
import { Gaveta, Janela } from '../../componentes/Sobreposicao'
import { useT } from '../../i18n'
import { nomeDoMotivo, useMotivos } from '../upstream/consultas'
import { useAcaoNoCartao } from './acoes'
import { filtrarCancelados, podeAbrirDeNovo, podeCancelar, useCancelados, useNoProduto } from './cancelar'
import { IconeDoCartao } from './IconeDoCartao'

export function BotaoCancelarTarefa({ cartao, feito }: { cartao: CartaoDetalhe; feito: () => void }) {
  const { t } = useT()
  const [aberto, setAberto] = useState(false)
  if (cartao.delivered_at || cartao.archived) return null
  return (
    <>
      <button type="button" className="btn sm ghost ng-perigo" aria-haspopup="dialog" onClick={() => setAberto(true)}>
        <IconeDoCartao nome="abortar" />
        {t('cancelar.botao')}
      </button>
      {aberto && <JanelaCancelar cartao={cartao} fechar={() => setAberto(false)} feito={feito} />}
    </>
  )
}

/** O prazo judicial, em destaque, para quem vai fechar a tarefa. */
export function AvisoDePrazoJudicial({ prazo }: { prazo: string | null }) {
  const { t, data } = useT()
  return (
    <Aviso tipo="alerta">
      <b>{t('cancelar.judicial_titulo')}</b>{' '}
      {prazo ? t('cancelar.judicial_prazo', { prazo: data(prazo) }) : t('cancelar.judicial_sem_prazo')}
    </Aviso>
  )
}

function JanelaCancelar({ cartao, fechar, feito }: { cartao: CartaoDetalhe; fechar: () => void; feito: () => void }) {
  const { t } = useT()
  const motivos = useMotivos()
  const acao = useAcaoNoCartao<Cartao>(cartao, 'cancelar.ok')
  const [motivo, setMotivo] = useState('')
  const [nota, setNota] = useState('')
  const [confirmo, setConfirmo] = useState(false)
  const judicial = cartao.judicial === true
  const ativos = (motivos.data?.items ?? []).filter((m) => !m.archived).sort((a, b) => a.position - b.position)
  const precisaNota = judicial || motivo === 'other'
  const enviar = () =>
    acao.mutate(
      {
        caminho: `/cards/${cartao.id}/discard`,
        metodo: 'POST',
        corpo: { reason: motivo, note: nota.trim() || null, ...(judicial ? { confirm: confirmo } : {}) },
      },
      { onSuccess: feito },
    )
  return (
    <Janela
      titulo={t('cancelar.titulo', { chave: cartao.key })}
      fechar={fechar}
      largura={480}
      rodape={
        <>
          <button
            className="btn"
            type="button"
            disabled={!podeCancelar({ motivo, nota, confirmo }, judicial) || acao.isPending}
            onClick={enviar}
          >
            {t('cancelar.botao')}
          </button>
          {/* "Cancelar" aqui diria as duas coisas: o que desiste se chama Voltar. */}
          <button className="btn ghost" type="button" onClick={fechar}>
            {t('cancelar.voltar')}
          </button>
        </>
      }
    >
      <p>{t('cancelar.texto')}</p>
      {judicial && <AvisoDePrazoJudicial prazo={cartao.due_date} />}
      <label className="campo">
        <span>{t('cancelar.motivo')}</span>
        <select value={motivo} autoFocus onChange={(e) => setMotivo(e.target.value)}>
          <option value="">{t('descarte.escolha')}</option>
          {ativos.map((m) => (
            <option key={m.key} value={m.key}>
              {nomeDoMotivo(m, t)}
            </option>
          ))}
        </select>
      </label>
      <label className="campo">
        <span>{precisaNota ? t('descarte.nota_obrigatoria') : t('descarte.nota')}</span>
        <textarea rows={3} maxLength={500} value={nota} onChange={(e) => setNota(e.target.value)} />
      </label>
      {judicial && (
        <label className="ng-alternar">
          <input type="checkbox" checked={confirmo} onChange={(e) => setConfirmo(e.target.checked)} />
          {t('cancelar.judicial_confirmo')}
        </label>
      )}
    </Janela>
  )
}

function LinkDoCartao({ cartao }: { cartao: CartaoLigado }) {
  const { rotaDoCartao } = useNagare()
  return <Link to={rotaDoCartao(cartao.key)}>{cartao.key}</Link>
}

/** No topo do cartao: por que saiu, quem e quando; o que nasceu dele; e o de onde ele veio. */
export function FaixaDeCancelada({ cartao, podeEditar }: { cartao: CartaoDetalhe; podeEditar: boolean }) {
  const { t, dataHora } = useT()
  const noProduto = useNoProduto()
  const [abrindo, setAbrindo] = useState(false)
  if (!noProduto) return null
  const { exit: saida, previous_card: anterior, next_card: seguinte } = cartao
  const fora = podeAbrirDeNovo(cartao, noProduto)
  return (
    <>
      {anterior && (
        <Aviso tipo="info">
          {t('cancelar.continua')} <LinkDoCartao cartao={anterior} />
        </Aviso>
      )}
      {fora && (
        <Aviso tipo="alerta">
          {saida ? (
            <>
              <b>{t('cancelar.cancelada_em', { quando: saida.at ? dataHora(saida.at) : '—' })}</b>
              {saida.by && ` ${t('cancelar.por', { quem: saida.by })}`}
              {'. '}
              {t('cancelar.motivo_foi', { motivo: saida.reason_name })}
              {saida.note && `: ${saida.note}`}
              {/[.!?…]$/.test(saida.note?.trim() ?? '') ? '' : '.'}
            </>
          ) : (
            t('cancelar.arquivada')
          )}{' '}
          {seguinte ? (
            <>
              {t('cancelar.seguinte')} <LinkDoCartao cartao={seguinte} />
            </>
          ) : (
            podeEditar && (
              <button type="button" className="btn sm sec" aria-haspopup="dialog" onClick={() => setAbrindo(true)}>
                {t('cancelar.abrir_de_novo')}
              </button>
            )
          )}
        </Aviso>
      )}
      {/* Fora do aviso, para a janela nao herdar a cor dele. */}
      {abrindo && <JanelaAbrirDeNovo cartao={cartao} fechar={() => setAbrindo(false)} />}
    </>
  )
}

function JanelaAbrirDeNovo({ cartao, fechar }: { cartao: CartaoDetalhe; fechar: () => void }) {
  const { t } = useT()
  const avisar = useAvisos()
  const acao = useAcaoNoCartao<Cartao>(cartao)
  return (
    <Janela
      titulo={t('cancelar.abrir_titulo', { chave: cartao.key })}
      fechar={fechar}
      largura={460}
      rodape={
        <>
          <button
            className="btn"
            type="button"
            disabled={acao.isPending}
            onClick={() =>
              acao.mutate(
                { caminho: `/cards/${cartao.id}/reopen`, metodo: 'POST' },
                {
                  onSuccess: (nova) => {
                    avisar(t('cancelar.abriu', { chave: nova.key }), 'ok')
                    fechar()
                  },
                },
              )
            }
          >
            {t('cancelar.abrir_nova')}
          </button>
          <button className="btn ghost" type="button" autoFocus onClick={fechar}>
            {t('cancelar.voltar')}
          </button>
        </>
      }
    >
      <p>{t('cancelar.abrir_texto', { chave: cartao.key })}</p>
    </Janela>
  )
}

/** As tarefas canceladas do quadro, da mais nova para a mais antiga, com busca. */
export function PainelCanceladas({
  quadroId,
  fechar,
  abrirCartao,
}: {
  quadroId: string
  fechar: () => void
  abrirCartao: (id: string) => void
}) {
  const { t, dataHora } = useT()
  const lista = useCancelados(quadroId)
  const [busca, setBusca] = useState('')
  const itens = filtrarCancelados(lista.data?.items ?? [], busca)
  return (
    <Gaveta titulo={t('canceladas.titulo')} fechar={fechar}>
      <div className="ng-canceladas">
        <h2>{t('canceladas.titulo')}</h2>
        <p className="mini">{t('canceladas.descricao')}</p>
        {lista.isPending ? (
          <Carregando texto={t('comum.carregando')} />
        ) : lista.isError ? (
          <ErroDeApi erro={lista.error} />
        ) : lista.data.items.length === 0 ? (
          <Vazio titulo={t('canceladas.vazio')} />
        ) : (
          <>
            <label className="campo">
              <span>{t('canceladas.buscar')}</span>
              <input type="search" value={busca} onChange={(e) => setBusca(e.target.value)} />
            </label>
            {itens.length === 0 && <p className="mini">{t('canceladas.nada')}</p>}
            <ul className="ng-canceladas-lista">
              {itens.map((item) => (
                <li key={item.id}>
                  <button type="button" className="link" onClick={() => abrirCartao(item.id)}>
                    <b>{item.key}</b> {item.title}
                  </button>
                  <div>
                    {item.reason_name}
                    {item.note && `: ${item.note}`}
                  </div>
                  <div className="mini">
                    {item.at && dataHora(item.at)}
                    {item.by && ` · ${item.by}`}
                    {` · ${t('canceladas.estava', { coluna: item.column_name })}`}
                    {item.next_card && ` · ${t('canceladas.seguinte', { chave: item.next_card.key })}`}
                  </div>
                </li>
              ))}
            </ul>
          </>
        )}
      </div>
    </Gaveta>
  )
}
