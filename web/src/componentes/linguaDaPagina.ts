/**
 * A lingua da pagina acompanha a da tela (WCAG 3.1.1, NGK-168): o `lang` do `<html>` e o texto do
 * "Pular para o conteudo" do `index.html`. Sem isso o leitor de tela lia o portugues com a voz em
 * ingles (o `index.html` do Nagare sozinho comeca em `en`) e o atalho seguia em portugues.
 */

import type { Idioma } from '../api/tipos'
import { traducao } from '../i18n/texto'

export function marcarLinguaDaPagina(idioma: Idioma) {
  if (typeof document === 'undefined') return
  document.documentElement.lang = idioma
  const pular = document.querySelector('a.visualmente-oculto[href="#conteudo"]')
  if (pular) pular.textContent = traducao(idioma).t('a11y.pular_conteudo')
}
