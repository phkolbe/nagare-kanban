"""The report catalogue (NGK-122, 30/11/2026): the templates of waves 1 and 2
(:mod:`.modelos`) and the wave 4 extras (:mod:`.extras`), in the order the screen lists them.

The routes and the schedules read the catalogue only from here.
"""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

from ..errors import BadRequest, Forbidden
from .entrega import DELIVERY_TEMPLATES
from .extras import EXTRAS
from .modelos import BASE_TEMPLATES, Template

__all__ = [
    "ADMIN_ROLES",
    "TEMPLATES",
    "can_read",
    "check_issuable",
    "check_reader",
    "template_or_400",
]

#: The roles that manage the workspace (``CurrentUser.is_admin``).
ADMIN_ROLES = frozenset({"master", "administrator"})

TEMPLATES: dict[str, Template] = {
    **BASE_TEMPLATES,
    **{t.id: t for t in EXTRAS},
    # NGK-135 (F3 DevOps): REP-16 Delivery and DORA.
    **{t.id: t for t in DELIVERY_TEMPLATES},
}


def template_or_400(template_id: str) -> Template:
    template = TEMPLATES.get(template_id)
    if template is None:
        raise BadRequest(
            "Unknown report.", code="report_unknown", details={"template": template_id}
        )
    return template


def can_read(template: Template, user: Mapping[str, Any]) -> bool:
    """Whether the person's role opens this template (REP-15 is for admins only, R16)."""
    return not template.admin_only or user.get("role") in ADMIN_ROLES


def check_reader(template: Template, user: Mapping[str, Any]) -> None:
    if not can_read(template, user):
        raise Forbidden(
            "Only whoever manages the workspace reads this report.",
            code="report_admin_only",
            details={"template": template.id},
        )


def check_issuable(template: Template) -> None:
    """The free card list (REP-07) is read live only: never issued nor scheduled."""
    if not template.issuable:
        raise BadRequest(
            "This report is read live only; it cannot be issued or scheduled.",
            code="report_not_issuable",
            details={"template": template.id},
        )
