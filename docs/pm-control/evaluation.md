# PM Control build plan · Evaluation and targets

Plan v2.2 · read with [CORE.md](CORE.md)

Used by T02, T12, T14a, T14b, T17, T18a, T18b, T19 and T20, and by the owner for the phase gates. Section number 8 is kept from earlier plan versions.

## 8.1 Two sets

- **The synthetic set (T02)** is in the repository and runs in CI with mocked models. It proves the mechanics.
- **The private set** is real documents labelled by staff:
  - project, activity, contragent, type and key amounts for each document;
  - expected answers for real questions;
  - for scanned pages, the correct text of a sample of pages (for OCR).

  It stays on the office server. Its path is given by `PM_EVAL_PRIVATE_SET`, and only metrics leave it (R1). Only the private set decides the Phase C and D gates and the model choices below.

**Size:** for archive filing, enough real documents that at least 300 are filed automatically (about 430 documents at 70% automatic filing). Zero errors in *n* automatic decisions supports a 95% upper bound of about 3/*n* on the error rate: zero in 300 supports about 99% precision, zero in 600 about 99.5%.

## 8.2 How choices are made (R15)

Every open choice that affects quality is settled by running the candidates on the private set and picking the best on the metrics in 8.3. Cost per document, latency and memory are recorded with every run, but they decide nothing. The one exception runs the other way: a job may move to a smaller Claude model only if it matches the larger one on every target for that job.

| Choice | Candidates | Decided by | Task |
| --- | --- | --- | --- |
| Claude model per job (`pm.sort`, `pm.input`, `pm.ask`) | Opus 5.5 (default), Sonnet 5.5, Haiku 5.5 | The job's targets below | T17, T18b, T20 |
| Embedding model | multilingual-e5-large-instruct (starting default), BGE-M3, the Qwen3-Embedding family, and a multilingual embedding model on Bedrock in an EU region if one is available. Each must output 1024 dimensions, natively or by truncation, and have a licence that allows commercial use | Find hit@5 and Ask content accuracy | T14b |
| Reranker | none, bge-reranker-v2-m3, the Qwen3-Reranker family | Find hit@5 and Ask content accuracy | T14b, T20 |
| OCR engine | Tesseract `bul+eng` (baseline), and OCR engines with Cyrillic support that run in the models service | Character error rate on Bulgarian scans, then Find hit@5 on scanned pages | T12, later engines after T14b |

Changing the embedding model re-embeds every chunk (a backfill job) and records the model ID on each embedding.

## 8.3 Targets

| Metric | Initial target |
| --- | ---: |
| Find hit@5, synthetic / private | ≥ 95% / ≥ 90% |
| OCR character error rate on Bulgarian scans | Reported per engine; the lowest wins |
| Archive filing: documents filed automatically | ≥ 70% |
| Archive filing precision (project, contragent, type and links all right) | ≥ 99%, shown as zero errors in ≥ 300 automatic filings |
| Commercial auto-confirmation precision (activity and every amount right), per document type | ≥ 99.5%, shown as zero errors in ≥ 600 automatic confirmations of that type |
| Commercial auto-confirmation rate | Reported; no target |
| Ask content answers correct with the right page (≥ 60 questions) | ≥ 90% |
| Ask declines on unsupported questions (≥ 20) | ≥ 95% |
| Ask numeric answers matching [budget-rules.md](budget-rules.md) | 100% |
| Unauthorised disclosures in any test | 0 |
| Wrong authoritative revisions in any test | 0 |

## 8.4 Auto-confirmation is earned per document type

Archive filing runs automatically once its gate is met. Commercial confirmation does not start automatically:

- Auto-confirmation is a setting per document type (act, invoice, payment, …), **off** by default.
- While it is off, the pipeline still prepares the records as drafts, and they wait in За проверка as one-click confirmations. Each time staff confirm or correct one, the app records whether auto-confirmation would have been right. This builds the evidence in normal use (shadow mode).
- Even when the setting is on, a record is confirmed automatically only on a deterministic match: confirmed contract, ЕИК match, every arithmetic check passed, and an unambiguous allocation. Anything else stays a draft.
- The owner switches a type on once its shadow record meets the target in 8.3. The app shows that record per type.

## 8.5 Records of every run

Every evaluation run records the model or engine per job, the prompt versions, and the cost per document. A different model or engine replaces the default for a job only under the rules in 8.2.
