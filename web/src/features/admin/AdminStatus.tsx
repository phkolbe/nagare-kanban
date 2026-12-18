/**
 * Status page do Nagare sozinho, em Admin › Status (NGK-146, 13/12/2026). So o master e os
 * administradores (capacidade `status_page`; a API responde 403 aos demais).
 *
 * Mostra a faixa do estado geral; os servicos (API, banco, rotinas de fundo e dependencias
 * externas) com estado, latencia e hora da checagem; a versao no ar; os incidentes e as
 * manutencoes, registrados aqui mesmo (escolha do Paulo); e as notas da versao
 * (`CHANGELOG.md`). Pede tudo de novo a cada 30 s. Nao ha disponibilidade de 90 dias: o
 * Nagare nao guarda historico das checagens.
 */

import { useState, type ReactNode } from 'react'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { Aviso, Carregando, ErroDeApi, Tag } from '@pampufa/ui'

import { useNagare } from '../../app/contexto'
import { nagare } from '../../api/nagare'
import { useAvisos } from '../../componentes/Avisos'
import { Janela } from '../../componentes/Sobreposicao'
import { Obrigatorio, conferirObrigatorios } from '../../componentes/Obrigatorio'
import { mensagemDeErro, useT, type Chave } from '../../i18n'
import {
  GRUPOS,
  IMPACTOS,
  INTERVALO_STATUS_MS,
  SITUACOES,
  chaveDoServico,
  commitCurto,
  corDoEstado,
  corDoImpacto,
  intervaloEmTexto,
  isoParaLocal,
  latenciaEmTexto,
  localParaIso,
  servicosDoGrupo,
  situacaoInicial,
  type Impacto,
  type Incidente,
  type Nota,
  type PaginaStatus,
  type Servico,
  type Situacao,
  type Tipo,
  type Versao,
} from './status'

const chaveStatus = (produto: string) => ['nagare', produto, 'status'] as const

export function AdminStatus() {
  const { t, dataHora } = useT()
  const { produto } = useNagare()
  const pagina = useQuery({
    queryKey: chaveStatus(produto),
    queryFn: () => nagare<PaginaStatus>(produto, '/status'),
    refetchInterval: INTERVALO_STATUS_MS,
    refetchIntervalInBackground: false,
  })
  const [novo, setNovo] = useState<Tipo | null>(null)
  if (pagina.isPending) return <Carregando texto={t('comum.carregando')} />
  if (pagina.isError) return <ErroDeApi erro={pagina.error} />
  const dados = pagina.data
  const nomes = dados.services.map((s) => s.key)
  return (
    <div className="ng-status">
      <section className={`card ng-status-faixa ng-status-${dados.overall}`}>
        <span className="visualmente-oculto" role="status">
          {t(`status.geral.${dados.overall}` as Chave)}
        </span>
        <span className="ng-status-ponto" aria-hidden="true" />
        <div>
          <h2>{t(`status.geral.${dados.overall}` as Chave)}</h2>
          <p className="mini">
            {t('status.checado', { hora: dataHora(dados.checked_at) })} · {t('status.atualiza')}
          </p>
        </div>
        <span className="ng-espaco" />
        <button type="button" className="btn sm sec" onClick={() => void pagina.refetch()} disabled={pagina.isFetching}>
          {pagina.isFetching ? t('comum.atualizando') : t('status.atualizar')}
        </button>
      </section>

      <BlocoIncidentes
        titulo={t('status.inc.ativos')}
        vazio={t('status.inc.nenhum_ativo')}
        itens={dados.incidents.active}
        nomes={nomes}
        acao={
          <button type="button" className="btn sm" onClick={() => setNovo('incident')}>
            {t('status.inc.registrar')}
          </button>
        }
      />

      <BlocoIncidentes
        titulo={t('status.inc.manutencao')}
        vazio={t('status.inc.nenhuma_manutencao')}
        itens={dados.incidents.maintenance}
        nomes={nomes}
        acao={
          <button type="button" className="btn sm sec" onClick={() => setNovo('maintenance')}>
            {t('status.inc.programar')}
          </button>
        }
      />

      {GRUPOS.map((grupo) => (
        <section key={grupo} className="card">
          <h3>{t(`status.grupo.${grupo}` as Chave)}</h3>
          <TabelaServicos servicos={servicosDoGrupo(dados.services, grupo)} />
        </section>
      ))}

      <BlocoVersao versao={dados.version} api={dados.services.find((s) => s.key === 'api')} />

      <BlocoIncidentes
        titulo={t('status.inc.recentes')}
        vazio={t('status.inc.nenhum_recente')}
        itens={dados.incidents.recent}
        nomes={nomes}
      />

      <BlocoNotas notas={dados.release_notes} />

      {novo && <JanelaNovo tipo={novo} nomes={nomes} fechar={() => setNovo(null)} />}
    </div>
  )
}

function TabelaServicos({ servicos }: { servicos: Servico[] }) {
  const { t, dataHora } = useT()
  return (
    <div className="tabela-rolagem">
      <table className="ng-tabela ng-status-tabela">
        <thead>
          <tr>
            <th>{t('status.col.servico')}</th>
            <th>{t('status.col.estado')}</th>
            <th>{t('status.col.latencia')}</th>
            <th>{t('status.col.checagem')}</th>
            <th>{t('status.col.detalhe')}</th>
          </tr>
        </thead>
        <tbody>
          {servicos.map((s) => (
            <tr key={s.key}>
              <td>{t(chaveDoServico(s.key)) ?? s.key}</td>
              <td>
                <Tag cor={corDoEstado(s.state)}>{t(`status.estado.${s.state}` as Chave)}</Tag>
              </td>
              <td className="num">{latenciaEmTexto(s.latency_ms)}</td>
              <td>{s.state === 'off' ? '—' : dataHora(s.checked_at)}</td>
              <td className="mini">
                <Detalhe servico={s} />
              </td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  )
}

/** O detalhe de cada servico, pelo que a API manda em `detail`. */
function Detalhe({ servico }: { servico: Servico }) {
  const { t, dataHora } = useT()
  const d = servico.detail
  const texto = (v: unknown) => (typeof v === 'string' ? v : v === null || v === undefined ? '' : String(v))
  const partes: string[] = []
  if (servico.group === 'loop') {
    if (servico.state === 'off') return <>{t('status.det.desligada')}</>
    partes.push(t('status.det.a_cada', { intervalo: intervaloEmTexto(Number(d.interval_s) || 0) }))
    partes.push(d.last_run_at ? t('status.det.ultima', { quando: dataHora(texto(d.last_run_at)) }) : t('status.det.nunca'))
    partes.push(t('status.det.rodadas', { n: texto(d.runs), falhas: texto(d.failures) }))
    return (
      <>
        {partes.join(' · ')}
        {Boolean(d.last_error) && (
          <div className="ng-status-erro">
            {t('status.det.erro', { quando: dataHora(texto(d.last_error_at)), erro: texto(d.last_error) })}
          </div>
        )}
      </>
    )
  }
  switch (servico.key) {
    case 'api':
      return <>{d.up_since ? t('status.inc.desde', { quando: dataHora(texto(d.up_since)) }) : '—'}</>
    case 'database':
      return <>{texto(d.dialect) || texto(d.error) || '—'}</>
    case 'pampufa_jwks':
      if (servico.state === 'off') return <>{t('status.det.sem_pampufa')}</>
      if (d.error) return <span className="ng-status-erro">{texto(d.error)}</span>
      return (
        <>
          {t('status.det.chaves', { n: texto(d.keys) })} · {t('status.det.http', { status: texto(d.status) })}
        </>
      )
    case 'pampufa_outbox':
      if (servico.state === 'off') return <>{t('status.det.sem_pampufa')}</>
      partes.push(t('status.det.pendentes', { n: texto(d.pending) }))
      if (d.oldest_pending_at) partes.push(t('status.det.mais_antigo', { quando: dataHora(texto(d.oldest_pending_at)) }))
      return (
        <>
          {partes.join(' · ')}
          {Boolean(d.last_error) && <div className="ng-status-erro">{texto(d.last_error)}</div>}
        </>
      )
    case 'devops_integrations':
      if (!d.active) return <>{t('status.det.nenhuma')}</>
      return (
        <>
          {t('status.det.integracoes', { n: texto(d.active) })} ·{' '}
          {d.last_event_at ? t('status.det.ultimo_evento', { quando: dataHora(texto(d.last_event_at)) }) : t('status.det.sem_evento')}
        </>
      )
    case 'devops_subscriptions': {
      if (!d.active) return <>{t('status.det.nenhuma')}</>
      partes.push(t('status.det.integracoes', { n: texto(d.active) }))
      if (d.last_delivery_at) partes.push(t('status.det.ultima_entrega', { quando: dataHora(texto(d.last_delivery_at)) }))
      const falhando = Array.isArray(d.failing) ? (d.failing as string[]) : []
      return (
        <>
          {partes.join(' · ')}
          {falhando.length > 0 && <div className="ng-status-erro">{t('status.det.falhando', { nomes: falhando.join(', ') })}</div>}
        </>
      )
    }
    default:
      return <>—</>
  }
}

function BlocoVersao({ versao, api }: { versao: Versao; api?: Servico }) {
  const { t, dataHora } = useT()
  const local = versao.versao === 'local'
  const linhas: [Chave, string][] = [
    ['status.versao.versao', local ? t('status.versao.local') : versao.versao],
    ['status.versao.commit', commitCurto(versao.commit)],
    ['status.versao.data_build', dataHora(versao.data_build)],
    ['status.versao.no_ar_desde', dataHora(versao.no_ar_desde)],
    ['status.versao.ambiente', versao.ambiente],
    ['status.versao.codigo', versao.code_version],
    ['status.versao.api_desde', dataHora(typeof api?.detail.up_since === 'string' ? api.detail.up_since : null)],
  ]
  return (
    <section className="card">
      <h3>{t('status.versao.titulo')}</h3>
      <dl className="ng-status-versao">
        {linhas.map(([chave, valor]) => (
          <div key={chave}>
            <dt>{t(chave)}</dt>
            <dd title={chave === 'status.versao.commit' ? (versao.commit ?? undefined) : undefined}>{valor || '—'}</dd>
          </div>
        ))}
      </dl>
    </section>
  )
}

function BlocoNotas({ notas }: { notas: Nota[] }) {
  const { t, data } = useT()
  return (
    <section className="card">
      <h3>{t('status.notas.titulo')}</h3>
      {notas.length === 0 ? (
        <p className="mini">{t('status.notas.vazio')}</p>
      ) : (
        notas.map((nota) => (
          <article key={nota.version} className={`ng-status-nota${nota.current ? ' atual' : ''}`}>
            <h4>
              {nota.version === 'unreleased' ? t('status.notas.nao_publicado') : nota.version}
              {nota.date && <span className="mini"> · {data(nota.date)}</span>}
              {nota.current && (
                <>
                  {' '}
                  <Tag cor="verde">{t('status.notas.no_ar')}</Tag>
                </>
              )}
            </h4>
            <ul>
              {nota.items.map((item, i) => (
                <li key={i}>{item.replace(/\*\*|`/g, '')}</li>
              ))}
            </ul>
          </article>
        ))
      )}
    </section>
  )
}

function BlocoIncidentes({
  titulo,
  vazio,
  itens,
  nomes,
  acao,
}: {
  titulo: string
  vazio: string
  itens: Incidente[]
  nomes: string[]
  acao?: ReactNode
}) {
  return (
    <section className="card">
      <div className="ng-barra">
        <h3>{titulo}</h3>
        <span className="ng-espaco" />
        {acao}
      </div>
      {itens.length === 0 ? <p className="mini">{vazio}</p> : itens.map((i) => <CartaoIncidente key={i.id} incidente={i} nomes={nomes} />)}
    </section>
  )
}

function CartaoIncidente({ incidente, nomes }: { incidente: Incidente; nomes: string[] }) {
  const { t, dataHora } = useT()
  const { produto } = useNagare()
  const queryClient = useQueryClient()
  const avisar = useAvisos()
  const [janela, setJanela] = useState<'atualizar' | 'editar' | 'remover' | null>(null)
  const remover = useMutation({
    mutationFn: () => nagare(produto, `/status/incidents/${incidente.id}`, { metodo: 'DELETE' }),
    onSuccess: () => {
      void queryClient.invalidateQueries({ queryKey: chaveStatus(produto) })
      avisar(t('status.inc.removido'), 'ok')
    },
    onError: (erro) => avisar(mensagemDeErro(erro, t), 'erro'),
  })
  const quando =
    incidente.kind === 'maintenance'
      ? t('status.inc.janela', { inicio: dataHora(incidente.starts_at), fim: dataHora(incidente.ends_at) })
      : incidente.ends_at
        ? t('status.inc.resolvido_em', { quando: dataHora(incidente.ends_at) })
        : t('status.inc.desde', { quando: dataHora(incidente.starts_at) })
  return (
    <article className="ng-status-incidente">
      <div className="ng-barra">
        <strong>{incidente.title}</strong>
        <Tag cor="azul">{t(`status.situacao.${incidente.state}` as Chave)}</Tag>
        {incidente.kind === 'incident' && <Tag cor={corDoImpacto(incidente.impact)}>{t(`status.impacto.${incidente.impact}` as Chave)}</Tag>}
        <span className="ng-espaco" />
        <button type="button" className="btn sm" aria-label={t('a11y.acao_de', { acao: t('status.inc.atualizar'), nome: incidente.title })} onClick={() => setJanela('atualizar')}>
          {t('status.inc.atualizar')}
        </button>
        <button type="button" className="btn sm ghost" aria-label={t('a11y.acao_de', { acao: t('status.inc.editar'), nome: incidente.title })} onClick={() => setJanela('editar')}>
          {t('status.inc.editar')}
        </button>
        <button type="button" className="btn sm ghost" aria-label={t('a11y.acao_de', { acao: t('status.inc.remover'), nome: incidente.title })} onClick={() => setJanela('remover')}>
          {t('status.inc.remover')}
        </button>
      </div>
      <p className="mini">
        {quando}
        {incidente.components.length > 0 &&
          ` · ${incidente.components.map((c) => (nomes.includes(c) ? t(chaveDoServico(c)) : c)).join(', ')}`}
      </p>
      <ol className="ng-status-linha">
        {incidente.updates.map((u) => (
          <li key={u.id}>
            <span className="mini">
              {dataHora(u.created_at)} · {t(`status.situacao.${u.state}` as Chave)}
            </span>
            <div>{u.body}</div>
          </li>
        ))}
      </ol>
      {janela === 'atualizar' && <JanelaAtualizar incidente={incidente} fechar={() => setJanela(null)} />}
      {janela === 'editar' && <JanelaEditar incidente={incidente} nomes={nomes} fechar={() => setJanela(null)} />}
      {janela === 'remover' && (
        <Janela
          titulo={t('status.inc.remover_titulo', { titulo: incidente.title })}
          fechar={() => setJanela(null)}
          largura={460}
          rodape={
            <>
              <button
                className="btn danger"
                type="button"
                onClick={() => {
                  remover.mutate()
                  setJanela(null)
                }}
              >
                {t('status.inc.remover')}
              </button>
              <button className="btn ghost" type="button" autoFocus onClick={() => setJanela(null)}>
                {t('comum.cancelar')}
              </button>
            </>
          }
        >
          <p>{t('status.inc.remover_texto')}</p>
        </Janela>
      )}
    </article>
  )
}

/** Hook comum das janelas que gravam: invalida o status, avisa e fecha. */
function useGravar<T>(fechar: () => void, enviar: (corpo: T) => Promise<unknown>) {
  const { t } = useT()
  const { produto } = useNagare()
  const queryClient = useQueryClient()
  const avisar = useAvisos()
  return useMutation({
    mutationFn: enviar,
    onSuccess: () => {
      void queryClient.invalidateQueries({ queryKey: chaveStatus(produto) })
      avisar(t('status.inc.gravado'), 'ok')
      fechar()
    },
  })
}

function Componentes({ nomes, escolhidos, mudar }: { nomes: string[]; escolhidos: string[]; mudar: (lista: string[]) => void }) {
  const { t } = useT()
  return (
    <fieldset className="campo ng-status-componentes">
      <legend>{t('status.inc.componentes')}</legend>
      {nomes.map((nome) => (
        <label key={nome} className="ng-alternar">
          <input
            type="checkbox"
            checked={escolhidos.includes(nome)}
            onChange={(e) => mudar(e.target.checked ? [...escolhidos, nome] : escolhidos.filter((c) => c !== nome))}
          />
          {t(chaveDoServico(nome))}
        </label>
      ))}
    </fieldset>
  )
}

function JanelaNovo({ tipo, nomes, fechar }: { tipo: Tipo; nomes: string[]; fechar: () => void }) {
  const { t } = useT()
  const { produto } = useNagare()
  const [titulo, setTitulo] = useState('')
  const [impacto, setImpacto] = useState<Impacto>(tipo === 'incident' ? 'minor' : 'none')
  const [situacao, setSituacao] = useState<Situacao>(situacaoInicial(tipo))
  const [componentes, setComponentes] = useState<string[]>([])
  const [inicio, setInicio] = useState('')
  const [fim, setFim] = useState('')
  const [texto, setTexto] = useState('')
  const gravar = useGravar(fechar, (corpo: Record<string, unknown>) =>
    nagare(produto, '/status/incidents', { metodo: 'POST', corpo }),
  )
  const manutencao = tipo === 'maintenance'
  return (
    <Janela
      titulo={manutencao ? t('status.inc.nova_manutencao') : t('status.inc.novo_incidente')}
      fechar={fechar}
      rodape={
        <>
          <button className="btn" type="submit" form="form-status-novo" disabled={gravar.isPending}>
            {t('comum.salvar')}
          </button>
          <button className="btn ghost" type="button" onClick={fechar}>
            {t('comum.cancelar')}
          </button>
        </>
      }
    >
      <form
        id="form-status-novo"
        noValidate
        onSubmit={(e) => {
          e.preventDefault()
          if (!conferirObrigatorios(e.currentTarget)) return
          gravar.mutate({
            kind: tipo,
            title: titulo,
            impact: impacto,
            state: situacao,
            components: componentes,
            starts_at: localParaIso(inicio),
            ends_at: localParaIso(fim),
            body: texto,
          })
        }}
      >
        <label className="campo">
          <span>
            {t('status.inc.titulo')}
            <Obrigatorio />
          </span>
          <input value={titulo} maxLength={200} autoFocus required onChange={(e) => setTitulo(e.target.value)} />
        </label>
        <div className="ng-linha-campos">
          <label className="campo">
            <span>{t('status.inc.impacto')}</span>
            <select value={impacto} onChange={(e) => setImpacto(e.target.value as Impacto)}>
              {IMPACTOS.map((i) => (
                <option key={i} value={i}>
                  {t(`status.impacto.${i}` as Chave)}
                </option>
              ))}
            </select>
          </label>
          <label className="campo">
            <span>{t('status.inc.estado')}</span>
            <select value={situacao} onChange={(e) => setSituacao(e.target.value as Situacao)}>
              {SITUACOES[tipo].map((s) => (
                <option key={s} value={s}>
                  {t(`status.situacao.${s}` as Chave)}
                </option>
              ))}
            </select>
          </label>
        </div>
        <div className="ng-linha-campos">
          <label className="campo">
            <span>
              {t('status.inc.inicio')}
              {manutencao && <Obrigatorio />}
            </span>
            <input type="datetime-local" value={inicio} required={manutencao} onChange={(e) => setInicio(e.target.value)} />
          </label>
          {manutencao && (
            <label className="campo">
              <span>
                {t('status.inc.fim_previsto')}
                <Obrigatorio />
              </span>
              <input type="datetime-local" value={fim} required onChange={(e) => setFim(e.target.value)} />
            </label>
          )}
        </div>
        <Componentes nomes={nomes} escolhidos={componentes} mudar={setComponentes} />
        <label className="campo">
          <span>
            {t('status.inc.texto')}
            <Obrigatorio />
          </span>
          <textarea rows={3} maxLength={4000} value={texto} required onChange={(e) => setTexto(e.target.value)} />
        </label>
      </form>
      {gravar.isError && <Aviso tipo="erro">{mensagemDeErro(gravar.error, t)}</Aviso>}
    </Janela>
  )
}

function JanelaAtualizar({ incidente, fechar }: { incidente: Incidente; fechar: () => void }) {
  const { t } = useT()
  const { produto } = useNagare()
  const [situacao, setSituacao] = useState<Situacao>(incidente.state)
  const [texto, setTexto] = useState('')
  const gravar = useGravar(fechar, (corpo: { state: Situacao; body: string }) =>
    nagare(produto, `/status/incidents/${incidente.id}/updates`, { metodo: 'POST', corpo }),
  )
  return (
    <Janela
      titulo={t('status.inc.atualizar_titulo', { titulo: incidente.title })}
      fechar={fechar}
      rodape={
        <>
          <button className="btn" type="submit" form="form-status-atualizar" disabled={gravar.isPending}>
            {t('comum.salvar')}
          </button>
          <button className="btn ghost" type="button" onClick={fechar}>
            {t('comum.cancelar')}
          </button>
        </>
      }
    >
      <form
        id="form-status-atualizar"
        noValidate
        onSubmit={(e) => {
          e.preventDefault()
          if (conferirObrigatorios(e.currentTarget)) gravar.mutate({ state: situacao, body: texto })
        }}
      >
        <label className="campo">
          <span>{t('status.inc.estado')}</span>
          <select value={situacao} onChange={(e) => setSituacao(e.target.value as Situacao)}>
            {SITUACOES[incidente.kind].map((s) => (
              <option key={s} value={s}>
                {t(`status.situacao.${s}` as Chave)}
              </option>
            ))}
          </select>
        </label>
        <label className="campo">
          <span>
            {t('status.inc.texto_atualizacao')}
            <Obrigatorio />
          </span>
          <textarea rows={3} maxLength={4000} value={texto} autoFocus required onChange={(e) => setTexto(e.target.value)} />
        </label>
      </form>
      {gravar.isError && <Aviso tipo="erro">{mensagemDeErro(gravar.error, t)}</Aviso>}
    </Janela>
  )
}

function JanelaEditar({ incidente, nomes, fechar }: { incidente: Incidente; nomes: string[]; fechar: () => void }) {
  const { t } = useT()
  const { produto } = useNagare()
  const [titulo, setTitulo] = useState(incidente.title)
  const [impacto, setImpacto] = useState<Impacto>(incidente.impact)
  const [componentes, setComponentes] = useState<string[]>(incidente.components)
  const [inicio, setInicio] = useState(isoParaLocal(incidente.starts_at))
  const [fim, setFim] = useState(isoParaLocal(incidente.ends_at))
  const gravar = useGravar(fechar, (corpo: Record<string, unknown>) =>
    nagare(produto, `/status/incidents/${incidente.id}`, { metodo: 'PATCH', corpo }),
  )
  return (
    <Janela
      titulo={t('status.inc.editar_titulo', { titulo: incidente.title })}
      fechar={fechar}
      rodape={
        <>
          <button className="btn" type="submit" form="form-status-editar" disabled={gravar.isPending}>
            {t('comum.salvar')}
          </button>
          <button className="btn ghost" type="button" onClick={fechar}>
            {t('comum.cancelar')}
          </button>
        </>
      }
    >
      <form
        id="form-status-editar"
        noValidate
        onSubmit={(e) => {
          e.preventDefault()
          if (!conferirObrigatorios(e.currentTarget)) return
          gravar.mutate({
            title: titulo,
            impact: impacto,
            components: componentes,
            starts_at: localParaIso(inicio),
            ends_at: localParaIso(fim),
          })
        }}
      >
        <label className="campo">
          <span>
            {t('status.inc.titulo')}
            <Obrigatorio />
          </span>
          <input value={titulo} maxLength={200} required onChange={(e) => setTitulo(e.target.value)} />
        </label>
        <label className="campo">
          <span>{t('status.inc.impacto')}</span>
          <select value={impacto} onChange={(e) => setImpacto(e.target.value as Impacto)}>
            {IMPACTOS.map((i) => (
              <option key={i} value={i}>
                {t(`status.impacto.${i}` as Chave)}
              </option>
            ))}
          </select>
        </label>
        <div className="ng-linha-campos">
          <label className="campo">
            <span>{t('status.inc.inicio')}</span>
            <input type="datetime-local" value={inicio} onChange={(e) => setInicio(e.target.value)} />
          </label>
          <label className="campo">
            <span>{incidente.kind === 'maintenance' ? t('status.inc.fim_previsto') : t('status.inc.fim')}</span>
            <input type="datetime-local" value={fim} onChange={(e) => setFim(e.target.value)} />
          </label>
        </div>
        <Componentes nomes={nomes} escolhidos={componentes} mudar={setComponentes} />
      </form>
      {gravar.isError && <Aviso tipo="erro">{mensagemDeErro(gravar.error, t)}</Aviso>}
    </Janela>
  )
}
