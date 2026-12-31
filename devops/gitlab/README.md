# Componente de GitLab CI do Nagare Kanban

Um job que roda a imagem `ghcr.io/phkolbe/nagare-devops` (a CLI
[`devops/nagare.py`](../README.md) e o [`devops/nagare_ci.py`](../nagare_ci.py)). O
componente só põe as entradas em `NAGARE_*`; a imagem chama a CLI.

## Antes

1. No Nagare, em Administração › DevOps, crie uma integração `cli` (escopos `events:write`
   e `readiness:read`). O token `ngi_…` aparece uma vez.
2. No projeto, em Settings › CI/CD › Variables: `NAGARE_URL` (a base da API, ex.:
   `https://nagare.acme.com/nagare/kanban/api/v1`) e `NAGARE_TOKEN` (**mascarada** e, se der,
   protegida).

## Como incluir

O código mora no GitHub. Dois jeitos:

- **Catálogo de CI/CD:** espelhe `devops/gitlab/` num projeto do GitLab (a pasta
  `templates/` na raiz) e inclua como componente:

  ```yaml
  include:
    - component: $CI_SERVER_FQDN/acme/nagare-ci/nagare@0.2.1
      inputs: { command: deploy, env: hml, version: $CI_COMMIT_TAG, cards: auto }
  ```

- **Direto do GitHub** (o `include: remote` também aceita `inputs`):

  ```yaml
  include:
    - remote: https://raw.githubusercontent.com/phkolbe/nagare-kanban/devops-v0.2.1/devops/gitlab/templates/nagare.yml
      inputs:
        job: nagare-deploy-hml
        stage: deploy
        command: deploy
        env: hml
        version: $CI_COMMIT_TAG
        cards: auto

    - remote: https://raw.githubusercontent.com/phkolbe/nagare-kanban/devops-v0.2.1/devops/gitlab/templates/nagare.yml
      inputs:
        job: nagare-pronto
        stage: .pre
        command: readiness
        cards: NGK-12,NGK-13
  ```

Cada inclusão vira um job com o nome de `job`. Para ligar a outro job, use `needs` ou
`rules` no seu `.gitlab-ci.yml` sobre o nome do job (`nagare-deploy-hml: { needs: [deploy-hml] }`).

## Entradas

`job` (nome do job, padrão `nagare`), `stage` (padrão `deploy`), `image` (padrão
`ghcr.io/phkolbe/nagare-devops:0.2.1`) e as mesmas da
[GitHub Action](../github/README.md#entradas) em `snake_case`: `command`, `env`,
`version`, `service`, `result`, `cards`, `since`, `pipeline`, `status`, `outcome`,
`run_id`, `branch`, `link`, `file`, `deployment`, `repo`, `actor_kind`, `insecure`,
`dry_run`, `json`, `fail_on_error`, `fail_on_not_ready`, `args` e, desde a 0.2.0 (NGK-203), `state`, `flag`, `percentage`, `audience`, `provider`, `id`, `title`, `description`, `severity`, `package`, `package_version`, `fixed_version`, `rule`, `scanner`, `repo_name`, `tool`, `header`, `pr_mode`, `pr_provider`, `pr_number`, `pr_title`, `pr_sha`, `format`, `out`.

Sem `branch`, `link` e `run_id`, a CLI usa os do GitLab (a branch do MR ou do commit, o
`CI_PIPELINE_URL` e o `CI_PIPELINE_ID`). O job usa `GIT_DEPTH: 0`, porque `--cards auto`
lê o histórico. Um evento que não chegou vira aviso (o job passa); a prontidão "não" falha o
job, a não ser com `fail_on_not_ready: "false"`.
