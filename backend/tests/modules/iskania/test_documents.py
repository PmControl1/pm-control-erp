"""Cover and packet: one Bulgarian cover page, original pages copied as they are, checked after merging."""

from __future__ import annotations

import io
from decimal import Decimal

import pytest
from pypdf import PdfReader, PdfWriter

from app.modules.iskania.assembly import AssemblyError, SourcePage, assemble, image_to_pdf_page, replace_cover, verify
from app.modules.iskania.cover import CoverAttachment, CoverData, format_money, render_cover, verification_code
from app.modules.iskania.pages import PdfRejected, detail_crops, fit, inspect_pdf, render_page
from app.modules.iskania.synthetic import SyntheticProtocol, invoice_pdf, protocol_pdf


def _cover(**kw) -> CoverData:
    data = {
        "title": "ИСКАНЕ ЗА ПЛАЩАНЕ",
        "number_display": "ТЕСТ-0001",
        "date": "2026-03-10",
        "project_name": "Обект Пример",
        "subproject": "Секция А",
        "client_name": "Възложител Пример АД",
        "client_eik": "999000222",
        "supplier_name": "Изпълнител Пример ЕООД",
        "supplier_eik": "999000111",
        "invoice_number": "0000004711",
        "invoice_date": "2026-03-05",
        "service_date": "2026-02-28",
        "act_numbers": "7",
        "description": "Извършени СМР",
        "budget_article": "02-100",
        "budget_activity": "Груб строеж",
        "payment_type": "СМР",
        "requester": "инж. Пример",
        "currency": "EUR",
        "amounts": [("Данъчна основа", Decimal("10000.00"), False), ("ОБЩО ЗА ПЛАЩАНЕ", Decimal("11500.00"), True)],
        "attachments": [CoverAttachment("invoice", "f.pdf", 1, 2)],
        "approvers": [
            {"role": "prepared", "name": "Пример Едно", "title": "инженер"},
            {"role": "approved", "name": "Пример Две", "title": "управител"},
        ],
        "verification_code": verification_code("1b0c3b1e-0000-4000-8000-000000000000", 1, "11500.00", "0000004711"),
        "footer": "PM Project Management",
        "test_mark": "ТЕСТОВО КОПИЕ",
    }
    data.update(kw)
    return CoverData(**data)


def _text(pdf: bytes, index: int = 0) -> str:
    return " ".join((PdfReader(io.BytesIO(pdf)).pages[index].extract_text() or "").replace("\u00a0", " ").split())


def test_bulgarian_money_format_and_unknown_as_dash() -> None:
    assert format_money(Decimal("1234567.5")) == "1\u00a0234\u00a0567,50"
    assert format_money(Decimal("-12")) == "-12,00"
    assert format_money(None) == "—"


def test_cover_is_one_page_in_cyrillic_with_the_values_and_empty_signature_lines() -> None:
    pdf = render_cover(_cover())
    reader = PdfReader(io.BytesIO(pdf))
    assert len(reader.pages) == 1
    text = _text(pdf)
    for needle in (
        "ИСКАНЕ ЗА ПЛАЩАНЕ № ТЕСТ-0001",
        "Изпълнител Пример ЕООД",
        "0000004711",
        "11 500,00",
        "Подпис:",
        "ISK-1B0C3B1E-1-",
    ):
        assert needle in text


def test_cover_stays_one_page_even_with_many_attachments() -> None:
    attachments = [CoverAttachment("protocol", f"protocol-{i}.pdf", i, i + 2) for i in range(80)]
    pdf = render_cover(_cover(attachments=attachments))
    assert len(PdfReader(io.BytesIO(pdf)).pages) == 1


def test_verification_code_changes_with_the_issue_version() -> None:
    a = verification_code("1b0c3b1e-0000-4000-8000-000000000000", 1, "100.00", "1")
    b = verification_code("1b0c3b1e-0000-4000-8000-000000000000", 2, "100.00", "1")
    assert a != b and a.split("-")[2] == "1" and b.split("-")[2] == "2"


def _originals() -> dict[str, bytes]:
    return {"inv": invoice_pdf(), "pr": protocol_pdf(SyntheticProtocol(landscape=True))}


def test_packet_is_cover_plus_original_pages_unchanged() -> None:
    originals = _originals()
    cover = render_cover(_cover())
    sources = [SourcePage("inv", 0, 0, "f1p1"), SourcePage("pr", 0, 90, "f2p1")]
    packet, manifest = assemble(
        cover, sources, originals, manifest_extra={"cover_must_contain": ["ТЕСТ-0001", "11 500,00"]}
    )
    reader = PdfReader(io.BytesIO(packet))
    assert len(reader.pages) == 3 == manifest["pages"]
    assert "ФАКТУРА" in _text(packet, 1)
    assert int(reader.pages[2].get("/Rotate", 0)) == 90
    assert verify(packet, manifest) == []


def test_a_packet_whose_page_changed_fails_verification() -> None:
    originals = _originals()
    packet, manifest = assemble(render_cover(_cover()), [SourcePage("inv", 0, 0, "f1p1")], originals)
    other = PdfWriter()
    other.add_page(PdfReader(io.BytesIO(packet)).pages[0])
    other.add_page(PdfReader(io.BytesIO(originals["pr"])).pages[0])
    buf = io.BytesIO()
    other.write(buf)
    problems = verify(buf.getvalue(), manifest)
    assert problems


def test_cover_value_check_refuses_a_cover_without_the_payable() -> None:
    with pytest.raises(AssemblyError):
        assemble(
            render_cover(_cover()),
            [SourcePage("inv", 0, 0, "f1p1")],
            _originals(),
            manifest_extra={"cover_must_contain": ["99 999,99"]},
        )


def test_signed_cover_replaces_only_page_one() -> None:
    packet, _ = assemble(render_cover(_cover()), [SourcePage("inv", 0, 0, "f1p1")], _originals())
    from PIL import Image

    img = Image.new("RGB", (800, 1100), "white")
    buf = io.BytesIO()
    img.save(buf, format="JPEG")
    signed = image_to_pdf_page(buf.getvalue())
    new_packet = replace_cover(packet, signed)
    reader = PdfReader(io.BytesIO(new_packet))
    assert len(reader.pages) == 2
    assert "ФАКТУРА" in _text(new_packet, 1)
    assert "ИСКАНЕ" not in _text(new_packet, 0)


def test_inspect_rejects_what_cannot_be_processed() -> None:
    with pytest.raises(PdfRejected) as info:
        inspect_pdf(b"not a pdf")
    assert info.value.code == "not_pdf"
    writer = PdfWriter()
    writer.add_page(PdfReader(io.BytesIO(invoice_pdf())).pages[0])
    writer.encrypt(user_password="secret", owner_password="owner")
    buf = io.BytesIO()
    writer.write(buf)
    with pytest.raises(PdfRejected) as info:
        inspect_pdf(buf.getvalue())
    assert info.value.code == "encrypted"
    with pytest.raises(PdfRejected):
        inspect_pdf(b"%PDF-1.7\n garbage")


def test_inspect_describes_pages_and_text_layer() -> None:
    info = inspect_pdf(invoice_pdf())
    assert info.page_count == 1
    assert info.text_chars[0] > 20


def test_wide_pages_get_overlapping_labelled_crops() -> None:
    image = render_page(protocol_pdf(SyntheticProtocol(landscape=True)), 0, dpi=72)
    crops = detail_crops(image)
    assert len(crops) == 4
    assert crops[0][0] == "row 1 of 2, column 1 of 2"
    w, _ = image.size
    assert crops[0][1].size[0] > w / 2  # overlap
    assert max(fit(image, 500).size) == 500
