"""IA com a chave do cliente (NGK-189 e a onda de IA, 18/12/2026).

- `ai_settings`: o que cada produto configura para a IA (decisoes-nagare §25, IA1 a IA8 e
  IA13 a IA19): provedor (Anthropic, compativel com OpenAI ou o falso do dev), endereco, a
  chave cifrada (nunca volta para a tela nem vai para log), o modelo de cada funcao, as
  funcoes ligadas, o envio dos comentarios, o limite por pessoa por dia (50), os tetos do
  mes em dolar e em tokens, os precos dos modelos fora da tabela do Claude, o dia e a hora
  do resumo da semana e o que ja foi avisado no mes.
- `ai_usage`: cada chamada ao provedor (pessoa, funcao, modelo, tokens, custo estimado),
  base do limite diario, do teto do mes e do painel de uso.
- `ai_notes`: o que a IA escreveu e fica (resumo do cartao, preparo do refinamento, resumo
  da semana, causas dos bloqueios, anomalia explicada), sempre marcado como feito pela IA.

A flag `ai` (Enterprise; add-on IA no Team e no Business) entra pelo `nagare migrar`. A volta
apaga as tres tabelas.

Revision ID: ng_0021
Revises: ng_0020
Create Date: 2026-12-18
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from backend.app.sqltypes import Id, Instant, Json

revision: str = "ng_0021"
down_revision: str | None = "ng_0020"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def _fk(table: str, column: str, target: str, ondelete: str, nullable: bool = True) -> sa.Column:
    return sa.Column(
        column,
        Id,
        sa.ForeignKey(f"{target}.id", ondelete=ondelete, name=f"fk_{table}_{column}_{target}"),
        nullable=nullable,
    )


def _product() -> sa.Column:
    return sa.Column("product_id", sa.String(length=40), nullable=False, server_default="nagare")


def upgrade() -> None:
    op.create_table(
        "ai_settings",
        sa.Column("product_id", sa.String(40), primary_key=True),
        sa.Column("provider", sa.String(30), nullable=False),
        sa.Column("base_url", sa.String(300)),
        sa.Column("api_key_cipher", sa.Text()),
        sa.Column("api_key_set_at", Instant),
        sa.Column("default_model", sa.String(120)),
        sa.Column("models", Json, nullable=False),
        sa.Column("functions", Json, nullable=False),
        sa.Column("include_comments", sa.Boolean(), nullable=False, server_default=sa.true()),
        sa.Column("daily_limit", sa.Integer(), nullable=False, server_default="50"),
        sa.Column("monthly_cap_usd", sa.Float()),
        sa.Column("monthly_cap_tokens", sa.Integer()),
        sa.Column("prices", Json, nullable=False),
        sa.Column("weekly", Json, nullable=False),
        sa.Column("notices", Json, nullable=False),
        sa.Column("updated_at", Instant, nullable=False),
        _fk("ai_settings", "updated_by", "users", "SET NULL"),
    )
    op.create_table(
        "ai_usage",
        sa.Column("id", Id, primary_key=True),
        _product(),
        _fk("ai_usage", "user_id", "users", "SET NULL"),
        sa.Column("function", sa.String(30), nullable=False),
        sa.Column("provider", sa.String(30), nullable=False),
        sa.Column("model", sa.String(120), nullable=False),
        sa.Column("input_tokens", sa.Integer(), nullable=False),
        sa.Column("output_tokens", sa.Integer(), nullable=False),
        sa.Column("cost_usd", sa.Float()),
        sa.Column("ok", sa.Boolean(), nullable=False),
        sa.Column("error", sa.String(40)),
        sa.Column("created_at", Instant, nullable=False),
    )
    op.create_index("idx_ai_usage_product_time", "ai_usage", ["product_id", "created_at"])
    op.create_index("idx_ai_usage_user_time", "ai_usage", ["product_id", "user_id", "created_at"])
    op.create_table(
        "ai_notes",
        sa.Column("id", Id, primary_key=True),
        _product(),
        _fk("ai_notes", "board_id", "boards", "CASCADE"),
        _fk("ai_notes", "card_id", "cards", "CASCADE"),
        sa.Column("function", sa.String(30), nullable=False),
        sa.Column("title", sa.String(300), nullable=False),
        sa.Column("body", sa.Text(), nullable=False),
        sa.Column("data", Json, nullable=False),
        sa.Column("model", sa.String(120)),
        _fk("ai_notes", "created_by", "users", "SET NULL"),
        sa.Column("created_at", Instant, nullable=False),
    )
    op.create_index("idx_ai_notes_board", "ai_notes", ["board_id", "function", "created_at"])
    op.create_index("idx_ai_notes_card", "ai_notes", ["card_id", "function", "created_at"])


def downgrade() -> None:
    op.drop_index("idx_ai_notes_card", table_name="ai_notes")
    op.drop_index("idx_ai_notes_board", table_name="ai_notes")
    op.drop_table("ai_notes")
    op.drop_index("idx_ai_usage_user_time", table_name="ai_usage")
    op.drop_index("idx_ai_usage_product_time", table_name="ai_usage")
    op.drop_table("ai_usage")
    op.drop_table("ai_settings")
