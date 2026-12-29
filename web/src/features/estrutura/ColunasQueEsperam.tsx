/**
 * "Aqui o cartao espera uma pessoa" na estrutura do quadro (NGK-149, PF13): so com o portfolio
 * ligado. Os cartoes das colunas marcadas entram na fila de espera do portfolio.
 */

import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { Carregando } from '@pampufa/ui'

import { useNagare } from '../../app/contexto'
import { nagare } from '../../api/nagare'
import type { Quadro } from '../../api/tipos'
import { useAvisos } from '../../componentes/Avisos'
import { mensagemDeErro, useT } from '../../i18n'
import { chavesDoPortfolio } from '../portfolio/consultas'

interface ColunasDoQuadro {
  items: { id: string; name: string; waits_for_person: boolean; can_wait: boolean }[]
}

export function ColunasQueEsperam({ quadro }: { quadro: Quadro }) {
  const { t } = useT()
  const produto = useNagare().produto
  const avisar = useAvisos()
  const queryClient = useQueryClient()
  const caminho = `/boards/${quadro.id}/waiting-columns`
  const chave = [...chavesDoPortfolio.colunas(produto, quadro.id), JSON.stringify(quadro.columns?.map((c) => [c.id, c.name, c.kind]))]
  const colunas = useQuery({ queryKey: chave, queryFn: () => nagare<ColunasDoQuadro>(produto, caminho) })
  const gravar = useMutation({
    mutationFn: (ids: string[]) => nagare<ColunasDoQuadro>(produto, caminho, { metodo: 'PUT', corpo: { column_ids: ids } }),
    onSuccess: (novas) => {
      queryClient.setQueryData(chave, novas)
      void queryClient.invalidateQueries({ queryKey: [...chavesDoPortfolio.tudo(produto), 'fila'] })
    },
    onError: (erro) => avisar(mensagemDeErro(erro, t), 'erro'),
  })
  const itens = colunas.data?.items ?? []
  return (
    <section className="ng-secao">
      <h3 className="ng-subtitulo">{t('colunas_espera.titulo')}</h3>
      <p className="mini" id="ng-dica-colunas-espera">
        {t('colunas_espera.dica')}
      </p>
      {colunas.isPending && <Carregando texto={t('comum.carregando')} />}
      <div className="ng-pf-colunas" role="group" aria-label={t('colunas_espera.titulo')} aria-describedby="ng-dica-colunas-espera">
        {itens
          .filter((c) => c.can_wait)
          .map((c) => (
            <label key={c.id} className="ng-alternar">
              <input
                type="checkbox"
                checked={c.waits_for_person}
                disabled={quadro.read_only || gravar.isPending}
                onChange={(e) =>
                  gravar.mutate(itens.filter((x) => (x.id === c.id ? e.target.checked : x.waits_for_person)).map((x) => x.id))
                }
              />
              {c.name}
            </label>
          ))}
      </div>
    </section>
  )
}
