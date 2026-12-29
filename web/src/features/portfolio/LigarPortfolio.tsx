/**
 * Ligar e desligar o portfolio na tela Projetos (NGK-149; decisao do Paulo de 28/12/2026: quem
 * administra tambem liga). Aparece so para o master e o administrador, e so quando o plano oferece.
 */

import { useState } from 'react'
import { useNavigate } from 'react-router-dom'
import { Aviso } from '@pampufa/ui'

import { useNagare } from '../../app/contexto'
import { useAvisos } from '../../componentes/Avisos'
import { Janela } from '../../componentes/Sobreposicao'
import { mensagemDeErro, useT } from '../../i18n'
import { useGravarNoPortfolio, useSituacaoDoPortfolio } from './consultas'

export function LigarPortfolio() {
  const { t, eu } = useT()
  const { modo, produto, rota } = useNagare()
  const navegar = useNavigate()
  const avisar = useAvisos()
  const administra = ['master', 'administrator'].includes(eu?.role ?? '')
  const situacao = useSituacaoDoPortfolio(modo === 'sozinho' && produto === 'nagare' && administra)
  const [janela, setJanela] = useState(false)
  const ligar = !situacao.data?.enabled
  const gravar = useGravarNoPortfolio(() => {
    setJanela(false)
    avisar(t(ligar ? 'portfolio.ligou' : 'portfolio.desligou'), 'ok')
    if (ligar) navegar(rota('portfolio'))
  })
  if (!situacao.data?.available || !situacao.data.can_switch) return null
  return (
    <>
      <button type="button" className={`btn sm ${ligar ? 'sec' : 'ghost'}`} onClick={() => setJanela(true)}>
        {t(ligar ? 'portfolio.ligar' : 'portfolio.desligar')}
      </button>
      {janela && (
        <Janela
          titulo={t(ligar ? 'portfolio.ligar' : 'portfolio.desligar')}
          fechar={() => setJanela(false)}
          rodape={
            <>
              <button
                type="button"
                className="btn"
                disabled={gravar.isPending}
                onClick={() => gravar.mutate({ caminho: '/portfolio/enabled', metodo: 'PUT', corpo: { enabled: ligar } })}
              >
                {t(ligar ? 'portfolio.ligar' : 'portfolio.desligar')}
              </button>
              <button type="button" className="btn ghost" onClick={() => setJanela(false)}>
                {t('comum.cancelar')}
              </button>
            </>
          }
        >
          <p>{t(ligar ? 'portfolio.ligar_texto' : 'portfolio.desligar_texto')}</p>
          {ligar && <p className="mini">{t('portfolio.ligar_depois')}</p>}
          {gravar.isError && <Aviso tipo="erro">{mensagemDeErro(gravar.error, t)}</Aviso>}
        </Janela>
      )}
    </>
  )
}
