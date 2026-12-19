"""Custo do atraso (CD3) e descarte com motivo no upstream (NGK-150, 18/12/2026).

Decisoes UP1-UP9 (decisoes-nagare §26):

- `cards`: o custo do atraso do cartao, pela escala (`cod_value`, `cod_urgency`) ou em
  dinheiro por semana (`cod_weekly`), e a saida dele com motivo: `exit_kind` (`discarded`
  antes do compromisso, `aborted` depois), `exit_reason` (chave da lista do produto),
  `exit_note` (o texto do "outro") e `exited_at`. Desarquivar o cartao limpa a saida.
- `discard_reasons`: a lista de motivos de cada produto, como os tipos de cartao. Sem
  linhas, vale a lista padrao; a primeira edicao copia a padrao para o produto.
- `product_settings.cod_mode` (`scale` ou `money`; vazio = escala) e
  `product_settings.size_days` (dias por tamanho quando o quadro nao tem historico).

A volta apaga a tabela e as colunas.

Revision ID: ng_0023
Revises: ng_0022
Create Date: 2026-12-18
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from backend.app.sqltypes import Id, Instant, Json

revision: str = "ng_0023"
down_revision: str | None = "ng_0022"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    with op.batch_alter_table("cards") as batch:
        batch.add_column(sa.Column("cod_value", sa.String(length=12), nullable=True))
        batch.add_column(sa.Column("cod_urgency", sa.String(length=12), nullable=True))
        batch.add_column(sa.Column("cod_weekly", sa.Float(), nullable=True))
        batch.add_column(sa.Column("exit_kind", sa.String(length=10), nullable=True))
        batch.add_column(sa.Column("exit_reason", sa.String(length=20), nullable=True))
        batch.add_column(sa.Column("exit_note", sa.String(length=500), nullable=True))
        batch.add_column(sa.Column("exited_at", Instant, nullable=True))
        batch.create_index("idx_cards_exit", ["board_id", "exit_kind", "exited_at"])
    op.create_table(
        "discard_reasons",
        sa.Column("id", Id, primary_key=True),
        sa.Column("product_id", sa.String(length=40), nullable=False),
        sa.Column("key", sa.String(length=20), nullable=False),
        sa.Column("name", sa.String(length=80), nullable=True),
        sa.Column("position", sa.Integer(), nullable=False),
        sa.Column("archived", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("created_at", Instant, nullable=False),
        sa.UniqueConstraint("product_id", "key", name="uq_discard_reasons_product_id_key"),
    )
    op.create_index("idx_discard_reasons_product", "discard_reasons", ["product_id", "position"])
    with op.batch_alter_table("product_settings") as batch:
        batch.add_column(sa.Column("cod_mode", sa.String(length=10), nullable=True))
        batch.add_column(sa.Column("size_days", Json, nullable=True))


def downgrade() -> None:
    with op.batch_alter_table("product_settings") as batch:
        batch.drop_column("size_days")
        batch.drop_column("cod_mode")
    op.drop_index("idx_discard_reasons_product", table_name="discard_reasons")
    op.drop_table("discard_reasons")
    with op.batch_alter_table("cards") as batch:
        batch.drop_index("idx_cards_exit")
        batch.drop_column("exited_at")
        batch.drop_column("exit_note")
        batch.drop_column("exit_reason")
        batch.drop_column("exit_kind")
        batch.drop_column("cod_weekly")
        batch.drop_column("cod_urgency")
        batch.drop_column("cod_value")
