"""Integracao DevOps, F3 (NGK-135, DVO-11, DV37, 09/12/2026): a liberacao ao cliente por
feature flag. Os tradutores de LaunchDarkly, Unleash e OpenFeature dizem o que cada ambiente
serve (released a todos ou a um publico, partial, rolledback) e o gancho
``/hooks/{integracao}/{fonte}`` confere a assinatura de cada ferramenta, liga o evento ao
cartao e guarda o vinculo ``feature_flag``.
"""

from __future__ import annotations

import hashlib
import hmac
import json
import time
import uuid
from typing import Any

import pytest
from backend.app.devops.adapters import translate
from backend.app.devops.canonical import normalize

from test_devops_f1 import novo

API = "/api/v1"


# ---------------------------------------------------------------------------
# helpers
# ---------------------------------------------------------------------------


@pytest.fixture()
def master(auth) -> dict[str, str]:
    return auth("master")


@pytest.fixture()
def quadro(client, master):
    body = {"name": f"F3 {uuid.uuid4().hex[:8]}", "kind": "operational", "template": "simple"}
    response = client.post(f"{API}/boards", json=body, headers=master)
    assert response.status_code == 201, response.text
    board = response.json()
    yield board
    client.delete(f"{API}/boards/{board['id']}?hard=true", headers=master)


def ok(response) -> Any:
    assert response.status_code in (200, 201, 202), response.text
    return response.json()


def _fonte(client, headers, fonte: str) -> dict[str, Any]:
    body = {"name": f"{fonte} {uuid.uuid4().hex[:6]}", "source": fonte}
    return ok(client.post(f"{API}/integrations", json=body, headers=headers))


def _url(criada: dict[str, Any], fonte: str) -> str:
    return f"{API}/hooks/{criada['integration']['id']}/{fonte}"


def _vinculos(client, headers, card) -> list[dict[str, Any]]:
    entrega = ok(client.get(f"{API}/cards/{card['key']}/delivery", headers=headers))
    return [link for link in entrega["links"] if link["kind"] == "feature_flag"]


def _canonico(eventos: list[dict[str, Any]]) -> list[tuple[Any, ...]]:
    """``(ambiente, outcome, percentage, audience, trigger)`` de cada evento normalizado."""
    saida = []
    for evento in eventos:
        n = normalize(evento)
        assert n.kind == "feature"
        saida.append((n.environment, n.outcome, n.percentage, n.audience, n.trigger))
    return saida


# ---------------------------------------------------------------------------
# LaunchDarkly
# ---------------------------------------------------------------------------


def _ld_flag(
    key: str,
    *,
    prod: dict[str, Any] | None = None,
    test: dict[str, Any] | None = None,
    variations: list[Any] | None = None,
    tags: list[str] | None = None,
) -> dict[str, Any]:
    desligado = {"on": False, "fallthrough": {"variation": 0}, "offVariation": 1}
    return {
        "key": key,
        "name": "Checkout novo",
        "description": "A tela nova de pagamento",
        "tags": tags or [],
        "variations": [{"value": v} for v in (variations or [True, False])],
        "environments": {"production": prod or desligado, "test": test or desligado},
    }


def _ld(previous: dict[str, Any] | None, current: dict[str, Any], **extra: Any) -> dict[str, Any]:
    return {
        "_id": uuid.uuid4().hex,
        "kind": "flag",
        "date": int(time.time() * 1000),
        "name": current["name"],
        "member": {"email": "ana@acme.com", "firstName": "Ana"},
        "accesses": [{"action": "updateOn", "resource": "proj/loja:env/production:flag/x"}],
        "_links": {"site": {"href": "/loja/production/features/x"}},
        "previousVersion": previous,
        "currentVersion": current,
        **extra,
    }


def _ligada(fallthrough: dict[str, Any], **extra: Any) -> dict[str, Any]:
    return {"on": True, "fallthrough": fallthrough, "offVariation": 1, **extra}


def _rollout(on: int) -> dict[str, Any]:
    return {
        "rollout": {
            "variations": [{"variation": 0, "weight": on}, {"variation": 1, "weight": 100000 - on}]
        }
    }


def test_launchdarkly_decide_por_ambiente_que_mudou() -> None:
    antes = _ld_flag("ngk-12-checkout", tags=["NGK-13", "web"])
    parcial = _ld_flag("ngk-12-checkout", prod=_ligada(_rollout(10000)), tags=["NGK-13"])
    eventos = translate("launchdarkly", {}, _ld(antes, parcial))
    # só production mudou: um evento, parcial de 10%
    assert len(eventos) == 1
    evento = eventos[0]
    assert evento["type"] == "dev.nagare.ext.feature.released.0.2.0"
    assert evento["source"] == "launchdarkly/loja"
    assert evento["subject"] == "ngk-12-checkout"
    assert evento["nagareactor"] == "ana@acme.com"
    content = evento["data"]["subject"]["content"]
    assert content["url"] == "https://app.launchdarkly.com/loja/production/features/x"
    assert content["card_keys"] == ["NGK-12", "NGK-13"]
    assert _canonico(eventos) == [("production", "partial", 10.0, False, None)]

    # uma regra serve true, o resto não: liberada para um público
    publico = _ld_flag(
        "ngk-12-checkout", prod=_ligada({"variation": 1}, rules=[{"variation": 0, "clauses": []}])
    )
    assert _canonico(translate("launchdarkly", {}, _ld(parcial, publico))) == [
        ("production", "released", 0.0, True, "feature_released")
    ]
    # alvos individuais também são um público
    alvos = _ld_flag(
        "ngk-12-checkout",
        prod=_ligada({"variation": 1}, targets=[{"values": ["u1"], "variation": 0}]),
    )
    assert _canonico(translate("launchdarkly", {}, _ld(antes, alvos)))[0][1:4] == (
        "released",
        0.0,
        True,
    )

    # 100% em production e test de uma vez: dois eventos, ids diferentes
    todos = _ld_flag(
        "ngk-12-checkout",
        prod=_ligada(_rollout(100000)),
        test=_ligada({"variation": 0}),
    )
    entrega = _ld(publico, todos)
    eventos = translate("launchdarkly", {}, entrega)
    assert _canonico(eventos) == [
        ("production", "released", 100.0, False, "feature_released"),
        ("test", "released", 100.0, False, "feature_released"),
    ]
    assert [e["id"] for e in eventos] == [
        f"launchdarkly/{entrega['_id']}/production",
        f"launchdarkly/{entrega['_id']}/test",
    ]

    # desligada depois de ligada: rollback; o que segue igual não manda nada
    desligada = _ld_flag("ngk-12-checkout", test=_ligada({"variation": 0}))
    eventos = translate("launchdarkly", {}, _ld(todos, desligada))
    assert [e["type"] for e in eventos] == ["dev.nagare.ext.feature.rolledback.0.2.0"]
    assert _canonico(eventos) == [("production", "rolledback", 0.0, False, None)]


def test_launchdarkly_multivariada_e_o_que_nao_e_flag() -> None:
    # sem booleanos: toda variação que não é a de desligada serve a funcionalidade
    antes = _ld_flag("busca", variations=["nova", "velha"])
    depois = _ld_flag("busca", variations=["nova", "velha"], prod=_ligada({"variation": 0}))
    assert _canonico(translate("launchdarkly", {}, _ld(antes, depois))) == [
        ("production", "released", 100.0, False, "feature_released")
    ]
    # flag criada já ligada (sem a versão anterior)
    assert len(translate("launchdarkly", {}, _ld(None, depois))) == 1
    # ligada servindo false para todos: nada liberado, nada a mandar
    falso = _ld_flag("busca", prod=_ligada({"variation": 1}))
    assert translate("launchdarkly", {}, _ld(antes, falso)) == []
    assert translate("launchdarkly", {}, {"kind": "project", "currentVersion": {}}) == []
    assert translate("launchdarkly", {}, {"kind": "flag"}) == []


# ---------------------------------------------------------------------------
# Unleash
# ---------------------------------------------------------------------------


def _unleash(tipo: str, data: Any = None, pre: Any = None, **extra: Any) -> dict[str, Any]:
    return {
        "id": extra.pop("id", 501),
        "type": tipo,
        "createdBy": "bia@acme.com",
        "createdAt": "2026-12-09T10:00:00.000Z",
        "featureName": "ngk-20-pix",
        "project": "loja",
        "environment": "production",
        "data": data,
        "preData": pre,
        "tags": [{"type": "simple", "value": "NGK-21"}],
        **extra,
    }


def _estrategia(nome: str, **extra: Any) -> dict[str, Any]:
    return {"name": nome, "parameters": extra.pop("parameters", {}), **extra}


def test_unleash_ambiente_e_estrategias() -> None:
    ligado = translate("unleash", {}, _unleash("feature-environment-enabled"))
    assert _canonico(ligado) == [("production", "released", 100.0, False, "feature_released")]
    evento = ligado[0]
    assert evento["id"] == "unleash/501" and evento["source"] == "unleash/loja"
    assert evento["time"] == "2026-12-09T10:00:00.000Z"
    assert evento["data"]["subject"]["content"]["card_keys"] == ["NGK-20", "NGK-21"]
    assert normalize(evento).time == "2026-12-09T10:00:00Z"

    gradual = _estrategia("flexibleRollout", parameters={"rollout": "30", "stickiness": "default"})
    antes = _estrategia("flexibleRollout", parameters={"rollout": "10"})
    assert _canonico(
        translate("unleash", {}, _unleash("feature-strategy-update", gradual, antes))
    ) == [("production", "partial", 30.0, False, None)]
    cem = _estrategia("flexibleRollout", parameters={"rollout": "100"})
    assert _canonico(translate("unleash", {}, _unleash("feature-strategy-update", cem, gradual)))[
        0
    ][1:3] == ("released", 100.0)
    usuarios = _estrategia("userWithId", parameters={"userIds": "u1,u2"})
    assert _canonico(translate("unleash", {}, _unleash("feature-strategy-add", usuarios)))[0][
        1:4
    ] == ("released", 0.0, True)
    restrito = _estrategia(
        "default", constraints=[{"contextName": "tenant", "operator": "IN", "values": ["acme"]}]
    )
    assert _canonico(translate("unleash", {}, _unleash("feature-strategy-add", restrito)))[0][
        1:4
    ] == ("released", 0.0, True)
    # a estratégia igual à anterior não muda nada
    assert translate("unleash", {}, _unleash("feature-strategy-update", gradual, gradual)) == []

    desligado = translate("unleash", {}, _unleash("feature-environment-disabled", id=502))
    assert [e["type"] for e in desligado] == ["dev.nagare.ext.feature.rolledback.0.2.0"]
    assert _canonico(desligado)[0][:2] == ("production", "rolledback")

    # remover uma estratégia não diz nada das que ficaram; outros tipos também não
    assert translate("unleash", {}, _unleash("feature-strategy-remove", None, gradual)) == []
    assert translate("unleash", {}, _unleash("feature-tagged")) == []
    assert translate("unleash", {}, {"type": "feature-environment-enabled"}) == []


def test_unleash_evento_legado_da_v3() -> None:
    data = {"name": "ngk-20-pix", "enabled": True, "strategies": [{"name": "default"}]}
    assert _canonico(translate("unleash", {}, _unleash("feature-updated", data))) == [
        ("production", "released", 100.0, False, "feature_released")
    ]
    desligado = {**data, "enabled": False}
    assert _canonico(translate("unleash", {}, _unleash("feature-updated", desligado)))[0][1] == (
        "rolledback"
    )


# ---------------------------------------------------------------------------
# OpenFeature (formato proprio do Nagare)
# ---------------------------------------------------------------------------


def test_openfeature_formato_proprio_e_lista() -> None:
    corpo = [
        {"flag": "ngk-30-busca", "environment": "prod", "state": "on", "provider": "flagd"},
        {"flag": "frete", "environment": "prod", "state": "partial", "percentage": 25},
        {"flag": "cupom", "environment": "hml", "state": "on", "audience": True},
        {"flag": "antigo", "environment": "prod", "state": "off", "card_keys": ["ngk-31"]},
        {"environment": "prod", "state": "on"},  # sem flag: ignorado
        "lixo",
    ]
    eventos = translate("openfeature", {}, corpo)
    assert _canonico(eventos) == [
        ("prod", "released", 100.0, False, "feature_released"),
        ("prod", "partial", 25.0, False, None),
        ("hml", "released", None, True, "feature_released"),
        ("prod", "rolledback", 0.0, False, None),
    ]
    assert eventos[0]["source"] == "openfeature/flagd"
    assert normalize(eventos[0]).explicit_keys == ["NGK-30"]
    assert normalize(eventos[3]).explicit_keys == ["NGK-31"]
    # o mesmo corpo de novo tem o mesmo id (o Nagare descarta o repetido)
    assert [e["id"] for e in translate("openfeature", {}, corpo)] == [e["id"] for e in eventos]
    # um objeto só, com id e hora próprios
    um = {"flag": "x", "state": "on", "id": "app-1/x/1", "time": "2026-12-01T12:00:00Z"}
    [evento] = translate("openfeature", {}, um)
    assert evento["id"] == "app-1/x/1" and evento["time"] == "2026-12-01T12:00:00Z"
    # ligada para 0%: nada a mandar
    assert translate("openfeature", {}, {"flag": "x", "state": "on", "percentage": 0}) == []


# ---------------------------------------------------------------------------
# o gancho, de ponta a ponta
# ---------------------------------------------------------------------------


def _assinar_ld(segredo: str, corpo: bytes) -> str:
    return hmac.new(segredo.encode(), corpo, hashlib.sha256).hexdigest()


def test_gancho_launchdarkly_assinado_liga_e_volta(client, master, quadro) -> None:
    card = novo(client, master, quadro, "In Progress")
    criada = _fonte(client, master, "launchdarkly")
    assert criada["integration"]["hook_url"].endswith("/launchdarkly")
    chave = f"{card['key'].lower()}-checkout"
    antes = _ld_flag(chave)
    ligada = _ld_flag(chave, prod=_ligada({"variation": 0}))
    bruto = json.dumps(_ld(antes, ligada)).encode()
    url = _url(criada, "launchdarkly")

    errado = client.post(url, content=bruto, headers={"X-LD-Signature": "00" * 32})
    assert errado.status_code == 401
    assert client.post(url, content=bruto).status_code == 401

    assinatura = {"X-LD-Signature": _assinar_ld(criada["secret"], bruto)}
    [resultado] = ok(client.post(url, content=bruto, headers=assinatura))["results"]
    assert resultado["result"] == "accepted" and resultado["cards"] == [card["key"]]
    [vinculo] = _vinculos(client, master, card)
    assert vinculo["state"] == "released" and vinculo["external_id"].endswith(f":{chave}")
    # a reentrega da mesma entrada do LaunchDarkly é repetida
    again = ok(client.post(url, content=bruto, headers=assinatura))["results"][0]
    assert again["result"] == "duplicate"

    bruto = json.dumps(_ld(ligada, antes)).encode()
    assinatura = {"X-LD-Signature": _assinar_ld(criada["secret"], bruto)}
    [volta] = ok(client.post(url, content=bruto, headers=assinatura))["results"]
    assert volta["result"] == "accepted"
    [vinculo] = _vinculos(client, master, card)
    assert vinculo["state"] == "rolledback"
    client.delete(f"{API}/integrations/{criada['integration']['id']}", headers=master)


def test_gancho_unleash_pelo_authorization(client, master, quadro) -> None:
    card = novo(client, master, quadro, "In Progress")
    criada = _fonte(client, master, "unleash")
    url = _url(criada, "unleash")
    corpo = _unleash("feature-environment-enabled", id=uuid.uuid4().int % 10**9)
    corpo["featureName"] = f"{card['key'].lower()}-pix"
    corpo["tags"] = []

    assert client.post(url, json=corpo, headers={"Authorization": "errado"}).status_code == 401
    assert client.post(url, json=corpo).status_code == 401
    [resultado] = ok(client.post(url, json=corpo, headers={"Authorization": criada["secret"]}))[
        "results"
    ]
    assert resultado["cards"] == [card["key"]]
    assert _vinculos(client, master, card)[0]["state"] == "released"

    desligado = {**corpo, "id": corpo["id"] + 1, "type": "feature-environment-disabled"}
    token = {"X-Nagare-Token": criada["secret"]}
    assert ok(client.post(url, json=desligado, headers=token))["results"][0]["result"] == (
        "accepted"
    )
    assert _vinculos(client, master, card)[0]["state"] == "rolledback"
    # um tipo que o Nagare não usa responde 202 sem eventos
    outro = {**corpo, "type": "feature-tagged"}
    assert ok(client.post(url, json=outro, headers=token))["results"] == []
    client.delete(f"{API}/integrations/{criada['integration']['id']}", headers=master)


def test_gancho_openfeature_por_token_ou_assinatura(client, master, quadro) -> None:
    card = novo(client, master, quadro, "In Progress")
    criada = _fonte(client, master, "openfeature")
    url = _url(criada, "openfeature")
    corpo = [
        {
            "flag": "checkout",
            "environment": "prod",
            "state": "on",
            "card_keys": [card["key"]],
            "time": "2026-12-09T12:00:00Z",
        },
        {"flag": "busca", "environment": "prod", "state": "partial", "percentage": 10},
    ]
    resposta = ok(client.post(url, json=corpo, headers={"X-Nagare-Token": criada["secret"]}))
    resultados = resposta["results"]
    assert [r["result"] for r in resultados] == ["accepted", "unlinked"]
    assert resultados[0]["cards"] == [card["key"]]
    assert _vinculos(client, master, card)[0]["state"] == "released"

    # sem token, a assinatura do gancho genérico (carimbo + corpo) também vale
    bruto = json.dumps({**corpo[0], "state": "off", "time": "2026-12-09T13:00:00Z"}).encode()
    agora = str(int(time.time()))
    assinatura = hmac.new(
        criada["secret"].encode(), agora.encode() + b"." + bruto, hashlib.sha256
    ).hexdigest()
    headers = {"X-Nagare-Timestamp": agora, "X-Nagare-Signature-256": f"sha256={assinatura}"}
    assert ok(client.post(url, content=bruto, headers=headers))["results"][0]["cards"] == [
        card["key"]
    ]
    assert _vinculos(client, master, card)[0]["state"] == "rolledback"
    assert client.post(url, json=corpo, headers={"X-Nagare-Token": "errado"}).status_code == 401
    client.delete(f"{API}/integrations/{criada['integration']['id']}", headers=master)


def test_fontes_de_flag_no_seletor_de_integracao(client, master) -> None:
    for fonte in ("launchdarkly", "unleash", "openfeature"):
        criada = _fonte(client, master, fonte)
        assert criada["integration"]["source"] == fonte
        assert criada["integration"]["hook_url"].endswith(f"/{fonte}")
        client.delete(f"{API}/integrations/{criada['integration']['id']}", headers=master)
