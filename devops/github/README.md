# GitHub Action do Nagare Kanban

Invólucro fino da CLI [`devops/nagare.py`](../README.md): põe as entradas em `NAGARE_*` e
roda [`devops/nagare_ci.py`](../nagare_ci.py) com o Python do runner (3.10 ou mais novo; os
runners do GitHub já têm). Composite, sem imagem e sem dependências.

## Antes

1. No Nagare, em Administração › DevOps, crie uma integração `cli` (escopos `events:write`
   e `readiness:read`). O token `ngi_…` aparece uma vez.
2. No repositório, guarde o token no secret `NAGARE_TOKEN` e a base da API na variável
   `NAGARE_URL` (ex.: `https://nagare.acme.com/nagare/kanban/api/v1`).

## Uso

```yaml
jobs:
  deploy:
    runs-on: ubuntu-latest
    env:
      NAGARE_URL: ${{ vars.NAGARE_URL }}
      NAGARE_TOKEN: ${{ secrets.NAGARE_TOKEN }}
    steps:
      - uses: actions/checkout@v4
        with:
          fetch-depth: 0 # --cards auto lê o git log desde o último deploy

      - name: O Nagare deixa publicar?
        id: pronto
        uses: phkolbe/nagare-kanban/devops/github@devops-v0.2.1
        with:
          command: readiness
          cards: NGK-12,NGK-13
          fail-on-not-ready: "false"

      - run: ./implantar.sh hml
        if: steps.pronto.outputs.ready == 'true'

      - name: Avisa o Nagare do deploy
        if: always()
        uses: phkolbe/nagare-kanban/devops/github@devops-v0.2.1
        with:
          command: deploy
          env: hml
          version: ${{ github.ref_name }}
          cards: auto
          result: ${{ job.status == 'success' && 'success' || 'failure' }}
```

Esteira:

```yaml
      - uses: phkolbe/nagare-kanban/devops/github@devops-v0.2.1
        with: { command: pipeline, pipeline: ci, status: started }
      # … build e testes …
      - uses: phkolbe/nagare-kanban/devops/github@devops-v0.2.1
        if: always()
        with:
          command: pipeline
          pipeline: ci
          outcome: ${{ job.status == 'success' && 'success' || 'failure' }}
```

O fluxo dos cartões no PR (DVO-05; sempre neutro, nunca reprova) e as notas de versão
(F3). O `pr-status` escreve com o `GITHUB_TOKEN` da própria execução, que precisa de
`pull-requests: write`; o Nagare nunca recebe esse token:

```yaml
on: pull_request
permissions:
  pull-requests: write
jobs:
  fluxo:
    runs-on: ubuntu-latest
    steps:
      - uses: actions/checkout@v4
      - uses: phkolbe/nagare-kanban/devops/github@devops-v0.2.1
        env:
          GITHUB_TOKEN: ${{ secrets.GITHUB_TOKEN }}
        with: { command: pr-status }
```

```yaml
      - id: notas
        uses: phkolbe/nagare-kanban/devops/github@devops-v0.2.1
        with: { command: notes, env: prod, out: notas.md }
      - run: gh release edit "$GITHUB_REF_NAME" --notes-file "${{ steps.notas.outputs.notes-file }}"
```

Incidentes, achados de segurança e flags também vão pela action (F3 e F4):

```yaml
      - uses: phkolbe/nagare-kanban/devops/github@devops-v0.2.1
        with:
          command: native
          tool: trivy
          file: trivy-results.json
      - uses: phkolbe/nagare-kanban/devops/github@devops-v0.2.1
        with: { command: feature, flag: ngk-12-checkout, env: prod, state: released }
```

## Entradas

| Entrada | Comando | O que é |
|---|---|---|
| `command` | todos | `git`, `deploy`, `pipeline`, `send`, `readiness`, `pr-status`, `notes`, `feature`, `incident`, `vulnerability` ou `native` (obrigatória) |
| `api-url`, `token` | todos | padrão: as variáveis `NAGARE_URL` e `NAGARE_TOKEN` do job |
| `env`, `version`, `service`, `result` | deploy | ambiente (obrigatório), versão, serviço, `success`/`failure`/`rolledback` |
| `cards` | deploy, readiness, pr-status, feature, incident, vulnerability | `auto` (só no deploy: do git log desde o último deploy do ambiente) ou `NGK-1,NGK-2` |
| `since` | git, deploy | sha a partir do qual (exclusivo) |
| `pipeline`, `status`, `outcome`, `run-id` | pipeline | nome (obrigatório), `started`/`finished`, `success`/`failure`/`error`/`cancel`, id |
| `branch` | git, pipeline, pr-status | padrão: a branch da execução (num PR, a de origem) |
| `link` | deploy, pipeline | padrão: a página desta execução do Actions |
| `file` | send, native, vulnerability | arquivo com um CloudEvent ou um lote; o JSON nativo da ferramenta; o arquivo do achado |
| `deployment` | readiness, notes | id de um deploy (nas notas, ou `env`: o último deploy bom do ambiente) |
| `pr-mode`, `pr-provider`, `pr-number`, `pr-title`, `pr-sha` | pr-status | `comment` (padrão: um comentário único, atualizado), `check` (status informativo) ou `stdout`; o resto vem do PR da execução |
| `format`, `out` | notes | `markdown` (padrão) ou `json`; o arquivo onde gravar (vira a saída `notes-file`) |
| `flag`, `state`, `percentage`, `audience`, `provider`, `title` | feature | chave da flag, `released`/`partial`/`rolledback` (com `env`, obrigatórios), parte ligada, `true` para um público, a ferramenta, o nome |
| `id`, `state`, `title`, `description`, `service`, `severity` | incident | id e `detected`/`resolved` (obrigatórios), título, descrição, serviço, severidade (`critical`…`info` ou P1–P5) |
| `state`, `id`, `package`, `package-version`, `fixed-version`, `rule`, `scanner`, `severity`, `title`, `repo-name` | vulnerability | `found`/`fixed`/`dismissed` (obrigatório), CVE ou GHSA, pacote, versões, regra de código, a ferramenta, severidade, título, `dono/repo` (padrão o desta execução) |
| `tool`, `file`, `header`, `repo-name` | native | a ferramenta (`trivy`, `sentry`, `dependabot`…) e o JSON dela (obrigatórios), cabeçalhos `Nome:valor` (um por linha), `dono/repo` |
| `repo`, `actor-kind`, `insecure`, `dry-run`, `json`, `args` | todos | pasta, `human`/`agent`/`bot`, sem conferir o certificado, só imprimir, resposta crua, argumentos a mais |
| `fail-on-error` | todos | `true` falha a etapa se o Nagare não responder. Padrão: só na prontidão; num evento, o erro vira aviso e a esteira segue |
| `fail-on-not-ready` | readiness | `false` deixa o "não" passar (leia a saída `ready`) |

**Saídas:** `ready` (`true`/`false`, na prontidão), `exit-code` (0 ok, 1 não pronto,
2 erro) e `notes-file` (nas notas, quando `out` foi informado).

O Nagare nunca reprova a esteira: só a prontidão, que o pipeline pediu, decide.
