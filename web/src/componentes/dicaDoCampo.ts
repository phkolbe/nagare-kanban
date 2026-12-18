/**
 * Dica (`<small>`) dentro do `<label>` do campo (WCAG 1.3.1, NGK-168): sem isto a dica entra no
 * nome do campo ("Chave 2 a 8 letras ou numeros, ex.: NGR"), e o nome muda quando a dica muda.
 * O campo passa a ter so o rotulo como nome e a dica como descricao; nada muda na tela.
 *
 * Uso: `const dica = useDicaDoCampo(t('x'), Boolean(texto))`, `<input {...dica.campo} />` e
 * `<small {...dica.dica}>`.
 */

import { useId } from 'react'

export function useDicaDoCampo(rotulo: string, comDica = true) {
  const id = useId()
  return {
    campo: { 'aria-label': rotulo, 'aria-describedby': comDica ? id : undefined },
    dica: { id },
  }
}
