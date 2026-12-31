/** Os desenhos dos Nagares, aprovados com o plano da suite (SU44): fundo, traco branco e traco dourado. */

const MARCAS: Record<string, [string, string, string]> = {
  ci: ['#0a5a65', 'M32 9a9 9 0 0 0-11 11L8.500 32.500a4.500 4.500 0 0 0 6.500 6.500L27 27a9 9 0 0 0 11-11l-5.500 5-5.500-5.500z', 'M36 31l5 3v5.500l-5 3-5-3V34z'],
  decisions: ['#12314c', 'M24 7v34M24 24H13l-5 4.500 5 4.500h11', 'M24 11h11l5 4.500-5 4.500H24'],
  passwords: ['#4a3a63', 'M22 27a8 8 0 1 1 3-3l12 12v4h-5v-4h-4v-4h-3z', 'M16 19h.01'],
  requests: ['#12314c', 'M8 14h32M12 14v26M36 14v26M18 33h12', 'M24 20.5a2.500 2.500 0 1 0 .01 0M24 26v7'],
  knowledge: ['#12314c', 'M8 13l11-4 10 4 11-4v26l-11 4-10-4-11 4zM19 9v26M29 13v26', 'M12 30c4-7 8 1 12-5s7-3 11-8'],
  scenarios: ['#0a5a65', 'M17 11h-6v29h26V11h-6M17 7h14v8H17zM26 24h6M26 33h6', 'M15 24l2.500 2.500 4-4.500M15 33l2.500 2.500 4-4.500'],
  git: ['#0a5a65', 'M24 6v36M6 24h36', 'M12 16.500a4.500 4.500 0 1 1 9 0 4.500 4.500 0 1 1-9 0M27 16.500a4.500 4.500 0 1 1 9 0 4.500 4.500 0 1 1-9 0M12 31.500a4.500 4.500 0 1 1 9 0 4.500 4.500 0 1 1-9 0M27 31.500a4.500 4.500 0 1 1 9 0 4.500 4.500 0 1 1-9 0'],
  quality: ['#0a5a65', 'M13 34V25l4-9h14l4 9v9zM13 25h22M18 29.500h.01M30 29.500h.01', 'M7 14V7h7M34 7h7v7M41 34v7h-7M14 41H7v-7'],
  review: ['#0a5a65', 'M9 20.500a11.500 11.500 0 1 0 23 0 11.500 11.500 0 1 0-23 0M29 29l11 11', 'M15.500 20.500l3.500 3.500 6.500-7'],
  artifacts: ['#0a5a65', 'M7 40V19l17-10 17 10v21', 'M15 40V31h9v9zM24 40V31h9v9zM19.500 31v-8.500h9V31z'],
  release: ['#0a5a65', 'M12 40V24M7 40h10M8.500 20.500a3.500 3.500 0 1 0 7 0 3.500 3.500 0 1 0-7 0', 'M16 19l25-8M24 16.500l2 5M32 14l2 5'],
  agents: ['#12314c', 'M7 34v-7l6-2 5-7h13l5 7 5 2v7zM18 25h18', 'M24 14v-2M17 10c4-5 10-5 14 0M15 34a3 3 0 1 0 .01 0M33 34a3 3 0 1 0 .01 0'],
  road: ['#1f2a37', 'M18 7L7 41M30 7l11 34', 'M24 8v5M24 19v7M24 32v9'],
}

export function MarcaDoNagare({ id, tamanho = 24 }: { id: string; tamanho?: number }) {
  const [fundo, traco, detalhe] = MARCAS[id]!
  return (
    <svg width={tamanho} height={tamanho} viewBox="0 0 48 48" fill="none" strokeWidth={3} strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
      <rect width="48" height="48" rx="11" fill={fundo} />
      <g transform="translate(4.8 4.8) scale(.8)">
        <path d={traco} stroke="#fff" />
        <path d={detalhe} stroke="#e0a83e" />
      </g>
    </svg>
  )
}
