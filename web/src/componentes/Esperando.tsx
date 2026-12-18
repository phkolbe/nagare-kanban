/**
 * "Carregando..." antes do provedor de lingua (o carregar do app, as telas sob demanda): o leitor de
 * tela dizia "reticencias" (WCAG 1.1.1, NGK-168). A lingua vem do `lang` da pagina, que acompanha a
 * da tela, ou da escolha guardada; o texto na tela continua o mesmo do `Carregando`.
 */

import { Carregando } from '@pampufa/ui'

import type { Idioma } from '../api/tipos'
import { traducao } from '../i18n/texto'

function linguaDaPagina(): Idioma {
  let lingua = typeof document === 'undefined' ? '' : document.documentElement.lang
  if (!lingua) {
    try {
      lingua = window.localStorage.getItem('nagare.idioma') ?? ''
    } catch {
      lingua = ''
    }
  }
  return lingua.toLowerCase().startsWith('pt') ? 'pt-BR' : 'en'
}

export function Esperando({ idioma }: { idioma?: Idioma }) {
  return <Carregando texto={traducao(idioma ?? linguaDaPagina()).t('comum.carregando')} />
}
