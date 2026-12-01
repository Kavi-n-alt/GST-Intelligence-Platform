# GST Intelligence Platform

GST invoice creation, sharing, verification, document extraction, reconciliation, dispute tracking, and manual payment/adjustment-note records for small businesses.

## Local development

Use the existing Neon PostgreSQL database for local API development. Copy `backend/.env.example` to `backend/.env`, fill in local credentials, and follow [the backend setup guide](./backend/README.md). Never commit `.env` files.

From `backend/`, install requirements and run `python -m uvicorn app.main:app --reload`. From `frontend/`, run `npm ci` and `npm run dev`. Set `VITE_API_URL` in `frontend/.env` if the API is not at `http://localhost:8000`.

## Verification

From `backend/`, run `python -m pytest -q`. From `frontend/`, run `npm run lint` and `npm run build`. GitHub Actions runs these checks on pushes and pull requests using an isolated SQLite test database; it does not connect to Neon or require production secrets.

## Scope and deployment notes

- Financial calculations and reconciliation checks are deterministic and use `Decimal`; extracted values require human review and do not update invoices.
- Shared recipient links are bearer links. Seller APIs require a seller or both-role account; customer accounts can link an invoice only by presenting its active share token and matching the invoice email.
- Tesseract is an optional system dependency for scanned-document OCR. Local Ollama extraction is optional and has not been validated with an installed model in this environment.
- The existing Neon schema was compared with the Alembic baseline and migrated to head; Render releases now apply future migrations. Any other database must be backed up and compared before baseline adoption. Credit/debit notes and manual payment records are append-only and do not modify original invoices. See the backend guide for legal-source dates, grouping limits, and tax-treatment cautions.
- `render.yaml` and the Vercel route fallback are deployment configuration, not proof of a live deployment. A deployment still needs provider-managed database/signing secrets, production CORS origins, and a staging smoke test.
- GSTIN checks validate format/state-code consistency only; they do not query GSTN or file returns.