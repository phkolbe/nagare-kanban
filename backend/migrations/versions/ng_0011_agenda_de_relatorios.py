"""Agenda dos relatorios (NGK-121, Reports onda 3, 29/11/2026): `report_schedules`.

- `report_schedules`: o relatorio que sai sozinho, semanal (dia da semana) ou mensal (dia 1 a
  28), numa hora do fuso do produto; emite o periodo fechado anterior e avisa o dono no sino
  (decisoes R25, R32 e R33).
- `report_issues.schedule_id`: a agenda que emitiu (nula quando emitido a mao). Sem chave
  estrangeira: apagar a agenda mantem os emitidos.

Tabela nova e uma coluna anulavel (no SQLite, ADD/DROP COLUMN direto, nada e recriado).

Revision ID: ng_0011
Revises: ng_0010
Create Date: 2026-11-29
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from backend.app.sqltypes import Id, Instant, Json

revision: str = "ng_0011"
down_revision: str | None = "ng_0010"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "report_schedules",
        sa.Column("id", Id, primary_key=True),
        sa.Column("product_id", sa.String(length=40), nullable=False, server_default="nagare"),
        sa.Column("template", sa.String(length=40), nullable=False),
        sa.Column("params", Json, nullable=False),
        sa.Column("cadence", sa.String(length=10), nullable=False),
        sa.Column("weekday", sa.Integer, nullable=True),
        sa.Column("day", sa.Integer, nullable=True),
        sa.Column("hour", sa.Integer, nullable=False, server_default="8"),
        sa.Column("owner_id", Id, sa.ForeignKey("users.id", ondelete="CASCADE"), nullable=False),
        sa.Column("active", sa.Boolean, nullable=False, server_default=sa.true()),
        sa.Column("next_run_at", Instant, nullable=False),
        sa.Column("last_run_at", Instant, nullable=True),
        sa.Column("last_issue_id", Id, nullable=True),
        sa.Column("last_error", sa.String(length=300), nullable=True),
        sa.Column("created_at", Instant, nullable=False),
        sa.CheckConstraint("cadence IN ('weekly','monthly')", name="ck_report_schedules_cadence"),
        sa.CheckConstraint(
            "weekday IS NULL OR (weekday >= 0 AND weekday <= 6)", name="ck_report_schedules_weekday"
        ),
        sa.CheckConstraint(
            "day IS NULL OR (day >= 1 AND day <= 28)", name="ck_report_schedules_day"
        ),
        sa.CheckConstraint("hour >= 0 AND hour <= 23", name="ck_report_schedules_hour"),
    )
    op.create_index("idx_report_schedules_due", "report_schedules", ["active", "next_run_at"])
    op.create_index("idx_report_schedules_owner", "report_schedules", ["product_id", "owner_id"])
    op.add_column("report_issues", sa.Column("schedule_id", Id, nullable=True))


def downgrade() -> None:
    op.drop_column("report_issues", "schedule_id")
    op.drop_index("idx_report_schedules_owner", table_name="report_schedules")
    op.drop_index("idx_report_schedules_due", table_name="report_schedules")
    op.drop_table("report_schedules")
