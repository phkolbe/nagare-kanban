"""Cancelar com motivo nos produtos e abrir de novo num cartao novo (PPLAT-568, 24/12/2026).

O cartao cancelado nunca volta (decisao do Paulo): "abrir de novo" cria outro, ligado a ele.

- `cards.exited_by`: quem tirou o cartao do quadro (com o `exit_kind` da NGK-150);
- `cards.previous_card_id`: o cartao cancelado que este continua.

So colunas novas e vazias: a versao anterior do servico segue funcionando com elas.

Revision ID: ng_0026
Revises: ng_0025
Create Date: 2026-12-24
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from backend.app.sqltypes import Id

revision: str = "ng_0026"
down_revision: str | None = "ng_0025"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    with op.batch_alter_table("cards") as batch:
        batch.add_column(sa.Column("exited_by", Id, nullable=True))
        batch.add_column(sa.Column("previous_card_id", Id, nullable=True))
        batch.create_index("idx_cards_previous", ["previous_card_id"])


def downgrade() -> None:
    with op.batch_alter_table("cards") as batch:
        batch.drop_index("idx_cards_previous")
        batch.drop_column("previous_card_id")
        batch.drop_column("exited_by")
