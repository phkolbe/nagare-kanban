/**
 * Mencao em comentario (NGK-126, decisao R29 do Paulo, 29/11/2026): ao digitar `@` a tela lista
 * as pessoas; escolher insere `@Nome`, que aparece destacado; o envio manda os ids escolhidos e
 * o servidor so avisa quem ainda tem o `@Nome` no texto. So nos quadros do Nagare sozinho (R27).
 */

export interface Mencionavel {
  id: string
  name: string
}

/** Sem acento e em minusculas, para achar "Joao" digitando "joão" e vice-versa. */
export function semAcento(texto: string): string {
  return texto.normalize('NFD').replace(/[̀-ͯ]/g, '').toLowerCase()
}

/**
 * O `@` sendo digitado antes do cursor: onde comeca e o que ja foi escrito depois dele. O `@`
 * precisa estar no inicio ou depois de um espaco (um e-mail nao abre a lista); o termo vai ate
 * 40 caracteres, sem quebra de linha nem outro `@`.
 */
export function consultaDeMencao(texto: string, cursor: number): { inicio: number; termo: string } | null {
  const antes = texto.slice(0, cursor)
  const inicio = antes.lastIndexOf('@')
  if (inicio < 0) return null
  if (inicio > 0 && !/\s/.test(antes[inicio - 1]!)) return null
  const termo = antes.slice(inicio + 1)
  if (termo.length > 40 || /[\n@]/.test(termo) || termo.startsWith(' ')) return null
  return { inicio, termo }
}

/** As pessoas que combinam com o termo: o nome comeca com ele, ou uma palavra do nome comeca. */
export function sugestoes<T extends Mencionavel>(pessoas: readonly T[], termo: string, limite = 6): T[] {
  const alvo = semAcento(termo.trim())
  const nomeia = (p: T) => {
    const nome = semAcento(p.name)
    return nome.startsWith(alvo) || nome.split(/\s+/).some((parte) => parte.startsWith(alvo))
  }
  return pessoas.filter((p) => p.name && (alvo === '' || nomeia(p))).slice(0, limite)
}

/** Troca o `@termo` pelo `@Nome ` escolhido; devolve o texto novo e onde o cursor fica. */
export function inserirMencao(texto: string, inicio: number, cursor: number, nome: string): { texto: string; cursor: number } {
  const trecho = `@${nome} `
  return { texto: texto.slice(0, inicio) + trecho + texto.slice(cursor), cursor: inicio + trecho.length }
}

/** Os ids escolhidos cujo `@Nome` ainda esta no texto (apagar a mencao desfaz o aviso). */
export function mencoesNoTexto(texto: string, escolhidas: readonly Mencionavel[]): string[] {
  return [...new Set(escolhidas.filter((p) => texto.includes(`@${p.name}`)).map((p) => p.id))]
}

/**
 * O comentario em pedacos, com as mencoes de pessoas conhecidas marcadas para o destaque. O nome
 * mais longo vence ("@Ana Paula" antes de "@Ana").
 */
export function partesComMencoes(corpo: string, nomes: readonly string[]): { texto: string; mencao: boolean }[] {
  const conhecidos = [...new Set(nomes.filter(Boolean))].sort((a, b) => b.length - a.length)
  const partes: { texto: string; mencao: boolean }[] = []
  let resto = ''
  let i = 0
  while (i < corpo.length) {
    const nome = corpo[i] === '@' ? conhecidos.find((n) => corpo.startsWith(`@${n}`, i)) : undefined
    if (nome) {
      if (resto) partes.push({ texto: resto, mencao: false })
      resto = ''
      partes.push({ texto: `@${nome}`, mencao: true })
      i += nome.length + 1
    } else {
      resto += corpo[i]
      i += 1
    }
  }
  if (resto) partes.push({ texto: resto, mencao: false })
  return partes
}
