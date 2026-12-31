# AGENTS.md — Nagare Kanban

O Nagare Kanban, sozinho (`/nagare/kanban`) e dentro da plataforma Pampufa. Documentação no cofre Obsidian
`C:\MyWorkspace\obsidian\grupo-sr\produtos\nagare\`.

## Arquitetura no cofre, em ArchZumen

O modelo da arquitetura mora em `C:\MyWorkspace\obsidian\grupo-sr\produtos\nagare\arquitetura\v1\nagare.zumen`, desenhado no próprio Archsmith e embutido view a view na nota
`arquitetura-nagare.md`. **Mudou a solução, muda o modelo no mesmo passo:** container, módulo ou componente; integração ou
consumidor externo; hospedagem, rede, CI ou distribuição; sinal de observabilidade; e também o que sai. Use a view do
assunto, rode `pnpm archzumen fmt` e `pnpm archzumen lint` a partir de `C:\MyWorkspace\produtos\archsmith` e olhe o
desenho. Não gere SVG nem imagem no cofre: a nota embute `![[<arquivo>.zumen#<view>]]` e o plugin desenha. A regra
completa está no AGENTS.md global.
