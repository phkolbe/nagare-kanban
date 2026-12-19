/**
 * Detalhes do cartao com edicao no lugar: cada campo grava ao sair dele (texto) ou ao escolher
 * (lista). O responsavel vem das pessoas `nagare.*` do produto (17/10/2026).
 */

import { useEffect, useState } from 'react'
import { useQueryClient } from '@tanstack/react-query'

import { useNagare } from '../../app/contexto'
import { chaves } from '../../api/nagare'
import { CaixaDeLista } from '../../componentes/CaixaDeLista'
import { Obrigatorio } from '../../componentes/Obrigatorio'
import { anunciar } from '../../componentes/anunciar'
import { useDicaDoCampo } from '../../componentes/dicaDoCampo'
import {
  CLASSES,
  TAMANHOS,
  TIPOS_DEMANDA,
  type CartaoDetalhe,
  type Quadro,
} from '../../api/tipos'
import { useT, type Chave } from '../../i18n'
import { FormProjeto } from '../projetos/FormProjeto'
import { itensDePessoas, itensDeProjetos, podeCriarProjeto } from '../projetos/listas'
import { usePessoas, useProjetos, useTiposDeCartao, useVinculo } from '../quadro/consultas'
import { useAcaoNoCartao } from './acoes'
import { vinculoDoCartao } from './casos'
import { LinkDoCaso, SeletorDeCaso } from './SeletorDeCaso'
import { opcoesDeTipo } from './tiposDeCartao'
import { CampoCustoDoAtraso } from '../upstream/CustoNoCartao'

type Campos = Partial<
  Pick<
    CartaoDetalhe,
    | 'title'
    | 'description'
    | 'project_id'
    | 'service_class'
    | 'assignee_id'
    | 'requester'
    | 'size'
    | 'value_area'
    | 'demand_type'
    | 'due_date'
    | 'tags'
    | 'custom_fields'
    | 'release_note'
    | 'case_id'
    | 'case_label'
    | 'client_id'
    | 'client_name'
    | 'cod_value'
    | 'cod_urgency'
    | 'cod_weekly'
  >
>

export function AbaDetalhes({ cartao, quadro, editavel }: { cartao: CartaoDetalhe; quadro: Quadro; editavel: boolean }) {
  const { t, eu } = useT()
  const produto = useNagare().produto
  const queryClient = useQueryClient()
  const projetos = useProjetos()
  const pessoas = usePessoas()
  const vinculo = useVinculo()
  const tipos = useTiposDeCartao()
  const caso = vinculoDoCartao(cartao)
  // "+" ao lado da lista de projetos (09/11/2026): null fechado; texto, aberto com a sugestao.
  const [novoProjeto, setNovoProjeto] = useState<string | null>(null)
  const acao = useAcaoNoCartao<CartaoDetalhe>(cartao)
  const gravar = (campos: Campos) =>
    acao.mutate(
      { caminho: `/cards/${cartao.id}`, metodo: 'PATCH', corpo: campos },
      {
        onSuccess: (atualizado) => {
          queryClient.setQueryData<CartaoDetalhe>(chaves.cartao(produto, cartao.id), (antes) =>
            antes ? { ...antes, ...atualizado } : antes,
          )
          // Grava ao sair do campo: o leitor de tela ouve que gravou (WCAG 4.1.3, NGK-168).
          anunciar(t('a11y.salvo'))
        },
      },
    )
  const flags = eu?.flags ?? {}
  const prazoFaltando = cartao.service_class === 'fixed_date' && !cartao.due_date
  const dicaPrazo = useDicaDoCampo(t('cartao.campo.prazo'), prazoFaltando)

  return (
    <div className="ng-detalhes">
      <CampoTexto rotulo="cartao.campo.titulo" valor={cartao.title} editavel={editavel} obrigatorio gravar={(v) => gravar({ title: v })} />
      <CampoTexto
        rotulo="cartao.campo.descricao"
        valor={cartao.description ?? ''}
        editavel={editavel}
        multilinha
        gravar={(v) => gravar({ description: v || null })}
      />
      <div className="ng-linha-campos">
        {flags.multi_project !== false && (
          <CaixaDeLista
            rotulo={t('cartao.campo.projeto')}
            itens={itensDeProjetos(projetos.data?.items ?? [], cartao.project_id ?? '')}
            valor={cartao.project_id ?? ''}
            desabilitado={!editavel}
            vazio={t('cartao.sem_projeto')}
            aoMudar={(v) => gravar({ project_id: v || null })}
            aoIncluir={editavel && podeCriarProjeto(eu, vinculo.data) ? setNovoProjeto : undefined}
            rotuloIncluir={t('projetos.novo')}
          />
        )}
        <CaixaDeLista
          rotulo={t('cartao.campo.responsavel')}
          // Quem ja estava no cartao continua visivel, mesmo fora da lista atual.
          itens={itensDePessoas(pessoas.data?.people ?? [], { id: cartao.assignee_id, nome: cartao.assignee_name })}
          valor={cartao.assignee_id ?? ''}
          desabilitado={!editavel}
          vazio={t('cartao.sem_responsavel')}
          aoMudar={(v) => gravar({ assignee_id: v || null })}
        />
      </div>
      <div className="ng-linha-campos">
        {flags.service_classes !== false && (
          <CampoLista
            rotulo="cartao.campo.classe"
            valor={cartao.service_class}
            editavel={editavel}
            opcoes={CLASSES.map((c) => ({ valor: c, texto: t(`classe.${c}`) }))}
            dica={t(`classe.${cartao.service_class}.politica`)}
            gravar={(v) => gravar({ service_class: v as CartaoDetalhe['service_class'] })}
          />
        )}
        <label className="campo">
          <span>{t('cartao.campo.prazo')}</span>
          <input
            type="date"
            {...dicaPrazo.campo}
            aria-invalid={prazoFaltando || undefined}
            disabled={!editavel}
            defaultValue={cartao.due_date?.slice(0, 10) ?? ''}
            key={cartao.due_date ?? 'sem-prazo'}
            onBlur={(e) => {
              const novo = e.target.value || null
              if (novo !== (cartao.due_date?.slice(0, 10) ?? null)) gravar({ due_date: novo })
            }}
          />
          {prazoFaltando && (
            <small className="erro-campo" {...dicaPrazo.dica}>
              {t('cartao.prazo_faltando')}
            </small>
          )}
        </label>
      </div>
      <div className="ng-linha-campos">
        <CampoLista
          rotulo="cartao.campo.tipo"
          valor={cartao.demand_type}
          editavel={editavel}
          opcoes={TIPOS_DEMANDA.map((x) => ({ valor: x, texto: t(`tipo_demanda.${x}`) }))}
          dica={t(`tipo_demanda.${cartao.demand_type}.dica`)}
          gravar={(v) => gravar({ demand_type: v as CartaoDetalhe['demand_type'] })}
        />
        <CampoLista
          rotulo="cartao.campo.area"
          valor={cartao.value_area}
          editavel={editavel}
          opcoes={opcoesDeTipo(tipos.data?.items, cartao.value_area, t)}
          gravar={(v) => gravar({ value_area: v })}
        />
        <CampoLista
          rotulo="cartao.campo.tamanho"
          valor={cartao.size ?? ''}
          editavel={editavel}
          opcoes={[{ valor: '', texto: '—' }, ...TAMANHOS.map((x) => ({ valor: x, texto: x.toUpperCase() }))]}
          gravar={(v) => gravar({ size: (v || null) as CartaoDetalhe['size'] })}
        />
      </div>
      {/* NGK-150 (UP1): o custo do atraso e o CD3, so no upstream e com a flag ligada. */}
      <CampoCustoDoAtraso cartao={cartao} editavel={editavel} gravar={gravar} />
      {/* PPLAT-310: o caso do SR Adv (o cliente vem dele) e o link para a pagina do caso. */}
      {editavel ? (
        <SeletorDeCaso valor={caso} aoMudar={(novo) => gravar(novo)} />
      ) : null}
      <LinkDoCaso vinculo={caso} url={cartao.case_url} />
      <CampoTexto
        rotulo="cartao.campo.solicitante"
        valor={cartao.requester ?? ''}
        editavel={editavel}
        gravar={(v) => gravar({ requester: v || null })}
      />
      <CampoTexto
        rotulo="cartao.campo.etiquetas"
        valor={cartao.tags.join(', ')}
        editavel={editavel}
        dica={t('cartao.etiquetas_dica')}
        gravar={(v) =>
          gravar({
            tags: [...new Set(v.split(',').map((x) => x.trim()).filter(Boolean))],
          })
        }
      />
      {/* F3 DevOps (NGK-135, DVO-12): a nota de versao, opcional; sem ela as notas usam o titulo. */}
      {flags.devops_delivery_metrics === true && (
        <CampoTexto
          rotulo="cartao.campo.nota_de_versao"
          valor={cartao.release_note ?? ''}
          editavel={editavel}
          multilinha
          dica={t('cartao.nota_de_versao_dica')}
          gravar={(v) => gravar({ release_note: v || null })}
        />
      )}
      {flags.custom_fields !== false && (
        <CamposPersonalizados cartao={cartao} editavel={editavel} gravar={(campos) => gravar({ custom_fields: campos })} />
      )}
      <p className="mini">{t('cartao.quadro', { quadro: quadro.name })}</p>
      {novoProjeto !== null && (
        <FormProjeto
          projeto={null}
          nomeSugerido={novoProjeto}
          fechar={() => setNovoProjeto(null)}
          criado={(p) => gravar({ project_id: p.id })}
        />
      )}
    </div>
  )
}

function CampoTexto({
  rotulo,
  valor,
  editavel,
  gravar,
  multilinha = false,
  obrigatorio = false,
  dica,
}: {
  rotulo: Chave
  valor: string
  editavel: boolean
  gravar: (valor: string) => void
  multilinha?: boolean
  obrigatorio?: boolean
  dica?: string
}) {
  const { t } = useT()
  const dicaDoCampo = useDicaDoCampo(t(rotulo), Boolean(dica))
  const [texto, setTexto] = useState(valor)
  useEffect(() => setTexto(valor), [valor])
  const sair = () => {
    const limpo = texto.trim()
    if (obrigatorio && !limpo) return setTexto(valor)
    if (limpo !== valor.trim()) gravar(limpo)
  }
  return (
    <label className="campo">
      <span>
        {t(rotulo)}
        {obrigatorio && editavel && <Obrigatorio />}
      </span>
      {multilinha ? (
        <textarea {...dicaDoCampo.campo} value={texto} rows={4} disabled={!editavel} required={obrigatorio} onChange={(e) => setTexto(e.target.value)} onBlur={sair} />
      ) : (
        <input {...dicaDoCampo.campo} value={texto} disabled={!editavel} required={obrigatorio} onChange={(e) => setTexto(e.target.value)} onBlur={sair} />
      )}
      {dica && (
        <small className="mini" {...dicaDoCampo.dica}>
          {dica}
        </small>
      )}
    </label>
  )
}

function CampoLista({
  rotulo,
  valor,
  editavel,
  opcoes,
  gravar,
  dica,
}: {
  rotulo: Chave
  valor: string
  editavel: boolean
  opcoes: { valor: string; texto: string }[]
  gravar: (valor: string) => void
  dica?: string
}) {
  const { t } = useT()
  const dicaDoCampo = useDicaDoCampo(t(rotulo), Boolean(dica))
  return (
    <label className="campo">
      <span>{t(rotulo)}</span>
      <select {...dicaDoCampo.campo} value={valor} disabled={!editavel} onChange={(e) => e.target.value !== valor && gravar(e.target.value)}>
        {opcoes.map((o) => (
          <option key={o.valor || 'vazio'} value={o.valor}>
            {o.texto}
          </option>
        ))}
      </select>
      {dica && (
        <small className="mini" {...dicaDoCampo.dica}>
          {dica}
        </small>
      )}
    </label>
  )
}

/** Campos livres (chave e valor). O vinculo com a Pampufa (`pampufa`) e da integracao: so leitura. */
function CamposPersonalizados({
  cartao,
  editavel,
  gravar,
}: {
  cartao: CartaoDetalhe
  editavel: boolean
  gravar: (campos: Record<string, unknown>) => void
}) {
  const { t } = useT()
  const [nova, setNova] = useState({ chave: '', valor: '' })
  const livres = Object.entries(cartao.custom_fields ?? {}).filter(([chave]) => chave !== 'pampufa')
  const comTudo = (livresNovos: [string, unknown][]) => ({
    ...Object.fromEntries(livresNovos),
    ...(cartao.custom_fields?.pampufa ? { pampufa: cartao.custom_fields.pampufa } : {}),
  })
  return (
    <fieldset className="ng-personalizados">
      <legend>{t('cartao.campos_personalizados')}</legend>
      {livres.length === 0 && <p className="mini">{t('cartao.sem_campos')}</p>}
      {livres.map(([chave, valor]) => (
        <div key={chave} className="ng-par">
          <span className="mono">{chave}</span>
          <span>{typeof valor === 'string' ? valor : JSON.stringify(valor)}</span>
          {editavel && (
            <button
              type="button"
              className="link"
              aria-label={`${t('comum.remover')}: ${chave}`}
              onClick={() => gravar(comTudo(livres.filter(([k]) => k !== chave)))}
            >
              {t('comum.remover')}
            </button>
          )}
        </div>
      ))}
      {editavel && (
        <form
          className="ng-par"
          onSubmit={(e) => {
            e.preventDefault()
            const chave = nova.chave.trim()
            if (!chave || chave === 'pampufa') return
            gravar(comTudo([...livres.filter(([k]) => k !== chave), [chave, nova.valor]]))
            setNova({ chave: '', valor: '' })
          }}
        >
          <input
            placeholder={t('cartao.campo_chave')}
            aria-label={t('cartao.campo_chave')}
            value={nova.chave}
            onChange={(e) => setNova({ ...nova, chave: e.target.value })}
          />
          <input
            placeholder={t('cartao.campo_valor')}
            aria-label={t('cartao.campo_valor')}
            value={nova.valor}
            onChange={(e) => setNova({ ...nova, valor: e.target.value })}
          />
          <button className="btn sm sec" type="submit" disabled={!nova.chave.trim()}>
            {t('comum.adicionar')}
          </button>
        </form>
      )}
    </fieldset>
  )
}
