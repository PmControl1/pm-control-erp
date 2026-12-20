"""Write one request into a copy of a project's register workbook, and prove nothing else moved.

The register is somebody's long-lived workbook with formulas, print areas,
named ranges, styles and sometimes images. A load-and-save round trip through
openpyxl drops some of those (charts, shapes, extensions it does not model), so
this module never saves a workbook through openpyxl. It reads with openpyxl to
inspect, and writes by patching the XML of the one row it fills, inside the
OOXML zip. Every other part of the file is copied byte for byte, and the
written file is opened again and compared with the original cell by cell.

Rules that hold for every write:

* only columns the profile maps are written, never a protected formula column;
* the target row must lie inside the profile's supported rows; past the last
  supported row the export is refused rather than spilling past a formula's
  lookup range;
* the next row is found by looking for the first empty row, never by reading a
  "latest number" cell, which is not safe under concurrent edits;
* Excel is told to recalculate on open (``fullCalcOnLoad``), since formulas
  that depend on the new row are not evaluated here.
"""

from __future__ import annotations

import io
import re
import zipfile
from dataclasses import dataclass, field
from datetime import date, datetime
from decimal import Decimal
from typing import Any
from xml.sax.saxutils import escape

_EXCEL_EPOCH = date(1899, 12, 30)
_CONTROL = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f]")


def col_index(col: str) -> int:
    n = 0
    for ch in col.upper():
        n = n * 26 + (ord(ch) - 64)
    return n


def col_letter(index: int) -> str:
    out = ""
    while index:
        index, rem = divmod(index - 1, 26)
        out = chr(65 + rem) + out
    return out


@dataclass(frozen=True)
class CellValue:
    kind: str  # "text" | "number" | "date"
    value: Any


@dataclass
class TemplateReport:
    worksheet: str = ""
    next_row: int | None = None
    problems: list[dict[str, str]] = field(default_factory=list)

    @property
    def ok(self) -> bool:
        return not self.problems

    def to_json(self) -> dict[str, Any]:
        return {"worksheet": self.worksheet, "next_row": self.next_row, "problems": self.problems, "ok": self.ok}


class WorkbookError(RuntimeError):
    def __init__(self, code: str, message: str, params: dict[str, str] | None = None) -> None:
        super().__init__(message)
        self.code = code
        self.params = params or {}


def _norm(text: Any) -> str:
    return " ".join(str(text or "").split()).casefold()


def _load(xlsx: bytes) -> Any:
    from openpyxl import load_workbook

    try:
        return load_workbook(io.BytesIO(xlsx), data_only=False, keep_links=True)
    except Exception as exc:  # noqa: BLE001
        raise WorkbookError("workbook_unreadable", "The workbook could not be opened") from exc


def inspect_template(xlsx: bytes, cfg: dict[str, Any], *, require_verified: bool = True) -> TemplateReport:
    """Check a workbook against the profile's register settings and find the next row."""
    report = TemplateReport()
    wb = _load(xlsx)
    name = cfg.get("worksheet") or wb.sheetnames[0]
    report.worksheet = name
    if name not in wb.sheetnames:
        report.problems.append({"code": "worksheet_missing", "worksheet": name})
        return report
    ws = wb[name]
    header_row = int(cfg.get("header_row") or 0)
    for col, expected in (cfg.get("header_fingerprint") or {}).items():
        if not header_row:
            report.problems.append({"code": "header_row_missing"})
            break
        found = ws[f"{col}{header_row}"].value
        if _norm(expected) not in _norm(found):
            report.problems.append(
                {"code": "header_mismatch", "column": col, "expected": str(expected), "found": str(found or "")}
            )

    columns: dict[str, str] = cfg.get("columns") or {}
    if not columns:
        report.problems.append({"code": "no_columns_mapped"})
        return report
    formula_cols = [c.upper() for c in cfg.get("formula_columns") or []]
    first, last = int(cfg.get("first_row") or 2), int(cfg.get("last_row") or 1000)
    number_col = columns.get("request_number") or next(iter(columns.values()))
    written = sorted(set(columns.values()))

    next_row = None
    for row in range(first, last + 1):
        if ws[f"{number_col}{row}"].value in (None, ""):
            if all(_is_blank(ws[f"{c}{row}"].value) for c in written):
                next_row = row
                break
    if next_row is None:
        report.problems.append({"code": "register_full", "last_row": str(last)})
        return report
    report.next_row = next_row

    for col in formula_cols:
        value = ws[f"{col}{next_row}"].value
        if not (isinstance(value, str) and value.startswith("=")) and type(value).__name__ not in (
            "ArrayFormula",
            "DataTableFormula",
        ):
            report.problems.append({"code": "formula_missing", "column": col, "row": str(next_row)})
    for col in written:
        value = ws[f"{col}{next_row}"].value
        if isinstance(value, str) and value.startswith("="):
            report.problems.append({"code": "target_has_formula", "column": col, "row": str(next_row)})
    if "work_amount" not in columns:
        report.problems.append({"code": "mapping_incomplete", "field": "work_amount"})
    if require_verified and not cfg.get("mapping_verified"):
        report.problems.append({"code": "mapping_not_verified"})
    return report


def _is_blank(value: Any) -> bool:
    return value is None or (isinstance(value, str) and not value.strip())


def row_values(record: dict[str, Any], cfg: dict[str, Any]) -> dict[str, CellValue]:
    """The cells a frozen request fills, by column letter."""
    columns: dict[str, str] = cfg.get("columns") or {}
    signs: dict[str, int] = cfg.get("signs") or {}
    multiplier = Decimal(str(cfg.get("work_amount_multiplier") or "1"))
    fields = record.get("fields") or {}

    def text(name: str) -> str:
        return str((fields.get(name) or {}).get("value") or "")

    def money(name: str) -> Decimal | None:
        f = fields.get(name) or {}
        if f.get("state") == "known" and f.get("value") not in (None, ""):
            return Decimal(str(f["value"]))
        if f.get("state") == "absent":
            return Decimal("0")
        return None

    adjustments = sum((Decimal(str(a.get("amount"))) for a in fields.get("adjustments") or []), Decimal("0"))
    number_display = str(record.get("number_display") or record.get("draft_reference") or "")
    available: dict[str, CellValue | None] = {
        "request_number": CellValue("number", int(number_display))
        if number_display.isdigit()
        else CellValue("text", number_display),
        "invoice_date": _date_cell(text("invoice_date")),
        "invoice_number": CellValue("text", text("invoice_number")),
        "client": CellValue("text", text("client_name")),
        "subproject": CellValue("text", text("subproject")),
        "requester": CellValue("text", text("requester")),
        "supplier": CellValue("text", text("supplier_name")),
        "supplier_eik": CellValue("text", text("supplier_eik")),
        "description": CellValue("text", text("description")),
        "budget_article": CellValue("text", text("budget_article")),
        "payment_type": CellValue("text", text("payment_type")),
        "act_numbers": CellValue("text", text("act_numbers")),
    }
    for name, source in (
        ("advance", "advance_applied"),
        ("guarantee", "retention"),
        ("tax_base", "tax_base"),
        ("vat_amount", "vat_amount"),
        ("invoice_gross", "invoice_gross"),
        ("payable", "payable"),
    ):
        value = money(source)
        available[name] = (
            None
            if value is None
            else CellValue("number", abs(value) * signs.get(name, 1) if name in ("advance", "guarantee") else value)
        )
    work = money("work_amount_effective")
    available["work_amount"] = None if work is None else CellValue("number", work * multiplier)
    available["bonus_penalty"] = (
        CellValue("number", adjustments * signs.get("bonus_penalty", 1)) if adjustments else None
    )

    out: dict[str, CellValue] = {}
    for key, col in columns.items():
        cell = available.get(key)
        if cell is None:
            continue
        if cell.kind == "text" and not str(cell.value):
            continue
        out[col] = cell
    return out


def _date_cell(iso: str) -> CellValue | None:
    try:
        return CellValue("date", date.fromisoformat(iso[:10]))
    except ValueError:
        return CellValue("text", iso) if iso else None


# ── Writing ──────────────────────────────────────────────────────────────────


def _sheet_part(zf: zipfile.ZipFile, sheet_name: str) -> str:
    workbook = zf.read("xl/workbook.xml").decode("utf-8")
    rels = zf.read("xl/_rels/workbook.xml.rels").decode("utf-8")
    rid = None
    for m in re.finditer(r"<(?:\w+:)?sheet\b([^>]*)/?>", workbook):
        attrs = m.group(1)
        name = re.search(r'\bname="([^"]*)"', attrs)
        if name and _unescape(name.group(1)) == sheet_name:
            r = re.search(r'\b\w+:id="([^"]*)"', attrs)
            rid = r.group(1) if r else None
            break
    if rid is None:
        raise WorkbookError("worksheet_missing", "The worksheet is not in the workbook", {"worksheet": sheet_name})
    for m in re.finditer(r"<(?:\w+:)?Relationship\b([^>]*)/?>", rels):
        attrs = m.group(1)
        if re.search(rf'\bId="{re.escape(rid)}"', attrs):
            target = re.search(r'\bTarget="([^"]*)"', attrs).group(1)  # type: ignore[union-attr]
            target = target.lstrip("/")
            return target if target.startswith("xl/") else f"xl/{target}"
    raise WorkbookError("worksheet_missing", "The worksheet part could not be found", {"worksheet": sheet_name})


def _unescape(text: str) -> str:
    return (
        text.replace("&lt;", "<")
        .replace("&gt;", ">")
        .replace("&quot;", '"')
        .replace("&apos;", "'")
        .replace("&amp;", "&")
    )


def _cell_xml(prefix: str, ref: str, cell: CellValue, style: str | None) -> str:
    s = f' s="{style}"' if style else ""
    if cell.kind == "text":
        text = escape(_CONTROL.sub("", str(cell.value)))
        return f'<{prefix}c r="{ref}"{s} t="inlineStr"><{prefix}is><{prefix}t xml:space="preserve">{text}</{prefix}t></{prefix}is></{prefix}c>'
    if cell.kind == "date":
        serial = (
            (cell.value - _EXCEL_EPOCH).days
            if isinstance(cell.value, date) and not isinstance(cell.value, datetime)
            else cell.value
        )
        return f'<{prefix}c r="{ref}"{s}><{prefix}v>{serial}</{prefix}v></{prefix}c>'
    value = cell.value
    number = format(value, "f") if isinstance(value, Decimal) else str(value)
    return f'<{prefix}c r="{ref}"{s}><{prefix}v>{number}</{prefix}v></{prefix}c>'


def patch_row(sheet_xml: str, row: int, values: dict[str, CellValue]) -> str:
    """Set cells of one row in a worksheet XML string, leaving every other byte as it was."""
    root = re.search(r"<(\w+:)?worksheet\b", sheet_xml)
    prefix = (root.group(1) or "") if root else ""
    p = re.escape(prefix)

    row_re = re.compile(rf'<{p}row\b(?=[^>]*\br="{row}")([^>]*?)(/>|>)')
    match = row_re.search(sheet_xml)
    if match is None:
        sheet_xml, match = _insert_row(sheet_xml, prefix, row), None
        match = row_re.search(sheet_xml)
        if match is None:
            raise WorkbookError("row_insert_failed", "The row could not be added")
    attrs, closing = match.group(1), match.group(2)
    if closing == "/>":
        start, end = match.start(), match.end()
        content_start = content_end = start + len(f"<{prefix}row{attrs}>")
        sheet_xml = sheet_xml[:start] + f"<{prefix}row{attrs}></{prefix}row>" + sheet_xml[end:]
    else:
        content_start = match.end()
        content_end = sheet_xml.index(f"</{prefix}row>", content_start)
    content = sheet_xml[content_start:content_end]

    cell_re = re.compile(rf"<{p}c\b([^>]*?)(?:/>|>.*?</{p}c>)", re.DOTALL)
    cells: list[tuple[int, str]] = []
    for m in cell_re.finditer(content):
        ref = re.search(r'\br="([A-Z]+)\d+"', m.group(1))
        cells.append((col_index(ref.group(1)) if ref else 0, m.group(0)))

    by_col = {idx: xml for idx, xml in cells}
    for col, cell in values.items():
        idx = col_index(col)
        old = by_col.get(idx)
        style = None
        if old is not None:
            sm = re.search(r'\bs="(\d+)"', old.split(">", 1)[0])
            style = sm.group(1) if sm else None
        if style is None:
            # A blank row often has no cell yet; the rows above carry the
            # column's format (a date format above all), so borrow it.
            style = _style_above(sheet_xml, prefix, col, row)
        by_col[idx] = _cell_xml(prefix, f"{col}{row}", cell, style)
    new_content = "".join(by_col[i] for i in sorted(by_col))
    if not cells and content.strip() and not cell_re.search(content):
        new_content = content + new_content  # keep anything unexpected that is not a cell
    sheet_xml = sheet_xml[:content_start] + new_content + sheet_xml[content_end:]

    # Widen the row's span hint and the sheet's dimension if the row now reaches further.
    cols = sorted(by_col)
    if cols and cols[0] > 0:
        span = f"{cols[0]}:{cols[-1]}"
        sheet_xml = re.sub(
            rf'(<{p}row\b(?=[^>]*\br="{row}")[^>]*?\bspans=")([^"]*)(")',
            lambda m: m.group(1) + _merge_span(m.group(2), span) + m.group(3),
            sheet_xml,
            count=1,
        )
    return sheet_xml


def _style_above(sheet_xml: str, prefix: str, col: str, row: int, depth: int = 50) -> str | None:
    """The style of the nearest cell above in the same column, if one is styled."""
    p = re.escape(prefix)
    for r in range(row - 1, max(0, row - depth), -1):
        m = re.search(rf'<{p}c\b(?=[^>]*\br="{col}{r}")([^>]*)', sheet_xml)
        if m:
            sm = re.search(r'\bs="(\d+)"', m.group(1))
            if sm:
                return sm.group(1)
    return None


def _merge_span(existing: str, new: str) -> str:
    try:
        a0, a1 = (int(x) for x in existing.split(":"))
        b0, b1 = (int(x) for x in new.split(":"))
        return f"{min(a0, b0)}:{max(a1, b1)}"
    except ValueError:
        return new


def _insert_row(sheet_xml: str, prefix: str, row: int) -> str:
    p = re.escape(prefix)
    empty = re.search(rf"<{p}sheetData\s*/>", sheet_xml)
    new_row = f'<{prefix}row r="{row}"></{prefix}row>'
    if empty:
        return (
            sheet_xml[: empty.start()] + f"<{prefix}sheetData>{new_row}</{prefix}sheetData>" + sheet_xml[empty.end() :]
        )
    data_start = re.search(rf"<{p}sheetData\b[^>]*>", sheet_xml)
    data_end = sheet_xml.find(f"</{prefix}sheetData>")
    if data_start is None or data_end < 0:
        raise WorkbookError("sheet_data_missing", "The worksheet has no sheetData")
    for m in re.finditer(rf'<{p}row\b[^>]*\br="(\d+)"', sheet_xml[data_start.end() : data_end]):
        if int(m.group(1)) > row:
            at = data_start.end() + m.start()
            return sheet_xml[:at] + new_row + sheet_xml[at:]
    return sheet_xml[:data_end] + new_row + sheet_xml[data_end:]


def _force_recalc(workbook_xml: str) -> str:
    """Ask Excel to recalculate every formula when the file is opened."""
    root = re.search(r"<(\w+:)?workbook\b", workbook_xml)
    prefix = (root.group(1) or "") if root else ""
    p = re.escape(prefix)
    calc = re.search(rf"<{p}calcPr\b([^>]*?)(/?)>", workbook_xml)
    if calc:
        attrs = calc.group(1)
        if "fullCalcOnLoad" in attrs:
            attrs = re.sub(r'fullCalcOnLoad="[^"]*"', 'fullCalcOnLoad="1"', attrs)
        else:
            attrs += ' fullCalcOnLoad="1"'
        return workbook_xml[: calc.start()] + f"<{prefix}calcPr{attrs}{calc.group(2)}>" + workbook_xml[calc.end() :]
    end = workbook_xml.find(f"</{prefix}workbook>")
    # calcPr belongs after sheets/definedNames; before the closing tag is valid for a workbook
    # without the later optional elements, and Excel accepts it there.
    later = re.search(
        rf"<{p}(oleSize|customWorkbookViews|pivotCaches|smartTagPr|smartTagTypes|webPublishing|fileRecoveryPr|webPublishObjects|extLst)\b",
        workbook_xml,
    )
    at = later.start() if later else end
    return workbook_xml[:at] + f'<{prefix}calcPr fullCalcOnLoad="1"/>' + workbook_xml[at:]


def write_row(xlsx: bytes, sheet_name: str, row: int, values: dict[str, CellValue]) -> bytes:
    """A new workbook with one row filled. Other zip entries are copied unchanged."""
    src = zipfile.ZipFile(io.BytesIO(xlsx))
    part = _sheet_part(src, sheet_name)
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w") as dst:
        for info in src.infolist():
            data = src.read(info.filename)
            if info.filename == part:
                data = patch_row(data.decode("utf-8"), row, values).encode("utf-8")
            elif info.filename == "xl/workbook.xml":
                data = _force_recalc(data.decode("utf-8")).encode("utf-8")
            elif info.filename == "xl/calcChain.xml":
                pass  # untouched: no formula cell is added or removed
            new_info = zipfile.ZipInfo(info.filename, date_time=info.date_time)
            new_info.compress_type = info.compress_type
            new_info.external_attr = info.external_attr
            new_info.create_system = info.create_system
            dst.writestr(new_info, data)
    return out.getvalue()


# ── Checking ─────────────────────────────────────────────────────────────────


def verify_write(before: bytes, after: bytes, sheet_name: str, row: int, values: dict[str, CellValue]) -> list[str]:
    """Everything except the written cells is as it was; the written cells hold what was meant."""
    problems: list[str] = []
    zb, za = zipfile.ZipFile(io.BytesIO(before)), zipfile.ZipFile(io.BytesIO(after))
    part = _sheet_part(zb, sheet_name)
    names_b, names_a = zb.namelist(), za.namelist()
    if names_b != names_a:
        problems.append("zip_entries_changed")
    for name in names_b:
        if name in (part, "xl/workbook.xml") or name not in names_a:
            continue
        if zb.read(name) != za.read(name):
            problems.append(f"part_changed:{name}")

    wb_b, wb_a = _load(before), _load(after)
    if wb_b.sheetnames != wb_a.sheetnames:
        problems.append("sheets_changed")
        return problems
    if _defined_names(wb_b) != _defined_names(wb_a):
        problems.append("defined_names_changed")
    targets = {(row, col_index(c)) for c in values}
    for name in wb_b.sheetnames:
        sb, sa = wb_b[name], wb_a[name]
        if (sb.print_area or None) != (sa.print_area or None):
            problems.append(f"print_area_changed:{name}")
        if sorted(str(r) for r in sb.merged_cells.ranges) != sorted(str(r) for r in sa.merged_cells.ranges):
            problems.append(f"merged_cells_changed:{name}")
        if sorted(sb.tables.keys()) != sorted(sa.tables.keys()):
            problems.append(f"tables_changed:{name}")
        max_row, max_col = max(sb.max_row, sa.max_row), max(sb.max_column, sa.max_column)
        for r in range(1, max_row + 1):
            for c in range(1, max_col + 1):
                if name == sheet_name and (r, c) in targets:
                    continue
                vb, va = sb.cell(r, c).value, sa.cell(r, c).value
                if str(vb) != str(va):
                    problems.append(f"cell_changed:{name}!{col_letter(c)}{r}")
                    if len(problems) > 20:
                        return problems
                elif name == sheet_name and r == row and sb.cell(r, c).style_id != sa.cell(r, c).style_id:
                    problems.append(f"style_changed:{name}!{col_letter(c)}{r}")
    ws = wb_a[sheet_name]
    for col, cell in values.items():
        got = ws[f"{col}{row}"].value
        if cell.kind == "text":
            ok = str(got) == str(cell.value)
        elif cell.kind == "date":
            ok = (isinstance(got, datetime) and got.date() == cell.value) or got == (cell.value - _EXCEL_EPOCH).days
        else:
            try:
                ok = Decimal(str(got)) == Decimal(str(cell.value))
            except ArithmeticError:
                ok = False
        if not ok:
            problems.append(f"written_value_differs:{col}{row}")
    return problems


def _defined_names(wb: Any) -> list[tuple[str, str]]:
    try:
        return sorted((str(k), str(v.attr_text)) for k, v in wb.defined_names.items())
    except Exception:  # noqa: BLE001 - older openpyxl shape
        return sorted((str(d.name), str(d.attr_text)) for d in getattr(wb.defined_names, "definedName", []))


def find_number_row(xlsx: bytes, cfg: dict[str, Any], number: str) -> int | None:
    """The row that already carries this request number, if any (a publish that succeeded before)."""
    col = (cfg.get("columns") or {}).get("request_number")
    if not col or not number:
        return None
    wb = _load(xlsx)
    name = cfg.get("worksheet") or wb.sheetnames[0]
    if name not in wb.sheetnames:
        return None
    ws = wb[name]
    first, last = int(cfg.get("first_row") or 2), int(cfg.get("last_row") or 1000)
    for row in range(first, last + 1):
        if str(ws[f"{col}{row}"].value or "").strip() == number.strip():
            return row
    return None


def fill_request(
    xlsx: bytes,
    cfg: dict[str, Any],
    record: dict[str, Any],
    *,
    row: int | None = None,
    require_verified: bool = True,
) -> tuple[bytes, int]:
    """Inspect, write a row, verify. Returns the new workbook and the row it used.

    ``row`` is given only when re-issuing a request that already owns a row in
    this workbook; that row is overwritten only if it still carries this
    request's number, so a row somebody else filled in the meantime is never
    touched.
    """
    report = inspect_template(xlsx, cfg, require_verified=require_verified)
    blocking = [p for p in report.problems if not (row is not None and p["code"] == "register_full")]
    if blocking:
        first = blocking[0]
        raise WorkbookError(
            first["code"], "The register cannot be written", {k: v for k, v in first.items() if k != "code"}
        )
    values = row_values(record, cfg)
    if not values:
        raise WorkbookError("nothing_to_write", "No mapped column has a value")
    target = report.next_row
    if row is not None:
        first, last = int(cfg.get("first_row") or 2), int(cfg.get("last_row") or 1000)
        if not first <= row <= last:
            raise WorkbookError(
                "row_out_of_range", "The request's row is outside the supported rows", {"row": str(row)}
            )
        number_col = (cfg.get("columns") or {}).get("request_number")
        if number_col:
            ws = _load(xlsx)[report.worksheet]
            current = ws[f"{number_col}{row}"].value
            expected = values.get(number_col)
            if current not in (None, "") and expected is not None and str(current) != str(expected.value):
                raise WorkbookError("row_taken", "The request's row now holds another number", {"row": str(row)})
        target = row
    assert target is not None
    after = write_row(xlsx, report.worksheet, target, values)
    problems = verify_write(xlsx, after, report.worksheet, target, values)
    if problems:
        raise WorkbookError(
            "verification_failed", "The written workbook did not match", {"problems": ", ".join(problems[:5])}
        )
    return after, target
