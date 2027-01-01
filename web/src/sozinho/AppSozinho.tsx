/**
 * O Nagare fora da plataforma (decisao de 17/10/2026, N3): login local, shell proprio, produto
 * `nagare`, ingles por padrao. As telas sao as mesmas da plataforma, mais a administracao.
 * Quem pode tambem abre os produtos da Pampufa pelo seletor do trilho (18/10/2026).
 */

import { useEffect, type ReactNode } from 'react'
import { Navigate, Route, Routes, useLocation, useNavigate } from 'react-router-dom'

import { caminhoEmIngles, ProvedorNagare } from '../app/contexto'
import {
  PaginaDoCliente,
  TelaAdmin,
  TelaAgendamentos,
  TelaEmitidos,
  TelaMetricas,
  TelaPortfolio,
  TelaProjeto,
  TelaProjetos,
  TelaRelatorios,
  TelaSemCartao,
  TelaSimulador,
} from '../app/telasSobDemanda'
import { ProvedorAvisos } from '../componentes/Avisos'
import { DicaDeSiglas } from '../componentes/DicaDeSiglas'
import { Esperando } from '../componentes/Esperando'
import { NaoEncontrada } from '../componentes/NaoEncontrada'
import { PaginaCartao, PaginaCartaoDoProduto } from '../features/cartao/PaginaCartao'
import { TelaQuadro } from '../features/quadro/TelaQuadro'
import { ProvedorIdioma } from '../i18n'
import { rotaDoLinkAntigo } from './linksAntigos'
import { ProvedorProdutoSozinho, useProdutoSozinho } from './produto'
import { ProvedorSessao, useSessao } from './sessao'
import { ShellSozinho } from './Shell'
import { TelaEntrar, TelaSemConexao } from './TelaEntrar'

export function AppSozinho() {
  return (
    <Routes>
      {/* A pagina do cliente de um relatorio emitido (Reports, onda 2): sem login e sem menu. */}
      <Route path="/r/:token" element={<PaginaDoCliente />} />
      <Route path="*" element={<AppComSessao />} />
    </Routes>
  )
}

function AppComSessao() {
  return (
    <ProvedorSessao>
      <ProvedorProdutoSozinho>
        <NagareDoProduto>
          <LinksAntigos />
          <Rotas />
        </NagareDoProduto>
      </ProvedorProdutoSozinho>
    </ProvedorSessao>
  )
}

/** As telas trabalham no produto escolhido no seletor do trilho. */
function NagareDoProduto({ children }: { children: ReactNode }) {
  const { produto } = useProdutoSozinho()
  return (
    <ProvedorNagare modo="sozinho" produto={produto} nomeProduto="Nagare">
      {children}
    </ProvedorNagare>
  )
}

/** Os links da tela antiga (`#/board/<id>`) continuam abrindo a tela certa. */
function LinksAntigos() {
  const navegar = useNavigate()
  useEffect(() => {
    const destino = rotaDoLinkAntigo(window.location.hash)
    if (destino) navegar(destino, { replace: true })
  }, [navegar])
  return null
}

function Rotas() {
  const { estado } = useSessao()
  const local = useLocation()
  if (estado.situacao === 'carregando') return <Esperando />
  if (estado.situacao === 'sem_conexao') return <TelaSemConexao />
  if (estado.situacao === 'anonimo') {
    return (
      <Routes>
        <Route path="/sign-in" element={<TelaEntrar />} />
        <Route path="*" element={<Navigate to="/sign-in" replace state={{ de: local.pathname + local.search }} />} />
      </Routes>
    )
  }
  return (
    <ProvedorIdioma>
      <ProvedorAvisos>
        <Routes>
          <Route path="/sign-in" element={<Navigate to="/board" replace />} />
          <Route element={<ShellSozinho />}>
            <Route index element={<Navigate to="board" replace />} />
            <Route path="board" element={<TelaQuadro />} />
            <Route path="board/:quadroId" element={<TelaQuadro />} />
            <Route path="projects" element={<TelaProjetos />} />
            <Route path="projects/:projetoId" element={<TelaProjeto />} />
            {/* NGK-149: o portfolio, so com a flag ligada. */}
            <Route path="portfolio" element={<TelaPortfolio />} />
            <Route path="portfolio/waiting" element={<TelaPortfolio fila />} />
            <Route path="metrics" element={<TelaMetricas />} />
            <Route path="metrics/:quadroId" element={<TelaMetricas />} />
            <Route path="reports" element={<TelaRelatorios />} />
            <Route path="reports/issued" element={<TelaEmitidos />} />
            <Route path="reports/issued/:emitidoId" element={<TelaEmitidos />} />
            <Route path="reports/schedules" element={<TelaAgendamentos />} />
            <Route path="reports/:modelo" element={<TelaRelatorios />} />
            <Route path="simulator" element={<TelaSimulador />} />
            <Route path="simulator/:quadroId" element={<TelaSimulador />} />
            {/* F2 DevOps (NGK-134): a caixa Sem cartao do quadro. */}
            <Route path="no-card" element={<TelaSemCartao />} />
            <Route path="no-card/:quadroId" element={<TelaSemCartao />} />
            <Route path="admin" element={<Navigate to="users" replace />} />
            <Route path="admin/:aba" element={<TelaAdmin />} />
            {/* A pagina do cartao pela chave (24/11/2026); com o produto da Pampufa na frente. */}
            <Route path="card/:chave" element={<PaginaCartao />} />
            <Route path=":produto/card/:chave" element={<CartaoDoProduto />} />
            {/* Os nomes em portugues de antes de 19/10/2026 levam ao nome novo. */}
            {['quadro', 'projetos', 'metricas', 'relatorios', 'simulador', 'entrar', 'cartao'].map((antigo) => (
              <Route key={antigo} path={`${antigo}/*`} element={<RotaAntiga />} />
            ))}
            <Route path="*" element={<NaoEncontrada />} />
          </Route>
        </Routes>
        <DicaDeSiglas />
      </ProvedorAvisos>
    </ProvedorIdioma>
  )
}

/** `/nagare/kanban/sr-adv/card/SRADV-101`: abre o cartao no produto do endereco. */
function CartaoDoProduto() {
  const { produto, trocar } = useProdutoSozinho()
  return <PaginaCartaoDoProduto produtoAtual={produto} trocar={trocar} />
}

/** Um endereco com o nome antigo (`/nagare/kanban/quadro/1`) vai para o novo (`/nagare/kanban/board/1`). */
function RotaAntiga() {
  const local = useLocation()
  return <Navigate to={`${caminhoEmIngles(local.pathname)}${local.search}${local.hash}`} replace />
}
