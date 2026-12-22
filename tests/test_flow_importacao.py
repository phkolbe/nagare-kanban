"""O cálculo do fluxo não carrega o banco (KAWA-104, M2 do Kawa).

Cada módulo de cálculo é importado num Python novo, para que nada que a suíte já carregou
esconda uma dependência. Quem lê o banco é o ``backend.app.flow.adapter``; os módulos de cálculo
só chegam a ele quando recebem uma sessão.
"""

from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

RAIZ = Path(__file__).resolve().parents[1]

#: O que calcula: importável sem banco.
CALCULO = ("intervals", "metrics", "forecast", "xmr", "impact", "kmm")

#: O que a importação não pode trazer.
PROIBIDOS = ("sqlalchemy", "alembic", "backend.app.db", "backend.app.models", "backend.app.devops")

PROGRAMA = """
import importlib, json, sys
importlib.import_module(sys.argv[1])
print(json.dumps(sorted(sys.modules)))
"""


def _carregados(modulo: str) -> set[str]:
    saida = subprocess.run(
        [sys.executable, "-c", PROGRAMA, modulo],
        cwd=RAIZ,
        capture_output=True,
        text=True,
        encoding="utf-8",
        timeout=60,
        check=False,
    )
    assert saida.returncode == 0, saida.stderr
    return set(json.loads(saida.stdout))


def _proibidos(carregados: set[str]) -> list[str]:
    return sorted(
        nome
        for nome in carregados
        if any(nome == proibido or nome.startswith(f"{proibido}.") for proibido in PROIBIDOS)
    )


def test_importar_o_calculo_nao_carrega_o_banco() -> None:
    achados = {
        modulo: trazidos
        for modulo in CALCULO
        if (trazidos := _proibidos(_carregados(f"backend.app.flow.{modulo}")))
    }
    assert achados == {}


def test_a_verificacao_enxerga_o_banco_quando_ele_vem() -> None:
    """O contraponto: o adaptador lê o banco, e a mesma verificação tem de acusá-lo."""
    trazidos = _proibidos(_carregados("backend.app.flow.adapter"))
    assert "sqlalchemy" in trazidos
    assert "backend.app.models" in trazidos
