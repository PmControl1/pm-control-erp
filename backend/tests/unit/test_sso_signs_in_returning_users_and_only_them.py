"""SSO lets returning users in, and only the right ones (AUD-040).

- The ``else: raise 403`` hung off the role-sync ``if``, so every returning
  SSO user whose role hadn't changed was refused, and a first-time user with
  auto-creation off fell through to ``None.is_active`` (500).
- An existing local account was linked by email whatever the provider said
  about that email.
- The callback had no PKCE, so a crafted callback link redeemed another
  browser's code (login CSRF), and it trusted whatever endpoints the
  discovery document named.
"""

from __future__ import annotations

import json
import uuid
from collections.abc import AsyncIterator
from types import SimpleNamespace
from typing import Any
from unittest.mock import patch

import httpx
import pytest
import pytest_asyncio
from fastapi import HTTPException
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import get_settings
from app.modules.users import router as users_router
from app.modules.users.models import User
from app.modules.users.service import UserService
from tests._pg import transactional_session

ISSUER = "https://sso.example/realms/pm"
VERIFIER = "v" * 43


@pytest_asyncio.fixture
async def session() -> AsyncIterator[AsyncSession]:
    async with transactional_session() as s:
        yield s


async def _user(session: AsyncSession, *, sub: str | None = None, role: str = "editor") -> User:
    user = User(
        email=f"sso-{uuid.uuid4().hex[:6]}@example.com",
        hashed_password="x",
        full_name="SSO",
        role=role,
        oidc_sub=sub,
        oidc_issuer=ISSUER if sub else None,
    )
    session.add(user)
    await session.flush()
    return user


async def _login(session: AsyncSession, **kwargs: Any) -> Any:
    defaults: dict[str, Any] = {"oidc_issuer": ISSUER, "full_name": "SSO", "auto_create": True}
    return await UserService(session, get_settings()).oidc_login(**{**defaults, **kwargs})


@pytest.mark.asyncio
async def test_a_returning_user_with_an_unchanged_role_signs_in(session: AsyncSession) -> None:
    user = await _user(session, sub="sub-returning")
    tokens = await _login(session, oidc_sub="sub-returning", email=user.email, role_from_groups=None)
    assert tokens.access_token
    tokens = await _login(session, oidc_sub="sub-returning", email=user.email, role_from_groups="editor")
    assert tokens.access_token


@pytest.mark.asyncio
async def test_a_returning_user_gets_the_role_the_groups_now_give(session: AsyncSession) -> None:
    user = await _user(session, sub="sub-promoted", role="viewer")
    await _login(session, oidc_sub="sub-promoted", email=user.email, role_from_groups="manager")
    assert user.role == "manager"


@pytest.mark.asyncio
async def test_no_account_and_no_auto_creation_is_a_403_not_a_500(session: AsyncSession) -> None:
    with pytest.raises(HTTPException) as refused:
        await _login(session, oidc_sub=f"sub-{uuid.uuid4().hex}", email="nobody@example.com", auto_create=False)
    assert refused.value.status_code == 403


@pytest.mark.asyncio
async def test_a_local_account_is_linked_only_by_a_verified_email(session: AsyncSession) -> None:
    local = await _user(session)
    with pytest.raises(HTTPException) as refused:
        await _login(session, oidc_sub="sub-claims-the-email", email=local.email, email_verified=False)
    assert refused.value.status_code == 403
    assert local.oidc_sub is None

    await _login(session, oidc_sub="sub-verified", email=local.email, email_verified=True)
    assert local.oidc_sub == "sub-verified"


# -- the callback ------------------------------------------------------------------


def _provider(issuer: str = ISSUER, seen: dict[str, Any] | None = None) -> httpx.MockTransport:
    def handle(request: httpx.Request) -> httpx.Response:
        if request.url.path.endswith("/.well-known/openid-configuration"):
            return httpx.Response(
                200,
                json={
                    "issuer": issuer,
                    "token_endpoint": f"{ISSUER}/token",
                    "userinfo_endpoint": f"{ISSUER}/userinfo",
                },
            )
        if request.url.path.endswith("/token"):
            if seen is not None:
                seen["token_form"] = dict(httpx.QueryParams(request.content.decode()))
            return httpx.Response(200, json={"access_token": "at"})
        return httpx.Response(200, json={"sub": "sub-cb", "email": "cb@example.com", "email_verified": True})

    return httpx.MockTransport(handle)


async def _callback(body: dict[str, Any], transport: httpx.MockTransport) -> Any:
    settings = SimpleNamespace(
        oidc_enabled=True,
        oidc_issuer_url=ISSUER,
        oidc_client_id="pmpm",
        oidc_client_secret="secret",
        oidc_group_role_map="",
        oidc_auto_create_users=True,
    )

    async def _json() -> dict[str, Any]:
        return body

    real_client = httpx.AsyncClient

    def _client(**kwargs: Any) -> httpx.AsyncClient:
        return real_client(transport=transport, **kwargs)

    service = SimpleNamespace(oidc_login=lambda **kw: _async(kw))
    with patch("app.config.get_settings", return_value=settings), patch.object(httpx, "AsyncClient", new=_client):
        return await users_router.oidc_callback(SimpleNamespace(json=_json), service)  # type: ignore[arg-type]


async def _async(value: Any) -> Any:
    return value


GOOD = {"code": "c", "code_verifier": VERIFIER, "redirect_uri": "https://app.example/auth/oidc/callback"}


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "body",
    [
        {k: v for k, v in GOOD.items() if k != "code_verifier"},
        {**GOOD, "code_verifier": "short"},
        {**GOOD, "redirect_uri": "https://evil.example/steal"},
    ],
)
async def test_the_callback_needs_pkce_and_its_own_redirect(body: dict[str, Any]) -> None:
    with pytest.raises(HTTPException) as refused:
        await _callback(body, _provider())
    assert refused.value.status_code == 400


@pytest.mark.asyncio
async def test_the_discovery_document_must_name_the_configured_issuer() -> None:
    with pytest.raises(HTTPException) as refused:
        await _callback(GOOD, _provider(issuer="https://elsewhere.example"))
    assert refused.value.status_code == 502


@pytest.mark.asyncio
async def test_a_good_callback_forwards_the_verifier_and_the_verified_flag() -> None:
    seen: dict[str, Any] = {}
    login = await _callback(GOOD, _provider(seen=seen))
    assert seen["token_form"]["code_verifier"] == VERIFIER
    assert login["email_verified"] is True and login["oidc_sub"] == "sub-cb"
    json.dumps(login)  # plain values only
