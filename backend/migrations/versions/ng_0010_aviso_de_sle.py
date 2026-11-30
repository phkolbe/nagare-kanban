"""Aviso de SLE no sino (NGK-126, 29/11/2026): `card_sle_notices`.

Uma linha por cartao que ja recebeu o aviso "passou do SLE do quadro", para o sino avisar uma
vez so (decisao R26). Na subida, os cartoes que ja estao acima do SLE ganham a linha sem aviso:
o aviso vale so daqui em diante (R30). Conta como "acima do SLE" o cartao comprometido, nao
entregue e nao arquivado cuja idade desde a criacao passou do SLE do quadro (R31).

Tabela nova, sem mexer em `cards` (no SQLite nada e recriado).

Revision ID: ng_0010
Revises: ng_0009
Create Date: 2026-11-29
"""

from __future__ import annotations

from collections.abc import Sequence
from datetime import UTC, datetime, timedelta

import sqlalchemy as sa
from alembic import op
from backend.app.sqltypes import Id, Instant, from_iso

revision: str = "ng_0010"
down_revision: str | None = "ng_0009"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    avisos = op.create_table(
        "card_sle_notices",
        sa.Column(
            "card_id",
            Id,
            sa.ForeignKey("cards.id", ondelete="CASCADE"),
            primary_key=True,
        ),
        sa.Column("notified_at", Instant, nullable=False),
    )

    cards = sa.table(
        "cards",
        sa.column("id", Id),
        sa.column("board_id", Id),
        sa.column("created_at", Instant),
        sa.column("committed_at", Instant),
        sa.column("delivered_at", Instant),
        sa.column("archived", sa.Boolean),
    )
    boards = sa.table("boards", sa.column("id", Id), sa.column("sle_days", sa.Integer))
    agora = datetime.now(UTC).replace(microsecond=0)
    linhas = op.get_bind().execute(
        sa.select(cards.c.id, cards.c.created_at, boards.c.sle_days)
        .select_from(cards.join(boards, boards.c.id == cards.c.board_id))
        .where(
            cards.c.committed_at.is_not(None),
            cards.c.delivered_at.is_(None),
            cards.c.archived.is_(False),
            boards.c.sle_days.is_not(None),
        )
    )
    ja_passaram = []
    for card_id, criado, sle_dias in linhas:
        momento = from_iso(criado)
        if momento is not None and sle_dias and agora - momento > timedelta(days=sle_dias):
            ja_passaram.append({"card_id": card_id, "notified_at": agora})
    if ja_passaram:
        op.bulk_insert(avisos, ja_passaram)


def downgrade() -> None:
    op.drop_table("card_sle_notices")
