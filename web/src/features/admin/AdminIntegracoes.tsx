/**
 * Admin, Integracoes (NGK-251): os outros Nagares, o que cada um traz e o que recebe, com liga e
 * desliga, como na tela do CI. Desligada, a ferramenta sai da troca do canto para todo mundo.
 *
 * O CI cria e guarda o proprio acesso ao Kanban: quem liga e desliga e a API dele, com o login da
 * pessoa, e por isso o estado e o mesmo nas duas telas. Os outros, so a chave guardada aqui.
 */

import { useState } from 'react'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { Aviso, Carregando, ErroApi, ErroDeApi, Tag } from '@pampufa/ui'

import { PRODUTO_SOZINHO } from '../../app/contexto'
import { nagare } from '../../api/nagare'
import { tokenLocal } from '../../api/sessaoLocal'
import { useAvisos } from '../../componentes/Avisos'
import { mensagemDeErro, useT, type Chave } from '../../i18n'
import { FERRAMENTAS, destino, type Ferramenta } from '../../sozinho/suite'
import { MarcaDoNagare } from './marcas'

interface Integrada extends Ferramenta {
  installed: boolean
  enabled: boolean
  /** Ligada e desligada pela API da propria ferramenta. */
  linked: boolean
}

type Parte = 'classe' | 'resultado'
interface LigacaoDoCi {
  ligada: boolean
  quem?: string
  partes?: Record<Parte, boolean>
  erro?: string
  cartoes?: number
}

/** Os Nagares do plano da suite, na ordem do caminho de uma demanda; a guarda de senhas fecha. */
export const NAGARES = [
  'ci',
  'decisions',
  'passwords',
  'requests',
  'knowledge',
  'scenarios',
  'git',
  'quality',
  'review',
  'artifacts',
  'release',
  'agents',
  'road',
] as const
type Id = (typeof NAGARES)[number]

const CHAVE = ['nagare', PRODUTO_SOZINHO, 'suite', 'integracoes'] as const

/** A API do CI, no endereco dele nesta mesma origem, com o login do Nagare. */
async function noCi(url: string, metodo: string, caminho: string, corpo?: unknown): Promise<LigacaoDoCi> {
  let r: Response
  try {
    r = await fetch(`${url}api/v1/integracoes${caminho}`, {
      method: metodo,
      cache: 'no-store',
      headers: { Authorization: `Bearer ${tokenLocal() ?? ''}`, ...(corpo ? { 'Content-Type': 'application/json' } : {}) },
      ...(corpo ? { body: JSON.stringify(corpo) } : {}),
    })
  } catch {
    throw new ErroApi({ title: '', status: 0, codigo: 'suite_sem_resposta' })
  }
  const dados = (await r.json().catch(() => null)) as { kanban?: LigacaoDoCi; texto?: string } | null
  if (!r.ok || !dados?.kanban) throw new ErroApi({ title: dados?.texto ?? '', status: r.status, codigo: dados?.texto ? 'suite_ci' : 'suite_sem_resposta' })
  return dados.kanban
}

export function AdminIntegracoes() {
  const { t } = useT()
  const [qual, setQual] = useState<Id>('ci')
  const busca = useQuery({ queryKey: CHAVE, queryFn: () => nagare<{ items: Integrada[] }>(PRODUTO_SOZINHO, '/suite/integrations') })
  if (busca.isPending) return <Carregando texto={t('comum.carregando')} />
  if (busca.isError) return <ErroDeApi erro={busca.error} />
  const de = (id: Id) => busca.data.items.find((x) => x.id === id && x.installed)
  const grupos = [
    { titulo: 'integ.aqui' as const, ids: NAGARES.filter((id) => de(id)) },
    { titulo: 'integ.depois' as const, ids: NAGARES.filter((id) => !de(id)) },
  ].filter((g) => g.ids.length)
  return (
    <section className="card ng-integ">
      <div className="ng-integ-lista">
        {grupos.map((g) => (
          <div key={g.titulo} role="group" aria-label={t(g.titulo)}>
            <h3 className="ng-subtitulo">{t(g.titulo)}</h3>
            {g.ids.map((id) => {
              const x = de(id)
              return (
                <button key={id} type="button" aria-pressed={qual === id} onClick={() => setQual(id)}>
                  <MarcaDoNagare id={id} />
                  <b>{t(`integ.${id}.nome`)}</b>
                  {x && <Tag cor={x.enabled ? 'verde' : undefined}>{t(x.enabled ? 'integ.ligada' : 'integ.desligada')}</Tag>}
                </button>
              )
            })}
          </div>
        ))}
      </div>
      <Detalhe key={qual} id={qual} x={de(qual)} />
    </section>
  )
}

function Detalhe({ id, x }: { id: Id; x?: Integrada }) {
  const { t } = useT()
  const avisar = useAvisos()
  const cache = useQueryClient()
  const [certeza, setCerteza] = useState(false)
  const nome = t(`integ.${id}.nome`)
  const ci = useQuery({
    queryKey: [...CHAVE, 'ci'],
    queryFn: () => noCi(x!.url, 'GET', ''),
    enabled: Boolean(x?.linked),
    retry: false,
  })
  const mudar = useMutation({
    mutationFn: async (pedido: { ligar: boolean } | { partes: Record<Parte, boolean> }) => {
      if ('partes' in pedido) return void (await noCi(x!.url, 'PUT', '/kanban', pedido.partes))
      if (!x!.linked) return void (await nagare(PRODUTO_SOZINHO, `/suite/integrations/${id}`, { metodo: 'PUT', corpo: { enabled: pedido.ligar } }))
      if (pedido.ligar) await noCi(x!.url, 'POST', '/kanban', { endereco: new URL(x!.url, window.location.origin).href })
      else await noCi(x!.url, 'DELETE', '/kanban')
    },
    onSuccess: (_, pedido) => {
      setCerteza(false)
      if ('ligar' in pedido) avisar(t(pedido.ligar ? 'integ.ligou' : 'integ.desligou', { nome }), 'ok')
    },
    onError: (erro) => avisar(textoDoErro(erro), 'erro'),
    // O canto e o link Senhas do Admin mudam junto.
    onSettled: () =>
      Promise.all([
        cache.invalidateQueries({ queryKey: FERRAMENTAS }),
        cache.invalidateQueries({ queryKey: ['nagare', PRODUTO_SOZINHO, 'eu'] }),
      ]),
  })
  const textoDoErro = (erro: unknown) =>
    erro instanceof ErroApi && erro.codigo === 'suite_sem_resposta'
      ? t('integ.sem_resposta', { nome })
      : erro instanceof ErroApi && erro.codigo === 'suite_ci'
        ? erro.message
        : mensagemDeErro(erro, t)
  const partes = ci.data?.ligada ? ci.data.partes : undefined
  const troca = (lado: 'traz' | 'recebe', parte?: Parte) => {
    const texto = t(`integ.${id}.${lado}` as Chave)
    return parte && partes ? (
      <label className="ng-integ-parte">
        <input
          type="checkbox"
          role="switch"
          checked={partes[parte]}
          disabled={mudar.isPending}
          onChange={(e) => mudar.mutate({ partes: { ...partes, [parte]: e.target.checked } })}
        />
        <span>{texto}</span>
      </label>
    ) : (
      <p>{texto}</p>
    )
  }
  const ligada = x?.enabled ?? false
  return (
    <div className="ng-integ-detalhe">
      <h3>
        <MarcaDoNagare id={id} tamanho={32} />
        {t('integ.titulo', { nome })}
      </h3>
      {!x && <p className="mini">{t('integ.nao_instalado')}</p>}
      {ci.isError && <Aviso tipo="alerta">{textoDoErro(ci.error)}</Aviso>}
      {ci.data?.erro && <Aviso tipo="alerta">{ci.data.erro}</Aviso>}
      <h4>{t('integ.traz', { nome })}</h4>
      {troca('traz', id === 'ci' ? 'classe' : undefined)}
      <h4>{t('integ.recebe', { nome })}</h4>
      {troca('recebe', id === 'ci' ? 'resultado' : undefined)}
      {x && (
        <>
          {id !== 'ci' && <p className="mini">{t('integ.quem_abre', { quem: t(['decisions', 'release'].includes(id) ? 'integ.todos' : 'integ.admins') })}</p>}
          {id === 'ci' && ci.data?.ligada && (
            <p className="mini">{t('integ.ci.conta', { quem: ci.data.quem ?? '', n: ci.data.cartoes ?? 0 })}</p>
          )}
          <p className="mini">{t(ligada ? 'integ.efeito_ligada' : 'integ.efeito_desligada', { nome })}</p>
          <div className="ng-integ-acoes">
            {ligada && (
              <a className="btn sm" href={destino(x)}>
                {t('integ.abrir', { nome })}
              </a>
            )}
            {!ligada ? (
              <button type="button" className="btn sm" disabled={mudar.isPending} onClick={() => mudar.mutate({ ligar: true })}>
                {t('integ.ligar')}
              </button>
            ) : certeza ? (
              <>
                <button type="button" className="btn sm ghost" disabled={mudar.isPending} onClick={() => mudar.mutate({ ligar: false })}>
                  {t('integ.desligar_mesmo')}
                </button>
                <button type="button" className="link" onClick={() => setCerteza(false)}>
                  {t('comum.cancelar')}
                </button>
              </>
            ) : (
              <button type="button" className="btn sm ghost" onClick={() => setCerteza(true)}>
                {t('integ.desligar')}
              </button>
            )}
          </div>
        </>
      )}
    </div>
  )
}
