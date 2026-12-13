"""Confere que a versao do Nagare e uma so (NGK-146, 13/12/2026).

A fonte e o ``pyproject.toml`` (PEP 440, ``2.0.0rc10``). O ``uv.lock`` repete o numero (o
``uv sync --locked`` do Dockerfile falha se ele ficar para tras: rode ``uv lock``), o
``web/package.json`` guarda a mesma versao em semver (``2.0.0-rc.10``) e a tag da imagem e
``v`` + semver (``v2.0.0-rc.10``). O ``imagem.yml`` roda este script com a tag antes do build e o teste
``tests/test_status.py`` roda sem ela.

    python tools/conferir_versao.py [--tag v2.0.0-rc.10]

Sai com 1 (e diz o que nao bate) quando algo diverge. So biblioteca padrao.
"""

from __future__ import annotations

import argparse
import json
import re
import sys
import tomllib
from pathlib import Path

RAIZ = Path(__file__).resolve().parents[1]

#: ``2.0.0``, ``2.0.0-rc.10``, ``2.0.0-beta.2``, ``2.0.0-alpha.1``
_SEMVER = re.compile(r"^(\d+)\.(\d+)\.(\d+)(?:-(alpha|beta|rc)\.(\d+))?$")
_PEP440 = {"alpha": "a", "beta": "b", "rc": "rc"}


def pep440(semver: str) -> str:
    """``2.0.0-rc.10`` -> ``2.0.0rc10``; recusa o que nao for semver deste formato."""
    m = _SEMVER.match(semver)
    if not m:
        raise ValueError(f"versao fora do formato X.Y.Z[-alpha|beta|rc.N]: {semver!r}")
    base = ".".join(m.group(i) for i in (1, 2, 3))
    return base + (f"{_PEP440[m.group(4)]}{m.group(5)}" if m.group(4) else "")


def versao_pyproject(raiz: Path = RAIZ) -> str:
    return str(tomllib.loads((raiz / "pyproject.toml").read_text("utf-8"))["project"]["version"])


def versao_web(raiz: Path = RAIZ) -> str:
    return str(json.loads((raiz / "web" / "package.json").read_text("utf-8"))["version"])


def versao_lock(raiz: Path = RAIZ) -> str | None:
    lock = tomllib.loads((raiz / "uv.lock").read_text("utf-8"))
    for pacote in lock.get("package", []):
        if pacote.get("name") == "nagare-kanban":
            return str(pacote.get("version"))
    return None


def divergencias(tag: str | None = None, raiz: Path = RAIZ) -> list[str]:
    fonte = versao_pyproject(raiz)
    problemas: list[str] = []
    lock = versao_lock(raiz)
    if lock != fonte:
        problemas.append(f"uv.lock {lock} != pyproject.toml {fonte} (rode uv lock)")
    web = versao_web(raiz)
    try:
        if pep440(web) != fonte:
            problemas.append(f"web/package.json {web} != pyproject.toml {fonte}")
    except ValueError as erro:
        problemas.append(f"web/package.json: {erro}")
    if tag is not None:
        semver = tag.removeprefix("v")
        try:
            if pep440(semver) != fonte:
                problemas.append(f"tag {tag} != pyproject.toml {fonte}")
        except ValueError as erro:
            problemas.append(f"tag: {erro}")
    return problemas


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--tag", help="a tag da imagem (v + semver)")
    args = parser.parse_args(argv)
    problemas = divergencias(args.tag)
    for problema in problemas:
        print(f"versao divergente: {problema}", file=sys.stderr)
    if not problemas:
        print(f"versao {versao_pyproject()} confere")
    return 1 if problemas else 0


if __name__ == "__main__":
    sys.exit(main())
