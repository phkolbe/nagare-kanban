"""Status page: incidentes e manutencoes (NGK-146, 13/12/2026).

- `status_incidents`: o incidente ou a janela de manutencao da status page do Nagare
  sozinho, cadastrados na tela pelo master ou por um administrador (escolha do Paulo em
  13/12/2026). E da instancia inteira, nao de um produto.
- `status_incident_updates`: as atualizacoes de cada um (o estado e o texto).

A volta apaga as duas tabelas.

Revision ID: ng_0019
Revises: ng_0018
Create Date: 2026-12-13
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from backend.app.sqltypes import Id, Instant, Json

revision: str = "ng_0019"
down_revision: str | None = "ng_0018"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_STATES = (
    "'investigating','identified','monitoring','resolved','scheduled','in_progress','completed'"
)


def upgrade() -> None:
    op.create_table(
        "status_incidents",
        sa.Column("id", Id, primary_key=True),
        sa.Column("kind", sa.String(20), nullable=False),
        sa.Column("title", sa.String(200), nullable=False),
        sa.Column("impact", sa.String(10), nullable=False),
        sa.Column("state", sa.String(20), nullable=False),
        sa.Column("components", Json, nullable=False),
        sa.Column("starts_at", Instant, nullable=False),
        sa.Column("ends_at", Instant),
        sa.Column("created_at", Instant, nullable=False),
        sa.Column(
            "created_by",
            Id,
            sa.ForeignKey(
                "users.id", ondelete="SET NULL", name="fk_status_incidents_created_by_users"
            ),
        ),
        sa.Column("updated_at", Instant, nullable=False),
        sa.CheckConstraint("kind IN ('incident','maintenance')", name="ck_status_incidents_kind"),
        sa.CheckConstraint(
            "impact IN ('none','minor','major','critical')", name="ck_status_incidents_impact"
        ),
        sa.CheckConstraint(f"state IN ({_STATES})", name="ck_status_incidents_state"),
    )
    op.create_index("idx_status_incidents_open", "status_incidents", ["kind", "state", "starts_at"])
    op.create_table(
        "status_incident_updates",
        sa.Column("id", Id, primary_key=True),
        sa.Column(
            "incident_id",
            Id,
            sa.ForeignKey(
                "status_incidents.id",
                ondelete="CASCADE",
                name="fk_status_incident_updates_incident_id_status_incidents",
            ),
            nullable=False,
        ),
        sa.Column("state", sa.String(20), nullable=False),
        sa.Column("body", sa.Text(), nullable=False),
        sa.Column("created_at", Instant, nullable=False),
        sa.Column(
            "created_by",
            Id,
            sa.ForeignKey(
                "users.id",
                ondelete="SET NULL",
                name="fk_status_incident_updates_created_by_users",
            ),
        ),
        sa.CheckConstraint(f"state IN ({_STATES})", name="ck_status_incident_updates_state"),
    )
    op.create_index(
        "idx_status_updates_incident", "status_incident_updates", ["incident_id", "created_at"]
    )


def downgrade() -> None:
    op.drop_index("idx_status_updates_incident", table_name="status_incident_updates")
    op.drop_table("status_incident_updates")
    op.drop_index("idx_status_incidents_open", table_name="status_incidents")
    op.drop_table("status_incidents")
