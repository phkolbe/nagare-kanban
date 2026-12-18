/**
 * Admin › IA › MCP remoto (NGK-188): a chave (nasce desligada), o endereco para colar no Claude
 * e os acessos dados, com "Revogar". So no Nagare sozinho e com a flag `mcp_server`.
 */

import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { Aviso, Tag } from '@pampufa/ui'

import { PRODUTO_SOZINHO, useNagare } from '../../app/contexto'
import { nagare } from '../../api/nagare'
import { useAvisos } from '../../componentes/Avisos'
import { copiar } from '../../componentes/copiar'
import { mensagemDeErro, useT } from '../../i18n'

interface Acesso {
  id: string
  client_name: string
  user_id: string
  user_name: string
  user_email: string
  created_at: string
  last_used_at: string | null
}

interface EstadoMcp {
  enabled: boolean
  flag: boolean
  url: string
  grants: Acesso[]
}

export function McpRemoto() {
  const { t, eu, dataHora } = useT()
  const { produto } = useNagare()
  const avisar = useAvisos()
  const cliente = useQueryClient()
  const chave = ['nagare', produto, 'mcp-remoto'] as const
  const aparece = produto === PRODUTO_SOZINHO && eu?.flags.mcp_server === true
  const consulta = useQuery({
    queryKey: chave,
    queryFn: () => nagare<EstadoMcp>(produto, '/mcp-remote'),
    enabled: aparece,
  })
  const trocar = useMutation({
    mutationFn: (ligado: boolean) => nagare<EstadoMcp>(produto, '/mcp-remote', { metodo: 'PUT', corpo: { enabled: ligado } }),
    onSuccess: (dados) => cliente.setQueryData(chave, dados),
    onError: (erro) => avisar(mensagemDeErro(erro, t), 'erro'),
  })
  const revogar = useMutation({
    mutationFn: (id: string) => nagare<EstadoMcp>(produto, `/mcp-remote/grants/${id}`, { metodo: 'DELETE' }),
    onSuccess: (dados) => {
      cliente.setQueryData(chave, dados)
      avisar(t('mcp.revogado'), 'ok')
    },
    onError: (erro) => avisar(mensagemDeErro(erro, t), 'erro'),
  })
  if (!aparece || !consulta.data) return null
  const e = consulta.data
  return (
    <section className="card" aria-labelledby="mcp-remoto-titulo">
      <h3 id="mcp-remoto-titulo">{t('mcp.titulo')}</h3>
      <p className="mini">{t('mcp.intro')}</p>
      <label className="ng-check">
        <input type="checkbox" checked={e.enabled} disabled={trocar.isPending} onChange={(ev) => trocar.mutate(ev.target.checked)} />
        {t('mcp.ligar')}
      </label>
      {e.enabled && (
        <>
          <div className="ng-ia-acoes">
            <code className="ng-mcp-url">{e.url}</code>
            <button
              type="button"
              className="btn sm ghost"
              onClick={() => void copiar(e.url).then((ok) => avisar(ok ? t('mcp.copiado') : t('mcp.nao_copiou'), ok ? 'ok' : 'erro'))}
            >
              {t('mcp.copiar')}
            </button>
          </div>
          <p className="mini">{t('mcp.como')}</p>
        </>
      )}
      {trocar.isError && <Aviso tipo="erro">{mensagemDeErro(trocar.error, t)}</Aviso>}
      <h4>{t('mcp.acessos')}</h4>
      {e.grants.length === 0 ? (
        <p className="mini">{t('mcp.sem_acessos')}</p>
      ) : (
        <div className="tabela-rolagem">
        <table className="ng-tabela">
          <thead>
            <tr>
              <th>{t('mcp.aplicativo')}</th>
              <th>{t('mcp.pessoa')}</th>
              <th>{t('mcp.desde')}</th>
              <th>{t('mcp.ultimo_uso')}</th>
              <th>
                <span className="visualmente-oculto">{t('mcp.revogar')}</span>
              </th>
            </tr>
          </thead>
          <tbody>
            {e.grants.map((g) => (
              <tr key={g.id}>
                <td>
                  <Tag cor="azul">{g.client_name}</Tag>
                </td>
                <td>
                  {g.user_name} <span className="mini">{g.user_email}</span>
                </td>
                <td>{dataHora(g.created_at)}</td>
                <td>{g.last_used_at ? dataHora(g.last_used_at) : '—'}</td>
                <td>
                  <button type="button" className="btn sm ghost" disabled={revogar.isPending} onClick={() => revogar.mutate(g.id)}>
                    {t('mcp.revogar')}
                  </button>
                </td>
              </tr>
            ))}
          </tbody>
        </table>
        </div>
      )}
    </section>
  )
}
