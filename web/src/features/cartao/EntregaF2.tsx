/**
 * As secoes da F2 DevOps na aba Entrega (NGK-134, "onde o dev espera"):
 * - Esteira (flag `devops_dev_feedback`, DVO-04): tempo de esteira, no vermelho, reexecucoes,
 *   testes instaveis e as ultimas execucoes;
 * - Esperas (a mesma flag, DVO-06): o que o cartao espera, ha quanto tempo, o limite e se ja
 *   bloqueia;
 * - Depende de (flag `devops_dependencies`, DVO-08): do que o cartao depende, quem espera por ele,
 *   incluir, resolver e remover.
 */

import { useState } from 'react'
import { Link } from 'react-router-dom'
import { Carregando, ErroDeApi, Tag } from '@pampufa/ui'

import { useNagare } from '../../app/contexto'
import { TIPOS_DE_DEPENDENCIA, type CartaoDetalhe, type Dependencia, type TipoDeDependencia } from '../../api/tipos'
import { useDicaDoCampo } from '../../componentes/dicaDoCampo'
import { Obrigatorio } from '../../componentes/Obrigatorio'
import { Janela } from '../../componentes/Sobreposicao'
import { useT, type Chave } from '../../i18n'
import { useDependencias, useEsperas, useEsteira } from '../devops/consultas'
import { chaveDoEstado, corDoEstado } from '../devops/entrega'
import {
  CAMPOS_DA_DEPENDENCIA,
  FORM_DE_DEPENDENCIA_VAZIO,
  chaveDoTipoDeEspera,
  commitCurto,
  corDaEspera,
  corpoDaDependencia,
  duracaoCurta,
  nomeDaEspera,
  ordenarDependencias,
  textoDaEspera,
  type ErroDaDependencia,
  type FormDeDependencia,
} from '../devops/ondeEspera'
import { useAcaoNoCartao } from './acoes'

function Externo({ url, children }: { url: string | null | undefined; children: string }) {
  return url ? (
    <a href={url} target="_blank" rel="noreferrer">
      {children}
    </a>
  ) : (
    <>{children}</>
  )
}

// ----------------------------------------------------------------- Esteira

export function SecaoEsteira({ cartao }: { cartao: CartaoDetalhe }) {
  const tr = useT()
  const { t, dataHora, numero } = tr
  const ci = useEsteira(cartao.id)
  return (
    <section className="ng-entrega-secao">
      <h3 className="ng-subtitulo">{t('esteira.titulo')}</h3>
      {ci.isPending ? (
        <Carregando texto={t('comum.carregando')} />
      ) : ci.isError ? (
        <ErroDeApi erro={ci.error} />
      ) : ci.data.runs_total === 0 && ci.data.runs.length === 0 ? (
        <p className="mini">{t('esteira.vazio')}</p>
      ) : (
        <>
          <dl className="ng-esteira-numeros">
            <div>
              <dt>{t('esteira.tempo')}</dt>
              <dd>{duracaoCurta(ci.data.pipeline_seconds, tr)}</dd>
            </div>
            <div className={ci.data.red_now ? 'vermelho' : undefined}>
              <dt>{t('esteira.no_vermelho')}</dt>
              <dd>
                {duracaoCurta(ci.data.red_seconds, tr)} {ci.data.red_now && <Tag cor="vermelho">{t('esteira.vermelho_agora')}</Tag>}
              </dd>
            </div>
            <div>
              <dt>{t('esteira.execucoes')}</dt>
              <dd>{numero(ci.data.runs_total)}</dd>
            </div>
            <div>
              <dt>{t('esteira.reexecucoes')}</dt>
              <dd>{numero(ci.data.reruns)}</dd>
            </div>
          </dl>
          {ci.data.flaky.length > 0 && (
            <p className="mini ng-esteira-instaveis">
              <b>{t('esteira.instaveis')}:</b>{' '}
              {ci.data.flaky.map((nome) => (
                <Tag key={nome} cor="amarelo">
                  {nome}
                </Tag>
              ))}
            </p>
          )}
          {ci.data.runs.length > 0 && (
            <>
              <h4 className="mini ng-esteira-ultimas">{t('esteira.ultimas')}</h4>
              <ul className="ng-vinculos">
                {ci.data.runs.map((r, i) => {
                  const estado = r.outcome ? chaveDoEstado(r.outcome) : null
                  const quando = r.finished_at ?? r.started_at
                  return (
                    <li key={`${r.name}-${r.run ?? ''}-${i}`}>
                      <span className="ng-vinculo-nome">
                        <Externo url={r.url}>{r.name}</Externo>
                        {r.run && <span className="mono mini"> #{r.run}</span>}
                        {(r.branch || r.commit) && (
                          <span className="mini"> · {[r.branch, commitCurto(r.commit)].filter(Boolean).join(' @ ')}</span>
                        )}
                      </span>
                      {r.outcome && <Tag cor={corDoEstado(r.outcome)}>{estado ? t(estado) : r.outcome}</Tag>}
                      {r.attempt != null && r.attempt > 1 && <Tag>{t('esteira.tentativa', { n: r.attempt })}</Tag>}
                      {r.seconds != null && <span className="mini">{duracaoCurta(r.seconds, tr)}</span>}
                      {quando && (
                        <time className="mini" dateTime={quando}>
                          {dataHora(quando)}
                        </time>
                      )}
                    </li>
                  )
                })}
              </ul>
            </>
          )}
        </>
      )}
    </section>
  )
}

// ----------------------------------------------------------------- Esperas

export function SecaoEsperas({ cartao }: { cartao: CartaoDetalhe }) {
  const tr = useT()
  const { t } = tr
  const esperas = useEsperas(cartao.id)
  return (
    <section className="ng-entrega-secao">
      <h3 className="ng-subtitulo">{t('esperas.titulo')}</h3>
      {esperas.isPending ? (
        <Carregando texto={t('comum.carregando')} />
      ) : esperas.isError ? (
        <ErroDeApi erro={esperas.error} />
      ) : esperas.data.length === 0 ? (
        <p className="mini">{t('esperas.vazio')}</p>
      ) : (
        <>
          <ul className="ng-vinculos ng-esperas">
            {esperas.data.map((w) => (
              <li key={w.id} className={w.blocking ? 'bloqueia' : w.state}>
                <span className="ng-vinculo-tipo">{t(chaveDoTipoDeEspera(w.kind))}</span>
                <span className="ng-vinculo-nome">
                  <Externo url={w.url}>{nomeDaEspera(w, tr)}</Externo>
                  {w.title && w.subject && <span className="mono mini"> {w.subject}</span>}
                </span>
                <Tag cor={corDaEspera(w)}>{t(`espera.estado.${w.state}` as Chave)}</Tag>
                {w.blocking && <Tag cor="vermelho">{t('espera.bloqueia')}</Tag>}
                <span className="mini">{textoDaEspera(w, tr)}</span>
              </li>
            ))}
          </ul>
          <p className="mini">{t('esperas.dica')}</p>
        </>
      )}
    </section>
  )
}

// ----------------------------------------------------------------- Depende de

const ROTULO_DO_CAMPO: Record<Exclude<keyof FormDeDependencia, 'tipo' | 'rotulo'>, Chave> = {
  chave: 'dependencia.chave',
  repositorio: 'dependencia.repositorio',
  numero: 'dependencia.numero',
  ambiente: 'dependencia.ambiente',
  servico: 'dependencia.servico',
  versao: 'dependencia.versao',
  url: 'dependencia.url',
}

const ERRO_DO_CAMPO: Record<Exclude<ErroDaDependencia, 'falta'>, Chave> = {
  numero: 'dependencia.numero_invalido',
  url: 'dependencia.url_invalida',
}

export function SecaoDependencias({ cartao, editavel }: { cartao: CartaoDetalhe; editavel: boolean }) {
  const { t, dataHora } = useT()
  const { rotaDoCartao } = useNagare()
  const dependencias = useDependencias(cartao.id)
  const resolver = useAcaoNoCartao<Dependencia>(cartao, 'dependencia.resolvida')
  const removerAcao = useAcaoNoCartao<{ ok: boolean }>(cartao, 'dependencia.removida')
  const ocupado = resolver.isPending || removerAcao.isPending
  const [incluindo, setIncluindo] = useState(false)
  const [remover, setRemover] = useState<Dependencia | null>(null)

  const linha = (d: Dependencia, lado: 'depends_on' | 'blocking') => (
    <li key={d.id} className={d.state === 'resolved' ? 'resolvida' : undefined}>
      <span className="ng-vinculo-tipo">{t(`dependencia.tipo.${d.kind}` as Chave)}</span>
      <span className="ng-vinculo-nome">
        {lado === 'blocking' ? (
          d.card_key ? (
            <>
              <Link to={rotaDoCartao(d.card_key)}>{d.card_key}</Link>
              {d.card_title && <span> — {d.card_title}</span>}
            </>
          ) : (
            d.label
          )
        ) : d.target_card ? (
          <>
            <Link to={rotaDoCartao(d.target_card.key)}>{d.target_card.key}</Link> — {d.target_card.title}
            <span className="mini"> · {d.target_card.board_name}</span>
          </>
        ) : (
          <Externo url={d.url}>{d.label}</Externo>
        )}
      </span>
      <Tag cor={d.state === 'open' ? 'amarelo' : 'verde'}>{t(`dependencia.estado.${d.state}` as Chave)}</Tag>
      {d.target_card?.delivered && <Tag cor="verde">{t('dependencia.entregue')}</Tag>}
      {d.state === 'resolved' && d.resolved_by_event && <span className="mini">{t('dependencia.pelo_evento')}</span>}
      <time className="mini" dateTime={d.resolved_at ?? d.created_at}>
        {dataHora(d.resolved_at ?? d.created_at)}
      </time>
      {editavel && lado === 'depends_on' && (
        <span className="acoes">
          {d.state === 'open' && (
            <button
              type="button"
              className="link"
              disabled={ocupado}
              aria-label={`${t('dependencia.resolver')}: ${d.label}`}
              onClick={() => resolver.mutate({ caminho: `/dependencies/${encodeURIComponent(d.id)}/resolve`, metodo: 'POST' })}
            >
              {t('dependencia.resolver')}
            </button>
          )}
          <button type="button" className="link" disabled={ocupado} aria-label={`${t('dependencia.remover')}: ${d.label}`} onClick={() => setRemover(d)}>
            {t('dependencia.remover')}
          </button>
        </span>
      )}
    </li>
  )

  return (
    <section className="ng-entrega-secao">
      <div className="ng-barra ng-entrega-barra">
        <h3 className="ng-subtitulo">{t('dependencias.titulo')}</h3>
        <span className="ng-espaco" />
        {editavel && !incluindo && (
          <button type="button" className="btn sm sec" onClick={() => setIncluindo(true)}>
            {t('dependencia.incluir')}
          </button>
        )}
      </div>
      {dependencias.isPending ? (
        <Carregando texto={t('comum.carregando')} />
      ) : dependencias.isError ? (
        <ErroDeApi erro={dependencias.error} />
      ) : (
        <>
          {dependencias.data.depends_on.length === 0 ? (
            <p className="mini">{t('dependencias.vazio')}</p>
          ) : (
            <ul className="ng-vinculos ng-dependencias">{ordenarDependencias(dependencias.data.depends_on).map((d) => linha(d, 'depends_on'))}</ul>
          )}
          <p className="mini">{t('dependencias.dica')}</p>
          {incluindo && <FormDependencia cartao={cartao} fechar={() => setIncluindo(false)} />}
          {dependencias.data.blocking.length > 0 && (
            <>
              <h4 className="mini ng-esteira-ultimas" title={t('dependencias.bloqueando_dica')}>
                {t('dependencias.bloqueando')}
              </h4>
              <p className="visualmente-oculto">{t('dependencias.bloqueando_dica')}</p>
              <ul className="ng-vinculos ng-dependencias">{ordenarDependencias(dependencias.data.blocking).map((d) => linha(d, 'blocking'))}</ul>
            </>
          )}
        </>
      )}
      {remover && (
        <Janela
          titulo={t('dependencia.remover_titulo')}
          fechar={() => setRemover(null)}
          largura={460}
          rodape={
            <>
              <button
                className="btn"
                type="button"
                onClick={() => {
                  removerAcao.mutate({ caminho: `/dependencies/${encodeURIComponent(remover.id)}`, metodo: 'DELETE' }, { onSuccess: () => setRemover(null) })
                }}
                disabled={ocupado}
              >
                {t('dependencia.remover')}
              </button>
              <button className="btn ghost" type="button" autoFocus onClick={() => setRemover(null)}>
                {t('comum.cancelar')}
              </button>
            </>
          }
        >
          <p>{t('dependencia.remover_texto', { rotulo: remover.label, chave: cartao.key })}</p>
        </Janela>
      )}
    </section>
  )
}

function FormDependencia({ cartao, fechar }: { cartao: CartaoDetalhe; fechar: () => void }) {
  const { t } = useT()
  const dicaRotulo = useDicaDoCampo(t('dependencia.rotulo'))
  const acao = useAcaoNoCartao<Dependencia>(cartao, 'dependencia.incluida')
  const [form, setForm] = useState<FormDeDependencia>(FORM_DE_DEPENDENCIA_VAZIO)
  const [tentou, setTentou] = useState(false)
  const lido = corpoDaDependencia(form)
  const erros = tentou && lido.erros ? lido.erros : {}
  const mudar = (campo: keyof FormDeDependencia, valor: string) => setForm((f) => ({ ...f, [campo]: valor }))
  return (
    <form
      className={tentou ? 'ng-form-dependencia ng-tentou-salvar' : 'ng-form-dependencia'}
      noValidate
      onSubmit={(e) => {
        e.preventDefault()
        setTentou(true)
        if (lido.corpo) acao.mutate({ caminho: `/cards/${encodeURIComponent(cartao.id)}/dependencies`, metodo: 'POST', corpo: lido.corpo }, { onSuccess: fechar })
      }}
    >
      <label className="campo">
        <span>{t('dependencia.tipo')}</span>
        <select value={form.tipo} onChange={(e) => setForm({ ...form, tipo: e.target.value as TipoDeDependencia })}>
          {TIPOS_DE_DEPENDENCIA.map((tipo) => (
            <option key={tipo} value={tipo}>
              {t(`dependencia.tipo.${tipo}` as Chave)}
            </option>
          ))}
        </select>
      </label>
      <div className="ng-linha-campos">
        {CAMPOS_DA_DEPENDENCIA[form.tipo].map(({ campo, obrigatorio }) => {
          const nome = campo as keyof typeof ROTULO_DO_CAMPO
          const erro = erros[campo]
          return (
            <label key={campo} className="campo">
              <span>
                {t(ROTULO_DO_CAMPO[nome])}
                {obrigatorio && <Obrigatorio />}
              </span>
              <input
                className={campo === 'chave' || campo === 'numero' ? 'mono' : undefined}
                value={form[campo]}
                required={obrigatorio}
                aria-invalid={erro ? true : undefined}
                type={campo === 'url' ? 'url' : 'text'}
                inputMode={campo === 'numero' ? 'numeric' : undefined}
                maxLength={campo === 'url' ? 1000 : campo === 'chave' ? 40 : campo === 'numero' ? 11 : campo === 'ambiente' ? 40 : 300}
                placeholder={campo === 'url' ? 'https://' : undefined}
                onChange={(e) => mudar(campo, e.target.value)}
              />
              {erro && erro !== 'falta' && <small className="erro-campo">{t(ERRO_DO_CAMPO[erro])}</small>}
            </label>
          )
        })}
      </div>
      <label className="campo">
        <span>{t('dependencia.rotulo')}</span>
        <input {...dicaRotulo.campo} value={form.rotulo} maxLength={500} onChange={(e) => mudar('rotulo', e.target.value)} />
        <small className="mini" {...dicaRotulo.dica}>
          {t('dependencia.rotulo_dica')}
        </small>
      </label>
      <div className="acoes">
        <button className="btn sm" type="submit" disabled={acao.isPending}>
          {t('dependencia.incluir')}
        </button>
        <button className="btn sm ghost" type="button" onClick={fechar}>
          {t('comum.cancelar')}
        </button>
      </div>
    </form>
  )
}
