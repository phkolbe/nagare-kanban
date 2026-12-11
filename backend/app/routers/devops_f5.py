"""DevOps integration, F5 "the flow's intelligence" (NGK-137, plano DevOps §6, DVO-17 to 19): HTTP.

The Metrics' **Intelligence** subject (Paulo, 10/12/2026) reads three panels, each with
the Metrics filters (``from``, ``to``, project, class):

- ``GET /boards/{id}/metrics/ai-agents`` (``devops_ai_agents``): who wrote the code (person,
  agent, bot), the agents' cards against the people's and the human review load (DVO-17);
- ``GET /boards/{id}/metrics/real-flow`` (``devops_flow_insights``): the real path against
  the drawn board and what it suggests (DVO-18). It never changes the board;
- ``GET /boards/{id}/metrics/flow-signals`` (``devops_flow_insights``): the process
  behaviour charts of throughput, WIP age and arrivals × departures, and the signals of the
  last whole week, with why (DVO-19). The bell and the channel hear of them from a
  background round (:mod:`..devops.degraded`).

And the product's patterns that mark an author as an agent or a bot (DVO-17), in
Administração › DevOps: ``GET``/``PUT /devops/agent-patterns`` (``DELETE`` goes back to
the Nagare's defaults).
"""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends
from pydantic import BaseModel, Field
from sqlalchemy.ext.asyncio import AsyncSession

from ..deps import CurrentUser, get_session, require_capability, require_flag
from ..devops import agents as patterns
from ..flow import agents as agents_engine
from ..flow import delivery as delivery_engine
from ..flow import process as process_engine
from ..flow import xmr as xmr_engine
from ..tenancy import current_product
from .metrics import _ctx, common_filters

router = APIRouter(tags=["devops"])

AGENTS = agents_engine.FLAG
INSIGHTS = process_engine.FLAG


def _product() -> str:
    product = current_product()
    assert product, "every guard sets the product"
    return product


@router.get(
    "/boards/{id}/metrics/ai-agents",
    summary="AI agents in the flow: authors, agents' cards against people's, review load",
    dependencies=[Depends(require_flag(AGENTS))],
)
async def get_ai_agents(
    id: str,
    filters: dict[str, Any] = Depends(common_filters),
    s: AsyncSession = Depends(get_session),
    user: CurrentUser = Depends(require_capability("read_boards_metrics")),
) -> dict[str, Any]:
    ctx = await _ctx(s, id, filters)
    data = await s.run_sync(lambda session: agents_engine.load(session, ctx))
    return agents_engine.agents(ctx, data)


@router.get(
    "/boards/{id}/metrics/real-flow",
    summary="Real flow against the drawn board: path, column use and suggestions",
    dependencies=[Depends(require_flag(INSIGHTS))],
)
async def get_real_flow(
    id: str,
    filters: dict[str, Any] = Depends(common_filters),
    s: AsyncSession = Depends(get_session),
    user: CurrentUser = Depends(require_capability("read_boards_metrics")),
) -> dict[str, Any]:
    ctx = await _ctx(s, id, filters)
    data = await s.run_sync(lambda session: delivery_engine.load(session, ctx))
    return process_engine.process(ctx, data)


@router.get(
    "/boards/{id}/metrics/flow-signals",
    summary="Flow degradation: XmR charts of throughput, WIP age and arrivals × departures",
    dependencies=[Depends(require_flag(INSIGHTS))],
)
async def get_flow_signals(
    id: str,
    filters: dict[str, Any] = Depends(common_filters),
    s: AsyncSession = Depends(get_session),
    user: CurrentUser = Depends(require_capability("read_boards_metrics")),
) -> dict[str, Any]:
    ctx = await _ctx(s, id, filters)
    return xmr_engine.xmr(ctx)


# ---------------------------------------------------------------------------
# the agent patterns (DVO-17)
# ---------------------------------------------------------------------------


class PatternsIn(BaseModel):
    coauthors: list[str] = Field(default_factory=list, max_length=patterns.MAX_PATTERNS)
    agent_logins: list[str] = Field(default_factory=list, max_length=patterns.MAX_PATTERNS)
    bot_logins: list[str] = Field(default_factory=list, max_length=patterns.MAX_PATTERNS)


def _patterns_out(values: dict[str, list[str]]) -> dict[str, Any]:
    return {
        **values,
        "defaults": patterns.DEFAULT_PATTERNS,
        "is_default": values == patterns.clean(None),
    }


@router.get("/devops/agent-patterns", summary="What marks an author as an AI agent or a bot")
async def get_agent_patterns(
    s: AsyncSession = Depends(get_session),
    _flag: None = Depends(require_flag(AGENTS)),
    _user: CurrentUser = Depends(require_capability("read_boards_metrics")),
) -> dict[str, Any]:
    return _patterns_out(await patterns.load_patterns(s, _product()))


@router.put("/devops/agent-patterns", summary="Set the product's agent and bot patterns")
async def put_agent_patterns(
    payload: PatternsIn,
    s: AsyncSession = Depends(get_session),
    _flag: None = Depends(require_flag(AGENTS)),
    _user: CurrentUser = Depends(require_capability("manage_boards")),
) -> dict[str, Any]:
    values = await patterns.save_patterns(s, _product(), payload.model_dump())
    await s.commit()
    return _patterns_out(values)


@router.delete("/devops/agent-patterns", summary="Back to the Nagare's default patterns")
async def reset_agent_patterns(
    s: AsyncSession = Depends(get_session),
    _flag: None = Depends(require_flag(AGENTS)),
    _user: CurrentUser = Depends(require_capability("manage_boards")),
) -> dict[str, Any]:
    values = await patterns.save_patterns(s, _product(), None)
    await s.commit()
    return _patterns_out(values)
