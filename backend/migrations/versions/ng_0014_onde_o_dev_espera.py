"""Onde o dev espera (NGK-134, F2 do plano DevOps, 07/12/2026).

Tabelas novas (plano-integracao-devops §6, DVO-04 a DVO-08):

- `card_dependencies`: o cartao depende de um PR ou deploy de outro repositorio, ou de um
  cartao de outro quadro (DVO-08);
- `devops_waits`: a espera que a esteira revela (pipeline vermelho, PR sem revisao,
  aprovacao pendente, dependencia aberta); passa do limite do quadro e vira bloqueio,
  um por vez, e solta sozinha com o evento que resolve (DVO-06);
- `devops_work_items`: cada PR, branch e deploy que as ferramentas contaram, com ou sem
  cartao: a caixa Sem cartao, o % do trabalho com cartao e o WIP real (DVO-07).

Colunas novas: `boards.wait_pipeline_hours`, `wait_review_hours` e `wait_approval_hours`
(4, 24 e 24 por padrao, DV23; vazio desliga), `blockers.origin` (`devops` no bloqueio
automatico) e `devops_events.link_key` (o item de trabalho do evento). Todas sem chave
estrangeira (no SQLite, ADD COLUMN direto; `boards`, `blockers` e `devops_events` tem
filhas e a recriacao em lote apagaria em cascata).

A lista de fontes de `integrations` ganha Jenkins, Argo CD, Flux, Tekton e Spinnaker; no
SQLite a tabela e recriada (as filhas apontam com SET NULL e o env.py desliga as chaves
estrangeiras durante a migracao).

Os itens de trabalho dos eventos que ja existem entram aqui: cada evento de PR, branch ou
deploy ganha o `link_key` e o seu item, ligado ao cartao quando o evento ja nomeava um.

Revision ID: ng_0014
Revises: ng_0013
Create Date: 2026-12-07
"""

from __future__ import annotations

import json
from collections.abc import Sequence
from typing import Any

import sqlalchemy as sa
from alembic import op
from backend.app.sqltypes import Id, Instant, Json
from pampufa_sdk.db.base import uuid7

revision: str = "ng_0014"
down_revision: str | None = "ng_0013"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_OLD_SOURCES = "('github','gitlab','azure_devops','bitbucket','generic','cli')"
_NEW_SOURCES = (
    "('github','gitlab','azure_devops','bitbucket','generic','cli',"
    "'jenkins','argocd','flux','tekton','spinnaker')"
)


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


def _link_key(kind: str, summary: dict[str, Any], subject: str | None, type_: str) -> str | None:
    """The work item of an old event (same rule as ``devops.core._link_for``)."""
    repo = str(summary.get("repository") or "")
    if kind == "branch":
        name = subject or summary.get("branch")
        return f"branch|{repo}:{name}" if name and repo else (f"branch|{name}" if name else None)
    if kind == "change":
        number = summary.get("number")
        if not number:
            return None  # a commit straight to the main branch: not a work item
        return f"pr|{repo}#{number}" if repo else f"pr|#{number}"
    if kind == "deployment" and summary.get("environment"):
        if type_.split(".")[3:4] in (["removed"], ["published"]):
            return None
        version = summary.get("version") or subject or "?"
        return f"deployment|{summary['environment']}:{version}"
    return None


def _state(kind: str, type_: str, summary: dict[str, Any]) -> str | None:
    if kind == "change":
        for word, state in (
            (".merged", "merged"),
            (".abandoned", "closed"),
            (".reviewed", "reviewed"),
        ):
            if word in type_:
                return state
        return "open"
    if kind == "deployment":
        return str(summary.get("outcome") or "success")
    return "deleted" if ".deleted" in type_ else "active"


def _backfill() -> None:
    bind = op.get_bind()
    rows = bind.execute(
        sa.text(
            "SELECT id, product_id, kind, type, subject, time, summary, card_keys "
            "FROM devops_events WHERE kind IN ('branch','change','deployment') "
            "ORDER BY product_id, time, id"
        )
    ).all()
    if not rows:
        return
    events = sa.table("devops_events", sa.column("id", Id), sa.column("link_key"))
    items: dict[tuple[str, str], dict[str, Any]] = {}
    for row in rows:
        summary = row.summary if isinstance(row.summary, dict) else json.loads(row.summary or "{}")
        keys = (
            row.card_keys if isinstance(row.card_keys, list) else json.loads(row.card_keys or "[]")
        )
        link_key = _link_key(row.kind, summary, row.subject, row.type)
        if not link_key:
            continue
        bind.execute(events.update().where(events.c.id == row.id).values(link_key=link_key))
        item = items.get((row.product_id, link_key))
        kind, _, external = link_key.partition("|")
        if item is None:
            item = items[(row.product_id, link_key)] = {
                "id": str(uuid7()),
                "product_id": row.product_id,
                "link_key": link_key,
                "kind": kind,
                "external_id": external[:300],
                "title": None,
                "url": None,
                "repository": summary.get("repository"),
                "state": None,
                "environment": summary.get("environment") if kind == "deployment" else None,
                "actor": summary.get("actor"),
                "first_seen_at": row.time,
                "last_event_at": row.time,
                "events": 0,
                "first_key": None,
            }
        item["events"] += 1
        item["last_event_at"] = row.time
        item["title"] = (
            summary.get("version")
            if kind == "deployment"
            else (summary.get("title") or item["title"])
        )
        item["url"] = summary.get("url") or item["url"]
        item["state"] = _state(row.kind, row.type, summary)
        if keys and not item["first_key"]:
            item["first_key"] = keys[0]
    table = sa.table(
        "devops_work_items",
        *(
            sa.column(name)
            for name in (
                "id",
                "product_id",
                "link_key",
                "kind",
                "external_id",
                "title",
                "url",
                "repository",
                "state",
                "environment",
                "actor",
                "first_seen_at",
                "last_event_at",
                "events",
                "card_id",
            )
        ),
    )
    for item in items.values():
        key = item.pop("first_key")
        card_id = None
        if key:
            card_id = bind.execute(
                sa.text("SELECT id FROM cards WHERE product_id = :p AND key = :k"),
                {"p": item["product_id"], "k": key},
            ).scalar()
        bind.execute(table.insert().values(**item, card_id=card_id))


def upgrade() -> None:
    op.create_table(
        "card_dependencies",
        sa.Column("id", Id, primary_key=True),
        _product(),
        _fk("card_id", "cards.id", "CASCADE", nullable=False),
        sa.Column("kind", sa.String(length=20), nullable=False),
        _fk("target_card_id", "cards.id", "SET NULL"),
        sa.Column("repository", sa.String(length=300), nullable=True),
        sa.Column("number", sa.String(length=50), nullable=True),
        sa.Column("environment", sa.String(length=40), nullable=True),
        sa.Column("service", sa.String(length=200), nullable=True),
        sa.Column("version", sa.String(length=200), nullable=True),
        sa.Column("label", sa.String(length=500), nullable=False),
        sa.Column("url", sa.Text(), nullable=True),
        sa.Column("state", sa.String(length=10), nullable=False, server_default="open"),
        sa.Column("created_at", Instant, nullable=False),
        _fk("created_by", "users.id", "SET NULL"),
        sa.Column("resolved_at", Instant, nullable=True),
        _fk("resolved_by", "users.id", "SET NULL"),
        _fk("resolved_event_id", "devops_events.id", "SET NULL"),
        sa.CheckConstraint("kind IN ('card','pr','deployment')", name="ck_card_dependencies_kind"),
        sa.CheckConstraint("state IN ('open','resolved')", name="ck_card_dependencies_state"),
    )
    op.create_index("idx_card_dependencies_card", "card_dependencies", ["card_id", "state"])
    op.create_index(
        "idx_card_dependencies_target", "card_dependencies", ["target_card_id", "state"]
    )
    op.create_index(
        "idx_card_dependencies_open", "card_dependencies", ["product_id", "kind", "state"]
    )

    op.create_table(
        "devops_waits",
        sa.Column("id", Id, primary_key=True),
        _product(),
        _fk("card_id", "cards.id", "CASCADE", nullable=False),
        sa.Column("kind", sa.String(length=20), nullable=False),
        sa.Column("subject", sa.String(length=340), nullable=False),
        sa.Column("title", sa.Text(), nullable=True),
        sa.Column("url", sa.Text(), nullable=True),
        sa.Column("state", sa.String(length=10), nullable=False, server_default="open"),
        sa.Column("started_at", Instant, nullable=False),
        sa.Column("resolved_at", Instant, nullable=True),
        _fk("blocker_id", "blockers.id", "SET NULL"),
        _fk("event_id", "devops_events.id", "SET NULL"),
        _fk("resolved_event_id", "devops_events.id", "SET NULL"),
        _fk("dependency_id", "card_dependencies.id", "CASCADE"),
        sa.CheckConstraint(
            "kind IN ('pipeline','review','approval','dependency')", name="ck_devops_waits_kind"
        ),
        sa.CheckConstraint("state IN ('open','resolved','released')", name="ck_devops_waits_state"),
    )
    op.create_index("idx_devops_waits_card", "devops_waits", ["card_id", "state"])
    op.create_index("idx_devops_waits_open", "devops_waits", ["state", "started_at"])

    op.create_table(
        "devops_work_items",
        sa.Column("id", Id, primary_key=True),
        _product(),
        sa.Column("link_key", sa.String(length=340), nullable=False),
        sa.Column("kind", sa.String(length=20), nullable=False),
        sa.Column("external_id", sa.String(length=300), nullable=False),
        sa.Column("title", sa.Text(), nullable=True),
        sa.Column("url", sa.Text(), nullable=True),
        sa.Column("repository", sa.String(length=300), nullable=True),
        sa.Column("state", sa.String(length=30), nullable=True),
        sa.Column("environment", sa.String(length=40), nullable=True),
        sa.Column("actor", sa.String(length=200), nullable=True),
        sa.Column("first_seen_at", Instant, nullable=False),
        sa.Column("last_event_at", Instant, nullable=False),
        sa.Column("events", sa.Integer(), nullable=False, server_default="0"),
        _fk("card_id", "cards.id", "SET NULL"),
        sa.Column("resolution", sa.String(length=10), nullable=True),
        sa.Column("resolved_at", Instant, nullable=True),
        _fk("resolved_by", "users.id", "SET NULL"),
        sa.UniqueConstraint(
            "product_id", "link_key", name="uq_devops_work_items_product_id_link_key"
        ),
        sa.CheckConstraint(
            "kind IN ('pr','branch','deployment')", name="ck_devops_work_items_kind"
        ),
        sa.CheckConstraint(
            "resolution IS NULL OR resolution IN ('linked','carded','ignored')",
            name="ck_devops_work_items_resolution",
        ),
    )
    op.create_index(
        "idx_work_items_box",
        "devops_work_items",
        ["product_id", "card_id", "resolution", "last_event_at"],
    )

    op.add_column("boards", sa.Column("wait_pipeline_hours", sa.Integer(), server_default="4"))
    op.add_column("boards", sa.Column("wait_review_hours", sa.Integer(), server_default="24"))
    op.add_column("boards", sa.Column("wait_approval_hours", sa.Integer(), server_default="24"))
    op.add_column("blockers", sa.Column("origin", sa.String(length=20), nullable=True))
    op.add_column("devops_events", sa.Column("link_key", sa.String(length=340), nullable=True))
    op.create_index("idx_devops_events_link", "devops_events", ["product_id", "link_key"])

    _sources(_NEW_SOURCES)
    _backfill()


def downgrade() -> None:
    bind = op.get_bind()
    bind.execute(
        sa.text(
            "DELETE FROM integrations WHERE source IN "
            "('jenkins','argocd','flux','tekton','spinnaker')"
        )
    )
    _sources(_OLD_SOURCES)
    op.drop_index("idx_devops_events_link", table_name="devops_events")
    op.drop_column("devops_events", "link_key")
    op.drop_column("blockers", "origin")
    op.drop_column("boards", "wait_approval_hours")
    op.drop_column("boards", "wait_review_hours")
    op.drop_column("boards", "wait_pipeline_hours")
    op.drop_index("idx_work_items_box", table_name="devops_work_items")
    op.drop_table("devops_work_items")
    op.drop_index("idx_devops_waits_open", table_name="devops_waits")
    op.drop_index("idx_devops_waits_card", table_name="devops_waits")
    op.drop_table("devops_waits")
    op.drop_index("idx_card_dependencies_open", table_name="card_dependencies")
    op.drop_index("idx_card_dependencies_target", table_name="card_dependencies")
    op.drop_index("idx_card_dependencies_card", table_name="card_dependencies")
    op.drop_table("card_dependencies")
