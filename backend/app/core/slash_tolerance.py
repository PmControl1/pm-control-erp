"""Answer an API path under either spelling of its trailing slash.

AUD-076. The app runs with ``redirect_slashes=False``: Starlette's redirect is
a 307 to an absolute URL, which behind the reverse proxy can come back as
``http://`` and which browsers follow without the Authorization header on a
cross-origin call. With it off, ``/api/v1/projects`` was a 404 while
``/api/v1/projects/`` answered, and a dozen modules registered both spellings
by hand to cope.

This keeps the redirect off and serves the other spelling in place instead.
It runs only where routing found nothing (the router's ``default``), so a
request that matches pays nothing. A path that matches with another method
is the router's 405, not ours. Only ``/api/`` paths: everything else is the
single-page app's.
"""

from __future__ import annotations

from typing import Any

from fastapi import FastAPI
from starlette.routing import Match
from starlette.types import Receive, Scope, Send


def _other_spelling(path: str) -> str:
    return path[:-1] if path.endswith("/") else path + "/"


def serve_either_slash(app: FastAPI) -> None:
    """Install the fallback on ``app.router``; routes added later are covered."""
    router = app.router
    fallback = router.default

    async def default(scope: Scope, receive: Receive, send: Send) -> None:
        path = scope.get("path", "")
        if scope.get("type") == "http" and path.startswith("/api/") and path.rstrip("/") != "/api":
            other: dict[str, Any] = dict(scope)
            other["path"] = _other_spelling(path)
            if "raw_path" in other and isinstance(other["raw_path"], bytes | bytearray):
                raw = bytes(other["raw_path"])
                other["raw_path"] = raw[:-1] if raw.endswith(b"/") else raw + b"/"
            for route in router.routes:
                match, child_scope = route.matches(other)
                if match is Match.FULL:
                    other["route"] = route
                    other.update(child_scope)
                    await route.handle(other, receive, send)
                    return
        await fallback(scope, receive, send)

    router.default = default  # type: ignore[method-assign]
