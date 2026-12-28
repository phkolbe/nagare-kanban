/**
 * O cartao na gaveta lateral: detalhes (modo edicao, NGK-209), tarefas, historico, bloqueios e
 * comentarios, mais mover, abrir envelope e arquivar. Cartao de providencia mostra onde
 * resolver; arquivar descarta a providencia (decisao de 16/10/2026).
 *
 * O conteudo (`ConteudoDoCartao`) e o mesmo da pagina propria do cartao (24/11/2026); a gaveta
 * ganha "Abrir em pagina" e "Copiar link", pelo endereco da chave.
 *
 * NGK-209 (decisoes-nagare §30, ED1–ED6, 19/12/2026): a aba Detalhes so grava no Salvar do modo
 * edicao (`edicao.tsx`). Com alteracao nao salva, o X, o Esc, o clique fora da gaveta, as outras
 * abas, as acoes do topo e os links perguntam antes; o clique fora, sem alteracao, fecha a gaveta.
 *
 * NGK-210 (decisoes-nagare §31, CB1–CB4, 19/12/2026): as acoes com icone e texto, os links so
 * com icone ao lado do X e as abas sublinhadas, com a contagem em selo.
 */

import { useId, useState, type ReactNode } from 'react'
import { useQueryClient } from '@tanstack/react-query'
import { Link, useHref, useLocation } from 'react-router-dom'
import { Aviso, Carregando, ErroDeApi, Tag } from '@pampufa/ui'

import { useNagare } from '../../app/contexto'
import { chaves } from '../../api/nagare'
import type { Cartao, CartaoDetalhe, Coluna, Quadro, SituacaoWip } from '../../api/tipos'
import { useAvisos } from '../../componentes/Avisos'
import { copiar } from '../../componentes/copiar'
import { setasNoGrupo, tabDoGrupo } from '../../componentes/setasNoGrupo'
import { Gaveta, Janela } from '../../componentes/Sobreposicao'
import { useT } from '../../i18n'
import { AbaIa, FUNCOES_DO_CARTAO } from '../ia/AbaIa'
import { useIa } from '../ia/ia'
import { destinosDoMenu, paradoPelaEspera, providenciaDo, regrasDo, validarDestino } from '../quadro/regras'
import { BarraDoTempo, SeloDoTempo, useTempoDoCartao } from '../quadro/TempoDoCartao'
import { AbaBloqueios } from './AbaBloqueios'
import { useAcaoNoCartao, useCartao } from './acoes'
import { AbaComentarios } from './AbaComentarios'
import { AbaDetalhes } from './AbaDetalhes'
import { PerguntaAoSair, RodapeDaEdicao, useEdicaoDoCartao, type EdicaoDoCartao } from './edicao'
import { BotaoDescartar } from '../upstream/CustoNoCartao'
import { AbaEntrega } from './AbaEntrega'
import { AbaHoras } from './AbaHoras'
import { AbaHistorico } from './AbaHistorico'
import { AbaTarefas } from './AbaTarefas'
import { useNoProduto } from './cancelar'
import { FaixaDeCancelada } from './CancelarTarefa'
import { IconeDoCartao } from './IconeDoCartao'

type Aba = 'detalhes' | 'tarefas' | 'horas' | 'historico' | 'entrega' | 'bloqueios' | 'comentarios' | 'ia'

export function GavetaCartao({
  cartaoId,
  quadro,
  colunas,
  wip,
  podeEditar,
  fechar,
  mover,
  idadeDias,
}: {
  cartaoId: string
  quadro: Quadro
  colunas: Coluna[]
  wip: SituacaoWip
  podeEditar: boolean
  fechar: () => void
  mover: (cartao: Cartao, destino: string) => void
  /** A idade do cartao como o quadro mostra (desde o compromisso); sem ela, a do cartao. */
  idadeDias?: number | null
}) {
  const { t } = useT()
  const cartao = useCartao(cartaoId)

  if (cartao.isPending) {
    return (
      <Gaveta titulo={t('comum.carregando')} fechar={fechar}>
        <Carregando texto={t('comum.carregando')} />
      </Gaveta>
    )
  }
  if (cartao.isError) {
    return (
      <Gaveta titulo={t('cartao.titulo_erro')} fechar={fechar}>
        <ErroDeApi erro={cartao.error} />
      </Gaveta>
    )
  }
  return (
    <GavetaComCartao
      key={cartao.data.id}
      cartao={cartao.data}
      quadro={quadro}
      colunas={colunas}
      wip={wip}
      podeEditar={podeEditar}
      fechar={fechar}
      mover={mover}
      idadeDias={idadeDias}
    />
  )
}

/** A gaveta com o cartao ja carregado: o modo edicao segura o X, o Esc e o clique fora (ED2). */
function GavetaComCartao({
  cartao: c,
  quadro,
  colunas,
  wip,
  podeEditar,
  fechar,
  mover,
  idadeDias,
}: {
  cartao: CartaoDetalhe
  quadro: Quadro
  colunas: Coluna[]
  wip: SituacaoWip
  podeEditar: boolean
  fechar: () => void
  mover: (cartao: Cartao, destino: string) => void
  idadeDias?: number | null
}) {
  const edicao = useEdicaoDoCartao(c)
  const sair = () => edicao.sair(fechar)
  return (
    <Gaveta titulo={`${c.key} · ${c.title}`} fechar={sair} aoClicarFora={sair}>
      <ConteudoDoCartao
        cartao={c}
        edicao={edicao}
        quadro={quadro}
        colunas={colunas}
        wip={wip}
        podeEditar={podeEditar}
        mover={mover}
        idadeDias={idadeDias}
        arquivado={fechar}
        links={<LinksDoCartao cartao={c} />}
      />
    </Gaveta>
  )
}

/**
 * O cartao por inteiro, na gaveta e na pagina propria (24/11/2026): cabecalho com os sinais e o
 * tempo frente ao SLE, as acoes (mover, envelope, arquivar), a providencia e as abas.
 */
export function ConteudoDoCartao({
  cartao: c,
  edicao,
  quadro,
  colunas,
  wip,
  podeEditar,
  mover,
  idadeDias,
  arquivado,
  links,
  naPagina = false,
}: {
  cartao: CartaoDetalhe
  /** O modo edicao da aba Detalhes (NGK-209), de quem abre o cartao: a gaveta ou a pagina. */
  edicao: EdicaoDoCartao
  quadro: Quadro
  colunas: Coluna[]
  wip: SituacaoWip
  podeEditar: boolean
  mover: (cartao: Cartao, destino: string) => void
  /**
   * A idade do selo e da barra, a mesma do cartao no quadro (`GET /boards/{id}/view`: desde o
   * compromisso, ou desde a entrada antes dele). O detalhe do cartao conta desde a criacao.
   */
  idadeDias?: number | null
  /** Depois de arquivar: a gaveta fecha, a pagina volta ao quadro. */
  arquivado: () => void
  /** "Abrir em pagina" e "Copiar link" (na gaveta) ou so o "Copiar link" (na pagina). */
  links?: ReactNode
  naPagina?: boolean
}) {
  const { t, eu, dataHora } = useT()
  const [aba, setAba] = useState<Aba>('detalhes')
  // As abas e o painel ligados por id (aria-controls/aria-labelledby, NGK-168).
  const idAbas = useId()
  const [menu, setMenu] = useState(false)
  const [arquivar, setArquivar] = useState(false)
  const tempo = useTempoDoCartao(idadeDias !== undefined ? idadeDias : c.age_days, quadro.sle_days)
  const lacrado = c.envelope_state === 'sealed'
  const providencia = providenciaDo(c)
  const noProduto = useNoProduto()
  const editavel = podeEditar && !c.archived
  const regras = regrasDo(quadro, c.project_on_hold ? [c.project_on_hold] : [])
  const emEspera = paradoPelaEspera(c, regras)
  // Os campos da aba Detalhes abrem pelo Editar (ED1); o envelope lacrado nao se edita.
  const editaDetalhes = editavel && !lacrado
  // A aba da IA (NGK-190 a NGK-197) so aparece com alguma funcao do cartao ligada (PS3).
  const ia = useIa()
  const abas: Aba[] = [
    'detalhes',
    'tarefas',
    'horas',
    ...(eu?.flags.card_history !== false ? (['historico'] as const) : []),
    // F1 DevOps (NGK-133): so com a flag ligada (desligada nos produtos da Pampufa, DV11).
    ...(eu?.flags.devops_events === true ? (['entrega'] as const) : []),
    'bloqueios',
    'comentarios',
    ...(FUNCOES_DO_CARTAO.some((f) => ia.liga(f)) ? (['ia'] as const) : []),
  ]
  const bloqueio = c.blockers.find((b) => !b.ended_at)

  return (
    <>
      <header className={naPagina ? 'ng-gaveta-topo ng-pagina-cartao-topo' : 'ng-gaveta-topo'}>
        {links && (
          // CB2: os links em icones no canto, ao lado do X; com alteracao nao salva, perguntam (ED2).
          <div className="ng-topo-links" onClickCapture={edicao.guardarClique}>
            {links}
          </div>
        )}
        <div className={links ? 'ng-gaveta-chips ng-chips-com-links' : 'ng-gaveta-chips'}>
          <span className="ng-chave">{c.key}</span>
          {eu?.flags.service_classes !== false && <span className={`ng-classe classe-${c.service_class}`}>{t(`classe.${c.service_class}`)}</span>}
          {c.project_key && <Tag>{c.project_key}</Tag>}
          {c.column_name && <Tag cor="azul">{c.column_name}</Tag>}
          {lacrado && <Tag cor="ouro">{t('cartao.lacrado')}</Tag>}
          {bloqueio && <Tag cor="vermelho">{t('cartao.bloqueado')}</Tag>}
          {c.archived && (noProduto && c.exit_kind ? <Tag cor="vermelho">{t('cancelar.marca')}</Tag> : <Tag>{t('cartao.arquivado')}</Tag>)}
          {tempo && !c.delivered_at && <SeloDoTempo {...tempo} />}
        </div>
        {tempo && !c.delivered_at && !lacrado && tempo.tempo.fracao != null && (
          <div className="ng-tempo-linha">
            <BarraDoTempo tempo={tempo.tempo} />
          </div>
        )}
        {naPagina ? (
          <h1 className="ng-gaveta-titulo ng-pagina-cartao-titulo">{lacrado ? t('cartao.lacrado') : c.title}</h1>
        ) : (
          <h2 className="ng-gaveta-titulo">{lacrado ? t('cartao.lacrado') : c.title}</h2>
        )}
        <p className="mini">
          {t('cartao.criado_em', { quando: dataHora(c.created_at) })}
          {c.committed_at && ` · ${t('cartao.compromissado_em', { quando: dataHora(c.committed_at) })}`}
          {c.delivered_at && ` · ${t('cartao.entregue_em', { quando: dataHora(c.delivered_at) })}`}
        </p>
        {editavel && (
          // Com alteracao nao salva, cada acao e link daqui pergunta antes (ED2).
          <div className="acoes" onClickCapture={edicao.guardarClique}>
            {editavel && !lacrado && !c.delivered_at && (
              <button type="button" className="btn sm" aria-haspopup="dialog" onClick={() => setMenu(true)}>
                <IconeDoCartao nome="mover" />
                {t('cartao.mover')}
              </button>
            )}
            {/* ED1: o Editar tambem em cima, sem rolar ate o rodape; leva a aba Detalhes. */}
            {editaDetalhes && !edicao.editando && (
              <button
                type="button"
                className="btn sm sec"
                onClick={() => {
                  setAba('detalhes')
                  edicao.editar()
                }}
              >
                <IconeDoCartao nome="editar" />
                {t('comum.editar')}
              </button>
            )}
            {editavel && lacrado && eu?.flags.envelope !== false && <AbrirEnvelope cartao={c} />}
            {/* PPLAT-568: prazo judicial nao sai do quadro sem motivo; so pelo Cancelar. */}
            {editavel && !(c.judicial && !c.delivered_at) && (
              <button type="button" className="btn sm ghost" onClick={() => setArquivar(true)}>
                <IconeDoCartao nome="arquivar" />
                {t('cartao.arquivar')}
              </button>
            )}
            {/* NGK-150 (UP5): sair do quadro com motivo, descartado ou abortado. */}
            {editavel && !lacrado && <BotaoDescartar cartao={c} feito={arquivado} />}
          </div>
        )}
      </header>

      <FaixaDeCancelada cartao={c} podeEditar={podeEditar} />

      {providencia && !c.archived && (
        <Aviso tipo={providencia.resolvidaNaOrigem ? 'alerta' : 'info'}>
          <b>{t('cartao.providencia_titulo')}</b>{' '}
          {providencia.resolvidaNaOrigem ? t('cartao.providencia_resolvida') : t('cartao.providencia_texto')}
          {providencia.url && (
            <>
              {' '}
              <a href={providencia.url}>{t('cartao.resolver_em')}</a>
            </>
          )}
        </Aviso>
      )}

      <div className="abas ng-abas-cartao" role="tablist" aria-label={t('cartao.abas')} onKeyDown={setasNoGrupo}>
        {abas.map((nome) => (
          <button
            key={nome}
            type="button"
            role="tab"
            id={`${idAbas}-${nome}`}
            aria-selected={aba === nome}
            aria-controls={`${idAbas}-painel`}
            tabIndex={tabDoGrupo(aba === nome)}
            // Outra aba sai da edicao: com alteracao nao salva, pergunta antes (ED2, ED3).
            onClick={() => nome !== aba && edicao.sair(() => setAba(nome))}
          >
            {t(`cartao.aba.${nome}`)}
            {/* O espaco antes do selo e para o leitor de tela ("Tarefas 1/5"); no flex ele nao aparece. */}
            {nome === 'tarefas' && c.tasks.length > 0 && ' '}
            {nome === 'tarefas' && c.tasks.length > 0 && (
              <span className="ng-aba-selo">
                {c.tasks.filter((x) => x.is_done).length}/{c.tasks.length}
              </span>
            )}
            {nome === 'comentarios' && c.comments.length > 0 && ' '}
            {nome === 'comentarios' && c.comments.length > 0 && <span className="ng-aba-selo">{c.comments.length}</span>}
            {/* CB3: a bolinha vermelha diz que ha bloqueio aberto; o leitor de tela ouve "Bloqueado". */}
            {nome === 'bloqueios' && bloqueio && (
              <span className="ng-aba-ponto" title={t('cartao.bloqueado')}>
                <span className="visualmente-oculto"> ({t('cartao.bloqueado')})</span>
              </span>
            )}
            {nome === 'entrega' && c.delivery?.proposal && (
              <span className="ng-aba-marca" title={t('entrega.tem_proposta')}>
                <span aria-hidden="true"> •</span>
                <span className="visualmente-oculto"> ({t('entrega.tem_proposta')})</span>
              </span>
            )}
          </button>
        ))}
      </div>
      <div className="ng-gaveta-aba" role="tabpanel" id={`${idAbas}-painel`} aria-labelledby={`${idAbas}-${aba}`}>
        {/* Na pagina o titulo e h1 e as abas usam h3: o h2 oculto evita o salto (WCAG 1.3.1, NGK-168). */}
        {naPagina && <h2 className="visualmente-oculto">{t(`cartao.aba.${aba}`)}</h2>}
        {aba === 'detalhes' && <AbaDetalhes quadro={quadro} edicao={edicao} />}
        {aba === 'tarefas' && <AbaTarefas cartao={c} editavel={editavel} />}
        {aba === 'horas' && <AbaHoras cartao={c} editavel={editavel} />}
        {aba === 'historico' && <AbaHistorico cartao={c} />}
        {aba === 'entrega' && <AbaEntrega cartao={c} quadro={quadro} colunas={colunas} podeMover={editavel && !lacrado} />}
        {aba === 'bloqueios' && <AbaBloqueios cartao={c} editavel={editavel} />}
        {aba === 'ia' && <AbaIa cartao={c} editavel={editavel && !lacrado} />}
        {aba === 'comentarios' && <AbaComentarios cartao={c} podeComentar={Boolean(eu?.capabilities.manage_cards)} />}
      </div>
      {aba === 'detalhes' && editaDetalhes && <RodapeDaEdicao edicao={edicao} />}
      <PerguntaAoSair edicao={edicao} />

      {menu && (
        <Janela titulo={t('mover.titulo', { chave: c.key })} fechar={() => setMenu(false)} largura={420}>
          {emEspera ? (
            <Aviso tipo="alerta">{t('mover.projeto_em_espera')}</Aviso>
          ) : (
            <p className="mini">{t(regras.volta ? 'mover.para_frente_ou_devolver' : 'mover.so_para_frente')}</p>
          )}
          <ul className="ng-lista-destinos">
            {(emEspera ? [] : destinosDoMenu(c, colunas, regras)).map((coluna) => {
              const veredito = validarDestino(c, coluna.id, colunas, wip, regras)
              return (
                <li key={coluna.id}>
                  <button
                    type="button"
                    className={`ng-destino ${veredito.estado}`}
                    disabled={veredito.estado === 'invalido'}
                    onClick={() => {
                      setMenu(false)
                      mover(c, coluna.id)
                    }}
                  >
                    <b>{coluna.name}</b>
                    {veredito.motivo && <span className="mini"> — {t(veredito.motivo)}</span>}
                  </button>
                </li>
              )
            })}
          </ul>
        </Janela>
      )}
      {arquivar && <ConfirmarArquivar cartao={c} comProvidencia={Boolean(providencia)} fechar={() => setArquivar(false)} feito={arquivado} />}
    </>
  )
}

/** O endereco do cartao: o caminho do roteador e o completo (com o servidor), para colar num chat. */
export function useEnderecoDoCartao(chave: string): { caminho: string; completo: string } {
  const { rotaDoCartao } = useNagare()
  const caminho = rotaDoCartao(chave)
  const href = useHref(caminho)
  return { caminho, completo: `${window.location.origin}${href}` }
}

export function CopiarLink({ chave }: { chave: string }) {
  const { t } = useT()
  const avisar = useAvisos()
  const { completo } = useEnderecoDoCartao(chave)
  return (
    <button
      type="button"
      className="ng-icone-btn"
      aria-label={t('cartao.copiar_link')}
      title={t('cartao.copiar_link_dica')}
      onClick={() =>
        void copiar(completo).then((ok) =>
          avisar(t(ok ? 'cartao.link_copiado' : 'cartao.link_nao_copiado', { url: completo }), ok ? 'ok' : 'info'),
        )
      }
    >
      <IconeDoCartao nome="link" tamanho={17} />
    </button>
  )
}

/** Na gaveta: abrir a pagina do cartao (a volta leva ao quadro como estava) e copiar o link. */
function LinksDoCartao({ cartao }: { cartao: CartaoDetalhe }) {
  const { t } = useT()
  const local = useLocation()
  const { caminho } = useEnderecoDoCartao(cartao.key)
  // A volta da pagina leva ao quadro com os filtros de agora, sem a gaveta aberta.
  const busca = new URLSearchParams(local.search)
  busca.delete('cartao')
  const sufixo = busca.toString()
  const de = `${local.pathname}${sufixo ? `?${sufixo}` : ''}`
  return (
    <>
      <Link
        className="ng-icone-btn"
        to={caminho}
        state={{ de }}
        aria-label={t('cartao.abrir_pagina')}
        title={t('cartao.abrir_pagina_dica')}
      >
        <IconeDoCartao nome="abrir" tamanho={17} />
      </Link>
      <CopiarLink chave={cartao.key} />
    </>
  )
}

function AbrirEnvelope({ cartao }: { cartao: CartaoDetalhe }) {
  const { t } = useT()
  const queryClient = useQueryClient()
  const produto = useNagare().produto
  const acao = useAcaoNoCartao(cartao, 'cartao.envelope_aberto')
  return (
    <button
      type="button"
      className="btn sm"
      disabled={acao.isPending}
      onClick={() =>
        acao.mutate(
          { caminho: `/cards/${cartao.id}/open-envelope`, metodo: 'POST' },
          { onSuccess: () => void queryClient.invalidateQueries({ queryKey: chaves.cartao(produto, cartao.id) }) },
        )
      }
    >
      <IconeDoCartao nome="envelope" />
      {t('cartao.abrir_envelope')}
    </button>
  )
}

function ConfirmarArquivar({
  cartao,
  comProvidencia,
  fechar,
  feito,
}: {
  cartao: CartaoDetalhe
  comProvidencia: boolean
  fechar: () => void
  feito: () => void
}) {
  const { t } = useT()
  const acao = useAcaoNoCartao(cartao, 'cartao.arquivado_ok')
  return (
    <Janela
      titulo={t('cartao.arquivar_titulo', { chave: cartao.key })}
      fechar={fechar}
      largura={460}
      rodape={
        <>
          <button
            className="btn"
            type="button"
            disabled={acao.isPending}
            onClick={() => acao.mutate({ caminho: `/cards/${cartao.id}`, metodo: 'DELETE' }, { onSuccess: feito })}
          >
            {t('cartao.arquivar')}
          </button>
          <button className="btn ghost" type="button" autoFocus onClick={fechar}>
            {t('comum.cancelar')}
          </button>
        </>
      }
    >
      <p>{t('cartao.arquivar_texto')}</p>
      {comProvidencia && <Aviso tipo="alerta">{t('cartao.arquivar_providencia')}</Aviso>}
    </Janela>
  )
}
