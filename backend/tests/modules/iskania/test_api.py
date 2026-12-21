"""The payment-request workflow through the API, against a real database and a mocked model.

Covers the simple flow end to end: nobody sets a project up; an engineer picks
a project they can open, uploads an invoice and a protocol in either order (or
photos of pages); the website proposes one request with a source for each
monetary field; the engineer corrects and confirms; the result is one PDF, the
cover followed by the original pages; reopening shows the same request;
confirming again creates no second record. Every document and value is
invented.
"""

from __future__ import annotations

import asyncio
import io
import uuid

from httpx import AsyncClient
from PIL import Image
from pypdf import PdfReader

from app.modules.iskania.synthetic import SyntheticInvoice, invoice_pdf, protocol_pdf
from tests.modules.iskania.conftest import (
    BASE,
    MockModel,
    invoice_reading,
    protocol_reading,
    wait_for_batch,
)


async def _upload(client: AsyncClient, headers: dict, project_id: str, files: list[tuple[str, bytes]]):
    return await client.post(
        f"{BASE}/batches",
        data={"project_id": project_id},
        files=[("files", (name, data, "application/octet-stream")) for name, data in files],
        headers=headers,
    )


def _docs(number: str) -> list[tuple[str, bytes]]:
    return [("protokol.pdf", protocol_pdf()), (f"faktura-{number}.pdf", invoice_pdf(SyntheticInvoice(number=number)))]


def _photo(size: tuple[int, int] = (1200, 1600)) -> bytes:
    buffer = io.BytesIO()
    Image.new("RGB", size, "white").save(buffer, format="JPEG")
    return buffer.getvalue()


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

    async def test_every_project_the_engineer_can_open_is_ready_without_setup(
        self, client, engineer, outsider, project, settings
    ) -> None:
        mine = (await client.get(f"{BASE}/projects", headers=engineer)).json()["items"]
        assert project in [p["project_id"] for p in mine]
        assert all(p["project_name"] for p in mine)
        theirs = (await client.get(f"{BASE}/projects", headers=outsider)).json()["items"]
        assert project not in [p["project_id"] for p in theirs]

    async def test_the_old_setup_endpoints_are_gone(self, client, admin, project, settings) -> None:
        for method, url in (
            ("put", f"{BASE}/projects/{project}/settings"),
            ("post", f"{BASE}/projects/{project}/enable"),
            ("post", f"{BASE}/projects/{project}/verify"),
        ):
            r = await getattr(client, method)(url, json={}, headers=admin)
            assert r.status_code in (404, 405), (url, r.status_code)

    async def test_an_outsider_cannot_list_open_or_download(
        self, client, engineer, outsider, project, mock_model
    ) -> None:
        req = await _processed_request(client, engineer, project, mock_model, "0000000991")
        issued = await _resolve_and_confirm(client, engineer, req)
        batch_id = issued["batch_id"]

        assert (await client.get(f"{BASE}/requests", headers=outsider)).json()["total"] == 0
        assert (await client.get(f"{BASE}/requests?project_id={project}", headers=outsider)).status_code == 404
        for url in (
            f"{BASE}/requests/{req['id']}",
            f"{BASE}/requests/{req['id']}/files/pdf",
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


class TestRequest:
    async def test_scan_to_one_pdf_without_any_setup(self, client, engineer, project, mock_model) -> None:
        req = await _processed_request(client, engineer, project, mock_model, "0000004711")

        # One request, the invoice first, every money field with its source page.
        assert [p["page_id"] for p in req["pages"]] == ["f2p1", "f1p1"]
        assert req["fields"]["invoice_number"]["value"] == "0000004711"
        assert req["fields"]["advance_applied"]["source"] == {"kind": "read_b", "page_id": "f1p1", "location": ""}
        assert req["fields"]["printed_tax_base"]["source"]["kind"] == "read_a+read_b"
        assert req["fields"]["payable"]["value"] == "11500.00"
        # The person who uploaded is the requester; nothing else is asked for.
        assert req["fields"]["requester"]["source"]["kind"] == "uploader"
        assert req["fields"]["requester"]["value"].startswith("editor ")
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
        assert issued["number_display"] == "1"
        assert set(issued["outputs"]) == {"pdf", "cover"}
        assert issued["outputs"]["pdf"]["status"] == "done"

        pdf = await client.get(f"{BASE}/requests/{req['id']}/files/pdf", headers=engineer)
        reader = PdfReader(io.BytesIO(pdf.content))
        assert len(reader.pages) == 3
        cover_text = " ".join((reader.pages[0].extract_text() or "").replace("\u00a0", " ").split())
        assert "ИСКАНЕ ЗА ПЛАЩАНЕ № 1" in cover_text and "11 400,00" in cover_text
        assert "ТЕСТОВО" not in cover_text
        assert "Изготвил" in cover_text and "Одобрил" in cover_text
        assert "ФАКТУРА" in (reader.pages[1].extract_text() or "")
        assert (await client.get(f"{BASE}/requests/{req['id']}/files/xlsx", headers=engineer)).status_code == 404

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
        assert register["items"][0]["has_pdf"]

        # An issued request is frozen.
        r = await client.patch(
            f"{BASE}/requests/{req['id']}",
            json={"expected_version": issued["row_version"], "notes": "x"},
            headers=engineer,
        )
        assert r.status_code == 409

        # The next request of the project gets the next number.
        second = await _processed_request(client, engineer, project, mock_model, "0000004712")
        assert (await _resolve_and_confirm(client, engineer, second))["number_display"] == "2"

    async def test_photos_of_pages_are_accepted_beside_pdfs(self, client, engineer, project, mock_model) -> None:
        mock_model.read_a = {
            "f1p1": invoice_reading("f1p1", "0000000901"),
            "f2p1": protocol_reading("f2p1"),
        }
        files = [
            ("faktura.pdf", invoice_pdf(SyntheticInvoice(number="0000000901"))),
            ("protokol.jpg", _photo()),
        ]
        r = await _upload(client, engineer, project, files)
        assert r.status_code == 202, r.text
        batch = r.json()
        assert [f["name"] for f in batch["files"]] == ["faktura.pdf", "protokol.pdf"]
        assert [f["page_count"] for f in batch["files"]] == [1, 1]
        batch = await wait_for_batch(client, engineer, batch["id"])
        req = (await client.get(f"{BASE}/requests/{batch['requests'][0]['id']}", headers=engineer)).json()
        issued = await _resolve_and_confirm(client, engineer, req)
        pdf = await client.get(f"{BASE}/requests/{req['id']}/files/pdf", headers=engineer)
        assert issued["outputs"]["pdf"]["status"] == "done"
        assert len(PdfReader(io.BytesIO(pdf.content)).pages) == 3

        # The same photo again is recognised as the same upload.
        again = await _upload(client, engineer, project, files)
        assert again.status_code == 409
        assert again.json()["detail"]["code"] == "iskania_duplicate_upload"

    async def test_two_photos_with_one_invoice_make_one_request_with_both_pages(
        self, client, engineer, project, mock_model
    ) -> None:
        # The protocol photo is read as another supplier's, with a number the
        # invoice does not cite: it still belongs to the only invoice uploaded.
        mock_model.read_a = {
            "f1p1": invoice_reading("f1p1", "0000000902"),
            "f2p1": protocol_reading("f2p1", "19-6", supplier_eik="999000444"),
        }
        r = await _upload(
            client, engineer, project, [("faktura.jpg", _photo()), ("protokol.jpg", _photo((1201, 1600)))]
        )
        assert r.status_code == 202, r.text
        batch = await wait_for_batch(client, engineer, r.json()["id"])
        assert len(batch["requests"]) == 1
        assert all(p["request_id"] for p in batch["pages"])
        req = (await client.get(f"{BASE}/requests/{batch['requests'][0]['id']}", headers=engineer)).json()
        assert [p["page_id"] for p in req["pages"]] == ["f1p1", "f2p1"]
        assert "single_invoice_attach" in [w["code"] for w in req["warnings"]]
        assert "single_invoice_attach" not in [b["code"] for b in req["blockers"]]

    async def test_a_file_that_is_neither_pdf_nor_photo_is_refused(self, client, engineer, project, settings) -> None:
        r = await _upload(client, engineer, project, [("notes.txt", "бележка".encode())])
        assert r.status_code == 415
        assert r.json()["detail"]["code"] == "iskania_file_type"
        assert r.json()["detail"]["params"]["file"] == "notes.txt"

    async def test_duplicate_upload_has_a_visible_outcome(self, client, engineer, project, mock_model) -> None:
        mock_model.read_a = {"f1p1": protocol_reading("f1p1"), "f2p1": invoice_reading("f2p1", "0000000777")}
        first = await _upload(client, engineer, project, _docs("0000000777"))
        assert first.status_code == 202
        again = await _upload(client, engineer, project, list(reversed(_docs("0000000777"))))
        assert again.status_code == 409
        assert again.json()["detail"]["code"] == "iskania_duplicate_upload"
        assert again.json()["detail"]["params"]["batch_id"] == first.json()["id"]

    async def test_unreadable_upload_is_refused_with_a_reason(self, client, engineer, project, settings) -> None:
        r = await _upload(client, engineer, project, [("bad.pdf", b"%PDF-1.4 broken")])
        assert r.status_code == 422
        assert r.json()["detail"]["code"] == "iskania_pdf_unreadable"

    async def test_any_client_is_accepted(self, client, engineer, project, mock_model) -> None:
        mock_model.read_a = {
            "f1p1": protocol_reading("f1p1"),
            "f2p1": invoice_reading("f2p1", "0000000555", client_eik="111222333"),
        }
        r = await _upload(client, engineer, project, _docs("0000000555"))
        batch = await wait_for_batch(client, engineer, r.json()["id"])
        req = (await client.get(f"{BASE}/requests/{batch['requests'][0]['id']}", headers=engineer)).json()
        assert req["fields"]["client_eik"]["value"] == "111222333"
        assert [b["code"] for b in req["blockers"]] == ["retention_confirm"]
        assert (await _resolve_and_confirm(client, engineer, req))["status"] == "issued"

    async def test_a_note_from_the_reading_is_shown_but_does_not_block(
        self, client, engineer, project, mock_model
    ) -> None:
        note = "Фактурата се позовава на Протокол образец 19-6, който не е приложен към искането."
        mock_model.read_b = {**mock_model.read_b, "concerns": [note]}
        req = await _processed_request(client, engineer, project, mock_model, "0000000556")
        assert [w["params"]["text"] for w in req["warnings"]] == [note]
        assert [b["code"] for b in req["blockers"]] == ["retention_confirm"]
        issued = await _resolve_and_confirm(client, engineer, req)
        assert issued["status"] == "issued"
        assert issued["warnings"] == []

    async def test_without_external_processing_the_upload_goes_to_manual_review(
        self, client, engineer, project, mock_model, settings, monkeypatch
    ) -> None:
        monkeypatch.setattr(settings, "iskania_allow_external_processing", False)
        r = await _upload(client, engineer, project, _docs("0000000444"))
        batch = await wait_for_batch(client, engineer, r.json()["id"])
        assert batch["extraction"] == "external_processing_off"
        assert mock_model.calls == []
        req = (await client.get(f"{BASE}/requests/{batch['requests'][0]['id']}", headers=engineer)).json()
        assert req["review_flags"] == ["manual_entry"]
        assert {p["page_id"] for p in req["pages"]} == {"f1p1", "f2p1"}
        assert req["fields"]["payable"]["state"] == "unknown"
        assert req["fields"]["requester"]["source"]["kind"] == "uploader"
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
        self, client, engineer, project, mock_model, monkeypatch
    ) -> None:
        import app.modules.iskania.pipeline as pipeline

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
    async def test_failed_pdf_is_retried_without_a_new_reading_or_number(
        self, client, engineer, project, mock_model, monkeypatch
    ) -> None:
        import app.modules.iskania.outputs as outputs
        from app.modules.iskania.assembly import AssemblyError

        req = await _processed_request(client, engineer, project, mock_model, "0000000222")
        real = outputs.assemble

        def broken(*a, **k):
            raise AssemblyError(["simulated"])

        monkeypatch.setattr(outputs, "assemble", broken)
        issued = await _resolve_and_confirm(client, engineer, req)
        assert issued["outputs"]["pdf"]["status"] == "failed"
        assert issued["outputs"]["pdf"]["error_code"] == "assembly_failed"
        calls_before = list(mock_model.calls)

        monkeypatch.setattr(outputs, "assemble", real)
        r = await client.post(f"{BASE}/requests/{req['id']}/outputs/retry", headers=engineer)
        assert r.status_code == 200, r.text
        retried = r.json()
        assert retried["outputs"]["pdf"]["status"] == "done"
        assert retried["number"] == issued["number"]
        assert mock_model.calls == calls_before

    async def test_simultaneous_confirmations_issue_once(self, client, engineer, project, mock_model) -> None:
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
        from app.modules.iskania.models import IskaniaRequest

        async with async_session_factory() as session:
            count = (
                await session.execute(
                    select(func.count()).where(
                        IskaniaRequest.project_id == uuid.UUID(project), IskaniaRequest.status == "issued"
                    )
                )
            ).scalar_one()
        assert count == 1

    async def test_reopen_and_reissue_keeps_the_number(self, client, engineer, project, mock_model) -> None:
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
        assert again["outputs"]["pdf"]["status"] == "done"

    async def test_batch_export_gives_a_zip_of_the_pdfs(self, client, engineer, project, mock_model) -> None:
        req = await _processed_request(client, engineer, project, mock_model, "0000000888")
        issued = await _resolve_and_confirm(client, engineer, req)
        r = await client.post(f"{BASE}/batches/{issued['batch_id']}/export", headers=engineer)
        assert r.status_code == 200, r.text
        assert r.json()["zip_ready"]
        z = await client.get(f"{BASE}/batches/{issued['batch_id']}/export/zip", headers=engineer)
        import zipfile

        names = zipfile.ZipFile(io.BytesIO(z.content)).namelist()
        assert len(names) == 1 and names[0].endswith(".pdf")


class TestSignedCover:
    async def test_signed_first_page_is_matched_then_replaces_only_the_cover(
        self, client, engineer, project, mock_model
    ) -> None:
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

    async def test_a_signature_for_an_earlier_version_is_refused(self, client, engineer, project, mock_model) -> None:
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
