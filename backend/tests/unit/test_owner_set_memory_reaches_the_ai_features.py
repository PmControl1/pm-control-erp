"""What a user asked the assistant to remember reaches the AI features that write for them.

Memory used to reach the ERP chat only: an estimate, a change-order draft, a
BOQ suggestion or the project advisor never saw it (AUD-104). It now goes into
the system prompt of the features that write for, or talk with, one person,
while the owner has memory on. Extraction, matching and anything cached for
everyone stay without it, and the advisor's response cache can no longer hand
one person's memory-shaped answer to another.
"""

from __future__ import annotations

import ast
import contextlib
import inspect
import textwrap
import uuid
from pathlib import Path
from types import SimpleNamespace

import pytest

from app.modules.ai import ai_client, workspace

_BACKEND = Path(__file__).resolve().parents[2]

ALICE = uuid.UUID("00000000-0000-4000-8000-0000000000a1")
BOB = uuid.UUID("00000000-0000-4000-8000-0000000000b2")


def _memories(*texts: str) -> list[SimpleNamespace]:
    return [SimpleNamespace(content=t) for t in texts]


@pytest.fixture
def saved(monkeypatch: pytest.MonkeyPatch) -> dict[uuid.UUID, list[SimpleNamespace]]:
    """Memories per user, served without a database."""
    store: dict[uuid.UUID, list[SimpleNamespace]] = {}

    @contextlib.asynccontextmanager
    async def _session():
        yield object()

    async def _list(_session, user_id, limit=None):
        return list(store.get(user_id, []))[:limit]

    import app.database

    monkeypatch.setattr(app.database, "async_session_factory", _session)
    monkeypatch.setattr(workspace, "list_memories", _list)
    monkeypatch.setattr(workspace, "memory_enabled", lambda: True)
    return store


# ── The block ────────────────────────────────────────────────────────────────


def test_the_block_lists_the_newest_entries_that_fit_the_budget() -> None:
    block = workspace.memory_context_block(_memories("Prices in BGN", "x" * 50, "Uses Eurocode 2"), budget=60)
    assert workspace.MEMORY_HEADER in block
    assert "- Prices in BGN" in block
    assert "Uses Eurocode 2" not in block  # past the budget
    assert "do not quote" in block


def test_no_memories_add_nothing() -> None:
    assert workspace.memory_context_block([]) == ""
    assert workspace.memory_context_block(_memories("", "  ")) == ""


# ── Adding it to a prompt ────────────────────────────────────────────────────


async def test_a_users_memory_joins_the_feature_prompt(saved) -> None:
    saved[ALICE] = _memories("Our estimates use Bulgarian rates")
    system = await workspace.with_user_memory("You estimate building works.", ALICE)
    assert system.startswith("You estimate building works.")
    assert "Our estimates use Bulgarian rates" in system


async def test_the_owner_turning_memory_off_keeps_it_out(saved, monkeypatch: pytest.MonkeyPatch) -> None:
    saved[ALICE] = _memories("Our estimates use Bulgarian rates")
    monkeypatch.setattr(workspace, "memory_enabled", lambda: False)
    assert await workspace.with_user_memory("S", ALICE) == "S"


async def test_no_user_or_a_prompt_that_already_has_memory_is_left_alone(saved) -> None:
    saved[ALICE] = _memories("Our estimates use Bulgarian rates")
    assert await workspace.with_user_memory("S", None) == "S"
    assert await workspace.with_user_memory("S", "not-a-uuid") == "S"
    chat = "S" + workspace.memory_prompt_block(_memories("earlier"))
    assert await workspace.with_user_memory(chat, ALICE) == chat


async def test_memory_that_cannot_be_read_never_fails_the_feature(monkeypatch: pytest.MonkeyPatch) -> None:
    import app.database

    def _broken():
        raise RuntimeError("database is down")

    monkeypatch.setattr(app.database, "async_session_factory", _broken)
    monkeypatch.setattr(workspace, "memory_enabled", lambda: True)
    assert await workspace.with_user_memory("S", ALICE) == "S"


# ── Through the dispatcher ───────────────────────────────────────────────────


@pytest.fixture
def sent_system(monkeypatch: pytest.MonkeyPatch) -> list[str]:
    seen: list[str] = []

    async def _fake_anthropic(api_key, system, prompt, *args, **kwargs):
        seen.append(system)
        return "ok", 1

    monkeypatch.setattr(ai_client, "call_anthropic", _fake_anthropic)
    monkeypatch.setattr(workspace, "_current", None)
    return seen


async def test_call_ai_sends_the_memory_of_the_user_it_writes_for(saved, sent_system) -> None:
    saved[ALICE] = _memories("Our estimates use Bulgarian rates")
    await ai_client.call_ai("anthropic", "k", "S", "P", memory_for=ALICE)
    assert "Our estimates use Bulgarian rates" in sent_system[-1]


async def test_call_ai_without_a_user_sends_no_memory(saved, sent_system) -> None:
    saved[ALICE] = _memories("Our estimates use Bulgarian rates")
    await ai_client.call_ai("anthropic", "k", "S", "P")
    assert workspace.MEMORY_HEADER not in sent_system[-1]


# ── The advisor's response cache ─────────────────────────────────────────────


async def test_the_advisor_cache_never_serves_one_users_memory_to_another(
    saved, monkeypatch: pytest.MonkeyPatch
) -> None:
    from app.modules.project_intelligence import advisor

    saved[ALICE] = _memories("Alice reports in BGN")
    saved[BOB] = _memories("Bob reports in EUR")
    advisor._llm_cache.clear()

    async def _answer(*, system, **_kwargs):
        return ("BGN answer" if "BGN" in system else "EUR answer"), 1

    monkeypatch.setattr(ai_client, "call_ai", _answer)
    kwargs = {"operation": "chat", "provider": "anthropic", "api_key": "k", "model": None, "prompt": "P"}
    kwargs["max_tokens"] = 10
    assert await advisor._call_ai_logged(system="S", memory_for=str(ALICE), **kwargs) == "BGN answer"
    assert await advisor._call_ai_logged(system="S", memory_for=str(BOB), **kwargs) == "EUR answer"
    advisor._llm_cache.clear()


# ── Which features carry it ──────────────────────────────────────────────────

#: Features that write for, or talk with, one person: they pass ``memory_for``.
WRITES_FOR_A_PERSON = [
    ("app/modules/ai/router.py", "advisor_chat"),
    ("app/modules/ai/service.py", "quick_estimate"),
    ("app/modules/ai/service.py", "photo_estimate"),
    ("app/modules/ai/service.py", "file_estimate"),
    ("app/modules/boq/copilot_service.py", "chat"),
    ("app/modules/boq/router.py", "ai_chat_boq"),
    ("app/modules/boq/service.py", "_call_llm"),
    ("app/modules/changeorders/service.py", "ai_draft"),
    ("app/modules/project_intelligence/advisor.py", "generate_recommendations"),
    ("app/modules/project_intelligence/advisor.py", "explain_gap"),
    ("app/modules/project_intelligence/advisor.py", "answer_question"),
]

#: Extraction, matching, translation and shared or cached results: no memory.
READS_OR_SHARES = [
    ("app/modules/finance/invoice_capture_service.py", "_maybe_llm_extract"),
    ("app/modules/meetings/router.py", "_extract_with_ai"),
    ("app/modules/permits/service.py", "extract_conditions"),
    ("app/modules/phonelog/transcription.py", "extract_protocol"),
    ("app/modules/voice/service.py", "_extract_structured"),
    ("app/modules/clash_ai_triage/service.py", "_call_llm_with_retry"),
    ("app/modules/match_elements/matchers/llm.py", "rank"),
    ("app/core/match_service/reranker_ai.py", "rerank_top_k"),
    ("app/core/translation/llm_translator.py", "llm_translate"),
    ("app/modules/boq/router.py", "smart_import"),
]


def _function_source(path: str, name: str) -> str:
    source = (_BACKEND / path).read_text(encoding="utf-8")
    for node in ast.walk(ast.parse(source)):
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) and node.name == name:
            return ast.get_source_segment(source, node) or ""
    raise AssertionError(f"{path} has no function {name}")


@pytest.mark.parametrize(("path", "name"), WRITES_FOR_A_PERSON, ids=[f"{p}:{n}" for p, n in WRITES_FOR_A_PERSON])
def test_features_that_write_for_a_person_pass_their_memory(path: str, name: str) -> None:
    assert "memory_for=" in _function_source(path, name)


@pytest.mark.parametrize(("path", "name"), READS_OR_SHARES, ids=[f"{p}:{n}" for p, n in READS_OR_SHARES])
def test_extraction_and_shared_results_carry_no_memory(path: str, name: str) -> None:
    assert "memory_for" not in _function_source(path, name)


def test_call_ai_documents_when_to_pass_memory() -> None:
    doc = textwrap.dedent(inspect.getdoc(ai_client.call_ai) or "")
    assert "memory_for" in doc
    assert "cached" in doc
