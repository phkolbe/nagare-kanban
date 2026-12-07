import { StrictMode } from 'react'
import { createRoot } from 'react-dom/client'
import { BrowserRouter } from 'react-router-dom'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { ErroApi } from '@pampufa/ui'

import { BASE_SOZINHO } from './app/contexto'
import { AppSozinho } from './sozinho/AppSozinho'
import { aplicarTema, temaGuardado } from './sozinho/tema'

/**
 * As mesmas regras do `criarQueryClient` do @pampufa/ui, aqui para o bloco do Nagare sozinho nao puxar o modulo da
 * montagem da Pampufa, que traz a telemetria do navegador (NGK-127).
 */
function criarQueryClient(): QueryClient {
  return new QueryClient({
    defaultOptions: {
      queries: {
        staleTime: 15_000,
        // Erro 4xx e resposta definitiva (permissao, validacao): nao insistir.
        retry: (tentativas, erro) => !(erro instanceof ErroApi && erro.status < 500) && tentativas < 2,
        refetchOnWindowFocus: false,
      },
    },
  })
}

/** O Nagare fora da Pampufa: o proprio roteador, a sessao local e o tema (N3). */
export function montarSozinho() {
  aplicarTema(temaGuardado())
  createRoot(document.getElementById('root')!).render(
    <StrictMode>
      <QueryClientProvider client={criarQueryClient()}>
        <BrowserRouter basename={BASE_SOZINHO || '/'}>
          <AppSozinho />
        </BrowserRouter>
      </QueryClientProvider>
    </StrictMode>,
  )
}
