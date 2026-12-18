"""The Admin's "MCP remoto" (NGK-188): the switch, the address to paste and the accesses.

* ``GET /mcp-remote`` — whether it is on, the flag, the address of the MCP and the
  authorizations given (application, person, when, last use);
* ``PUT /mcp-remote`` — ``{enabled}``: the switch (born off, IA16);
* ``DELETE /mcp-remote/grants/{id}`` — revoke one authorization at once.

Master and administrators of the standalone Nagare only: a Pampufa product has no remote MCP.
"""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends
from pydantic import BaseModel, ConfigDict
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from ..db import utcnow
from ..deps import CurrentUser, get_session, is_flag_effective, require_roles
from ..errors import ApiError, BadRequest
from ..mcp_remote import FLAG, mcp_url
from ..models import PRODUCT_STANDALONE, OAuthClient, OAuthGrant, ProductSettings, User
from ..tenancy import current_product

router = APIRouter(tags=["mcp"])

_admin = require_roles("master", "administrator")


class RemoteIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    enabled: bool


def _standalone() -> None:
    if current_product() != PRODUCT_STANDALONE:
        raise BadRequest("The remote MCP belongs to the standalone Nagare.", code="standalone_only")


async def _state(s: AsyncSession) -> dict[str, Any]:
    row = await s.get(ProductSettings, PRODUCT_STANDALONE)
    rows = await s.execute(
        select(OAuthGrant, OAuthClient.name, User.name, User.email)
        .join(OAuthClient, OAuthClient.id == OAuthGrant.client_id)
        .join(User, User.id == OAuthGrant.user_id)
        .where(OAuthGrant.refresh_hash.is_not(None))
        .order_by(OAuthGrant.created_at.desc())
    )
    return {
        "enabled": bool(row is not None and row.mcp_remote),
        "flag": await is_flag_effective(s, FLAG),
        "url": mcp_url(),
        "grants": [
            {
                "id": grant.id,
                "client_name": client,
                "user_id": grant.user_id,
                "user_name": name,
                "user_email": email,
                "created_at": grant.created_at,
                "last_used_at": grant.last_used_at,
            }
            for grant, client, name, email in rows.all()
        ],
    }


@router.get("/mcp-remote", summary="The remote MCP: switch, address and accesses")
async def get_remote(
    _user: CurrentUser = Depends(_admin), s: AsyncSession = Depends(get_session)
) -> dict[str, Any]:
    _standalone()
    return await _state(s)


@router.put("/mcp-remote", summary="Switch the remote MCP on or off")
async def put_remote(
    body: RemoteIn,
    _user: CurrentUser = Depends(_admin),
    s: AsyncSession = Depends(get_session),
) -> dict[str, Any]:
    _standalone()
    row = await s.get(ProductSettings, PRODUCT_STANDALONE)
    if row is None:
        row = ProductSettings(product_id=PRODUCT_STANDALONE, flags={}, updated_at=utcnow())
        s.add(row)
    row.mcp_remote = body.enabled
    row.updated_at = utcnow()
    await s.commit()
    return await _state(s)


@router.delete("/mcp-remote/grants/{grant_id}", summary="Revoke an application's access")
async def revoke(
    grant_id: str,
    _user: CurrentUser = Depends(_admin),
    s: AsyncSession = Depends(get_session),
) -> dict[str, Any]:
    _standalone()
    grant = await s.get(OAuthGrant, grant_id)
    if grant is None:
        raise ApiError("not_found", "No such access.", 404)
    await s.delete(grant)
    await s.commit()
    return await _state(s)
