/**
 * Motivos de descarte do produto e o jeito de medir o custo do atraso (NGK-150, UP1, UP2, UP4),
 * na tela de Regras, junto dos tipos de cartao: quem gere quadros acrescenta, renomeia, ordena e
 * arquiva motivos, escolhe escala ou dinheiro e ajusta os dias por tamanho; os outros so veem.
 * Um motivo que algum cartao ja tem e arquivado, nao excluido (o servidor recusa).
 */

import { useEffect, useState } from 'react'
import { useMutation, useQueryClient } from '@tanstack/react-query'
import { Aviso, Carregando, ErroDeApi, Tag } from '@pampufa/ui'

import { useNagare } from '../../app/contexto'
import { nagare } from '../../api/nagare'
import { TAMANHOS, type Tamanho } from '../../api/tipos'
import { anunciar } from '../../componentes/anunciar'
import { mensagemDeErro, useT } from '../../i18n'
import { moverTipo } from '../cartao/tiposDeCartao'
import {
  nomeDoMotivo,
  useConfigDoCusto,
  useCustoLigado,
  useMotivos,
  type ConfigDoCusto,
  type ListaDeMotivos,
  type ModoDoCusto,
} from './consultas'

type Pedido = { caminho: string; metodo: 'POST' | 'PATCH' | 'DELETE'; corpo?: unknown }

/** As duas secoes (custo do atraso e motivos), so com a flag ligada. */
export function RegrasDoUpstream() {
  const ligado = useCustoLigado()
  if (!ligado) return null
  return (
    <>
      <ConfigCustoDoAtraso />
      <MotivosDeDescarte />
    </>
  )
}

function ConfigCustoDoAtraso() {
  const { t } = useT()
  const { produto } = useNagare()
  const queryClient = useQueryClient()
  const config = useConfigDoCusto()
  const [dias, setDias] = useState<Record<Tamanho, string> | null>(null)
  useEffect(() => {
    if (config.data) setDias(Object.fromEntries(TAMANHOS.map((x) => [x, String(config.data.size_days[x])])) as Record<Tamanho, string>)
  }, [config.data])
  const gravar = useMutation({
    mutationFn: (corpo: { mode?: ModoDoCusto; size_days?: Record<string, number> | null }) =>
      nagare<ConfigDoCusto>(produto, '/cost-of-delay/settings', { metodo: 'PUT', corpo }),
    onSuccess: (novo) => {
      queryClient.setQueryData(['nagare', produto, 'custo-do-atraso'], novo)
      void queryClient.invalidateQueries({ predicate: (q) => q.queryKey[1] === produto && q.queryKey.includes('triagem') })
      anunciar(t('a11y.salvo'))
    },
  })

  if (config.isPending) return <Carregando texto={t('comum.carregando')} />
  if (config.isError) return <ErroDeApi erro={config.error} />
  const pode = config.data.can_edit
  const numeros: Record<string, number> | null = dias ? Object.fromEntries(TAMANHOS.map((x) => [x, Number(dias[x].replace(',', '.'))])) : null
  const valido = numeros !== null && TAMANHOS.every((x) => (numeros[x] ?? 0) > 0 && (numeros[x] ?? 0) <= 3650)

  return (
    <section className="card ng-tipos">
      <h2>{t('custo.config.titulo')}</h2>
      <p className="mini">{t('custo.config.descricao')}</p>
      <fieldset className="ng-par" disabled={!pode || gravar.isPending}>
        <legend>{t('custo.config.modo')}</legend>
        {(['scale', 'money'] as const).map((modo) => (
          <label key={modo} className="ng-alternar">
            <input
              type="radio"
              name="modo-do-custo"
              checked={config.data.mode === modo}
              onChange={() => gravar.mutate({ mode: modo })}
            />
            {t(`custo.modo.${modo}`)}
          </label>
        ))}
      </fieldset>
      <p className="mini">{t(`custo.modo.${config.data.mode}.dica`)}</p>
      <form
        onSubmit={(e) => {
          e.preventDefault()
          if (valido && numeros) gravar.mutate({ size_days: numeros })
        }}
      >
        <p className="mini">{t('custo.config.dias')}</p>
        <div className="ng-par">
          {TAMANHOS.map((x) => (
            <label key={x} className="campo ng-campo-curto">
              <span>{x.toUpperCase()}</span>
              <input
                inputMode="decimal"
                disabled={!pode}
                value={dias?.[x] ?? ''}
                aria-label={t('custo.config.dias_do', { tamanho: x.toUpperCase() })}
                onChange={(e) => setDias((antes) => (antes ? { ...antes, [x]: e.target.value } : antes))}
              />
            </label>
          ))}
        </div>
        {pode && (
          <div className="ng-par">
            <button className="btn sm sec" type="submit" disabled={!valido || gravar.isPending}>
              {t('comum.salvar')}
            </button>
            <button className="btn sm ghost" type="button" disabled={gravar.isPending} onClick={() => gravar.mutate({ size_days: null })}>
              {t('custo.config.padrao')}
            </button>
          </div>
        )}
        {!valido && <p className="mini">{t('custo.config.dias_invalidos')}</p>}
      </form>
      {gravar.isError && <Aviso tipo="erro">{mensagemDeErro(gravar.error, t)}</Aviso>}
    </section>
  )
}

function MotivosDeDescarte() {
  const { t } = useT()
  const { produto } = useNagare()
  const queryClient = useQueryClient()
  const motivos = useMotivos()
  const [novo, setNovo] = useState('')
  const [renomeando, setRenomeando] = useState<{ chave: string; nome: string } | null>(null)
  const voltarAoRenomear = (chave: string) =>
    window.requestAnimationFrame(() => document.querySelector<HTMLElement>(`[data-renomear-motivo="${chave}"]`)?.focus())
  const pedir = useMutation({
    mutationFn: ({ caminho, metodo, corpo }: Pedido) => nagare<ListaDeMotivos>(produto, caminho, { metodo, corpo }),
    onSuccess: (lista) => {
      queryClient.setQueryData(['nagare', produto, 'motivos-de-descarte'], lista)
      if (renomeando) voltarAoRenomear(renomeando.chave)
      setRenomeando(null)
    },
  })

  if (motivos.isPending) return <Carregando texto={t('comum.carregando')} />
  if (motivos.isError) return <ErroDeApi erro={motivos.error} />
  const { items, can_edit: pode } = motivos.data
  const ordem = [...items].sort((a, b) => a.position - b.position)
  const chaves_ = ordem.map((x) => x.key)

  return (
    <section className="card ng-tipos">
      <h2>{t('descarte.motivos.titulo')}</h2>
      <p className="mini">{t('descarte.motivos.descricao')}</p>
      {ordem.some((x) => x.builtin) && <p className="mini">{t('descarte.motivos.padrao')}</p>}
      {!pode && <p className="mini">{t('tipos.so_leitura')}</p>}
      <ol className="ng-lista-tipos">
        {ordem.map((x, i) => {
          const nome = nomeDoMotivo(x, t)
          return (
            <li key={x.key} className={x.archived ? 'arquivado' : undefined}>
              {renomeando?.chave === x.key ? (
                <form
                  className="ng-par"
                  onSubmit={(e) => {
                    e.preventDefault()
                    pedir.mutate({ caminho: `/discard-reasons/${x.key}`, metodo: 'PATCH', corpo: { name: renomeando.nome.trim() || null } })
                  }}
                >
                  <input
                    aria-label={t('descarte.motivos.nome')}
                    value={renomeando.nome}
                    maxLength={80}
                    autoFocus
                    onChange={(e) => setRenomeando({ chave: x.key, nome: e.target.value })}
                  />
                  <button className="btn sm" type="submit" disabled={pedir.isPending}>
                    {t('comum.salvar')}
                  </button>
                  <button
                    className="btn sm ghost"
                    type="button"
                    onClick={() => {
                      setRenomeando(null)
                      voltarAoRenomear(x.key)
                    }}
                  >
                    {t('comum.cancelar')}
                  </button>
                </form>
              ) : (
                <>
                  <span>{nome}</span>
                  {x.archived && (
                    <>
                      {' '}
                      <Tag>{t('tipos.arquivado')}</Tag>
                    </>
                  )}
                  {pode && (
                    <span className="ng-acoes-tipo">
                      <button
                        type="button"
                        className="btn sm ghost"
                        aria-label={t('tipos.subir', { nome })}
                        title={t('tipos.subir', { nome })}
                        disabled={i === 0 || pedir.isPending}
                        onClick={() =>
                          pedir.mutate(
                            { caminho: '/discard-reasons/order', metodo: 'POST', corpo: { keys: moverTipo(chaves_, x.key, -1) } },
                            { onSuccess: () => anunciar(t('a11y.item_posicao', { nome, n: i, total: chaves_.length })) },
                          )
                        }
                      >
                        ↑
                      </button>
                      <button
                        type="button"
                        className="btn sm ghost"
                        aria-label={t('tipos.descer', { nome })}
                        title={t('tipos.descer', { nome })}
                        disabled={i === ordem.length - 1 || pedir.isPending}
                        onClick={() =>
                          pedir.mutate(
                            { caminho: '/discard-reasons/order', metodo: 'POST', corpo: { keys: moverTipo(chaves_, x.key, 1) } },
                            { onSuccess: () => anunciar(t('a11y.item_posicao', { nome, n: i + 2, total: chaves_.length })) },
                          )
                        }
                      >
                        ↓
                      </button>
                      <button
                        type="button"
                        className="link"
                        data-renomear-motivo={x.key}
                        aria-label={`${t('tipos.renomear')}: ${nome}`}
                        onClick={() => setRenomeando({ chave: x.key, nome: x.name ?? nome })}
                      >
                        {t('tipos.renomear')}
                      </button>
                      <button
                        type="button"
                        className="link"
                        disabled={pedir.isPending}
                        aria-label={`${x.archived ? t('tipos.reativar') : t('tipos.arquivar')}: ${nome}`}
                        onClick={() => pedir.mutate({ caminho: `/discard-reasons/${x.key}`, metodo: 'PATCH', corpo: { archived: !x.archived } })}
                      >
                        {x.archived ? t('tipos.reativar') : t('tipos.arquivar')}
                      </button>
                      <button
                        type="button"
                        className="link"
                        disabled={pedir.isPending}
                        aria-label={`${t('tipos.excluir')}: ${nome}`}
                        onClick={() => pedir.mutate({ caminho: `/discard-reasons/${x.key}`, metodo: 'DELETE' })}
                      >
                        {t('tipos.excluir')}
                      </button>
                    </span>
                  )}
                </>
              )}
            </li>
          )
        })}
      </ol>
      {pode && (
        <form
          className="ng-par"
          onSubmit={(e) => {
            e.preventDefault()
            if (!novo.trim()) return
            pedir.mutate({ caminho: '/discard-reasons', metodo: 'POST', corpo: { name: novo.trim() } }, { onSuccess: () => setNovo('') })
          }}
        >
          <input
            placeholder={t('descarte.motivos.novo')}
            aria-label={t('descarte.motivos.novo')}
            value={novo}
            maxLength={80}
            onChange={(e) => setNovo(e.target.value)}
          />
          <button className="btn sm sec" type="submit" disabled={!novo.trim() || pedir.isPending}>
            {t('tipos.adicionar')}
          </button>
        </form>
      )}
      {pedir.isError && <Aviso tipo="erro">{mensagemDeErro(pedir.error, t)}</Aviso>}
    </section>
  )
}
