"""A suite Nagare no Kanban (NGK-251, 31/12/2026): o que o administrador desligou.

- `product_settings.suite_off`: as ferramentas da suite desligadas em Admin, Integracoes (vazio:
  nenhuma). O CI nao entra aqui: esta ligado enquanto a integracao dele esta ativa.

So acrescenta. A volta apaga a coluna.

Revision ID: ng_0029
Revises: ng_0028
Create Date: 2026-12-31
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from backend.app.sqltypes import Json

revision: str = "ng_0029"
down_revision: str | None = "ng_0028"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    with op.batch_alter_table("product_settings") as batch:
        batch.add_column(sa.Column("suite_off", Json))


def downgrade() -> None:
    with op.batch_alter_table("product_settings") as batch:
        batch.drop_column("suite_off")
