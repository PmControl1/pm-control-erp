"""Live publication to the official register: revision-checked, explicit, never a second row.

The register store is simulated by a mocked transport holding one file and
its revision, the way the real store answers. The workbook is invented.
"""

from __future__ import annotations

import asyncio
import io
import json
import uuid

import httpx
import pytest
from openpyxl import load_workbook

from app.modules.iskania.publisher import DOWNLOAD_URL, TOKEN_URL, UPLOAD_URL, DropboxPublisher
from tests.modules.iskania.conftest import BASE, PROFILE, REGISTER, configure_project, register_template
from tests.modules.iskania.test_api import _processed_request

PATH = "/Регистри/обект-пример.xlsx"


class FakeStore:
    """One file with a revision; uploads must name the revision they replace."""

    def __init__(self, data: bytes) -> None:
        self.initial = data
        self.files: dict[str, tuple[bytes, str]] = {PATH: (data, "rev1")}
        self.counter = 1
        self.before_upload = None  # a hook to simulate someone saving in between

    def handler(self, request: httpx.Request) -> httpx.Response:
        url = str(request.url)
        if url == TOKEN_URL:
            return httpx.Response(200, json={"access_token": "token"})
        arg = json.loads(request.headers.get("Dropbox-API-Arg", "{}"))
        if url == DOWNLOAD_URL:
            if arg["path"] not in self.files:
                return httpx.Response(409, json={"error_summary": "path/not_found/"})
            data, rev = self.files[arg["path"]]
            return httpx.Response(200, content=data, headers={"Dropbox-API-Result": json.dumps({"rev": rev})})
        if url == UPLOAD_URL:
            if self.before_upload and arg["path"] == PATH:
                hook, self.before_upload = self.before_upload, None
                hook(self)
            mode = arg["mode"]
            current = self.files.get(arg["path"])
            if mode[".tag"] == "add" and current is not None:
                return httpx.Response(409, json={"error_summary": "path/conflict/"})
            if mode[".tag"] == "update" and (current is None or current[1] != mode["update"]):
                return httpx.Response(409, json={"error_summary": "path/conflict/"})
            self.counter += 1
            rev = f"rev{self.counter}"
            self.files[arg["path"]] = (request.content, rev)
            return httpx.Response(200, json={"rev": rev})
        return httpx.Response(404)

    def official(self) -> bytes:
        return self.files[PATH][0]

    def publisher(self, *_a, **_k) -> DropboxPublisher:
        return DropboxPublisher(
            app_key="k", app_secret="s", refresh_token="r", transport=httpx.MockTransport(self.handler)
        )


@pytest.fixture
def live(settings, monkeypatch):
    monkeypatch.setattr(settings, "iskania_register_mode", "live")
    store = FakeStore(register_template())
    import app.modules.iskania.outputs as outputs

    monkeypatch.setattr(outputs, "publisher_from_settings", store.publisher)
    return store


async def _configure_live(client, admin, project) -> None:
    await configure_project(client, admin, project)
    config = {
        **PROFILE,
        "register": {**REGISTER, "live_approved": True, "publish_path": PATH},
        "numbering": {"mode": "erp", "series": "И", "prefix": "", "test_prefix": "ТЕСТ-", "start_at": 41, "width": 0},
    }
    r = await client.put(f"{BASE}/projects/{project}/settings", json={"config": config}, headers=admin)
    assert r.status_code == 200, r.text
    assert (await client.post(f"{BASE}/projects/{project}/sample", headers=admin)).status_code == 200
    r = await client.post(
        f"{BASE}/projects/{project}/verify",
        json={"note": "ok", "excel_checked": True, "mapping_verified": True},
        headers=admin,
    )
    assert r.status_code == 200, r.text


async def _issue(client, engineer, req) -> dict:
    resolutions = [{"id": d["id"], "note": "проверено"} for d in req["blockers"] if d["acknowledgeable"]]
    req = (
        await client.patch(
            f"{BASE}/requests/{req['id']}",
            json={"expected_version": req["row_version"], "resolutions": resolutions},
            headers=engineer,
        )
    ).json()
    r = await client.post(
        f"{BASE}/requests/{req['id']}/confirm",
        json={"expected_version": req["row_version"], "idempotency_key": uuid.uuid4().hex},
        headers=engineer,
    )
    assert r.status_code == 200, r.text
    return r.json()


async def test_publication_waits_for_a_manager_and_writes_against_the_revision_read(
    client, admin, engineer, project, mock_model, live
) -> None:
    await _configure_live(client, admin, project)
    req = await _processed_request(client, engineer, project, mock_model, "0000005001")
    issued = await _issue(client, engineer, req)
    assert issued["number_display"] == "41"
    assert issued["outputs"]["pdf"]["status"] == "done"
    assert issued["outputs"]["publish"]["status"] == "awaiting"
    assert live.files[PATH][1] == "rev1"  # nothing published by confirming

    r = await client.post(f"{BASE}/requests/{req['id']}/publish", headers=engineer)
    assert r.status_code == 403  # an editor cannot publish

    r = await client.post(f"{BASE}/requests/{req['id']}/publish", headers=admin)
    assert r.status_code == 200, r.text
    published = r.json()
    assert published["outputs"]["publish"]["status"] == "done"
    ws = load_workbook(io.BytesIO(live.official()))["Регистър"]
    assert ws[f"A{published['register_row']}"].value == 41
    assert ws[f"C{published['register_row']}"].value == "0000005001"
    backups = [p for p in live.files if ".backup-" in p]
    assert len(backups) == 1 and live.files[backups[0]][0] == live.initial

    r = await client.post(f"{BASE}/requests/{req['id']}/publish", headers=admin)
    assert r.status_code == 409  # published once
    assert (await client.post(f"{BASE}/requests/{req['id']}/reopen", headers=engineer)).status_code == 409


async def test_a_save_in_between_is_never_overwritten_and_a_retry_keeps_it(
    client, admin, engineer, project, mock_model, live
) -> None:
    await _configure_live(client, admin, project)
    req = await _processed_request(client, engineer, project, mock_model, "0000005002")
    await _issue(client, engineer, req)

    def someone_saves(store: FakeStore) -> None:
        wb = load_workbook(io.BytesIO(store.official()))
        wb["Регистър"]["H6"] = "ръчна бележка"
        buf = io.BytesIO()
        wb.save(buf)
        store.counter += 1
        store.files[PATH] = (buf.getvalue(), f"rev{store.counter}")

    live.before_upload = someone_saves
    r = await client.post(f"{BASE}/requests/{req['id']}/publish", headers=admin)
    out = r.json()["outputs"]["publish"]
    assert out["status"] == "failed" and out["error_code"] == "publish_conflict"
    ws = load_workbook(io.BytesIO(live.official()))["Регистър"]
    assert ws["H6"].value == "ръчна бележка"
    assert ws["C7"].value is None  # our row was not written over the newer file

    r = await client.post(f"{BASE}/requests/{req['id']}/publish", headers=admin)
    assert r.json()["outputs"]["publish"]["status"] == "done"
    ws = load_workbook(io.BytesIO(live.official()))["Регистър"]
    assert ws["H6"].value == "ръчна бележка"
    assert ws["C7"].value == "0000005002"


async def test_two_publications_at_once_take_two_rows(client, admin, engineer, project, mock_model, live) -> None:
    await _configure_live(client, admin, project)
    a = await _issue(client, engineer, await _processed_request(client, engineer, project, mock_model, "0000005003"))
    b = await _issue(client, engineer, await _processed_request(client, engineer, project, mock_model, "0000005004"))
    assert a["number"] != b["number"]
    ra, rb = await asyncio.gather(
        client.post(f"{BASE}/requests/{a['id']}/publish", headers=admin),
        client.post(f"{BASE}/requests/{b['id']}/publish", headers=admin),
    )
    assert ra.json()["outputs"]["publish"]["status"] == "done", ra.text
    assert rb.json()["outputs"]["publish"]["status"] == "done", rb.text
    ws = load_workbook(io.BytesIO(live.official()))["Регистър"]
    assert {ws["C7"].value, ws["C8"].value} == {"0000005003", "0000005004"}


async def test_without_approval_or_publisher_it_is_blocked_and_says_why(
    client, admin, engineer, project, mock_model, settings, monkeypatch
) -> None:
    monkeypatch.setattr(settings, "iskania_register_mode", "live")
    await configure_project(client, admin, project)
    req = await _processed_request(client, engineer, project, mock_model, "0000005005")
    issued = await _issue(client, engineer, req)
    r = await client.post(f"{BASE}/requests/{issued['id']}/publish", headers=admin)
    assert r.json()["outputs"]["publish"]["status"] == "blocked"
    assert r.json()["outputs"]["publish"]["error_code"] == "live_not_approved"
    assert r.json()["outputs"]["pdf"]["status"] == "done"
