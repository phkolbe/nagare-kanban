/**
 * Novo cartao numa coluna: titulo, projeto, tipo (lista do produto, PPLAT-312), caso do SR Adv
 * (PPLAT-310) e classe; o resto se edita no cartao. Com a IA ligada (NGK-190), a pessoa cola o
 * pedido e usa a proposta da IA: a descricao, o tipo de demanda e o tamanho vao junto, e o
 * historico do cartao diz que a IA ajudou (IA9). A IA tambem sugere tipo, classe e demanda (NGK-192)
 * e, ao criar, confere se ja ha cartao igual (NGK-191): achando um possivel duplicado, mostra e
 * pede um segundo clique em "Criar mesmo assim".
 */

import { useEffect, useState } from 'react'
import { useMutation } from '@tanstack/react-query'
import { Aviso } from '@pampufa/ui'

import { useNagare } from '../../app/contexto'
import { nagare } from '../../api/nagare'
import { CLASSES, type Cartao, type ClasseServico, type Coluna } from '../../api/tipos'
import { CaixaDeLista } from '../../componentes/CaixaDeLista'
import { useDicaDoCampo } from '../../componentes/dicaDoCampo'
import { Janela } from '../../componentes/Sobreposicao'
import { Obrigatorio, conferirObrigatorios } from '../../componentes/Obrigatorio'
import { mensagemDeErro, useT } from '../../i18n'
import { SEM_CASO, vinculoDoCaso, type VinculoDoCaso } from '../cartao/casos'
import { SeletorDeCaso, useCaso } from '../cartao/SeletorDeCaso'
import { opcoesDeTipo, tipoInicial } from '../cartao/tiposDeCartao'
import { ClassificarComIa, type Classificacao } from '../ia/ClassificarComIa'
import { BotaoIa, MarcaIa } from '../ia/comum'
import { EscreverComIa, type PropostaCartao } from '../ia/EscreverComIa'
import { useIa } from '../ia/ia'
import { ListaDeParecidos, useParecidos } from '../ia/ParecidosComIa'
import { FormProjeto } from '../projetos/FormProjeto'
import { itensDeProjetos, podeCriarProjeto, projetoInicial } from '../projetos/listas'
import { useProjetos, useRecarregarQuadro, useTiposDeCartao, useVinculo } from './consultas'
import { colunasDeEntrada } from './regras'

export function NovoCartao({
  quadroId,
  coluna,
  colunas,
  classe,
  caso: casoInicial,
  fechar,
  criado,
}: {
  quadroId: string
  coluna: Coluna
  /** As colunas do quadro: o projeto em espera so recebe cartao na entrada (OH12, NGK-245). */
  colunas: readonly Coluna[]
  classe?: ClasseServico
  caso?: VinculoDoCaso
  fechar: () => void
  criado: (cartao: Cartao) => void
}) {
  const { t, eu } = useT()
  const dicaClasse = useDicaDoCampo(t('cartao.campo.classe'))
  const produto = useNagare().produto
  const projetos = useProjetos()
  const vinculo = useVinculo()
  const recarregar = useRecarregarQuadro()
  const [titulo, setTitulo] = useState('')
  // null ate a pessoa mexer no campo: vale o projeto do modulo (PPLAT-453), que chega depois.
  const [projeto, setProjeto] = useState<string | null>(null)
  // "+" ao lado da lista (09/11/2026): null fechado; texto, aberto com a sugestao de nome.
  const [novoProjeto, setNovoProjeto] = useState<string | null>(null)
  const [classeEscolhida, setClasse] = useState<ClasseServico>(classe ?? 'standard')
  const tipos = useTiposDeCartao()
  // Vazio ate a pessoa escolher: vale o primeiro da lista do produto.
  const [tipo, setTipo] = useState('')
  const [caso, setCaso] = useState<VinculoDoCaso>(casoInicial ?? SEM_CASO)
  // NGK-190: a proposta da IA que a pessoa usou (a descricao e o resto vao junto ao criar).
  const [daIa, setDaIa] = useState<PropostaCartao | null>(null)
  // NGK-192: o tipo de demanda que a IA sugeriu e a pessoa aceitou (sem campo no formulario).
  const [demanda, setDemanda] = useState<Classificacao['demand_type']>(null)
  const [classificou, setClassificou] = useState(false)
  // NGK-191: o titulo ja conferido contra duplicados; o segundo clique cria mesmo assim.
  const parecidos = useParecidos(quadroId)
  const [conferido, setConferido] = useState<string | null>(null)
  const ia = useIa()
  const tipoMostrado = tipo || tipoInicial(tipos.data?.items)
  const projetoMostrado = projeto ?? projetoInicial(eu, vinculo.data, projetos.data?.items)
  const entradas = colunasDeEntrada(colunas)
  const foraDaEntrada =
    projetos.data?.items.find((p) => p.id === projetoMostrado)?.status === 'on_hold' && !entradas.some((c) => c.id === coluna.id)
  // Quadro filtrado por um caso que ainda nao tem cartao: o nome e o cliente vem do SR Adv.
  const doFiltro = useCaso(caso.case_id, Boolean(caso.case_id && !caso.case_label))
  useEffect(() => {
    if (doFiltro.data) setCaso((atual) => (atual.case_id === doFiltro.data.id && !atual.case_label ? vinculoDoCaso(doFiltro.data) : atual))
  }, [doFiltro.data])
  const criar = useMutation({
    mutationFn: () =>
      nagare<Cartao>(produto, '/cards', {
        metodo: 'POST',
        corpo: {
          board_id: quadroId,
          column_id: coluna.id,
          title: titulo.trim(),
          project_id: projetoMostrado || null,
          service_class: classeEscolhida,
          // Sem a lista ainda: o servidor poe o primeiro tipo do produto.
          value_area: tipos.data ? tipoMostrado : undefined,
          ...(caso.case_id ? caso : {}),
          ...(daIa ? { description: daIa.description || null, size: daIa.size, tags: daIa.tags } : {}),
          ...((demanda ?? daIa?.demand_type) ? { demand_type: demanda ?? daIa?.demand_type } : {}),
          ...(daIa || classificou ? { ai_assist: daIa ? 'write_card' : 'classify' } : {}),
        },
      }),
    onSuccess: (cartao) => {
      recarregar(quadroId)
      criado(cartao)
    },
  })
  const tituloLimpo = titulo.trim()
  const temDuplicado = conferido === tituloLimpo && Boolean(parecidos.data?.matches.some((m) => m.kind === 'duplicate'))
  /** Criar: com os parecidos ligados, confere duplicados uma vez por titulo antes (NGK-191). */
  const enviar = () => {
    if (!ia.liga('similar') || conferido === tituloLimpo) return criar.mutate()
    parecidos.mutate(
      { titulo: tituloLimpo, descricao: daIa?.description },
      {
        onSuccess: (r) => {
          setConferido(tituloLimpo)
          if (!r.matches.some((m) => m.kind === 'duplicate')) criar.mutate()
        },
        // A IA fora do ar, no limite ou no teto nao impede ninguem de criar.
        onError: () => criar.mutate(),
      },
    )
  }

  return (
    <Janela
      titulo={t('novo.titulo', { coluna: coluna.name })}
      fechar={fechar}
      rodape={
        <>
          <button className="btn" type="submit" form="novo-cartao" disabled={criar.isPending || parecidos.isPending || foraDaEntrada}>
            {parecidos.isPending ? t('ia.parecidos.conferindo') : t(temDuplicado ? 'ia.parecidos.criar_assim' : 'novo.criar')}
          </button>
          <button className="btn ghost" type="button" onClick={fechar}>
            {t('comum.cancelar')}
          </button>
        </>
      }
    >
      {ia.liga('write_card') && (
        <EscreverComIa
          quadroId={quadroId}
          rotuloUsar="ia.escrever.usar"
          aoUsar={(p) => {
            setTitulo(p.title)
            if (p.value_area) setTipo(p.value_area)
            setClasse(p.service_class)
            setDaIa(p)
          }}
        />
      )}
      {(ia.liga('classify') || ia.liga('similar')) && (
        <div className="ng-ia-acoes">
          {ia.liga('classify') && (
            <ClassificarComIa
              quadroId={quadroId}
              titulo={titulo}
              descricao={daIa?.description}
              atual={{ value_area: tipoMostrado, service_class: classeEscolhida, demand_type: demanda ?? daIa?.demand_type ?? 'value' }}
              aoAplicar={(m) => {
                if (m.value_area) setTipo(m.value_area)
                if (m.service_class) setClasse(m.service_class)
                if (m.demand_type) setDemanda(m.demand_type)
                setClassificou(true)
              }}
            />
          )}
          {ia.liga('similar') && (
            <BotaoIa
              onClick={() => parecidos.mutate({ titulo: tituloLimpo, descricao: daIa?.description }, { onSuccess: () => setConferido(tituloLimpo) })}
              ocupado={parecidos.isPending}
              desabilitado={tituloLimpo.length < 3}
            >
              {t('ia.parecidos.botao')}
            </BotaoIa>
          )}
        </div>
      )}
      {parecidos.data && conferido === tituloLimpo && <ListaDeParecidos resposta={parecidos.data} />}
      <form
        id="novo-cartao"
        noValidate
        onSubmit={(e) => {
          e.preventDefault()
          if (conferirObrigatorios(e.currentTarget) && titulo.trim()) enviar()
        }}
      >
        <label className="campo">
          <span>
            {t('cartao.campo.titulo')}
            <Obrigatorio />
          </span>
          <input value={titulo} maxLength={500} autoFocus required onChange={(e) => setTitulo(e.target.value)} />
        </label>
        {daIa && (
          <p className="mini">
            <MarcaIa /> {t('ia.escrever.vai_junto')}{' '}
            <button className="btn sm ghost" type="button" onClick={() => setDaIa(null)}>
              {t('ia.escrever.tirar')}
            </button>
          </p>
        )}
        {eu?.flags.multi_project !== false && (
          <CaixaDeLista
            rotulo={t('cartao.campo.projeto')}
            itens={itensDeProjetos(projetos.data?.items ?? [], projetoMostrado)}
            valor={projetoMostrado}
            aoMudar={setProjeto}
            vazio={t('cartao.sem_projeto')}
            aoIncluir={podeCriarProjeto(eu, vinculo.data) ? setNovoProjeto : undefined}
            rotuloIncluir={t('projetos.novo')}
          />
        )}
        {foraDaEntrada && <Aviso tipo="alerta">{t('espera.criar_na_entrada', { coluna: entradas.at(-1)?.name ?? '?' })}</Aviso>}
        <label className="campo">
          <span>{t('cartao.campo.area')}</span>
          <select value={tipoMostrado} onChange={(e) => setTipo(e.target.value)}>
            {opcoesDeTipo(tipos.data?.items, null, t).map((o) => (
              <option key={o.valor} value={o.valor}>
                {o.texto}
              </option>
            ))}
          </select>
        </label>
        <SeletorDeCaso valor={caso} aoMudar={setCaso} />
        {eu?.flags.service_classes !== false && (
          <label className="campo">
            <span>{t('cartao.campo.classe')}</span>
            <select {...dicaClasse.campo} value={classeEscolhida} onChange={(e) => setClasse(e.target.value as ClasseServico)}>
              {CLASSES.map((c) => (
                <option key={c} value={c}>
                  {t(`classe.${c}`)}
                </option>
              ))}
            </select>
            <small className="mini" {...dicaClasse.dica}>
              {t(`classe.${classeEscolhida}.politica`)}
            </small>
          </label>
        )}
      </form>
      {criar.isError && <Aviso tipo="erro">{mensagemDeErro(criar.error, t)}</Aviso>}
      {/* Fora do <form> deste cartao: a janela do projeto tem o form dela. */}
      {novoProjeto !== null && (
        <FormProjeto projeto={null} nomeSugerido={novoProjeto} fechar={() => setNovoProjeto(null)} criado={(p) => setProjeto(p.id)} />
      )}
    </Janela>
  )
}
