/**
 * F4 DevOps (NGK-136) na aba Entrega do cartao:
 * - com `devops_failure_demand`, o incidente do cartao de falha (severidade, ambiente, o deploy
 *   ativo e as **mudancas recentes**, cada uma com "Confirmar causa" e "Descartar"), e, no cartao
 *   que estava no deploy, os incidentes de que ele e mudanca recente;
 * - com `devops_security_demand`, o achado de seguranca e o prazo de correcao (o SLA lido como o
 *   SLE).
 * "Mudancas recentes" e lista mecanica, sem analise (decisao do Paulo, 10/12/2026).
 */

import { Tag } from '@pampufa/ui'

import type { AchadoDeSeguranca, Incidente } from '../../api/tipos'
import { useT } from '../../i18n'
import { useDecidirMudanca } from '../devops/consultas'
import {
  acoesDaMudanca,
  chaveDaAcao,
  chaveDaContagem,
  chaveDaSeveridade,
  chaveDoEstadoDaMudanca,
  chaveDoEstadoDoAchado,
  chaveDoMotivoSemCartao,
  corDaSeveridade,
  corDoEstadoDaMudanca,
  larguraDoSla,
  tomDoSla,
} from '../devops/demanda'

function horas(valor: number | null, numero: (v: number, casas?: number) => string, t: ReturnType<typeof useT>['t']): string {
  if (valor == null) return '—'
  if (valor >= 48) return `${numero(valor / 24, 1)} ${t('unidade.dias')}`
  return `${numero(valor, valor < 10 ? 1 : 0)} ${t('dora.horas')}`
}

function CabecalhoDoIncidente({ incidente }: { incidente: Incidente }) {
  const { t, dataHora, numero } = useT()
  const partes = [
    t('f4.aberto_em', { quando: dataHora(incidente.detected_at) }),
    incidente.environment && t('f4.ambiente', { ambiente: incidente.environment }),
    incidente.service && t('f4.servico', { servico: incidente.service }),
    incidente.resolved_at && t('f4.resolvido_em', { quando: dataHora(incidente.resolved_at) }),
    incidente.recovery_hours != null && t('f4.recuperacao_em', { horas: horas(incidente.recovery_hours, numero, t) }),
  ].filter(Boolean)
  const titulo = incidente.title || incidente.external_id
  return (
    <div className="ng-incidente-cabeca">
      <div>
        <Tag cor={corDaSeveridade(incidente.severity)}>{t(chaveDaSeveridade(incidente.severity))}</Tag>{' '}
        <Tag cor={incidente.state === 'open' ? 'vermelho' : 'verde'}>{t(incidente.state === 'open' ? 'entrega.estado.open' : 'entrega.estado.resolved')}</Tag>{' '}
        {incidente.url ? (
          <a href={incidente.url} target="_blank" rel="noreferrer">
            {titulo}
          </a>
        ) : (
          <b>{titulo}</b>
        )}
      </div>
      <div className="mini">
        {t('f4.incidente_resumo', { fonte: incidente.source, id: incidente.external_id })} · {partes.join(' · ')}
      </div>
    </div>
  )
}

/** O incidente do cartao de falha: o deploy ativo e as mudancas recentes. */
export function SecaoIncidente({ incidente, podeDecidir }: { incidente: Incidente; podeDecidir: boolean }) {
  const { t, dataHora } = useT()
  const decidir = useDecidirMudanca()
  const motivo = chaveDoMotivoSemCartao(incidente.skipped)
  const deploy = incidente.deployment
  return (
    <section className="ng-entrega-secao ng-incidente">
      <h3 className="ng-subtitulo">{t('f4.incidente')}</h3>
      <CabecalhoDoIncidente incidente={incidente} />
      {motivo && <p className="mini">{t(motivo)}</p>}
      {deploy && (
        <p className="mini">
          {t('f4.deploy_ativo', {
            ambiente: deploy.environment,
            versao: [deploy.service, deploy.version].filter(Boolean).join(' ') || deploy.commit?.slice(0, 8) || '',
            quando: dataHora(deploy.deployed_at),
          })}
        </p>
      )}
      <p className="mini">{t(chaveDaContagem(incidente))}</p>

      <h4 className="ng-subtitulo-menor">{t('f4.mudancas_recentes')}</h4>
      <p className="mini">{t('f4.mudancas_nota')}</p>
      {incidente.changes.length === 0 ? (
        <p className="mini">{t('f4.mudancas_vazio')}</p>
      ) : (
        <ul className="ng-mudancas">
          {incidente.changes.map((m) => (
            <li key={m.card_id} className={`ng-mudanca ${m.state}`}>
              <span className="ng-vinculo-nome">
                <b className="mono">{m.card_key}</b> {m.title}
                {m.origin === 'named' && <span className="mini"> · {t('f4.citado')}</span>}
              </span>
              <Tag cor={corDoEstadoDaMudanca(m.state)}>{t(chaveDoEstadoDaMudanca(m.state))}</Tag>
              {podeDecidir && (
                <span className="acoes">
                  {acoesDaMudanca(m.state).map((acao) => (
                    <button
                      key={acao}
                      type="button"
                      className={`btn sm${acao === 'confirmed' ? '' : ' ghost'}`}
                      disabled={decidir.isPending}
                      aria-label={`${t(chaveDaAcao(acao))} — ${m.card_key}`}
                      onClick={() => decidir.mutate({ incidente: incidente.id, cartao: m.card_id, decisao: acao })}
                    >
                      {t(chaveDaAcao(acao))}
                    </button>
                  ))}
                </span>
              )}
            </li>
          ))}
        </ul>
      )}
    </section>
  )
}

/** No cartao que estava no deploy: os incidentes de que ele e mudanca recente. */
export function SecaoMudancaDe({ incidentes, cartaoId, podeDecidir }: { incidentes: Incidente[]; cartaoId: string; podeDecidir: boolean }) {
  const { t } = useT()
  const decidir = useDecidirMudanca()
  return (
    <section className="ng-entrega-secao">
      <h3 className="ng-subtitulo">{t('f4.mudanca_de')}</h3>
      <p className="mini">{t('f4.mudanca_de_nota')}</p>
      <ul className="ng-mudancas">
        {incidentes.map((i) => {
          const minha = i.changes.find((m) => m.card_id === cartaoId)
          return (
            <li key={i.id} className={`ng-mudanca ${minha?.state ?? ''}`}>
              <CabecalhoDoIncidente incidente={i} />
              {i.card && (
                <span className="mini">
                  <b className="mono">{i.card.key}</b>
                </span>
              )}
              {minha && <Tag cor={corDoEstadoDaMudanca(minha.state)}>{t(chaveDoEstadoDaMudanca(minha.state))}</Tag>}
              {minha && podeDecidir && (
                <span className="acoes">
                  {acoesDaMudanca(minha.state).map((acao) => (
                    <button
                      key={acao}
                      type="button"
                      className={`btn sm${acao === 'confirmed' ? '' : ' ghost'}`}
                      disabled={decidir.isPending}
                      aria-label={`${t(chaveDaAcao(acao))} — ${i.title || i.external_id}`}
                      onClick={() => decidir.mutate({ incidente: i.id, cartao: cartaoId, decisao: acao })}
                    >
                      {t(chaveDaAcao(acao))}
                    </button>
                  ))}
                </span>
              )}
            </li>
          )
        })}
      </ul>
    </section>
  )
}

/** O achado de seguranca do cartao e o prazo de correcao. */
export function SecaoAchado({ achado }: { achado: AchadoDeSeguranca }) {
  const { t, data, dataHora, numero } = useT()
  const tom = tomDoSla(achado.sla)
  const titulo = [achado.identifier || achado.rule, achado.title && achado.title !== achado.identifier ? achado.title : null].filter(Boolean).join(' — ')
  const linhas: [string, string | null][] = [
    [t('f4.repositorio'), achado.repository],
    [t('f4.pacote'), achado.package],
    [t('f4.regra'), achado.rule && achado.identifier ? achado.rule : null],
    [t('f4.arquivo'), achado.file],
  ]
  return (
    <section className="ng-entrega-secao ng-achado">
      <h3 className="ng-subtitulo">{t('f4.achado')}</h3>
      <div>
        <Tag cor={corDaSeveridade(achado.severity)}>{t(chaveDaSeveridade(achado.severity))}</Tag>{' '}
        <Tag cor={achado.state === 'open' ? 'vermelho' : achado.state === 'fixed' ? 'verde' : 'cinza'}>{t(chaveDoEstadoDoAchado(achado.state))}</Tag>{' '}
        {achado.url ? (
          <a href={achado.url} target="_blank" rel="noreferrer">
            {titulo || achado.key}
          </a>
        ) : (
          <b>{titulo || achado.key}</b>
        )}
      </div>
      <p className="mini">{t('f4.achado_por', { ferramentas: achado.tools.join(', '), quando: dataHora(achado.found_at) })}</p>
      <dl className="ng-entrega-datas">
        {linhas
          .filter(([, valor]) => valor)
          .map(([rotulo, valor]) => (
            <div key={rotulo}>
              <dt>{rotulo}</dt>
              <dd className="mono">{valor}</dd>
            </div>
          ))}
      </dl>
      <h4 className="ng-subtitulo-menor">{t('f4.sla')}</h4>
      {achado.sla.days == null ? (
        <p className="mini">{t('f4.sla_sem')}</p>
      ) : (
        <>
          <p className="mini">
            {t('f4.sla_prazo', { dias: achado.sla.days, quando: achado.sla.due_at ? data(achado.sla.due_at) : '—' })}
            {tom === 'estourou' && (
              <>
                {' '}
                <Tag cor="vermelho">{t('f4.sla_estourado')}</Tag>
              </>
            )}
          </p>
          <div
            className={`ng-sla-barra ${tom}`}
            role="meter"
            aria-valuemin={0}
            aria-valuemax={100}
            aria-valuenow={Math.round(larguraDoSla(achado.sla.percent))}
            aria-label={t('f4.sla')}
          >
            <span style={{ width: `${larguraDoSla(achado.sla.percent)}%` }} />
          </div>
          <p className="mini">
            {achado.closed_at
              ? t('f4.sla_corrigido', { quando: dataHora(achado.closed_at), dias: numero(achado.sla.age_days, 1) })
              : t('f4.sla_idade', { dias: numero(achado.sla.age_days, 1), pct: numero(achado.sla.percent ?? 0, 0) })}
          </p>
        </>
      )}
    </section>
  )
}
