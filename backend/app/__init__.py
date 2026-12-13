"""Nagare Kanban application package.

Layout:
    config.py    settings, canonical feature flags and plans
    db.py        sqlite3 connection factory, migrations, query helpers
    models.py    dataclasses mirroring the DDL
    schemas.py   pydantic request/response contract shared by every router
    security.py  PBKDF2 password hashing + hand-rolled HS256 JWT
    deps.py      FastAPI dependencies: db, current user, RBAC, feature flags
    errors.py    ApiError + exception handlers
    seed.py      deterministic demo workspace generator
    main.py      app factory
"""

from __future__ import annotations

import tomllib
from importlib.metadata import PackageNotFoundError
from importlib.metadata import version as _distribution_version
from pathlib import Path


def _code_version() -> str:
    """The version in ``pyproject.toml``, the one source of it (NGK-146, 13/12/2026).

    The file is read first (it is in the image, at ``/app``, and in every checkout), so a
    bump shows up without reinstalling; the installed metadata is the fallback.
    """
    pyproject = Path(__file__).resolve().parents[2] / "pyproject.toml"
    try:
        return str(tomllib.loads(pyproject.read_text(encoding="utf-8"))["project"]["version"])
    except (OSError, KeyError, tomllib.TOMLDecodeError):
        pass
    try:
        return _distribution_version("nagare-kanban")
    except PackageNotFoundError:  # pragma: no cover - neither the file nor the package
        return "0+desconhecida"


__version__ = _code_version()
