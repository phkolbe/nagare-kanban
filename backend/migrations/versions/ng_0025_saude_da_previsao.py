"""Saude da previsao do projeto (NGK-151, 19/12/2026).

Decisoes SP1-SP5 (decisoes-nagare §28) e as quatro da construcao (SP6-SP9):

- `project_forecast_health`: uma linha por projeto com a ultima rodada do Monte Carlo do
  projeto (a chance de todos os cartoes abertos ficarem prontos ate a data-alvo, a faixa
  verde/amarela/vermelha, a data de 85%) e as entradas da rodada (vazao semanal das 12
  semanas, cartoes abertos, dia de inicio), para a tela redesenhar a mesma rodada.
- `enabled`: a chave do projeto, que nasce ligada (sem linha = ligada); o dono do projeto
  ou o administrador desliga.
- `red_notified_at`: quando o sino avisou a entrada no vermelho (uma vez por entrada).

Nada a migrar: a primeira rodada da noite (ou a mudanca da data-alvo) cria as linhas. A
volta apaga a tabela.

Revision ID: ng_0025
Revises: ng_0024
Create Date: 2026-12-19
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from backend.app.sqltypes import Day, Id, Instant, Json

revision: str = "ng_0025"
down_revision: str | None = "ng_0024"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "project_forecast_health",
        sa.Column(
            "project_id",
            Id,
            sa.ForeignKey(
                "projects.id",
                ondelete="CASCADE",
                name="fk_project_forecast_health_project_id_projects",
            ),
            primary_key=True,
        ),
        sa.Column("product_id", sa.String(length=40), nullable=False, server_default="nagare"),
        sa.Column("enabled", sa.Boolean(), nullable=False, server_default=sa.true()),
        sa.Column("band", sa.String(length=10), nullable=True),
        sa.Column("chance", sa.Float(), nullable=True),
        sa.Column("p85_date", Day, nullable=True),
        sa.Column("target_date", Day, nullable=True),
        sa.Column("open_count", sa.Integer(), nullable=True),
        sa.Column("samples", Json, nullable=True),
        sa.Column("start_date", Day, nullable=True),
        sa.Column("computed_at", Instant, nullable=True),
        sa.Column("red_notified_at", Instant, nullable=True),
        sa.Column(
            "updated_by",
            Id,
            sa.ForeignKey(
                "users.id",
                ondelete="SET NULL",
                name="fk_project_forecast_health_updated_by_users",
            ),
            nullable=True,
        ),
        sa.Column("updated_at", Instant, nullable=False),
        sa.CheckConstraint(
            "band IS NULL OR band IN ('green','yellow','red','no_data')",
            name="ck_project_forecast_health_band",
        ),
    )
    op.create_index("idx_forecast_health_product", "project_forecast_health", ["product_id"])


def downgrade() -> None:
    op.drop_index("idx_forecast_health_product", table_name="project_forecast_health")
    op.drop_table("project_forecast_health")
