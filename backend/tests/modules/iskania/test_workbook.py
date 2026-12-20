"""Writing one row into a register copy, and proving nothing else in the workbook moved.

The register here is built by the test: an invented layout with formulas,
a named range, a print area, a merged title, a data validation and an image.
"""

from __future__ import annotations

import io
import zipfile
from datetime import date, datetime

import pytest
from openpyxl import Workbook, load_workbook
from openpyxl.drawing.image import Image as XlImage
from openpyxl.workbook.defined_name import DefinedName
from openpyxl.worksheet.datavalidation import DataValidation
from PIL import Image

from app.modules.iskania.workbook import (
    CellValue,
    WorkbookError,
    fill_request,
    inspect_template,
    patch_row,
    row_values,
    verify_write,
    write_row,
)

HEADERS = {
    "A": "№ искане",
    "B": "Дата фактура",
    "C": "№ фактура",
    "D": "Възложител",
    "G": "Изпълнител",
    "I": "Бюджет",
    "J": "Дейност",
    "K": "Вид плащане",
    "M": "Работа",
    "N": "Аванс",
    "O": "Гаранция",
    "Q": "След удръжки",
    "S": "За плащане",
    "X": "Сума",
}

CFG = {
    "worksheet": "Регистър",
    "header_row": 5,
    "header_fingerprint": {"A": "№ искане", "C": "№ фактура", "S": "За плащане"},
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
    "mapping_verified": True,
}


def _template(*, filled_rows: int = 1, image: bool = True) -> bytes:
    wb = Workbook()
    ws = wb.active
    ws.title = "Регистър"
    ws["A1"] = "Регистър на исканията (пример)"
    ws.merge_cells("A1:F1")
    ws["F2"] = "=MAX(A6:A12)"
    for col, text in HEADERS.items():
        ws[f"{col}5"] = text
    for r in range(6, 13):
        ws[f"J{r}"] = f'=IF(I{r}="","",I{r})'
        ws[f"M{r}"] = f"=X{r}*1"
        ws[f"Q{r}"] = f"=M{r}+N{r}"
        ws[f"S{r}"] = f"=Q{r}*1.2+O{r}"
    for i in range(filled_rows):
        r = 6 + i
        ws[f"A{r}"] = i + 1
        ws[f"B{r}"] = date(2026, 1, 10 + i)
        ws[f"B{r}"].number_format = "DD.MM.YYYY"
        ws[f"C{r}"] = f"00000{i}"
        ws[f"X{r}"] = 100
    ws.print_area = "A1:S12"
    wb.defined_names["Registar"] = DefinedName("Registar", attr_text="'Регистър'!$A$5:$S$12")
    dv = DataValidation(type="list", formula1='"СМР,Доставка"', allow_blank=True)
    ws.add_data_validation(dv)
    dv.add("K6:K12")
    other = wb.create_sheet("Справка")
    other["A1"] = "=SUM('Регистър'!S6:S12)"
    if image:
        buf = io.BytesIO()
        Image.new("RGB", (40, 20), "red").save(buf, format="PNG")
        buf.seek(0)
        ws.add_image(XlImage(buf), "U2")
    out = io.BytesIO()
    wb.save(out)
    return out.getvalue()


RECORD = {
    "number_display": "ТЕСТ-0003",
    "fields": {
        "invoice_date": {"value": "2026-03-05"},
        "invoice_number": {"value": "0000004711"},
        "client_name": {"value": "Възложител Пример АД"},
        "supplier_name": {"value": "Изпълнител Пример ЕООД & Ко <тест>"},
        "budget_article": {"value": "02-100"},
        "payment_type": {"value": "СМР"},
        "advance_applied": {"state": "known", "value": "2500.00"},
        "retention": {"state": "known", "value": "500.00"},
        "work_amount_effective": {"state": "known", "value": "12500.00"},
        "adjustments": [],
    },
}


def test_template_inspection_finds_the_next_empty_row_not_a_latest_number_cell() -> None:
    report = inspect_template(_template(filled_rows=2), CFG)
    assert report.ok, report.problems
    assert report.next_row == 8


def test_header_mismatch_and_missing_formulas_block_the_export() -> None:
    cfg = {**CFG, "header_fingerprint": {"A": "Нещо друго"}}
    assert inspect_template(_template(), cfg).problems[0]["code"] == "header_mismatch"
    cfg = {**CFG, "formula_columns": ["J", "R"]}
    codes = [p["code"] for p in inspect_template(_template(), cfg).problems]
    assert "formula_missing" in codes


def test_unverified_or_incomplete_mapping_blocks_the_official_export() -> None:
    codes = [p["code"] for p in inspect_template(_template(), {**CFG, "mapping_verified": False}).problems]
    assert codes == ["mapping_not_verified"]
    columns = {k: v for k, v in CFG["columns"].items() if k != "work_amount"}
    codes = [p["code"] for p in inspect_template(_template(), {**CFG, "columns": columns}).problems]
    assert "mapping_incomplete" in codes


def test_rows_past_the_supported_range_are_refused() -> None:
    report = inspect_template(_template(filled_rows=7), CFG)
    assert [p["code"] for p in report.problems] == ["register_full"]
    with pytest.raises(WorkbookError) as info:
        fill_request(_template(filled_rows=7), CFG, RECORD)
    assert info.value.code == "register_full"


def test_fill_writes_only_mapped_cells_and_preserves_everything_else() -> None:
    before = _template(filled_rows=2)
    after, row = fill_request(before, CFG, RECORD)
    assert row == 8
    wb = load_workbook(io.BytesIO(after))
    ws = wb["Регистър"]
    assert ws["A8"].value == "ТЕСТ-0003"
    assert ws["C8"].value == "0000004711"  # text, leading zeros intact
    assert ws["B8"].value == datetime(2026, 3, 5)
    assert ws["G8"].value == "Изпълнител Пример ЕООД & Ко <тест>"
    assert ws["N8"].value == -2500 and ws["O8"].value == -500
    assert ws["X8"].value == 12500
    assert ws["M8"].value == "=X8*1"  # formula untouched
    assert ws["S8"].value == "=Q8*1.2+O8"
    assert wb["Справка"]["A1"].value == "=SUM('Регистър'!S6:S12)"
    assert ws.print_area
    assert "Registar" in wb.defined_names
    assert len(ws.data_validations.dataValidation) == 1
    zb, za = zipfile.ZipFile(io.BytesIO(before)), zipfile.ZipFile(io.BytesIO(after))
    media = [n for n in zb.namelist() if n.startswith("xl/media/")]
    assert media and all(zb.read(n) == za.read(n) for n in media)
    assert 'fullCalcOnLoad="1"' in za.read("xl/workbook.xml").decode()


def test_reissue_overwrites_its_own_row_only() -> None:
    first, row = fill_request(_template(filled_rows=2), CFG, RECORD)
    changed = {**RECORD, "fields": {**RECORD["fields"], "invoice_number": {"value": "0000004712"}}}
    second, row2 = fill_request(first, CFG, changed, row=row)
    assert row2 == row
    assert load_workbook(io.BytesIO(second))["Регистър"][f"C{row}"].value == "0000004712"
    other = {**RECORD, "number_display": "ТЕСТ-0099"}
    with pytest.raises(WorkbookError) as info:
        fill_request(first, CFG, other, row=row)
    assert info.value.code == "row_taken"


def test_verification_notices_an_unexpected_change() -> None:
    before = _template()
    values = {"C": CellValue("text", "1")}
    after = write_row(before, "Регистър", 7, values)
    assert verify_write(before, after, "Регистър", 7, values) == []
    tampered = write_row(after, "Регистър", 6, {"A": CellValue("number", 42)})
    problems = verify_write(before, tampered, "Регистър", 7, values)
    assert any(p.startswith("cell_changed") for p in problems)


def test_patch_handles_missing_and_self_closing_rows_and_prefixed_xml() -> None:
    xml = (
        '<x:worksheet xmlns:x="http://schemas.openxmlformats.org/spreadsheetml/2006/main">'
        '<x:sheetData><x:row r="2" spans="1:3"><x:c r="A2"><x:v>1</x:v></x:c></x:row>'
        '<x:row r="4"/></x:sheetData></x:worksheet>'
    )
    out = patch_row(xml, 3, {"B": CellValue("text", "нов")})
    assert out.index('r="2"') < out.index('<x:row r="3">') < out.index('r="4"')
    assert '<x:c r="B3" t="inlineStr"><x:is><x:t xml:space="preserve">нов</x:t></x:is></x:c>' in out
    out = patch_row(out, 4, {"C": CellValue("number", 5), "A": CellValue("date", date(2026, 1, 2))})
    assert '<x:row r="4"><x:c r="A4"><x:v>46024</x:v></x:c><x:c r="C4"><x:v>5</x:v></x:c></x:row>' in out
    out = patch_row(out, 2, {"C": CellValue("number", 7)})
    assert 'spans="1:3"' in out and '<x:c r="C2"><x:v>7</x:v></x:c>' in out


def test_row_values_follow_the_profile_mapping_and_signs() -> None:
    values = row_values(RECORD, CFG)
    assert values["A"] == CellValue("text", "ТЕСТ-0003")
    assert values["N"].value == -2500
    assert "K" in values and values["K"].value == "СМР"
    numeric = row_values({**RECORD, "number_display": "41"}, CFG)
    assert numeric["A"] == CellValue("number", 41)
