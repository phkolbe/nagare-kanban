# nagare-relay

A ponte para quem tem a esteira numa rede fechada (DV8). O relay roda **dentro** da rede,
recebe webhooks e lê as APIs das ferramentas, guarda tudo numa fila em disco e manda ao
Nagare por HTTPS. O Nagare continua passivo: não abre conexão para dentro da rede e nunca
recebe nem guarda o token da ferramenta (esse fica no relay).

```
 Jenkins ─┐ webhook                         ┌─ API do GitHub  (token no relay)
 Alertmanager ─┤──► nagare-relay ──► fila ──► HTTPS ──► Nagare  POST /events
 CI qualquer ─┘ (receber)    │     (disco)
                             └── ler ──────────────────── API do GitLab  (token no relay)
```

Um arquivo, [`nagare_relay.py`](nagare_relay.py), com a biblioteca padrão do Python 3.10+;
ou a imagem `ghcr.io/phkolbe/nagare-devops` (`nagare-devops relay …`).

## Modos

**Receber** (`RELAY_LISTEN`): um servidor HTTP local.

| Rota | O que recebe | Vira |
|---|---|---|
| `POST /jenkins` | JSON do [Notification plugin](https://plugins.jenkins.io/notification/) | `pipelinerun.started` / `.finished` (`SUCCESS` → success; `FAILURE`/`UNSTABLE` → failure; `ABORTED` → cancel). A chave sai da branch (`scm.branch`) ou do parâmetro `NAGARE_CARDS` do build |
| `POST /alertmanager` | Webhook do Alertmanager (versão 4) | um `incident.detected` por alerta `firing`, `incident.resolved` por `resolved`; cartões no rótulo ou na anotação `nagare_cards`; ambiente em `environment`/`env`; serviço em `service`/`job` |
| `POST /events` | CloudEvent pronto ou lote (até 100) | o próprio evento |
| `GET /healthz` | — | `{ok, version, queue, dead}` (sem token) |

O token de entrada (`RELAY_INBOUND_TOKEN`) vai em `Authorization: Bearer …`,
`X-Relay-Token` ou, para ferramentas que só aceitam URL, `?token=…`. É obrigatório quando o
relay escuta fora do loopback. Corpo até 1 MB; resposta `202 {queued}`; fila cheia → `503`.

**Ler** (`read.github`, `read.gitlab`): a cada `interval` segundos, por repositório:

| Ferramenta | Lê | Vira |
|---|---|---|
| GitHub (e GitHub Enterprise, `GITHUB_API_URL`) | `pulls`, `actions/runs`, `deployments` (+ o último `status`) | `change.created/merged/abandoned`, `pipelinerun.started/finished`, `service.deployed` |
| GitLab (e self-managed, `GITLAB_API_URL`) | `merge_requests`, `pipelines`, `deployments` | os mesmos |

O deploy leva os commits desde o último deploy bom do ambiente (pela API `compare`; sem
histórico no relay, pergunta ao Nagare o último deploy, como a CLI faz), e o Nagare liga os
cartões pelas chaves nas mensagens. Um cursor por repositório e recurso fica em
`state.json`; a primeira leitura começa **agora** (`backfill_hours` para buscar para trás).
Um deploy ainda rodando segura o cursor até terminar. O token precisa só de leitura: no
GitHub, `contents`, `pull_requests`, `actions` e `deployments` (fine-grained, read-only); no
GitLab, `read_api`.

## Fila e reenvio

Cada evento é um arquivo em `<dados>/queue/` (gravado de uma vez), mandado em lotes de até
100 ao `POST /events`. O id de cada evento é fixo (`github/acme/loja/pr/12/merged`,
`jenkins/job/loja/#42/finished`), e o Nagare descarta o repetido: reenviar é sempre seguro.

| O Nagare respondeu | O relay |
|---|---|
| `202` | apaga da fila; o evento que o Nagare marcou `rejected` vai para `<dados>/dead/` com o motivo |
| rede, `408`, `429`, `5xx` | guarda e tenta de novo com espera crescente (`backoff_base` × 2ⁿ, até `backoff_max`, respeitando o `Retry-After`) |
| `401`, `403` | guarda (token errado não joga eventos fora) e avisa no log |
| outro `4xx` | manda o lote um a um; só o evento recusado sozinho vai para `dead/` |

A fila sobrevive ao reinício. `max_queue` (padrão 50 000) limita o disco: cheia, o receber
responde `503` (a ferramenta tenta de novo) e a leitura espera.

## Configuração

Um JSON **sem segredos** ([`relay.example.json`](relay.example.json)) em `--config` ou
`RELAY_CONFIG`, e o ambiente por cima. Segredos só no ambiente (o relay recusa um arquivo
com token).

| Variável | Padrão | Para quê |
|---|---|---|
| `NAGARE_URL` | — | base da API (`https://…/api/v1`); `http://` só no loopback |
| `NAGARE_TOKEN` | — | token `ngi_…` de uma integração `cli` ou `generic` com `events:write` |
| `NAGARE_CA_BUNDLE`, `NAGARE_INSECURE`, `NAGARE_TIMEOUT` | — / `false` / 30 | certificado próprio do Nagare |
| `RELAY_DATA` | `relay-data` (`/data` na imagem) | pasta da fila, dos recusados e do `state.json` |
| `RELAY_LISTEN` | desligado (`0.0.0.0:8787` na imagem) | modo receber |
| `RELAY_INBOUND_TOKEN` | — | quem pode mandar webhook ao relay |
| `RELAY_GITHUB_REPOS`, `GITHUB_TOKEN`, `GITHUB_API_URL` | — | modo ler no GitHub (`dono/repo,…`) |
| `RELAY_GITLAB_PROJECTS`, `GITLAB_TOKEN`, `GITLAB_API_URL` | — | modo ler no GitLab (`grupo/projeto,…`) |
| `RELAY_POLL_INTERVAL`, `RELAY_BACKFILL_HOURS` | 60 / 0 | leitura |
| `RELAY_SEND_INTERVAL`, `RELAY_BACKOFF_BASE`, `RELAY_BACKOFF_MAX`, `RELAY_MAX_QUEUE` | 5 / 2 / 300 / 50000 | envio |
| `RELAY_SOURCE` | `nagare-relay` | prefixo do `source` dos eventos |
| `RELAY_LOG` | `INFO` | nível do log |

No arquivo, o token de cada ferramenta pode vir de outra variável (`"token_env":
"GITHUB_TOKEN_LOJA"`), e cada uma aceita `ca_bundle` e `insecure` para um servidor interno.

## Rodar

```bash
docker run -d --name nagare-relay --restart unless-stopped --user 10001 \
  -p 8787:8787 -v nagare-relay:/data \
  -e NAGARE_URL=https://nagare.acme.com/nagare/api/v1 \
  -e NAGARE_TOKEN -e RELAY_INBOUND_TOKEN -e GITHUB_TOKEN \
  -e RELAY_GITHUB_REPOS=acme/loja,acme/api \
  ghcr.io/phkolbe/nagare-devops:0.1.0 relay run
```

Sem Docker: `python nagare_relay.py run --config relay.json`. Outros comandos:
`check` (confere a configuração, sem mostrar segredos), `status` (fila, recusados e
cursores), `flush` (manda a fila e sai; 1 se não esvaziou) e `poll` (uma leitura e um
envio, para rodar no cron). `SIGTERM` para com a fila guardada.

## Ligando as ferramentas

**Jenkins** (Notification plugin, em cada job ou pelo `properties` do Jenkinsfile):
formato JSON, protocolo HTTP, evento "All Events", URL
`http://nagare-relay:8787/jenkins?token=<RELAY_INBOUND_TOKEN>`.

**Alertmanager:**

```yaml
receivers:
  - name: nagare
    webhook_configs:
      - url: http://nagare-relay:8787/alertmanager
        send_resolved: true
        http_config:
          authorization:
            credentials_file: /etc/alertmanager/nagare-relay-token
```

Ponha `nagare_cards: NGK-12` no rótulo ou na anotação da regra para ligar o alerta a um
cartão; sem ela, o Nagare guarda o incidente como `unlinked` (sem cartão).
