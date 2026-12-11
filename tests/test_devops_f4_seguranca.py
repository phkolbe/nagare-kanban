"""Integracao DevOps, F4 (NGK-136, plano-integracao-devops §6, DVO-15, 10/12/2026).

Seguranca vira demanda: o achado de uma ferramenta (Dependabot, Snyk, Trivy, CodeQL) vira
cartao no Backlog do projeto que lista o repositorio, com a classe e o prazo da
severidade; o mesmo CVE no mesmo pacote e repositorio e um cartao so, venha de que
ferramenta vier; "corrigido" propoe a entrega; o SLA de correcao e lido como o SLE. E os
tradutores de incidente (PagerDuty, Opsgenie, Sentry, Alertmanager/Grafana).
"""

from __future__ import annotations

import hashlib
import hmac
import json
import uuid
from collections.abc import Iterator
from datetime import UTC, datetime, timedelta
from typing import Any

import pytest
from backend.app.devops import adapters
from backend.app.devops.canonical import finding_key, normalize, severity

from test_devops_f1 import coluna, enviar
from test_devops_f4 import iso, master, projeto, quadro  # noqa: F401 (fixtures)

API = "/api/v1"


def _assinar(secret: str, corpo: bytes) -> str:
    return hmac.new(secret.encode(), corpo, hashlib.sha256).hexdigest()


@pytest.fixture()
def repositorio(client, master, quadro, projeto) -> str:  # noqa: F811
    """O projeto do teste lista um repositorio so dele (o achado cai nele)."""
    nome = f"phkolbe/app-{uuid.uuid4().hex[:6]}"
    ajuste = client.put(
        f"{API}/devops/project-settings/{projeto['id']}",
        json={"repositories": [nome], "security_board_id": quadro["id"]},
        headers=master,
    )
    assert ajuste.status_code == 200, ajuste.text
    return nome


def _integracao(client, master, fonte: str) -> dict[str, Any]:  # noqa: F811
    body = {"name": f"{fonte} {uuid.uuid4().hex[:6]}", "source": fonte}
    response = client.post(f"{API}/integrations", json=body, headers=master)
    assert response.status_code == 201, response.text
    return response.json()


@pytest.fixture()
def ferramentas(client, master) -> Iterator[dict[str, dict[str, Any]]]:  # noqa: F811
    criadas = {f: _integracao(client, master, f) for f in ("dependabot", "snyk", "trivy")}
    yield criadas
    for criada in criadas.values():
        client.delete(f"{API}/integrations/{criada['integration']['id']}", headers=master)


def dependabot(acao: str, repo: str, cve: str, pacote: str, sev: str, numero: int = 1) -> dict:
    agora = iso(datetime.now(UTC))
    return {
        "action": acao,
        "alert": {
            "number": numero,
            "state": "open" if acao == "created" else acao,
            "html_url": f"https://github.com/{repo}/security/dependabot/{numero}",
            "created_at": agora,
            "updated_at": agora,
            "fixed_at": agora if acao == "fixed" else None,
            "dependency": {"package": {"name": pacote}, "manifest_path": "package-lock.json"},
            "security_advisory": {"cve_id": cve, "ghsa_id": "GHSA-xxxx", "summary": "Prototype"},
            "security_vulnerability": {
                "severity": sev,
                "package": {"name": pacote},
                "first_patched_version": {"identifier": "4.17.21"},
            },
        },
        "repository": {"full_name": repo},
    }


def gancho_github(client, criada, corpo: dict, evento: str = "dependabot_alert"):
    bruto = json.dumps(corpo).encode()
    fonte = criada["integration"]["source"]
    return client.post(
        f"{API}/hooks/{criada['integration']['id']}/{fonte}",
        content=bruto,
        headers={
            "X-GitHub-Event": evento,
            "X-GitHub-Delivery": uuid.uuid4().hex,
            "X-Hub-Signature-256": "sha256=" + _assinar(criada["secret"], bruto),
        },
    )


def snyk(repo: str, novos: list[dict], removidos: list[dict] | None = None) -> dict:
    return {
        "project": {"id": "p1", "name": f"{repo}:package.json", "browseUrl": "https://snyk"},
        "newIssues": novos,
        "removedIssues": removidos or [],
    }


def snyk_issue(cve: str, pacote: str, sev: str) -> dict:
    return {
        "id": f"SNYK-JS-{pacote.upper()}-1",
        "issueType": "vuln",
        "pkgName": pacote,
        "pkgVersions": ["4.17.0"],
        "issueData": {"identifiers": {"CVE": [cve]}, "severity": sev, "title": "Prototype"},
        "fixInfo": {"fixedIn": ["4.17.21"]},
    }


def gancho_snyk(client, criada, corpo: dict):
    bruto = json.dumps(corpo).encode()
    return client.post(
        f"{API}/hooks/{criada['integration']['id']}/snyk",
        content=bruto,
        headers={
            "X-Snyk-Event": "project_snapshot/v0",
            "X-Hub-Signature": "sha256=" + _assinar(criada["secret"], bruto),
        },
    )


def cve() -> str:
    return f"CVE-2026-{uuid.uuid4().int % 90000 + 10000}"


def achados(client, headers, **filtros) -> list[dict[str, Any]]:
    resposta = client.get(f"{API}/security/findings", params=filtros, headers=headers)
    assert resposta.status_code == 200, resposta.text
    return resposta.json()["items"]


def test_dependabot_vira_cartao_e_snyk_nao_duplica(
    client,
    master,  # noqa: F811
    quadro,  # noqa: F811
    projeto,  # noqa: F811
    repositorio,
    ferramentas,
) -> None:
    ident = cve()
    resposta = gancho_github(
        client,
        ferramentas["dependabot"],
        dependabot("created", repositorio, ident, "lodash", "high"),
    )
    assert resposta.status_code == 202, resposta.text
    meus = achados(client, master, project_id=projeto["id"])
    assert len(meus) == 1
    achado = meus[0]
    assert achado["identifier"] == ident
    assert achado["severity"] == "high"
    assert achado["service_class"] == "fixed_date"
    assert achado["sla"]["days"] == 7
    assert achado["tools"] == ["dependabot"]
    cartao = client.get(f"{API}/cards/{achado['card']['id']}", headers=master).json()
    assert cartao["service_class"] == "fixed_date"
    assert cartao["column_id"] == coluna(quadro, "Backlog")
    assert cartao["project_id"] == projeto["id"]
    assert cartao["due_date"] is not None
    assert ident in cartao["title"] and "lodash" in cartao["title"]
    assert "security" in cartao["tags"]

    # O Snyk acha o mesmo CVE no mesmo pacote e repositorio: o mesmo achado, sem cartao novo.
    resposta = gancho_snyk(
        client, ferramentas["snyk"], snyk(repositorio, [snyk_issue(ident, "lodash", "high")])
    )
    assert resposta.status_code == 202, resposta.text
    meus = achados(client, master, project_id=projeto["id"])
    assert len(meus) == 1
    assert meus[0]["tools"] == ["dependabot", "snyk"]

    # O Dependabot corrige, o Snyk ainda acusa: continua aberto, sem proposta.
    gancho_github(
        client, ferramentas["dependabot"], dependabot("fixed", repositorio, ident, "lodash", "high")
    )
    assert achados(client, master, project_id=projeto["id"])[0]["state"] == "open"
    propostas = client.get(f"{API}/cards/{cartao['id']}/proposals", headers=master).json()
    assert propostas == []

    # O Snyk tambem deixa de acusar: corrigido, propoe a entrega.
    gancho_snyk(
        client,
        ferramentas["snyk"],
        snyk(repositorio, [], [snyk_issue(ident, "lodash", "high")]),
    )
    achado = achados(client, master, project_id=projeto["id"])[0]
    assert achado["state"] == "fixed"
    assert achado["fixed_at"] is not None
    assert achado["sla"]["breached"] is False
    propostas = client.get(f"{API}/cards/{cartao['id']}/proposals", headers=master).json()
    assert [p["to_column_name"] for p in propostas] == ["Done"]

    # A aba Entrega do cartao mostra o achado e o SLA.
    entrega = client.get(f"{API}/cards/{cartao['id']}/delivery", headers=master).json()
    assert entrega["finding"]["id"] == achado["id"]
    assert any(link["kind"] == "vulnerability" for link in entrega["links"])


def test_severidade_decide_classe_e_se_vira_cartao(
    client,
    master,  # noqa: F811
    quadro,  # noqa: F811
    projeto,  # noqa: F811
    repositorio,
    ferramentas,
) -> None:
    critico, baixo = cve(), cve()
    gancho_github(
        client,
        ferramentas["dependabot"],
        dependabot("created", repositorio, critico, "axios", "critical", 2),
    )
    gancho_github(
        client,
        ferramentas["dependabot"],
        dependabot("created", repositorio, baixo, "debug", "low", 3),
    )
    por_id = {a["identifier"]: a for a in achados(client, master, project_id=projeto["id"])}
    assert por_id[baixo]["card"] is None  # baixa: so conta
    assert por_id[baixo]["sla"]["days"] == 90
    urgente = client.get(f"{API}/cards/{por_id[critico]['card']['id']}", headers=master).json()
    assert urgente["service_class"] == "expedite"
    backlog = client.get(f"{API}/cards?board_id={quadro['id']}", headers=master).json()
    itens = backlog.get("items", backlog) if isinstance(backlog, dict) else backlog
    da_coluna = sorted(
        (c for c in itens if c["column_id"] == coluna(quadro, "Backlog")),
        key=lambda c: c["position"],
    )
    assert da_coluna[0]["id"] == urgente["id"]  # urgente no topo

    # O mapa do projeto muda: baixa passa a virar cartao, padrao em 60 dias.
    mapa = {"low": {"service_class": "standard", "days": 60, "card": True}}
    ajuste = client.put(
        f"{API}/devops/project-settings/{projeto['id']}",
        json={"security_map": mapa},
        headers=master,
    )
    assert ajuste.status_code == 200, ajuste.text
    assert ajuste.json()["security_map"]["critical"]["days"] == 2  # o resto fica
    outro = cve()
    gancho_github(
        client, ferramentas["dependabot"], dependabot("created", repositorio, outro, "ms", "low", 4)
    )
    novo = next(
        a for a in achados(client, master, project_id=projeto["id"]) if a["identifier"] == outro
    )
    assert novo["card"] is not None
    assert novo["sla"]["days"] == 60


def test_varredura_do_trivy_corrige_o_que_sumiu(
    client,
    master,  # noqa: F811
    quadro,  # noqa: F811
    projeto,  # noqa: F811
    repositorio,
    ferramentas,
) -> None:
    um, dois = cve(), cve()

    def relatorio(*vulns: tuple[str, str]) -> dict[str, Any]:
        return {
            "ArtifactName": "app:latest",
            "Results": [
                {
                    "Target": "app:latest (alpine 3.20)",
                    "Vulnerabilities": [
                        {
                            "VulnerabilityID": ident,
                            "PkgName": pacote,
                            "InstalledVersion": "1.0",
                            "FixedVersion": "1.1",
                            "Severity": "MEDIUM",
                            "Title": f"Falha em {pacote}",
                        }
                        for ident, pacote in vulns
                    ],
                }
            ],
        }

    trivy = ferramentas["trivy"]
    url = f"{API}/hooks/{trivy['integration']['id']}/trivy"
    cabecalhos = {"Authorization": f"Bearer {trivy['secret']}", "X-Nagare-Repository": repositorio}
    primeira = relatorio((um, "openssl"), (dois, "zlib"))
    resposta = client.post(
        url,
        json=primeira,
        headers={**cabecalhos, "X-Nagare-Time": iso(datetime.now(UTC) - timedelta(hours=1))},
    )
    assert resposta.status_code == 202, resposta.text
    por_id = {a["identifier"]: a for a in achados(client, master, project_id=projeto["id"])}
    assert por_id[um]["severity"] == "medium" and por_id[um]["sla"]["days"] == 30
    assert por_id[um]["card"] is not None

    segunda = relatorio((um, "openssl"))
    resposta = client.post(
        url, json=segunda, headers={**cabecalhos, "X-Nagare-Time": iso(datetime.now(UTC))}
    )
    assert resposta.status_code == 202, resposta.text
    por_id = {a["identifier"]: a for a in achados(client, master, project_id=projeto["id"])}
    assert por_id[um]["state"] == "open"
    assert por_id[dois]["state"] == "fixed"

    # Token errado: recusado.
    ruim = client.post(url, json=segunda, headers={"Authorization": "Bearer nao"})
    assert ruim.status_code == 401

    # SLA de correcao, por severidade, no quadro.
    janela = {
        "from": iso(datetime.now(UTC) - timedelta(days=1)),
        "to": iso(datetime.now(UTC) + timedelta(hours=1)),
    }
    sla = client.get(f"{API}/boards/{quadro['id']}/metrics/security", params=janela, headers=master)
    assert sla.status_code == 200, sla.text
    media = next(r for r in sla.json()["by_severity"] if r["severity"] == "medium")
    assert media["closed"] >= 1 and media["in_sla"] >= 1
    assert media["open"] >= 1
    assert media["sla_days"] == [30]


def test_codeql_usa_regra_e_arquivo(
    client,
    master,  # noqa: F811
    projeto,  # noqa: F811
    repositorio,
) -> None:
    criada = _integracao(client, master, "codeql")
    corpo = {
        "action": "created",
        "alert": {
            "number": 9,
            "html_url": "https://github.com/x/y/security/code-scanning/9",
            "created_at": iso(datetime.now(UTC)),
            "rule": {
                "id": f"js/sql-injection-{uuid.uuid4().hex[:4]}",
                "severity": "error",
                "security_severity_level": "critical",
                "description": "SQL injection",
            },
            "tool": {"name": "CodeQL"},
            "most_recent_instance": {"location": {"path": "src/db.js"}},
        },
        "repository": {"full_name": repositorio},
    }
    resposta = gancho_github(client, criada, corpo, "code_scanning_alert")
    assert resposta.status_code == 202, resposta.text
    achado = next(
        a for a in achados(client, master, project_id=projeto["id"]) if a["file"] == "src/db.js"
    )
    assert achado["identifier"] is None
    assert achado["rule"] == corpo["alert"]["rule"]["id"]
    assert achado["severity"] == "critical"
    assert achado["key"].endswith("|src/db.js")
    client.delete(f"{API}/integrations/{criada['integration']['id']}", headers=master)


def test_json_nativo_pelo_events_usa_o_mesmo_tradutor(
    client,
    master,  # noqa: F811
    projeto,  # noqa: F811
    repositorio,
) -> None:
    """O relay e a CLI mandam o corpo nativo num CloudEvent ``dev.nagare.ext.native``."""
    generica = _integracao(client, master, "generic")
    ident = cve()
    nativo = {
        "specversion": "1.0",
        "id": uuid.uuid4().hex,
        "source": "nagare-relay/dependabot",
        "type": "dev.nagare.ext.native",
        "nagarenative": "dependabot",
        "data": {
            "headers": {"X-GitHub-Event": "dependabot_alert"},
            "body": dependabot("created", repositorio, ident, "express", "medium", 5),
        },
    }
    resposta = enviar(client, generica, nativo)
    assert resposta.status_code == 202, resposta.text
    assert resposta.json()["results"][0]["result"] in ("accepted", "unlinked")
    achado = next(a for a in achados(client, master) if a["identifier"] == ident)
    assert achado["tools"] == ["dependabot"]
    assert achado["project_id"] == projeto["id"]
    desconhecido = {**nativo, "id": uuid.uuid4().hex, "nagarenative": "nao-existe"}
    recusado = enviar(client, generica, desconhecido)
    assert recusado.json()["results"][0]["result"] == "rejected"
    client.delete(f"{API}/integrations/{generica['integration']['id']}", headers=master)


def test_flag_desligada_nao_cria_achado(client, master, repositorio, ferramentas) -> None:  # noqa: F811
    flag = client.patch(
        f"{API}/flags/devops_security_demand", json={"is_enabled": False}, headers=master
    )
    assert flag.status_code == 200, flag.text
    try:
        ident = cve()
        gancho_github(
            client,
            ferramentas["dependabot"],
            dependabot("created", repositorio, ident, "x", "high"),
        )
        assert client.get(f"{API}/security/findings", headers=master).status_code == 403 or not [
            a for a in achados(client, master) if a["identifier"] == ident
        ]
    finally:
        client.patch(
            f"{API}/flags/devops_security_demand", json={"is_enabled": True}, headers=master
        )


# ---------------------------------------------------------------------------
# tradutores (sem banco)
# ---------------------------------------------------------------------------


def _um(fonte: str, corpo: dict, **cabecalhos: str) -> Any:
    eventos = adapters.translate(fonte, cabecalhos, corpo)
    assert eventos, f"{fonte} nao traduziu"
    return [normalize(e) for e in eventos]


def test_tradutor_pagerduty() -> None:
    corpo = {
        "event": {
            "id": "01ABC",
            "event_type": "incident.triggered",
            "occurred_at": "2026-12-10T12:00:00.000Z",
            "agent": {"summary": "Ana"},
            "data": {
                "id": "Q1",
                "type": "incident",
                "title": "API fora NGK-12",
                "html_url": "https://pd/Q1",
                "service": {"summary": "checkout"},
                "priority": {"summary": "P1"},
                "urgency": "high",
            },
        }
    }
    (n,) = _um("pagerduty", corpo)
    assert n.kind == "incident" and n.base.endswith(".detected")
    assert n.severity == "critical"
    assert n.service == "checkout"
    assert n.subject == "pagerduty/Q1"
    assert "NGK-12" in n.explicit_keys
    corpo["event"]["event_type"] = "incident.resolved"
    (n,) = _um("pagerduty", corpo)
    assert n.base.endswith(".resolved")
    corpo["event"]["event_type"] = "incident.acknowledged"
    assert adapters.translate("pagerduty", {}, corpo) == []


def test_tradutor_opsgenie_sentry_e_alertmanager() -> None:
    (n,) = _um(
        "opsgenie",
        {
            "action": "Create",
            "alert": {
                "alertId": "a1",
                "message": "Erro 500",
                "priority": "P2",
                "tags": ["env:prod", "service:api"],
                "createdAt": 1765368000000,
            },
        },
    )
    assert (n.severity, n.environment, n.service) == ("high", "prod", "api")
    (n,) = _um(
        "sentry",
        {
            "action": "triggered",
            "data": {
                "event": {
                    "issue_id": "77",
                    "title": "TypeError",
                    "environment": "production",
                    "level": "error",
                    "project_slug": "web",
                }
            },
        },
        **{"Sentry-Hook-Resource": "event_alert"},
    )
    assert (n.subject, n.severity, n.environment, n.service) == (
        "sentry/77",
        "high",
        "production",
        "web",
    )
    eventos = _um(
        "alertmanager",
        {
            "status": "firing",
            "alerts": [
                {
                    "status": "firing",
                    "labels": {"alertname": "Latencia", "severity": "warning", "env": "prod"},
                    "annotations": {"summary": "p99 alto"},
                    "fingerprint": "f1",
                    "startsAt": "2026-12-10T10:00:00Z",
                },
                {
                    "status": "resolved",
                    "labels": {"alertname": "Disco", "severity": "critical"},
                    "fingerprint": "f2",
                    "startsAt": "2026-12-10T09:00:00Z",
                    "endsAt": "2026-12-10T09:30:00Z",
                },
            ],
        },
    )
    assert [e.base.rsplit(".", 1)[-1] for e in eventos] == ["detected", "resolved"]
    assert eventos[0].severity == "medium" and eventos[0].environment == "prod"


def test_tradutores_de_seguranca_e_a_chave_do_achado() -> None:
    ident = "CVE-2026-1111"
    (dep,) = _um(
        "dependabot",
        dependabot("created", "Org/App", ident, "lodash", "moderate"),
        **{"X-GitHub-Event": "dependabot_alert"},
    )
    (sny,) = _um("snyk", snyk("org/app", [snyk_issue(ident, "lodash", "medium")]))
    assert dep.severity == sny.severity == "medium"
    assert finding_key(dep) == finding_key(sny)
    # O mesmo alerta pela integracao github cai no tradutor do Dependabot.
    via_github = adapters.translate(
        "github",
        {"X-GitHub-Event": "dependabot_alert"},
        dependabot("created", "org/app", ident, "lodash", "high"),
    )
    assert via_github and normalize(via_github[0]).kind == "vulnerability"
    assert severity("P3") == "medium"
    assert severity("fatal") == "critical"
    assert severity("bobagem") == "high"
