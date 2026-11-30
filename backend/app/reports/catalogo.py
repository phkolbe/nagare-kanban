"""The report catalogue (NGK-122, 30/11/2026): the templates of waves 1 and 2
(:mod:`.modelos`) and the wave 4 extras (:mod:`.extras`), in the order the screen lists them.

The routes and the schedules read the catalogue only from here.
"""

from __future__ import annotations

from ..errors import BadRequest
from .extras import EXTRAS
from .modelos import BASE_TEMPLATES, Template

__all__ = ["TEMPLATES", "template_or_400"]

TEMPLATES: dict[str, Template] = {**BASE_TEMPLATES, **{t.id: t for t in EXTRAS}}


def template_or_400(template_id: str) -> Template:
    template = TEMPLATES.get(template_id)
    if template is None:
        raise BadRequest(
            "Unknown report.", code="report_unknown", details={"template": template_id}
        )
    return template
