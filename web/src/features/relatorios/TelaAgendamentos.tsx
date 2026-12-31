/**
 * Agendamentos dos relatórios (NGK-121, onda 3, 29/11/2026; plano no cofre, §4.3 e §9):
 *
 * - `/nagare/kanban/reports/schedules`: as agendas da pessoa (master e administradores veem todas),
 *   com a próxima e a última vez, o último emitido e o erro, se houve; pausar, retomar e excluir.
 * - `JanelaDeAgendar`: o botão Agendar do relatório abre esta janela com o escopo aberto
 *   (quadro, projeto ou projetos) e pede a frequência, o dia e a hora.
 *
 * Cada vez emite o período fechado anterior e avisa o dono no sino (R25); a vez perdida com o
 * Nagare fora do ar sai uma vez quando ele volta (R32).
 */

import { useState } from 'react'
import { Link, useNavigate } from 'react-router-dom'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { Aviso, Cabecalho, Carregando, ErroDeApi } from '@pampufa/ui'

import { useNagare } from '../../app/contexto'
import { nagare } from '../../api/nagare'
import { Janela } from '../../componentes/Sobreposicao'
import { mensagemDeErro, useT } from '../../i18n'
import {
  corpoDaAgenda,
  ESCOLHA_PADRAO,
  horaDaAgenda,
  nomeDoDia,
  podeNaAgenda,
  type Agenda,
  type Cadencia,
  type EscolhaDaAgenda,
} from './agenda'
import type { Parametros } from './formato'

const CHAVE = (produto: string) => ['nagare', produto, 'agendas'] as const

function useAgendas() {
  const { produto } = useNagare()
  return useQuery({
    queryKey: CHAVE(produto),
    queryFn: () => nagare<{ items: Agenda[] }>(produto, '/reports/schedules'),
    staleTime: 30_000,
  })
}

/** "Toda segunda-feira às 08:00" / "Todo dia 5 às 08:00". */
export function useQuando() {
  const { t, idioma } = useT()
  return (a: Pick<Agenda, 'cadence' | 'weekday' | 'day' | 'hour'>) =>
    a.cadence === 'weekly'
      ? // sabado e domingo sao masculinos: "Todo domingo", nao "Toda domingo"
        t((a.weekday ?? 0) >= 5 ? 'agenda.todo_fim_de_semana' : 'agenda.toda_semana', {
          dia: nomeDoDia(a.weekday ?? 0, idioma),
          hora: horaDaAgenda(a.hour),
        })
      : t('agenda.todo_mes', { dia: a.day ?? 1, hora: horaDaAgenda(a.hour) })
}

export function TelaAgendamentos() {
  const { t, dataHora, eu } = useT()
  const { produto, rota } = useNagare()
  const queryClient = useQueryClient()
  const agendas = useAgendas()
  const quando = useQuando()
  const atualizar = () => queryClient.invalidateQueries({ queryKey: CHAVE(produto) })
  const pausar = useMutation({
    mutationFn: (a: Agenda) =>
      nagare(produto, `/reports/schedules/${encodeURIComponent(a.id)}`, { metodo: 'PATCH', corpo: { active: !a.active } }),
    onSettled: atualizar,
  })
  const excluir = useMutation({
    mutationFn: (a: Agenda) => nagare(produto, `/reports/schedules/${encodeURIComponent(a.id)}`, { metodo: 'DELETE' }),
    onSettled: atualizar,
  })
  const erro = pausar.error ?? excluir.error

  return (
    <div className="ng-relatorios">
      <Cabecalho kicker={t('relatorios.titulo')} titulo={t('agenda.titulo')} />
      <p className="ng-relatorios-descricao">{t('agenda.descricao')}</p>
      {erro && <Aviso tipo="alerta">{mensagemDeErro(erro, t)}</Aviso>}
      {agendas.isPending ? (
        <Carregando texto={t('comum.carregando')} />
      ) : agendas.isError ? (
        <ErroDeApi erro={agendas.error} />
      ) : agendas.data.items.length === 0 ? (
        <p className="mini">{t('agenda.vazia')}</p>
      ) : (
        <table className="ng-tabela ng-agendas">
          <thead>
            <tr>
              <th>{t('agenda.relatorio')}</th>
              <th>{t('agenda.quando')}</th>
              <th>{t('agenda.proxima')}</th>
              <th>{t('agenda.ultima')}</th>
              <th>{t('agenda.dono')}</th>
              <th aria-label={t('estrutura.acoes')} />
            </tr>
          </thead>
          <tbody>
            {agendas.data.items.map((a) => {
              const pode = podeNaAgenda(a, eu ? { id: eu.id, role: eu.role } : null)
              return (
                <tr key={a.id} className={a.active ? undefined : 'pausada'}>
                  <td>
                    <b>{a.code}</b>{' '}
                    <Link to={rota(`relatorios/${a.template}`) + escopoNaBusca(a)} aria-label={t('a11y.acao_de', { acao: t('agenda.abrir'), nome: a.code })}>
                      {t('agenda.abrir')}
                    </Link>
                  </td>
                  <td>
                    {quando(a)}
                    {!a.active && <span className="mini"> · {t('agenda.pausada')}</span>}
                  </td>
                  <td>{a.active ? dataHora(a.next_run_at) : '—'}</td>
                  <td>
                    {a.last_issue_id ? (
                      <Link to={rota(`relatorios/emitidos/${a.last_issue_id}`)}>{dataHora(a.last_run_at)}</Link>
                    ) : a.last_run_at ? (
                      dataHora(a.last_run_at)
                    ) : (
                      '—'
                    )}
                    {a.last_error && (
                      <div className="ng-ruim mini" title={a.last_error}>
                        {t('agenda.falhou')}
                        <span className="visualmente-oculto">: {a.last_error}</span>
                      </div>
                    )}
                  </td>
                  <td>{a.owner?.name ?? '—'}</td>
                  <td className="ng-agenda-acoes">
                    {pode.pausar && (
                      <button
                        type="button"
                        className="btn sm ghost"
                        disabled={pausar.isPending}
                        aria-label={t('a11y.acao_de', { acao: a.active ? t('agenda.pausar') : t('agenda.retomar'), nome: a.code })}
                        onClick={() => pausar.mutate(a)}
                      >
                        {a.active ? t('agenda.pausar') : t('agenda.retomar')}
                      </button>
                    )}
                    {pode.mudar && (
                      <button
                        type="button"
                        className="btn sm ghost"
                        disabled={excluir.isPending}
                        aria-label={t('a11y.acao_de', { acao: t('agenda.excluir'), nome: a.code })}
                        onClick={() => {
                          if (window.confirm(t('agenda.confirmar_exclusao', { codigo: a.code }))) excluir.mutate(a)
                        }}
                      >
                        {t('agenda.excluir')}
                      </button>
                    )}
                  </td>
                </tr>
              )
            })}
          </tbody>
        </table>
      )}
      <p className="mini">
        <Link to={rota('relatorios')}>‹ {t('relatorios.titulo')}</Link>
      </p>
    </div>
  )
}

function escopoNaBusca(a: Agenda): string {
  const busca = new URLSearchParams()
  if (a.params.board_id) busca.set('board_id', a.params.board_id)
  if (a.params.project_id) busca.set('project_id', a.params.project_id)
  if (a.params.project_ids?.length) busca.set('project_ids', a.params.project_ids.join(','))
  const texto = busca.toString()
  return texto ? `?${texto}` : ''
}

/** O botão Agendar do relatório: a frequência, o dia e a hora, com o escopo que está aberto. */
export function JanelaDeAgendar({ modeloId, p, fechar }: { modeloId: string; p: Parametros; fechar: () => void }) {
  const { t, idioma } = useT()
  const { produto, rota } = useNagare()
  const navegar = useNavigate()
  const queryClient = useQueryClient()
  const quando = useQuando()
  const [escolha, setEscolha] = useState<EscolhaDaAgenda>(ESCOLHA_PADRAO)
  const criar = useMutation({
    mutationFn: () => nagare<Agenda>(produto, '/reports/schedules', { metodo: 'POST', corpo: corpoDaAgenda(modeloId, p, escolha) }),
    onSuccess: () => {
      void queryClient.invalidateQueries({ queryKey: CHAVE(produto) })
      fechar()
      navegar(rota('relatorios/agendamentos'))
    },
  })
  const mudar = (parte: Partial<EscolhaDaAgenda>) => setEscolha((e) => ({ ...e, ...parte }))
  return (
    <Janela
      titulo={t('agenda.agendar_titulo')}
      fechar={fechar}
      largura={460}
      rodape={
        <>
          <button type="button" className="btn sm ghost" onClick={fechar}>
            {t('comum.cancelar')}
          </button>
          <button type="button" className="btn sm" disabled={criar.isPending} onClick={() => criar.mutate()}>
            {criar.isPending ? t('agenda.agendando') : t('agenda.agendar')}
          </button>
        </>
      }
    >
      <p className="mini">{t('agenda.explicacao')}</p>
      <label className="campo">
        <span>{t('agenda.frequencia')}</span>
        <select value={escolha.cadence} onChange={(e) => mudar({ cadence: e.target.value as Cadencia })}>
          <option value="weekly">{t('agenda.semanal')}</option>
          <option value="monthly">{t('agenda.mensal')}</option>
        </select>
      </label>
      {escolha.cadence === 'weekly' ? (
        <label className="campo">
          <span>{t('agenda.dia_da_semana')}</span>
          <select value={escolha.weekday} onChange={(e) => mudar({ weekday: Number(e.target.value) })}>
            {[0, 1, 2, 3, 4, 5, 6].map((d) => (
              <option key={d} value={d}>
                {nomeDoDia(d, idioma)}
              </option>
            ))}
          </select>
        </label>
      ) : (
        <label className="campo">
          <span>{t('agenda.dia_do_mes')}</span>
          <select value={escolha.day} onChange={(e) => mudar({ day: Number(e.target.value) })}>
            {Array.from({ length: 28 }, (_, i) => i + 1).map((d) => (
              <option key={d} value={d}>
                {d}
              </option>
            ))}
          </select>
        </label>
      )}
      <label className="campo">
        <span>{t('agenda.hora')}</span>
        <select value={escolha.hour} onChange={(e) => mudar({ hour: Number(e.target.value) })}>
          {Array.from({ length: 24 }, (_, h) => h).map((h) => (
            <option key={h} value={h}>
              {horaDaAgenda(h)}
            </option>
          ))}
        </select>
      </label>
      <p>
        <b>{quando({ ...escolha, weekday: escolha.weekday, day: escolha.day })}</b>
        <br />
        <span className="mini">{escolha.cadence === 'weekly' ? t('agenda.emite_semana') : t('agenda.emite_mes')}</span>
      </p>
      {criar.isError && (
        <p className="ng-ruim mini" role="alert">
          {mensagemDeErro(criar.error, t)}
        </p>
      )}
    </Janela>
  )
}
