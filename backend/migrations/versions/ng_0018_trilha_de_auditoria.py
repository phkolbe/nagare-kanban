"""Trilha de auditoria (NGK-137, F5 do plano DevOps, DVO-16, 11/12/2026).

- `audit_entries`: o livro so de acrescimo. Cada fato da trilha de mudanca (evento DevOps
  recebido, movimento do cartao e o aceite, deploy, incidente e cada decisao sobre as
  mudancas recentes dele) e gravado na hora, na mesma transacao do fato, e selado segundos
  depois numa cadeia de hash por produto (`seq`, `prev_hash`, `hash` = SHA-256 do hash
  anterior e do conteudo). Escolha do Paulo em 11/12/2026.
- `audit_heads`: o fim da cadeia de cada produto e a ultima conferencia.
- `users.is_auditor`: a marca de quem le a trilha, por cima do papel (master e
  administradores leem sempre e sao quem marca).
- O ponto de partida: o historico que ja existe (eventos, deploys, movimentos, incidentes e
  decisoes) entra uma vez, aqui, depois de uma entrada `start` por produto que diz quantos
  fatos vieram de antes do livro, e e selado. Prova que nada mudou depois desta migracao,
  nao antes dela.

A volta apaga o livro e a marca.

Revision ID: ng_0018
Revises: ng_0017
Create Date: 2026-12-11
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from backend.app.sqltypes import Id, Instant, Json

revision: str = "ng_0018"
down_revision: str | None = "ng_0017"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    with op.batch_alter_table("users") as batch:
        batch.add_column(
            sa.Column("is_auditor", sa.Boolean(), nullable=False, server_default=sa.false())
        )
    op.create_table(
        "audit_entries",
        sa.Column("id", Id, primary_key=True),
        sa.Column("product_id", sa.String(40), nullable=False),
        sa.Column("seq", sa.Integer()),
        sa.Column("kind", sa.String(20), nullable=False),
        sa.Column("ref_id", sa.String(80)),
        sa.Column("occurred_at", Instant, nullable=False),
        sa.Column("recorded_at", Instant, nullable=False),
        sa.Column("card_ids", Json, nullable=False),
        sa.Column("actor", sa.String(320)),
        sa.Column("content", Json, nullable=False),
        sa.Column("prev_hash", sa.String(64)),
        sa.Column("hash", sa.String(64)),
        sa.UniqueConstraint("product_id", "seq", name="uq_audit_entries_product_id_seq"),
    )
    op.create_index("idx_audit_entries_time", "audit_entries", ["product_id", "occurred_at"])
    op.create_index(
        "idx_audit_entries_pending", "audit_entries", ["product_id", "seq", "recorded_at"]
    )
    op.create_index("idx_audit_entries_ref", "audit_entries", ["ref_id"])
    op.create_table(
        "audit_heads",
        sa.Column("product_id", sa.String(40), primary_key=True),
        sa.Column("seq", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("hash", sa.String(64), nullable=False),
        sa.Column("checked_at", Instant),
        sa.Column("check_ok", sa.Boolean()),
        sa.Column("broken_seq", sa.Integer()),
    )
    # the history that already exists, once, as the chain's starting point
    from backend.app.devops import audit

    audit.backfill(op.get_bind())


def downgrade() -> None:
    op.drop_table("audit_heads")
    op.drop_index("idx_audit_entries_ref", table_name="audit_entries")
    op.drop_index("idx_audit_entries_pending", table_name="audit_entries")
    op.drop_index("idx_audit_entries_time", table_name="audit_entries")
    op.drop_table("audit_entries")
    with op.batch_alter_table("users") as batch:
        batch.drop_column("is_auditor")
