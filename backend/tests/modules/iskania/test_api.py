"""The payment-request workflow through the API, against a real database and a mocked model.

Covers the first demonstration end to end: an administrator enables a project
against a test copy of its register; an engineer uploads an invoice and a
protocol in either order; the website proposes one request with a source for
each monetary field; the engineer corrects and confirms; the result is one PDF
and a filled register copy; reopening shows the same request; confirming again
creates no second record. Every document and value is invented.
"""

from __future__ import annotations

import asyncio
import io
import uuid

from httpx import AsyncClient
from pypdf import PdfReader

from app.modules.iskania.synthetic import SyntheticInvoice, invoice_pdf, protocol_pdf
from tests.modules.iskania.conftest import (
    BASE,
    MockModel,
    configure_project,
    invoice_reading,
    protocol_reading,
    wait_for_batch,
)


async def _upload(client: AsyncClient, headers: dict, project_id: str, files: list[tuple[str, bytes]]):
    return await client.post(
        f"{BASE}/batches",
        data={"project_id": project_id},
        files=[("files", (name, data, "application/pdf")) for name, data in files],
        headers=headers,
    )


def _docs(number: str) -> list[tuple[str, bytes]]:
    return [("protokol.pdf", protocol_pdf()), (f"faktura-{number}.pdf", invoice_pdf(SyntheticInvoice(number=number)))]


async def _processed_request(client: AsyncClient, headers: dict, project: str, model: MockModel, number: str) -> dict:
    # The protocol is uploaded first on purpose: order must not matter.
    model.read_a = {"f1p1": protocol_reading("f1p1"), "f2p1": invoice_reading("f2p1", number)}
    r = await _upload(client, headers, project, _docs(number))
    assert r.status_code == 202, r.text
    batch = await wait_for_batch(client, headers, r.json()["id"])
    assert batch["status"] == "review", batch
    assert len(batch["requests"]) == 1
    r = await client.get(f"{BASE}/requests/{batch['requests'][0]['id']}", headers=headers)
    assert r.status_code == 200
    return r.json()


async def _resolve_and_confirm(client: AsyncClient, headers: dict, req: dict, key: str | None = None) -> dict:
    resolutions = [{"id": d["id"], "note": "проверено по договора"} for d in req["blockers"] if d["acknowledgeable"]]
    r = await client.patch(
        f"{BASE}/requests/{req['id']}",
        json={"expected_version": req["row_version"], "resolutions": resolutions},
        headers=headers,
    )
    assert r.status_code == 200, r.text
    req = r.json()
    assert req["blockers"] == [], req["blockers"]
    r = await client.post(
        f"{BASE}/requests/{req['id']}/confirm",
        json={"expected_version": req["row_version"], "idempotency_key": key or uuid.uuid4().hex},
        headers=headers,
    )
    assert r.status_code == 200, r.text
    return r.json()


class TestAccess:
    async def test_status_reports_why_extraction_is_off(self, client, engineer, settings, monkeypatch) -> None:
        r = await client.get(f"{BASE}/status", headers=engineer)
        assert r.json()["extraction_available"] is True
        monkeypatch.setattr(settings, "iskania_anthropic_api_key", None)
        r = await client.get(f"{BASE}/status", headers=engineer)
        assert r.json()["extraction_available"] is False
        assert r.json()["extraction_reason"] == "no_key"
        assert r.json()["is_admin"] is False
        assert "test-key" not in r.text

    async def test_settings_are_admin_only(self, client, engineer, project, settings) -> None:
        r = await client.put(f"{BASE}/projects/{project}/settings", json={"config": {}}, headers=engineer)
        assert r.status_code == 403

    async def test_engineer_sees_only_enabled_projects(self, client, admin, engineer, project, settings) -> None:
        await configure_project(client, admin, project, enable=False)
        ids = [p["project_id"] for p in (await client.get(f"{BASE}/projects", headers=engineer)).json()["items"]]
        assert project not in ids
        r = await _upload(client, engineer, project, _docs("0000000990"))
        assert r.status_code == 409
        assert r.json()["detail"]["code"] == "iskania_project_not_enabled"
        await client.post(f"{BASE}/projects/{project}/enable", json={"enabled": True}, headers=admin)
        ids = [p["project_id"] for p in (await client.get(f"{BASE}/projects", headers=engineer)).json()["items"]]
        assert project in ids

    async def test_enabling_needs_a_complete_verified_profile(self, client, admin, project, settings) -> None:
        r = await client.put(
            f"{BASE}/projects/{project}/settings", json={"config": {"display_name": "Само име"}}, headers=admin
        )
        assert r.status_code == 200
        r = await client.post(f"{BASE}/projects/{project}/enable", json={"enabled": True}, headers=admin)
        assert r.status_code == 409
        assert "verification" in r.json()["detail"]["params"]["missing"]

    async def test_an_outsider_cannot_list_open_or_download(
        self, client, admin, engineer, outsider, project, mock_model
    ) -> None:
        await configure_project(client, admin, project)
        req = await _processed_request(client, engineer, project, mock_model, "0000000991")
        issued = await _resolve_and_confirm(client, engineer, req)
        batch_id = issued["batch_id"]

        assert project not in [
            p["project_id"] for p in (await client.get(f"{BASE}/projects", headers=outsider)).json()["items"]
        ]
        assert (await client.get(f"{BASE}/requests", headers=outsider)).json()["total"] == 0
        assert (await client.get(f"{BASE}/requests?project_id={project}", headers=outsider)).status_code == 404
        for url in (
            f"{BASE}/requests/{req['id']}",
            f"{BASE}/requests/{req['id']}/files/pdf",
            f"{BASE}/requests/{req['id']}/files/xlsx",
            f"{BASE}/batches/{batch_id}",
            f"{BASE}/batches/{batch_id}/pages/f1p1/image",
        ):
            assert (await client.get(url, headers=outsider)).status_code == 404, url
        r = await client.patch(f"{BASE}/requests/{req['id']}", json={"expected_version": 1}, headers=outsider)
        assert r.status_code == 404
        r = await client.post(
            f"{BASE}/requests/{req['id']}/confirm",
            json={"expected_version": 1, "idempotency_key": "x" * 10},
            headers=outsider,
        )
        assert r.status_code == 404
        assert (await _upload(client, outsider, project, _docs("0000000992"))).status_code == 404


class TestFirstDemonstration:
    async def test_scan_to_issued_request_with_pdf_and_register_copy(
        self, client, admin, engineer, project, mock_model
    ) -> None:
        await configure_project(client, admin, project)
        req = await _processed_request(client, engineer, project, mock_model, "0000004711")

        # One request, the invoice first, every money field with its source page.
        assert [p["page_id"] for p in req["pages"]] == ["f2p1", "f1p1"]
        assert req["fields"]["invoice_number"]["value"] == "0000004711"
        assert req["fields"]["advance_applied"]["source"] == {"kind": "read_b", "page_id": "f1p1", "location": ""}
        assert req["fields"]["printed_tax_base"]["source"]["kind"] == "read_a+read_b"
        assert req["fields"]["payable"]["value"] == "11500.00"
        assert [b["code"] for b in req["blockers"]] == ["retention_confirm"]
        assert mock_model.calls.count("read_a") == 1 and mock_model.calls.count("read_b") == 1

        # The engineer corrects one item; totals follow, and the edit is recorded.
        r = await client.patch(
            f"{BASE}/requests/{req['id']}",
            json={
                "expected_version": req["row_version"],
                "fields": {"retention": {"value": "600,00", "note": "по договор 5 %"}},
            },
            headers=engineer,
        )
        assert r.status_code == 200, r.text
        req = r.json()
        assert req["fields"]["payable"]["value"] == "11400.00"
        assert req["corrections"][-1]["field"] == "retention"
        r = await client.patch(
            f"{BASE}/requests/{req['id']}",
            json={"expected_version": req["row_version"] - 1, "notes": "x"},
            headers=engineer,
        )
        assert r.status_code == 409
        assert r.json()["detail"]["code"] == "iskania_version_conflict"
        r = await client.patch(
            f"{BASE}/requests/{req['id']}",
            json={"expected_version": req["row_version"], "fields": {"payable": {"value": "1"}}},
            headers=engineer,
        )
        assert r.status_code == 422

        # Reopening the browser: the open upload and the request are still there.
        open_batches = (await client.get(f"{BASE}/batches", headers=engineer)).json()["items"]
        assert req["batch_id"] in [b["id"] for b in open_batches]

        key = uuid.uuid4().hex
        issued = await _resolve_and_confirm(client, engineer, req, key)
        assert issued["status"] == "issued"
        assert issued["number_display"].startswith("ТЕСТ-")
        assert issued["outputs"]["pdf"]["status"] == "done"
        assert issued["outputs"]["excel"]["status"] == "done"
        assert issued["outputs"]["excel"]["label"] == "Тестово копие на регистъра"
        assert issued["register_row"] == 7

        pdf = await client.get(f"{BASE}/requests/{req['id']}/files/pdf", headers=engineer)
        reader = PdfReader(io.BytesIO(pdf.content))
        assert len(reader.pages) == 3
        cover_text = " ".join((reader.pages[0].extract_text() or "").replace("\u00a0", " ").split())
        assert issued["number_display"] in cover_text and "11 400,00" in cover_text
        assert "ФАКТУРА" in (reader.pages[1].extract_text() or "")
        xlsx = await client.get(f"{BASE}/requests/{req['id']}/files/xlsx", headers=engineer)
        assert xlsx.content[:2] == b"PK"
        from openpyxl import load_workbook

        ws = load_workbook(io.BytesIO(xlsx.content))["Регистър"]
        assert ws["A7"].value == issued["number_display"]
        assert ws["C7"].value == "0000004711"
        assert ws["O7"].value == -600
        assert ws["M7"].value == "=X7*1"

        # Confirming again, with the same key or another: no second record or number.
        for again in (key, uuid.uuid4().hex):
            r = await client.post(
                f"{BASE}/requests/{req['id']}/confirm",
                json={"expected_version": 1, "idempotency_key": again},
                headers=engineer,
            )
            assert r.status_code == 200
            assert r.json()["number"] == issued["number"]
            assert r.json()["issue_version"] == 1
        register = (await client.get(f"{BASE}/requests?project_id={project}", headers=engineer)).json()
        assert register["total"] == 1
        assert register["items"][0]["has_pdf"] and register["items"][0]["has_excel"]

        # An issued request is frozen.
        r = await client.patch(
            f"{BASE}/requests/{req['id']}",
            json={"expected_version": issued["row_version"], "notes": "x"},
            headers=engineer,
        )
        assert r.status_code == 409

    async def test_duplicate_upload_has_a_visible_outcome(self, client, admin, engineer, project, mock_model) -> None:
        await configure_project(client, admin, project)
        mock_model.read_a = {"f1p1": protocol_reading("f1p1"), "f2p1": invoice_reading("f2p1", "0000000777")}
        first = await _upload(client, engineer, project, _docs("0000000777"))
        assert first.status_code == 202
        again = await _upload(client, engineer, project, list(reversed(_docs("0000000777"))))
        assert again.status_code == 409
        assert again.json()["detail"]["code"] == "iskania_duplicate_upload"
        assert again.json()["detail"]["params"]["batch_id"] == first.json()["id"]

    async def test_unreadable_upload_is_refused_with_a_reason(self, client, admin, engineer, project, settings) -> None:
        await configure_project(client, admin, project)
        r = await _upload(client, engineer, project, [("bad.pdf", b"%PDF-1.4 broken")])
        assert r.status_code == 422
        assert r.json()["detail"]["code"] == "iskania_pdf_unreadable"

    async def test_mismatched_client_is_shown_and_blocks(self, client, admin, engineer, project, mock_model) -> None:
        await configure_project(client, admin, project)
        mock_model.read_a = {
            "f1p1": protocol_reading("f1p1"),
            "f2p1": invoice_reading("f2p1", "0000000555", client_eik="111222333"),
        }
        r = await _upload(client, engineer, project, _docs("0000000555"))
        batch = await wait_for_batch(client, engineer, r.json()["id"])
        req = (await client.get(f"{BASE}/requests/{batch['requests'][0]['id']}", headers=engineer)).json()
        mismatch = [b for b in req["blockers"] if b["code"] == "client_mismatch"]
        assert mismatch and not mismatch[0]["acknowledgeable"]
        r = await client.post(
            f"{BASE}/requests/{req['id']}/confirm",
            json={"expected_version": req["row_version"], "idempotency_key": uuid.uuid4().hex},
            headers=engineer,
        )
        assert r.status_code == 422
        assert r.json()["detail"]["code"] == "iskania_blocked"

    async def test_without_external_processing_the_upload_goes_to_manual_review(
        self, client, admin, engineer, project, mock_model, settings, monkeypatch
    ) -> None:
        await configure_project(client, admin, project)
        monkeypatch.setattr(settings, "iskania_allow_external_processing", False)
        r = await _upload(client, engineer, project, _docs("0000000444"))
        batch = await wait_for_batch(client, engineer, r.json()["id"])
        assert batch["extraction"] == "external_processing_off"
        assert mock_model.calls == []
        req = (await client.get(f"{BASE}/requests/{batch['requests'][0]['id']}", headers=engineer)).json()
        assert req["review_flags"] == ["manual_entry"]
        assert {p["page_id"] for p in req["pages"]} == {"f1p1", "f2p1"}
        assert req["fields"]["payable"]["state"] == "unknown"
        # The engineer can still complete it by hand.
        fields = {
            "supplier_name": {"value": "Изпълнител Пример ЕООД"},
            "supplier_eik": {"value": "999000111"},
            "invoice_number": {"value": "0000000444"},
            "invoice_date": {"value": "05.03.2026"},
            "work_amount": {"value": "1 000,00"},
            "discount": {"state": "absent"},
            "advance_applied": {"state": "absent"},
            "retention": {"state": "absent"},
            "printed_tax_base": {"value": "1000"},
            "printed_vat": {"value": "200"},
            "printed_gross": {"value": "1200"},
            "printed_payable": {"state": "absent"},
            "work_gross": {"state": "absent"},
        }
        r = await client.patch(
            f"{BASE}/requests/{req['id']}",
            json={"expected_version": req["row_version"], "fields": fields},
            headers=engineer,
        )
        assert r.status_code == 200, r.text
        assert r.json()["fields"]["invoice_date"]["value"] == "2026-03-05"
        assert r.json()["fields"]["payable"]["value"] == "1200.00"
        assert r.json()["blockers"] == []

    async def test_failed_reading_is_visible_and_retryable(
        self, client, admin, engineer, project, mock_model, monkeypatch
    ) -> None:
        import app.modules.iskania.pipeline as pipeline

        await configure_project(client, admin, project)
        monkeypatch.setattr(pipeline, "MAX_ATTEMPTS", 1)
        mock_model.fail_with = 401
        r = await _upload(client, engineer, project, _docs("0000000333"))
        batch = await wait_for_batch(client, engineer, r.json()["id"])
        assert batch["status"] == "failed"
        assert batch["error_code"] == "key_rejected"
        mock_model.fail_with = None
        mock_model.read_a = {"f1p1": protocol_reading("f1p1"), "f2p1": invoice_reading("f2p1", "0000000333")}
        r = await client.post(f"{BASE}/batches/{batch['id']}/retry", headers=engineer)
        assert r.status_code == 200
        batch = await wait_for_batch(client, engineer, batch["id"])
        assert batch["status"] == "review"
        assert len(batch["requests"]) == 1


class TestOutputsAndRetries:
    async def test_register_failure_after_pdf_is_retried_without_a_new_reading_or_number(
        self, client, admin, engineer, project, mock_model, monkeypatch
    ) -> None:
        import app.modules.iskania.outputs as outputs
        from app.modules.iskania.workbook import WorkbookError

        await configure_project(client, admin, project)
        req = await _processed_request(client, engineer, project, mock_model, "0000000222")
        real = outputs.fill_request

        def broken(*a, **k):
            raise WorkbookError("verification_failed", "simulated")

        monkeypatch.setattr(outputs, "fill_request", broken)
        issued = await _resolve_and_confirm(client, engineer, req)
        assert issued["outputs"]["pdf"]["status"] == "done"
        assert issued["outputs"]["excel"]["status"] == "failed"
        assert issued["outputs"]["excel"]["error_code"] == "verification_failed"
        calls_before = list(mock_model.calls)

        monkeypatch.setattr(outputs, "fill_request", real)
        r = await client.post(f"{BASE}/requests/{req['id']}/outputs/retry", headers=engineer)
        assert r.status_code == 200, r.text
        retried = r.json()
        assert retried["outputs"]["excel"]["status"] == "done"
        assert retried["number"] == issued["number"]
        assert mock_model.calls == calls_before

    async def test_simultaneous_confirmations_issue_once(self, client, admin, engineer, project, mock_model) -> None:
        await configure_project(client, admin, project)
        req = await _processed_request(client, engineer, project, mock_model, "0000000111")
        resolutions = [{"id": d["id"], "note": "проверено"} for d in req["blockers"] if d["acknowledgeable"]]
        req = (
            await client.patch(
                f"{BASE}/requests/{req['id']}",
                json={"expected_version": req["row_version"], "resolutions": resolutions},
                headers=engineer,
            )
        ).json()

        async def confirm(key: str):
            return await client.post(
                f"{BASE}/requests/{req['id']}/confirm",
                json={"expected_version": req["row_version"], "idempotency_key": key},
                headers=engineer,
            )

        a, b = await asyncio.gather(confirm(uuid.uuid4().hex), confirm(uuid.uuid4().hex))
        assert a.status_code == b.status_code == 200, (a.text, b.text)
        assert a.json()["number"] == b.json()["number"]
        from sqlalchemy import func, select

        from app.database import async_session_factory
        from app.modules.iskania.models import IskaniaRegisterRevision, IskaniaRequest

        async with async_session_factory() as session:
            count = (
                await session.execute(
                    select(func.count()).where(
                        IskaniaRequest.project_id == uuid.UUID(project), IskaniaRequest.status == "issued"
                    )
                )
            ).scalar_one()
            revisions = (
                (
                    await session.execute(
                        select(IskaniaRegisterRevision).where(IskaniaRegisterRevision.project_id == uuid.UUID(project))
                    )
                )
                .scalars()
                .all()
            )
        assert count == 1
        rows = [r for rev in revisions for r in rev.rows]
        assert len({r["row"] for r in rows if r["request_id"] == req["id"]}) == 1

    async def test_reopen_and_reissue_keeps_number_and_row(self, client, admin, engineer, project, mock_model) -> None:
        await configure_project(client, admin, project)
        req = await _processed_request(client, engineer, project, mock_model, "0000000666")
        issued = await _resolve_and_confirm(client, engineer, req)
        r = await client.post(f"{BASE}/requests/{req['id']}/reopen", headers=engineer)
        assert r.status_code == 200, r.text
        reopened = r.json()
        assert reopened["status"] == "reopened"
        r = await client.patch(
            f"{BASE}/requests/{req['id']}",
            json={
                "expected_version": reopened["row_version"],
                "fields": {"description": {"value": "Коригирано описание"}},
            },
            headers=engineer,
        )
        assert r.status_code == 200, r.text
        again = await _resolve_and_confirm(client, engineer, r.json())
        assert again["number"] == issued["number"]
        assert again["issue_version"] == 2
        assert again["register_row"] == issued["register_row"]
        assert again["register_revision"] > issued["register_revision"]

    async def test_batch_export_gives_a_zip_and_the_cumulative_workbook(
        self, client, admin, engineer, project, mock_model
    ) -> None:
        await configure_project(client, admin, project)
        req = await _processed_request(client, engineer, project, mock_model, "0000000888")
        issued = await _resolve_and_confirm(client, engineer, req)
        r = await client.post(f"{BASE}/batches/{issued['batch_id']}/export", headers=engineer)
        assert r.status_code == 200, r.text
        assert r.json()["zip_ready"] and r.json()["workbook_ready"]
        z = await client.get(f"{BASE}/batches/{issued['batch_id']}/export/zip", headers=engineer)
        import zipfile

        names = zipfile.ZipFile(io.BytesIO(z.content)).namelist()
        assert len(names) == 1 and names[0].endswith(".pdf")
        x = await client.get(f"{BASE}/batches/{issued['batch_id']}/export/xlsx", headers=engineer)
        assert x.content[:2] == b"PK"


class TestSignedCover:
    async def test_signed_first_page_is_matched_then_replaces_only_the_cover(
        self, client, admin, engineer, project, mock_model
    ) -> None:
        await configure_project(client, admin, project)
        req = await _processed_request(client, engineer, project, mock_model, "0000000321")
        issued = await _resolve_and_confirm(client, engineer, req)
        cover = await client.get(f"{BASE}/requests/{req['id']}/files/cover", headers=engineer)
        assert len(PdfReader(io.BytesIO(cover.content)).pages) == 1

        from app.database import async_session_factory
        from app.modules.iskania.models import IskaniaRequest

        async with async_session_factory() as session:
            code = (await session.get(IskaniaRequest, uuid.UUID(req["id"]))).frozen["verification_code"]
        mock_model.signed = {
            "is_payment_request_cover": True,
            "request_number": issued["number_display"],
            "project_name": "Обект Пример",
            "invoice_number": "0000000321",
            "payable": "11 500,00",
            "currency": "EUR",
            "verification_code": code,
            "has_handwritten_signature": True,
        }
        r = await client.post(
            f"{BASE}/requests/{req['id']}/signed-cover",
            files={"file": ("signed.pdf", cover.content, "application/pdf")},
            headers=engineer,
        )
        assert r.status_code == 200, r.text
        entry = r.json()
        assert entry["status"] == "pending"
        assert all(c["ok"] for c in entry["checks"]), entry["checks"]
        r = await client.post(
            f"{BASE}/requests/{req['id']}/signed-cover/{entry['id']}/accept",
            json={"confirm_match": True},
            headers=engineer,
        )
        assert r.status_code == 200, r.text
        pdf = await client.get(f"{BASE}/requests/{req['id']}/files/pdf", headers=engineer)
        assert len(PdfReader(io.BytesIO(pdf.content)).pages) == 3

    async def test_a_signature_for_an_earlier_version_is_refused(
        self, client, admin, engineer, project, mock_model
    ) -> None:
        await configure_project(client, admin, project)
        req = await _processed_request(client, engineer, project, mock_model, "0000000432")
        await _resolve_and_confirm(client, engineer, req)
        cover = (await client.get(f"{BASE}/requests/{req['id']}/files/cover", headers=engineer)).content
        mock_model.signed = None
        r = await client.post(
            f"{BASE}/requests/{req['id']}/signed-cover",
            files={"file": ("s.pdf", cover, "application/pdf")},
            headers=engineer,
        )
        entry = r.json()
        reopened = (await client.post(f"{BASE}/requests/{req['id']}/reopen", headers=engineer)).json()
        await _resolve_and_confirm(client, engineer, reopened)
        r = await client.post(
            f"{BASE}/requests/{req['id']}/signed-cover/{entry['id']}/accept",
            json={"confirm_match": True},
            headers=engineer,
        )
        assert r.status_code == 409
        assert r.json()["detail"]["code"] == "iskania_signed_cover_stale"
