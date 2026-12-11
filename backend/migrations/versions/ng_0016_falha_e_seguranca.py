"""Falha ligada a causa e seguranca como demanda (NGK-136, F4 do plano DevOps, 10/12/2026).

- `devops_project_settings`: por projeto, o que vira cartao (decisao do Paulo de 10/12/2026):
  incidentes (ambientes, severidade minima, quadro e coluna) e achados de seguranca
  (repositorios do projeto, mapa de severidade, quadro e coluna). Um projeto do produto e
  o padrao.
- `incidents` e `incident_changes`: o incidente, o deploy ativo quando ele chegou, o cartao
  de demanda de falha e as **mudancas recentes** (os cartoes do deploy), que a pessoa
  confirma como causa ou descarta (DVO-14).
- `security_findings`: o achado, uma vez por CVE + pacote + repositorio, com o estado de
  cada ferramenta, o prazo de correcao e o cartao (DVO-15).
- A lista de fontes de `integrations` ganha PagerDuty, Opsgenie, Sentry, Alertmanager,
  Dependabot, Snyk, Trivy e CodeQL.

No SQLite a tabela `integrations` e recriada, como na ng_0015.

Revision ID: ng_0016
Revises: ng_0015
Create Date: 2026-12-10
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from backend.app.sqltypes import Id, Instant, Json

revision: str = "ng_0016"
down_revision: str | None = "ng_0015"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_OLD = (
    "'github','gitlab','azure_devops','bitbucket','generic','cli',"
    "'jenkins','argocd','flux','tekton','spinnaker','launchdarkly','unleash','openfeature'"
)
_NEW_ONES = "'pagerduty','opsgenie','sentry','alertmanager','dependabot','snyk','trivy','codeql'"
_OLD_SOURCES = f"({_OLD})"
_NEW_SOURCES = f"({_OLD},{_NEW_ONES})"
_SEVERITIES = "('critical','high','medium','low','info')"


def _product() -> sa.Column:
    return sa.Column("product_id", sa.String(length=40), nullable=False, server_default="nagare")


def _fk(column: str, target: str, ondelete: str, nullable: bool = True) -> sa.Column:
    return sa.Column(column, Id, sa.ForeignKey(target, ondelete=ondelete), nullable=nullable)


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


def _sources(check: str) -> None:
    if op.get_bind().dialect.name == "sqlite":
        with op.batch_alter_table(
            "integrations", recreate="always", copy_from=_integrations(check)
        ):
            pass
        return
    op.drop_constraint("ck_integrations_source", "integrations", type_="check")
    op.create_check_constraint("ck_integrations_source", "integrations", f"source IN {check}")


def upgrade() -> None:
    _sources(_NEW_SOURCES)

    op.create_table(
        "devops_project_settings",
        sa.Column(
            "project_id",
            Id,
            sa.ForeignKey("projects.id", ondelete="CASCADE"),
            primary_key=True,
        ),
        _product(),
        sa.Column("is_default", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("failure_enabled", sa.Boolean(), nullable=False, server_default=sa.true()),
        _fk("failure_board_id", "boards.id", "SET NULL"),
        _fk("failure_column_id", "columns.id", "SET NULL"),
        sa.Column("failure_environments", Json, nullable=True),
        sa.Column(
            "failure_without_environment", sa.Boolean(), nullable=False, server_default=sa.true()
        ),
        sa.Column("failure_min_severity", sa.String(length=10), nullable=True),
        sa.Column("security_enabled", sa.Boolean(), nullable=False, server_default=sa.true()),
        _fk("security_board_id", "boards.id", "SET NULL"),
        _fk("security_column_id", "columns.id", "SET NULL"),
        sa.Column("repositories", Json, nullable=False),
        sa.Column("security_map", Json, nullable=True),
        sa.Column("updated_at", Instant, nullable=False),
        _fk("updated_by", "users.id", "SET NULL"),
        sa.CheckConstraint(
            f"failure_min_severity IS NULL OR failure_min_severity IN {_SEVERITIES}",
            name="ck_devops_project_settings_failure_min_severity",
        ),
    )
    op.create_index(
        "idx_devops_project_settings_product", "devops_project_settings", ["product_id"]
    )

    op.create_table(
        "incidents",
        sa.Column("id", Id, primary_key=True),
        _product(),
        sa.Column("source", sa.String(length=500), nullable=False),
        sa.Column("external_id", sa.String(length=300), nullable=False),
        sa.Column("title", sa.Text(), nullable=True),
        sa.Column("url", sa.Text(), nullable=True),
        sa.Column("severity", sa.String(length=10), nullable=False, server_default="high"),
        sa.Column("environment_key", sa.String(length=40), nullable=True),
        sa.Column("service", sa.String(length=200), nullable=True),
        sa.Column("state", sa.String(length=10), nullable=False, server_default="open"),
        sa.Column("detected_at", Instant, nullable=False),
        sa.Column("resolved_at", Instant, nullable=True),
        _fk("deployment_id", "deployments.id", "SET NULL"),
        _fk("project_id", "projects.id", "SET NULL"),
        _fk("card_id", "cards.id", "SET NULL"),
        sa.Column("skipped", sa.String(length=20), nullable=True),
        _fk("event_id", "devops_events.id", "SET NULL"),
        sa.Column("created_at", Instant, nullable=False),
        sa.UniqueConstraint(
            "product_id", "source", "external_id", name="uq_incidents_product_id_source_external_id"
        ),
        sa.CheckConstraint("state IN ('open','resolved')", name="ck_incidents_state"),
        sa.CheckConstraint(f"severity IN {_SEVERITIES}", name="ck_incidents_severity"),
    )
    op.create_index("idx_incidents_time", "incidents", ["product_id", "detected_at"])
    op.create_index("idx_incidents_deployment", "incidents", ["deployment_id"])
    op.create_index("idx_incidents_card", "incidents", ["card_id"])

    op.create_table(
        "incident_changes",
        sa.Column(
            "incident_id",
            Id,
            sa.ForeignKey("incidents.id", ondelete="CASCADE"),
            primary_key=True,
        ),
        sa.Column("card_id", Id, sa.ForeignKey("cards.id", ondelete="CASCADE"), primary_key=True),
        sa.Column("origin", sa.String(length=12), nullable=False, server_default="deployment"),
        sa.Column("state", sa.String(length=10), nullable=False, server_default="recent"),
        sa.Column("decided_at", Instant, nullable=True),
        _fk("decided_by", "users.id", "SET NULL"),
        sa.CheckConstraint(
            "state IN ('recent','confirmed','dismissed')", name="ck_incident_changes_state"
        ),
    )
    op.create_index("idx_incident_changes_card", "incident_changes", ["card_id"])

    op.create_table(
        "security_findings",
        sa.Column("id", Id, primary_key=True),
        _product(),
        sa.Column("finding_key", sa.String(length=600), nullable=False),
        sa.Column("identifier", sa.String(length=200), nullable=True),
        sa.Column("package", sa.String(length=300), nullable=True),
        sa.Column("repository", sa.String(length=300), nullable=True),
        sa.Column("rule", sa.String(length=300), nullable=True),
        sa.Column("file", sa.String(length=500), nullable=True),
        sa.Column("title", sa.Text(), nullable=True),
        sa.Column("url", sa.Text(), nullable=True),
        sa.Column("severity", sa.String(length=10), nullable=False, server_default="medium"),
        sa.Column("state", sa.String(length=10), nullable=False, server_default="open"),
        sa.Column("sources", Json, nullable=False),
        sa.Column("found_at", Instant, nullable=False),
        sa.Column("fixed_at", Instant, nullable=True),
        sa.Column("sla_days", sa.Integer(), nullable=True),
        sa.Column("service_class", sa.String(length=20), nullable=True),
        _fk("project_id", "projects.id", "SET NULL"),
        _fk("card_id", "cards.id", "SET NULL"),
        sa.Column("created_at", Instant, nullable=False),
        sa.Column("updated_at", Instant, nullable=False),
        sa.UniqueConstraint(
            "product_id", "finding_key", name="uq_security_findings_product_id_finding_key"
        ),
        sa.CheckConstraint(
            "state IN ('open','fixed','dismissed')", name="ck_security_findings_state"
        ),
        sa.CheckConstraint(f"severity IN {_SEVERITIES}", name="ck_security_findings_severity"),
    )
    op.create_index(
        "idx_security_findings_project",
        "security_findings",
        ["product_id", "project_id", "state"],
    )
    op.create_index("idx_security_findings_card", "security_findings", ["card_id"])


def downgrade() -> None:
    op.drop_index("idx_security_findings_card", table_name="security_findings")
    op.drop_index("idx_security_findings_project", table_name="security_findings")
    op.drop_table("security_findings")
    op.drop_index("idx_incident_changes_card", table_name="incident_changes")
    op.drop_table("incident_changes")
    op.drop_index("idx_incidents_card", table_name="incidents")
    op.drop_index("idx_incidents_deployment", table_name="incidents")
    op.drop_index("idx_incidents_time", table_name="incidents")
    op.drop_table("incidents")
    op.drop_index("idx_devops_project_settings_product", table_name="devops_project_settings")
    op.drop_table("devops_project_settings")
    # The integrations the old list does not know stop, as the ng_0015 did with the flags.
    op.get_bind().execute(
        sa.text(
            "UPDATE integrations SET is_active = false, source = 'generic' "
            f"WHERE source IN ({_NEW_ONES})"
        )
    )
    _sources(_OLD_SOURCES)
