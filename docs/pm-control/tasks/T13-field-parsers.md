# T13 · Bulgarian field parsers and checks

**Phase C** · depends on: T12 · also read: [budget-rules.md](../budget-rules.md) (6.1, 6.2) · branch `pm/T13-field-parsers`

**Goal:** rule-based extraction for invoices, acts and payment orders, with evidence (R5), plus the checks that decide whether a value is trusted.

**Where:** `backend/app/modules/finance/invoice_capture_logic.py`: `_AMOUNT_RE` (line 103), `_INVOICE_NO_RE` (line 108), label patterns (lines 118–120), `extract_fields_from_text` (line 153). Put the new parsers in `pm_intake/parsers.py`. Do not call `finance` posting (R2).

**Do:**
1. **Amounts:**
   - Thousands separators: space, no-break space, narrow no-break space, dot or apostrophe.
   - Decimal mark: comma or dot.
   - Minus signs and credit notes.
2. **Labels, numbers, dates and currencies:**
   - Amount labels: данъчна основа, сума без ДДС, ДДС, начислен ДДС, общо, обща стойност, сума за плащане.
   - Number forms: фактура №, ф-ра №, номер.
   - Dates like `17 март 2027 г.` and `17.03.2027`.
   - Currencies: лв., BGN, EUR, €.
3. **Parties:** both ЕИК numbers, validated with `party_identifiers/bg.py`. Contragents are matched by ЕИК only, through `pm_contragent_eik` (T04a).
4. **Акт 19:** number, period, cumulative and period values, contract reference.
5. **Payment order** (платежно нареждане): date, the **gross** amount, payer, payee, and the reason text, which is scanned for invoice and act numbers. Net and VAT are not read from it; they are derived later from what it settles (budget rules 6.1).
6. **Checks.** Each check returns pass or a named failure:
   - the printed form of the value occurs on its page with token boundaries;
   - net + VAT = gross within 0.01;
   - the ЕИК is valid;
   - the cumulative value is not below the previous act;
   - no duplicate by hash, or by number + contragent;
   - the currency is known;
   - the document fits the contract's certification mode (an act on an `invoices` contract, or an invoice on an `acts` contract with no act reference, fails).

   Do not assume a VAT rate.

**Acceptance:**
- `12 300,00` → 12300.00.
- The bilingual fixture yields 10 250 / 2 050 / 12 300.
- A parse of 300 from `12 300,00` fails the token check.
- Both ЕИК numbers are found and validated.
- The credit note comes out negative.
- A cumulative value lower than the previous act fails.
- The payment order in the scanned bundle yields one gross amount and the invoice number from its reason text.
