"""Pagina publica de casos (NGK-202, 18/12/2026).

- `impact_cases`: o estudo de caso que o administrador publica a partir de um relatorio
  de impacto (NGK-201). O rascunho guarda os quadros (com o rotulo que aparece em
  publico), o periodo, o texto e a citacao; a publicacao congela os numeros em `report`,
  sem nome de quadro, de cartao ou de pessoa (decisoes EC7, EC13 a EC15). O `slug` e o
  endereco publico, unico entre os produtos.

A flag `impact_cases` nasce desligada pelo `nagare migrar` (PS1); a `impact_report` nasce
ligada, no Business. A volta apaga a tabela.

Revision ID: ng_0020
Revises: ng_0019
Create Date: 2026-12-18
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from backend.app.sqltypes import Id, Instant, Json

revision: str = "ng_0020"
down_revision: str | None = "ng_0019"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def _user(column: str) -> sa.Column:
    return sa.Column(
        column,
        Id,
        sa.ForeignKey("users.id", ondelete="SET NULL", name=f"fk_impact_cases_{column}_users"),
    )


def upgrade() -> None:
    op.create_table(
        "impact_cases",
        sa.Column("id", Id, primary_key=True),
        sa.Column("product_id", sa.String(length=40), nullable=False, server_default="nagare"),
        sa.Column("slug", sa.String(80), nullable=False),
        sa.Column("status", sa.String(10), nullable=False),
        sa.Column("title", sa.String(200), nullable=False),
        sa.Column("customer_name", sa.String(120)),
        sa.Column("summary", sa.String(500)),
        sa.Column("body", sa.Text()),
        sa.Column("quote", sa.Text()),
        sa.Column("quote_author", sa.String(200)),
        sa.Column("boards", Json, nullable=False),
        sa.Column("params", Json, nullable=False),
        sa.Column("report", Json),
        sa.Column("format_version", sa.Integer()),
        sa.Column("locale", sa.String(10), nullable=False),
        _user("created_by"),
        sa.Column("created_at", Instant, nullable=False),
        sa.Column("updated_at", Instant, nullable=False),
        _user("published_by"),
        sa.Column("published_at", Instant),
        sa.Column("withdrawn_at", Instant),
        sa.CheckConstraint(
            "status IN ('draft','published','withdrawn')", name="ck_impact_cases_status"
        ),
    )
    op.create_index("idx_impact_cases_product", "impact_cases", ["product_id", "status"])
    op.create_index("idx_impact_cases_slug", "impact_cases", ["slug"], unique=True)


def downgrade() -> None:
    op.drop_index("idx_impact_cases_slug", table_name="impact_cases")
    op.drop_index("idx_impact_cases_product", table_name="impact_cases")
    op.drop_table("impact_cases")
