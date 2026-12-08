"""Upstream security fixes ported to this fork (AUD-111), where upstream left no test.

Upstream ships tests for the SQL-comment scan, the linear request regexes and
the strict BOQ number parse; they come over with the fixes. Two of the fixes
had none:

* The KYC ``document_type`` check used ``re.match`` with a ``^...$`` pattern,
  and ``$`` also matches before a trailing newline, so ``"passport\\n"`` passed
  and was stored as the document type.
* Error text: the Turkish e-invoice reader returned ``str(exc)`` of whatever
  it caught. A validation problem is now spelled out field by field, and
  anything else is logged and reported without the exception's text.
"""

from __future__ import annotations

import re

import pytest

from app.modules.property_dev import portal_router
from app.modules.property_dev.portal_schemas import _KYC_DOC_TYPE_PATTERN


@pytest.mark.parametrize("value", ["passport\n", "national_id\n"])
def test_a_trailing_newline_does_not_pass_as_a_kyc_document_type(value: str) -> None:
    assert re.match(_KYC_DOC_TYPE_PATTERN, value), "the old check would have let this through"
    assert not re.fullmatch(_KYC_DOC_TYPE_PATTERN, value)


def test_the_upload_route_checks_the_whole_value() -> None:
    import inspect

    source = inspect.getsource(portal_router.upload_kyc_document)
    assert "re.fullmatch(_KYC_DOC_TYPE_PATTERN, document_type)" in source
    assert "re.match(_KYC_DOC_TYPE_PATTERN" not in source


def test_an_unreadable_einvoice_block_is_reported_without_echoing_it() -> None:
    from app.modules.finance.einvoice_tr import TR_BLOCK_KEY, read_tr_fields

    # str(ValidationError) repeats the input ("input_value='...'"), so the old
    # reader handed whatever the block held back to the caller.
    stored = "/srv/app/private/einvoice-dump.json"
    _fields, problem = read_tr_fields({"einvoice": {TR_BLOCK_KEY: stored}})
    assert problem
    assert stored not in problem
    assert "input_value" not in problem


def test_a_field_problem_is_named_by_its_field() -> None:
    from app.modules.finance.einvoice_tr import TR_BLOCK_KEY, TrEInvoiceFields, read_tr_fields

    field = next(iter(TrEInvoiceFields.model_fields))
    _fields, problem = read_tr_fields({"einvoice": {TR_BLOCK_KEY: {field: object()}}})
    assert problem.startswith(f"{field}:")


def test_vector_indexing_errors_keep_the_exception_out_of_the_response() -> None:
    """The /vector/index route reported ``f"Vector indexing failed: {exc}"``; the text now stays in the log."""
    import ast
    import inspect
    import textwrap

    from app.modules.costs import router as costs_router

    tree = ast.parse(textwrap.dedent(inspect.getsource(costs_router.vectorize_region)))
    caught = {h.name for h in ast.walk(tree) if isinstance(h, ast.ExceptHandler) and h.name}
    echoed = [
        ast.unparse(node)
        for node in ast.walk(tree)
        if isinstance(node, ast.JoinedStr)
        and any(isinstance(n, ast.Name) and n.id in caught for v in node.values for n in ast.walk(v))
    ]
    assert caught, "vectorize_region should still handle vector backend failures"
    assert echoed == []
