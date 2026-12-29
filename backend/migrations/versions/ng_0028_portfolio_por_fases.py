"""Portfolio, fatia 1: o projeto anda por fases e a fila de espera (NGK-149, 28/12/2026).

Decisoes PF1-PF15 (decisoes-nagare §38, especificacao em portfolio-nagare):

- `project_phases`: as fases do portfolio, editaveis. As seis de partida (Ideia, Validacao,
  Construcao, No ar, Evolucao, Encerrado) nascem aqui para o Nagare sozinho, com limite 3 em
  Validacao e 5 em Construcao; o nome vazio e o nome padrao, traduzido na leitura;
- `project_phase_changes`: a historia de cada projeto no portfolio (quando, quem, por que), com
  as datas informadas por uma pessoa marcadas em `informed`;
- `projects.phase_id`, `phase_since`, `phase_committed_at` e `phase_delivered_at`: onde o
  projeto esta, desde quando, o primeiro compromisso e a primeira entrega. Vazios em todos os
  projetos ate alguem ligar o portfolio e posicionar cada um;
- `columns.waits_for_person`: "aqui o cartao espera uma pessoa" (PF13), desligado;
- `product_settings.portfolio_limit_policy`: `signal` (vazio) ou `block` (PF6).

So tabelas e colunas novas: a versao anterior do servico segue funcionando com elas. Nada muda
enquanto a flag `project_portfolio`, que nasce desligada, nao for ligada.

Revision ID: ng_0028
Revises: ng_0027
Create Date: 2026-12-28
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from backend.app.db import new_id, utcnow
from backend.app.sqltypes import Id, Instant

revision: str = "ng_0028"
down_revision: str | None = "ng_0027"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

#: key, situacao que a fase da ao projeto, limite, compromisso, entrega
FASES = (
    ("idea", "discovery", None, False, False),
    ("validation", "discovery", 3, False, False),
    ("building", "active", 5, True, False),
    ("live", "active", None, False, True),
    ("evolution", "active", None, False, False),
    ("closed", "closed", None, False, False),
)


def upgrade() -> None:
    fases = op.create_table(
        "project_phases",
        sa.Column("id", Id, primary_key=True),
        sa.Column("product_id", sa.String(40), nullable=False),
        sa.Column("key", sa.String(40), nullable=False),
        sa.Column("name", sa.String(80), nullable=True),
        sa.Column("status", sa.String(20), nullable=False),
        sa.Column("position", sa.Integer(), nullable=False),
        sa.Column("limit_max", sa.Integer(), nullable=True),
        sa.Column("is_commitment", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("is_delivery", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("archived", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("created_at", Instant, nullable=False),
        sa.UniqueConstraint("product_id", "key", name=op.f("uq_project_phases_product_id")),
        sa.CheckConstraint(
            "status IN ('discovery','active','closed')", name=op.f("ck_project_phases_status")
        ),
        sa.CheckConstraint(
            "limit_max IS NULL OR limit_max > 0", name=op.f("ck_project_phases_limit_max")
        ),
    )
    op.create_index("idx_project_phases_product", "project_phases", ["product_id", "position"])

    op.create_table(
        "project_phase_changes",
        sa.Column("id", Id, primary_key=True),
        sa.Column("product_id", sa.String(40), nullable=False),
        sa.Column(
            "project_id",
            Id,
            sa.ForeignKey(
                "projects.id",
                ondelete="CASCADE",
                name=op.f("fk_project_phase_changes_project_id_projects"),
            ),
            nullable=False,
        ),
        sa.Column("kind", sa.String(12), nullable=False),
        sa.Column("from_phase_id", Id, nullable=True),
        sa.Column("to_phase_id", Id, nullable=True),
        sa.Column("status", sa.String(20), nullable=True),
        sa.Column("at", Instant, nullable=False),
        sa.Column("recorded_at", Instant, nullable=False),
        sa.Column(
            "actor_id",
            Id,
            sa.ForeignKey(
                "users.id",
                ondelete="SET NULL",
                name=op.f("fk_project_phase_changes_actor_id_users"),
            ),
            nullable=True,
        ),
        sa.Column("reason", sa.String(500), nullable=True),
        sa.Column("informed", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("is_backward", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("over_limit", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.CheckConstraint(
            "kind IN ('created','positioned','moved','outcome','hold','resumed')",
            name=op.f("ck_project_phase_changes_kind"),
        ),
    )
    op.create_index("idx_phase_changes_project", "project_phase_changes", ["project_id", "at"])

    op.add_column("projects", sa.Column("phase_id", Id, nullable=True))
    op.add_column("projects", sa.Column("phase_since", Instant, nullable=True))
    op.add_column("projects", sa.Column("phase_committed_at", Instant, nullable=True))
    op.add_column("projects", sa.Column("phase_delivered_at", Instant, nullable=True))
    op.add_column(
        "columns",
        sa.Column("waits_for_person", sa.Boolean(), nullable=False, server_default=sa.false()),
    )
    op.add_column(
        "product_settings", sa.Column("portfolio_limit_policy", sa.String(10), nullable=True)
    )

    agora = utcnow()
    op.bulk_insert(
        fases,
        [
            {
                "id": new_id(),
                "product_id": "nagare",
                "key": key,
                "name": None,
                "status": status,
                "position": position,
                "limit_max": limite,
                "is_commitment": compromisso,
                "is_delivery": entrega,
                "archived": False,
                "created_at": agora,
            }
            for position, (key, status, limite, compromisso, entrega) in enumerate(FASES)
        ],
    )


def downgrade() -> None:
    op.drop_column("product_settings", "portfolio_limit_policy")
    op.drop_column("columns", "waits_for_person")
    op.drop_column("projects", "phase_delivered_at")
    op.drop_column("projects", "phase_committed_at")
    op.drop_column("projects", "phase_since")
    op.drop_column("projects", "phase_id")
    op.drop_index("idx_phase_changes_project", table_name="project_phase_changes")
    op.drop_table("project_phase_changes")
    op.drop_index("idx_project_phases_product", table_name="project_phases")
    op.drop_table("project_phases")
