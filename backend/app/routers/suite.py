"""The Nagare suite (NGK-251) — the routes. The rules live in :mod:`..suite`.

* ``GET /suite`` — the tools this person can go to, for the switcher in every tool's corner;
* ``GET /suite/integrations`` — every tool, installed or not, on or off (Admin › Integrações);
* ``PUT /suite/integrations/{id}`` — ``{enabled}``: one tool on or off. The CI is refused here:
  it is switched through its own API, which keeps the access it needs.
"""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends
from pydantic import BaseModel, ConfigDict
from sqlalchemy.ext.asyncio import AsyncSession

from .. import suite
from ..db import utcnow
from ..deps import CurrentUser, get_current_user, get_session, require_roles
from ..errors import ApiError, BadRequest, Conflict
from ..models import PRODUCT_STANDALONE, ProductSettings
from ..tenancy import current_product

router = APIRouter(tags=["suite"])

_admin = require_roles("master", "administrator")


class SwitchIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    enabled: bool


def _standalone() -> None:
    if current_product() != PRODUCT_STANDALONE:
        raise BadRequest("The suite belongs to the standalone Nagare.", code="standalone_only")


@router.get("/suite", summary="The Nagare tools the caller can go to")
async def get_suite(
    user: CurrentUser = Depends(get_current_user), s: AsyncSession = Depends(get_session)
) -> dict[str, Any]:
    return {"items": await suite.tools_for(s, dict(user))}


@router.get("/suite/integrations", summary="The other Nagare tools: installed and switched on")
async def get_integrations(
    _user: CurrentUser = Depends(_admin), s: AsyncSession = Depends(get_session)
) -> dict[str, Any]:
    _standalone()
    return {"items": await suite.integrations(s)}


@router.put("/suite/integrations/{tool_id}", summary="Switch one Nagare tool on or off")
async def put_integration(
    tool_id: str,
    body: SwitchIn,
    _user: CurrentUser = Depends(_admin),
    s: AsyncSession = Depends(get_session),
) -> dict[str, Any]:
    _standalone()
    tool = suite.TOOLS.get(tool_id)
    if tool is None or tool_id not in suite.installed():
        raise ApiError("not_found", "This tool is not installed here.", 404)
    if tool.integration:
        raise Conflict("switched_in_the_tool", "Switch it through the tool's own integration.")
    # Locked: two switches at the same time must not undo each other.
    row = await s.get(ProductSettings, PRODUCT_STANDALONE, with_for_update=True)
    if row is None:
        row = ProductSettings(product_id=PRODUCT_STANDALONE, flags={}, updated_at=utcnow())
        s.add(row)
    off = set(row.suite_off or [])
    row.suite_off = sorted(off - {tool_id} if body.enabled else off | {tool_id})
    row.updated_at = utcnow()
    await s.commit()
    return {"items": await suite.integrations(s)}
