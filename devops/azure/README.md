# Azure Pipelines: tarefa e modelo do Nagare Kanban

Dois invólucros finos da CLI [`devops/nagare.py`](../README.md), à escolha:

- **Tarefa** [`task/`](task/) (`NagareKanban@0`): `task.json` e um handler Node sem
  dependências do npm. Lê as entradas, passa para `NAGARE_*` e roda
  [`devops/nagare_ci.py`](../nagare_ci.py) com o Python do agente (3.10 ou mais novo).
- **Modelo de passo** [`nagare-step.yml`](nagare-step.yml): o mesmo com um passo
  `PythonScript@0`, sem subir nada na organização.

Os dois baixam `nagare.py` e `nagare_ci.py` da tag `devops-v0.2.0` do GitHub (ou de
`cliUrl`, um espelho interno). Na tarefa, se os dois arquivos estiverem na pasta `task/`
antes do upload, ela não baixa nada.

## Antes

1. No Nagare, em Administração › DevOps, crie uma integração `cli` (escopos `events:write`
   e `readiness:read`). O token `ngi_…` aparece uma vez.
2. No pipeline (ou num grupo de variáveis): `NAGARE_URL` e `NAGARE_TOKEN` como **secreta**.
   Variável secreta não vira variável de ambiente sozinha no Azure: passe na entrada
   `token: $(NAGARE_TOKEN)` (tarefa) ou deixe o modelo mapear.

## Tarefa

Subir na organização (uma vez, com o [tfx-cli](https://github.com/microsoft/tfs-cli)):

```bash
npx tfx-cli login --service-url https://dev.azure.com/<organização>
npx tfx-cli build tasks upload --task-path devops/azure/task
```

Uso:

```yaml
- task: NagareKanban@0
  displayName: O Nagare deixa publicar?
  name: pronto
  inputs:
    command: readiness
    token: $(NAGARE_TOKEN)
    cards: NGK-12,NGK-13
    failOnNotReady: false

- script: ./implantar.sh hml
  condition: eq(variables['pronto.NAGARE_READY'], 'true')

- task: NagareKanban@0
  inputs:
    command: deploy
    token: $(NAGARE_TOKEN)
    env: hml
    version: $(Build.SourceBranchName)
    cards: auto

- task: NagareKanban@0
  condition: failed()
  inputs:
    command: deploy
    token: $(NAGARE_TOKEN)
    env: hml
    cards: auto
    result: failure
```

Saídas: `NAGARE_READY` (`true`/`false`) e `NAGARE_EXIT_CODE`.

## Modelo de passo

```yaml
resources:
  repositories:
    - repository: nagare
      type: github
      endpoint: github # uma service connection do GitHub
      name: phkolbe/nagare-kanban
      ref: refs/tags/devops-v0.2.0

steps:
  - checkout: self
    fetchDepth: 0 # --cards auto lê o git log desde o último deploy
  - template: devops/azure/nagare-step.yml@nagare
    parameters:
      command: deploy
      env: hml
      version: $(Build.SourceBranchName)
      cards: auto
```

## Entradas

As mesmas da [GitHub Action](../github/README.md#entradas), em `camelCase`: `command`,
`apiUrl`, `token`, `env`, `version`, `service`, `result`, `cards`, `since`, `pipeline`,
`status`, `outcome`, `runId`, `branch`, `link`, `file`, `deployment`, `repo`, `actorKind`,
`insecure`, `dryRun`, `json`, `failOnError`, `failOnNotReady`, `args` e, desde a 0.2.0 (NGK-203), `state`, `flag`, `percentage`, `audience`, `provider`, `id`, `title`, `description`, `severity`, `package`, `packageVersion`, `fixedVersion`, `rule`, `scanner`, `repoName`, `tool`, `header`, `prMode`, `prProvider`, `prNumber`, `prTitle`, `prSha`, `format`, `out`; e da tarefa,
`cliRef`, `cliUrl` e `python`.

Sem `branch` e `link`, a CLI usa os do Azure (a branch de origem do PR ou a do build e a
página do build). Um evento que não chegou vira aviso (a etapa segue); a prontidão "não"
falha a etapa, a não ser com `failOnNotReady: false`.
