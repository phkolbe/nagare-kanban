"""Entrega e DORA (NGK-135, F3 do plano DevOps, 09/12/2026).

- `cards.release_note`: a linha do cartao nas notas de versao (DVO-12); vazia, as notas
  usam o titulo. Sem chave estrangeira (no SQLite, ADD COLUMN direto).
- A lista de fontes de `integrations` ganha LaunchDarkly, Unleash e OpenFeature (DVO-11).
- A lista de gatilhos de `event_rules` ganha `feature_released`: a regra da coluna de
  entrega pode esperar a liberacao ao cliente, e nao o deploy (DVO-11).

No SQLite as duas tabelas sao recriadas (as filhas apontam com SET NULL ou CASCADE, e o
env.py desliga as chaves estrangeiras durante a migracao, como na ng_0014).

As metricas da F3 (DORA, ponta a ponta, lote, liberacao, notas e previsao ate producao)
saem dos eventos, deploys e movimentos que ja existem: nada mais e guardado.

Revision ID: ng_0015
Revises: ng_0014
Create Date: 2026-12-09
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from backend.app.sqltypes import Id, Instant, Json

revision: str = "ng_0015"
down_revision: str | None = "ng_0014"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_OLD_SOURCES = (
    "('github','gitlab','azure_devops','bitbucket','generic','cli',"
    "'jenkins','argocd','flux','tekton','spinnaker')"
)
_NEW_SOURCES = (
    "('github','gitlab','azure_devops','bitbucket','generic','cli',"
    "'jenkins','argocd','flux','tekton','spinnaker','launchdarkly','unleash','openfeature')"
)
_OLD_TRIGGERS = (
    "('branch_created','change_opened','change_merged','pipeline_succeeded',"
    "'pipeline_failed','deployment_succeeded','deployment_failed')"
)
_NEW_TRIGGERS = (
    "('branch_created','change_opened','change_merged','pipeline_succeeded',"
    "'pipeline_failed','deployment_succeeded','deployment_failed','feature_released')"
)


def _product() -> sa.Column:
    return sa.Column("product_id", sa.String(length=40), nullable=False, server_default="nagare")


def _integrations(check: str) -> sa.Table:
    """``integrations`` as ng_0013 made it, with the source check given."""
    return sa.Table(
        "integrations",
        sa.MetaData(),
        sa.Column("id", Id, primary_key=True),
        _product(),
        sa.Column("name", sa.String(length=200), nullable=False),
        sa.Column("source", sa.String(length=20), nullable=False),
        sa.Column("token_prefix", sa.String(length=20), nullable=False),
        sa.Column("token_hash", sa.String(length=64), nullable=False),
        sa.Column("secret", sa.String(length=200), nullable=False),
        sa.Column("scopes", Json, nullable=False),
        sa.Column("env_map", Json, nullable=False),
        sa.Column("is_active", sa.Boolean(), nullable=False, server_default=sa.true()),
        sa.Column("created_at", Instant, nullable=False),
        sa.Column("created_by", Id, sa.ForeignKey("users.id", ondelete="SET NULL")),
        sa.Column("last_event_at", Instant, nullable=True),
        sa.Column("revoked_at", Instant, nullable=True),
        sa.UniqueConstraint("product_id", "name", name="uq_integrations_product_id_name"),
        sa.CheckConstraint(f"source IN {check}", name="ck_integrations_source"),
        sa.Index("idx_integrations_token", "token_hash"),
    )


def _event_rules(check: str) -> sa.Table:
    """``event_rules`` as ng_0013 made it, with the trigger check given."""
    return sa.Table(
        "event_rules",
        sa.MetaData(),
        sa.Column("id", Id, primary_key=True),
        _product(),
        sa.Column("board_id", Id, sa.ForeignKey("boards.id", ondelete="CASCADE"), nullable=False),
        sa.Column("position", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("trigger", sa.String(length=30), nullable=False),
        sa.Column("environment_key", sa.String(length=40), nullable=True),
        sa.Column("branch", sa.String(length=200), nullable=True),
        sa.Column("column_id", Id, sa.ForeignKey("columns.id", ondelete="CASCADE"), nullable=False),
        sa.Column("mode", sa.String(length=10), nullable=False, server_default="propose"),
        sa.Column("is_active", sa.Boolean(), nullable=False, server_default=sa.true()),
        sa.Column("created_at", Instant, nullable=False),
        sa.Column("created_by", Id, sa.ForeignKey("users.id", ondelete="SET NULL")),
        sa.CheckConstraint(f"trigger IN {check}", name="ck_event_rules_trigger"),
        sa.CheckConstraint("mode IN ('propose','auto')", name="ck_event_rules_mode"),
        sa.Index("idx_event_rules_board", "board_id", "position"),
    )


def _sources(check: str) -> None:
    if op.get_bind().dialect.name == "sqlite":
        with op.batch_alter_table(
            "integrations", recreate="always", copy_from=_integrations(check)
        ):
            pass
        return
    op.drop_constraint("ck_integrations_source", "integrations", type_="check")
    op.create_check_constraint("ck_integrations_source", "integrations", f"source IN {check}")


def _triggers(check: str) -> None:
    if op.get_bind().dialect.name == "sqlite":
        with op.batch_alter_table("event_rules", recreate="always", copy_from=_event_rules(check)):
            pass
        return
    op.drop_constraint("ck_event_rules_trigger", "event_rules", type_="check")
    op.create_check_constraint("ck_event_rules_trigger", "event_rules", f"trigger IN {check}")


def upgrade() -> None:
    op.add_column("cards", sa.Column("release_note", sa.Text(), nullable=True))
    _sources(_NEW_SOURCES)
    _triggers(_NEW_TRIGGERS)


def downgrade() -> None:
    bind = op.get_bind()
    # The rules and integrations the old lists do not know go first.
    bind.execute(sa.text("DELETE FROM event_rules WHERE trigger = 'feature_released'"))
    bind.execute(
        sa.text(
            "UPDATE integrations SET is_active = false, source = 'generic' "
            "WHERE source IN ('launchdarkly','unleash','openfeature')"
        )
    )
    _triggers(_OLD_TRIGGERS)
    _sources(_OLD_SOURCES)
    op.drop_column("cards", "release_note")
