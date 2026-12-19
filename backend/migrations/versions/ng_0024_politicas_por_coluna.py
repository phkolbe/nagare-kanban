"""Politicas explicitas por coluna (NGK-159, 18/12/2026).

Decisoes PE1-PE5 (decisoes-nagare §27):

- `columns.exit_criteria`: a lista curta (ate 5 frases) do que precisa estar feito para o
  cartao sair da coluna. Vazio: a coluna nao tem politica e mover para fora dela nao pede
  nada a mais.
- `boards.explicit_policies`: o quadro mostra e confere os criterios. Nasce desligado; o
  administrador liga por quadro (a flag `explicit_policies`, plano Team, diz se o plano
  oferece).
- `card_movements.policy_unmet`: os criterios que nao foram marcados ao sair da coluna (a
  excecao de politica, lida pelo REP-13). Nulo quando nao houve excecao.

A volta apaga as tres colunas.

Revision ID: ng_0024
Revises: ng_0023
Create Date: 2026-12-18
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from backend.app.sqltypes import Json

revision: str = "ng_0024"
down_revision: str | None = "ng_0023"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    with op.batch_alter_table("columns") as batch:
        batch.add_column(sa.Column("exit_criteria", Json, nullable=True))
    with op.batch_alter_table("boards") as batch:
        batch.add_column(
            sa.Column("explicit_policies", sa.Boolean(), nullable=False, server_default=sa.false())
        )
    with op.batch_alter_table("card_movements") as batch:
        batch.add_column(sa.Column("policy_unmet", Json, nullable=True))


def downgrade() -> None:
    with op.batch_alter_table("card_movements") as batch:
        batch.drop_column("policy_unmet")
    with op.batch_alter_table("boards") as batch:
        batch.drop_column("explicit_policies")
    with op.batch_alter_table("columns") as batch:
        batch.drop_column("exit_criteria")
