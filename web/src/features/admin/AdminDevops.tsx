/**
 * Administracao › DevOps (F1 DevOps, NGK-133; flag `devops_events`, capacidade `manage_boards`):
 * integracoes (token e segredo mostrados uma vez), ambientes em ordem, regras evento → coluna por
 * quadro e, com a flag `devops_outbound`, as assinaturas de saida (a ponte da Pampufa so leitura).
 * F2 (NGK-134): com a flag `devops_dev_feedback`, os limites de espera por quadro; as fontes novas
 * (Jenkins, Argo CD, Flux, Tekton, Spinnaker) no seletor das integracoes.
 * F4 (NGK-136): com `devops_failure_demand` ou `devops_security_demand`, a configuracao de cada
 * projeto (o que vira cartao, onde nasce, os repositorios e o mapa de severidade); as fontes de
 * incidente e de seguranca no seletor das integracoes.
 * F5 (NGK-137, DVO-17): com a flag `devops_ai_agents`, os padroes que marcam um autor como agente
 * de IA ou bot (coautores, logins de agente e de bot); mudar reclassifica o historico.
 * So no Nagare sozinho: na plataforma nao ha Administracao.
 */

import { useState, type ReactNode } from 'react'
import { useQueryClient } from '@tanstack/react-query'
import { Aviso, Carregando, ErroDeApi, Tag, Vazio } from '@pampufa/ui'

import { useNagare } from '../../app/contexto'
import { chaves } from '../../api/nagare'
import {
  CLASSES,
  ESCOPOS_INTEGRACAO,
  FONTES_INTEGRACAO,
  FORMATOS_ASSINATURA,
  GATILHOS_DE_REGRA,
  TIPOS_DE_FABRICA,
  TIPOS_PUBLICADOS,
  type Ambiente,
  type Assinatura,
  type AssinaturaComSegredo,
  type ClasseServico,
  type EscopoIntegracao,
  type FonteIntegracao,
  type FormatoAssinatura,
  type GatilhoDeRegra,
  type Integracao,
  type LimitesDeEspera,
  type IntegracaoComSegredo,
  type ModoDaRegra,
  type RegraDeEvento,
  type TesteDaAssinatura,
  SEVERIDADES,
  type AjusteDevopsProjeto,
  type AjustesDevopsProjetos,
  type Severidade,
} from '../../api/tipos'
import { useAvisos } from '../../componentes/Avisos'
import { copiar } from '../../componentes/copiar'
import { Janela } from '../../componentes/Sobreposicao'
import { Obrigatorio, conferirObrigatorios } from '../../componentes/Obrigatorio'
import { useT, type Chave } from '../../i18n'
import { useAjustesDevopsProjetos, useAmbientes, useAssinaturas, useGravarDevops, useIntegracoes, useLimitesDeEspera, usePadroesDeAgente, useRegrasDeEvento } from '../devops/consultas'
import { camposDoMapa, chaveDaSeveridade, corpoDoAjuste, corpoDoMapa, lerRepositorios, type CamposDoMapa } from '../devops/demanda'
import { camposDoGatilho, lerMapaDeAmbientes, textoDoMapa, trocarPosicao, urlDoHook } from '../devops/entrega'
import { camposDosLimites, corpoDosLimites, TIPOS_DE_LIMITE, type CampoDeLimite, type TipoDeLimite } from '../devops/ondeEspera'
import { lerListaDePadroes, MAXIMO_DE_PADROES, type PadroesDeAgente, type PadroesSalvos } from '../metricas/inteligencia'
import { useProjetos, useQuadro, useQuadros } from '../quadro/consultas'
import { ordenarColunas } from '../quadro/regras'

export function AdminDevops() {
  const { eu } = useT()
  return (
    <>
      <Integracoes />
      <Ambientes />
      <RegrasDoQuadro />
      {eu?.flags.devops_dev_feedback === true && <LimitesDoQuadro />}
      {eu?.flags.devops_ai_agents === true && <AgentesDeIa />}
      {eu?.flags.devops_outbound === true && <Assinaturas />}
      {(eu?.flags.devops_failure_demand === true || eu?.flags.devops_security_demand === true) && (
        <ProjetosDevops falha={eu?.flags.devops_failure_demand === true} seguranca={eu?.flags.devops_security_demand === true} />
      )}
    </>
  )
}

// ----------------------------------------------------------------- pecas comuns

/** `oQue` entra no nome do botao ("Copiar token"): ha varios Copiar na mesma tela (WCAG 2.4.6, NGK-168). */
function BotaoCopiar({ texto, rotulo, oQue }: { texto: string; rotulo?: string; oQue?: string }) {
  const { t } = useT()
  const avisar = useAvisos()
  return (
    <button
      type="button"
      className="btn sm sec"
      aria-label={oQue ? t('a11y.copiar_o', { o: oQue }) : undefined}
      onClick={() => void copiar(texto).then((ok) => avisar(t(ok ? 'devops.copiado' : 'devops.nao_copiado'), ok ? 'ok' : 'info'))}
    >
      {rotulo ?? t('devops.copiar')}
    </button>
  )
}

/** Um valor para colar na ferramenta, com o botao de copiar ao lado. */
function ValorParaCopiar({ rotulo, valor }: { rotulo: string; valor: string }) {
  return (
    <label className="campo">
      <span>{rotulo}</span>
      <span className="ng-copiar-valor">
        <input className="mono" readOnly aria-label={rotulo} value={valor} onFocus={(e) => e.currentTarget.select()} />
        <BotaoCopiar texto={valor} oQue={rotulo} />
      </span>
    </label>
  )
}

/** Token e segredo aparecem uma vez so (na criacao e na rotacao). */
function SegredosUmaVez({ titulo, valores, fechar }: { titulo: string; valores: { rotulo: string; valor: string }[]; fechar: () => void }) {
  const { t } = useT()
  return (
    <Janela
      titulo={titulo}
      fechar={fechar}
      largura={560}
      rodape={
        <button className="btn" type="button" onClick={fechar}>
          {t('devops.ja_copiei')}
        </button>
      }
    >
      <Aviso tipo="alerta">{t('devops.uma_vez')}</Aviso>
      {valores.map((v) => (
        <ValorParaCopiar key={v.rotulo} rotulo={v.rotulo} valor={v.valor} />
      ))}
    </Janela>
  )
}

function Confirmar({ titulo, texto, botao, fechar, confirmar }: { titulo: string; texto: ReactNode; botao: string; fechar: () => void; confirmar: () => void }) {
  const { t } = useT()
  return (
    <Janela
      titulo={titulo}
      fechar={fechar}
      largura={460}
      rodape={
        <>
          <button
            className="btn"
            type="button"
            onClick={() => {
              confirmar()
              fechar()
            }}
          >
            {botao}
          </button>
          <button className="btn ghost" type="button" autoFocus onClick={fechar}>
            {t('comum.cancelar')}
          </button>
        </>
      }
    >
      <p>{texto}</p>
    </Janela>
  )
}

function Secao({ titulo, dica, acoes, children }: { titulo: string; dica: string; acoes?: ReactNode; children: ReactNode }) {
  return (
    <section className="card ng-devops-secao">
      <div className="ng-barra">
        <h2 className="ng-subtitulo">{titulo}</h2>
        <span className="ng-espaco" />
        {acoes}
      </div>
      <p className="mini">{dica}</p>
      {children}
    </section>
  )
}

// ----------------------------------------------------------------- integracoes

function Integracoes() {
  const { t, dataHora, numero } = useT()
  const integracoes = useIntegracoes()
  const gravar = useGravarDevops<IntegracaoComSegredo>(chaves.integracoes, null)
  const [editando, setEditando] = useState<Integracao | 'nova' | null>(null)
  const [segredos, setSegredos] = useState<{ titulo: string; criada: IntegracaoComSegredo } | null>(null)
  const [rotacionar, setRotacionar] = useState<Integracao | null>(null)
  const [revogar, setRevogar] = useState<Integracao | null>(null)
  const origem = window.location.origin

  const mostrar = (titulo: string, criada: IntegracaoComSegredo) => setSegredos({ titulo, criada })

  return (
    <Secao
      titulo={t('devops.integracoes')}
      dica={t('devops.integracoes_dica')}
      acoes={
        <button type="button" className="btn sm" onClick={() => setEditando('nova')}>
          {t('devops.nova_integracao')}
        </button>
      }
    >
      {integracoes.isPending ? (
        <Carregando texto={t('comum.carregando')} />
      ) : integracoes.isError ? (
        <ErroDeApi erro={integracoes.error} />
      ) : integracoes.data.length === 0 ? (
        <Vazio titulo={t('devops.sem_integracoes')} />
      ) : (
        <div className="tabela-rolagem">
          <table className="ng-tabela">
            <thead>
              <tr>
                <th>{t('devops.nome')}</th>
                <th>{t('devops.fonte')}</th>
                <th>{t('devops.token')}</th>
                <th>{t('devops.url_do_hook')}</th>
                <th>{t('devops.mapa')}</th>
                <th>{t('devops.eventos')}</th>
                <th aria-label={t('estrutura.acoes')} />
              </tr>
            </thead>
            <tbody>
              {integracoes.data.map((i) => {
                const hook = urlDoHook(i.hook_url, origem)
                const mapa = Object.entries(i.env_map ?? {})
                return (
                  <tr key={i.id} className={i.is_active ? undefined : 'ng-inativa'}>
                    <td>
                      {i.name}
                      {!i.is_active && <Tag cor="vermelho">{i.revoked_at ? t('devops.revogada') : t('devops.inativa')}</Tag>}
                      <div className="mini">{i.scopes.join(', ')}</div>
                    </td>
                    <td>{t(`devops.fonte.${i.source}` as Chave)}</td>
                    <td className="mono mini">{i.token_prefix}…</td>
                    <td>
                      {i.source !== 'cli' && i.is_active ? (
                        <span className="ng-copiar-valor">
                          <span className="mono mini ng-hook">{hook}</span>
                          <BotaoCopiar texto={hook} oQue={`${t('devops.url_do_hook')} · ${i.name}`} />
                        </span>
                      ) : (
                        <span className="mini">—</span>
                      )}
                    </td>
                    <td className="mini">{mapa.length ? mapa.map(([de, para]) => `${de} → ${para}`).join(', ') : '—'}</td>
                    <td className="mini">
                      {numero(i.events_total)}
                      <div>{i.last_event_at ? t('devops.ultimo_evento', { quando: dataHora(i.last_event_at) }) : t('devops.nenhum_evento')}</div>
                    </td>
                    <td>
                      {i.is_active && (
                        <div className="acoes">
                          <button type="button" className="link" aria-label={t('a11y.acao_de', { acao: t('comum.editar'), nome: i.name })} onClick={() => setEditando(i)}>
                            {t('comum.editar')}
                          </button>
                          <button type="button" className="link" aria-label={t('a11y.acao_de', { acao: t('devops.rotacionar'), nome: i.name })} onClick={() => setRotacionar(i)}>
                            {t('devops.rotacionar')}
                          </button>
                          <button type="button" className="link" aria-label={t('a11y.acao_de', { acao: t('devops.revogar'), nome: i.name })} onClick={() => setRevogar(i)}>
                            {t('devops.revogar')}
                          </button>
                        </div>
                      )}
                    </td>
                  </tr>
                )
              })}
            </tbody>
          </table>
        </div>
      )}
      {editando && (
        <FormIntegracao
          integracao={editando === 'nova' ? null : editando}
          fechar={() => setEditando(null)}
          criada={(criada) => mostrar(t('devops.integracao_criada', { nome: criada.integration.name }), criada)}
        />
      )}
      {rotacionar && (
        <Confirmar
          titulo={t('devops.rotacionar_titulo', { nome: rotacionar.name })}
          texto={t('devops.rotacionar_texto')}
          botao={t('devops.rotacionar')}
          fechar={() => setRotacionar(null)}
          confirmar={() =>
            gravar.mutate(
              { caminho: `/integrations/${rotacionar.id}/rotate`, metodo: 'POST' },
              { onSuccess: (criada) => mostrar(t('devops.integracao_rotacionada', { nome: criada.integration.name }), criada) },
            )
          }
        />
      )}
      {revogar && (
        <Confirmar
          titulo={t('devops.revogar_titulo', { nome: revogar.name })}
          texto={t('devops.revogar_texto')}
          botao={t('devops.revogar')}
          fechar={() => setRevogar(null)}
          confirmar={() => gravar.mutate({ caminho: `/integrations/${revogar.id}`, metodo: 'DELETE' })}
        />
      )}
      {segredos && (
        <SegredosUmaVez
          titulo={segredos.titulo}
          fechar={() => setSegredos(null)}
          valores={[
            { rotulo: t('devops.token'), valor: segredos.criada.token },
            { rotulo: t('devops.segredo'), valor: segredos.criada.secret },
            ...(segredos.criada.integration.source !== 'cli'
              ? [{ rotulo: t('devops.url_do_hook'), valor: urlDoHook(segredos.criada.integration.hook_url, origem) }]
              : []),
          ]}
        />
      )}
    </Secao>
  )
}

function FormIntegracao({ integracao, fechar, criada }: { integracao: Integracao | null; fechar: () => void; criada: (c: IntegracaoComSegredo) => void }) {
  const { t } = useT()
  const gravar = useGravarDevops<IntegracaoComSegredo | Integracao>(chaves.integracoes, integracao ? 'admin.salvo' : null)
  const [nome, setNome] = useState(integracao?.name ?? '')
  const [fonte, setFonte] = useState<FonteIntegracao>(integracao?.source ?? 'github')
  const [escopos, setEscopos] = useState<EscopoIntegracao[]>(integracao?.scopes ?? [...ESCOPOS_INTEGRACAO])
  const [mapa, setMapa] = useState(textoDoMapa(integracao?.env_map))
  const lido = lerMapaDeAmbientes(mapa)
  const valido = nome.trim() !== '' && escopos.length > 0 && lido.erros.length === 0
  const enviar = () => {
    const corpo = { name: nome.trim(), scopes: escopos, env_map: lido.mapa }
    if (integracao) gravar.mutate({ caminho: `/integrations/${integracao.id}`, metodo: 'PATCH', corpo }, { onSuccess: fechar })
    else
      gravar.mutate(
        { caminho: '/integrations', metodo: 'POST', corpo: { ...corpo, source: fonte } },
        {
          onSuccess: (resposta) => {
            fechar()
            criada(resposta as IntegracaoComSegredo)
          },
        },
      )
  }
  return (
    <Janela
      titulo={integracao ? t('devops.editar_integracao', { nome: integracao.name }) : t('devops.nova_integracao')}
      fechar={fechar}
      largura={520}
      rodape={
        <>
          <button className="btn" type="submit" form="form-integracao" disabled={gravar.isPending}>
            {integracao ? t('comum.salvar') : t('devops.criar')}
          </button>
          <button className="btn ghost" type="button" onClick={fechar}>
            {t('comum.cancelar')}
          </button>
        </>
      }
    >
      <form
        id="form-integracao"
        noValidate
        onSubmit={(e) => {
          e.preventDefault()
          if (conferirObrigatorios(e.currentTarget) && valido) enviar()
        }}
      >
        <label className="campo">
          <span>
            {t('devops.nome')}
            <Obrigatorio />
          </span>
          <input value={nome} maxLength={200} autoFocus required placeholder={t('devops.nome_dica')} onChange={(e) => setNome(e.target.value)} />
        </label>
        <label className="campo">
          <span>{t('devops.fonte')}</span>
          <select value={fonte} disabled={Boolean(integracao)} onChange={(e) => setFonte(e.target.value as FonteIntegracao)}>
            {FONTES_INTEGRACAO.map((f) => (
              <option key={f} value={f}>
                {t(`devops.fonte.${f}` as Chave)}
              </option>
            ))}
          </select>
          <small className="mini">{t(`devops.fonte.${fonte}.dica` as Chave)}</small>
        </label>
        <fieldset className="campo">
          <legend>{t('devops.escopos')}</legend>
          {ESCOPOS_INTEGRACAO.map((e) => (
            <label key={e} className="ng-alternar">
              <input
                type="checkbox"
                checked={escopos.includes(e)}
                onChange={(ev) => setEscopos(ev.target.checked ? [...escopos, e] : escopos.filter((x) => x !== e))}
              />
              <span>
                <span className="mono">{e}</span> <span className="mini">{t(`devops.escopo.${e}` as Chave)}</span>
              </span>
            </label>
          ))}
          {escopos.length === 0 && <small className="erro-campo" role="alert">{t('devops.escopo_obrigatorio')}</small>}
        </fieldset>
        <label className="campo">
          <span>{t('devops.mapa')}</span>
          <textarea
            className="mono"
            rows={3}
            value={mapa}
            aria-invalid={lido.erros.length > 0 || undefined}
            placeholder={'homologacao = hml\nproduction = prod'}
            onChange={(e) => setMapa(e.target.value)}
          />
          <small className="mini">{t('devops.mapa_dica')}</small>
          {lido.erros.length > 0 && <small className="erro-campo" role="alert">{t('devops.mapa_erro', { linhas: lido.erros.join(', ') })}</small>}
        </label>
      </form>
    </Janela>
  )
}

// ----------------------------------------------------------------- ambientes

function Ambientes() {
  const { t } = useT()
  const ambientes = useAmbientes()
  const gravar = useGravarDevops<Ambiente>(chaves.ambientes, null)
  const [editando, setEditando] = useState<Ambiente | 'novo' | null>(null)
  const [apagar, setApagar] = useState<Ambiente | null>(null)
  const lista = [...(ambientes.data ?? [])].sort((a, b) => a.position - b.position)
  const mover = async (id: string, passo: -1 | 1) => {
    try {
      for (const p of trocarPosicao(lista, id, passo)) await gravar.mutateAsync({ caminho: `/environments/${p.id}`, metodo: 'PATCH', corpo: { position: p.position } })
    } catch {
      /* o aviso do erro ja saiu; a lista e refeita */
    }
  }
  return (
    <Secao
      titulo={t('devops.ambientes')}
      dica={t('devops.ambientes_dica')}
      acoes={
        <button type="button" className="btn sm" onClick={() => setEditando('novo')}>
          {t('devops.novo_ambiente')}
        </button>
      }
    >
      {ambientes.isPending ? (
        <Carregando texto={t('comum.carregando')} />
      ) : ambientes.isError ? (
        <ErroDeApi erro={ambientes.error} />
      ) : lista.length === 0 ? (
        <Vazio titulo={t('devops.sem_ambientes')} />
      ) : (
        <div className="tabela-rolagem">
          <table className="ng-tabela">
            <thead>
              <tr>
                <th>{t('devops.ordem')}</th>
                <th>{t('devops.chave')}</th>
                <th>{t('devops.nome')}</th>
                <th>{t('devops.producao')}</th>
                <th>{t('devops.url')}</th>
                <th aria-label={t('estrutura.acoes')} />
              </tr>
            </thead>
            <tbody>
              {lista.map((a, i) => (
                <tr key={a.id}>
                  <td className="ng-ordem">
                    <button type="button" className="link" disabled={i === 0 || gravar.isPending} aria-label={t('devops.subir', { nome: a.name })} onClick={() => void mover(a.id, -1)}>
                      ↑
                    </button>
                    <button
                      type="button"
                      className="link"
                      disabled={i === lista.length - 1 || gravar.isPending}
                      aria-label={t('devops.descer', { nome: a.name })}
                      onClick={() => void mover(a.id, 1)}
                    >
                      ↓
                    </button>
                  </td>
                  <td className="mono">{a.key}</td>
                  <td>{a.name}</td>
                  <td>{a.is_production ? <Tag cor="ouro">{t('devops.producao')}</Tag> : '—'}</td>
                  <td className="mini">
                    {a.url ? (
                      <a href={a.url} target="_blank" rel="noreferrer">
                        {a.url}
                      </a>
                    ) : (
                      '—'
                    )}
                  </td>
                  <td>
                    <div className="acoes">
                      <button type="button" className="link" aria-label={t('a11y.acao_de', { acao: t('comum.editar'), nome: a.name })} onClick={() => setEditando(a)}>
                        {t('comum.editar')}
                      </button>
                      <button type="button" className="link" aria-label={t('a11y.acao_de', { acao: t('devops.apagar'), nome: a.name })} onClick={() => setApagar(a)}>
                        {t('devops.apagar')}
                      </button>
                    </div>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
      {editando && <FormAmbiente ambiente={editando === 'novo' ? null : editando} proxima={lista.length} fechar={() => setEditando(null)} />}
      {apagar && (
        <Confirmar
          titulo={t('devops.apagar_ambiente_titulo', { nome: apagar.name })}
          texto={t('devops.apagar_ambiente_texto')}
          botao={t('devops.apagar')}
          fechar={() => setApagar(null)}
          confirmar={() => gravar.mutate({ caminho: `/environments/${apagar.id}`, metodo: 'DELETE' })}
        />
      )}
    </Secao>
  )
}

function FormAmbiente({ ambiente, proxima, fechar }: { ambiente: Ambiente | null; proxima: number; fechar: () => void }) {
  const { t } = useT()
  const gravar = useGravarDevops<Ambiente>(chaves.ambientes)
  const [chave, setChave] = useState(ambiente?.key ?? '')
  const [nome, setNome] = useState(ambiente?.name ?? '')
  const [producao, setProducao] = useState(ambiente?.is_production ?? false)
  const [url, setUrl] = useState(ambiente?.url ?? '')
  const valido = chave.trim() !== '' && nome.trim() !== '' && (!url.trim() || /^https?:\/\/\S+$/.test(url.trim()))
  const enviar = () => {
    const corpo = { key: chave.trim(), name: nome.trim(), is_production: producao, url: url.trim() || null }
    if (ambiente) gravar.mutate({ caminho: `/environments/${ambiente.id}`, metodo: 'PATCH', corpo }, { onSuccess: fechar })
    else gravar.mutate({ caminho: '/environments', metodo: 'POST', corpo: { ...corpo, position: proxima } }, { onSuccess: fechar })
  }
  return (
    <Janela
      titulo={ambiente ? t('devops.editar_ambiente', { nome: ambiente.name }) : t('devops.novo_ambiente')}
      fechar={fechar}
      largura={480}
      rodape={
        <>
          <button className="btn" type="submit" form="form-ambiente" disabled={gravar.isPending}>
            {t('comum.salvar')}
          </button>
          <button className="btn ghost" type="button" onClick={fechar}>
            {t('comum.cancelar')}
          </button>
        </>
      }
    >
      <form
        id="form-ambiente"
        noValidate
        onSubmit={(e) => {
          e.preventDefault()
          if (conferirObrigatorios(e.currentTarget) && valido) enviar()
        }}
      >
        <div className="ng-linha-campos">
          <label className="campo">
            <span>
              {t('devops.chave')}
              <Obrigatorio />
            </span>
            <input
              className="mono"
              value={chave}
              maxLength={40}
              autoFocus
              required
              placeholder="hml"
              aria-describedby="ng-dica-chave-ambiente"
              onChange={(e) => setChave(e.target.value)}
            />
          </label>
          <label className="campo">
            <span>
              {t('devops.nome')}
              <Obrigatorio />
            </span>
            <input value={nome} maxLength={120} required placeholder={t('devops.ambiente_nome_dica')} onChange={(e) => setNome(e.target.value)} />
          </label>
        </div>
        <small className="mini" id="ng-dica-chave-ambiente">
          {t('devops.chave_dica')}
        </small>
        <label className="ng-alternar">
          <input type="checkbox" checked={producao} onChange={(e) => setProducao(e.target.checked)} />
          <span>
            {t('devops.producao')}
            <div className="mini">{t('devops.producao_dica')}</div>
          </span>
        </label>
        <label className="campo">
          <span>{t('devops.url')}</span>
          <input type="url" value={url} placeholder="https://" onChange={(e) => setUrl(e.target.value)} />
          <small className="mini">{t('devops.url_dica')}</small>
        </label>
      </form>
    </Janela>
  )
}

// ----------------------------------------------------------------- regras do quadro

/** O deploy ou a esteira que falhou so propoe (a devolucao nunca e automatica, §4.5, DV3/DV6). */
function soPropoe(gatilho: GatilhoDeRegra): boolean {
  return gatilho === 'deployment_failed' || gatilho === 'pipeline_failed'
}

function RegrasDoQuadro() {
  const { t } = useT()
  const quadros = useQuadros()
  const [escolhido, setEscolhido] = useState('')
  const quadroId = escolhido || quadros.data?.items.find((q) => !q.archived)?.id || ''
  const quadro = useQuadro(quadroId)
  const regras = useRegrasDeEvento(quadroId)
  const ambientes = useAmbientes()
  const refazer = (produto: string) => chaves.regrasDeEvento(produto, quadroId)
  const gravar = useGravarDevops<RegraDeEvento | RegraDeEvento[]>(refazer)
  const [editando, setEditando] = useState<RegraDeEvento | 'nova' | null>(null)
  const [apagar, setApagar] = useState<RegraDeEvento | null>(null)
  const [sugeridas, setSugeridas] = useState(false)
  const colunas = ordenarColunas(quadro.data?.columns ?? [])
  const lista = [...(regras.data ?? [])].sort((a, b) => a.position - b.position)
  const usarSugeridas = () => gravar.mutate({ caminho: `/boards/${encodeURIComponent(quadroId)}/event-rules/suggested`, metodo: 'POST' })
  const leitura = Boolean(quadro.data?.read_only)
  return (
    <Secao
      titulo={t('devops.regras')}
      dica={t('devops.regras_dica')}
      acoes={
        <>
          <select aria-label={t('devops.quadro')} value={quadroId} onChange={(e) => setEscolhido(e.target.value)}>
            {(quadros.data?.items ?? [])
              .filter((q) => !q.archived)
              .map((q) => (
                <option key={q.id} value={q.id}>
                  {q.name}
                </option>
              ))}
          </select>
          <button
            type="button"
            className="btn sm sec"
            disabled={!quadroId || leitura || gravar.isPending}
            title={t('devops.usar_sugeridas_dica')}
            onClick={() => (lista.length > 0 ? setSugeridas(true) : usarSugeridas())}
          >
            {t('devops.usar_sugeridas')}
          </button>
          <button type="button" className="btn sm" disabled={!quadroId || leitura || colunas.length === 0} onClick={() => setEditando('nova')}>
            {t('devops.nova_regra')}
          </button>
        </>
      }
    >
      {leitura && <Aviso tipo="info">{t('quadro.aviso_so_leitura')}</Aviso>}
      {quadros.isPending || (quadroId && regras.isPending) ? (
        <Carregando texto={t('comum.carregando')} />
      ) : regras.isError ? (
        <ErroDeApi erro={regras.error} />
      ) : !quadroId ? (
        <Vazio titulo={t('devops.sem_quadro')} />
      ) : lista.length === 0 ? (
        <Vazio titulo={t('devops.sem_regras')}>{t('devops.sem_regras_dica')}</Vazio>
      ) : (
        <div className="tabela-rolagem">
          <table className="ng-tabela">
            <thead>
              <tr>
                <th>{t('devops.quando')}</th>
                <th>{t('devops.filtro')}</th>
                <th>{t('devops.coluna')}</th>
                <th>{t('devops.modo')}</th>
                <th>{t('devops.ativa')}</th>
                <th aria-label={t('estrutura.acoes')} />
              </tr>
            </thead>
            <tbody>
              {lista.map((r) => {
                const nomeDaRegra = `${t(`devops.gatilho.${r.trigger}` as Chave)} → ${r.column_name}`
                return (
                <tr key={r.id} className={r.is_active ? undefined : 'ng-inativa'}>
                  <td>{t(`devops.gatilho.${r.trigger}` as Chave)}</td>
                  <td className="mini">
                    {[r.environment_key && t('devops.filtro_ambiente', { ambiente: r.environment_key }), r.branch && t('devops.filtro_branch', { branch: r.branch })]
                      .filter(Boolean)
                      .join(' · ') || '—'}
                  </td>
                  <td>{r.column_name}</td>
                  <td>
                    <Tag cor={r.mode === 'auto' ? 'azul' : 'cinza'}>{t(`devops.modo.${r.mode}`)}</Tag>
                  </td>
                  <td>
                    <label className="ng-alternar">
                      <input
                        type="checkbox"
                        checked={r.is_active}
                        disabled={leitura || gravar.isPending}
                        aria-label={t('devops.ativa_de', { regra: nomeDaRegra })}
                        onChange={(e) => gravar.mutate({ caminho: `/event-rules/${r.id}`, metodo: 'PATCH', corpo: { is_active: e.target.checked } })}
                      />
                    </label>
                  </td>
                  <td>
                    {!leitura && (
                      <div className="acoes">
                        <button type="button" className="link" aria-label={t('a11y.acao_de', { acao: t('comum.editar'), nome: nomeDaRegra })} onClick={() => setEditando(r)}>
                          {t('comum.editar')}
                        </button>
                        <button type="button" className="link" aria-label={t('a11y.acao_de', { acao: t('devops.apagar'), nome: nomeDaRegra })} onClick={() => setApagar(r)}>
                          {t('devops.apagar')}
                        </button>
                      </div>
                    )}
                  </td>
                </tr>
                )
              })}
            </tbody>
          </table>
        </div>
      )}
      {editando && (
        <FormRegra
          quadroId={quadroId}
          regra={editando === 'nova' ? null : editando}
          colunas={colunas}
          ambientes={[...(ambientes.data ?? [])].sort((a, b) => a.position - b.position)}
          fechar={() => setEditando(null)}
        />
      )}
      {apagar && (
        <Confirmar
          titulo={t('devops.apagar_regra_titulo')}
          texto={t('devops.apagar_regra_texto', { regra: t(`devops.gatilho.${apagar.trigger}` as Chave), coluna: apagar.column_name })}
          botao={t('devops.apagar')}
          fechar={() => setApagar(null)}
          confirmar={() => gravar.mutate({ caminho: `/event-rules/${apagar.id}`, metodo: 'DELETE' })}
        />
      )}
      {sugeridas && (
        <Confirmar
          titulo={t('devops.usar_sugeridas')}
          texto={t('devops.usar_sugeridas_texto', { n: lista.length })}
          botao={t('devops.usar_sugeridas')}
          fechar={() => setSugeridas(false)}
          confirmar={usarSugeridas}
        />
      )}
    </Secao>
  )
}

function FormRegra({
  quadroId,
  regra,
  colunas,
  ambientes,
  fechar,
}: {
  quadroId: string
  regra: RegraDeEvento | null
  colunas: { id: string; name: string }[]
  ambientes: Ambiente[]
  fechar: () => void
}) {
  const { t } = useT()
  const gravar = useGravarDevops<RegraDeEvento>((produto) => chaves.regrasDeEvento(produto, quadroId))
  const [gatilho, setGatilho] = useState<GatilhoDeRegra>(regra?.trigger ?? 'change_merged')
  const [coluna, setColuna] = useState(regra?.column_id ?? '')
  const [modo, setModo] = useState<ModoDaRegra>(regra?.mode ?? 'propose')
  const [ambiente, setAmbiente] = useState(regra?.environment_key ?? '')
  const [branch, setBranch] = useState(regra?.branch ?? '')
  const campos = camposDoGatilho(gatilho)
  const modoFinal: ModoDaRegra = soPropoe(gatilho) ? 'propose' : modo
  const valido = coluna !== ''
  const enviar = () => {
    const corpo = {
      trigger: gatilho,
      column_id: coluna,
      mode: modoFinal,
      environment_key: campos.ambiente && ambiente ? ambiente : null,
      branch: campos.branch && branch.trim() ? branch.trim() : null,
    }
    if (regra) gravar.mutate({ caminho: `/event-rules/${regra.id}`, metodo: 'PATCH', corpo }, { onSuccess: fechar })
    else gravar.mutate({ caminho: `/boards/${encodeURIComponent(quadroId)}/event-rules`, metodo: 'POST', corpo }, { onSuccess: fechar })
  }
  return (
    <Janela
      titulo={regra ? t('devops.editar_regra') : t('devops.nova_regra')}
      fechar={fechar}
      largura={480}
      rodape={
        <>
          <button className="btn" type="submit" form="form-regra" disabled={gravar.isPending}>
            {t('comum.salvar')}
          </button>
          <button className="btn ghost" type="button" onClick={fechar}>
            {t('comum.cancelar')}
          </button>
        </>
      }
    >
      <form
        id="form-regra"
        noValidate
        onSubmit={(e) => {
          e.preventDefault()
          if (conferirObrigatorios(e.currentTarget) && valido) enviar()
        }}
      >
        <label className="campo">
          <span>{t('devops.quando')}</span>
          <select value={gatilho} autoFocus onChange={(e) => setGatilho(e.target.value as GatilhoDeRegra)}>
            {GATILHOS_DE_REGRA.map((g) => (
              <option key={g} value={g}>
                {t(`devops.gatilho.${g}` as Chave)}
              </option>
            ))}
          </select>
        </label>
        {campos.ambiente && (
          <label className="campo">
            <span>{t('devops.no_ambiente')}</span>
            <select value={ambiente} onChange={(e) => setAmbiente(e.target.value)}>
              <option value="">{t('devops.qualquer_ambiente')}</option>
              {ambientes.map((a) => (
                <option key={a.id} value={a.key}>
                  {a.name} ({a.key})
                </option>
              ))}
            </select>
          </label>
        )}
        {campos.branch && (
          <label className="campo">
            <span>{t('devops.na_branch')}</span>
            <input className="mono" value={branch} maxLength={200} placeholder={t('devops.qualquer_branch')} onChange={(e) => setBranch(e.target.value)} />
          </label>
        )}
        <label className="campo">
          <span>
            {t('devops.coluna')}
            <Obrigatorio />
          </span>
          <select value={coluna} required onChange={(e) => setColuna(e.target.value)}>
            <option value="">—</option>
            {colunas.map((c) => (
              <option key={c.id} value={c.id}>
                {c.name}
              </option>
            ))}
          </select>
        </label>
        <fieldset className="campo">
          <legend>{t('devops.modo')}</legend>
          {(['propose', 'auto'] as const).map((m) => (
            <label key={m} className="ng-alternar">
              <input type="radio" name="modo" value={m} checked={modoFinal === m} disabled={m === 'auto' && soPropoe(gatilho)} onChange={() => setModo(m)} />
              <span>
                {t(`devops.modo.${m}`)}
                <div className="mini">{t(`devops.modo.${m}.dica`)}</div>
              </span>
            </label>
          ))}
          {soPropoe(gatilho) && <small className="mini">{t('devops.so_propoe')}</small>}
        </fieldset>
      </form>
    </Janela>
  )
}

// ----------------------------------------------------------------- limites de espera (F2, NGK-134)

/** Quantas horas cada espera dura antes de virar bloqueio, por quadro (DVO-06). */
function LimitesDoQuadro() {
  const { t } = useT()
  const quadros = useQuadros()
  const [escolhido, setEscolhido] = useState('')
  const quadroId = escolhido || quadros.data?.items.find((q) => !q.archived)?.id || ''
  const quadro = useQuadro(quadroId)
  const limites = useLimitesDeEspera(quadroId)
  return (
    <Secao
      titulo={t('limites.titulo')}
      dica={t('limites.dica')}
      acoes={
        <select aria-label={t('devops.quadro')} value={quadroId} onChange={(e) => setEscolhido(e.target.value)}>
          {(quadros.data?.items ?? [])
            .filter((q) => !q.archived)
            .map((q) => (
              <option key={q.id} value={q.id}>
                {q.name}
              </option>
            ))}
        </select>
      }
    >
      {quadros.isPending || (quadroId && limites.isPending) ? (
        <Carregando texto={t('comum.carregando')} />
      ) : limites.isError ? (
        <ErroDeApi erro={limites.error} />
      ) : !quadroId || !limites.data ? (
        <Vazio titulo={t('devops.sem_quadro')} />
      ) : (
        <FormLimites key={`${quadroId}-${JSON.stringify(limites.data)}`} limites={limites.data} leitura={Boolean(quadro.data?.read_only)} />
      )}
    </Secao>
  )
}

function FormLimites({ limites, leitura }: { limites: LimitesDeEspera; leitura: boolean }) {
  const { t } = useT()
  const gravar = useGravarDevops<LimitesDeEspera>((produto) => chaves.limitesDeEspera(produto, limites.board_id))
  const [campos, setCampos] = useState(() => camposDosLimites(limites))
  const lido = corpoDosLimites(campos)
  const mudar = (tipo: TipoDeLimite, campo: Partial<CampoDeLimite>) => setCampos((atual) => ({ ...atual, [tipo]: { ...atual[tipo], ...campo } }))
  return (
    <form
      id="form-limites"
      noValidate
      onSubmit={(e) => {
        e.preventDefault()
        if (lido.corpo) gravar.mutate({ caminho: `/boards/${encodeURIComponent(limites.board_id)}/wait-limits`, metodo: 'PUT', corpo: lido.corpo })
      }}
    >
      {leitura && <Aviso tipo="info">{t('quadro.aviso_so_leitura')}</Aviso>}
      <div className="ng-limites-espera">
        {TIPOS_DE_LIMITE.map((tipo) => {
          const campo = campos[tipo]
          const invalido = Boolean(lido.erros?.includes(tipo))
          return (
            <fieldset key={tipo} className="campo">
              <legend>{t(`limites.${tipo}` as Chave)}</legend>
              <span className="ng-limite-linha">
                <input
                  type="number"
                  min={1}
                  max={720}
                  step={1}
                  inputMode="numeric"
                  aria-label={`${t(`limites.${tipo}` as Chave)} — ${t('limites.horas')}`}
                  aria-invalid={invalido || undefined}
                  aria-describedby={invalido ? `ng-erro-limite-${tipo}` : undefined}
                  value={campo.horas}
                  disabled={campo.desligado || leitura}
                  onChange={(e) => mudar(tipo, { horas: e.target.value })}
                />
                <span className="mini">h</span>
                <label className="ng-alternar">
                  <input type="checkbox" checked={campo.desligado} disabled={leitura} onChange={(e) => mudar(tipo, { desligado: e.target.checked })} />
                  {t('limites.desligado')}
                </label>
              </span>
              <small className="mini">{t('limites.padrao', { n: limites.defaults[`${tipo}_hours`] })}</small>
              {invalido && (
                <small id={`ng-erro-limite-${tipo}`} className="erro-campo" role="alert">
                  {t('limites.invalido')}
                </small>
              )}
            </fieldset>
          )
        })}
      </div>
      {!leitura && (
        <div className="acoes">
          <button className="btn sm" type="submit" disabled={!lido.corpo || gravar.isPending}>
            {t('comum.salvar')}
          </button>
        </div>
      )}
    </form>
  )
}

// ----------------------------------------------------------------- agentes de IA (F5, DVO-17)

const LISTAS_DE_PADROES: { campo: keyof PadroesDeAgente; rotulo: Chave; dica: Chave }[] = [
  { campo: 'coauthors', rotulo: 'f5.adm.coautores', dica: 'f5.adm.coautores.dica' },
  { campo: 'agent_logins', rotulo: 'f5.adm.agent_logins', dica: 'f5.adm.agent_logins.dica' },
  { campo: 'bot_logins', rotulo: 'f5.adm.bot_logins', dica: 'f5.adm.bot_logins.dica' },
]

function AgentesDeIa() {
  const { t, eu } = useT()
  const padroes = usePadroesDeAgente()
  return (
    <Secao titulo={t('f5.adm.titulo')} dica={t('f5.adm.dica')}>
      {padroes.isPending ? (
        <Carregando texto={t('comum.carregando')} />
      ) : padroes.isError ? (
        <ErroDeApi erro={padroes.error} />
      ) : (
        <FormPadroes key={JSON.stringify(padroes.data)} padroes={padroes.data} leitura={!eu?.capabilities.manage_boards} />
      )}
    </Secao>
  )
}

function FormPadroes({ padroes, leitura }: { padroes: PadroesSalvos; leitura: boolean }) {
  const { t } = useT()
  const produto = useNagare().produto
  const queryClient = useQueryClient()
  const gravar = useGravarDevops<PadroesSalvos>(chaves.padroesDeAgente)
  const [textos, setTextos] = useState<Record<keyof PadroesDeAgente, string>>(() => ({
    coauthors: padroes.coauthors.join('\n'),
    agent_logins: padroes.agent_logins.join('\n'),
    bot_logins: padroes.bot_logins.join('\n'),
  }))
  const [voltar, setVoltar] = useState(false)
  const listas: PadroesDeAgente = {
    coauthors: lerListaDePadroes(textos.coauthors),
    agent_logins: lerListaDePadroes(textos.agent_logins),
    bot_logins: lerListaDePadroes(textos.bot_logins),
  }
  const demais = LISTAS_DE_PADROES.filter((l) => listas[l.campo].length > MAXIMO_DE_PADROES).map((l) => l.campo)
  // mudar um padrao reclassifica o historico: o painel das metricas e refeito
  const refazerMetricas = () => void queryClient.invalidateQueries({ queryKey: ['nagare', produto, 'metricas'] })
  return (
    <form
      noValidate
      onSubmit={(e) => {
        e.preventDefault()
        if (!leitura && demais.length === 0) gravar.mutate({ caminho: '/devops/agent-patterns', metodo: 'PUT', corpo: listas }, { onSuccess: refazerMetricas })
      }}
    >
      {leitura && <Aviso tipo="info">{t('quadro.aviso_so_leitura')}</Aviso>}
      <p className="mini">
        {t('f5.adm.ordem')} <Tag cor={padroes.is_default ? 'cinza' : 'azul'}>{t(padroes.is_default ? 'f5.adm.e_padrao' : 'f5.adm.personalizado')}</Tag>
      </p>
      <div className="ng-f5-padroes">
        {LISTAS_DE_PADROES.map((l) => (
          <label key={l.campo} className="campo">
            <span>{t(l.rotulo)}</span>
            <textarea
              className="mono"
              rows={7}
              value={textos[l.campo]}
              disabled={leitura}
              aria-invalid={demais.includes(l.campo) || undefined}
              placeholder={padroes.defaults[l.campo].join('\n')}
              onChange={(e) => setTextos((atual) => ({ ...atual, [l.campo]: e.target.value }))}
            />
            <small className="mini">{t(l.dica)}</small>
            <small className="mini">{t('f5.adm.um_por_linha', { n: MAXIMO_DE_PADROES })}</small>
            {demais.includes(l.campo) && <small className="erro-campo" role="alert">{t('f5.adm.demais', { n: MAXIMO_DE_PADROES })}</small>}
          </label>
        ))}
      </div>
      {!leitura && (
        <div className="acoes">
          <button className="btn sm" type="submit" disabled={demais.length > 0 || gravar.isPending}>
            {t('comum.salvar')}
          </button>
          <button className="btn sm sec" type="button" disabled={padroes.is_default || gravar.isPending} onClick={() => setVoltar(true)}>
            {t('f5.adm.voltar_padrao')}
          </button>
        </div>
      )}
      {voltar && (
        <Confirmar
          titulo={t('f5.adm.voltar_padrao_titulo')}
          texto={t('f5.adm.voltar_padrao_texto')}
          botao={t('f5.adm.voltar_padrao')}
          fechar={() => setVoltar(false)}
          confirmar={() => gravar.mutate({ caminho: '/devops/agent-patterns', metodo: 'DELETE' }, { onSuccess: refazerMetricas })}
        />
      )}
    </form>
  )
}

// ----------------------------------------------------------------- assinaturas de saida

function Assinaturas() {
  const { t, dataHora } = useT()
  const avisar = useAvisos()
  const assinaturas = useAssinaturas()
  const gravar = useGravarDevops<Assinatura>(chaves.assinaturas, null)
  const testar = useGravarDevops<TesteDaAssinatura>(chaves.assinaturas, null)
  const [editando, setEditando] = useState<Assinatura | 'nova' | null>(null)
  const [apagar, setApagar] = useState<Assinatura | null>(null)
  const [segredo, setSegredo] = useState<AssinaturaComSegredo | null>(null)
  return (
    <Secao
      titulo={t('devops.assinaturas')}
      dica={t('devops.assinaturas_dica')}
      acoes={
        <button type="button" className="btn sm" onClick={() => setEditando('nova')}>
          {t('devops.nova_assinatura')}
        </button>
      }
    >
      {assinaturas.isPending ? (
        <Carregando texto={t('comum.carregando')} />
      ) : assinaturas.isError ? (
        <ErroDeApi erro={assinaturas.error} />
      ) : assinaturas.data.length === 0 ? (
        <Vazio titulo={t('devops.sem_assinaturas')} />
      ) : (
        <div className="tabela-rolagem">
          <table className="ng-tabela">
            <thead>
              <tr>
                <th>{t('devops.nome')}</th>
                <th>{t('devops.formato')}</th>
                <th>{t('devops.tipos')}</th>
                <th>{t('devops.entregas')}</th>
                <th>{t('devops.ativa')}</th>
                <th aria-label={t('estrutura.acoes')} />
              </tr>
            </thead>
            <tbody>
              {assinaturas.data.map((a) => (
                <tr key={a.id} className={a.is_active ? undefined : 'ng-inativa'}>
                  <td>
                    {a.name}
                    {a.system && (
                      <Tag cor="ouro" titulo={t('devops.sistema_dica')}>
                        {t('devops.sistema')}
                      </Tag>
                    )}
                    <div className="mono mini ng-hook">{a.url}</div>
                  </td>
                  <td>{t(`devops.formato.${a.format}` as Chave)}</td>
                  <td className="mini">{TIPOS_DE_FABRICA.every((x) => a.event_types.includes(x)) ? t('devops.todos_os_tipos') : a.event_types.map((x) => x.replace('dev.nagare.', '')).join(', ')}</td>
                  <td className="mini">
                    {a.last_delivery_at ? t('devops.ultima_entrega', { quando: dataHora(a.last_delivery_at) }) : t('devops.nenhuma_entrega')}
                    {a.pending > 0 && <div>{t('devops.pendentes', { n: a.pending })}</div>}
                    {a.last_error && <div className="erro-campo">{a.last_error}</div>}
                  </td>
                  <td>
                    <label className="ng-alternar">
                      <input
                        type="checkbox"
                        checked={a.is_active}
                        disabled={a.system || gravar.isPending}
                        aria-label={t('devops.ativa_de', { regra: a.name })}
                        onChange={(e) => gravar.mutate({ caminho: `/subscriptions/${a.id}`, metodo: 'PATCH', corpo: { is_active: e.target.checked } })}
                      />
                    </label>
                  </td>
                  <td>
                    {a.system ? (
                      <span className="mini">{t('devops.so_leitura')}</span>
                    ) : (
                      <div className="acoes">
                        <button
                          type="button"
                          className="link"
                          disabled={testar.isPending}
                          aria-label={t('a11y.acao_de', { acao: t('devops.testar'), nome: a.name })}
                          onClick={() =>
                            testar.mutate(
                              { caminho: `/subscriptions/${a.id}/test`, metodo: 'POST' },
                              {
                                onSuccess: (r) =>
                                  avisar(
                                    r.ok ? t('devops.teste_ok', { status: r.status ?? '' }) : t('devops.teste_falhou', { erro: r.error ?? String(r.status ?? '') }),
                                    r.ok ? 'ok' : 'erro',
                                  ),
                              },
                            )
                          }
                        >
                          {t('devops.testar')}
                        </button>
                        <button type="button" className="link" aria-label={t('a11y.acao_de', { acao: t('comum.editar'), nome: a.name })} onClick={() => setEditando(a)}>
                          {t('comum.editar')}
                        </button>
                        <button type="button" className="link" aria-label={t('a11y.acao_de', { acao: t('devops.apagar'), nome: a.name })} onClick={() => setApagar(a)}>
                          {t('devops.apagar')}
                        </button>
                      </div>
                    )}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
      {editando && <FormAssinatura assinatura={editando === 'nova' ? null : editando} fechar={() => setEditando(null)} criada={setSegredo} />}
      {apagar && (
        <Confirmar
          titulo={t('devops.apagar_assinatura_titulo', { nome: apagar.name })}
          texto={t('devops.apagar_assinatura_texto')}
          botao={t('devops.apagar')}
          fechar={() => setApagar(null)}
          confirmar={() => gravar.mutate({ caminho: `/subscriptions/${apagar.id}`, metodo: 'DELETE' })}
        />
      )}
      {segredo && (
        <SegredosUmaVez
          titulo={t('devops.assinatura_criada', { nome: segredo.subscription.name })}
          fechar={() => setSegredo(null)}
          valores={[{ rotulo: t('devops.segredo'), valor: segredo.secret }]}
        />
      )}
    </Secao>
  )
}

function FormAssinatura({ assinatura, fechar, criada }: { assinatura: Assinatura | null; fechar: () => void; criada: (c: AssinaturaComSegredo) => void }) {
  const { t } = useT()
  const quadros = useQuadros()
  const projetos = useProjetos()
  const gravar = useGravarDevops<Assinatura | AssinaturaComSegredo>(chaves.assinaturas, assinatura ? 'admin.salvo' : null)
  const [nome, setNome] = useState(assinatura?.name ?? '')
  const [url, setUrl] = useState(assinatura?.url ?? '')
  const [formato, setFormato] = useState<FormatoAssinatura>(assinatura?.format ?? 'cloudevents')
  const [tipos, setTipos] = useState<string[]>(assinatura?.event_types ?? [...TIPOS_DE_FABRICA])
  const [quadro, setQuadro] = useState(assinatura?.filters.board_id ?? '')
  const [projeto, setProjeto] = useState(assinatura?.filters.project_id ?? '')
  const [classe, setClasse] = useState<ClasseServico | ''>(assinatura?.filters.service_class ?? '')
  const valido = nome.trim() !== '' && /^https?:\/\/\S+$/.test(url.trim()) && tipos.length > 0
  const enviar = () => {
    const corpo = {
      name: nome.trim(),
      url: url.trim(),
      event_types: tipos,
      filters: { board_id: quadro || null, project_id: projeto || null, service_class: classe || null },
    }
    if (assinatura) gravar.mutate({ caminho: `/subscriptions/${assinatura.id}`, metodo: 'PATCH', corpo }, { onSuccess: fechar })
    else
      gravar.mutate(
        { caminho: '/subscriptions', metodo: 'POST', corpo: { ...corpo, format: formato } },
        {
          onSuccess: (resposta) => {
            fechar()
            criada(resposta as AssinaturaComSegredo)
          },
        },
      )
  }
  return (
    <Janela
      titulo={assinatura ? t('devops.editar_assinatura', { nome: assinatura.name }) : t('devops.nova_assinatura')}
      fechar={fechar}
      largura={560}
      rodape={
        <>
          <button className="btn" type="submit" form="form-assinatura" disabled={gravar.isPending}>
            {assinatura ? t('comum.salvar') : t('devops.criar')}
          </button>
          <button className="btn ghost" type="button" onClick={fechar}>
            {t('comum.cancelar')}
          </button>
        </>
      }
    >
      <form
        id="form-assinatura"
        noValidate
        onSubmit={(e) => {
          e.preventDefault()
          if (conferirObrigatorios(e.currentTarget) && valido) enviar()
        }}
      >
        <label className="campo">
          <span>
            {t('devops.nome')}
            <Obrigatorio />
          </span>
          <input value={nome} maxLength={200} autoFocus required onChange={(e) => setNome(e.target.value)} />
        </label>
        <label className="campo">
          <span>{t('devops.formato')}</span>
          <select value={formato} disabled={Boolean(assinatura)} onChange={(e) => setFormato(e.target.value as FormatoAssinatura)}>
            {FORMATOS_ASSINATURA.map((f) => (
              <option key={f} value={f}>
                {t(`devops.formato.${f}` as Chave)}
              </option>
            ))}
          </select>
          <small className="mini">{t(`devops.formato.${formato}.dica` as Chave)}</small>
        </label>
        <label className="campo">
          <span>
            {t('devops.url')}
            <Obrigatorio />
          </span>
          <input type="url" value={url} required placeholder="https://" onChange={(e) => setUrl(e.target.value)} />
        </label>
        <fieldset className="campo">
          <legend>{t('devops.tipos')}</legend>
          <ul className="ng-flags-escolha">
            {TIPOS_PUBLICADOS.map((tipo) => (
              <li key={tipo}>
                <label className="ng-alternar">
                  <input type="checkbox" checked={tipos.includes(tipo)} onChange={(e) => setTipos(e.target.checked ? [...tipos, tipo] : tipos.filter((x) => x !== tipo))} />
                  <span className="mono mini">{tipo}</span>
                </label>
              </li>
            ))}
          </ul>
          {tipos.length === 0 && <small className="erro-campo" role="alert">{t('devops.tipo_obrigatorio')}</small>}
        </fieldset>
        <div className="ng-linha-campos">
          <label className="campo">
            <span>{t('devops.quadro')}</span>
            <select value={quadro} onChange={(e) => setQuadro(e.target.value)}>
              <option value="">{t('devops.todos')}</option>
              {(quadros.data?.items ?? []).map((q) => (
                <option key={q.id} value={q.id}>
                  {q.name}
                </option>
              ))}
            </select>
          </label>
          <label className="campo">
            <span>{t('devops.projeto')}</span>
            <select value={projeto} onChange={(e) => setProjeto(e.target.value)}>
              <option value="">{t('devops.todos')}</option>
              {(projetos.data?.items ?? []).map((p) => (
                <option key={p.id} value={p.id}>
                  {p.key} · {p.name}
                </option>
              ))}
            </select>
          </label>
          <label className="campo">
            <span>{t('devops.classe')}</span>
            <select value={classe} onChange={(e) => setClasse(e.target.value as ClasseServico | '')}>
              <option value="">{t('devops.todas')}</option>
              {CLASSES.map((c) => (
                <option key={c} value={c}>
                  {t(`classe.${c}`)}
                </option>
              ))}
            </select>
          </label>
        </div>
      </form>
    </Janela>
  )
}

// ----------------------------------------------------------------- F4 (NGK-136): falha e seguranca por projeto

function ProjetosDevops({ falha, seguranca }: { falha: boolean; seguranca: boolean }) {
  const { t } = useT()
  const ajustes = useAjustesDevopsProjetos()
  const [escolhido, setEscolhido] = useState('')
  const itens = ajustes.data?.items ?? []
  const atual = itens.find((i) => i.project_id === escolhido) ?? itens.find((i) => i.is_default) ?? itens[0]
  return (
    <Secao
      titulo={t('f4.admin.titulo')}
      dica={t('f4.admin.dica')}
      acoes={
        itens.length > 0 && (
          <select aria-label={t('f4.admin.projeto')} value={atual?.project_id ?? ''} onChange={(e) => setEscolhido(e.target.value)}>
            {itens.map((i) => (
              <option key={i.project_id} value={i.project_id}>
                {[i.project_key, i.project_name].filter(Boolean).join(' · ')}
                {i.is_default ? ` (${t('f4.admin.e_padrao')})` : ''}
              </option>
            ))}
          </select>
        )
      }
    >
      {ajustes.isPending ? (
        <Carregando texto={t('comum.carregando')} />
      ) : ajustes.isError ? (
        <ErroDeApi erro={ajustes.error} />
      ) : !atual ? (
        <Vazio titulo={t('f4.admin.sem_projetos')} />
      ) : (
        <FormProjetoDevops key={`${atual.project_id}-${atual.updated_at ?? ''}`} ajuste={atual} todos={ajustes.data} falha={falha} seguranca={seguranca} />
      )}
    </Secao>
  )
}

/** As colunas do quadro escolhido (so monta com um quadro: sem ele, "a primeira"). */
function SeletorDeColuna({ quadroId, valor, mudar, rotulo }: { quadroId: string; valor: string; mudar: (v: string) => void; rotulo: string }) {
  const { t } = useT()
  const quadro = useQuadro(quadroId)
  const colunas = ordenarColunas(quadro.data?.columns ?? []).filter((c) => c.kind !== 'envelope')
  return (
    <label className="campo">
      <span>{rotulo}</span>
      <select value={valor} onChange={(e) => mudar(e.target.value)}>
        <option value="">{t('f4.admin.coluna_auto')}</option>
        {colunas.map((c) => (
          <option key={c.id} value={c.id}>
            {c.name}
          </option>
        ))}
      </select>
    </label>
  )
}

function FormProjetoDevops({
  ajuste,
  todos,
  falha,
  seguranca,
}: {
  ajuste: AjusteDevopsProjeto
  todos: AjustesDevopsProjetos
  falha: boolean
  seguranca: boolean
}) {
  const { t } = useT()
  const quadros = useQuadros()
  const ambientes = useAmbientes()
  const gravar = useGravarDevops<AjusteDevopsProjeto>(chaves.ajustesProjetos)
  const [a, setA] = useState(ajuste)
  const [repositorios, setRepositorios] = useState(ajuste.repositories.join('\n'))
  const [mapa, setMapa] = useState<CamposDoMapa>(() => camposDoMapa(ajuste.security_map))
  const mapaLido = corpoDoMapa(mapa)
  const mudar = (campos: Partial<AjusteDevopsProjeto>) => setA((x) => ({ ...x, ...campos }))
  const mudarRegra = (s: Severidade, campo: Partial<CamposDoMapa[Severidade]>) => setMapa((m) => ({ ...m, [s]: { ...m[s], ...campo } }))
  const ativos = (quadros.data?.items ?? []).filter((q) => !q.archived)
  const marcados = new Set(a.failure_environments ?? [])
  const alternarAmbiente = (chave: string, ligado: boolean) => {
    const lista = (ambientes.data ?? []).map((x) => x.key).filter((k) => (k === chave ? ligado : marcados.has(k)))
    mudar({ failure_environments: lista.length ? lista : null })
  }
  const caminho = `/devops/project-settings/${encodeURIComponent(ajuste.project_id)}`
  const salvar = () => {
    if (!mapaLido.mapa) return
    gravar.mutate({ caminho, metodo: 'PUT', corpo: corpoDoAjuste({ ...a, repositories: lerRepositorios(repositorios), security_map: mapaLido.mapa }) })
  }
  const seletorDeQuadro = (valor: string | null, mudarValor: (v: string | null) => void) => (
    <label className="campo">
      <span>{t('f4.admin.quadro')}</span>
      <select value={valor ?? ''} onChange={(e) => mudarValor(e.target.value || null)}>
        <option value="">{t('f4.admin.quadro_auto')}</option>
        {ativos.map((q) => (
          <option key={q.id} value={q.id}>
            {q.name}
          </option>
        ))}
      </select>
    </label>
  )
  return (
    <form
      noValidate
      onSubmit={(e) => {
        e.preventDefault()
        salvar()
      }}
    >
      <label className="ng-alternar">
        <input type="checkbox" checked={a.is_default} onChange={(e) => mudar({ is_default: e.target.checked })} />
        {t('f4.admin.padrao')}
      </label>

      {falha && (
        <fieldset className="campo">
          <legend>
            <label className="ng-alternar">
              <input type="checkbox" checked={a.failure_enabled} onChange={(e) => mudar({ failure_enabled: e.target.checked })} />
              {t('f4.admin.falha')}
            </label>
          </legend>
          <div className="ng-par" style={{ flexWrap: 'wrap', gap: '8px 16px' }}>
            {seletorDeQuadro(a.failure_board_id, (v) => mudar({ failure_board_id: v, failure_column_id: null }))}
            {a.failure_board_id && (
              <SeletorDeColuna quadroId={a.failure_board_id} valor={a.failure_column_id ?? ''} mudar={(v) => mudar({ failure_column_id: v || null })} rotulo={t('f4.admin.coluna')} />
            )}
            <label className="campo">
              <span>{t('f4.admin.severidade_minima')}</span>
              <select value={a.failure_min_severity ?? ''} onChange={(e) => mudar({ failure_min_severity: (e.target.value || null) as Severidade | null })}>
                <option value="">{t('f4.admin.qualquer')}</option>
                {SEVERIDADES.map((s) => (
                  <option key={s} value={s}>
                    {t(chaveDaSeveridade(s))}
                  </option>
                ))}
              </select>
            </label>
          </div>
          <div className="campo" role="group" aria-label={t('f4.admin.ambientes')} aria-describedby="ng-dica-ambientes-seguidos">
            <span>{t('f4.admin.ambientes')}</span>
            <span className="ng-par" style={{ flexWrap: 'wrap', gap: '4px 12px' }}>
              {(ambientes.data ?? []).map((x) => (
                <label key={x.key} className="ng-alternar">
                  <input type="checkbox" checked={marcados.has(x.key)} onChange={(e) => alternarAmbiente(x.key, e.target.checked)} />
                  {x.name} <span className="mono mini">{x.key}</span>
                </label>
              ))}
            </span>
            <small className="mini" id="ng-dica-ambientes-seguidos">
              {t('f4.admin.ambientes_dica')}
            </small>
          </div>
          <label className="ng-alternar">
            <input type="checkbox" checked={a.failure_without_environment} onChange={(e) => mudar({ failure_without_environment: e.target.checked })} />
            {t('f4.admin.sem_ambiente')}
          </label>
        </fieldset>
      )}

      {seguranca && (
        <fieldset className="campo">
          <legend>
            <label className="ng-alternar">
              <input type="checkbox" checked={a.security_enabled} onChange={(e) => mudar({ security_enabled: e.target.checked })} />
              {t('f4.admin.seguranca')}
            </label>
          </legend>
          <div className="ng-par" style={{ flexWrap: 'wrap', gap: '8px 16px' }}>
            {seletorDeQuadro(a.security_board_id, (v) => mudar({ security_board_id: v, security_column_id: null }))}
            {a.security_board_id && (
              <SeletorDeColuna quadroId={a.security_board_id} valor={a.security_column_id ?? ''} mudar={(v) => mudar({ security_column_id: v || null })} rotulo={t('f4.admin.coluna')} />
            )}
          </div>
          <label className="campo">
            <span>{t('f4.admin.repositorios')}</span>
            <textarea rows={3} className="mono" value={repositorios} onChange={(e) => setRepositorios(e.target.value)} placeholder="phkolbe/nagare-kanban" />
            <small className="mini">{t('f4.admin.repositorios_dica')}</small>
          </label>
          <div className="campo">
            <span>
              {t('f4.admin.mapa')}
              {ajuste.configured && JSON.stringify(ajuste.security_map) !== JSON.stringify(todos.default_security_map) && (
                <>
                  {' '}
                  <Tag>{t('f4.admin.personalizado')}</Tag>
                </>
              )}
            </span>
            <div className="tabela-rolagem">
              <table className="ng-tabela">
                <thead>
                  <tr>
                    <th>{t('f4.severidade')}</th>
                    <th>{t('f4.admin.classe')}</th>
                    <th>{t('f4.admin.prazo')}</th>
                    <th>{t('f4.admin.vira_cartao')}</th>
                  </tr>
                </thead>
                <tbody>
                  {SEVERIDADES.map((s) => {
                    const invalido = Boolean(mapaLido.erros?.includes(s))
                    return (
                      <tr key={s}>
                        <td>{t(chaveDaSeveridade(s))}</td>
                        <td>
                          <select
                            aria-label={`${t('f4.admin.classe')} — ${t(chaveDaSeveridade(s))}`}
                            value={mapa[s].classe}
                            onChange={(e) => mudarRegra(s, { classe: e.target.value as ClasseServico })}
                          >
                            {CLASSES.map((c) => (
                              <option key={c} value={c}>
                                {t(`classe.${c}` as Chave)}
                              </option>
                            ))}
                          </select>
                        </td>
                        <td>
                          <input
                            type="number"
                            min={1}
                            max={3650}
                            step={1}
                            inputMode="numeric"
                            style={{ width: 90 }}
                            aria-label={`${t('f4.admin.prazo')} — ${t(chaveDaSeveridade(s))}`}
                            aria-invalid={invalido || undefined}
                            aria-describedby={invalido ? `ng-erro-prazo-${s}` : undefined}
                            value={mapa[s].dias}
                            onChange={(e) => mudarRegra(s, { dias: e.target.value })}
                          />
                          {invalido && (
                            <small id={`ng-erro-prazo-${s}`} className="erro-campo" role="alert">
                              {t('f4.admin.prazo_invalido')}
                            </small>
                          )}
                        </td>
                        <td>
                          <input
                            type="checkbox"
                            aria-label={`${t('f4.admin.vira_cartao')} — ${t(chaveDaSeveridade(s))}`}
                            checked={mapa[s].cartao}
                            onChange={(e) => mudarRegra(s, { cartao: e.target.checked })}
                          />
                        </td>
                      </tr>
                    )
                  })}
                </tbody>
              </table>
            </div>
            <span>
              <button type="button" className="btn sm ghost" onClick={() => setMapa(camposDoMapa(todos.default_security_map))}>
                {t('f4.admin.mapa_padrao')}
              </button>
            </span>
          </div>
        </fieldset>
      )}

      <div className="acoes">
        <button className="btn sm" type="submit" disabled={!mapaLido.mapa || gravar.isPending}>
          {t('comum.salvar')}
        </button>
      </div>
    </form>
  )
}
