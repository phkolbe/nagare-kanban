/** Contratos da API do Nagare (backend/app/schemas.py) usados pelas telas do modulo Tarefas. */

export type Segmento = 'upstream' | 'downstream'
export type SegmentoVisao = Segmento | 'unified'
export type TipoColuna = 'envelope' | 'queue' | 'activity' | 'done'
export type ClasseServico = 'expedite' | 'standard' | 'fixed_date' | 'intangible'
export type TipoDemanda = 'value' | 'failure' | 'maintenance'
/** O tipo do cartao: uma chave da lista do produto (`/card-types`, PPLAT-312). */
export type AreaValor = string
export type Tamanho = 'xs' | 's' | 'm' | 'l' | 'xl'
export type EstadoWip = 'under' | 'ok' | 'at_limit' | 'over'
/** DV5 (NGK-132): o WIP do produto so sinaliza (padrao) ou barra o movimento. */
export type PoliticaWip = 'signal' | 'block'
/** DV6 (NGK-132): por que o cartao voltou. */
export type CategoriaDevolucao =
  | 'defect'
  | 'acceptance_not_met'
  | 'requirement_changed'
  | 'technical_impediment'
  | 'other'
export const CATEGORIAS_DEVOLUCAO: CategoriaDevolucao[] = [
  'defect',
  'acceptance_not_met',
  'requirement_changed',
  'technical_impediment',
  'other',
]
export type CategoriaBloqueio =
  | 'dependency'
  | 'external_vendor'
  | 'waiting_on_customer'
  | 'technical'
  | 'people'
  | 'compliance'
  | 'environment'
  | 'other'
  // NGK-134 (DVO-06): as esperas que as ferramentas mostram; a pessoa tambem pode escolher.
  | 'pipeline'
  | 'review'
  | 'approval'
export type SituacaoProjeto = 'discovery' | 'active' | 'on_hold' | 'done' | 'cancelled'
export type Idioma = 'pt-BR' | 'en'

export const CLASSES: ClasseServico[] = ['expedite', 'fixed_date', 'standard', 'intangible']
export const TIPOS_DEMANDA: TipoDemanda[] = ['value', 'failure', 'maintenance']
/** A lista padrao (de software), com o rotulo das telas (`area.<chave>`). */
export const AREAS_VALOR: AreaValor[] = ['feature', 'defect', 'risk', 'debt', 'compliance']
export const TAMANHOS: Tamanho[] = ['xs', 's', 'm', 'l', 'xl']
export const TIPOS_COLUNA: TipoColuna[] = ['envelope', 'queue', 'activity', 'done']
export const CATEGORIAS_BLOQUEIO: CategoriaBloqueio[] = [
  'dependency',
  'external_vendor',
  'waiting_on_customer',
  'technical',
  'people',
  'compliance',
  'environment',
  'other',
  'pipeline',
  'review',
  'approval',
]
export const SITUACOES_PROJETO: SituacaoProjeto[] = ['discovery', 'active', 'on_hold', 'done', 'cancelled']

export interface Lista<T> {
  items: T[]
  total: number
}

export interface Eu {
  id: string
  email: string
  name: string
  role: string
  /** le a trilha de auditoria, por cima do papel (NGK-137, DVO-16) */
  is_auditor?: boolean
  capabilities: Record<string, boolean>
  granted: string[]
  flags: Record<string, boolean>
  locale: Idioma
  locale_chosen: Idioma | null
  via: 'pampufa' | 'local'
  product_id: string
  /** A guarda de senhas da suite (NCI-113), para quem pode usa-la. */
  passwords_url?: string | null
  /** Preferencias da tela, da pessoa (18/10/2026); os filtros salvos da lista livre de cartoes
   * (REP-07, NGK-122, R39) tambem. */
  preferences?: {
    board_toolbar: FormatoFerramentas
    class_mark?: MarcaDaClasse
    saved_card_lists?: { name: string; params: Record<string, string> }[]
    /** NGK-142 (MT8): os paineis das Metricas fixados pela pessoa, na ordem. */
    metrics_pins?: string[]
    /** NGK-142: os assuntos das Metricas que a pessoa recolheu (o resto fica aberto). */
    metrics_collapsed?: string[]
  }
}

/** As ferramentas do quadro: barra recolhivel acima dele ou painel flutuante. */
export type FormatoFerramentas = 'bar' | 'panel'

/** A marca da classe de servico no cartao, sem raias (NGK-129): selo com o nome ou icone. */
export type MarcaDaClasse = 'badge' | 'icon'

export interface Grupo {
  id: string
  board_id: string
  name: string
  position: number
  wip_min: number | null
  wip_max: number | null
  color: string | null
}

export interface Coluna {
  id: string
  board_id: string
  group_id: string | null
  name: string
  position: number
  segment: Segmento
  kind: TipoColuna
  wip_min: number | null
  wip_max: number | null
  is_commitment_point: boolean
  is_delivery_point: boolean
  color: string | null
  description: string | null
  /** NGK-159 (PE1): o que precisa estar feito para o cartao sair da coluna (ate 5). */
  exit_criteria?: string[] | null
}

export interface Quadro {
  id: string
  name: string
  slug: string
  description: string | null
  kind: 'operational' | 'simulator'
  confirm_moves: boolean
  /** DV6: a volta para tras vira devolucao registrada (com categoria e motivo). */
  allow_rework?: boolean
  /** NGK-159 (PE5): o interruptor do quadro e se vale agora (ele e a flag do plano). */
  explicit_policies?: boolean
  policies_active?: boolean
  /** DV5: a politica de WIP do produto do quadro. */
  wip_policy?: PoliticaWip
  count_envelope_in_metrics: boolean
  wip_min: number | null
  wip_max: number | null
  sle_days: number | null
  sle_percentile: number | null
  archived: boolean
  created_at?: string | null
  product_id: string | null
  read_only: boolean
  product_board: boolean
  flow_locked: boolean
  groups?: Grupo[] | null
  columns?: Coluna[] | null
  card_count?: number | null
}

export interface CelulaWip {
  count: number
  min: number | null
  max: number | null
  state: EstadoWip
  label: string | null
}

export interface SituacaoWip {
  board_id: string
  columns: Record<string, CelulaWip>
  groups: Record<string, CelulaWip>
  flow: CelulaWip
}

export interface Cartao {
  id: string
  board_id: string
  column_id: string
  project_id: string | null
  key: string
  title: string
  description: string | null
  service_class: ClasseServico
  assignee_id: string | null
  requester: string | null
  size: Tamanho | null
  value_area: AreaValor
  demand_type: TipoDemanda
  due_date: string | null
  position: number
  envelope_state: 'sealed' | 'opened'
  is_blocked: boolean
  tags: string[]
  custom_fields: Record<string, unknown>
  /** F3 DevOps (NGK-135, DVO-12): a linha das notas de versao no lugar do titulo. */
  release_note?: string | null
  /** NGK-150 (UP1): o custo do atraso, pela escala ou em dinheiro por semana. */
  cod_value?: 'low' | 'medium' | 'high' | 'very_high' | null
  cod_urgency?: 'can_wait' | 'decays' | 'fixed_date' | 'now' | null
  cod_weekly?: number | null
  /** NGK-150 (UP5): saiu do quadro com motivo (descartado antes do compromisso, abortado depois). */
  exit_kind?: 'discarded' | 'aborted' | null
  exit_reason?: string | null
  exit_note?: string | null
  exited_at?: string | null
  created_at: string | null
  opened_at: string | null
  committed_at: string | null
  delivered_at: string | null
  archived: boolean
  /** PPLAT-310: o caso do SR Adv e o cliente dele. */
  case_id?: string | null
  case_label?: string | null
  case_url?: string | null
  client_id?: string | null
  client_name?: string | null
  project_key: string | null
  project_color: string | null
  assignee_name: string | null
  task_total: number | null
  task_done: number | null
  age_days: number | null
  blocked_since: string | null
  /** DV4: entrou acima do WIP e o limite onde ele esta continua estourado. */
  over_wip?: boolean
  /** F1 DevOps (NGK-133): onde esta implantado e a proposta aberta; `null` sem a flag ou sem dado. */
  delivery?: EntregaNoQuadro | null
}

/** NGK-245 (OH6): um projeto em espera. `since` vazio: ja estava assim antes de a data ser guardada. */
export interface ProjetoEmEspera {
  id: string
  key: string
  name: string
  since: string | null
  reason: string | null
}

export interface VisaoQuadro {
  board: Quadro
  segment: SegmentoVisao
  groups: Grupo[]
  columns: Coluna[]
  cards: Cartao[]
  wip: SituacaoWip
  commitment_column_id: string | null
  delivery_column_id: string | null
  total_cards: number
  /** NGK-245: os projetos em espera com cartao neste quadro (os cartoes deles nao se movem). */
  projects_on_hold?: ProjetoEmEspera[]
}

export interface Tarefa {
  id: string
  card_id: string
  title: string
  is_done: boolean
  position: number
}

export interface Bloqueio {
  id: string
  reason: string
  category: CategoriaBloqueio | null
  started_at: string
  ended_at: string | null
  duration_seconds: number | null
  /** NGK-134 (DVO-06/08): `devops` quando uma espera virou este bloqueio sozinha (automatico). */
  origin?: 'devops' | null
  /** A espera por tras do bloqueio automatico (tipo, o que, link). */
  wait?: EsperaDoBloqueio | null
}

export interface Comentario {
  id: string
  author_name: string | null
  body: string
  created_at: string
}

export interface Movimento {
  id: string
  from_column_id: string | null
  seconds_in_from_column: number | null
  from_column_name: string | null
  to_column_name: string | null
  moved_at: string
  moved_by_name: string | null
  note: string | null
  is_backward: boolean
  wip_override?: boolean
  wip_breaches?: EstouroWip[] | null
  rework_category?: CategoriaDevolucao | null
  rework_reason?: string | null
  /** NGK-159 (PE3): os criterios de saida que ficaram sem marcar (excecao de politica). */
  policy_unmet?: string[] | null
}

/** Um limite que o movimento passou (DV4): coluna, grupo ou fluxo, com a contagem depois. */
export interface EstouroWip {
  scope: 'column' | 'group' | 'flow'
  id: string
  name: string
  count: number
  max: number
  episode: boolean
}

export interface Evento {
  id: string
  actor_name: string | null
  event_type: string
  field: string | null
  old_value: string | null
  new_value: string | null
  created_at: string
}

export interface CartaoDetalhe extends Cartao {
  tasks: Tarefa[]
  blockers: Bloqueio[]
  comments: Comentario[]
  movements: Movimento[]
  column_name: string | null
  column_kind: TipoColuna | null
  /** PPLAT-568: guarda um prazo judicial (cancelar pede texto e confirmacao). */
  judicial?: boolean
  /** PPLAT-568: por que saiu do quadro, quem e quando. */
  exit?: { kind: 'discarded' | 'aborted'; reason: string | null; reason_name: string; note: string | null; at: string | null; by: string | null } | null
  /** PPLAT-568: o cartao cancelado que este continua, e o que nasceu deste. */
  previous_card?: CartaoLigado | null
  next_card?: CartaoLigado | null
  /** NGK-245: o projeto do cartao, quando esta em espera; senao `null`. */
  project_on_hold?: ProjetoEmEspera | null
}

export interface CartaoLigado {
  id: string
  key: string
  title: string
  archived: boolean
  exit_kind: 'discarded' | 'aborted' | null
  delivered_at: string | null
}

/** O tempo do cartao no fluxo, pelas regras das Metricas (o Kawa, KAWA-104). */
export interface TotaisDoFluxo {
  touch_seconds: number
  wait_seconds: number
  envelope_seconds: number
  flow_efficiency_pct: number | null
}

export interface Historico {
  card_id: string
  movements: Movimento[]
  events: Evento[]
  totals: TotaisDoFluxo
}

export interface ResultadoMovimento {
  card: Cartao
  warnings: string[]
  wip: SituacaoWip | null
  committed: boolean
  delivered: boolean
  wip_breaches?: EstouroWip[]
  is_rework?: boolean
  /** NGK-159 (PE3): os criterios de saida que ficaram sem marcar. */
  policy_unmet?: string[]
}

/** Onde o cartao fica na propria coluna (NGK-129): logo antes ou logo depois de um vizinho. */
export type LugarNaColuna = { before_card_id: string } | { after_card_id: string }

export interface ResultadoReordem {
  card: Cartao
  column_id: string
  from_rank: number
  to_rank: number
  changed: boolean
  order: string[]
}

export interface Projeto {
  id: string
  name: string
  key: string
  color: string | null
  description: string | null
  status: SituacaoProjeto
  /** NGK-245 (OH6): desde quando e por que esta em espera. */
  on_hold_since?: string | null
  on_hold_reason?: string | null
  owner_id: string | null
  owner_name: string | null
  started_at: string | null
  target_date: string | null
  archived: boolean
  card_count: number | null
  sealed_count: number | null
  opened_count: number | null
  delivered_count: number | null
  in_flight_count: number | null
  /** GJ-1: o cliente e, no projeto do SR GJ, onde abri-lo (nome, situacao e datas sao de la). */
  client_name?: string | null
  external_url?: string | null
  managed_elsewhere?: boolean
  /** NGK-151 (SP4): o selo da saude da previsao; `null` sem a flag, sem data-alvo ou fora de ativo/descoberta. */
  forecast_health?: SaudePrevisao | null
}

/** NGK-151 (SP3, SP4): a saude da previsao do projeto. `band` vazio: desligada ou ainda nao calculada. */
export interface SaudePrevisao {
  enabled: boolean
  band: 'green' | 'yellow' | 'red' | 'no_data' | null
  chance: number | null
  p85_date: string | null
  target_date: string | null
  open_count: number | null
  start_date: string | null
  computed_at: string | null
}

export interface ProjetoDetalhe extends Projeto {
  demands: Record<string, number>
  cards: Cartao[]
}

export interface Pessoa {
  id: string
  name: string
  email: string
  sub: string | null
  roles: string[]
}

export interface Pessoas {
  source: 'pampufa' | 'local'
  people: Pessoa[]
}

export interface Vinculo {
  product_id: string
  /** GJ-1: os projetos sao cadastrados em outro modulo; "Novo projeto" abre aqui. */
  projects_new_url?: string | null
  link: {
    project_id: string
    board_id: string
    linked_at: string
    project: { id: string; key: string; name: string }
    board: { id: string; name: string; slug: string }
  } | null
  history: {
    id: string
    project_id: string
    board_id: string
    action: 'linked' | 'unlinked'
    reason: string | null
    moved_cards: number
    at: string
  }[]
}

export type Etapa = 'entrada' | 'a_fazer' | 'fazendo' | 'aguardando' | 'entregue'

export interface CartaoConsolidado {
  id: string
  key: string
  title: string | null
  sealed: boolean
  stage: Etapa
  column: string
  service_class: ClasseServico
  assignee_name: string | null
  due_date: string | null
  is_blocked: boolean
  created_at: string | null
  delivered_at: string | null
  tags: string[]
}

export interface Consolidado {
  stages: Etapa[]
  delivered_window_days: number
  products: {
    product_id: string
    board: { id: string; name: string }
    project: { key: string; name: string }
    counts: Record<Etapa, number>
    wip: Record<Etapa, number | null>
    cards: CartaoConsolidado[]
  }[]
}

/** Regras por tipo de providencia: moram no pampufa (NG9, pf_0008). */
export interface Regra {
  id: string
  servico: string
  tipo: string
  responsavel_id: string | null
  responsavel_nome: string | null
  prazo_dias: number | null
  classe_servico: ClasseServico
  automatica: boolean
  versao: number
  atualizado_em: string
}

export interface Regras {
  regras: Regra[]
  pessoas: { id: string; nome: string; email: string }[]
  pode_alterar: boolean
}

/** GJ-4: horas lancadas no cartao. */
export interface HoraLancada {
  id: string
  card_id: string
  card_key: string | null
  card_title: string | null
  project_id: string | null
  user_id: string | null
  user_name: string
  worked_on: string
  minutes: number
  description: string | null
}

/** D45: a leitura de um periodo por pessoa, projeto e cliente. */
export interface LinhaDaLeitura {
  delivered: number
  on_time: number
  late: number
  wip: number
  arrivals: number
  minutes: number
}

export interface LeituraPessoas {
  from: string
  to: string
  people: (LinhaDaLeitura & { user_id: string | null; name: string })[]
  projects: (LinhaDaLeitura & { project_id: string | null; name: string; key: string | null; client_name: string | null })[]
  clients: (LinhaDaLeitura & { client_name: string; projects: number })[]
  total_minutes: number
}

export interface ConsolidadoMetricas {
  products: { product_id: string; delivered: number; on_time: number; late: number; wip: number; minutes: number; from: string; to: string }[]
}

/** Um tipo de cartao do produto (PPLAT-312). `name` vazio: o rotulo das telas (`area.<chave>`). */
export interface TipoDeCartao {
  key: string
  name: string | null
  position: number
  archived: boolean
  /** Ainda a lista padrao do Nagare (o produto nao tem lista propria). */
  builtin: boolean
}

export interface TiposDeCartao {
  product_id: string
  items: TipoDeCartao[]
  can_edit: boolean
}

/** Um caso do SR Adv como `GET /api/v1/p/<produto>/sr-adv/casos` devolve (so o que o Nagare usa). */
export interface CasoDoSrAdv {
  id: string
  codigo: string | null
  titulo: string | null
  rotulo: string
  cliente_id: string
  cliente_nome: string
  numero_processo: string | null
  situacao: string
}

export interface ListaDeCasos {
  itens: CasoDoSrAdv[]
  proximo: number | null
}

// ----------------------------------------------------------------- F1 DevOps (NGK-133)
// Contrato: flags `devops_events` e `devops_outbound`; datas em ISO UTC.

export type FonteIntegracao =
  | 'github'
  | 'gitlab'
  | 'azure_devops'
  | 'bitbucket'
  | 'generic'
  | 'cli'
  // F2 (NGK-134): as ferramentas de CI/CD independentes, pelo cabecalho `X-Nagare-Token`.
  | 'jenkins'
  | 'argocd'
  | 'flux'
  | 'tekton'
  | 'spinnaker'
  // F3 (NGK-135): as feature flags (liberado ao cliente), DVO-11.
  | 'launchdarkly'
  | 'unleash'
  | 'openfeature'
  // F4 (NGK-136): incidentes (DVO-14) e achados de seguranca (DVO-15).
  | 'pagerduty'
  | 'opsgenie'
  | 'sentry'
  | 'alertmanager'
  | 'dependabot'
  | 'snyk'
  | 'trivy'
  | 'codeql'
export const FONTES_INTEGRACAO: FonteIntegracao[] = [
  'github',
  'gitlab',
  'azure_devops',
  'bitbucket',
  'generic',
  'cli',
  'jenkins',
  'argocd',
  'flux',
  'tekton',
  'spinnaker',
  'launchdarkly',
  'unleash',
  'openfeature',
  'pagerduty',
  'opsgenie',
  'sentry',
  'alertmanager',
  'dependabot',
  'snyk',
  'trivy',
  'codeql',
]
export type EscopoIntegracao = 'events:write' | 'readiness:read'
export const ESCOPOS_INTEGRACAO: EscopoIntegracao[] = ['events:write', 'readiness:read']

export interface Integracao {
  id: string
  product_id: string
  name: string
  source: FonteIntegracao
  scopes: EscopoIntegracao[]
  /** Nome do ambiente na ferramenta -> chave do ambiente no Nagare. */
  env_map: Record<string, string>
  token_prefix: string
  hook_url: string
  is_active: boolean
  created_at: string
  last_event_at: string | null
  events_total: number
  revoked_at: string | null
}

/** Criacao e rotacao: o token e o segredo aparecem uma vez so. */
export interface IntegracaoComSegredo {
  integration: Integracao
  token: string
  secret: string
}

export interface Ambiente {
  id: string
  key: string
  name: string
  position: number
  is_production: boolean
  url: string | null
}

export type TipoDeVinculo =
  | 'pr'
  | 'branch'
  | 'commit'
  | 'pipeline'
  | 'deployment'
  | 'incident'
  | 'vulnerability'
  | 'feature_flag'
  | 'dependency'

export interface AmbienteDoCartao {
  key: string
  name: string
  is_production: boolean
  url: string | null
  since: string | null
  version: string | null
  result: 'success' | 'failure' | null
}

export interface VinculoDeEntrega {
  id: string
  kind: TipoDeVinculo
  external_id: string
  title: string | null
  url: string | null
  state: string | null
  environment: string | null
  first_seen_at: string
  last_event_at: string
}

export interface EventoDeEntrega {
  id: string
  time: string
  type: string
  kind: string
  title: string
  url: string | null
  actor: string | null
  actor_kind: 'human' | 'agent' | 'bot' | null
  integration: string | null
}

export type TipoDeProposta = 'forward' | 'rework' | 'wait_slot'

export interface Proposta {
  id: string
  card_id: string
  card_key: string
  to_column_id: string
  to_column_name: string
  kind: TipoDeProposta
  state: string
  reason: string | null
  event_type: string | null
  created_at: string
}

/** `GET /cards/{id}/delivery`: a aba Entrega. */
export interface EntregaDoCartao {
  environments: AmbienteDoCartao[]
  links: VinculoDeEntrega[]
  timeline: EventoDeEntrega[]
  proposals: Proposta[]
  /** F3 (NGK-135, DVO-11): em producao desde / liberado ao cliente desde. */
  dates?: DatasDoCartao
  /** F4 (NGK-136, DVO-14): o incidente de que o cartao e a demanda de falha. */
  incident?: Incidente | null
  /** F4: os incidentes em que o cartao e uma mudanca recente. */
  recent_change_of?: Incidente[]
  /** F4 (DVO-15): o achado de seguranca do cartao, com o SLA de correcao. */
  finding?: AchadoDeSeguranca | null
}

// ----------------------------------------------------------------- F4 DevOps (NGK-136)
// Falha ligada a causa (flag `devops_failure_demand`) e seguranca como demanda
// (`devops_security_demand`). Decisoes do Paulo de 10/12/2026 (decisoes-nagare §15).

export type Severidade = 'critical' | 'high' | 'medium' | 'low' | 'info'
export const SEVERIDADES: Severidade[] = ['critical', 'high', 'medium', 'low', 'info']

/** Mudanca recente: lista mecanica dos cartoes do deploy ativo; a pessoa confirma ou descarta. */
export type EstadoDaMudanca = 'recent' | 'confirmed' | 'dismissed'

export interface MudancaRecente {
  card_id: string
  card_key: string
  title: string
  board_id: string
  /** `deployment`: veio no deploy ativo; `named`: o incidente citou o cartao. */
  origin: 'deployment' | 'named'
  state: EstadoDaMudanca
  decided_at: string | null
  decided_by: string | null
}

export interface Incidente {
  id: string
  source: string
  external_id: string
  title: string | null
  url: string | null
  severity: Severidade
  environment: string | null
  service: string | null
  state: 'open' | 'resolved'
  detected_at: string
  resolved_at: string | null
  recovered_at: string | null
  recovery_hours: number | null
  project_id: string | null
  card: { id: string; key: string; title: string } | null
  /** Por que nao virou cartao: `disabled`, `environment`, `severity`, `no_project`... */
  skipped: string | null
  deployment: {
    id: string
    environment: string
    service: string | null
    version: string | null
    commit: string | null
    deployed_at: string
    is_production: boolean
  } | null
  changes: MudancaRecente[]
  counts_as_failure: boolean
}

export interface SlaDoAchado {
  days: number | null
  age_days: number
  percent: number | null
  breached: boolean
  due_at: string | null
}

export interface AchadoDeSeguranca {
  id: string
  key: string
  identifier: string | null
  package: string | null
  repository: string | null
  rule: string | null
  file: string | null
  title: string | null
  url: string | null
  severity: Severidade
  state: 'open' | 'fixed' | 'dismissed'
  tools: string[]
  found_at: string
  fixed_at: string | null
  closed_at: string | null
  project_id: string | null
  service_class: ClasseServico | null
  card: { id: string; key: string; title: string } | null
  sla: SlaDoAchado
}

export interface RegraDeSeveridade {
  service_class: ClasseServico
  days: number | null
  /** Vira cartao; `false` so conta. */
  card: boolean
}

/** A configuracao DevOps de um projeto (Administracao › DevOps › Projetos). */
export interface AjusteDevopsProjeto {
  project_id: string
  project_key: string | null
  project_name: string | null
  is_default: boolean
  failure_enabled: boolean
  failure_board_id: string | null
  failure_column_id: string | null
  /** `null`: os de producao. */
  failure_environments: string[] | null
  failure_without_environment: boolean
  failure_min_severity: Severidade | null
  security_enabled: boolean
  security_board_id: string | null
  security_column_id: string | null
  repositories: string[]
  security_map: Record<Severidade, RegraDeSeveridade>
  configured: boolean
  updated_at: string | null
}

export interface AjustesDevopsProjetos {
  items: AjusteDevopsProjeto[]
  default_project_id: string | null
  default_security_map: Record<Severidade, RegraDeSeveridade>
  severities: Severidade[]
}

export interface LinhaDoSla {
  severity: Severidade
  sla_days: number[]
  found: number
  closed: number
  in_sla: number
  open: number
  overdue: number
  in_sla_rate: number | null
  p50_days: number | null
  p85_days: number | null
}

/** `GET /boards/{id}/metrics/security`: o SLA de correcao lido como o SLE. */
export interface SlaDeSeguranca {
  from: string
  to: string
  by_severity: LinhaDoSla[]
  found: number
  closed: number
  in_sla: number
  in_sla_rate: number | null
  open: number
  overdue: number
  open_items: AchadoDeSeguranca[]
  small_sample: boolean
}

export interface DatasDoCartao {
  production_at: string | null
  released_at: string | null
  flag_state: 'released' | 'partial' | 'rolledback' | null
  deploy_to_release_days: number | null
  first_change_at: string | null
  change_lead_time_days: number | null
}

/** O resumo que vem em cada cartao do quadro (so os ambientes com deploy de sucesso). */
export interface EntregaNoQuadro {
  environments: { key: string; name: string; since: string | null; is_production: boolean }[]
  proposal: Proposta | null
}

export type GatilhoDeRegra =
  | 'branch_created'
  | 'change_opened'
  | 'change_merged'
  | 'pipeline_succeeded'
  | 'pipeline_failed'
  | 'deployment_succeeded'
  | 'deployment_failed'
  // F3 (NGK-135): a flag liberada ao cliente (100% ou publico-alvo) em um ambiente.
  | 'feature_released'
export const GATILHOS_DE_REGRA: GatilhoDeRegra[] = [
  'branch_created',
  'change_opened',
  'change_merged',
  'pipeline_succeeded',
  'pipeline_failed',
  'deployment_succeeded',
  'deployment_failed',
  'feature_released',
]
export type ModoDaRegra = 'propose' | 'auto'

export interface RegraDeEvento {
  id: string
  board_id: string
  trigger: GatilhoDeRegra
  environment_key: string | null
  branch: string | null
  column_id: string
  column_name: string
  mode: ModoDaRegra
  is_active: boolean
  position: number
}

export type FormatoAssinatura = 'cloudevents' | 'slack' | 'teams' | 'google_chat' | 'pampufa'
/** Os formatos que a tela cria (o `pampufa` e a ponte do sistema, so leitura). */
export const FORMATOS_ASSINATURA: FormatoAssinatura[] = ['cloudevents', 'slack', 'teams', 'google_chat']
export const TIPOS_PUBLICADOS = [
  'dev.nagare.card.committed',
  'dev.nagare.card.moved',
  'dev.nagare.card.blocked',
  'dev.nagare.card.unblocked',
  'dev.nagare.card.reworked',
  'dev.nagare.card.accepted',
  'dev.nagare.card.delivered',
  // NCI-115: mudou a classe, o custo do atraso, o prazo ou quem espera pelo cartao
  'dev.nagare.card.updated',
  'dev.nagare.wip.exceeded',
  'dev.nagare.sle.breached',
  // F5 DevOps (NGK-137, DVO-19): a piora do fluxo, um aviso por episodio
  'dev.nagare.flow.degraded',
] as const
/** Os que a assinatura nova ja traz marcados: a mudanca do cartao e frequente demais para um canal de conversa. */
export const TIPOS_DE_FABRICA = TIPOS_PUBLICADOS.filter((x) => x !== 'dev.nagare.card.updated')

export interface Assinatura {
  id: string
  name: string
  url: string
  format: FormatoAssinatura
  event_types: string[]
  filters: { board_id: string | null; project_id: string | null; service_class: ClasseServico | null }
  is_active: boolean
  system: boolean
  created_at: string
  last_delivery_at: string | null
  last_error: string | null
  pending: number
}

export interface AssinaturaComSegredo {
  subscription: Assinatura
  secret: string
}

export interface TesteDaAssinatura {
  ok: boolean
  status: number | null
  error: string | null
}

// ----------------------------------------------------------------- F2 DevOps (NGK-134)
// Contrato: flags `devops_dev_feedback` (esteira, esperas, limites), `devops_unlinked_work`
// (Sem cartao) e `devops_dependencies` (Depende de); datas em ISO UTC.

/** Uma execucao da esteira (`GET /cards/{id}/ci`, as ultimas 20, a mais recente primeiro). */
export interface ExecucaoDaEsteira {
  name: string
  run: string | null
  branch: string | null
  commit: string | null
  outcome: string | null
  url: string | null
  started_at: string | null
  finished_at: string | null
  attempt: number | null
  seconds: number | null
}

/** `GET /cards/{id}/ci` (DVO-04): tempo de esteira, no vermelho, reexecucoes e instaveis. */
export interface EsteiraDoCartao {
  pipeline_seconds: number
  red_seconds: number
  red_now: boolean
  runs_total: number
  reruns: number
  flaky: string[]
  runs: ExecucaoDaEsteira[]
}

export type TipoDeEspera = 'pipeline' | 'review' | 'approval' | 'dependency'
export const TIPOS_DE_ESPERA: TipoDeEspera[] = ['pipeline', 'review', 'approval', 'dependency']

/** `GET /cards/{id}/waits` (DVO-06): o que o cartao espera; as abertas primeiro. */
export interface Espera {
  id: string
  kind: TipoDeEspera
  subject: string | null
  title: string | null
  url: string | null
  state: 'open' | 'resolved' | 'released'
  started_at: string
  resolved_at: string | null
  seconds: number
  /** Horas ate virar bloqueio; `null` = desligado (nunca bloqueia); 0 = na hora (dependencia). */
  limit_hours: number | null
  blocking: boolean
  blocker_id: string | null
  dependency_id: string | null
}

/** A espera que vem no bloqueio automatico do detalhe do cartao. */
export interface EsperaDoBloqueio {
  kind: TipoDeEspera
  subject: string | null
  title: string | null
  url: string | null
  state?: string | null
  started_at?: string | null
}

/** `GET/PUT /boards/{id}/wait-limits`: horas (1 a 720) ou `null` (desligado). */
export interface LimitesDeEspera {
  board_id: string
  pipeline_hours: number | null
  review_hours: number | null
  approval_hours: number | null
  defaults: { pipeline_hours: number; review_hours: number; approval_hours: number }
}

export type TipoSemCartao = 'pr' | 'branch' | 'deployment'
export type ResolucaoSemCartao = 'linked' | 'carded' | 'ignored'

/** Um PR, branch ou deploy que nenhum cartao nomeia (DVO-07). */
export interface ItemSemCartao {
  id: string
  kind: TipoSemCartao
  external_id: string
  title: string | null
  url: string | null
  repository: string | null
  state: string | null
  environment: string | null
  actor: string | null
  first_seen_at: string
  last_event_at: string
  events: number
  card_id: string | null
  card_key: string | null
  resolution: ResolucaoSemCartao | null
  resolved_at: string | null
}

/** O WIP real do quadro: cartoes em andamento mais os PRs abertos sem cartao. */
export interface WipReal {
  board_id: string
  board_name: string | null
  cards_in_progress: number
  open_prs_without_card: number
  real: number
  declared: number | null
  over: boolean
}

/** `GET /unlinked-work`: a caixa Sem cartao. */
export interface CaixaSemCartao {
  items: ItemSemCartao[]
  pending: number
  by_kind: Record<TipoSemCartao, number>
  days: number
  coverage: { with_card: number; total: number; pct: number | null }
  wip: WipReal | null
}

export type TipoDeDependencia = 'card' | 'pr' | 'deployment'
export const TIPOS_DE_DEPENDENCIA: TipoDeDependencia[] = ['card', 'pr', 'deployment']

/** Uma dependencia (DVO-08); `side` diz se o cartao depende dela ou se ela o espera. */
export interface Dependencia {
  id: string
  side: 'depends_on' | 'blocking'
  card_id: string
  card_key: string | null
  card_title: string | null
  kind: TipoDeDependencia
  label: string
  url: string | null
  target_card: { id: string; key: string; title: string; board_id: string; board_name: string; delivered: boolean } | null
  repository: string | null
  number: string | null
  environment: string | null
  service: string | null
  version: string | null
  state: 'open' | 'resolved'
  created_at: string
  resolved_at: string | null
  resolved_by_event: boolean
}

/** `GET /cards/{id}/dependencies`. */
export interface DependenciasDoCartao {
  depends_on: Dependencia[]
  blocking: Dependencia[]
}

/** O corpo de `POST /cards/{id}/dependencies`. */
export interface NovaDependencia {
  kind: TipoDeDependencia
  card_key?: string
  repository?: string
  number?: string
  environment?: string
  service?: string
  version?: string
  url?: string
  label?: string
}
