import { defineConfig } from 'vite'
import react from '@vitejs/plugin-react'

// Telas do modulo Tarefas em /grupo-sr/_nagare/ (o Nagare as serve; o gateway roteia, NG7).
// Em `npm run dev`, a API (/nagare/kanban/api/v1) e a autenticacao (/api) vao para o gateway (:8080).
const GATEWAY = 'http://127.0.0.1:8080'

/** Telemetria do navegador do @pampufa/ui (Grafana Faro e OpenTelemetry): so a montagem da Pampufa usa. */
const TELEMETRIA = /node_modules\/(@grafana|@opentelemetry|ua-parser-js|web-vitals)\/|@pampufa\/ui\/ui\/src\/app\/(telemetria|montar)\./

/** Partes do build (NGK-127): bibliotecas que mudam pouco em blocos proprios, para o navegador guardar entre versoes. */
function bloco(id: string): string | undefined {
  const caminho = id.replace(/\\/g, '/')
  if (TELEMETRIA.test(caminho)) return 'telemetria'
  if (/node_modules\/(react|react-dom|scheduler|react-router|react-router-dom|@remix-run)\//.test(caminho)) return 'react'
  if (/node_modules\/@tanstack\//.test(caminho)) return 'react-query'
  if (/node_modules\/@dnd-kit\//.test(caminho)) return 'arrastar'
  // O resto do @pampufa/ui num bloco seu: senao o Rollup leva o que a montagem usa para o bloco da telemetria.
  if (/@pampufa\/ui\/ui\/src\//.test(caminho)) return 'pampufa-ui'
  // O nucleo das telas, comum aos dois modos: quadro, cartao, textos e componentes.
  if (/\/web\/src\/(api|componentes|i18n|features\/(quadro|cartao))\//.test(caminho)) return 'nucleo'
  return undefined
}

export default defineConfig({
  plugins: [react()],
  base: '/grupo-sr/_nagare/',
  resolve: {
    // @pampufa/ui pode vir de pasta local: uma copia so de cada biblioteca.
    dedupe: ['react', 'react-dom', 'react-router-dom', '@tanstack/react-query'],
  },
  build: {
    rollupOptions: {
      // O indice do @pampufa/ui reexporta a telemetria: sem efeito colateral declarado, o bloco do Nagare sozinho
      // nao a importa (ela so entra pelo bloco da montagem da Pampufa).
      treeshake: { moduleSideEffects: (id) => !TELEMETRIA.test(id.replace(/\\/g, '/')) },
      output: { manualChunks: bloco },
    },
  },
  server: {
    port: 5177,
    proxy: { '/api': { target: GATEWAY }, '/nagare': { target: GATEWAY } },
  },
})
