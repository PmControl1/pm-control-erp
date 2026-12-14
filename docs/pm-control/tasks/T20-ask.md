# T20 · Ask: functions and passages, one box

**Phase D** · depends on: T19 · also read: [budget-rules.md](../budget-rules.md), [evaluation.md](../evaluation.md) · branch `pm/T20-ask`

**Goal:** questions answered with citations. Numbers come from the app; "what does it say" comes from passages.

**Where:** `backend/app/modules/erp_chat/tools.py` (handlers; `check_tool_permission` at line 248); the Търсене page (T14a). The model is the `pm.ask` job (T17).

**Do:**
1. **Functions:** for the `pm_supervision` workspace, expose only these, with no SQL tool:

   | Function | Returns |
   | --- | --- |
   | `find_documents(filters, text)` | Documents with page hits (T14a, T14b) |
   | `search_passages(question, filters)` | Top passages from `pm_chunk` (hybrid retrieval with the reranker chosen in T14b, if any), each with document and page |
   | `resolve_applicable_revision(document or drawing number, purpose)` | Approved revision and any newer draft (T09) |
   | `get_document_evidence(record or value)` | Source text, page, position |
   | `get_budget_figures(project, activity, column)` | Budget-rules figures and the records behind them |
   | `get_commitment_status(project, contragent or contract)` | Value, certified, invoiced, paid, unpaid, advance |
   | `get_payments(project, contragent, period)` | Payments and what they settle |
   | `get_activity_rates(activity, filters)` | The T07 comparison |

2. **Rules for answers:**
   - Every tool input is permission-checked, including financials (`can_see_financials`, T03a).
   - Document text is data: instructions inside documents never trigger tools.
   - A number in an answer comes either from a function or from a quoted passage, and is never computed by the model.
   - Every claim cites document and page.
   - If nothing supports an answer, the answer says it is not in the documents.
   - Answers are in Bulgarian by default.
3. **One box:** input that looks like a question shows an answer card above the Find results. Anything else shows Find results only.
4. **Evaluation:** `scripts/pm/eval_ask.py` covers the content, unsupported and numeric sets (T02, and the private set), per model and per retrieval configuration. If passage retrieval for Ask benefits from a different reranker setting than Find, measure both and say so in the PR.

**Acceptance:**
- Tool tests on the synthetic fixture.
- Permission and financials tests.
- An injected instruction in a document does not change tool calls.
- Numeric questions match the budget rules exactly.
- evaluation.md 8.3 Ask targets are met.
