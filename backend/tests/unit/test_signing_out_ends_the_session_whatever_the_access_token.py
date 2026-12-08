"""AUD-097: signing out left the refresh token alive when the access token had expired.

The client ended its session with ``DELETE /me/sessions/{sid}``, authenticated
by the access token. That token lives an hour; after an idle hour the delete was
refused with 401 and the refresh token went on minting new pairs for the rest
of its thirty days. ``POST /auth/logout/`` takes the refresh token itself.
"""

from __future__ import annotations

import uuid

import pytest
import pytest_asyncio
from fastapi import HTTPException
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import get_settings
from app.modules.users.models import User, UserSession
from app.modules.users.service import UserService
from tests._pg import transactional_session


@pytest_asyncio.fixture
async def session() -> AsyncSession:
    async with transactional_session() as s:
        yield s


async def _user(session: AsyncSession) -> User:
    user = User(
        email=f"signout-{uuid.uuid4().hex[:8]}@example.test",
        hashed_password="synthetic-not-a-hash",
        full_name="Synthetic Person",
        role="editor",
        is_active=True,
    )
    session.add(user)
    await session.flush()
    return user


async def test_the_refresh_token_signs_its_session_out(session) -> None:
    service = UserService(session, get_settings())
    user = await _user(session)
    pair = await service._issue_token_pair(user)
    # Positive control: the refresh token works before the sign-out.
    rotated = await service.refresh_tokens(pair.refresh_token)

    await service.logout(rotated.refresh_token)

    with pytest.raises(HTTPException) as refused:
        await service.refresh_tokens(rotated.refresh_token)
    assert refused.value.status_code == 401
    row = (await session.execute(select(UserSession).where(UserSession.user_id == user.id))).scalar_one()
    assert row.revoked_at is not None


async def test_signing_out_one_session_leaves_the_others(session) -> None:
    service = UserService(session, get_settings())
    user = await _user(session)
    laptop = await service._issue_token_pair(user)
    phone = await service._issue_token_pair(user)

    await service.logout(laptop.refresh_token)

    await service.refresh_tokens(phone.refresh_token)


@pytest.mark.parametrize("token", ["", "not.a.jwt", "a" * 300])
async def test_a_token_that_does_not_verify_changes_nothing_and_says_nothing(session, token: str) -> None:
    service = UserService(session, get_settings())
    user = await _user(session)
    pair = await service._issue_token_pair(user)

    assert await service.logout(token) is None

    await service.refresh_tokens(pair.refresh_token)


async def test_an_access_token_is_not_a_sign_out_credential(session) -> None:
    service = UserService(session, get_settings())
    user = await _user(session)
    pair = await service._issue_token_pair(user)

    await service.logout(pair.access_token)

    await service.refresh_tokens(pair.refresh_token)
