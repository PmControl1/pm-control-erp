"""The administrator's connection test: read one page the server drew itself.

Only a synthetic page leaves the server here, so this works while real-document
processing is still switched off, which is the point: the key, the model id
and the structured-output call can be proven before any company scan is sent.
"""

from __future__ import annotations

import time
from typing import Any

from app.modules.iskania.anthropic_reader import ImagePart, ReaderError, TextPart, reader_from_settings
from app.modules.iskania.pages import READ_LONG_EDGE, fit, render_page, to_jpeg
from app.modules.iskania.prompts import READ_A_SYSTEM, SELF_TEST_NOTE
from app.modules.iskania.readings import READ_A_SCHEMA, ReadingA, check_page_coverage
from app.modules.iskania.schemas import SelfTestResponse
from app.modules.iskania.synthetic import SyntheticInvoice, invoice_pdf


async def run_self_test(settings: Any, reader: Any = None) -> SelfTestResponse:
    reader = reader or reader_from_settings(settings)
    model = str(getattr(settings, "iskania_model", ""))
    if reader is None:
        return SelfTestResponse(ok=False, model=model, error_code="no_key", message="No API key is configured")
    inv = SyntheticInvoice()
    jpeg = to_jpeg(fit(render_page(invoice_pdf(inv), 0), READ_LONG_EDGE))
    started = time.monotonic()
    try:
        answer, record = await reader.read(
            system=READ_A_SYSTEM,
            parts=[TextPart(SELF_TEST_NOTE), ImagePart(label="Page f1p1 (file 1, page 1)", jpeg=jpeg)],
            schema=READ_A_SCHEMA,
            model_cls=ReadingA,
            max_tokens=3000,
        )
        check_page_coverage(answer, ["f1p1"])
    except ReaderError as exc:
        return SelfTestResponse(ok=False, model=model, error_code=exc.code, message=exc.safe_message)
    except ValueError:
        return SelfTestResponse(
            ok=False, model=model, error_code="page_coverage", message="The answer did not cover the page"
        )
    page = answer.pages[0]
    read_ok = page.doc_type == "invoice" and page.doc_number.lstrip("0") == inv.number.lstrip("0")
    return SelfTestResponse(
        ok=read_ok,
        model=record.model,
        duration_ms=int((time.monotonic() - started) * 1000),
        error_code=None if read_ok else "unexpected_reading",
        message="The synthetic invoice was read"
        if read_ok
        else "The call worked but the synthetic invoice was misread",
    )
