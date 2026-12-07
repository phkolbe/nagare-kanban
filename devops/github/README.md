# GitHub Action do Nagare Kanban

Invólucro fino da CLI [`devops/nagare.py`](../README.md): põe as entradas em `NAGARE_*` e
roda [`devops/nagare_ci.py`](../nagare_ci.py) com o Python do runner (3.10 ou mais novo; os
runners do GitHub já têm). Composite, sem imagem e sem dependências.

## Antes

1. No Nagare, em Administração › DevOps, crie uma integração `cli` (escopos `events:write`
   e `readiness:read`). O token `ngi_…` aparece uma vez.
2. No repositório, guarde o token no secret `NAGARE_TOKEN` e a base da API na variável
   `NAGARE_URL` (ex.: `https://nagare.acme.com/nagare/api/v1`).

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
        uses: phkolbe/nagare-kanban/devops/github@devops-v0.1.0
        with:
          command: readiness
          cards: NGK-12,NGK-13
          fail-on-not-ready: "false"

      - run: ./implantar.sh hml
        if: steps.pronto.outputs.ready == 'true'

      - name: Avisa o Nagare do deploy
        if: always()
        uses: phkolbe/nagare-kanban/devops/github@devops-v0.1.0
        with:
          command: deploy
          env: hml
          version: ${{ github.ref_name }}
          cards: auto
          result: ${{ job.status == 'success' && 'success' || 'failure' }}
```

Esteira:

```yaml
      - uses: phkolbe/nagare-kanban/devops/github@devops-v0.1.0
        with: { command: pipeline, pipeline: ci, status: started }
      # … build e testes …
      - uses: phkolbe/nagare-kanban/devops/github@devops-v0.1.0
        if: always()
        with:
          command: pipeline
          pipeline: ci
          outcome: ${{ job.status == 'success' && 'success' || 'failure' }}
```

## Entradas

| Entrada | Comando | O que é |
|---|---|---|
| `command` | todos | `git`, `deploy`, `pipeline`, `send` ou `readiness` (obrigatória) |
| `api-url`, `token` | todos | padrão: as variáveis `NAGARE_URL` e `NAGARE_TOKEN` do job |
| `env`, `version`, `service`, `result` | deploy | ambiente (obrigatório), versão, serviço, `success`/`failure`/`rolledback` |
| `cards` | deploy, readiness | `auto` (do git log desde o último deploy do ambiente) ou `NGK-1,NGK-2` |
| `since` | git, deploy | sha a partir do qual (exclusivo) |
| `pipeline`, `status`, `outcome`, `run-id` | pipeline | nome (obrigatório), `started`/`finished`, `success`/`failure`/`error`/`cancel`, id |
| `branch` | git, pipeline | padrão: a branch da execução (num PR, a de origem) |
| `link` | deploy, pipeline | padrão: a página desta execução do Actions |
| `file` | send | arquivo com um CloudEvent ou um lote |
| `deployment` | readiness | id de um deploy em vez das chaves |
| `repo`, `actor-kind`, `insecure`, `dry-run`, `json`, `args` | todos | pasta, `human`/`agent`/`bot`, sem conferir o certificado, só imprimir, resposta crua, argumentos a mais |
| `fail-on-error` | todos | `true` falha a etapa se o Nagare não responder. Padrão: só na prontidão; num evento, o erro vira aviso e a esteira segue |
| `fail-on-not-ready` | readiness | `false` deixa o "não" passar (leia a saída `ready`) |

**Saídas:** `ready` (`true`/`false`, na prontidão) e `exit-code` (0 ok, 1 não pronto,
2 erro).

O Nagare nunca reprova a esteira: só a prontidão, que o pipeline pediu, decide.
