/**
 * As decisoes das telas do portfolio (NGK-149, decisoes-nagare §38), puras: quem manda e a API; aqui a
 * tela so antecipa o que ela vai pedir (o motivo, o limite) para perguntar antes de mandar.
 */

export type SituacaoDaFase = 'discovery' | 'active' | 'closed'
export type Fim = 'done' | 'cancelled'

export interface FaseDoPortfolio {
  id: string
  key: string
  /** Vazio: o nome de partida, traduzido (`label`). */
  name: string | null
  label: string
  status: SituacaoDaFase
  position: number
  limit_max: number | null
  is_commitment: boolean
  is_delivery: boolean
  /** Quantos ocupam vaga; quem esta em espera conta a parte. */
  count: number
  on_hold_count: number
  over: boolean
}

export interface ProjetoNoPortfolio {
  id: string
  key: string
  name: string
  color: string | null
  status: 'discovery' | 'active' | 'on_hold' | Fim
  owner_name: string | null
  phase_id: string | null
  phase_since: string | null
  phase_committed_at: string | null
  phase_delivered_at: string | null
  on_hold_since: string | null
  on_hold_reason: string | null
  started_at: string | null
  target_date: string | null
  created_at: string | null
  card_count: number
  in_flight_count: number
  delivered_count: number
  /** So em quem falta posicionar. */
  suggested_phase_id?: string | null
}

export interface Portfolio {
  phases: FaseDoPortfolio[]
  projects: ProjetoNoPortfolio[]
  to_place: ProjetoNoPortfolio[]
  limit_policy: 'signal' | 'block'
  can_edit: boolean
}

export interface MudancaDeFase {
  id: string
  kind: 'created' | 'positioned' | 'moved' | 'outcome' | 'hold' | 'resumed'
  from_phase_id: string | null
  to_phase_id: string | null
  from_phase: string | null
  to_phase: string | null
  status: string | null
  at: string
  recorded_at: string
  actor_name: string | null
  reason: string | null
  informed: boolean
  is_backward: boolean
  over_limit: boolean
}

export interface CartaoEmAndamento {
  id: string
  key: string
  title: string
  board_id: string
  board_name: string
  column_name: string
}

export interface HistoriaDoProjeto {
  project: ProjetoNoPortfolio
  phase: FaseDoPortfolio | null
  in_portfolio: boolean
  history: MudancaDeFase[]
  cards_in_progress: CartaoEmAndamento[]
}

export interface CartaoNaFila {
  card_id: string
  key: string
  title: string
  envelope_state: string | null
  assignee_id: string | null
  assignee_name: string | null
  board_id: string
  board_name: string
  column_name: string
  column_kind: string
  project: { id: string; key: string; name: string; color: string | null; on_hold: boolean } | null
  waiting_since: string
  in_waiting_column: boolean
  is_blocked: boolean
  blocked_reason: string | null
  cod_value: string | null
  cod_urgency: string | null
  cod_weekly: number | null
  /** Os cartões abertos que dependem deste. */
  dependents: { card_id: string; key: string; title: string; envelope_state: string | null }[]
}

/** O portfolio esta ligado para esta pessoa, neste produto? Sem a flag na resposta, nao. */
export function portfolioLigado(flags: Record<string, boolean> | null | undefined): boolean {
  return flags?.project_portfolio === true
}

export function projetosDaFase(projetos: ProjetoNoPortfolio[], faseId: string): ProjetoNoPortfolio[] {
  // Quem espera fica no fim: nao ocupa vaga. A ordem da API (mais tempo na fase primeiro) se mantem.
  const daFase = projetos.filter((p) => p.phase_id === faseId)
  return [...daFase.filter((p) => p.status !== 'on_hold'), ...daFase.filter((p) => p.status === 'on_hold')]
}

/** Mais um projeto nesta fase passa do limite? */
export function passaDoLimite(fase: Pick<FaseDoPortfolio, 'limit_max' | 'count'>): boolean {
  return fase.limit_max !== null && fase.count + 1 > fase.limit_max
}

export type Porque = 'fechar' | 'voltar' | 'limite'

/** Por que mover `projeto` para `destino` pede motivo (vazio: nao pede). */
export function motivosDoMovimento(origem: FaseDoPortfolio | null, destino: FaseDoPortfolio): Porque[] {
  const out: Porque[] = []
  if (destino.status === 'closed') out.push('fechar')
  if (origem && destino.position < origem.position) out.push('voltar')
  if (passaDoLimite(destino)) out.push('limite')
  return out
}

/** Dias inteiros entre dois instantes, pelo calendario de quem olha. */
export function diasDesde(instante: string, agora: Date = new Date()): number {
  const d = new Date(instante)
  const dia = (x: Date) => Date.UTC(x.getFullYear(), x.getMonth(), x.getDate())
  return Math.max(0, Math.round((dia(agora) - dia(d)) / 86_400_000))
}

/** As fases em que se pode informar uma data: da primeira ate a do projeto. */
export function fasesComData(fases: FaseDoPortfolio[], atualId: string): FaseDoPortfolio[] {
  const i = fases.findIndex((f) => f.id === atualId)
  const ate = fases.slice(0, i + 1)
  const atual = fases[i]
  // Um encerramento nao passa pelos outros encerramentos.
  return ate.filter((f) => f.status !== 'closed' || f.id === atual?.id)
}

/** A primeira data que anda para tras ou passa de hoje; `null` quando esta tudo certo. */
export function dataErrada(fases: FaseDoPortfolio[], datas: Record<string, string>, hoje: string): { fase: string; erro: 'futuro' | 'ordem' } | null {
  let anterior = ''
  for (const f of fases) {
    const dia = datas[f.id]
    if (!dia) continue
    if (dia > hoje) return { fase: f.id, erro: 'futuro' }
    if (anterior && dia < anterior) return { fase: f.id, erro: 'ordem' }
    anterior = dia
  }
  return null
}

/** As datas informadas que a historia guarda, por fase (para corrigir). */
export function datasInformadas(historia: MudancaDeFase[], dia: (instante: string) => string): Record<string, string> {
  const postas = historia.filter((h) => h.kind === 'positioned')
  const ultima = postas.reduce((m, h) => (h.recorded_at > m ? h.recorded_at : m), '')
  return Object.fromEntries(
    postas.filter((h) => h.recorded_at === ultima && h.informed && h.to_phase_id).map((h) => [h.to_phase_id!, dia(h.at)]),
  )
}

/** A fase em que a pessoa posicionou o projeto da ultima vez (`null`: nasceu no portfolio). */
export function fasePosicionada(historia: MudancaDeFase[]): string | null {
  // A historia vem da mais nova para a mais velha.
  return historia.find((h) => h.kind === 'positioned')?.to_phase_id ?? null
}

/** Uma fase no editor, antes de gravar (`id` vazio: nova). */
export interface FaseEditada {
  chave: string
  id: string | null
  nome: string
  /** O nome de partida, traduzido: mandar ele de volta nao e renomear. */
  padrao: string | null
  status: SituacaoDaFase
  limite: string
  compromisso: boolean
  entrega: boolean
  projetos: number
}

export function paraEditar(fases: FaseDoPortfolio[]): FaseEditada[] {
  return fases.map((f) => ({
    chave: f.id,
    id: f.id,
    nome: f.label,
    padrao: f.name === null ? f.label : null,
    status: f.status,
    limite: f.limit_max?.toString() ?? '',
    compromisso: f.is_commitment,
    entrega: f.is_delivery,
    projetos: f.count + f.on_hold_count,
  }))
}

export function paraGravar(fases: FaseEditada[]) {
  return fases.map((f) => ({
    id: f.id,
    name: f.padrao !== null && f.nome.trim() === f.padrao ? null : f.nome.trim(),
    status: f.status,
    limit_max: f.status === 'closed' || !f.limite ? null : Number(f.limite),
    is_commitment: f.compromisso,
    is_delivery: f.entrega,
  }))
}

export type ErroDasFases = 'nome' | 'repetido' | 'ordem' | 'encerrar' | 'compromisso' | 'entrega' | 'entrega_antes'

/** O que impede gravar a lista de fases (as mesmas regras da API), na ordem em que se resolve. */
export function erroDasFases(fases: FaseEditada[]): ErroDasFases | null {
  const nomes = fases.map((f) => f.nome.trim().toLocaleLowerCase())
  if (nomes.some((n) => !n)) return 'nome'
  if (new Set(nomes).size < nomes.length) return 'repetido'
  if (!fases.some((f) => f.status === 'closed')) return 'encerrar'
  const ordem = { discovery: 0, active: 1, closed: 2 }
  if (fases.some((f, i) => i > 0 && ordem[f.status] < ordem[fases[i - 1]!.status])) return 'ordem'
  const compromisso = fases.findIndex((f) => f.compromisso)
  const entrega = fases.findIndex((f) => f.entrega)
  if (fases[compromisso]?.status !== 'active') return 'compromisso'
  if (fases[entrega]?.status !== 'active') return 'entrega'
  if (entrega <= compromisso) return 'entrega_antes'
  return null
}

export function mudarDeLugar<T>(lista: T[], de: number, para: number): T[] {
  if (para < 0 || para >= lista.length) return lista
  const nova = [...lista]
  nova.splice(para, 0, ...nova.splice(de, 1))
  return nova
}
