"""Inteligencia do fluxo (NGK-137, F5 do plano DevOps, DVO-17 a DVO-19, 10/12/2026).

- `product_settings.devops_settings` (JSON): o que a F5 configura por produto. Por enquanto
  os padroes que marcam um autor como agente de IA ou bot (DVO-17): os co-autores dos
  commits (`Co-Authored-By: Claude`...), os logins de agente e os de bot. Vazio = os padroes
  do Nagare (Paulo, 10/12/2026). O Nagare sozinho guarda os dele na linha `nagare`.
- Os co-autores dos commits que ja chegaram: o resumo guarda a mensagem cortada em 300
  caracteres, e o `Co-Authored-By` fica no fim dela. A migracao le o bruto (90 dias, DV17) e
  grava os co-autores de cada commit no resumo, como a ingestao passa a fazer.

O fluxo real (DVO-18) e o alerta de piora (DVO-19) saem dos movimentos, dos eventos e dos
avisos que ja existem: nada mais e guardado.

Revision ID: ng_0017
Revises: ng_0016
Create Date: 2026-12-10
"""

from __future__ import annotations

import json
import re
from collections.abc import Sequence
from typing import Any

import sqlalchemy as sa
from alembic import op
from backend.app.sqltypes import Id, Json

revision: str = "ng_0017"
down_revision: str | None = "ng_0016"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

#: ``Co-Authored-By: Nome <email>`` numa linha da mensagem (como o git escreve o trailer).
_TRAILER = re.compile(r"^\s*co-authored-by:\s*(.+?)\s*$", re.IGNORECASE | re.MULTILINE)


def _coauthors(text: str) -> list[str]:
    seen: list[str] = []
    for match in _TRAILER.finditer(text):
        value = match.group(1)[:200]
        if value not in seen:
            seen.append(value)
    return seen[:10]


def _messages(raw: Any) -> list[str]:
    """Every ``message`` string anywhere in the raw payload (any tool's shape)."""
    out: list[str] = []
    stack = [raw]
    while stack:
        item = stack.pop()
        if isinstance(item, dict):
            for key, value in item.items():
                if key == "message" and isinstance(value, str):
                    out.append(value)
                elif isinstance(value, (dict, list)):
                    stack.append(value)
        elif isinstance(item, list):
            stack.extend(item)
    return out


def _backfill() -> None:
    events = sa.table(
        "devops_events",
        sa.column("id", Id),
        sa.column("kind", sa.String),
        sa.column("summary", Json),
        sa.column("raw", Json),
    )
    bind = op.get_bind()
    rows = bind.execute(
        sa.select(events.c.id, events.c.summary, events.c.raw).where(
            events.c.kind.in_(("change", "branch")), events.c.raw.is_not(None)
        )
    ).all()
    for row in rows:
        summary = row.summary if isinstance(row.summary, dict) else json.loads(row.summary or "{}")
        raw = row.raw if not isinstance(row.raw, str) else json.loads(row.raw)
        commits = summary.get("commits") or []
        if not commits:
            continue
        found = [c for text in _messages(raw) for c in _coauthors(text)]
        if not found:
            continue
        changed = False
        for commit in commits:
            if not isinstance(commit, dict) or commit.get("coauthors"):
                continue
            # The message kept is the start of the full one: find the full one it begins.
            start = str(commit.get("message") or "")[:120]
            full = next((t for t in _messages(raw) if start and t.startswith(start)), None)
            names = _coauthors(full) if full else []
            if names:
                commit["coauthors"] = names
                changed = True
        if changed:
            bind.execute(events.update().where(events.c.id == row.id).values(summary={**summary}))


def upgrade() -> None:
    op.add_column("product_settings", sa.Column("devops_settings", Json, nullable=True))
    _backfill()


def downgrade() -> None:
    # The co-authors stay in the summaries: the code before this reads only what it knows.
    with op.batch_alter_table("product_settings") as batch:
        batch.drop_column("devops_settings")
