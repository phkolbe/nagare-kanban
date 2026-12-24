/**
 * O custo do atraso no cartao, o selo do CD3 no quadro e o descarte com motivo (NGK-150, UP1,
 * UP3, UP5). Tudo some com a flag `cost_of_delay` desligada.
 */

import { useEffect, useId, useState } from 'react'
import { Aviso } from '@pampufa/ui'

import type { Cartao, CartaoDetalhe } from '../../api/tipos'
import { Janela } from '../../componentes/Sobreposicao'
import { useT, type Traducao } from '../../i18n'
import { useAcaoNoCartao } from '../cartao/acoes'
import { useNoProduto } from '../cartao/cancelar'
import { BotaoCancelarTarefa } from '../cartao/CancelarTarefa'
import { IconeDoCartao } from '../cartao/IconeDoCartao'
import {
  URGENCIAS,
  VALORES,
  nomeDoMotivo,
  saidaDo,
  useConfigDoCusto,
  useCustoLigado,
  useMotivos,
  useTriagem,
  type OpcaoDaTriagem,
  type UrgenciaDoCusto,
  type ValorDoCusto,
} from './consultas'

type CamposDoCusto = { cod_value?: ValorDoCusto | null; cod_urgency?: UrgenciaDoCusto | null; cod_weekly?: number | null }

/** O CD3 com uma casa (ou duas, abaixo de 10). */
export function textoDoCd3(cd3: number, numero: Traducao['numero']): string {
  return numero(cd3, cd3 < 10 ? 2 : cd3 < 100 ? 1 : 0)
}

/** O que falta para o cartao ter CD3, numa frase. */
function oQueFalta(item: Pick<OpcaoDaTriagem, 'missing'>, t: Traducao['t']): string {
  return item.missing === 'size' ? t('custo.falta_tamanho') : t('custo.falta_custo')
}

/** O selo discreto do CD3 no cartao do upstream (UP3). */
export function SeloCd3({ item }: { item: OpcaoDaTriagem }) {
  const { t, numero } = useT()
  if (item.cd3 === null) {
    return (
      <span className="ng-sinal ng-cd3 sem" title={oQueFalta(item, t)}>
        {t('custo.selo_sem')}
      </span>
    )
  }
  return (
    <span
      className="ng-sinal ng-cd3"
      title={t('custo.selo_dica', {
        cd3: textoDoCd3(item.cd3, numero),
        posicao: item.rank ?? '—',
        dias: numero(item.duration_days ?? 0, 1),
      })}
    >
      {t('custo.selo', { cd3: textoDoCd3(item.cd3, numero) })}
    </span>
  )
}

/** Os campos do custo do atraso na aba Detalhes, so no upstream (antes do compromisso). */
export function CampoCustoDoAtraso({
  cartao,
  editavel,
  gravar,
}: {
  cartao: CartaoDetalhe
  editavel: boolean
  gravar: (campos: CamposDoCusto) => void
}) {
  const { t, numero } = useT()
  const ligado = useCustoLigado()
  const upstream = !cartao.committed_at && !cartao.delivered_at && !cartao.archived
  const config = useConfigDoCusto()
  const triagem = useTriagem(cartao.board_id, ligado && upstream)
  const [semanal, setSemanal] = useState(cartao.cod_weekly == null ? '' : String(cartao.cod_weekly))
  // Editando, o texto e o que se digita ("1," no meio de "1,5"); fora da edicao, o do cartao.
  useEffect(() => {
    if (!editavel) setSemanal(cartao.cod_weekly == null ? '' : String(cartao.cod_weekly))
  }, [cartao.cod_weekly, editavel])
  const idAjuda = useId()
  if (!ligado || !upstream || !config.data) return null
  const item = triagem.data?.items.find((x) => x.id === cartao.id)
  const dinheiro = config.data.mode === 'money'
  // NGK-209: `gravar` muda o rascunho do modo edicao; o valor vai a cada tecla que forma um numero
  // valido, e o que nao forma volta ao do rascunho ao sair do campo.
  const lerSemanal = (texto: string) => {
    const limpo = texto.trim().replace(',', '.')
    const valor = limpo === '' ? null : Number(limpo)
    return valor !== null && (!Number.isFinite(valor) || valor < 0) ? undefined : valor
  }
  const mudarSemanal = (texto: string) => {
    setSemanal(texto)
    const valor = lerSemanal(texto)
    if (valor !== undefined && valor !== (cartao.cod_weekly ?? null)) gravar({ cod_weekly: valor })
  }
  const sairDoSemanal = () => {
    if (lerSemanal(semanal) === undefined) setSemanal(cartao.cod_weekly == null ? '' : String(cartao.cod_weekly))
  }
  return (
    <fieldset className="ng-custo" aria-describedby={idAjuda}>
      <legend>{t('custo.titulo')}</legend>
      <div className="ng-campos-grade">
        {dinheiro ? (
          <label className="campo">
            <span>{t('custo.semanal')}</span>
            <input
              inputMode="decimal"
              value={semanal}
              disabled={!editavel}
              onChange={(e) => mudarSemanal(e.target.value)}
              onBlur={sairDoSemanal}
            />
          </label>
        ) : (
          <>
            <label className="campo">
              <span>{t('custo.valor')}</span>
              <select
                value={cartao.cod_value ?? ''}
                disabled={!editavel}
                onChange={(e) => gravar({ cod_value: (e.target.value || null) as ValorDoCusto | null })}
              >
                <option value="">—</option>
                {VALORES.map((v) => (
                  <option key={v} value={v}>
                    {t(`custo.valor.${v}`)}
                  </option>
                ))}
              </select>
            </label>
            <label className="campo">
              <span>{t('custo.urgencia')}</span>
              <select
                value={cartao.cod_urgency ?? ''}
                disabled={!editavel}
                onChange={(e) => gravar({ cod_urgency: (e.target.value || null) as UrgenciaDoCusto | null })}
              >
                <option value="">—</option>
                {URGENCIAS.map((v) => (
                  <option key={v} value={v}>
                    {t(`custo.urgencia.${v}`)}
                  </option>
                ))}
              </select>
            </label>
          </>
        )}
      </div>
      <p className="mini" id={idAjuda} aria-live="polite">
        {!item
          ? t('custo.ajuda')
          : item.cd3 === null
            ? oQueFalta(item, t)
            : t(item.duration_source === 'history' ? 'custo.leitura_historico' : 'custo.leitura_tabela', {
                cd3: textoDoCd3(item.cd3, numero),
                custo: numero(item.cod ?? 0, dinheiro ? 2 : 0),
                dias: numero(item.duration_days ?? 0, 1),
                posicao: item.rank ?? '—',
              })}
      </p>
    </fieldset>
  )
}

/** O botao "Descartar" (antes do compromisso) ou "Abortar" (depois), com a janela do motivo. */
export function BotaoDescartar({ cartao, feito }: { cartao: CartaoDetalhe; feito: () => void }) {
  const { t } = useT()
  const ligado = useCustoLigado()
  const noProduto = useNoProduto()
  const [aberto, setAberto] = useState(false)
  // PPLAT-568: nas tarefas da Pampufa o mesmo descarte se chama "Cancelar tarefa".
  if (noProduto) return <BotaoCancelarTarefa cartao={cartao} feito={feito} />
  if (!ligado || cartao.delivered_at || cartao.archived) return null
  const saida = saidaDo(cartao)
  return (
    <>
      {/* NGK-210 (CB1): em vermelho, com a lixeira (descartar) ou o sinal de parar (abortar). */}
      <button type="button" className="btn sm ghost ng-perigo" aria-haspopup="dialog" onClick={() => setAberto(true)}>
        <IconeDoCartao nome={saida === 'aborted' ? 'abortar' : 'descartar'} />
        {t(`descarte.${saida}.botao`)}
      </button>
      {aberto && <JanelaDescartar cartao={cartao} fechar={() => setAberto(false)} feito={feito} />}
    </>
  )
}

function JanelaDescartar({ cartao, fechar, feito }: { cartao: CartaoDetalhe; fechar: () => void; feito: () => void }) {
  const { t } = useT()
  const motivos = useMotivos()
  const saida = saidaDo(cartao)
  const acao = useAcaoNoCartao<Cartao>(cartao, `descarte.${saida}.ok`)
  const [motivo, setMotivo] = useState('')
  const [nota, setNota] = useState('')
  const ativos = (motivos.data?.items ?? []).filter((m) => !m.archived).sort((a, b) => a.position - b.position)
  const precisaNota = motivo === 'other'
  const pronto = Boolean(motivo) && (!precisaNota || nota.trim().length > 0)
  const enviar = () =>
    acao.mutate(
      { caminho: `/cards/${cartao.id}/discard`, metodo: 'POST', corpo: { reason: motivo, note: nota.trim() || null } },
      { onSuccess: feito },
    )
  return (
    <Janela
      titulo={t(`descarte.${saida}.titulo`, { chave: cartao.key })}
      fechar={fechar}
      largura={480}
      rodape={
        <>
          <button className="btn" type="button" disabled={!pronto || acao.isPending} onClick={enviar}>
            {t(`descarte.${saida}.botao`)}
          </button>
          <button className="btn ghost" type="button" onClick={fechar}>
            {t('comum.cancelar')}
          </button>
        </>
      }
    >
      <p>{t(`descarte.${saida}.texto`)}</p>
      <label className="campo">
        <span>{t('descarte.motivo')}</span>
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
      {saida === 'aborted' && <Aviso tipo="alerta">{t('descarte.aborted.aviso')}</Aviso>}
    </Janela>
  )
}
