# T17 · Bedrock provider

**Phase D** · depends on: T16 · also read: [evaluation.md](../evaluation.md) (8.2) · branch `pm/T17-bedrock`

**Goal:** the one language-model path (R9).

**Where:** `backend/app/modules/ai/ai_client.py`:
- providers at lines 1552–1562;
- `call_ai` (line 1049) and `call_ai_tools` (line 1274);
- `fallback_models_for` (line 142) and `_call_with_model_recovery` (line 1146), which retry with other models;
- line 1526 calls `ws.require_key()`, which raises `ValueError` when the workspace has no API key (`ai/workspace.py`, lines 65–71). Only `SELF_HOSTED_PROVIDERS` (line 87: `ollama`, `vllm`) are exempt today.

Also `ai/workspace.py` (one provider and model per workspace) and `ai/workspace_router.py`.

**Do:**
1. Add a `bedrock` provider using the Bedrock Runtime Converse API with an EU inference profile:
   - credentials from the server environment or IAM role, never per user. Exempt `bedrock` from `require_key()`, the way self-hosted providers are;
   - the AWS SDK is synchronous: run its calls off the event loop (`asyncio.to_thread`, or an async client), so chat and Ask never stall the server;
   - text, page images and tool use;
   - JSON-schema output through a tool definition with forced tool choice (`toolChoice`), validated against the schema on return.
2. Add per-job model settings (`pm.sort`, `pm.input`, `pm.ask`), all defaulting to **Claude Opus 5.5**. Confirm the EU inference profile IDs for Opus 5.5, Sonnet 5.5 and Haiku 5.5 in the Bedrock console before setting defaults. If a model is not available through an EU profile, stop and report.
3. Disable model recovery for `pm.*` jobs. A rejected model stops the step with a clear error.
4. Log tokens and cost per job and per document.

**Acceptance (mocked Bedrock client):**
- Text, image and tool calls are formed correctly, and a forced-tool response that fails its schema is rejected.
- A workspace configured for Bedrock with no API key works.
- A Bedrock call does not block the event loop (a concurrent request completes while a mocked slow call is in flight).
- A model rejection stops without fallback.
- Per-job overrides work, and the default is Opus 5.5.
- No credential appears in responses or logs.
