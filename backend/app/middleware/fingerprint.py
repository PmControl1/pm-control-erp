# OpenConstructionERP - DataDrivenConstruction (DDC)
# CWICR Cost Database Engine · CAD2DATA Pipeline
# Copyright (c) 2026 Artem Boiko / DataDrivenConstruction
# AGPL-3.0 License · DDC-CWICR-OE-2026
# Modified 2026 for PM Project Management: responses name this product only.
"""Product header middleware.

Every response says which product served it, in ``X-Powered-By``. Upstream's
origin, author and licence headers (``X-DDC-*``) and the development-only
build hash and ``Server-Timing`` signature are no longer sent: they named the
upstream project and its author's mailbox on every response of this
distribution. Upstream's copyright stays in the source files, where the
licence keeps it.
"""

from starlette.middleware.base import BaseHTTPMiddleware
from starlette.requests import Request
from starlette.responses import Response

from app.config import get_settings


class DDCFingerprintMiddleware(BaseHTTPMiddleware):
    """Adds the product header to all responses.

    The class keeps its name so the registration in ``app.main`` and any
    deployment that refers to it stay valid.
    """

    def __init__(self, app) -> None:  # noqa: ANN001
        super().__init__(app)
        product = "PM Project Management"
        try:
            name = get_settings().app_name
            # Header values must be ASCII; a renamed product in another script
            # keeps the default rather than breaking every response.
            if name and name.isascii():
                product = name
        except Exception:
            # Settings may not be available during very early import chains
            # (tests, shell scripts).
            pass
        self._product = product

    async def dispatch(self, request: Request, call_next) -> Response:
        response = await call_next(request)
        response.headers["X-Powered-By"] = self._product
        return response
