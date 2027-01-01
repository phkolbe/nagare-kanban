"""The Nagare suite, seen from the Kanban (NGK-251): which tools exist here and who opens them.

The suite signs in with the Kanban, so the Kanban is who knows: what is **installed** (the
operator's ``NAGARE_SUITE``), what is **switched on** (the administrator, Admin › Integrações)
and what **this person** may open. Every tool draws its switcher, the top left corner, from the
same answer (``GET /suite``).

The CI is on while its integration is active (created and removed by the CI's own screen, or
through it): one truth, whichever side switches it. The others keep their switch here.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any
from urllib.parse import urlsplit

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from .config import settings
from .models import PRODUCT_STANDALONE, Integration, ProductSettings

KANBAN = "kanban"
#: The suite's own page (NGK-254). It is the front door, not an integration: nothing to switch.
HOME = "home"


@dataclass(frozen=True)
class Tool:
    name: str
    #: who opens it; empty: everyone who signs in with the Nagare's own login
    roles: frozenset[str] = frozenset()
    #: the name of the integration that says whether it is on; empty: the switch kept here
    integration: str = ""


_ADMIN = frozenset({"master", "administrator"})

#: The tools the Kanban knows how to open, in the order they are offered.
TOOLS: dict[str, Tool] = {
    "ci": Tool("CI", _ADMIN, integration="Nagare CI"),
    "decisions": Tool("Decisions"),
    "release": Tool("Release"),
    "passwords": Tool("Senhas", _ADMIN),
}


def _addresses() -> dict[str, str]:
    """What the operator wrote, by tool.

    An address is a path of this same origin (the sign-in is shared there) or an ``https`` one;
    anything else is ignored, for it ends up in a link.
    """
    found: dict[str, str] = {}
    for item in settings.suite.split(","):
        key, _, url = (part.strip() for part in item.partition("="))
        found[key] = url
    if settings.passwords_url:
        found.setdefault("passwords", settings.passwords_url)
    return {key: url for key, url in found.items() if _is_address(url)}


def installed() -> dict[str, str]:
    """``{tool: address}`` of this environment, in the order of :data:`TOOLS`."""
    here = _addresses()
    return {key: here[key] for key in TOOLS if key in here}


def _is_address(url: str) -> bool:
    if "\\" in url:
        return False
    return url.startswith("https://") or (url.startswith("/") and not url.startswith("//"))


async def switched_on(s: AsyncSession) -> dict[str, bool]:
    """Whether each tool the Kanban knows is on."""
    row = await s.get(ProductSettings, PRODUCT_STANDALONE)
    off = set((row.suite_off if row is not None else None) or [])
    names = [tool.integration for tool in TOOLS.values() if tool.integration]
    active = set(
        await s.scalars(
            select(Integration.name).where(
                Integration.product_id == PRODUCT_STANDALONE,
                Integration.name.in_(names),
                Integration.is_active.is_(True),
            )
        )
    )
    return {
        key: tool.integration in active if tool.integration else key not in off
        for key, tool in TOOLS.items()
    }


def _entry(key: str, name: str, url: str) -> dict[str, Any]:
    return {"id": key, "name": name, "url": url, "mark": f"{url}marca.svg" if url else ""}


async def tools_for(s: AsyncSession, user: dict[str, Any]) -> list[dict[str, Any]]:
    """What the switcher offers this person: the suite's page, the Kanban and then the others.
    The Pampufa's sign-in is not accepted by any of them, so it only gets the Kanban."""
    kanban = {
        **_entry(KANBAN, "Kanban", f"{urlsplit(settings.public_url).path.rstrip('/')}/"),
        "mark": "/grupo-sr/_nagare/marca.svg",
    }
    if str(user.get("via") or "local") != "local":
        return [kanban]
    on, role = await switched_on(s), str(user["role"])
    home = _addresses().get(HOME)
    return [
        *([_entry(HOME, "Início", home)] if home else []),
        kanban,
        *(
            _entry(key, TOOLS[key].name, url)
            for key, url in installed().items()
            if on[key] and (not TOOLS[key].roles or role in TOOLS[key].roles)
        ),
    ]


async def integrations(s: AsyncSession) -> list[dict[str, Any]]:
    """Every tool the Kanban knows, for the Admin: installed or not, on or off."""
    here, on = installed(), await switched_on(s)
    return [
        {
            **_entry(key, tool.name, here.get(key, "")),
            "installed": key in here,
            "enabled": key in here and on[key],
            #: switched through the tool itself, which creates and removes its own access
            "linked": bool(tool.integration),
        }
        for key, tool in TOOLS.items()
    ]
