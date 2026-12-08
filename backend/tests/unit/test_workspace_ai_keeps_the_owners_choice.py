"""Workspace AI: the owner's provider and model stay the owner's, and messages fit the setup.

AUD-102: the change-order AI draft, the progress-report narrative stored with a
report, and the clash-triage results named the owner's provider or model to
every employee.

AUD-103: under Workspace AI nobody but the owner has a key, yet the advisor told
people to "add your API key in Settings > AI" whenever the model did not
answer, the change-order draft said no key was configured when the provider had
merely failed, and plan reading answered "AI could not complete this request"
when the workspace model simply cannot read images.

AUD-105: the LLM reranker returned early whenever no personal settings were
passed, which is always the case under Workspace AI.

Every test installs a Workspace AI with a provider and model nobody else may
see, then asks as an employee and, where it matters, as the owner.
"""

from __future__ import annotations

import uuid
from datetime import UTC, datetime
from types import SimpleNamespace
from typing import Any

import pytest
from fastapi import HTTPException

from app.modules.ai import workspace

_PROVIDER = "private-provider"
_MODEL = "private-model"


@pytest.fixture
def shared_ai():
    previous = workspace.current()
    workspace.set_current(workspace.WorkspaceAI(_PROVIDER, "secret", _MODEL, "", True))
    yield
    workspace.set_current(previous)


@pytest.fixture
def owner_is(monkeypatch: pytest.MonkeyPatch):
    """Decide who the owner is without a users table."""

    def _set(owner: str | None) -> None:
        async def _is_owner_user(_session: Any, user_id: Any) -> bool:
            return owner is not None and str(user_id) == owner

        monkeypatch.setattr(workspace, "is_owner_user", _is_owner_user)

    return _set


# ── AUD-102: change-order AI draft ─────────────────────────────────────────


class _DraftService:
    async def ai_draft(self, **_kw: Any) -> dict[str, Any]:
        return {
            "title": "Extra rebar",
            "description": "",
            "reason_category": "client_request",
            "cost_impact": "100",
            "schedule_impact_days": 0,
            "currency": "EUR",
            "lines": [],
            "confidence": 70,
            "ai_used": True,
            "provider": _PROVIDER,
            "source_kind": "free_text",
            "source_id": None,
            "note": "",
        }


async def _draft_as(user_id: str, monkeypatch: pytest.MonkeyPatch) -> str:
    from app.modules.changeorders import router as co_router
    from app.modules.changeorders.schemas import AIDraftRequest

    async def _allowed(*_a: Any, **_k: Any) -> None:
        return None

    monkeypatch.setattr(co_router, "verify_project_access", _allowed)
    payload = AIDraftRequest(project_id=uuid.uuid4(), source_kind="free_text", source_text="add rebar", currency="EUR")
    response = await co_router.ai_draft_change_order(payload, user_id, object(), _perm=None, service=_DraftService())
    return response.provider


@pytest.mark.asyncio
async def test_an_employee_is_not_told_which_provider_drafted_the_change_order(
    shared_ai, owner_is, monkeypatch: pytest.MonkeyPatch
) -> None:
    owner = str(uuid.uuid4())
    owner_is(owner)
    assert await _draft_as(str(uuid.uuid4()), monkeypatch) == ""
    assert await _draft_as(owner, monkeypatch) == _PROVIDER


@pytest.mark.asyncio
async def test_a_personal_provider_is_still_shown_to_its_user(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(workspace, "_current", None)
    assert await _draft_as(str(uuid.uuid4()), monkeypatch) == _PROVIDER


# ── AUD-103: the change-order fallback note ─────────────────────────────────


def test_the_fallback_note_says_the_ai_failed_when_a_provider_was_there() -> None:
    from app.modules.changeorders.service import _heuristic_draft

    failed = _heuristic_draft("pour 10 m3 for 2000 EUR", "EUR", "free_text", None, ai_failed=True)["note"]
    no_key = _heuristic_draft("pour 10 m3 for 2000 EUR", "EUR", "free_text", None)["note"]
    assert "no AI provider key is configured" not in failed
    assert "could not draft" in failed
    assert "no AI provider key is configured" in no_key


@pytest.mark.asyncio
async def test_the_draft_reports_a_failed_provider_as_a_failure(shared_ai, monkeypatch: pytest.MonkeyPatch) -> None:
    from app.modules.ai import ai_client
    from app.modules.ai import repository as ai_repository
    from app.modules.changeorders.service import ChangeOrderService

    class _Repo:
        def __init__(self, _session: Any) -> None:
            pass

        async def get_by_id(self, *_a: Any) -> None:
            return None

        async def get_by_user_id(self, *_a: Any) -> None:
            return None

    async def _down(*_a: Any, **_k: Any) -> tuple[str, int]:
        raise TimeoutError("provider timed out")

    monkeypatch.setattr(ai_repository, "AISettingsRepository", _Repo)
    monkeypatch.setattr(ai_client, "call_ai", _down)
    service = ChangeOrderService.__new__(ChangeOrderService)
    service.session = SimpleNamespace()

    async def _currency(_pid: Any, currency: str) -> str:
        return currency or "EUR"

    service._resolve_currency = _currency  # type: ignore[method-assign]
    draft = await service.ai_draft(
        project_id=uuid.uuid4(),
        source_kind="free_text",
        source_text="pour 10 m3 for 2000 EUR",
        source_id=None,
        currency="EUR",
        user_id=str(uuid.uuid4()),
    )
    assert draft["ai_used"] is False
    assert "no AI provider key is configured" not in draft["note"]


# ── AUD-102: the progress-report narrative ─────────────────────────────────


async def _narrative(monkeypatch: pytest.MonkeyPatch) -> dict[str, Any] | None:
    from app.modules.ai_agents.agents import progress_reporter
    from app.modules.reporting.service import ReportingService

    async def _generate(_snapshot: Any, **_k: Any) -> dict[str, Any]:
        return {"text": "On track.", "confidence": 0.7, "ai_generated": True, "provider": _PROVIDER, "model": _MODEL}

    monkeypatch.setattr(progress_reporter, "generate_progress_narrative", _generate)
    service = ReportingService.__new__(ReportingService)
    return await service._build_ai_narrative({"header": {}})


@pytest.mark.asyncio
async def test_a_stored_report_narrative_does_not_name_the_workspace_model(
    shared_ai, monkeypatch: pytest.MonkeyPatch
) -> None:
    narrative = await _narrative(monkeypatch)
    assert narrative is not None
    assert narrative["text"] == "On track."
    assert _PROVIDER not in str(narrative) and _MODEL not in str(narrative)


@pytest.mark.asyncio
async def test_a_personal_setup_keeps_the_narrative_as_it_was(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(workspace, "_current", None)
    narrative = await _narrative(monkeypatch)
    assert narrative is not None and narrative["provider"] == _PROVIDER


# ── AUD-102: clash triage results ──────────────────────────────────────────


def _triage_row() -> Any:
    now = datetime.now(UTC)
    return SimpleNamespace(
        id=uuid.uuid4(),
        subject_type="clash",
        subject_id=uuid.uuid4(),
        clash_id=uuid.uuid4(),
        model_name=_MODEL,
        prompt_version="v1",
        category="real_design_flaw",
        confidence=0.8,
        severity_suggested="high",
        explanation="Pipe through beam.",
        suggested_action="reroute_pipe",
        model_evidence_used=[],
        tokens_used=10,
        cost_usd_estimate=0.0,
        created_by_user_id=uuid.uuid4(),
        created_at=now,
        updated_at=now,
    )


@pytest.mark.asyncio
async def test_clash_triage_history_hides_the_workspace_model_from_employees(
    shared_ai, owner_is, monkeypatch: pytest.MonkeyPatch
) -> None:
    from app.modules.clash_ai_triage import router as triage_router

    async def _project(*_a: Any) -> uuid.UUID:
        return uuid.uuid4()

    async def _allowed(*_a: Any, **_k: Any) -> None:
        return None

    class _Service:
        async def list_history(self, *_a: Any, **_k: Any) -> tuple[list[Any], int]:
            return [_triage_row()], 1

    monkeypatch.setattr(triage_router, "_project_id_for_clash", _project)
    monkeypatch.setattr(triage_router, "verify_project_access", _allowed)
    owner = str(uuid.uuid4())
    owner_is(owner)

    async def _models(user_id: str) -> list[str]:
        page = await triage_router.list_history(
            uuid.uuid4(), user_id, object(), page=1, page_size=50, service=_Service()
        )
        return [item.model_name for item in page.items]

    assert await _models(str(uuid.uuid4())) == [""]
    assert await _models(owner) == [_MODEL]


# ── AUD-103: plan reading with a workspace model that cannot read images ───


@pytest.mark.asyncio
async def test_plan_reading_says_the_workspace_model_cannot_read_images(
    shared_ai, monkeypatch: pytest.MonkeyPatch
) -> None:
    from app.modules.ai import repository as ai_repository
    from app.modules.takeoff.schemas import PlanReadMetaResponse
    from app.modules.takeoff.service import TakeoffService

    class _Repo:
        def __init__(self, _session: Any) -> None:
            pass

        async def get_by_user_id(self, *_a: Any) -> None:
            return None

    monkeypatch.setattr(ai_repository, "AISettingsRepository", _Repo)
    service = TakeoffService.__new__(TakeoffService)
    service.session = SimpleNamespace()
    with pytest.raises(HTTPException) as refused:
        await service._resolve_plan_read_provider(str(uuid.uuid4()))
    detail = str(refused.value.detail)
    assert detail == workspace.WORKSPACE_NO_VISION
    assert _PROVIDER not in detail and _MODEL not in detail

    # The meta endpoint passes its reason through public_error; the specific
    # message must survive that instead of turning into the generic one.
    meta = PlanReadMetaResponse(reason=detail).model_dump(mode="json")
    assert meta["reason"] == workspace.WORKSPACE_NO_VISION


def test_public_error_still_masks_provider_diagnostics(shared_ai) -> None:
    assert workspace.public_error(f"{_PROVIDER} rejected {_MODEL}") == workspace.PUBLIC_AI_ERROR


# ── AUD-103: the project advisor ───────────────────────────────────────────


def _state_and_score() -> tuple[Any, Any]:
    return SimpleNamespace(project_id=uuid.uuid4(), standard="din276"), SimpleNamespace()


@pytest.mark.asyncio
async def test_the_advisor_does_not_ask_for_a_key_when_the_model_failed(
    shared_ai, monkeypatch: pytest.MonkeyPatch
) -> None:
    from app.modules.project_intelligence import advisor

    async def _provider(*_a: Any) -> tuple[str, str, str]:
        return _PROVIDER, "secret", _MODEL

    async def _down(**_k: Any) -> str:
        raise TimeoutError("provider timed out")

    async def _no_context(*_a: Any, **_k: Any) -> str:
        return ""

    monkeypatch.setattr(advisor, "_resolve_provider", _provider)
    monkeypatch.setattr(advisor, "_call_ai_logged", _down)
    monkeypatch.setattr(advisor, "_retrieve_relevant_chunks", _no_context)
    monkeypatch.setattr(advisor, "_build_system_prompt", lambda *_a: "")
    monkeypatch.setattr(advisor, "_build_context_prompt", lambda *_a: "")
    state, score = _state_and_score()
    answer = await advisor.answer_question(SimpleNamespace(), state, score, "Are we on budget?", user_id="u")
    assert "Settings > AI" not in answer
    assert answer == advisor.ADVISOR_AI_FAILED


@pytest.mark.asyncio
async def test_without_a_provider_the_advisor_points_workspace_users_to_the_administrator(
    shared_ai, monkeypatch: pytest.MonkeyPatch
) -> None:
    from app.modules.project_intelligence import advisor

    async def _none(*_a: Any) -> None:
        return None

    monkeypatch.setattr(advisor, "_resolve_provider", _none)
    state, score = _state_and_score()
    answer = await advisor.answer_question(SimpleNamespace(), state, score, "Are we on budget?", user_id="u")
    assert "Settings > AI" not in answer
    assert "administrator" in answer


@pytest.mark.asyncio
async def test_the_advisor_retrieves_context_as_the_asker(monkeypatch: pytest.MonkeyPatch) -> None:
    from app.modules.project_intelligence import advisor
    from app.modules.search import service as search_service

    seen: dict[str, Any] = {}

    async def _search(**kwargs: Any) -> Any:
        seen.update(kwargs)
        return SimpleNamespace(hits=[])

    monkeypatch.setattr(search_service, "unified_search_service", _search)
    await advisor._retrieve_relevant_chunks("budget?", str(uuid.uuid4()), user_id="asker")
    assert seen["user_id"] == "asker"


# ── AUD-105: LLM reranking under Workspace AI ──────────────────────────────


@pytest.mark.asyncio
async def test_the_reranker_runs_on_the_workspace_model_without_personal_settings(
    shared_ai, monkeypatch: pytest.MonkeyPatch
) -> None:
    from app.core.match_service.envelope import ElementEnvelope, MatchCandidate
    from app.core.match_service.reranker_ai import rerank_top_k
    from app.modules.ai import ai_client

    calls: list[dict[str, Any]] = []

    async def _call_ai(**kwargs: Any) -> tuple[str, int]:
        calls.append(kwargs)
        return '[{"code": "B", "score": 0.95}, {"code": "A", "score": 0.4}]', 100

    monkeypatch.setattr(ai_client, "call_ai", _call_ai)
    candidates = [
        MatchCandidate(code="A", description="concrete wall", score=0.9),
        MatchCandidate(code="B", description="brick wall", score=0.8),
    ]
    envelope = ElementEnvelope(source="bim", source_lang="en", category="wall", description="Brick wall")
    ranked, _cost = await rerank_top_k(candidates, envelope, ai_settings=None)

    assert len(calls) == 1, "reranking was skipped under Workspace AI"
    assert calls[0]["provider"] == _PROVIDER
    assert calls[0]["model"] == _MODEL
    assert [c.code for c in ranked][0] == "B"


@pytest.mark.asyncio
async def test_without_any_ai_the_reranker_still_skips(monkeypatch: pytest.MonkeyPatch) -> None:
    from app.core.match_service.envelope import ElementEnvelope, MatchCandidate
    from app.core.match_service.reranker_ai import rerank_top_k

    monkeypatch.setattr(workspace, "_current", None)
    candidates = [MatchCandidate(code="A", score=0.9)]
    envelope = ElementEnvelope(source="bim", source_lang="en", category="wall", description="Wall")
    ranked, cost = await rerank_top_k(candidates, envelope, ai_settings=None)
    assert ranked == candidates and cost == 0.0
