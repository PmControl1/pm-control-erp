# T16 · Mailbox source

**Phase C** · depends on: T15 · also read: nothing beyond [CORE.md](../CORE.md) · branch `pm/T16-mailbox`

**Goal:** the director emails documents to one address.

**Where:** `pm_intake`. The existing `inbound_email` module only analyses uploaded `.eml` files for delay notices and reads no mailbox. Reuse its `eml_parser` for parsing.

**Do:**
1. Poll a dedicated mailbox over IMAP, read-only:
   - Track UIDs; never delete or move mail.
   - Credentials come from server settings. Ask the owner which mail provider the firm uses before choosing the sign-in method.
2. Each message becomes one batch: its attachments become items, and the body is kept as context (for example "for project X").
3. Only senders mapped to users are accepted. Others become a review item for an admin.
4. No replies are sent yet; T19 adds receipts.

**Acceptance (mocked IMAP):**
- The three-attachment `.eml` gives one batch with three items.
- A repeated poll creates nothing new.
- An unknown sender goes to review.
