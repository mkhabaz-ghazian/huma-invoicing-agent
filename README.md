# Huma Invoicing Agent (prototype)

Watches for vendor-bill PDFs, extracts the required fields, validates them
against Huma's finance rules, and either creates a vendor bill in Odoo or
routes the document to a human for review.

## Quick start

```bash
python -m venv .venv && .venv\Scripts\activate
pip install -r requirements.txt

python main.py --mode mock             # offline stub, no API key needed
python main.py --mode gemini           # real Gemini/ADK extraction (needs GOOGLE_API_KEY in .env)
python main.py --mode gemini --odoo real  # real extraction + real Odoo posting

python -m pytest tests/ -v
```

Output lands in `output/`: `run_log.json`, `odoo_mock_db.json`, `audit_log.json`, `review_queue.json`.

## Architecture

Four stages, matching the brief:

1. **Email monitoring / PDF identification** (`inbox.py`),  mocked: reads `data/sample_invoices/` as if it were arriving mail. No real inbox was provided.
2. **Intelligent parsing**  `extraction_gemini_adk.py` (real) or `extraction_mock.py` (offline stub, regex + `pdfplumber`, used when no API key is set).
3. **Validation** (`validation.py`)  deterministic Python, not an LLM call.
4. **Odoo integration**  `odoo_mock.py` (default) or `odoo_real.py` (real `account.move` via XML-RPC, opt-in with `--odoo real`).

`pipeline.py` wires these together; every module above is independently unit-tested.

## Key decisions

**Validation is deterministic, extraction isn't.** Financial controls (completeness, approved-supplier, duplicate) need to be reproducible, so `validation.py` is plain Python with no model call, the LLM's only job is reading the document, never deciding what happens to it.

**Gemini reads the PDF natively, no OCR.** `extraction_gemini_adk.py` passes PDF bytes straight to Gemini via ADK's `LlmAgent(output_schema=ExtractedInvoice)`. The offline stub (`extraction_mock.py`), built first as scaffolding, hit real problems Gemini doesn't: pdfplumber flattens the sample invoices' two-column headers onto one line, so a label like "Invoice date" isn't at the start of a line. That's concrete evidence for why vision-based extraction beats text-scrape+regex, not just an assumption.

**Odoo integration has both a mock and a real path.** `odoo_mock.py` (default) simulates `account.move.create()` and chatter via local JSON safe, no external dependency, and what the brief explicitly allows. `odoo_real.py` is a tested, working XML-RPC client (stdlib `xmlrpc.client`, no extra library) that authenticates, looks up or creates the `res.partner` record, creates the vendor bill, and posts the audit message for real. It's opt-in via `--odoo real` rather than the default, so the core submission doesn't depend on a live external account.

## Validation rules (in order)

1. Already-paid receipt → `NO_ACTION_ALREADY_PAID` (not in the brief, added after reading `04_Sentry.pdf`, which is a receipt with no due date; without this rule it would be wrongly flagged incomplete).
2. Completeness → `FLAG_INCOMPLETE`. Due date is exempt when payment is an immediate card charge (inferred from the Approved Supplier List's "Card on file" terms for AWS/Sentry).
3. Duplicate (vendor + invoice number) → `FLAG_DUPLICATE`. Checked before approved-supplier so a duplicate from an approved vendor isn't re-evaluated as new.
4. Approved supplier → `FLAG_NEW_VENDOR_SE`.
5. Otherwise → `AUTO_POST`.

Completeness, approved-supplier, duplicate detection, and audit logging are named directly in the brief. The receipt rule, the rule order, and the due-date exemption are my own judgement calls, made after reading the actual sample PDFs.

## Results on the 8 sample invoices

| File | Result | Why |
|---|---|---|
| 01_AWS.pdf | AUTO_POST (posted to real Odoo) | Complete, approved, immediate card charge |
| 02_GoogleCloud.pdf | AUTO_POST (posted to real Odoo) | Complete, approved, Net 30 |
| 03_Atlassian.pdf | AUTO_POST (posted to real Odoo) | Complete, approved |
| 04_Sentry.pdf | NO_ACTION_ALREADY_PAID | Receipt, already paid |
| 05_Communere.pdf | AUTO_POST (posted to real Odoo) | Complete, approved |
| 06_Northwind.pdf | FLAG_NEW_VENDOR_SE | Not on Approved Supplier List |
| 07_Atlassian_resend.pdf | FLAG_DUPLICATE | Same invoice number as 03 |
| 08_GitHub_missing_number.pdf | FLAG_INCOMPLETE | No invoice number printed anywhere |

Verified both with `--mode mock` (regex stub) and `--mode gemini` (real extraction), identical 8 outcomes either way. The 4 `AUTO_POST` invoices were also posted to a real Odoo Online instance via `--odoo real` and confirmed in the Bills UI with correct vendor, total, line items, and chatter log.

## What's mocked

- **Inbox**: no real email account was provided; PDFs simulate arriving mail.
- **Offline extractor**: a regex/keyword stub tuned to these 8 PDFs, not a general parser, exists so the pipeline runs without an API key.
- **Odoo (default)**: JSON files standing in for `account.move`/chatter. Real integration exists (`odoo_real.py`) and is tested, just opt-in.

## Edge cases I'd worry about next

Silent extraction errors (schema-valid but factually wrong), vendor name drift beyond fuzzy matching, multi-invoice PDFs, currency/FX reconciliation, race conditions on duplicate detection under concurrency, invoice fraud (nothing here checks sender identity against the vendor), non-English/scanned documents, and API retry/backoff on failures.

## What's next

Real Gmail/Outlook inbox watch (drop-in replacement for `inbox.py`, nothing else changes since the pipeline only ever sees filename+bytes); confidence-based human sampling even on auto-posted bills; idempotency keys on the real Odoo write instead of an in-memory duplicate set; a proper eval set via ADK's evaluation tooling; sender/domain cross-checks for fraud detection.

## AI tool use

Built interactively with Claude (Cowork), Claude looked up current ADK/Gemini API docs live rather than from training data, and I wrote and tested every file myself against the actual sample PDFs and a real Odoo account, debugging real issues along the way (a schema mismatch on `res.partner.company_type`, an `.env` not being loaded outside the main pipeline entry point, and the pdfplumber column-flattening problem that shaped the extraction design).