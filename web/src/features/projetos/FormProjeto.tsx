/** Criar ou editar um projeto do produto. */

import { useState } from 'react'
import { useMutation, useQueryClient } from '@tanstack/react-query'
import { Aviso } from '@pampufa/ui'

import { exemploDeChave, useNagare } from '../../app/contexto'
import { chaves, nagare } from '../../api/nagare'
import { SITUACOES_PROJETO, type Projeto, type SituacaoProjeto } from '../../api/tipos'
import { Janela } from '../../componentes/Sobreposicao'
import { Obrigatorio, conferirObrigatorios } from '../../componentes/Obrigatorio'
import { useDicaDoCampo } from '../../componentes/dicaDoCampo'
import { mensagemDeErro, useT } from '../../i18n'
import { usePortfolio, usePortfolioLigado } from '../portfolio/consultas'
import { OpcoesDeFase } from '../portfolio/partes'
import { passaDoLimite } from '../portfolio/regras'

export function FormProjeto({
  projeto,
  fechar,
  criado,
  nomeSugerido = '',
}: {
  projeto: Projeto | null
  fechar: () => void
  criado?: (projeto: Projeto) => void
  /** Do "+" ao lado da lista de projetos (09/11/2026): o que a pessoa tinha digitado no filtro. */
  nomeSugerido?: string
}) {
  const { t } = useT()
  const dicaChave = useDicaDoCampo(t('projeto.chave'), !projeto)
  const dicaCor = useDicaDoCampo(t('estrutura.cor'))
  const dicaMotivo = useDicaDoCampo(t('espera.motivo'))
  const produto = useNagare().produto
  const queryClient = useQueryClient()
  const [nome, setNome] = useState(projeto?.name ?? nomeSugerido.trim().slice(0, 200))
  const [chave, setChave] = useState(projeto?.key ?? '')
  const [cor, setCor] = useState(projeto?.color ?? '#24548f')
  const [situacao, setSituacao] = useState<SituacaoProjeto>(projeto?.status ?? 'active')
  // OH6 (NGK-245): por que o projeto parou; so existe com a situacao "Em espera".
  const [motivo, setMotivo] = useState(projeto?.on_hold_reason ?? '')
  const [descricao, setDescricao] = useState(projeto?.description ?? '')
  const [inicio, setInicio] = useState(projeto?.started_at?.slice(0, 10) ?? '')
  const [alvo, setAlvo] = useState(projeto?.target_date?.slice(0, 10) ?? '')
  // NGK-149: com o portfolio ligado a fase manda na situacao. O projeto novo nasce na primeira
  // fase, ou na escolhida; o que ja existe muda de fase na tela Portfolio.
  const porFase = usePortfolioLigado() && !projeto?.managed_elsewhere
  const portfolio = usePortfolio()
  const [faseId, setFaseId] = useState('')
  const [motivoDaFase, setMotivoDaFase] = useState('')
  const fases = (portfolio.data?.phases ?? []).filter((f) => f.status !== 'closed')
  const fase = fases.find((f) => f.id === faseId) ?? fases[0]
  const acima = porFase && !projeto && fase !== undefined && passaDoLimite(fase)
  const bloqueado = acima && portfolio.data?.limit_policy === 'block'
  const gravar = useMutation({
    mutationFn: () => {
      const corpo = {
        name: nome.trim(),
        color: cor,
        ...(porFase
          ? projeto
            ? {}
            : { phase_id: fase?.id, phase_reason: motivoDaFase.trim() || null }
          : { status: situacao, ...(situacao === 'on_hold' ? { on_hold_reason: motivo.trim() || null } : {}) }),
        description: descricao.trim() || null,
        started_at: inicio || null,
        target_date: alvo || null,
      }
      return projeto
        ? nagare<Projeto>(produto, `/projects/${projeto.id}`, { metodo: 'PATCH', corpo })
        : nagare<Projeto>(produto, '/projects', { metodo: 'POST', corpo: { ...corpo, key: chave.trim().toUpperCase() } })
    },
    onSuccess: (salvo) => {
      if (porFase) void queryClient.invalidateQueries({ queryKey: ['nagare', produto, 'portfolio'] })
      void queryClient.invalidateQueries({ queryKey: chaves.projetos(produto) })
      void queryClient.invalidateQueries({ queryKey: chaves.projeto(produto, salvo.id) })
      criado?.(salvo)
      fechar()
    },
  })
  const valido = nome.trim() && (projeto || /^[A-Z0-9]{2,8}$/.test(chave.trim().toUpperCase()))

  return (
    <Janela
      titulo={projeto ? t('projetos.editar', { chave: projeto.key }) : t('projetos.novo')}
      fechar={fechar}
      rodape={
        <>
          <button className="btn" type="submit" form="form-projeto" disabled={gravar.isPending || bloqueado || (porFase && !portfolio.data)}>
            {t('comum.salvar')}
          </button>
          <button className="btn ghost" type="button" onClick={fechar}>
            {t('comum.cancelar')}
          </button>
        </>
      }
    >
      <form
        id="form-projeto"
        noValidate
        onSubmit={(e) => {
          e.preventDefault()
          if (conferirObrigatorios(e.currentTarget) && valido) gravar.mutate()
        }}
      >
        <label className="campo">
          <span>
            {t('projeto.nome')}
            <Obrigatorio />
          </span>
          <input value={nome} maxLength={200} autoFocus required onChange={(e) => setNome(e.target.value)} />
        </label>
        <div className="ng-linha-campos">
          <label className="campo">
            <span>
              {t('projeto.chave')}
              {!projeto && <Obrigatorio />}
            </span>
            <input
              {...dicaChave.campo}
              value={chave}
              maxLength={8}
              disabled={Boolean(projeto)}
              required
              pattern="[A-Za-z0-9]{2,8}"
              onChange={(e) => setChave(e.target.value.toUpperCase())}
            />
            {!projeto && (
              <small className="mini" {...dicaChave.dica}>
                {t('projeto.chave_dica', { exemplo: exemploDeChave(produto) })}
              </small>
            )}
          </label>
          {porFase ? (
            !projeto && (
              <label className="campo">
                <span>{t('portfolio.fase')}</span>
                <select value={fase?.id ?? ''} onChange={(e) => setFaseId(e.target.value)}>
                  <OpcoesDeFase fases={fases} />
                </select>
              </label>
            )
          ) : (
            <label className="campo">
              <span>{t('projeto.situacao')}</span>
              <select value={situacao} onChange={(e) => setSituacao(e.target.value as SituacaoProjeto)}>
                {SITUACOES_PROJETO.map((s) => (
                  <option key={s} value={s}>
                    {t(`projeto.situacao.${s}`)}
                  </option>
                ))}
              </select>
            </label>
          )}
          <label className="campo">
            <span>{t('estrutura.cor')}</span>
            <input type="color" {...dicaCor.campo} value={cor} onChange={(e) => setCor(e.target.value)} />
            <small className="mini" {...dicaCor.dica}>
              {t('projeto.cor_dica')}
            </small>
          </label>
        </div>
        {porFase && projeto && <p className="mini">{t('portfolio.fase_muda')}</p>}
        {acima && fase && (
          <>
            <Aviso tipo={bloqueado ? 'erro' : 'alerta'}>
              {t(bloqueado ? 'portfolio.porque.bloqueado' : 'portfolio.porque.limite', {
                fase: fase.label,
                n: fase.count,
                limite: fase.limit_max ?? 0,
              })}
            </Aviso>
            {!bloqueado && (
              <label className="campo">
                <span>
                  {t('portfolio.motivo')}
                  <Obrigatorio />
                </span>
                <input value={motivoDaFase} maxLength={500} required pattern=".*\S.*" onChange={(e) => setMotivoDaFase(e.target.value)} />
              </label>
            )}
          </>
        )}
        {!porFase && situacao === 'on_hold' && (
          <label className="campo">
            <span>{t('espera.motivo')}</span>
            <input {...dicaMotivo.campo} value={motivo} maxLength={300} onChange={(e) => setMotivo(e.target.value)} />
            <small className="mini" {...dicaMotivo.dica}>
              {t('espera.motivo_dica')}
            </small>
          </label>
        )}
        <label className="campo">
          <span>{t('cartao.campo.descricao')}</span>
          <textarea rows={3} value={descricao} onChange={(e) => setDescricao(e.target.value)} />
        </label>
        <div className="ng-linha-campos">
          <label className="campo">
            <span>{t('projeto.inicio')}</span>
            <input type="date" value={inicio} onChange={(e) => setInicio(e.target.value)} />
          </label>
          <label className="campo">
            <span>{t('projeto.alvo')}</span>
            <input type="date" value={alvo} onChange={(e) => setAlvo(e.target.value)} />
          </label>
        </div>
      </form>
      {gravar.isError && <Aviso tipo="erro">{mensagemDeErro(gravar.error, t)}</Aviso>}
    </Janela>
  )
}
