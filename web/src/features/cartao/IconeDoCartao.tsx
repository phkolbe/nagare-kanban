/**
 * Os icones do topo do cartao (NGK-210, decisoes-nagare §31, CB1 e CB2): as acoes com icone e
 * texto e os links so com icone. Mesma grade (20) e traco (1.6) do Icone do @pampufa/ui, que nao
 * tem lapis, lixeira nem link; o envelope e a caixa repetem os dele.
 */
export const CAMINHOS_DO_CARTAO = {
  mover: 'M3.5 10h13M12 5.5l4.5 4.5-4.5 4.5',
  editar: 'M3.5 16.5l.8-3.6 8.9-8.9a1.6 1.6 0 0 1 2.3 0l.5.5a1.6 1.6 0 0 1 0 2.3l-8.9 8.9zM11.7 5.5l2.8 2.8',
  arquivar: 'M2.5 4h15v3.5h-15zM4 7.5V16h12V7.5M8 11h4',
  descartar: 'M3.5 5.5h13M8 5.5v-2h4v2M5 5.5l.8 11h8.4l.8-11M8.5 8.5v5M11.5 8.5v5',
  abortar: 'M10 17.5a7.5 7.5 0 1 0 0-15 7.5 7.5 0 0 0 0 15zM4.7 4.7l10.6 10.6',
  envelope: 'M2.5 5h15v10h-15zM2.5 5.5 10 11l7.5-5.5',
  abrir: 'M11.5 3.5h5v5M16.5 3.5 9.5 10.5M15 11.5V16a.5.5 0 0 1-.5.5h-10A.5.5 0 0 1 4 16V6a.5.5 0 0 1 .5-.5H9',
  link: 'M8.5 11.5a3.5 3.5 0 0 0 5 0L16 9a3.5 3.5 0 0 0-5-5l-1 1M11.5 8.5a3.5 3.5 0 0 0-5 0L4 11a3.5 3.5 0 0 0 5 5l1-1',
} as const

export type NomeIconeDoCartao = keyof typeof CAMINHOS_DO_CARTAO

export function IconeDoCartao({ nome, tamanho = 15 }: { nome: NomeIconeDoCartao; tamanho?: number }) {
  return (
    <svg
      className="ng-icone-cartao"
      width={tamanho}
      height={tamanho}
      viewBox="0 0 20 20"
      fill="none"
      stroke="currentColor"
      strokeWidth={1.6}
      strokeLinecap="round"
      strokeLinejoin="round"
      aria-hidden="true"
      focusable="false"
    >
      <path d={CAMINHOS_DO_CARTAO[nome]} />
    </svg>
  )
}
