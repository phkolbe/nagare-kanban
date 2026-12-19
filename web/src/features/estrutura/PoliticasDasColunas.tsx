/**
 * Politicas das colunas na estrutura do quadro (NGK-159, decisoes-nagare §27, PE1, PE2 e PE5).
 *
 * Um interruptor, que nasce desligado, liga as politicas no quadro. Ligado, cada coluna (menos a
 * de entrega, de onde o cartao nao sai para a frente) ganha uma ficha com ate 5 criterios de
 * saida, gravados ao sair do campo. Coluna padrao vazia mostra "Usar a sugestao": nada e
 * preenchido sozinho, e o administrador edita ou apaga o que veio.
 */

import { useState } from 'react'
import { useQuery } from '@tanstack/react-query'

import { useNagare } from '../../app/contexto'
import { nagare } from '../../api/nagare'
import type { Coluna, Quadro } from '../../api/tipos'
import { useT } from '../../i18n'

const MAX_CRITERIOS = 5

interface Sugestao {
  column_id: string
  column: string
  criteria: string[]
}

function limpar(itens: string[]): string[] {
  const out: string[] = []
  for (const item of itens) {
    const texto = item.split(/\s+/).filter(Boolean).join(' ')
    if (texto && !out.includes(texto)) out.push(texto)
  }
  return out
}

export function PoliticasDasColunas({
  quadro,
  colunas,
  gravarQuadro,
  gravarColuna,
}: {
  quadro: Quadro
  colunas: Coluna[]
  gravarQuadro: (corpo: Partial<Quadro>) => void
  gravarColuna: (coluna: Coluna, criterios: string[]) => void
}) {
  const { t } = useT()
  const produto = useNagare().produto
  const ligado = Boolean(quadro.explicit_policies)
  const sugestoes = useQuery({
    queryKey: ['nagare', produto, 'quadro', quadro.id, 'sugestoes-de-criterios'],
    queryFn: () => nagare<{ items: Sugestao[] }>(produto, `/boards/${quadro.id}/exit-criteria/suggestions`),
    enabled: ligado,
    staleTime: Infinity,
  })
  const comSaida = colunas.filter((c) => c.kind !== 'done')
  return (
    <section className="ng-secao">
      <h3 className="ng-subtitulo">{t('politica.secao')}</h3>
      <label className="ng-alternar">
        <input
          type="checkbox"
          aria-describedby="ng-dica-politicas"
          checked={ligado}
          disabled={quadro.read_only}
          onChange={(e) => gravarQuadro({ explicit_policies: e.target.checked })}
        />
        {t('politica.ligar')}
      </label>
      {/* Uma linha de ajuda por vez: desligado, o que e; ligado, o limite. */}
      <p className="mini" id="ng-dica-politicas">
        {ligado ? t('politica.limite', { max: MAX_CRITERIOS }) : t('politica.ligar_dica')}
      </p>
      {ligado && (
        <>
          <div className="ng-politicas">
            {comSaida.map((coluna) => (
              <FichaDaColuna
                key={`${coluna.id}-${JSON.stringify(coluna.exit_criteria ?? [])}`}
                coluna={coluna}
                sugestao={sugestoes.data?.items.find((s) => s.column_id === coluna.id)?.criteria}
                desabilitado={quadro.read_only}
                gravar={(criterios) => gravarColuna(coluna, criterios)}
              />
            ))}
          </div>
        </>
      )}
    </section>
  )
}

function FichaDaColuna({
  coluna,
  sugestao,
  desabilitado,
  gravar,
}: {
  coluna: Coluna
  sugestao: string[] | undefined
  desabilitado: boolean
  gravar: (criterios: string[]) => void
}) {
  const { t } = useT()
  const gravados = coluna.exit_criteria ?? []
  const [itens, setItens] = useState<string[]>(gravados)
  const [foco, setFoco] = useState<number | null>(null)
  const salvar = (lista: string[]) => {
    const limpa = limpar(lista)
    if (JSON.stringify(limpa) !== JSON.stringify(gravados)) gravar(limpa)
    else setItens(limpa)
  }
  const vazia = itens.length === 0
  return (
    <div className="ng-politica" style={{ borderTopColor: coluna.color ?? undefined }}>
      <div className="ng-politica-cab">
        <b>{coluna.name}</b>
        {vazia && sugestao && !desabilitado && (
          <button
            type="button"
            className="link mini"
            title={t('politica.usar_sugestao_dica', { criterios: sugestao.join('; ') })}
            onClick={() => gravar(sugestao)}
          >
            {t('politica.usar_sugestao')}
          </button>
        )}
      </div>
      {vazia && <p className="mini ng-politica-vazia">{t('politica.coluna_sem')}</p>}
      <ol className="ng-politica-itens">
        {itens.map((item, i) => (
          <li key={i}>
            <input
              value={item}
              maxLength={120}
              autoFocus={foco === i}
              placeholder={t('politica.exemplo')}
              aria-label={t('politica.criterio_rotulo', { n: i + 1, coluna: coluna.name })}
              disabled={desabilitado}
              onChange={(e) => setItens(itens.map((x, j) => (j === i ? e.target.value : x)))}
              onBlur={() => salvar(itens)}
              onKeyDown={(e) => {
                if (e.key === 'Enter') e.currentTarget.blur()
              }}
            />
            <button
              type="button"
              className="ng-politica-remover"
              aria-label={t('politica.remover', { n: i + 1, coluna: coluna.name })}
              disabled={desabilitado}
              // Sem perder o foco antes do clique: o campo nao grava uma lista que ja vai mudar.
              onMouseDown={(e) => e.preventDefault()}
              onClick={() => salvar(itens.filter((_, j) => j !== i))}
            >
              <span aria-hidden="true">×</span>
            </button>
          </li>
        ))}
      </ol>
      {itens.length < MAX_CRITERIOS && !desabilitado && (
        <button
          type="button"
          className="link mini"
          onClick={() => {
            setFoco(itens.length)
            setItens([...itens, ''])
          }}
        >
          {t('politica.novo')}
        </button>
      )}
    </div>
  )
}
