/**
 * Admin › IA (NGK-189, decisoes-nagare §25): o provedor e a chave do cliente, o modelo e o
 * liga-desliga de cada funcao, o que vai para o provedor, o limite por pessoa por dia, os tetos
 * do mes em dolar e em tokens e o painel de uso. So o master e os administradores.
 *
 * A chave so vai: a tela nunca a recebe de volta (IA2), so sabe se ha uma e desde quando.
 */

import { useEffect, useState } from 'react'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { Aviso, Carregando, ErroDeApi, Tag } from '@pampufa/ui'

import { useNagare } from '../../app/contexto'
import { nagare } from '../../api/nagare'
import { useAvisos } from '../../componentes/Avisos'
import { mensagemDeErro, useT, type Chave } from '../../i18n'
import { chavesIa, dolares, type ConfigIa, type FuncaoIa, type UsoIa } from './ia'
import { McpRemoto } from './McpRemoto'

interface Rascunho {
  provider: string
  base_url: string
  api_key: string
  default_model: string
  models: Record<string, string>
  functions: Record<string, boolean>
  include_comments: boolean
  daily_limit: string
  monthly_cap_usd: string
  monthly_cap_tokens: string
  prices: Record<string, { input: string; output: string }>
  weekday: number
  hour: number
}

function rascunhoDe(c: ConfigIa): Rascunho {
  return {
    provider: c.provider,
    base_url: c.base_url ?? '',
    api_key: '',
    default_model: c.default_model ?? '',
    models: Object.fromEntries(c.functions.map((f) => [f.key, f.own_model ?? ''])),
    functions: Object.fromEntries(c.functions.map((f) => [f.key, f.enabled])),
    include_comments: c.include_comments,
    daily_limit: String(c.daily_limit),
    monthly_cap_usd: c.monthly_cap_usd === null ? '' : String(c.monthly_cap_usd),
    monthly_cap_tokens: c.monthly_cap_tokens === null ? '' : String(c.monthly_cap_tokens),
    prices: Object.fromEntries(Object.entries(c.prices).map(([m, p]) => [m, { input: String(p.input), output: String(p.output) }])),
    weekday: c.weekly.weekday,
    hour: c.weekly.hour,
  }
}

const numeroOuNulo = (v: string) => (v.trim() === '' ? null : Number(v.replace(',', '.')))

export function AdminIa() {
  const { t } = useT()
  const { produto } = useNagare()
  const consulta = useQuery({
    queryKey: chavesIa.config(produto),
    queryFn: () => nagare<ConfigIa>(produto, '/ai/settings'),
  })
  if (consulta.isLoading) return <Carregando />
  if (consulta.isError) return <ErroDeApi erro={consulta.error} />
  const config = consulta.data!
  return (
    <div className="ng-ia-admin">
      <p className="mini">{t('ia.admin.intro')}</p>
      <Formulario config={config} />
      <PainelDeUso />
      <McpRemoto />
    </div>
  )
}

function Formulario({ config }: { config: ConfigIa }) {
  const { t, dataHora } = useT()
  const { produto } = useNagare()
  const queryClient = useQueryClient()
  const avisar = useAvisos()
  const [r, setR] = useState<Rascunho>(() => rascunhoDe(config))
  useEffect(() => setR(rascunhoDe(config)), [config])
  const mudar = (parte: Partial<Rascunho>) => setR((atual) => ({ ...atual, ...parte }))
  const compativel = r.provider === 'openai_compatible'

  const recarregar = () => queryClient.invalidateQueries({ queryKey: chavesIa.todas(produto) })
  const gravar = useMutation({
    mutationFn: (corpo: Record<string, unknown>) => nagare<ConfigIa>(produto, '/ai/settings', { metodo: 'PUT', corpo }),
    onSuccess: () => {
      void recarregar()
      avisar(t('ia.admin.gravado'), 'ok')
    },
  })
  const testar = useMutation({
    mutationFn: () => nagare<{ ok: boolean; reason?: string; model: string }>(produto, '/ai/settings/test', { metodo: 'POST' }),
    onSuccess: (res) => {
      void recarregar()
      avisar(res.ok ? t('ia.admin.teste_ok', { modelo: res.model }) : t(`erro.ai_${res.reason ?? 'unavailable'}` as Chave), res.ok ? 'ok' : 'erro')
    },
  })

  const enviar = () => {
    const corpo: Record<string, unknown> = {
      provider: r.provider,
      base_url: r.base_url,
      default_model: r.default_model,
      models: r.models,
      functions: r.functions,
      include_comments: r.include_comments,
      daily_limit: Number(r.daily_limit) || 50,
      monthly_cap_usd: numeroOuNulo(r.monthly_cap_usd),
      monthly_cap_tokens: numeroOuNulo(r.monthly_cap_tokens),
      prices: Object.fromEntries(
        Object.entries(r.prices)
          .filter(([, p]) => p.input.trim() !== '' || p.output.trim() !== '')
          .map(([m, p]) => [m, { input: numeroOuNulo(p.input) ?? 0, output: numeroOuNulo(p.output) ?? 0 }]),
      ),
      weekly: { weekday: r.weekday, hour: r.hour },
    }
    if (r.api_key.trim()) corpo.api_key = r.api_key.trim()
    gravar.mutate(corpo, { onSuccess: () => mudar({ api_key: '' }) })
  }

  // Os modelos sem preco conhecido (fora da tabela do Claude): o administrador informa.
  const semPreco = Array.from(
    new Set(config.functions.filter((f) => !f.price_known || config.prices[f.model]).map((f) => f.model).filter(Boolean)),
  )

  return (
    <form
      className="ng-ia-form"
      onSubmit={(e) => {
        e.preventDefault()
        enviar()
      }}
    >
      <section className="card">
        <h3>{t('ia.admin.provedor')}</h3>
        <div className="ng-linha-campos">
          <label className="campo">
            <span>{t('ia.admin.provedor')}</span>
            <select value={r.provider} onChange={(e) => mudar({ provider: e.target.value })}>
              {config.providers.map((p) => (
                <option key={p} value={p}>
                  {t(`ia.provedor.${p}` as Chave)}
                </option>
              ))}
            </select>
          </label>
          {compativel && (
            <label className="campo">
              <span>{t('ia.admin.endereco')}</span>
              <input value={r.base_url} placeholder="https://api.openai.com/v1" onChange={(e) => mudar({ base_url: e.target.value })} />
              <small className="mini">{t('ia.admin.endereco_dica')}</small>
            </label>
          )}
        </div>
        {r.provider !== 'fake' && (
          <div className="ng-linha-campos">
            <label className="campo">
              <span>{t('ia.admin.chave')}</span>
              <input
                type="password"
                autoComplete="off"
                value={r.api_key}
                placeholder={config.has_key ? t('ia.admin.chave_guardada', { quando: dataHora(config.key_set_at) }) : t('ia.admin.chave_colar')}
                onChange={(e) => mudar({ api_key: e.target.value })}
              />
              <small className="mini">{compativel ? t('ia.admin.chave_dica_local') : t('ia.admin.chave_dica')}</small>
            </label>
            {compativel && (
              <label className="campo">
                <span>{t('ia.admin.modelo_padrao')}</span>
                <input value={r.default_model} placeholder="gpt-5-mini, llama3.2…" onChange={(e) => mudar({ default_model: e.target.value })} />
              </label>
            )}
          </div>
        )}
        <div className="ng-acoes">
          <Tag cor={config.configured ? 'verde' : 'cinza'}>{config.configured ? t('ia.admin.pronta') : t('ia.admin.sem_chave')}</Tag>
          {config.has_key && (
            <button type="button" className="btn sm sec" onClick={() => gravar.mutate({ clear_key: true })}>
              {t('ia.admin.apagar_chave')}
            </button>
          )}
          <button type="button" className="btn sm sec" disabled={!config.configured || testar.isPending} onClick={() => testar.mutate()}>
            {testar.isPending ? t('ia.admin.testando') : t('ia.admin.testar')}
          </button>
        </div>
      </section>

      <section className="card">
        <h3>{t('ia.admin.funcoes')}</h3>
        <label className="ng-check">
          <input type="checkbox" checked={r.include_comments} onChange={(e) => mudar({ include_comments: e.target.checked })} />
          {t('ia.admin.comentarios')}
        </label>
        <div className="tabela-rolagem">
          <table className="ng-tabela ng-ia-funcoes">
            <thead>
              <tr>
                <th>{t('ia.admin.col_funcao')}</th>
                <th>{t('ia.admin.col_ligada')}</th>
                <th>{t('ia.admin.col_modelo')}</th>
                <th>{t('ia.admin.col_vai')}</th>
              </tr>
            </thead>
            <tbody>
              {config.functions.map((f) => (
                <tr key={f.key}>
                  <td>
                    <strong>{t(`ia.funcao.${f.key}` as Chave)}</strong>
                    {f.automatic && (
                      <>
                        {' '}
                        <Tag cor="azul">{t('ia.admin.automatica')}</Tag>
                      </>
                    )}
                    <div className="mini">{f.card}</div>
                  </td>
                  <td>
                    <input
                      type="checkbox"
                      aria-label={t(`ia.funcao.${f.key}` as Chave)}
                      checked={Boolean(r.functions[f.key])}
                      onChange={(e) => mudar({ functions: { ...r.functions, [f.key]: e.target.checked } })}
                    />
                  </td>
                  <td>
                    <input
                      className="ng-ia-modelo"
                      aria-label={t('ia.admin.col_modelo')}
                      value={r.models[f.key] ?? ''}
                      placeholder={f.default_model || t('ia.admin.modelo_padrao')}
                      onChange={(e) => mudar({ models: { ...r.models, [f.key]: e.target.value } })}
                    />
                  </td>
                  <td className="mini">
                    {f.sends
                      .filter((item) => item !== 'card_comments' || r.include_comments)
                      .map((item) => t(`ia.vai.${item}` as Chave))
                      .join(' · ')}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
        <p className="mini">{t('ia.admin.nunca_vai')}</p>
        <div className="ng-linha-campos">
          <label className="campo">
            <span>{t('ia.admin.semana_dia')}</span>
            <select value={r.weekday} onChange={(e) => mudar({ weekday: Number(e.target.value) })}>
              {[0, 1, 2, 3, 4, 5, 6].map((d) => (
                <option key={d} value={d}>
                  {t(`ia.dia.${d}` as Chave)}
                </option>
              ))}
            </select>
          </label>
          <label className="campo">
            <span>{t('ia.admin.semana_hora')}</span>
            <input type="number" min={0} max={23} value={r.hour} onChange={(e) => mudar({ hour: Number(e.target.value) })} />
          </label>
        </div>
      </section>

      <section className="card">
        <h3>{t('ia.admin.limites')}</h3>
        <div className="ng-linha-campos">
          <label className="campo">
            <span>{t('ia.admin.limite_dia')}</span>
            <input type="number" min={1} value={r.daily_limit} onChange={(e) => mudar({ daily_limit: e.target.value })} />
          </label>
          <label className="campo">
            <span>{t('ia.admin.teto_usd')}</span>
            <input inputMode="decimal" value={r.monthly_cap_usd} placeholder="20" onChange={(e) => mudar({ monthly_cap_usd: e.target.value })} />
          </label>
          <label className="campo">
            <span>{t('ia.admin.teto_tokens')}</span>
            <input inputMode="numeric" value={r.monthly_cap_tokens} onChange={(e) => mudar({ monthly_cap_tokens: e.target.value })} />
          </label>
        </div>
        <p className="mini">{t('ia.admin.teto_dica')}</p>
        {semPreco.length > 0 && r.provider !== 'anthropic' && (
          <>
            <h4>{t('ia.admin.precos')}</h4>
            {semPreco.map((modelo) => {
              const p = r.prices[modelo] ?? { input: '', output: '' }
              return (
                <div key={modelo} className="ng-linha-campos">
                  <label className="campo">
                    <span>{t('ia.admin.preco_entrada', { modelo })}</span>
                    <input inputMode="decimal" value={p.input} onChange={(e) => mudar({ prices: { ...r.prices, [modelo]: { ...p, input: e.target.value } } })} />
                  </label>
                  <label className="campo">
                    <span>{t('ia.admin.preco_saida', { modelo })}</span>
                    <input inputMode="decimal" value={p.output} onChange={(e) => mudar({ prices: { ...r.prices, [modelo]: { ...p, output: e.target.value } } })} />
                  </label>
                </div>
              )
            })}
          </>
        )}
      </section>

      {gravar.isError && <Aviso tipo="erro">{mensagemDeErro(gravar.error, t)}</Aviso>}
      {testar.isError && <Aviso tipo="erro">{mensagemDeErro(testar.error, t)}</Aviso>}
      <div className="ng-acoes">
        <button type="submit" className="btn" disabled={gravar.isPending}>
          {t('ia.admin.gravar')}
        </button>
      </div>
    </form>
  )
}

function PainelDeUso() {
  const { t, idioma, numero, data } = useT()
  const { produto } = useNagare()
  const [dias, setDias] = useState(30)
  const consulta = useQuery({
    queryKey: chavesIa.uso(produto, dias),
    queryFn: () => nagare<UsoIa>(produto, `/ai/usage?days=${dias}`),
  })
  if (consulta.isLoading) return <Carregando />
  if (consulta.isError) return <ErroDeApi erro={consulta.error} />
  const uso = consulta.data!
  const pct = Math.round(uso.share * 100)
  const linhas = (itens: { rotulo: string; b: UsoIa['by_day'][number] | UsoIa['by_function'][number] | UsoIa['by_person'][number] }[]) =>
    itens.map(({ rotulo, b }) => (
      <tr key={rotulo}>
        <td>{rotulo}</td>
        <td className="num">{numero(b.requests)}</td>
        <td className="num">{numero(b.failed)}</td>
        <td className="num">{numero(b.input_tokens + b.output_tokens)}</td>
        <td className="num">{dolares(b.cost_usd, idioma)}</td>
      </tr>
    ))
  const cabeca = (primeira: string) => (
    <thead>
      <tr>
        <th>{primeira}</th>
        <th>{t('ia.uso.pedidos')}</th>
        <th>{t('ia.uso.falhas')}</th>
        <th>{t('ia.uso.tokens')}</th>
        <th>{t('ia.uso.custo')}</th>
      </tr>
    </thead>
  )
  return (
    <section className="card ng-ia-uso">
      <h3>{t('ia.uso.titulo')}</h3>
      <p>
        {t('ia.uso.mes', { mes: uso.month.month, usd: dolares(uso.month.usd, idioma), tokens: numero(uso.month.tokens), pedidos: numero(uso.month.calls) })}
        {(uso.caps.usd || uso.caps.tokens) && (
          <>
            {' '}
            <Tag cor={pct >= 100 ? 'vermelho' : pct >= 70 ? 'amarelo' : 'verde'}>{t('ia.uso.do_teto', { pct })}</Tag>
          </>
        )}
      </p>
      <label className="campo ng-ia-dias">
        <span>{t('ia.uso.periodo')}</span>
        <select value={dias} onChange={(e) => setDias(Number(e.target.value))}>
          {[7, 30, 90].map((d) => (
            <option key={d} value={d}>
              {t('ia.uso.dias', { n: d })}
            </option>
          ))}
        </select>
      </label>
      {uso.by_day.length === 0 ? (
        <p className="mini">{t('ia.uso.vazio')}</p>
      ) : (
        <div className="ng-ia-uso-tabelas">
          <div className="tabela-rolagem">
            <table className="ng-tabela">
              {cabeca(t('ia.admin.col_funcao'))}
              <tbody>{linhas(uso.by_function.map((b) => ({ rotulo: b.function === 'test' ? t('ia.uso.teste') : t(`ia.funcao.${b.function as FuncaoIa}` as Chave), b })))}</tbody>
            </table>
          </div>
          <div className="tabela-rolagem">
            <table className="ng-tabela">
              {cabeca(t('ia.uso.pessoa'))}
              <tbody>{linhas(uso.by_person.map((b) => ({ rotulo: b.automatic ? t('ia.uso.automatico') : (b.name ?? '—'), b })))}</tbody>
            </table>
          </div>
          <div className="tabela-rolagem">
            <table className="ng-tabela">
              {cabeca(t('ia.uso.dia'))}
              <tbody>{linhas([...uso.by_day].reverse().map((b) => ({ rotulo: data(b.day), b })))}</tbody>
            </table>
          </div>
        </div>
      )}
    </section>
  )
}
