/**
 * Detalhes do cartao. O responsavel vem das pessoas `nagare.*` do produto (17/10/2026).
 *
 * NGK-209 (decisoes-nagare §30, ED1–ED3, 19/12/2026): os campos so abrem no modo edicao
 * (`edicao.ts`) e mudam o rascunho, nao o cartao; Salvar grava tudo de uma vez. Antes cada campo
 * gravava ao sair dele e cada lista ao escolher.
 */

import { useEffect, useRef, useState, type RefObject } from 'react'

import { CaixaDeLista } from '../../componentes/CaixaDeLista'
import { Obrigatorio } from '../../componentes/Obrigatorio'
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
import { vinculoDoCartao } from './casos'
import type { CamposDoCartao, EdicaoDoCartao } from './edicao'
import { LinkDoCaso, SeletorDeCaso } from './SeletorDeCaso'
import { opcoesDeTipo } from './tiposDeCartao'
import { CampoCustoDoAtraso } from '../upstream/CustoNoCartao'

export function AbaDetalhes({ quadro, edicao }: { quadro: Quadro; edicao: EdicaoDoCartao }) {
  const { t, eu } = useT()
  // O que os campos mostram: o cartao com o rascunho por cima, enquanto se edita.
  const cartao = edicao.visivel
  const editavel = edicao.editando
  const projetos = useProjetos()
  const pessoas = usePessoas()
  const vinculo = useVinculo()
  const tipos = useTiposDeCartao()
  const caso = vinculoDoCartao(cartao)
  // "+" ao lado da lista de projetos (09/11/2026): null fechado; texto, aberto com a sugestao.
  const [novoProjeto, setNovoProjeto] = useState<string | null>(null)
  // Nada grava daqui: so o rascunho muda, ate o Salvar do rodape (ED1).
  const gravar = (campos: CamposDoCartao) => edicao.mudar(campos)
  const refTitulo = useRef<HTMLInputElement & HTMLTextAreaElement>(null)
  // Ao comecar a editar o foco vai para o titulo; ao salvar sem titulo, volta para ele (NGK-168).
  useEffect(() => {
    if (edicao.editando) refTitulo.current?.focus()
  }, [edicao.editando, edicao.rodada])
  useEffect(() => {
    if (edicao.tituloFaltando) refTitulo.current?.focus()
  }, [edicao.tituloFaltando])
  const flags = eu?.flags ?? {}
  const prazoFaltando = cartao.service_class === 'fixed_date' && !cartao.due_date
  const dicaPrazo = useDicaDoCampo(t('cartao.campo.prazo'), prazoFaltando)

  return (
    // A cada entrada e saida da edicao os campos remontam com o valor do cartao (Cancelar volta tudo).
    <div className="ng-detalhes" key={edicao.rodada}>
      <CampoTexto
        rotulo="cartao.campo.titulo"
        valor={cartao.title}
        editavel={editavel}
        obrigatorio
        erro={edicao.tituloFaltando ? t('edicao.titulo_obrigatorio') : undefined}
        refCampo={refTitulo}
        gravar={(v) => gravar({ title: v.trim() })}
      />
      <CampoTexto
        rotulo="cartao.campo.descricao"
        valor={cartao.description ?? ''}
        editavel={editavel}
        multilinha
        gravar={(v) => gravar({ description: v.trim() || null })}
      />
      <div className="ng-linha-campos">
        {flags.multi_project !== false && (
          <CaixaDeLista
            rotulo={t('cartao.campo.projeto')}
            itens={itensDeProjetos(projetos.data?.items ?? [], cartao.project_id ?? '')}
            valor={cartao.project_id ?? ''}
            // OH9 (NGK-245): o cartao nao sai do projeto em espera.
            desabilitado={!editavel || Boolean(cartao.project_on_hold)}
            vazio={t('cartao.sem_projeto')}
            aoMudar={(v) => gravar({ project_id: v || null })}
            aoIncluir={editavel && !cartao.project_on_hold && podeCriarProjeto(eu, vinculo.data) ? setNovoProjeto : undefined}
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
      {editavel && cartao.project_on_hold && <p className="mini">{t('espera.nao_sai')}</p>}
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
            value={cartao.due_date?.slice(0, 10) ?? ''}
            onChange={(e) => gravar({ due_date: e.target.value || null })}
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
        gravar={(v) => gravar({ requester: v.trim() || null })}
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
          gravar={(v) => gravar({ release_note: v.trim() || null })}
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
  erro,
  refCampo,
}: {
  rotulo: Chave
  valor: string
  editavel: boolean
  gravar: (valor: string) => void
  multilinha?: boolean
  obrigatorio?: boolean
  dica?: string
  /** O erro do campo (o titulo vazio ao salvar), lido junto com ele. */
  erro?: string
  refCampo?: RefObject<HTMLInputElement & HTMLTextAreaElement>
}) {
  const { t } = useT()
  const ajuda = erro ?? dica
  const dicaDoCampo = useDicaDoCampo(t(rotulo), Boolean(ajuda))
  // O texto como se digita; o rascunho recebe a cada tecla (o Esc no meio da digitacao tambem
  // pergunta). Fora da edicao acompanha o cartao, que pode mudar pelo servidor.
  const [texto, setTexto] = useState(valor)
  useEffect(() => {
    if (!editavel) setTexto(valor)
  }, [valor, editavel])
  const mudar = (novo: string) => {
    setTexto(novo)
    gravar(novo)
  }
  const comum = {
    ...dicaDoCampo.campo,
    ref: refCampo,
    value: texto,
    disabled: !editavel,
    required: obrigatorio,
    'aria-invalid': erro ? true : undefined,
  }
  return (
    <label className="campo">
      <span>
        {t(rotulo)}
        {obrigatorio && editavel && <Obrigatorio />}
      </span>
      {multilinha ? (
        <textarea {...comum} rows={4} onChange={(e) => mudar(e.target.value)} />
      ) : (
        <input {...comum} onChange={(e) => mudar(e.target.value)} />
      )}
      {ajuda && (
        <small className={erro ? 'erro-campo' : 'mini'} {...dicaDoCampo.dica}>
          {ajuda}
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
