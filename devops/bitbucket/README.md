# Pipe do Bitbucket do Nagare Kanban

Um pipe é uma imagem: a `ghcr.io/phkolbe/nagare-devops`, cujo ponto de entrada
([`devops/nagare_ci.py`](../nagare_ci.py)) lê as variáveis `NAGARE_*` e chama a CLI
[`devops/nagare.py`](../README.md). Metadados em [`pipe.yml`](pipe.yml).

## Antes

1. No Nagare, em Administração › DevOps, crie uma integração `cli` (escopos `events:write`
   e `readiness:read`). O token `ngi_…` aparece uma vez.
2. No repositório, em Repository settings › Repository variables: `NAGARE_URL` e
   `NAGARE_TOKEN` (**Secured**).

## Uso

```yaml
pipelines:
  tags:
    "v*":
      - step:
          name: Deploy hml
          clone:
            depth: full # --cards auto lê o git log desde o último deploy
          script:
            - ./implantar.sh hml
            - pipe: docker://ghcr.io/phkolbe/nagare-devops:0.2.0
              variables:
                NAGARE_URL: $NAGARE_URL
                NAGARE_TOKEN: $NAGARE_TOKEN
                NAGARE_COMMAND: deploy
                NAGARE_ENV: hml
                NAGARE_VERSION: $BITBUCKET_TAG
                NAGARE_CARDS: auto
```

Esteira (o `after-script` roda mesmo quando o passo falha):

```yaml
      - step:
          name: CI
          script:
            - make test
          after-script:
            - if [ "$BITBUCKET_EXIT_CODE" = 0 ]; then export RESULTADO=success; else export RESULTADO=failure; fi
            - pipe: docker://ghcr.io/phkolbe/nagare-devops:0.2.0
              variables:
                NAGARE_URL: $NAGARE_URL
                NAGARE_TOKEN: $NAGARE_TOKEN
                NAGARE_COMMAND: pipeline
                NAGARE_PIPELINE: ci
                NAGARE_OUTCOME: $RESULTADO
```

Prontidão antes de publicar:

```yaml
            - pipe: docker://ghcr.io/phkolbe/nagare-devops:0.2.0
              variables:
                NAGARE_URL: $NAGARE_URL
                NAGARE_TOKEN: $NAGARE_TOKEN
                NAGARE_COMMAND: readiness
                NAGARE_CARDS: NGK-12,NGK-13
```

## Variáveis

As mesmas entradas da [GitHub Action](../github/README.md#entradas), com o prefixo
`NAGARE_` e em maiúsculas: `NAGARE_COMMAND` (obrigatória), `NAGARE_ENV`, `NAGARE_VERSION`,
`NAGARE_SERVICE`, `NAGARE_RESULT`, `NAGARE_CARDS`, `NAGARE_SINCE`, `NAGARE_PIPELINE`,
`NAGARE_STATUS`, `NAGARE_OUTCOME`, `NAGARE_RUN_ID`, `NAGARE_BRANCH`, `NAGARE_LINK`,
`NAGARE_FILE`, `NAGARE_DEPLOYMENT`, `NAGARE_REPO`, `NAGARE_ACTOR_KIND`, `NAGARE_INSECURE`,
`NAGARE_DRY_RUN`, `NAGARE_JSON`, `NAGARE_FAIL_ON_ERROR`, `NAGARE_FAIL_ON_NOT_READY`,
`NAGARE_ARGS` e, desde a 0.2.0 (NGK-203), `NAGARE_STATE`, `NAGARE_FLAG`, `NAGARE_PERCENTAGE`, `NAGARE_AUDIENCE`, `NAGARE_PROVIDER`, `NAGARE_ID`, `NAGARE_TITLE`, `NAGARE_DESCRIPTION`, `NAGARE_SEVERITY`, `NAGARE_PACKAGE`, `NAGARE_PACKAGE_VERSION`, `NAGARE_FIXED_VERSION`, `NAGARE_RULE`, `NAGARE_SCANNER`, `NAGARE_REPO_NAME`, `NAGARE_TOOL`, `NAGARE_HEADER`, `NAGARE_PR_MODE`, `NAGARE_PR_PROVIDER`, `NAGARE_PR_NUMBER`, `NAGARE_PR_TITLE`, `NAGARE_PR_SHA`, `NAGARE_FORMAT`, `NAGARE_OUT`.

Sem `NAGARE_BRANCH`, `NAGARE_LINK` e `NAGARE_RUN_ID`, o pipe usa os do Bitbucket
(`BITBUCKET_BRANCH`, a página da execução e `<repositório>/<número>`). Um evento que não
chegou vira aviso (o passo segue); a prontidão "não" falha o passo, a não ser com
`NAGARE_FAIL_ON_NOT_READY: "false"`.
