"""AUD-081: with ``REGISTRATION_MODE=closed`` the sign-in page still said "Create account".

The link led to a form the server answers with 403. The public first-run status
now says whether a self-registration can succeed, mirroring the register gate:
``closed`` refuses everyone except the first user of a fresh install, who
bootstraps the admin; every other mode accepts the request.
"""

from __future__ import annotations

import httpx
import pytest

from app.config import get_settings
from app.main import create_app
from app.modules.users.service import _registration_open


@pytest.mark.parametrize(
    ("mode", "fresh", "expected"),
    [
        ("closed", False, False),
        ("closed", True, True),
        ("open", False, True),
        ("email-verify", False, True),
        ("admin-approve", False, True),
    ],
)
def test_registration_is_open_exactly_when_register_would_accept(
    mode: str, fresh: bool, expected: bool, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(get_settings(), "registration_mode", mode)
    assert _registration_open(fresh_install=fresh) is expected


@pytest.mark.asyncio
@pytest.mark.parametrize(("mode", "expected"), [("closed", False), ("admin-approve", True)])
async def test_the_first_run_status_reports_it(mode: str, expected: bool, monkeypatch: pytest.MonkeyPatch) -> None:
    from app.modules.users import service as users_service

    monkeypatch.setattr(get_settings(), "registration_mode", mode)

    async def _has_users(_self: object) -> bool:
        return True  # an install that already has its first user

    monkeypatch.setattr(users_service.UserRepository, "has_real_active_user", _has_users)
    transport = httpx.ASGITransport(app=create_app())
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
        body = (await client.get("/api/v1/auth/first-run/")).json()
    assert body["registration_open"] is expected
