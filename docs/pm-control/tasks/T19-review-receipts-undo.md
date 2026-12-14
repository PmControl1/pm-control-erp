# T19 · За проверка, receipts and undo

**Phase D** · depends on: T18b · also read: [evaluation.md](../evaluation.md) (8.4) · branch `pm/T19-review-receipts-undo`

**Goal:** people fix only what failed, confirm prepared records with one click, and the sender sees what was filed.

**Where:** `frontend/src/features/pm_review/` → **За проверка**, filling its T03b placeholder; `pm_intake`; the existing `notifications` module for in-app messages.

**Do:**
1. **The review list** has two kinds of item:
   - **Failed items**, with their reasons. Each shows the source page beside the form, with the evidence boxes highlighted. Edit and confirm writes the same records as automatic filing. Proposed new contragents or commitments are confirmed here.
   - **Prepared commercial records** (drafts from T18a/T18b while auto-confirmation is off for their type), each confirmable with one click, or editable first.
2. **Shadow record.** Every confirmation or correction records whether auto-confirmation would have been right. An admin page shows, per document type, the count and the error count, and the switch that turns auto-confirmation on for that type (evaluation.md 8.4).
3. **Receipts.** For every batch, the sender gets one in-app message and, for mailbox batches, one email reply. It lists each filed document in one line (type, number, project, activity, contragent, amount) and the items sent to review.
4. **Undo.** Within 14 days, undo voids the records a batch created and returns its documents to review. The bytes and revisions stay. Each undo writes a decision record.
   - If confirmed records created later depend on the batch's records (for example an invoice or a later act linked to an act from this batch), undo is refused and lists them. Nothing is voided partly.
5. Show progress per file during processing.

**Acceptance:**
- Confirming an item updates the budget screen.
- Undo restores the budget screen's previous numbers exactly.
- Undo of a batch whose act has a later confirmed invoice linked to it is refused, lists that invoice, and changes nothing.
- A receipt is sent once per batch.
- Archive filings that passed are not shown for confirmation; prepared commercial records are, with one-click confirm.
- The shadow page counts confirmations and corrections per type correctly.
