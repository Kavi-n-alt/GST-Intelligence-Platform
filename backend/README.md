# Backend

## Local development

1. Copy `.env.example` to `.env` and set `DATABASE_URL` to your Neon PostgreSQL connection string.
2. From this directory, install dependencies and start FastAPI:

   ```powershell
   .\.venv\Scripts\python.exe -m pip install -r requirements.txt
   .\.venv\Scripts\python.exe -m uvicorn app.main:app --reload
   ```

3. Configure `frontend/.env` with `VITE_API_URL=http://localhost:8000`, then run `npm run dev` from `frontend/`.

## Production settings

Set `APP_ENV=production`, `JWT_SECRET` to a stable random value of at least 32 characters, and `CORS_ORIGINS` to a comma-separated allowlist of HTTPS frontend origins. Keep database and signing secrets in the hosting provider's secret manager; do not deploy `.env` files.

The application still creates missing tables at startup. Alembic migrations are available for versioned schema changes, but `create_all` does not migrate existing tables. The existing Neon schema was compared with the baseline, which showed only two missing tables; the verified baseline was stamped and those tables were added. `render.yaml` now runs `alembic upgrade head` before each release. Back up and compare any other existing database before adopting the baseline.

For a fresh database, run `python -m alembic upgrade head` before starting the API. The agent-run persistence migration is revision `6c3e8af219d4` (after `d4a9c2f71b30`). For another existing database, take a backup and run `python -m alembic check` with its `DATABASE_URL`; only if the schema matches the baseline should an operator stamp the baseline revision before upgrading. If it differs, create and review a reconciliation migration instead.

## Verified workflow scope

- Private seller workspace endpoints require the `seller` or `both` role. New registrations default to `seller`, with a `customer` option. A customer account can link an invoice only with its active share token and matching invoice email; revisions invalidate the link and remove account access. Share-token possession remains the recipient authorization, not email verification.
- Invoice creation recalculates GST with `Decimal`, persists invoice items, and is covered by isolated API tests.
- Authenticated users can create, edit, list, apply, and delete their own reusable invoice templates. Template GST rates, discount limits, and item values use the same backend validation and calculation rules as invoices.
- Invoice PDFs are generated from saved invoice data. Uploaded PDF/JPEG/PNG files are private to the invoice owner and limited to 10 MB.
- The owner can explicitly extract labelled invoice fields from uploaded PDFs and images. Searchable PDF text is parsed locally; scanned pages and images use local Tesseract OCR (`eng`). Install the Tesseract executable on the backend host; set `TESSERACT_CMD` if it is not on `PATH` or the standard Windows installation path. Documents are not sent to an external service.
- Optional layout-aware extraction can be enabled with a local Ollama model by setting `LOCAL_LLM_MODEL` (for example, `qwen2.5:3b`) and running Ollama on `127.0.0.1:11434`. The extractor sends OCR text and current invoice seller/customer hints only to that loopback service. It accepts a candidate only when its quoted evidence occurs in the document text, labels model confidence as uncalibrated, and never writes invoice values. If the configured local model is unavailable or returns unsupported evidence, extraction fails explicitly; no hosted AI fallback is used.
- Extraction runs and source-line evidence are stored per document. Scores are rule-based indicators, not calibrated probabilities; extracted values never update invoices. Extraction supports labelled header/tax-summary fields, recognized searchable-PDF tables, and strict OCR text rows only after a matching item-table header and valid GST slab are found. Arbitrary layouts remain unsupported. Candidates require human review; missing discounts must be confirmed before comparison. Limits are 20 PDF pages, 20 million rendered pixels per page/image, and 200,000 extracted text characters.
- GST reconciliation checks deterministic tax and summary arithmetic. Reference reconciliation compares manually supplied header and line-item values, supports exact HSN/SAC, normalized descriptions, and unique fuzzy description matches with a score of at least 0.90. Fuzzy matches and their scores are retained for review; ambiguous candidates and unmatched lines stay unmatched and are recorded for human review. Fuzzy comparison is skipped when more than 5,000 item pairs would be evaluated. Explicit quantity and amount tolerances are supported.
- The reconciliation workspace provides deterministic, evidence-based discrepancy explanations from stored reference/invoice values and recorded differences. It does not speculate about causes, invoke an LLM, or modify invoice data; human review remains required.
- Authenticated sellers can start invoice review runs with `POST /api/v1/invoices/{invoice_id}/agent-runs` and retrieve owner-scoped results with `GET /api/v1/agent-runs/{run_id}`. The supervisor observes the invoice, lets the configured local Ollama model select among validated specialist actions, and switches to a state-aware deterministic policy when Ollama is unavailable or returns malformed output. Runs are capped at six specialist steps including report generation, and steps, evidence, execution mode, final report, and audit events are persisted. Reference reconciliation is read-gated unless the authenticated request explicitly sets `reconciliation_approved: true`; agents never change financial invoice values.
- Mutations are recorded in an owner-scoped, append-only audit feed in the same transaction. It covers invoice creation/revision, sharing/viewing/verification, document upload/extraction, reconciliation, discrepancy reporting/responses/resolution, and available business, customer, and template create/update/delete actions. Read-only lookups, downloads, and authentication events are not audited.
- Invoice owners can revise pending, shared, or disputed invoices with a required reason. The backend archives the prior version, recalculates all GST, rejects stale edits, and deactivates existing share links. A recipient can accept a resubmitted version to close discrepancies reported before that revision. Verified or resolved invoices are immutable, and any invoice with a payment or issued adjustment note is also locked from revision.
- Sellers can record manual, append-only invoice payments and issue credit/debit notes against one or multiple source invoices. Notes inherit each source line's GST rate and place-of-supply treatment; the backend calculates CGST/SGST or IGST with `Decimal`. Grouping is conservatively restricted to the same seller, recipient, financial year, and place-of-supply treatment. Credit-note quantity and taxable value cannot exceed the remaining source-line amounts. Original invoice rows are never changed by payments or notes.
- Invoice workflow status is separate from calculated payment status and balance. Payment entry is manual; there is no bank feed, payment import, or automatic receipt matching. Overpayments are retained as a negative outstanding balance.
- Adjustment notes are issued immediately and cannot be edited or deleted. Their generated PDF contains seller/recipient details, note number/date, original invoice number/date references, taxable values, GST breakdowns, and a signature field. The PDF is not digitally signed by this application.
- A credit note may be marked for output-tax reduction only when the seller explicitly confirms that tax incidence was not passed on, the annual return had not been furnished before issue, and the note date is no later than 30 November following the source financial year. If an earlier annual-return date is supplied, the API rejects a later note date. This is an attestation and date check, not a legal eligibility determination or GST-return filing; the app never changes return liability automatically.
- Legal implementation references: [CGST Act, Section 34 (CBIC consolidation dated 28 September 2022)](https://taxinformation.cbic.gov.in/content/pdf/tax_repository/gst/acts/2017_CGST_act/documents/Central_Goods_and_Services_Tax_Act__2017_28-September-2022.html), [CGST Rules, Rule 53 (CBIC consolidation dated 26 December 2022)](https://taxinformation.cbic.gov.in/content/pdf/tax_repository/gst/rules/cgst_rules/documents/Central_Goods_and_Services_Tax_Rules__2017_26-December-2022.pdf), and [IGST Act, Section 20 (CBIC consolidation dated 27 March 2020)](https://taxinformation.cbic.gov.in/content/pdf/tax_repository/gst/acts/2017_IGST_Act/documents/Integrated_Goods_And_Services_Tax_Act,_2017_27-March-2020.html). Section 34 permits the specified credit/debit-note cases and conditions output-tax reduction on the incidence and reporting requirements; Rule 53 specifies note particulars and original-invoice references; IGST Section 20 applies CGST provisions for credit/debit notes to integrated tax, subject to the IGST Act. These consolidations are not a guarantee that every later amendment or notification has been reviewed; obtain current professional advice before relying on tax treatment or filing returns.
- Reference reconciliation values can still be entered manually. Recognized purchase-order/quotation line candidates can be explicitly loaded into the comparison form for user review; they are never auto-reconciled or allowed to change invoice values.
- For a local AI model, install Ollama, run `ollama pull qwen2.5:3b`, set `LOCAL_LLM_MODEL=qwen2.5:3b` in the backend process environment, and start the API. Leave the setting empty to use deterministic extraction only. The model broadens layout support but does not guarantee every document; unsupported or low-quality scans still require manual review.
- GSTIN checks validate syntax and state-code consistency only; they do not query GSTN or certify government registration.
- Reconciliation findings and dispute history are stored; financial edits, invoice revisions, and consequential dispute decisions still require explicit user actions.

## Vercel + Render

1. Import the repository into Render as a Blueprint using the root `render.yaml`. Set `DATABASE_URL` to the Neon connection string and `CORS_ORIGINS` to the deployed Vercel production origin (for example, `https://your-app.vercel.app`). Render generates `JWT_SECRET`.
2. Import the repository into Vercel with `frontend/` as the root directory. Set `VITE_API_URL` to the Render API origin (for example, `https://gst-intelligence-api.onrender.com`). `frontend/vercel.json` enables client-side route fallback.
3. Add any custom frontend domain to Render's `CORS_ORIGINS` as another comma-separated HTTPS origin, then redeploy the API.

## Tests

From this directory, run:

```powershell
.\.venv\Scripts\python.exe -m pytest -q
```

The automated API tests use an isolated SQLite database. Live Neon workflow verification is a separate staging check.

GitHub Actions runs the backend suite and frontend lint/production build for pushes and pull requests. The CI test environment disables dotenv loading and does not access the Neon database.

To create a new revision after updating models, set `DATABASE_URL` for the intended database and run `python -m alembic revision --autogenerate -m "describe change"`, review the generated migration, then apply it with `python -m alembic upgrade head`. Never autogenerate or apply a migration against production without a verified backup and schema review.
