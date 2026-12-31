"""Publishing workbench API package: drafts, platform accounts and publication records.

Routes are split by domain while keeping the legacy module-level names
(``router``, ``_get_adapter_or_404``, ``MAX_MEDIA_BYTES``) available for callers
and tests.
"""

from __future__ import annotations

from fastapi import APIRouter

from app.publishing import automation_images, cnblogs

from . import assist, distribution, drafts, media, operations, platforms, publications, templates
from .common import MAX_MEDIA_BYTES
from .common import _real_get_adapter_or_404 as _get_adapter_or_404
from .schemas import *  # noqa: F403

router = APIRouter(prefix="/api/publishing", tags=["publishing"])
for _module in (platforms, assist, operations, distribution, templates, drafts, media, publications):
    router.include_router(_module.router)

__all__ = ["router", "MAX_MEDIA_BYTES", "_get_adapter_or_404", "automation_images", "cnblogs"]
