"""Fixtures for the payment-request API suites: one app, three people, a mocked model.

People: an administrator who configures projects, an engineer (editor) who owns
the project and works on it, and an outsider (editor) with no access to it.

The model is never called. ``mock_model`` swaps the reader the pipeline and the
signed-cover check use for one whose transport answers from invented readings,
and counts the calls, so a test can prove a retry made no new reading.
"""

from __future__ import annotations

import json
import re
import uuid
from collections.abc import Callable
from typing import Any

import httpx
import pytest
import pytest_asyncio
from httpx import ASGITransport, AsyncClient
from pydantic import SecretStr

from app.modules.iskania.anthropic_reader import AnthropicReader
from tests.modules.iskania.factories import CLIENT, page

BASE = "/api/v1/iskania"


@pytest.fixture(scope="session", autouse=True)
def private_storage(tmp_path_factory):
    """Uploads, page images and outputs go to a temporary directory, never the checkout."""
    import os

    from app.core.storage import reset_storage_backend_cache

    previous = os.environ.get("OE_DATA_DIR")
    os.environ["OE_DATA_DIR"] = str(tmp_path_factory.mktemp("iskania-data"))
    reset_storage_backend_cache()
    yield
    if previous is None:
        os.environ.pop("OE_DATA_DIR", None)
    else:
        os.environ["OE_DATA_DIR"] = previous
    reset_storage_backend_cache()


@pytest_asyncio.fixture(scope="session")
async def app_instance():
    from app.config import get_settings

    get_settings.cache_clear()
    from app.main import create_app

    app = create_app()
    async with app.router.lifespan_context(app):
        from app.database import Base, engine

        async with engine.begin() as conn:
            await conn.run_sync(Base.metadata.create_all)
        yield app


@pytest_asyncio.fixture(scope="session")
async def client(app_instance):
    transport = ASGITransport(app=app_instance)
    async with AsyncClient(transport=transport, base_url="http://test", timeout=120) as ac:
        yield ac


async def _person(client: AsyncClient, role: str) -> dict[str, str]:
    tag = uuid.uuid4().hex[:8]
    email = f"iskania-{role}-{tag}@test.io"
    password = f"Iskania{tag}9x"
    r = await client.post(
        "/api/v1/users/auth/register", json={"email": email, "password": password, "full_name": f"{role} {tag}"}
    )
    assert r.status_code in (200, 201), r.text
    from sqlalchemy import update

    from app.database import async_session_factory
    from app.modules.users.models import User

    async with async_session_factory() as session:
        await session.execute(update(User).where(User.email == email.lower()).values(role=role, is_active=True))
        await session.commit()
    login = await client.post("/api/v1/users/auth/login", json={"email": email, "password": password})
    token = login.json().get("access_token", "")
    assert token, login.text
    return {"Authorization": f"Bearer {token}"}


@pytest_asyncio.fixture(scope="session")
async def admin(client: AsyncClient) -> dict[str, str]:
    return await _person(client, "admin")


@pytest_asyncio.fixture(scope="session")
async def engineer(client: AsyncClient) -> dict[str, str]:
    return await _person(client, "editor")


@pytest_asyncio.fixture(scope="session")
async def outsider(client: AsyncClient) -> dict[str, str]:
    return await _person(client, "editor")


@pytest.fixture
def settings(app_instance, monkeypatch):
    """The module switched on with a key and real-document processing allowed."""
    from app.config import get_settings

    s = get_settings()
    monkeypatch.setattr(s, "iskania_enabled", True)
    monkeypatch.setattr(s, "iskania_anthropic_api_key", SecretStr("test-key-never-sent"))
    monkeypatch.setattr(s, "iskania_allow_external_processing", True)
    monkeypatch.setattr(s, "iskania_register_mode", "copy")
    return s


def register_template() -> bytes:
    from tests.modules.iskania.test_workbook import _template

    return _template(filled_rows=1, image=False)


REGISTER = {
    "worksheet": "Регистър",
    "header_row": 5,
    "header_fingerprint": {"A": "№ искане", "C": "№ фактура"},
    "first_row": 6,
    "last_row": 12,
    "columns": {
        "request_number": "A",
        "invoice_date": "B",
        "invoice_number": "C",
        "client": "D",
        "supplier": "G",
        "budget_article": "I",
        "payment_type": "K",
        "advance": "N",
        "guarantee": "O",
        "work_amount": "X",
    },
    "formula_columns": ["J", "M", "Q", "S"],
    "signs": {"advance": -1, "guarantee": -1},
}

PROFILE = {
    "display_name": "Обект Пример",
    "clients": [{"name": "Възложител Пример АД", "eik": CLIENT}],
    "subprojects": ["Секция А"],
    "manager": "Ръководител Пример",
    "requesters": ["инж. Пример"],
    "default_requester": "инж. Пример",
    "approvers": [
        {"role": "prepared", "name": "Пример Едно", "title": "инженер"},
        {"role": "approved", "name": "Пример Две", "title": "управител"},
    ],
    "budget_codes": [{"code": "02-100", "activity": "Груб строеж"}],
    "payment_types": [{"code": "СМР", "label": "Строително-монтажни работи"}],
    "register": REGISTER,
}


async def configure_project(
    client: AsyncClient, admin: dict[str, str], project_id: str, *, enable: bool = True
) -> dict[str, Any]:
    r = await client.put(f"{BASE}/projects/{project_id}/settings", json={"config": PROFILE}, headers=admin)
    assert r.status_code == 200, r.text
    r = await client.post(
        f"{BASE}/projects/{project_id}/template",
        files={"file": ("register.xlsx", register_template(), "application/octet-stream")},
        headers=admin,
    )
    assert r.status_code == 200, r.text
    r = await client.post(f"{BASE}/projects/{project_id}/sample", headers=admin)
    assert r.status_code == 200, r.text
    assert r.json()["workbook"] is True, r.json()
    r = await client.post(
        f"{BASE}/projects/{project_id}/verify",
        json={"note": "ok", "excel_checked": True, "mapping_verified": True},
        headers=admin,
    )
    assert r.status_code == 200, r.text
    if enable:
        r = await client.post(f"{BASE}/projects/{project_id}/enable", json={"enabled": True}, headers=admin)
        assert r.status_code == 200, r.text
    return r.json()


@pytest_asyncio.fixture
async def project(client: AsyncClient, engineer: dict[str, str]) -> str:
    r = await client.post(
        "/api/v1/projects/", json={"name": f"Iskania {uuid.uuid4().hex[:6]}", "description": "suite"}, headers=engineer
    )
    assert r.status_code in (200, 201), r.text
    return r.json()["id"]


# ── The mocked model ─────────────────────────────────────────────────────────


def invoice_reading(pid: str, number: str, **kw: Any) -> dict[str, Any]:
    data = dict(
        doc_number=number,
        issue_date="2026-03-05",
        refers_to_numbers=["7"],
        tax_base="10 000,00",
        vat="2 000,00",
        gross="12 000,00",
        description="Извършени СМР",
    )
    data.update(kw)
    return page(pid, "invoice", **data).model_dump()


def protocol_reading(pid: str, number: str = "7", **kw: Any) -> dict[str, Any]:
    return page(pid, "protocol", doc_number=number, **kw).model_dump()


def money_b(value: str, pid: str = "f1p1") -> dict[str, str]:
    return {
        "value": value,
        "presence": "present" if value else "absent",
        "page_id": pid if value else "",
        "location": "",
    }


def reading_b_answer(**overrides: Any) -> dict[str, Any]:
    data = {
        "currency": "EUR",
        "vat_rate": "20",
        "work_gross": money_b("12 500,00", "f2p1"),
        "discount": money_b(""),
        "work_amount": money_b("12 500,00", "f2p1"),
        "advance_applied": money_b("2 500,00"),
        "tax_base": money_b("10 000,00"),
        "vat": money_b("2 000,00"),
        "invoice_gross": money_b("12 000,00"),
        "retention": money_b("500,00", "f2p1"),
        "explicit_payable": money_b(""),
        "other_adjustments": [],
        "retention_already_deducted_in_gross": False,
        "discount_already_in_work_amount": False,
        "corrected_versions_counted_once": True,
        "concerns": [],
    }
    data.update(overrides)
    return data


class MockModel:
    def __init__(self) -> None:
        self.read_a: dict[str, dict[str, Any]] = {}
        self.read_b: dict[str, Any] = reading_b_answer()
        self.signed: dict[str, Any] | None = None
        self.calls: list[str] = []
        self.fail_with: int | None = None

    def handler(self, request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content)
        schema = body["output_config"]["format"]["schema"]
        texts = [c["text"] for c in body["messages"][0]["content"] if c["type"] == "text"]
        if self.fail_with:
            self.calls.append("error")
            return httpx.Response(self.fail_with, json={"error": {"message": "mock"}})
        if "pages" in schema["properties"]:
            self.calls.append("read_a")
            ids = re.search(r"Page ids in order: ([^.]*)\.", texts[0]).group(1).split(", ")  # type: ignore[union-attr]
            out = {"pages": [self.read_a.get(pid) or page(pid, "unknown").model_dump() for pid in ids]}
        elif "is_payment_request_cover" in schema["properties"]:
            self.calls.append("signed")
            out = self.signed or {}
        else:
            self.calls.append("read_b")
            out = self.read_b
        return httpx.Response(
            200,
            json={
                "model": body["model"],
                "stop_reason": "end_turn",
                "content": [{"type": "text", "text": json.dumps(out)}],
                "usage": {"input_tokens": 1000, "output_tokens": 200},
            },
        )

    def reader(self, *_: Any, **__: Any) -> AnthropicReader:
        async def no_sleep(_: float) -> None:
            return None

        return AnthropicReader(
            api_key="mock", model="claude-opus-5-5", transport=httpx.MockTransport(self.handler), sleep=no_sleep
        )


@pytest.fixture
def mock_model(monkeypatch, settings) -> MockModel:
    model = MockModel()
    import app.modules.iskania.pipeline as pipeline
    import app.modules.iskania.service as service

    monkeypatch.setattr(pipeline, "reader_from_settings", model.reader)
    monkeypatch.setattr(service, "reader_from_settings", model.reader)
    return model


async def wait_for_batch(
    client: AsyncClient, headers: dict[str, str], batch_id: str, until: Callable[[dict], bool] | None = None
) -> dict:
    from app.modules.iskania import jobs

    for _ in range(100):
        await jobs.wait_idle(timeout=10)
        r = await client.get(f"{BASE}/batches/{batch_id}", headers=headers)
        assert r.status_code == 200, r.text
        data = r.json()
        if (until or (lambda d: d["status"] in ("review", "failed")))(data):
            return data
    raise AssertionError(f"batch did not settle: {data['status']} {data['stage']}")
