"""WIP como sinal, trava por produto e volta como retrabalho (NGK-132, F0 DevOps, 06/12/2026).

Decisoes DV4-DV6 do Paulo (plano da integracao DevOps, secao 5):

- `workspace.wip_policy` (`signal` | `block`, padrao `signal`) e `product_settings.wip_policy`
  (vazio = o do workspace, como o fuso e o plano da D46). Os produtos da Pampufa ficam em
  `signal`, como todos (Paulo, 06/12/2026): nenhuma linha recebe valor proprio.
- `boards.allow_rework` (padrao desligado): o quadro libera a volta como devolucao registrada.
- `cards.over_wip`: o cartao entrou na coluna acima de um limite de WIP (a marca da tela).
- `card_movements.wip_breaches` (os limites que o movimento passou), `rework_category` e
  `rework_reason` (a devolucao com motivo).
- `wip_limit_changes.field` aceita `allow_rework` (0/1, e passa a 20 caracteres): ligar e
  desligar a volta vai para o historico de politicas do REP-13, como as mudancas de WIP.

Colunas novas anulaveis ou com padrao (no SQLite, ADD/DROP COLUMN direto: `cards` tem filhas e
a recriacao em lote apagaria em cascata). So `wip_limit_changes`, que nao tem filhas, e recriada
no SQLite para trocar a checagem (pela definicao completa: o SQLite nao devolve o nome da
checagem na reflexao); no PostgreSQL, ALTER direto.

Revision ID: ng_0012
Revises: ng_0011
Create Date: 2026-12-06
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from backend.app.sqltypes import Id, Instant, Json

revision: str = "ng_0012"
down_revision: str | None = "ng_0011"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def _wip_limit_changes(check: str, length: int) -> sa.Table:
    """The whole `wip_limit_changes` table as ng_0008 made it, with this field check."""
    return sa.Table(
        "wip_limit_changes",
        sa.MetaData(),
        sa.Column("id", Id, primary_key=True),
        sa.Column("product_id", sa.String(length=40), nullable=False, server_default="nagare"),
        sa.Column("board_id", Id, sa.ForeignKey("boards.id", ondelete="CASCADE"), nullable=False),
        sa.Column("scope", sa.String(length=10), nullable=False),
        sa.Column("target_id", Id, nullable=False),
        sa.Column("target_name", sa.String(length=200), nullable=False),
        sa.Column("field", sa.String(length=length), nullable=False),
        sa.Column("old_value", sa.Integer(), nullable=True),
        sa.Column("new_value", sa.Integer(), nullable=True),
        sa.Column("changed_by", Id, sa.ForeignKey("users.id", ondelete="SET NULL"), nullable=True),
        sa.Column("changed_at", Instant, nullable=False),
        sa.CheckConstraint(
            "scope IN ('board','group','column')", name="ck_wip_limit_changes_scope"
        ),
        sa.CheckConstraint(check, name="ck_wip_limit_changes_field"),
        sa.Index("idx_wip_changes_board_time", "board_id", "changed_at"),
    )


def _field_check(check: str, length: int) -> None:
    if op.get_bind().dialect.name == "sqlite":
        with op.batch_alter_table(
            "wip_limit_changes",
            recreate="always",
            copy_from=_wip_limit_changes(check, length),
        ) as batch:
            batch.alter_column("field", type_=sa.String(length=length))
        return
    op.drop_constraint("ck_wip_limit_changes_field", "wip_limit_changes", type_="check")
    op.alter_column("wip_limit_changes", "field", type_=sa.String(length=length))
    op.create_check_constraint("ck_wip_limit_changes_field", "wip_limit_changes", check)


def upgrade() -> None:
    op.add_column(
        "workspace",
        sa.Column("wip_policy", sa.String(length=10), nullable=False, server_default="signal"),
    )
    op.add_column("product_settings", sa.Column("wip_policy", sa.String(length=10), nullable=True))
    op.add_column(
        "boards",
        sa.Column("allow_rework", sa.Boolean(), nullable=False, server_default=sa.false()),
    )
    op.add_column(
        "cards",
        sa.Column("over_wip", sa.Boolean(), nullable=False, server_default=sa.false()),
    )
    op.add_column("card_movements", sa.Column("wip_breaches", Json, nullable=True))
    op.add_column(
        "card_movements", sa.Column("rework_category", sa.String(length=30), nullable=True)
    )
    op.add_column("card_movements", sa.Column("rework_reason", sa.Text(), nullable=True))
    _field_check("field IN ('wip_min','wip_max','allow_rework')", 20)


def downgrade() -> None:
    op.execute("DELETE FROM wip_limit_changes WHERE field = 'allow_rework'")
    _field_check("field IN ('wip_min','wip_max')", 10)
    op.drop_column("card_movements", "rework_reason")
    op.drop_column("card_movements", "rework_category")
    op.drop_column("card_movements", "wip_breaches")
    op.drop_column("cards", "over_wip")
    op.drop_column("boards", "allow_rework")
    op.drop_column("product_settings", "wip_policy")
    op.drop_column("workspace", "wip_policy")
