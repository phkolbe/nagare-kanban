# Passo de Jenkins do Nagare Kanban (shared library)

O passo `nagare` ([`vars/nagare.groovy`](vars/nagare.groovy)) é um invólucro fino da CLI
[`devops/nagare.py`](../README.md): baixa a CLI e o [`devops/nagare_ci.py`](../nagare_ci.py)
da tag `devops-v0.2.0` (uma vez por workspace), põe os parâmetros em `NAGARE_*` e roda com o
Python do agente (3.10 ou mais novo; Linux com `sh`, Windows com `bat`).

Jenkins sem saída para o Nagare? Use o [`nagare-relay`](../relay/README.md) com o
Notification plugin, sem mexer no Jenkinsfile.

## Antes

1. No Nagare, em Administração › DevOps, crie uma integração `cli` (escopos `events:write`
   e `readiness:read`). O token `ngi_…` aparece uma vez.
2. No Jenkins:
   - credencial **Secret text** com o token, id `nagare-token` (ou outro, em `credentialsId`);
   - variável global `NAGARE_URL` (Manage Jenkins › System › Global properties) ou o
     parâmetro `url` no passo;
   - a biblioteca em Manage Jenkins › System › Global Trusted Pipeline Libraries: nome
     `nagare`, versão padrão `devops-v0.2.0`, Modern SCM › Git
     `https://github.com/phkolbe/nagare-kanban.git`, **Library Path** `devops/jenkins/`.

O passo usa `withCredentials` (plugin Credentials Binding) e `writeFile`/`readFile`.

## Uso

```groovy
@Library('nagare') _

pipeline {
  agent any
  stages {
    stage('Pronto?') {
      steps {
        script {
          def r = nagare(command: 'readiness', cards: 'NGK-12,NGK-13', failOnNotReady: false)
          if (!r.ready) { unstable('o Nagare diz que ainda não está pronto') }
        }
      }
    }
    stage('Deploy hml') {
      steps {
        sh './implantar.sh hml'
        nagare command: 'deploy', env: 'hml', version: env.TAG_NAME, cards: 'auto'
      }
    }
  }
  post {
    success { nagare command: 'pipeline', pipeline: env.JOB_NAME, outcome: 'success' }
    failure { nagare command: 'pipeline', pipeline: env.JOB_NAME, outcome: 'failure' }
  }
}
```

`cards: 'auto'` lê o git log desde o último deploy: o checkout precisa do histórico (sem
`shallow`).

## Parâmetros

Os mesmos da [GitHub Action](../github/README.md#entradas), em `camelCase`: `command`
(obrigatório), `env`, `version`, `service`, `result`, `cards`, `since`, `pipeline`, `status`,
`outcome`, `runId`, `branch`, `link`, `file`, `deployment`, `repo`, `actorKind`, `insecure`,
`dryRun`, `json`, `failOnError`, `failOnNotReady`, `args`, `url` e, desde a 0.2.0 (NGK-203), `state`, `flag`, `percentage`, `audience`, `provider`, `id`, `title`, `description`, `severity`, `package`, `packageVersion`, `fixedVersion`, `rule`, `scanner`, `repoName`, `tool`, `header`, `prMode`, `prProvider`, `prNumber`, `prTitle`, `prSha`, `format`, `out`. Do passo:
`credentialsId` (padrão `nagare-token`), `ref` (a tag da CLI), `cliUrl` (um espelho interno
da pasta `devops/`) e `python` (padrão `python3` ou `python`).

Devolve `[exitCode: 0|1|2, ready: true|false|null]`. Sem `branch` e `link`, a CLI usa os do
Jenkins (`CHANGE_BRANCH`, `BRANCH_NAME` ou `GIT_BRANCH`, e o `BUILD_URL`). Um evento que não
chegou vira aviso (o passo segue); a prontidão "não" falha o passo, a não ser com
`failOnNotReady: false`.
