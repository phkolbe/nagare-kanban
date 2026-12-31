# nagare (CLI de eventos DevOps), ações de CI e nagare-relay

Manda ao Nagare Kanban os eventos da esteira (commits em `main`, deploys, pipelines) e
consulta a prontidão dos cartões. É o F1 da integração DevOps (NGK-133). Os eventos são
CloudEvents 1.0 com tipo e corpo CDEvents; o Nagare liga cada evento ao cartão pela chave
(`NGK-123`) e move ou propõe o movimento conforme as regras do quadro.

| Peça | Onde | Para quê |
|---|---|---|
| CLI `nagare.py` | esta pasta (abaixo) | o runner ou a máquina manda o evento |
| GitHub Action | [`github/`](github/README.md) | `uses: phkolbe/nagare-kanban/devops/github@devops-v0.2.1` |
| Componente de GitLab CI | [`gitlab/`](gitlab/README.md) | `include: component` ou `remote` |
| Tarefa e modelo do Azure Pipelines | [`azure/`](azure/README.md) | `NagareKanban@0` ou `template:` |
| Pipe do Bitbucket | [`bitbucket/`](bitbucket/README.md) | `pipe: docker://ghcr.io/phkolbe/nagare-devops:0.2.1` |
| Passo de Jenkins | [`jenkins/`](jenkins/README.md) | shared library, `nagare command: 'deploy', …` |
| `nagare-relay` | [`relay/`](relay/README.md) | rede fechada: recebe webhooks (Jenkins, Alertmanager) e lê GitHub/GitLab e o flagd |

As ações são invólucros finos (NGK-141): cada uma só põe as entradas em variáveis
`NAGARE_*` e roda [`nagare_ci.py`](nagare_ci.py), que monta a linha de comando da CLI.
Desde a 0.2.0 (NGK-203) elas cobrem todos os comandos da CLI: `git`, `deploy`, `pipeline`,
`send`, `readiness`, `pr-status`, `notes`, `feature`, `incident`, `vulnerability` e
`native`. Um
evento que não chegou vira aviso e a esteira segue (o Nagare nunca reprova a esteira); só a
prontidão, que o pipeline pediu, decide o código de saída. A imagem
`ghcr.io/phkolbe/nagare-devops` ([`Dockerfile`](Dockerfile)) traz a CLI, o `nagare_ci.py`
e o relay; sai pelo workflow `devops-imagem.yml` na tag `devops-vX.Y.Z`, que também é a
`ref` de onde o Jenkins e o Azure baixam a CLI.

## Instalação

Um arquivo só, com a biblioteca padrão do Python 3.10 ou mais novo (o job `devops` do CI
roda os testes no 3.10). Copie `devops/nagare.py` para o runner (ou rode direto do
repositório):

```bash
python devops/nagare.py --help
```

## Variáveis

| Variável | Para quê |
|---|---|
| `NAGARE_URL` | Base da API com o prefixo, ex.: `https://sr03:8443/nagare/kanban/api/v1` |
| `NAGARE_TOKEN` | Token da integração (`ngi_…`), mostrado uma vez na criação. Guarde no gerenciador de senhas, nunca no repositório |
| `NAGARE_SOURCE` | O `source` dos eventos (padrão `nagare-cli/<dono/repositório>`) |
| `NAGARE_CA_BUNDLE` | PEM da autoridade de um certificado próprio (ou `--insecure`, que não confere) |
| `NAGARE_TIMEOUT` | Segundos por chamada (padrão 30) |
| `NAGARE_LANG` | Idioma das mensagens da API, como os motivos da prontidão (padrão `pt-BR`; `en` para inglês) |
| `NAGARE_ACTOR` | Quem fez o deploy ou rodou a esteira (padrão: o login do CI ou o e-mail do git) |

## Comandos

```bash
# Um change.merged por commit novo de main (desde o último enviado, guardado em
# .git/nagare-cli.json; na primeira vez, só o último commit). Reenviar é seguro: o id
# do evento é <repositório>/<sha> e o Nagare descarta o repetido.
python nagare.py event git [--since <sha>] [--branch main] [--repo <pasta>]

# Deploy num ambiente. --cards auto pergunta ao Nagare o último deploy do ambiente e
# tira as chaves do git log entre aquele commit e o HEAD.
python nagare.py event deploy --env hml --version 1.4.2 --cards auto
python nagare.py event deploy --env prod --cards NGK-1,NGK-2 --result failure
python nagare.py event deploy --env hml --result rolledback
# Carga do histórico com a data real; o id fica fixo pela data (recarregar não duplica)
python nagare.py event deploy --env prod --version 1.3.0 --cards NGK-7 --time 2026-11-20T18:30:00-03:00

# Liberação ao cliente por feature flag (F3, NGK-135, DV40): released = ligada para todos
# (100%) ou para um público (--audience); partial só aparece na linha do tempo; rolledback
# é a flag desligada. As chaves saem da flag (ngk-12-checkout conta) e do título, ou de --cards.
python nagare.py event feature --flag ngk-12-checkout --env prod --state released
python nagare.py event feature --flag ngk-12-checkout --env prod --state partial --percentage 10
python nagare.py event feature --flag novo-checkout --env prod --state released --audience --cards NGK-12
python nagare.py event feature --flag ngk-12-checkout --env prod --state rolledback --time 2026-12-01T09:00:00Z

# Incidente (F4, NGK-136): vira cartão de demanda de falha ligado ao deploy ativo
python nagare.py event incident --id INC-42 --state detected --env prod --service api --severity critical --title "Checkout fora"
python nagare.py event incident --id INC-42 --state resolved

# Vulnerabilidade (F4): vira cartão uma vez por CVE + pacote + repositório (ou regra + arquivo)
python nagare.py event vulnerability --state found --id CVE-2026-1234 --package lodash --repo-name phkolbe/app --severity high
python nagare.py event vulnerability --state fixed --id CVE-2026-1234 --package lodash --repo-name phkolbe/app
python nagare.py event vulnerability --state found --rule js/sql-injection --file src/db.ts --repo-name phkolbe/app

# O JSON da própria ferramenta (F4): o Nagare traduz com o mesmo tradutor do webhook
trivy fs . --format json -o trivy.json
python nagare.py event native --tool trivy --file trivy.json --repo-name phkolbe/app

# Esteira
python nagare.py event pipeline --name ci --status started
python nagare.py event pipeline --name ci --status finished --outcome success --url https://…

# Um CloudEvent pronto (objeto) ou um lote (lista)
python nagare.py event send --file evento.json

# Prontidão: sai com 0 se todos estão prontos, 1 se não (o pipeline decide)
python nagare.py readiness NGK-1 NGK-2

# O fluxo do cartão dentro do PR (F2, NGK-134): sempre sai com 0, nunca reprova
python nagare.py pr-status                 # um comentário único no PR, atualizado a cada execução
python nagare.py pr-status --modo check    # um status informativo em vez do comentário
python nagare.py pr-status --modo stdout --cards NGK-1

# Notas de versão de um deploy (F3, NGK-135): pelo id, ou o último deploy bom do ambiente
python nagare.py notes --deployment <id>
python nagare.py notes --env prod --out NOTAS.md
python nagare.py notes --env prod --format json
```

Os commits de `event git` e `event deploy` vão com a hora em que o autor os escreveu
(`content.commits[].timestamp`, o `%aI` do git): é dali que o Nagare conta o lead time da
mudança. `event deploy` e `event feature` aceitam `--time` (ISO 8601; padrão agora) e
`--event-id`; com `--time` e sem `--event-id`, o id do evento é fixo pela data, e recarregar
o histórico não duplica. Para um deploy antigo, `event deploy --commit <sha>` diz o commit que foi
(padrão: o `HEAD`), e as chaves e o commit do evento saem dele, não do `HEAD` de hoje.

`event feature` serve a quem usa o OpenFeature (ou outra ferramenta sem webhook): rode-o no
passo que liga a flag, ou no handler do `PROVIDER_CONFIGURATION_CHANGED` do SDK. Quem usa
LaunchDarkly ou Unleash aponta o webhook da ferramenta para o Nagare (`/hooks/<id>/launchdarkly`
ou `/hooks/<id>/unleash`); quem usa o flagd pode deixar o [relay](relay/README.md) ler o
arquivo de flags.

O `pr-status` acha sozinho o CI (GitHub Actions, GitLab CI, Azure Pipelines, Bitbucket
Pipelines), o número do PR e as chaves (branch, título, descrição, último commit) e usa o
token do próprio pipeline: `GITHUB_TOKEN` (com `pull-requests: write`, ou `checks: write`
no modo check), `GITLAB_TOKEN`, `SYSTEM_ACCESSTOKEN` ou `BITBUCKET_TOKEN`. Se o Nagare ou a
ferramenta não responderem, ele só avisa no stderr.

Em todos os `event`, `--dry-run` imprime o JSON sem mandar. `--json` imprime a resposta
crua da API. Erro HTTP, de rede ou de git sai com código 2 e a mensagem da API no stderr.

Saída de um deploy:

```text
cartões: NGK-2
1 evento enviado: 1 aceito
  deploy em hml (1.4.2) · aceito · NGK-2 · moveu NGK-2 para Na homologação
```

Saída da prontidão:

```text
Pronto para publicar: não
  NGK-1 · Na homologação · não aceito · SLE 9,1 de 7 dias (estourado)
Motivos:
  - NGK-1 ainda não foi aceito (falta chegar em Concluído)
```

## Como o `nagare-kanban` alimenta o quadro NGK

Decisão do Paulo (06/12/2026): o próprio repositório alimenta o quadro NGK do Nagare da
homologação de casa por esta máquina, com uma integração `cli` criada na tela de
integrações (escopos `events:write` e `readiness:read`).

1. **Depois de cada commit em `main`**, na pasta do repositório:

   ```bash
   python devops/nagare.py event git
   ```

   O commit com a chave do cartão (`… (NGK-133)`) liga ao cartão e dispara a regra de
   merge (por padrão, propõe Aguardando publicação). Commit com
   `Co-Authored-By: Claude` vai como feito por agente.

2. **No passo de implantar a homologação de casa**, depois da fumaça:

   ```bash
   python devops/nagare.py event deploy --env hml --version <tag> --cards auto
   ```

   Os cartões citados nos commits desde o último deploy em `hml` ganham o selo do
   ambiente e seguem a regra de deploy (por padrão, vão para Na homologação).

`NAGARE_URL=https://sr03:8443/nagare/kanban/api/v1` e o `NAGARE_TOKEN` da integração ficam no
ambiente da sessão; o token vem do gerenciador de senhas.
