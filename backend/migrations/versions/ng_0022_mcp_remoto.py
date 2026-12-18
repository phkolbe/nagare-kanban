"""MCP remoto com login OAuth (NGK-188, 18/12/2026; decisoes-nagare §25, IA12 e IA16).

O Nagare sozinho vira o proprio servidor de autorizacao do seu MCP remoto (`/nagare/mcp`):
registro dinamico do cliente, codigo com PKCE, login e consentimento na tela do Nagare.

- `oauth_clients`: os aplicativos que se registraram (Claude, Claude Code, outro cliente
  MCP), cada um com o nome e os enderecos de volta que declarou. Cliente publico: sem
  segredo, o PKCE protege a troca do codigo.
- `oauth_grants`: cada autorizacao dada por uma pessoa a um aplicativo. Guarda so o hash do
  codigo (dez minutos, uso unico) e o hash do token de renovacao (trocado a cada uso);
  revogar apaga o acesso daquela autorizacao.
- `product_settings.mcp_remote`: a chave "MCP remoto" do Admin, nascida desligada.

A volta apaga as duas tabelas e a coluna.

Revision ID: ng_0022
Revises: ng_0021
Create Date: 2026-12-18
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from backend.app.sqltypes import Id, Instant, Json

revision: str = "ng_0022"
down_revision: str | None = "ng_0021"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "oauth_clients",
        sa.Column("id", sa.String(64), primary_key=True),
        sa.Column("product_id", sa.String(40), nullable=False, server_default="nagare"),
        sa.Column("name", sa.String(200), nullable=False),
        sa.Column("redirect_uris", Json, nullable=False),
        sa.Column("created_at", Instant, nullable=False),
        sa.Column("last_used_at", Instant),
    )
    op.create_table(
        "oauth_grants",
        sa.Column("id", Id, primary_key=True),
        sa.Column("product_id", sa.String(40), nullable=False, server_default="nagare"),
        sa.Column(
            "client_id",
            sa.String(64),
            sa.ForeignKey("oauth_clients.id", ondelete="CASCADE", name="fk_oauth_grants_client_id"),
            nullable=False,
        ),
        sa.Column(
            "user_id",
            Id,
            sa.ForeignKey("users.id", ondelete="CASCADE", name="fk_oauth_grants_user_id_users"),
            nullable=False,
        ),
        sa.Column("redirect_uri", sa.String(500), nullable=False),
        sa.Column("scope", sa.String(200), nullable=False, server_default="mcp"),
        sa.Column("code_hash", sa.String(64)),
        sa.Column("code_challenge", sa.String(128)),
        sa.Column("code_expires_at", Instant),
        sa.Column("refresh_hash", sa.String(64)),
        sa.Column("refresh_expires_at", Instant),
        sa.Column("created_at", Instant, nullable=False),
        sa.Column("last_used_at", Instant),
    )
    op.create_index("idx_oauth_grants_code", "oauth_grants", ["code_hash"])
    op.create_index("idx_oauth_grants_refresh", "oauth_grants", ["refresh_hash"])
    op.create_index("idx_oauth_grants_user", "oauth_grants", ["user_id"])
    with op.batch_alter_table("product_settings") as batch:
        batch.add_column(
            sa.Column("mcp_remote", sa.Boolean(), nullable=False, server_default=sa.false())
        )


def downgrade() -> None:
    with op.batch_alter_table("product_settings") as batch:
        batch.drop_column("mcp_remote")
    op.drop_index("idx_oauth_grants_user", table_name="oauth_grants")
    op.drop_index("idx_oauth_grants_refresh", table_name="oauth_grants")
    op.drop_index("idx_oauth_grants_code", table_name="oauth_grants")
    op.drop_table("oauth_grants")
    op.drop_table("oauth_clients")
