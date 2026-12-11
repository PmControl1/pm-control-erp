"""Every AI assistant tool answers on the complete Bulgarian demo.

On a model element, the BIM viewer seeds the assistant with "what should I
know about this element on site ... quality or compliance issues". The model
then calls ``get_validation_results``, which unpacked the repository's plain
list of reports as ``(reports, total)`` and answered "Error: not enough values
to unpack (expected 2, got 1)" in any project with exactly one validation
report, the complete demo among them. ``run_validation`` read the same list
the same way, and ``search_cwicr_database`` unpacked a three-value search
result into two names, so it failed every time.

The complete demo fills nearly every module, which makes it the place to call
each tool the way the model does and require a real answer from all of them.
"""

from __future__ import annotations

from datetime import date

import pytest

from app.core.bulgarian_demo import install_bulgarian_demo
from app.modules.erp_chat.tools import TOOL_DEFINITIONS, TOOL_HANDLER_MAP

from .test_bulgarian_demo import _owner

TODAY = date(2026, 12, 10)


@pytest.fixture(autouse=True)
def _isolated_data_dir(monkeypatch, tmp_path):
    from app.core.storage import reset_storage_backend_cache

    monkeypatch.setenv("OE_DATA_DIR", str(tmp_path / "data"))
    reset_storage_backend_cache()
    yield
    reset_storage_backend_cache()


def _arguments(name: str, project_id: str) -> dict:
    """What the model sends: the project it is in, and a query where one is required."""
    definition = next(t for t in TOOL_DEFINITIONS if t.get("function", t)["name"] == name)
    spec = definition.get("function", definition)
    schema = spec.get("parameters") or spec.get("input_schema") or {}
    properties = schema.get("properties") or {}
    args: dict = {}
    if "project_id" in properties:
        args["project_id"] = project_id
    if "project_ids" in properties:
        args["project_ids"] = [project_id]
    if "query" in properties:
        args["query"] = "стена"
    if "content" in properties:
        args["content"] = "Предпочита кратки отговори."
    return args


async def test_every_tool_answers_on_the_complete_demo(pg_session, tmp_path):
    owner = await _owner(pg_session, role="editor")
    result = await install_bulgarian_demo(
        pg_session, owner.id, template_id="complete", today=TODAY, upload_base=tmp_path
    )
    project_id = str(result.project_id)

    failures = {}
    for name, handler in TOOL_HANDLER_MAP.items():
        answer = await handler(pg_session, _arguments(name, project_id), str(owner.id))
        if answer.get("renderer") == "error":
            failures[name] = answer.get("summary")
    assert failures == {}


async def test_validation_tools_read_the_demo_report(pg_session, tmp_path):
    owner = await _owner(pg_session, role="editor")
    result = await install_bulgarian_demo(
        pg_session, owner.id, template_id="complete", today=TODAY, upload_base=tmp_path
    )
    args = {"project_id": str(result.project_id)}
    found = await TOOL_HANDLER_MAP["get_validation_results"](pg_session, args, str(owner.id))
    assert found["summary"] == "1 validation report(s) found"
    assert found["data"]["total"] == 1 and len(found["data"]["reports"]) == 1
    latest = await TOOL_HANDLER_MAP["run_validation"](pg_session, args, str(owner.id))
    assert latest["renderer"] == "validation_dashboard"
    assert latest["data"]["total"] == 1
