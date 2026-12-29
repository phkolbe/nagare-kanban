"""Projeto em espera de verdade (NGK-245, OH6, 28/12/2026): desde quando e por que.

- `projects.on_hold_since`: quando o projeto entrou em `on_hold` (vazio fora dele);
- `projects.on_hold_reason`: o motivo, opcional.

Quem ja esta em `on_hold` fica com a data vazia: o Nagare nunca registrou quando a situacao
mudou, e a tela mostra "Em espera" sem data em vez de inventar uma. A trava vale para eles
do mesmo jeito, porque so olha a situacao.

So colunas novas e vazias: a versao anterior do servico segue funcionando com elas.

Revision ID: ng_0027
Revises: ng_0026
Create Date: 2026-12-28
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from backend.app.sqltypes import Instant

revision: str = "ng_0027"
down_revision: str | None = "ng_0026"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column("projects", sa.Column("on_hold_since", Instant, nullable=True))
    op.add_column("projects", sa.Column("on_hold_reason", sa.String(300), nullable=True))


def downgrade() -> None:
    op.drop_column("projects", "on_hold_reason")
    op.drop_column("projects", "on_hold_since")
