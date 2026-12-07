"""Fundacao de eventos DevOps (NGK-133, F1 do plano DevOps, 06/12/2026).

Tabelas novas (plano-integracao-devops §4.9):

- `integrations`: a ferramenta que manda eventos a um produto, com token proprio (so o
  resumo SHA-256) e segredo HMAC;
- `environments`: os ambientes do produto, em ordem, com a marca de producao;
- `devops_events`: cada evento recebido, unico por `source` + `id` (o bruto em `raw`, limpo
  depois de NAGARE_DEVOPS_RETENCAO_DIAS, 90 por decisao do Paulo);
- `devops_event_cards`, `card_links`, `deployments`: os cartoes de cada evento (a linha do
  tempo da aba Entrega), o vinculo do cartao com a esteira e os deploys;
- `event_rules`, `event_proposals`: as regras evento -> coluna (propor ou automatico, DV3);
- `outbound_subscriptions`: quem ouve os eventos do Nagare. A ponte da Pampufa vira a
  assinatura `pampufa` de cada produto ligado (`product_links`), e as linhas do
  `webhook_outbox` passam a apontar para ela (`subscription_id`): mesmo corpo, mesmo reenvio.

Colunas novas anulaveis: `boards.ready_column_id` (a coluna de prontidao, §4.6),
`card_movements.event_id` (o evento que moveu o cartao), `webhook_outbox.subscription_id`.
Sem chave estrangeira nessas tres (no SQLite, ADD COLUMN direto; `boards` e `card_movements`
tem filhas e a recriacao em lote apagaria em cascata).

Revision ID: ng_0013
Revises: ng_0012
Create Date: 2026-12-06
"""

from __future__ import annotations

from collections.abc import Sequence
from datetime import UTC, datetime

import sqlalchemy as sa
from alembic import op
from backend.app.sqltypes import Id, Instant, Json
from pampufa_sdk.db.base import uuid7

revision: str = "ng_0013"
down_revision: str | None = "ng_0012"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def _product() -> sa.Column:
    return sa.Column("product_id", sa.String(length=40), nullable=False, server_default="nagare")


def _fk(column: str, target: str, ondelete: str, nullable: bool = True) -> sa.Column:
    return sa.Column(column, Id, sa.ForeignKey(target, ondelete=ondelete), nullable=nullable)


def upgrade() -> None:
    op.create_table(
        "integrations",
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
        _fk("created_by", "users.id", "SET NULL"),
        sa.Column("last_event_at", Instant, nullable=True),
        sa.Column("revoked_at", Instant, nullable=True),
        sa.UniqueConstraint("product_id", "name", name="uq_integrations_product_id_name"),
        sa.CheckConstraint(
            "source IN ('github','gitlab','azure_devops','bitbucket','generic','cli')",
            name="ck_integrations_source",
        ),
    )
    op.create_index("idx_integrations_token", "integrations", ["token_hash"])

    op.create_table(
        "environments",
        sa.Column("id", Id, primary_key=True),
        _product(),
        sa.Column("key", sa.String(length=40), nullable=False),
        sa.Column("name", sa.String(length=100), nullable=False),
        sa.Column("position", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("is_production", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("url", sa.Text(), nullable=True),
        sa.Column("created_at", Instant, nullable=False),
        sa.UniqueConstraint("product_id", "key", name="uq_environments_product_id_key"),
    )

    op.create_table(
        "devops_events",
        sa.Column("id", Id, primary_key=True),
        _product(),
        _fk("integration_id", "integrations.id", "SET NULL"),
        sa.Column("source", sa.String(length=500), nullable=False),
        sa.Column("event_id", sa.String(length=300), nullable=False),
        sa.Column("type", sa.String(length=200), nullable=False),
        sa.Column("kind", sa.String(length=30), nullable=False),
        sa.Column("subject", sa.String(length=500), nullable=True),
        sa.Column("time", Instant, nullable=False),
        sa.Column("received_at", Instant, nullable=False),
        sa.Column("result", sa.String(length=20), nullable=False),
        sa.Column("card_keys", Json, nullable=False),
        sa.Column("summary", Json, nullable=False),
        sa.Column("raw", Json, nullable=True),
        sa.UniqueConstraint(
            "product_id", "source", "event_id", name="uq_devops_events_product_id_source_event_id"
        ),
        sa.CheckConstraint("result IN ('accepted','unlinked')", name="ck_devops_events_result"),
    )
    op.create_index("idx_devops_events_time", "devops_events", ["product_id", "time"])
    op.create_index("idx_devops_events_received", "devops_events", ["received_at"])

    op.create_table(
        "devops_event_cards",
        sa.Column(
            "event_id",
            Id,
            sa.ForeignKey("devops_events.id", ondelete="CASCADE"),
            primary_key=True,
        ),
        sa.Column("card_id", Id, sa.ForeignKey("cards.id", ondelete="CASCADE"), primary_key=True),
    )
    op.create_index("idx_devops_event_cards_card", "devops_event_cards", ["card_id"])

    op.create_table(
        "card_links",
        sa.Column("id", Id, primary_key=True),
        _product(),
        _fk("card_id", "cards.id", "CASCADE", nullable=False),
        sa.Column("kind", sa.String(length=20), nullable=False),
        sa.Column("external_id", sa.String(length=300), nullable=False),
        sa.Column("title", sa.Text(), nullable=True),
        sa.Column("url", sa.Text(), nullable=True),
        sa.Column("state", sa.String(length=30), nullable=True),
        sa.Column("environment", sa.String(length=40), nullable=True),
        sa.Column("first_seen_at", Instant, nullable=False),
        sa.Column("last_event_at", Instant, nullable=False),
        _fk("last_event_id", "devops_events.id", "SET NULL"),
        sa.UniqueConstraint(
            "card_id", "kind", "external_id", name="uq_card_links_card_id_kind_external_id"
        ),
        sa.CheckConstraint(
            "kind IN ('branch','pr','commit','pipeline','deployment','incident',"
            "'vulnerability','feature_flag','dependency')",
            name="ck_card_links_kind",
        ),
    )
    op.create_index("idx_card_links_card", "card_links", ["card_id"])

    op.create_table(
        "deployments",
        sa.Column("id", Id, primary_key=True),
        _product(),
        _fk("environment_id", "environments.id", "SET NULL"),
        sa.Column("environment_key", sa.String(length=40), nullable=False),
        sa.Column("service", sa.String(length=200), nullable=True),
        sa.Column("version", sa.String(length=200), nullable=True),
        sa.Column("commit", sa.String(length=100), nullable=True),
        sa.Column("result", sa.String(length=20), nullable=False, server_default="success"),
        sa.Column("deployed_at", Instant, nullable=False),
        sa.Column("actor", sa.String(length=200), nullable=True),
        sa.Column("url", sa.Text(), nullable=True),
        sa.Column("card_ids", Json, nullable=False),
        _fk("event_id", "devops_events.id", "SET NULL"),
        sa.CheckConstraint(
            "result IN ('success','failure','rolledback')", name="ck_deployments_result"
        ),
    )
    op.create_index(
        "idx_deployments_env_time", "deployments", ["product_id", "environment_key", "deployed_at"]
    )

    op.create_table(
        "event_rules",
        sa.Column("id", Id, primary_key=True),
        _product(),
        _fk("board_id", "boards.id", "CASCADE", nullable=False),
        sa.Column("position", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("trigger", sa.String(length=30), nullable=False),
        sa.Column("environment_key", sa.String(length=40), nullable=True),
        sa.Column("branch", sa.String(length=200), nullable=True),
        _fk("column_id", "columns.id", "CASCADE", nullable=False),
        sa.Column("mode", sa.String(length=10), nullable=False, server_default="propose"),
        sa.Column("is_active", sa.Boolean(), nullable=False, server_default=sa.true()),
        sa.Column("created_at", Instant, nullable=False),
        _fk("created_by", "users.id", "SET NULL"),
        sa.CheckConstraint(
            "trigger IN ('branch_created','change_opened','change_merged','pipeline_succeeded',"
            "'pipeline_failed','deployment_succeeded','deployment_failed')",
            name="ck_event_rules_trigger",
        ),
        sa.CheckConstraint("mode IN ('propose','auto')", name="ck_event_rules_mode"),
    )
    op.create_index("idx_event_rules_board", "event_rules", ["board_id", "position"])

    op.create_table(
        "event_proposals",
        sa.Column("id", Id, primary_key=True),
        _product(),
        _fk("card_id", "cards.id", "CASCADE", nullable=False),
        _fk("rule_id", "event_rules.id", "SET NULL"),
        _fk("event_id", "devops_events.id", "SET NULL"),
        _fk("to_column_id", "columns.id", "CASCADE", nullable=False),
        sa.Column("kind", sa.String(length=10), nullable=False, server_default="forward"),
        sa.Column("state", sa.String(length=10), nullable=False, server_default="open"),
        sa.Column("reason", sa.Text(), nullable=True),
        sa.Column("created_at", Instant, nullable=False),
        sa.Column("resolved_at", Instant, nullable=True),
        _fk("resolved_by", "users.id", "SET NULL"),
        sa.CheckConstraint(
            "kind IN ('forward','rework','wait_slot')", name="ck_event_proposals_kind"
        ),
        sa.CheckConstraint(
            "state IN ('open','accepted','dismissed','obsolete')", name="ck_event_proposals_state"
        ),
    )
    op.create_index("idx_event_proposals_card", "event_proposals", ["card_id", "state"])
    op.create_index("idx_event_proposals_column", "event_proposals", ["to_column_id", "state"])

    subscriptions = op.create_table(
        "outbound_subscriptions",
        sa.Column("id", Id, primary_key=True),
        _product(),
        sa.Column("name", sa.String(length=200), nullable=False),
        sa.Column("url", sa.Text(), nullable=True),
        sa.Column("format", sa.String(length=20), nullable=False, server_default="cloudevents"),
        sa.Column("secret", sa.String(length=200), nullable=True),
        sa.Column("event_types", Json, nullable=False),
        sa.Column("filters", Json, nullable=False),
        sa.Column("is_active", sa.Boolean(), nullable=False, server_default=sa.true()),
        sa.Column("system", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("created_at", Instant, nullable=False),
        _fk("created_by", "users.id", "SET NULL"),
        sa.Column("last_delivery_at", Instant, nullable=True),
        sa.Column("last_error", sa.Text(), nullable=True),
        sa.CheckConstraint(
            "format IN ('cloudevents','slack','teams','google_chat','pampufa')",
            name="ck_outbound_subscriptions_format",
        ),
    )
    op.create_index(
        "idx_subscriptions_product", "outbound_subscriptions", ["product_id", "is_active"]
    )

    op.add_column("boards", sa.Column("ready_column_id", Id, nullable=True))
    op.add_column("card_movements", sa.Column("event_id", Id, nullable=True))
    op.add_column("webhook_outbox", sa.Column("subscription_id", Id, nullable=True))

    # A ponte da Pampufa vira a assinatura `pampufa` de cada produto ligado; as linhas da
    # fila apontam para ela (as entregues tambem, para o historico ficar inteiro).
    bind = op.get_bind()
    products = [
        row[0]
        for row in bind.execute(
            sa.text("SELECT product_id FROM product_links ORDER BY product_id")
        ).all()
    ]
    now = datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")
    outbox = sa.table("webhook_outbox", sa.column("product_id"), sa.column("subscription_id", Id))
    for product in products:
        sub_id = str(uuid7())
        op.bulk_insert(
            subscriptions,
            [
                {
                    "id": sub_id,
                    "product_id": product,
                    "name": "Pampufa",
                    "url": None,
                    "format": "pampufa",
                    "secret": None,
                    "event_types": [],
                    "filters": {},
                    "is_active": True,
                    "system": True,
                    "created_at": now,
                    "created_by": None,
                }
            ],
        )
        bind.execute(
            outbox.update().where(outbox.c.product_id == product).values(subscription_id=sub_id)
        )


def downgrade() -> None:
    op.drop_column("webhook_outbox", "subscription_id")
    op.drop_column("card_movements", "event_id")
    op.drop_column("boards", "ready_column_id")
    op.drop_index("idx_subscriptions_product", table_name="outbound_subscriptions")
    op.drop_table("outbound_subscriptions")
    op.drop_index("idx_event_proposals_column", table_name="event_proposals")
    op.drop_index("idx_event_proposals_card", table_name="event_proposals")
    op.drop_table("event_proposals")
    op.drop_index("idx_event_rules_board", table_name="event_rules")
    op.drop_table("event_rules")
    op.drop_index("idx_deployments_env_time", table_name="deployments")
    op.drop_table("deployments")
    op.drop_index("idx_card_links_card", table_name="card_links")
    op.drop_table("card_links")
    op.drop_index("idx_devops_event_cards_card", table_name="devops_event_cards")
    op.drop_table("devops_event_cards")
    op.drop_index("idx_devops_events_received", table_name="devops_events")
    op.drop_index("idx_devops_events_time", table_name="devops_events")
    op.drop_table("devops_events")
    op.drop_table("environments")
    op.drop_index("idx_integrations_token", table_name="integrations")
    op.drop_table("integrations")
