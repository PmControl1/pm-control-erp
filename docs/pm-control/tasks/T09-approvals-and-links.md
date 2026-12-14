# T09 · Approvals and document links

**Phase C** · depends on: T08 · also read: nothing beyond [CORE.md](../CORE.md) · branch `pm/T09-approvals-links`

**Goal:** "approved" has a defined meaning (R8), and documents carry project, activity and contragent.

**Where:** `pm_archive`. Read `backend/app/modules/file_approvals/models.py` (`FileApprovalWorkflow`, `FileApprovalStep`; `file_version_snapshot` is a 32-character label, not a revision ID).

**Do:**
1. **Approval** has a revision, a purpose (`tender`, `construction`), an approver, a date and a reason.
   - Only a project member with role `MANAGER` or above may approve.
   - A withdrawal is a new decision that supersedes the approval.
   - The approved revision for a purpose is the latest approval for that document (or drawing number) and purpose that has not been withdrawn.
   - Reuse `file_approvals` if it can be bound to the T08 revision and hash and given a purpose. Otherwise add `pm_approval`. Explain the choice in the PR.
2. **`resolve_applicable_revision(document or drawing number, purpose='construction')`** returns the approved revision and any newer draft.
3. **`pm_document_link`:** document, project, activity, contragent, role (issuer, recipient, counterparty), status (proposed, confirmed).
4. **The Документи screen** extends the existing Documents screen (`/files`, `FileManagerPage`) instead of adding a new one:
   - columns and filters for activity, contragent, document type, revision and approval status;
   - approve and withdraw actions for users allowed to approve;
   - the Контрагенти screen lists a contragent's linked documents through the same links.

**Acceptance:**
- A approved, B approved, C draft: construction resolves to B and mentions C.
- Withdrawing B resolves to A.
- A tender approval does not count for construction.
- An `EDITOR` cannot approve.
- Filtering Документи by activity and contragent returns only linked documents the user may open, and financial types only with financials.
