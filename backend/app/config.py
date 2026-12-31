"""Settings and the canonical catalogues shared by seed, routers and tests.

The feature-flag and plan tables in the database are *derived* from the constants
in this module (see :mod:`backend.app.seed`), so this file — together with
SPEC §3 — is the single place where a new flag or plan is introduced.
"""

from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

# repo root:  backend/app/config.py -> backend/app -> backend -> <root>
BASE_DIR: Path = Path(__file__).resolve().parents[2]
APP_DIR: Path = Path(__file__).resolve().parent

# The environment wins over the file; the file only fills in what is not set, like
# the Pampufa services (``.env`` is environment only, never business settings).
if (BASE_DIR / ".env").is_file() and not os.environ.get("NAGARE_IGNORE_DOTENV"):
    from dotenv import load_dotenv

    load_dotenv(BASE_DIR / ".env", override=False)


#: Development-only JWT secret: a cold clone runs with it, production refuses it.
_DEV_JWT_SECRET = "nagare-dev-secret-do-not-use-in-production"


def _env_bool(key: str, default: bool) -> bool:
    raw = os.environ.get(key)
    if raw is None:
        return default
    return raw.strip().lower() in {"1", "true", "yes", "on"}


def _env_int(key: str, default: int) -> int:
    raw = os.environ.get(key)
    if raw is None or not raw.strip():
        return default
    try:
        return int(raw)
    except ValueError:
        return default


@dataclass(slots=True)
class Settings:
    """Runtime configuration. Every value is overridable through the environment."""

    app_name: str = "Nagare Kanban API"
    version: str = "1.0.0"

    # --- storage -----------------------------------------------------------
    # PostgreSQL in development and production (postgresql+asyncpg://...). The
    # default SQLite file keeps a cold clone runnable as a demo, as before.
    database_url: str = field(
        default_factory=lambda: os.environ.get(
            "NAGARE_DATABASE_URL",
            f"sqlite+aiosqlite:///{(BASE_DIR / 'data' / 'nagare.db').as_posix()}",
        )
    )
    #: Upgrade the schema on boot (the old behaviour). ``nagare migrar`` does it explicitly.
    auto_migrate: bool = field(default_factory=lambda: _env_bool("NAGARE_AUTO_MIGRATE", True))

    # --- auth --------------------------------------------------------------
    # A dev default keeps a cold clone runnable; production must set the env var.
    jwt_secret: str = field(
        default_factory=lambda: os.environ.get("NAGARE_JWT_SECRET", _DEV_JWT_SECRET)
    )
    jwt_algorithm: str = "HS256"
    jwt_issuer: str = "nagare-kanban"
    token_ttl_seconds: int = field(default_factory=lambda: _env_int("NAGARE_TOKEN_TTL", 12 * 3600))
    pbkdf2_iterations: int = 260_000

    # --- http --------------------------------------------------------------
    host: str = field(default_factory=lambda: os.environ.get("NAGARE_HOST", "127.0.0.1"))
    port: int = field(default_factory=lambda: _env_int("NAGARE_PORT", 8770))
    dev: bool = field(default_factory=lambda: _env_bool("NAGARE_DEV", True))

    # --- observability (platform decision OBS-I) ------------------------------
    #: OpenTelemetry collector, OTLP/HTTP (e.g. http://127.0.0.1:4318): traces and logs.
    #: Empty: nothing is exported. The standard OpenTelemetry variable name.
    otel_exporter_otlp_endpoint: str = field(
        default_factory=lambda: os.environ.get("OTEL_EXPORTER_OTLP_ENDPOINT", "")
    )
    #: ``deployment.environment`` of the exported telemetry (dev | teste | prod).
    environment: str = field(default_factory=lambda: os.environ.get("NAGARE_AMBIENTE", "dev"))
    #: Bearer the collector sends to read /metrics (the platform's METRICS_TOKEN).
    #: Empty: /metrics answers only to the loopback.
    metrics_token: str = field(default_factory=lambda: os.environ.get("NAGARE_METRICS_TOKEN", ""))

    # --- frontend ----------------------------------------------------------
    #: The React screens (``web/``, built by Vite): the platform's Tarefas module under
    #: ``/grupo-sr/`` (N2) and the standalone Nagare at ``/`` (N3; the old screen is gone).
    screens_dir: Path = field(default_factory=lambda: BASE_DIR / "web" / "dist")

    # --- Pampufa integration (NG1-NG17) ---------------------------------------
    #: Base URL of the ``pampufa`` service. Empty: the Nagare runs standalone and
    #: refuses Pampufa tokens.
    pampufa_url: str = field(
        default_factory=lambda: os.environ.get("NAGARE_PAMPUFA_URL", "").rstrip("/")
    )
    pampufa_issuer: str = field(
        default_factory=lambda: os.environ.get("NAGARE_PAMPUFA_EMISSOR", "pampufa")
    )
    #: The audience Pampufa tokens must carry for the Nagare to accept them.
    pampufa_audience: str = "nagare"
    #: Service credential the Nagare uses to call the Pampufa (webhook of delivery).
    pampufa_client_id: str = field(
        default_factory=lambda: os.environ.get("NAGARE_PAMPUFA_CLIENTE_ID", "nagare")
    )
    pampufa_client_secret: str = field(
        default_factory=lambda: os.environ.get("NAGARE_PAMPUFA_CLIENTE_SEGREDO", "")
    )
    #: Seconds between webhook delivery rounds.
    webhook_interval_s: int = field(default_factory=lambda: _env_int("NAGARE_WEBHOOK_INTERVALO", 5))
    #: Seconds between rounds of the "passed the SLE" check (NGK-126).
    sle_interval_s: int = field(default_factory=lambda: _env_int("NAGARE_SLE_INTERVALO", 600))
    #: Days a read notice stays in the bell's "Ver lidos" before it is deleted (NGK-130, R44).
    read_notice_days: int = field(default_factory=lambda: _env_int("NAGARE_AVISOS_LIDOS_DIAS", 30))
    #: Seconds between rounds of that cleanup (NGK-130).
    notice_purge_interval_s: int = field(
        default_factory=lambda: _env_int("NAGARE_AVISOS_LIMPEZA_INTERVALO", 3600)
    )
    #: Seconds between the AI's automatic rounds (NGK-194, NGK-198): the week's summary on
    #: its day and hour, and the flow anomalies.
    ai_interval_s: int = field(default_factory=lambda: _env_int("NAGARE_IA_INTERVALO", 900))
    #: NGK-151 (SP2): seconds between rounds of the projects' forecast health, and the hour
    #: (in the product's time zone) from which the night's round runs, once a day.
    forecast_health_interval_s: int = field(
        default_factory=lambda: _env_int("NAGARE_SAUDE_PREVISAO_INTERVALO", 1800)
    )
    forecast_health_hour: int = field(
        default_factory=lambda: _env_int("NAGARE_SAUDE_PREVISAO_HORA", 2)
    )
    #: Seconds between rounds of the Reports' schedules (NGK-121).
    schedule_interval_s: int = field(
        default_factory=lambda: _env_int("NAGARE_AGENDA_INTERVALO", 60)
    )
    #: Days the raw payload of a DevOps event is kept (NGK-133, decision of 06/12/2026);
    #: the summary the Nagare uses stays for good.
    devops_retention_days: int = field(
        default_factory=lambda: _env_int("NAGARE_DEVOPS_RETENCAO_DIAS", 90)
    )
    #: Seconds between rounds of the DevOps waits that turn into blockers (NGK-134, DVO-06).
    devops_wait_interval_s: int = field(
        default_factory=lambda: _env_int("NAGARE_DEVOPS_ESPERAS_INTERVALO", 300)
    )
    #: Seconds between rounds of the flow degradation alert (NGK-137, DVO-19): the charts
    #: count whole weeks, so an hour is plenty.
    flow_degraded_interval_s: int = field(
        default_factory=lambda: _env_int("NAGARE_FLUXO_PIORA_INTERVALO", 3600)
    )
    #: NGK-137 (DVO-16): seconds between the sealings of the audit ledger (the facts are
    #: written at once; the seal chains them a few seconds later) and between the checks
    #: of every chain.
    audit_seal_interval_s: int = field(
        default_factory=lambda: _env_int("NAGARE_AUDITORIA_SELO_INTERVALO", 5)
    )
    audit_check_interval_s: int = field(
        default_factory=lambda: _env_int("NAGARE_AUDITORIA_CONFERENCIA_INTERVALO", 21600)
    )
    #: Where the standalone Nagare's screens live, ``/nagare/kanban`` included (19/10/2026): the
    #: base of the card links outside the platform.
    public_url: str = field(
        default_factory=lambda: os.environ.get(
            "NAGARE_URL_PUBLICA", "http://127.0.0.1:8770/nagare/kanban"
        ).rstrip("/")
    )

    #: The platform's screens (``.../grupo-sr``): a platform product's card opens in its
    #: Tarefas module (N2). Empty: on this server's old screen, as before.
    screens_url: str = field(
        default_factory=lambda: os.environ.get("NAGARE_URL_TELAS", "").rstrip("/")
    )

    #: The suite's password vault (NCI-113), linked from the Admin. Empty: no link.
    passwords_url: str = field(default_factory=lambda: os.environ.get("NAGARE_URL_SENHAS", ""))
    #: The Nagare tools installed beside this one (NGK-251): ``ci=/nagare/ci/,decisions=/nagare/decisions/``.
    suite: str = field(default_factory=lambda: os.environ.get("NAGARE_SUITE", ""))

    @property
    def pampufa_enabled(self) -> bool:
        return bool(self.pampufa_url)

    @property
    def pampufa_jwks_url(self) -> str:
        return os.environ.get(
            "NAGARE_PAMPUFA_JWKS_URL", f"{self.pampufa_url}/.well-known/jwks.json"
        )

    # --- demo --------------------------------------------------------------
    demo_password: str = "teste12345"
    demo_login_email: str = "nagare.master@grupo-sr.com.br"
    seed_random_seed: int = 20260816
    #: Seed the demo workspace (eight accounts sharing ``demo_password``) into an empty
    #: database. On by default only in ``dev`` and ``teste``; homologation and production
    #: never get it (platform A-IMP-8) and start with ``nagare criar-admin``.
    demo_seed: bool = field(
        default_factory=lambda: _env_bool(
            "NAGARE_SEMENTE_DEMO",
            os.environ.get("NAGARE_AMBIENTE", "dev") in {"dev", "teste"},
        )
    )

    @property
    def is_dev(self) -> bool:
        """True in development and tests: the only places dev defaults are acceptable."""
        return self.environment in {"dev", "teste"}

    def check_production(self) -> None:
        """Refuse to serve outside dev/teste with a development secret or the demo seed."""
        if self.is_dev:
            return
        if not self.jwt_secret or self.jwt_secret == _DEV_JWT_SECRET:
            raise SystemExit(
                "NAGARE_JWT_SECRET is required outside dev/teste "
                '(python -c "import secrets; print(secrets.token_urlsafe(48))").'
            )
        if self.demo_seed:
            raise SystemExit("NAGARE_SEMENTE_DEMO must be off outside dev/teste.")

    @property
    def cors_origins(self) -> list[str]:
        """Localhost origins allowed to call the API during development."""
        ports = {self.port, 8770, 5173, 3000, 8000}
        origins: list[str] = []
        for p in sorted(ports):
            origins.append(f"http://127.0.0.1:{p}")
            origins.append(f"http://localhost:{p}")
        return origins

    def ensure_dirs(self) -> None:
        """Create the directories the app writes to (the SQLite folder, in the demo)."""
        if self.database_url.startswith("sqlite"):
            Path(self.database_url.split("///", 1)[-1]).parent.mkdir(parents=True, exist_ok=True)


settings = Settings()


def get_settings() -> Settings:
    """Return the process-wide settings object."""
    return settings


# ---------------------------------------------------------------------------
# Plans (SPEC §3)
# ---------------------------------------------------------------------------

PLANS: list[dict[str, Any]] = [
    {
        "slug": "free",
        "name": "Free",
        "tier_order": 0,
        "price_month": 0.0,
        "price_year": 0.0,
        "currency": "USD",
        "description": "One board, the essentials of visualisation and WIP limits.",
    },
    {
        "slug": "team",
        "name": "Team",
        "tier_order": 1,
        "price_month": 12.0,
        "price_year": 120.0,
        "currency": "USD",
        "description": "Unified flow, sealed-envelope demand, group and flow WIP, API access.",
    },
    {
        "slug": "business",
        "name": "Business",
        "tier_order": 2,
        "price_month": 29.0,
        "price_year": 290.0,
        "currency": "USD",
        "description": "Advanced flow analytics, Monte Carlo forecasting, KMM dashboard, simulator.",
    },
    {
        "slug": "enterprise",
        "name": "Enterprise",
        "tier_order": 3,
        "price_month": 79.0,
        "price_year": 790.0,
        "currency": "USD",
        "description": (
            "Everything in Business plus portfolio roll-up, cross-team dependencies, security "
            "findings as demand with fix SLAs, and a tamper-evident change trail for audit."
        ),
    },
]

#: Descriptions this code once shipped, by plan slug. ``nagare migrar`` replaces a stored
#: description that still equals one of these with the current one, and leaves any
#: description an operator wrote by hand alone (NGK-119: the Enterprise plan stopped
#: advertising SSO-ready RBAC and support SLAs, which it never delivered).
PLAN_DESCRIPTIONS_RETIRED: dict[str, frozenset[str]] = {
    "enterprise": frozenset(
        {"Everything in Business plus portfolio roll-up, SSO-ready RBAC and support SLAs."}
    ),
}

PLAN_TIERS: dict[str, int] = {p["slug"]: int(p["tier_order"]) for p in PLANS}

# ---------------------------------------------------------------------------
# Feature flags (SPEC §3)
# ---------------------------------------------------------------------------

FEATURE_FLAGS: list[dict[str, Any]] = [
    {
        "key": "upstream_board",
        "name": "Upstream board",
        "description": "Visualise the discovery half of the value stream before the commitment point.",
        "min_plan": "free",
        "category": "board",
    },
    {
        "key": "downstream_board",
        "name": "Downstream board",
        "description": "Visualise the delivery half of the value stream after the commitment point.",
        "min_plan": "free",
        "category": "board",
    },
    {
        "key": "unified_flow",
        "name": "Unified end-to-end view",
        "description": "Show upstream and downstream as one continuous flow with the commitment rail.",
        "min_plan": "team",
        "category": "board",
    },
    {
        "key": "wip_column",
        "name": "Per-column WIP limits",
        "description": "Minimum and maximum work-in-progress limits on individual columns.",
        "min_plan": "free",
        "category": "wip",
    },
    {
        "key": "wip_group",
        "name": "Per-group WIP limits",
        "description": "WIP limits spanning a group of columns, e.g. all of Discovery.",
        "min_plan": "team",
        "category": "wip",
    },
    {
        "key": "wip_flow",
        "name": "Whole-flow WIP limits",
        "description": "A single limit across the entire committed flow.",
        "min_plan": "team",
        "category": "wip",
    },
    {
        "key": "envelope",
        "name": "Sealed-envelope demands",
        "description": "Capture demand without revealing detail until it is deliberately opened.",
        "min_plan": "team",
        "category": "work",
    },
    {
        "key": "service_classes",
        "name": "Classes of service",
        "description": "Expedite, standard, fixed date and intangible policies per card.",
        "min_plan": "free",
        "category": "work",
    },
    {
        "key": "custom_fields",
        "name": "Custom card fields",
        "description": "Arbitrary structured fields stored per card.",
        "min_plan": "team",
        "category": "work",
    },
    {
        "key": "card_history",
        "name": "Movement history & audit",
        "description": "Full per-card movement log and field-level audit trail.",
        "min_plan": "free",
        "category": "work",
    },
    {
        "key": "metrics_basic",
        "name": "Lead time, throughput, WIP",
        "description": "The three foundational flow metrics.",
        "min_plan": "free",
        "category": "metrics",
    },
    {
        "key": "metrics_advanced",
        "name": "CFD, flow efficiency, aging, SLE",
        "description": "Cumulative flow, wait/touch split, aging WIP and service level expectations.",
        "min_plan": "business",
        "category": "metrics",
    },
    {
        "key": "monte_carlo",
        "name": "Probabilistic forecasting",
        "description": "Monte Carlo 'when will it be done' and 'how many by' forecasts.",
        "min_plan": "business",
        "category": "forecasting",
    },
    {
        "key": "kmm_dashboard",
        "name": "Kanban Maturity Model dashboard",
        "description": "ML0-ML6 readiness derived from the metrics you can actually produce.",
        "min_plan": "business",
        "category": "metrics",
    },
    {
        "key": "simulator",
        "name": "Simulator boards",
        "description": "Isolated boards for synthetic demand, WIP experiments and replays.",
        "min_plan": "business",
        "category": "forecasting",
    },
    {
        "key": "api_access",
        "name": "REST API tokens",
        "description": "Programmatic access for the system identity.",
        "min_plan": "team",
        "category": "integration",
    },
    {
        "key": "mcp_server",
        "name": "MCP integration",
        "description": "Expose boards and metrics to AI agents over the Model Context Protocol.",
        "min_plan": "business",
        "category": "integration",
    },
    {
        "key": "rbac_advanced",
        "name": "Full role matrix",
        "description": "The complete six-role permission matrix instead of admin/member.",
        "min_plan": "business",
        "category": "administration",
    },
    {
        "key": "multi_project",
        "name": "Multiple projects",
        "description": "Group demand into projects and roll metrics up per project.",
        "min_plan": "free",
        "category": "work",
    },
    {
        "key": "reports",
        "name": "Reports",
        "description": "Period reports compared with the previous period: print, spreadsheet, issue and schedule.",
        "min_plan": "business",
        "category": "metrics",
    },
    {
        "key": "reports_portfolio",
        "name": "Portfolio report",
        "description": "Every product the person opens, side by side, in one report.",
        "min_plan": "enterprise",
        "category": "metrics",
    },
    # NGK-149 (PF1-PF15, 28/12/2026): the project walks through phases, and the list of what
    # waits for a person. Enterprise, sold to Business as the add-on of PR6. Born off: the
    # master (here) or an administrator (``PUT /portfolio/enabled``) switches it on. Only the
    # standalone Nagare has it (PF9): ``standalone_only`` keeps it off in every product.
    {
        "key": "project_portfolio",
        "name": "Project portfolio",
        "description": "The projects themselves walk through phases (idea, validation, building, live, evolution, closed), with a limit per phase, the history of each change and its real dates; closing waits for the cards in progress. One list with everything that waits for a person, across the boards.",
        "min_plan": "enterprise",
        "category": "work",
        "addon": "portfolio_dependencies",
        "default_enabled": False,
        "off_in_products": True,
        "standalone_only": True,
    },
    # NGK-201 and 202 (EC6, EC12, EC13 of 18/12/2026). ``addon`` names the add-on that sells
    # the flag below its plan (PR6): the plans showcase (NGK-173) reads it when add-ons exist.
    {
        "key": "impact_report",
        "name": "Impact report",
        "description": "The numbers of a case study for any boards and period: SLE met, customer and system lead time, where work waits, throughput before and after a change, WIP age and failure demand, from deliveries with trustworthy dates only.",
        "min_plan": "business",
        "category": "metrics",
        "addon": "reports",
    },
    {
        "key": "impact_cases",
        "name": "Public case page",
        "description": "Administrators publish an impact report as a case study, with text and a quote; the numbers freeze on publishing and no card or person name ever leaves; served on a public page without sign-in.",
        "min_plan": "business",
        "category": "metrics",
        "addon": "reports",
        "default_enabled": False,
    },
    # NGK-150 (UP9, 18/12/2026): cost of delay (CD3), the triage panel and discard with a
    # reason. Business, on in the standalone Nagare and, since PPLAT-568 (24/12/2026), in the
    # Pampufa products, where cancelling a card works even with the flag off.
    {
        "key": "cost_of_delay",
        "name": "Cost of delay and discard",
        "description": "Cost of delay on the upstream options, ranked by CD3 (cost of delay ÷ duration) on the board and in a triage panel, and discard with a reason, with the discard and abort rates in the metrics.",
        "min_plan": "business",
        "category": "metrics",
    },
    # NGK-151 (SP5, 19/12/2026): the projects' forecast health. Business, like the Monte
    # Carlo (PR9), sold to Team as the "Metrics and forecast" add-on (PR6). On in the
    # standalone Nagare, off in the Pampufa products (Paulo, 19/12/2026); each project with a
    # target date is born on, and its owner or an administrator switches it off.
    {
        "key": "forecast_health",
        "name": "Project forecast health",
        "description": "Every night, a Monte Carlo of each project with a target date: the chance that all its open cards are done by then, from the last 12 weeks of its boards' throughput. A small green, yellow or red badge on the project and the bell when it turns red.",
        "min_plan": "business",
        "category": "forecasting",
        "addon": "metrics_forecast",
        "off_in_products": True,
    },
    # NGK-159 (PE5, 18/12/2026): explicit policies per column. Team; the flag only says
    # whether the plan offers it: each board is born with its switch off (PS1).
    {
        "key": "explicit_policies",
        "name": "Explicit policies per column",
        "description": "Up to five exit criteria per column, shown behind a discreet ⓘ on the column header and ticked in the move confirmation, without blocking; leaving a column without ticking them all is a policy exception in the card's history and in REP-13. Each board switches it on.",
        "min_plan": "team",
        "category": "board",
    },
    # NGK-189 and the AI wave (PR7, IA13 and IA17 of 18/12/2026): one flag, Enterprise,
    # sold as the AI add-on to Team and Business when add-ons exist. Born on, but nothing
    # runs without the customer's key; the functions are switched inside the AI settings.
    # Off in every Pampufa product until the product switches it on (IA17).
    {
        "key": "ai",
        "name": "AI with your own key",
        "description": "Claude, OpenAI-compatible or local models with the customer's own key: write and classify cards, find similar ones, summarise, ask the board, weekly summary, blockers' causes, refinement preparation and flow anomalies. A daily limit per person and monthly caps in dollars and tokens.",
        "min_plan": "enterprise",
        "category": "integration",
        "addon": "ai",
        "off_in_products": True,
    },
    # DevOps (NGK-133, plano DevOps §8): on in the standalone Nagare, off in every Pampufa
    # product until someone switches it on there (DV11, ``off_in_products``).
    {
        "key": "devops_events",
        "name": "DevOps events",
        "description": "Events from the delivery tools: integrations, environments, the card's Delivery tab, event rules and the readiness query.",
        "min_plan": "team",
        "category": "devops",
        "off_in_products": True,
    },
    {
        "key": "devops_outbound",
        "name": "Outbound webhooks",
        "description": "The Nagare's own events to pipelines and team chats (CloudEvents, Slack, Teams, Google Chat).",
        "min_plan": "team",
        "category": "devops",
        "off_in_products": True,
    },
    # F2 (NGK-134, DV22 of 07/12/2026).
    {
        "key": "devops_dev_feedback",
        "name": "Where the developer waits",
        "description": "CI time on the card, the card's SLE and class inside the PR, and red pipelines, unreviewed PRs and pending approvals turned into blockers.",
        "min_plan": "team",
        "category": "devops",
        "off_in_products": True,
    },
    {
        "key": "devops_unlinked_work",
        "name": "Work without a card",
        "description": "PRs, branches and deploys without a card key: the No card box, the share of work with a card and the real WIP.",
        "min_plan": "business",
        "category": "devops",
        "off_in_products": True,
    },
    {
        "key": "devops_dependencies",
        "name": "Dependencies between teams",
        "description": "A card depends on a PR or deploy of another repository or on a card of another board, blocked until it is done; the dependency map in the Portfolio.",
        "min_plan": "enterprise",
        "category": "devops",
        "off_in_products": True,
    },
    # F3 (NGK-135): delivery and DORA (DVO-09 to 13, REP-16); deploy is not release (DVO-11)
    # in Business too (DV22).
    {
        "key": "devops_delivery_metrics",
        "name": "Delivery and DORA",
        "description": "End-to-end flow from idea to production, the DORA metrics, batch size and release window, release to customers by feature flag, release notes per deploy and the forecast to production; the Delivery and DORA report.",
        "min_plan": "business",
        "category": "devops",
        "off_in_products": True,
    },
    # F4 (NGK-136): failure tied to its cause (DVO-14) and security as demand (DVO-15).
    {
        "key": "devops_failure_demand",
        "name": "Failure tied to its cause",
        "description": "An incident becomes a failure demand card tied to the deploy active in its environment, with that deploy's cards as recent changes to confirm or dismiss; the resolution closes the recovery in the DORA metrics.",
        "min_plan": "business",
        "category": "devops",
        "off_in_products": True,
    },
    {
        "key": "devops_security_demand",
        "name": "Security as demand",
        "description": "A vulnerability becomes a card in the project's Backlog with the class and fix deadline of its severity, once per finding; fixed proposes the delivery; the fix SLA measured like the SLE.",
        "min_plan": "enterprise",
        "category": "devops",
        "off_in_products": True,
    },
    # F5 (NGK-137): the flow's intelligence (DVO-17 to 19), Business (DV10, DV22).
    {
        "key": "devops_ai_agents",
        "name": "AI agents in the flow",
        "description": "Code authors marked as person, AI agent or bot; WIP, lead time and rework of the agents' cards against the people's, and the human review load the agents create. No ranking of people.",
        "min_plan": "business",
        "category": "devops",
        "off_in_products": True,
    },
    {
        "key": "devops_flow_insights",
        "name": "Real flow and flow degradation alert",
        "description": "Process mining over the moves and events: the steps that exist and are not on the board and the columns nobody uses (only suggests). Process behaviour charts (XmR) on weekly throughput, WIP age and arrivals × departures, warning in the bell and on the channel when the flow gets worse.",
        "min_plan": "business",
        "category": "devops",
        "off_in_products": True,
    },
    # NGK-137 (DVO-16): the change trail for audit, Enterprise (DV10).
    {
        "key": "devops_audit_trail",
        "name": "Change trail for audit",
        "description": "Every change from the commits to the incidents (approvals, pipeline, deploy, acceptance) in an append-only ledger chained by hash, read per period or per deploy and exported as CSV, Excel, JSON or print; for master, administrators and the people marked as auditors.",
        "min_plan": "enterprise",
        "category": "devops",
        "off_in_products": True,
    },
]

FLAG_KEYS: tuple[str, ...] = tuple(f["key"] for f in FEATURE_FLAGS)
FLAG_BY_KEY: dict[str, dict[str, Any]] = {f["key"]: f for f in FEATURE_FLAGS}

# Flag categories in the order the admin switchboard should render them.
FLAG_CATEGORIES: tuple[str, ...] = (
    "board",
    "wip",
    "work",
    "metrics",
    "forecasting",
    "integration",
    "devops",
    "administration",
)


def plan_tier(slug: str | None) -> int:
    """Tier order for a plan slug; unknown/None plans are treated as ``free``."""
    if not slug:
        return 0
    return PLAN_TIERS.get(slug, 0)


def flags_for_plan(slug: str) -> list[str]:
    """Flag keys unlocked by a plan slug (its own tier and everything below)."""
    tier = plan_tier(slug)
    return [f["key"] for f in FEATURE_FLAGS if plan_tier(f["min_plan"]) <= tier]


# ---------------------------------------------------------------------------
# Role catalogue (SPEC §4) — consumed by deps.require_roles and GET /users/roles
# ---------------------------------------------------------------------------

ROLES: tuple[str, ...] = (
    "master",
    "administrator",
    "editor",
    "viewer",
    "simulator",
    "system",
)

#: capability -> roles that hold it. Mirrors the matrix in SPEC §4 exactly.
ROLE_CAPABILITIES: dict[str, tuple[str, ...]] = {
    "manage_plans_flags": ("master",),
    "manage_users": ("master", "administrator"),
    "manage_boards": ("master", "administrator"),
    "manage_cards": ("master", "administrator", "editor", "system"),
    "read_boards_metrics": (
        "master",
        "administrator",
        "editor",
        "viewer",
        "simulator",
        "system",
    ),
    "simulator_boards": ("master", "administrator", "simulator"),
    "api_tokens": ("master", "administrator", "system"),
    #: the Reports area (24/11/2026, R21): seeing and exporting is for whoever reads metrics
    "read_reports": (
        "master",
        "administrator",
        "editor",
        "viewer",
        "simulator",
        "system",
    ),
    #: wave 2 of the Reports (25/11/2026, R21): issuing a frozen copy (and registering a
    #: forecast for REP-09) and creating a client link are for whoever manages boards
    "issue_reports": ("master", "administrator"),
    "share_reports": ("master", "administrator"),
    #: the status page of the standalone Nagare (13/12/2026, NGK-146): seeing it and
    #: recording incidents and maintenance
    "status_page": ("master", "administrator"),
}

ROLE_LABELS: dict[str, str] = {
    "master": "Master",
    "administrator": "Administrator",
    "editor": "Editor",
    "viewer": "Viewer",
    "simulator": "Simulator",
    "system": "System",
}

ROLE_DESCRIPTIONS: dict[str, str] = {
    "master": "Owns the workspace: billing plan, feature flags, users and every board.",
    "administrator": "Runs the workspace day to day: users, boards, columns, policies and cards.",
    "editor": "Works the board: creates, edits and moves cards.",
    "viewer": "Read-only access to boards and metrics.",
    "simulator": "Read-only on operational boards, full control of simulator boards.",
    "system": "Non-human integration identity for the REST API and MCP server. Cannot sign in to the UI.",
}

#: Roles that may never obtain a token through the interactive login endpoint.
NON_INTERACTIVE_ROLES: frozenset[str] = frozenset({"system"})

# Enumerations shared with schemas.py / schema.sql so validation stays in sync.
BOARD_KINDS: tuple[str, ...] = ("operational", "simulator")
COLUMN_SEGMENTS: tuple[str, ...] = ("upstream", "downstream")
COLUMN_KINDS: tuple[str, ...] = ("envelope", "queue", "activity", "done")
PROJECT_STATUSES: tuple[str, ...] = (
    "discovery",
    "active",
    "on_hold",
    "done",
    "cancelled",
)
SERVICE_CLASSES: tuple[str, ...] = ("expedite", "standard", "fixed_date", "intangible")
DEMAND_TYPES: tuple[str, ...] = ("value", "failure", "maintenance")
#: The card types a product uses while it has no list of its own (``card_types``): the
#: software ones, labelled by the screens (PPLAT-312, 12/11/2026).
VALUE_AREAS: tuple[str, ...] = ("feature", "defect", "risk", "debt", "compliance")
#: The legal products' first list (Sarah, 05/11/2026), seeded by ``ng_0007``; editable.
LEGAL_CARD_TYPES: tuple[tuple[str, str], ...] = (
    ("prazo", "Prazo"),
    ("peticao", "Petição"),
    ("audiencia", "Audiência"),
    ("diligencia", "Diligência"),
    ("administrativo", "Administrativo"),
)
LEGAL_PRODUCTS: tuple[str, ...] = ("sr-adv", "sr-gj")
ENVELOPE_STATES: tuple[str, ...] = ("sealed", "opened")
CARD_SIZES: tuple[str, ...] = ("xs", "s", "m", "l", "xl")
MOVEMENT_SOURCES: tuple[str, ...] = ("ui", "api", "mcp", "seed", "simulation")
EVENT_TYPES: tuple[str, ...] = (
    "created",
    "moved",
    "updated",
    "blocked",
    "unblocked",
    "opened_envelope",
    "archived",
    "commented",
    "task_added",
    "task_completed",
)
WIP_STATES: tuple[str, ...] = ("under", "ok", "at_limit", "over")
#: DV5 (NGK-132, 06/12/2026): what a move over a WIP limit does. ``signal`` passes and signals
#: it (the default); ``block`` refuses it with 409 ``wip_limit_exceeded`` (the expedite passes a
#: full column), the behaviour before DV4.
WIP_POLICIES: tuple[str, ...] = ("signal", "block")
DEFAULT_WIP_POLICY = "signal"
#: DV6 (NGK-132, 06/12/2026): why a card was sent back, the fixed list the Paulo chose (the
#: screens translate the key). NGK-140 keeps the idea of a list per product, to evaluate.
REWORK_CATEGORIES: tuple[str, ...] = (
    "defect",
    "acceptance_not_met",
    "requirement_changed",
    "technical_impediment",
    "other",
)
SIMULATION_KINDS: tuple[str, ...] = (
    "monte_carlo_when",
    "monte_carlo_how_many",
    "wip_experiment",
    "class_of_service_mix",
    "replay",
)
