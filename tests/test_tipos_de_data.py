"""Dias e instantes vindos do cliente (NGK-128, 06/12/2026).

O campo valida como data e guarda o texto ISO; o tipo declarado é ``str``, para que o que o
modelo guarda e o que ele serializa concordem (sem o aviso do serializador do Pydantic).
"""

from __future__ import annotations

import warnings
from datetime import date

import pytest
from backend.app.schemas import DayText, InstantText
from pydantic import BaseModel, ValidationError


class _Prazo(BaseModel):
    dia: DayText | None = None
    em: InstantText | None = None


@pytest.mark.parametrize(
    ("entrada", "dia"),
    [
        ("2026-11-30", "2026-11-30"),
        ("2026-11-30T23:00:00-03:00", "2026-11-30"),
        (date(2026, 11, 30), "2026-11-30"),
    ],
)
def test_dia_vira_texto_iso_e_serializa_sem_aviso(entrada: object, dia: str) -> None:
    modelo = _Prazo(dia=entrada)
    assert modelo.dia == dia
    with warnings.catch_warnings():
        warnings.simplefilter("error")
        assert modelo.model_dump() == {"dia": dia, "em": None}
        assert modelo.model_dump(mode="json")["dia"] == dia


def test_instante_guarda_o_fuso_de_origem() -> None:
    modelo = _Prazo(em="2026-11-30T10:00:00-03:00")
    assert modelo.em == "2026-11-30T10:00:00-03:00"
    with warnings.catch_warnings():
        warnings.simplefilter("error")
        modelo.model_dump()


@pytest.mark.parametrize("ruim", ["30/11/2026", "2026-13-01", "amanha"])
def test_dia_torto_e_recusado(ruim: object) -> None:
    with pytest.raises(ValidationError):
        _Prazo(dia=ruim)


def test_esquema_continua_dizendo_data() -> None:
    props = _Prazo.model_json_schema()["properties"]
    assert {"type": "string", "format": "date"} in props["dia"]["anyOf"]
    assert {"type": "string", "format": "date-time"} in props["em"]["anyOf"]
