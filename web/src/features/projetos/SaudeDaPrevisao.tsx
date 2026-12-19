/**
 * Saude da previsao do projeto (NGK-151, decisoes-nagare §28, SP1–SP9): toda noite o Monte Carlo
 * de cada projeto com data-alvo diz a chance de todos os cartoes abertos ficarem prontos ate la.
 *
 * - `SeloSaude`: o selo pequeno do projeto e da lista ("72% · 85% em 03/02"), com a cor da faixa
 *   num ponto (verde a partir de 85%, amarelo abaixo, vermelho abaixo de 50%). Sem selo quando a
 *   flag esta desligada, o projeto nao tem data-alvo ou nao esta ativo nem em descoberta.
 * - `JanelaSaude`: ao clicar no selo, o Monte Carlo da noite, redesenhado pelo servidor com as
 *   mesmas entradas e a mesma semente; o dono do projeto e o administrador calculam de novo ou
 *   desligam (SP5).
 * - `LigarSaude`: na pagina do projeto, a linha discreta para religar quando esta desligada.
 */

import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { Carregando, ErroDeApi } from '@pampufa/ui'

import { useNagare } from '../../app/contexto'
import { chaves, nagare } from '../../api/nagare'
import type { Projeto, SaudePrevisao } from '../../api/tipos'
import { Janela } from '../../componentes/Sobreposicao'
import { mensagemDeErro, useT } from '../../i18n'
import { MonteCarlo } from '../simulador/ResultadoDoRun'
import type { ResultadoMonteCarlo } from '../simulador/tipos'
import { mostraSelo, podeMexerNaSaude } from './saude'

interface DetalheSaude extends SaudePrevisao {
  project_id: string
  eligible: boolean
  samples: number[] | null
  forecast: ResultadoMonteCarlo | null
  can_switch: boolean
}

type Faixa = NonNullable<SaudePrevisao['band']>

const chaveSaude = (produto: string, id: string) => ['nagare', produto, 'saude', id] as const

/** `03/02` (pt) ou `02/03` (en): o dia e o mes, sem o ano. */
function useDiaMes(): (iso: string) => string {
  const { idioma } = useT()
  const formato = new Intl.DateTimeFormat(idioma, { day: '2-digit', month: '2-digit', timeZone: 'UTC' })
  return (iso) => formato.format(new Date(`${iso.slice(0, 10)}T00:00:00Z`))
}

function useChance(): (valor: number | null) => string {
  const { numero } = useT()
  return (valor) => (valor == null ? '—' : `${numero(Math.round(valor))}%`)
}

export function SeloSaude({ saude, abrir }: { saude: SaudePrevisao | null | undefined; abrir: () => void }) {
  const { t, data } = useT()
  const diaMes = useDiaMes()
  const chance = useChance()
  if (!saude?.band || !mostraSelo(saude)) return null
  const faixa = t(`saude.faixa.${saude.band}`)
  const texto =
    saude.band === 'no_data'
      ? t('saude.selo_sem_dados')
      : saude.p85_date
        ? t('saude.selo', { chance: chance(saude.chance), data: diaMes(saude.p85_date) })
        : t('saude.selo_sem_data', { chance: chance(saude.chance) })
  const dica =
    saude.band === 'no_data'
      ? t('saude.dica_sem_dados')
      : t('saude.dica', { faixa, chance: chance(saude.chance), alvo: data(saude.target_date) })
  return (
    <button type="button" className={`ng-saude ${saude.band}`} title={dica} aria-label={`${faixa}: ${texto}`} onClick={abrir}>
      <span className="ng-saude-ponto" aria-hidden="true" />
      {texto}
    </button>
  )
}

/** Depois de calcular, ligar ou desligar: a lista, o projeto e a janela leem de novo. */
function useAtualizarTelas(projetoId: string) {
  const { produto } = useNagare()
  const queryClient = useQueryClient()
  return () => {
    void queryClient.invalidateQueries({ queryKey: chaves.projetos(produto) })
    void queryClient.invalidateQueries({ queryKey: chaves.projeto(produto, projetoId) })
    void queryClient.invalidateQueries({ queryKey: chaveSaude(produto, projetoId) })
  }
}

function useMudarSaude(projeto: Projeto) {
  const { produto } = useNagare()
  const atualizar = useAtualizarTelas(projeto.id)
  return useMutation({
    mutationFn: (acao: 'calcular' | 'desligar' | 'ligar') =>
      acao === 'calcular'
        ? nagare<DetalheSaude>(produto, `/projects/${projeto.id}/forecast-health/refresh`, { metodo: 'POST' })
        : nagare<DetalheSaude>(produto, `/projects/${projeto.id}/forecast-health`, {
            metodo: 'PATCH',
            corpo: { enabled: acao === 'ligar' },
          }),
    onSuccess: atualizar,
  })
}

export function JanelaSaude({ projeto, fechar }: { projeto: Projeto; fechar: () => void }) {
  const { t, data, dataHora } = useT()
  const { produto } = useNagare()
  const chance = useChance()
  const detalhe = useQuery({
    queryKey: chaveSaude(produto, projeto.id),
    queryFn: () => nagare<DetalheSaude>(produto, `/projects/${projeto.id}/forecast-health`),
  })
  const mudar = useMudarSaude(projeto)
  const d = detalhe.data
  const rodape = d?.can_switch && d.enabled && d.eligible && (
    <>
      <button
        type="button"
        className="btn sm ghost"
        title={t('saude.desligar_dica')}
        disabled={mudar.isPending}
        onClick={() => mudar.mutate('desligar', { onSuccess: fechar })}
      >
        {t('saude.desligar')}
      </button>
      <button type="button" className="btn sm sec" disabled={mudar.isPending} onClick={() => mudar.mutate('calcular')}>
        {t('saude.recalcular')}
      </button>
    </>
  )
  return (
    <Janela titulo={t('saude.titulo', { chave: projeto.key })} fechar={fechar} rodape={rodape || undefined} largura={760}>
      {detalhe.isPending ? (
        <Carregando texto={t('comum.carregando')} />
      ) : detalhe.isError ? (
        <ErroDeApi erro={detalhe.error} />
      ) : !d?.band ? (
        <p className="mini">{d?.enabled === false ? t('saude.desligada') : t('saude.ainda_nao')}</p>
      ) : (
        <div className="ng-saude-janela">
          <p className={`ng-saude-chance ${d.band}`}>
            <span className="ng-saude-ponto" aria-hidden="true" />
            <span>
              <b>{t(`saude.faixa.${d.band as Faixa}`)}</b>
              {d.band !== 'no_data' && <> · {t('saude.chance', { chance: chance(d.chance), alvo: data(d.target_date) })}</>}
            </span>
          </p>
          <p className="mini">
            {d.open_count === 1
              ? t('saude.contexto_um', { quando: dataHora(d.computed_at) })
              : t('saude.contexto', { abertos: d.open_count ?? 0, quando: dataHora(d.computed_at) })}
          </p>
          {d.band === 'no_data' ? (
            <p>{t('saude.sem_dados')}</p>
          ) : d.open_count === 0 ? (
            <p>{t('saude.nada_aberto')}</p>
          ) : (
            d.forecast && <MonteCarlo r={d.forecast} />
          )}
          {d.samples && d.samples.length > 0 && <p className="mini">{t('saude.vazao', { valores: d.samples.join(' · ') })}</p>}
          <p className="mini ng-saude-faixas">{t('saude.faixas')}</p>
        </div>
      )}
      {mudar.isError && (
        <p className="ng-ruim mini" role="alert">
          {mensagemDeErro(mudar.error, t)}
        </p>
      )}
    </Janela>
  )
}

/** Na pagina do projeto, quando a saude esta desligada: religar, para o dono e o administrador. */
export function LigarSaude({ projeto }: { projeto: Projeto }) {
  const { t, eu } = useT()
  const mudar = useMudarSaude(projeto)
  if (projeto.forecast_health?.enabled !== false || !podeMexerNaSaude(eu, projeto)) return null
  return (
    <span className="mini ng-saude-desligada">
      {t('saude.desligada')}{' '}
      <button type="button" className="link" title={t('saude.ligar_dica')} disabled={mudar.isPending} onClick={() => mudar.mutate('ligar')}>
        {t('saude.ligar')}
      </button>
      {mudar.isError && (
        <span className="ng-ruim" role="alert">
          {' '}
          {mensagemDeErro(mudar.error, t)}
        </span>
      )}
    </span>
  )
}
