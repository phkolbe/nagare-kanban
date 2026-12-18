import { useState } from 'react'
import { Navigate, Outlet, Route, Routes, useParams } from 'react-router-dom'
import { EmConstrucao, PRODUTO_PAMPUFA, RotaDeProduto, useAuth, useProduto } from '@pampufa/ui'

import { ProvedorNagare } from './app/contexto'
import { TelaConsolidado, TelaMetricas, TelaProjeto, TelaProjetos, TelaRegras, TelaSemCartao } from './app/telasSobDemanda'
import { AjudaDeAtalhos, useAtalhos } from './componentes/Atalhos'
import { Esperando } from './componentes/Esperando'
import { ProvedorAvisos } from './componentes/Avisos'
import { DicaDeSiglas } from './componentes/DicaDeSiglas'
import { NaoEncontrada } from './componentes/NaoEncontrada'
import { PaginaCartao } from './features/cartao/PaginaCartao'
import { TelaQuadro } from './features/quadro/TelaQuadro'
import { ProvedorIdioma } from './i18n'

/**
 * Telas React do Nagare Kanban no modulo Tarefas (NG7, N2): `/grupo-sr/<produto>/tarefas/...`.
 * O Nagare e um sistema a parte, so por API (NG1); o menu, o sino e o login sao da plataforma.
 * Simulador e administracao sao so do Nagare sozinho (decisao de 17/10/2026).
 */
export function AppPlataforma() {
  const { estado } = useAuth()
  // Sem sessao o ProvedorAuth ja mandou para /grupo-sr/entrar.
  if (estado.situacao !== 'autenticado') return <Esperando idioma="pt-BR" />
  return (
    <Routes>
      <Route path="/:produto" element={<RotaDeProduto sistema="nagare" />}>
        <Route element={<ComIdioma />}>
          <Route index element={<Navigate to="tarefas" replace />} />
          <Route path="tarefas" element={<InicioDasTarefas />} />
          <Route path="tarefas/quadro" element={<TelaQuadro />} />
          <Route path="tarefas/quadro/:quadroId" element={<TelaQuadro />} />
          <Route path="tarefas/projetos" element={<TelaProjetos />} />
          <Route path="tarefas/projetos/:projetoId" element={<TelaProjeto />} />
          <Route path="tarefas/metricas" element={<TelaMetricas />} />
          <Route path="tarefas/metricas/:quadroId" element={<TelaMetricas />} />
          <Route path="tarefas/regras" element={<TelaRegras />} />
          <Route path="tarefas/sem-cartao" element={<TelaSemCartao />} />
          <Route path="tarefas/sem-cartao/:quadroId" element={<TelaSemCartao />} />
          {/* A pagina do cartao pela chave (24/11/2026): /grupo-sr/sr-adv/tarefas/cartao/SRADV-101. */}
          <Route path="tarefas/cartao/:chave" element={<PaginaCartao />} />
          <Route path="tarefas/*" element={<NaoEncontrada />} />
          <Route path="*" element={<EmConstrucao />} />
        </Route>
      </Route>
    </Routes>
  )
}

function ComIdioma() {
  const produto = useProduto()
  return (
    <ProvedorNagare modo="plataforma" produto={produto.id} nomeProduto={produto.nome}>
      <ProvedorIdioma>
        <ProvedorAvisos>
          <ComAtalhos />
          <DicaDeSiglas />
        </ProvedorAvisos>
      </ProvedorIdioma>
    </ProvedorNagare>
  )
}

function ComAtalhos() {
  const [ajuda, setAjuda] = useState(false)
  useAtalhos({ abrirAjuda: () => setAjuda(true) })
  return (
    <>
      <Outlet />
      {ajuda && <AjudaDeAtalhos fechar={() => setAjuda(false)} />}
    </>
  )
}

/** Na Pampufa, a visao consolidada da PO; num produto, o quadro dele. */
function InicioDasTarefas() {
  const { produto } = useParams()
  if (produto === PRODUTO_PAMPUFA) return <TelaConsolidado />
  return <Navigate to="quadro" replace />
}
