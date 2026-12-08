"""AUD-096: token refresh and password reset had no rate limit.

Login answers 429 after its per-minute allowance; /auth/refresh/ and
/auth/reset-password/ answered every call: 40 rapid refreshes got 40 answers.
Both now count per client address and answer 429 with Retry-After.
"""

from __future__ import annotations

from types import SimpleNamespace
from typing import Any

import pytest
from fastapi import HTTPException
from starlette.requests import Request

from app.core.rate_limiter import RateLimiter
from app.modules.users import router as users_router
from app.modules.users.schemas import RefreshRequest, ResetPasswordRequest


def _request(peer: str) -> Request:
    return Request({"type": "http", "method": "POST", "path": "/", "headers": [], "client": (peer, 5000)})


class _Service:
    def __init__(self) -> None:
        self.calls = 0

    async def refresh_tokens(self, token: str) -> Any:
        self.calls += 1
        return SimpleNamespace(access_token="synthetic")

    async def reset_password(self, data: Any) -> Any:
        self.calls += 1
        return SimpleNamespace(message="ok")


@pytest.fixture(autouse=True)
def fresh_buckets(monkeypatch) -> None:
    monkeypatch.setattr(users_router, "refresh_limiter", RateLimiter(max_requests=30, window_seconds=60))
    monkeypatch.setattr(users_router, "login_limiter", RateLimiter(max_requests=10, window_seconds=60))


async def test_rapid_refreshes_are_throttled_per_address() -> None:
    service = _Service()
    body = RefreshRequest(refresh_token="synthetic.refresh.token")
    for _ in range(30):
        await users_router.refresh(body, _request("198.51.100.7"), service=service)

    with pytest.raises(HTTPException) as throttled:
        await users_router.refresh(body, _request("198.51.100.7"), service=service)

    assert throttled.value.status_code == 429
    assert throttled.value.headers == {"Retry-After": "60"}
    assert service.calls == 30, "the throttled call must not reach the token check"
    # Another address has its own allowance.
    await users_router.refresh(body, _request("198.51.100.8"), service=service)


async def test_rapid_reset_attempts_are_throttled_per_address() -> None:
    service = _Service()
    body = ResetPasswordRequest(token="synthetic-reset-token", new_password="Synthetic-pass-123")
    for _ in range(10):
        await users_router.reset_password(body, _request("198.51.100.9"), service=service)

    with pytest.raises(HTTPException) as throttled:
        await users_router.reset_password(body, _request("198.51.100.9"), service=service)

    assert throttled.value.status_code == 429
    assert service.calls == 10
