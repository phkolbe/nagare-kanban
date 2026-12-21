// O `npm run check` le o nagare.css como texto (esbuild com --loader:.css=text), para conferir
// regras de camada que a tela precisa (NGK-211). Na tela o CSS entra pelo Vite, sem este tipo.
declare module '*/nagare.css' {
  const texto: string
  export default texto
}
