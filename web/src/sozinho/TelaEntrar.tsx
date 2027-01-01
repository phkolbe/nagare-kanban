/** Entrada do Nagare fora da plataforma (login local), como a tela antiga. */

import { useEffect, useState, type ReactNode } from 'react'
import { useLocation, useNavigate } from 'react-router-dom'
import { ErroApi } from '@pampufa/ui'

import { servidorResponde } from '../api/sessaoLocal'
import { marcarLinguaDaPagina } from '../componentes/linguaDaPagina'
import type { Idioma } from '../api/tipos'
import { traducao } from '../i18n/texto'
import { apagarMarca, marcaGuardada, passoDaFalha, recarregarComMarca, type MotivoDaRecarga } from './conexao'
import { CHAVE_VOLTA, useSessao } from './sessao'
import { vaiAoInicio } from './suite'

export const CHAVE_IDIOMA = 'nagare.idioma'

/** A ultima lingua escolhida neste navegador; sem escolha, o ingles do Nagare sozinho. */
export function idiomaGuardado(): Idioma {
  try {
    return window.localStorage.getItem(CHAVE_IDIOMA) === 'pt-BR' ? 'pt-BR' : 'en'
  } catch {
    return 'en'
  }
}

/** "Recarregar" (NGK-131): renova a marca, para a tela saber depois que veio de uma recarga. */
function recarregar(motivo: MotivoDaRecarga, email?: string) {
  if (!recarregarComMarca(motivo, email)) window.location.reload()
}

/**
 * Conexao na entrada (NGK-131): `testando` logo depois da recarga automatica; `voltou` quando o
 * servidor respondeu (a senha se perdeu na recarga); `falhou` com o botao "Recarregar".
 */
type Conexao = 'testando' | 'voltou' | 'falhou' | null

export function TelaEntrar() {
  const { entrar } = useSessao()
  const navegar = useNavigate()
  const [ia] = useState((useLocation().state as { de?: string } | null)?.de ?? null)
  const { t } = traducao(idiomaGuardado())
  // A pagina acabou de se recarregar sozinha por uma falha no login? O e-mail volta; a senha, nao.
  const [recarga] = useState(() => {
    const marca = marcaGuardada()
    return marca?.motivo === 'entrar' ? marca : null
  })
  const [email, setEmail] = useState(recarga?.email ?? 'nagare.master@grupo-sr.com.br')
  const [senha, setSenha] = useState('')
  const [erro, setErro] = useState<string | null>(null)
  const [conexao, setConexao] = useState<Conexao>(recarga ? 'testando' : null)
  const [enviando, setEnviando] = useState(false)

  useEffect(() => {
    if (!recarga) return
    let viva = true
    void servidorResponde().then((responde) => {
      if (viva) setConexao(responde ? 'voltou' : 'falhou')
    })
    return () => {
      viva = false
    }
  }, [recarga])

  const enviar = async () => {
    if (!email.trim() || !senha) return setErro(t('entrar.vazio'))
    setEnviando(true)
    setErro(null)
    setConexao(null)
    // Para onde a pessoa ia: a tela em que a sessao venceu, ou o link que ela abriu sem estar logada.
    let volta = ia
    try {
      volta = window.sessionStorage.getItem(CHAVE_VOLTA) ?? ia
    } catch {
      /* sem armazenamento */
    }
    try {
      await entrar(email.trim(), senha, vaiAoInicio(volta))
      apagarMarca()
      try {
        window.sessionStorage.removeItem(CHAVE_VOLTA)
      } catch {
        /* sem armazenamento */
      }
      navegar(volta?.startsWith('/') && !volta.startsWith('//') ? volta : '/board', { replace: true })
    } catch (e) {
      const passo = passoDaFalha(e, marcaGuardada())
      // Primeira falha sem resposta do servidor: recarrega uma vez, sozinha (fica "enviando").
      if (passo === 'recarregar' && recarregarComMarca('entrar', email.trim())) return
      if (passo !== null) setConexao('falhou')
      else if (e instanceof ErroApi && e.status === 401) setErro(t('entrar.invalido'))
      else if (e instanceof ErroApi && e.status === 429) setErro(t('entrar.bloqueado'))
      else if (e instanceof ErroApi) setErro(e.message)
      setEnviando(false)
    }
  }

  return (
    <CartaoDeEntrada subtitulo={t('entrar.subtitulo')}>
      <form
        onSubmit={(e) => {
          e.preventDefault()
          void enviar()
        }}
      >
        <label className="campo">
          <span>{t('entrar.email')}</span>
          <input type="email" autoComplete="username" value={email} onChange={(e) => setEmail(e.target.value)} />
        </label>
        <label className="campo">
          <span>{t('entrar.senha')}</span>
          <input
            type="password"
            autoComplete="current-password"
            autoFocus
            value={senha}
            onChange={(e) => setSenha(e.target.value)}
          />
        </label>
        {erro && (
          <p className="erro-campo" role="alert">
            {erro}
          </p>
        )}
        {conexao === 'testando' && (
          <p className="mini ng-conexao" role="status">
            {t('entrar.testando')}
          </p>
        )}
        {conexao === 'voltou' && (
          <p className="mini ng-conexao" role="status">
            {t('entrar.conexao_voltou')}
          </p>
        )}
        {conexao === 'falhou' && (
          <SemConexao texto={t('entrar.sem_conexao')} rotulo={t('entrar.recarregar')} aoRecarregar={() => recarregar('entrar', email.trim())} />
        )}
        <button className="btn" type="submit" disabled={enviando}>
          {t('entrar.botao')}
        </button>
        <p className="mini ng-dica-demo">{t('entrar.demo')}</p>
      </form>
    </CartaoDeEntrada>
  )
}

/**
 * Quem ja estava logado e o servidor nao respondeu nem depois da recarga automatica (NGK-131): a
 * sessao continua guardada; "Recarregar" tenta de novo.
 */
export function TelaSemConexao() {
  const { t } = traducao(idiomaGuardado())
  return (
    <CartaoDeEntrada subtitulo={t('entrar.subtitulo')}>
      <SemConexao texto={t('sessao.sem_conexao')} rotulo={t('entrar.recarregar')} aoRecarregar={() => recarregar('sessao')} />
    </CartaoDeEntrada>
  )
}

function CartaoDeEntrada({ subtitulo, children }: { subtitulo: string; children: ReactNode }) {
  useEffect(() => marcarLinguaDaPagina(idiomaGuardado()), [])
  // `role="main"` e o `id` sao o alvo do "Pular para o conteudo" do index.html (NGK-168).
  return (
    <div className="tela-login ng-entrar" role="main" id="conteudo">
      <div className="card">
        <div className="ng-marca">
          <span className="ng-marca-glifo" aria-hidden="true">
            流
          </span>
          <div>
            <h1>Nagare</h1>
            <p className="mini">{subtitulo}</p>
          </div>
        </div>
        {children}
      </div>
    </div>
  )
}

function SemConexao({ texto, rotulo, aoRecarregar }: { texto: string; rotulo: string; aoRecarregar: () => void }) {
  return (
    <div className="ng-sem-conexao" role="alert">
      <p className="erro-campo">{texto}</p>
      <button className="btn sec" type="button" onClick={aoRecarregar}>
        {rotulo}
      </button>
    </div>
  )
}
