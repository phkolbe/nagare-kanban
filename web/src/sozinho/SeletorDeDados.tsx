/**
 * Os dados que o Kanban mostra, na barra de cima (NGK-251): os do Nagare ou, para quem tambem os
 * abre, os de um produto da Pampufa. Ate 31/12/2026 ficava no canto do trilho, que agora troca de
 * ferramenta. Com uma area so, nao aparece. O administrator e o viewer so leem os da Pampufa.
 */

import { useEffect, useRef, useState } from 'react'
import { useNavigate } from 'react-router-dom'
import { useQuery } from '@tanstack/react-query'
import { Icone, MarcaProduto } from '@pampufa/ui'

import { montarRota, PRODUTO_SOZINHO } from '../app/contexto'
import { nagare } from '../api/nagare'
import { usePopoverPeloTeclado } from '../componentes/popoverPeloTeclado'
import { useT } from '../i18n'
import { useProdutoSozinho, type ProdutoDisponivel } from './produto'
import { useFecharFora } from './useFecharFora'

/** `Providências · SR Adv` e o projeto; aqui interessa de quem sao os dados: `SR Adv`. */
export function nomeDosDados(p: Pick<ProdutoDisponivel, 'id' | 'project'>, nomeEspaco: string): string {
  if (p.id === PRODUTO_SOZINHO) return nomeEspaco
  return p.project?.name.split(' · ').pop() || p.id
}

function Marca({ id }: { id: string }) {
  if (id !== PRODUTO_SOZINHO) return <MarcaProduto produto={id} tamanho={24} />
  return (
    <span className="mark ng-marca-glifo" style={{ width: 24, height: 24, fontSize: 13 }} aria-hidden="true">
      流
    </span>
  )
}

export function SeletorDeDados({ nomeEspaco }: { nomeEspaco: string }) {
  const { t } = useT()
  const navegar = useNavigate()
  const { produto, trocar } = useProdutoSozinho()
  const [aberto, setAberto] = useState(false)
  const ref = useRef<HTMLDivElement>(null)
  useFecharFora(ref, aberto, () => setAberto(false))
  usePopoverPeloTeclado(aberto, () => setAberto(false), ref, true)
  const produtos = useQuery({
    queryKey: ['nagare', 'produtos'],
    queryFn: () => nagare<{ items: ProdutoDisponivel[] }>(PRODUTO_SOZINHO, '/integration/products'),
    staleTime: 60_000,
  })
  const lista = produtos.data?.items ?? []
  const atual = lista.find((p) => p.id === produto)

  // Produto guardado que a pessoa nao abre mais (outra conta, papel trocado): volta ao Nagare.
  useEffect(() => {
    if (produtos.isSuccess && !atual && produto !== PRODUTO_SOZINHO) trocar(PRODUTO_SOZINHO)
  }, [produtos.isSuccess, atual, produto, trocar])

  if (lista.length < 2 || !atual) return null
  const escolher = (id: string) => {
    setAberto(false)
    if (id === produto) return
    trocar(id)
    navegar(montarRota('sozinho', PRODUTO_SOZINHO, 'quadro'))
  }
  const soLe = (p: ProdutoDisponivel) => p.id !== PRODUTO_SOZINHO && p.role === 'viewer'
  const nome = nomeDosDados(atual, nomeEspaco)
  return (
    <div className="ng-dados" ref={ref}>
      <button
        type="button"
        className={`btn sm ghost${produto === PRODUTO_SOZINHO ? '' : ' ng-dados-de-fora'}`}
        aria-label={t('dados.trocar_rotulo', { nome })}
        title={t('dados.trocar')}
        aria-haspopup="menu"
        aria-expanded={aberto}
        onClick={() => setAberto(!aberto)}
      >
        <span className="ng-dados-rotulo">{t('dados.rotulo')}</span> <b>{nome}</b>
        {soLe(atual) && <span className="mini"> · {t('produto.so_leitura')}</span>}
        <Icone nome="trocar" tamanho={14} />
      </button>
      {aberto && (
        <div className="popover seletor-lista ng-dados-lista" role="menu" aria-label={t('dados.trocar')}>
          <div className="popover-titulo" aria-hidden="true">
            {t('dados.trocar')}
          </div>
          {lista.map((p) => (
            <button key={p.id} type="button" role="menuitemradio" aria-checked={p.id === produto} onClick={() => escolher(p.id)}>
              <Marca id={p.id} />
              <span>
                {nomeDosDados(p, nomeEspaco)}
                {soLe(p) && <span className="mini"> · {t('produto.so_leitura')}</span>}
              </span>
              {p.id === produto && (
                <span className="marcado">
                  <Icone nome="check" tamanho={16} />
                </span>
              )}
            </button>
          ))}
        </div>
      )}
    </div>
  )
}
