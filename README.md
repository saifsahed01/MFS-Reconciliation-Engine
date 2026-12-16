# MFS & Payment Reconciliation Engine

An idempotent, double-entry payment reconciliation backend and operator console built with **Python**, **Django**, and **PostgreSQL**. Designed to ingest Mobile Financial Service (MFS) webhook events safely under retries, match payments to orders (including partial payments and suspense routing), support auditable manual reconciliation, and enforce strict double-entry ledger balance.

---

## Core Architecture & Financial Invariants

* **Fixed-Point Decimal Math (`Decimal`, `DECIMAL(12, 2)`)**: Monetary values use fixed-point decimals rather than binary floating-point numbers to prevent rounding drift across order totals, partial payments, and ledger postings.
* **Strict Webhook Idempotency**: Enforces uniqueness on `(provider, trx_id)` so duplicate webhook deliveries or provider retries return the existing `PaymentEvent` without double-posting ledger entries or double-counting order payments.
* **Row-Level Concurrency Control (`select_for_update()`)**: Wraps matching, partial accumulation, manual reconciliation, and ledger posting inside atomic database transactions (`transaction.atomic()`) with row-level locks on `Order` and `PaymentEvent` rows.
* **Balanced Double-Entry Ledger**: Every `LedgerTransaction` pairs `LedgerEntry` rows with `debit` and `credit` directions such that total debits equal total credits across the chart of accounts (`LedgerAccount`).
* **Auditable Manual Reconciliation**: Operator actions that match `unmatched` or `partial` payments to open orders post a balanced suspense-to-revenue transfer and write a `ReconciliationAuditLog` entry with before/after state and operator reason.

---

## Tech Stack & Repository Structure

* **Language & Framework**: Python, Django
* **Database**: PostgreSQL (`psycopg`, configured via `python-dotenv` in `.env` for local Windows execution)
* **Core App (`reconciliation`)**:
  * `models.py` — `Order`, `PaymentEvent`, `LedgerAccount`, `LedgerTransaction`, `LedgerEntry`, `ReconciliationAuditLog`
  * `services.py` — Webhook ingestion, automatic/partial matching, balanced double-entry ledger posting, and manual reconciliation with audit logging
  * `management/commands/seed_accounts.py` — Seeds default ledger accounts
  * `views.py` & `urls.py` — Webhook ingestion endpoint (`POST /api/payments/ingest/`) and operator web views (`/`, `/overview/`, `/ledger/`)
  * `admin.py` — Django Admin registrations with inline `LedgerEntry` rows
  * `tests.py` — Unit, integration, and UI view tests

---

## Local Setup (Windows, VS Code, Local PostgreSQL)

1. **Clone and enter the repository**
   ```powershell
   git clone https://github.com/saifsahed01/MFS-Reconciliation-Engine.git
   cd MFS-Reconciliation-Engine
   ```

2. **Create and activate a virtual environment, then install dependencies**
   ```powershell
   python -m venv .venv
   .\.venv\Scripts\Activate.ps1
   pip install django psycopg python-dotenv
   ```

3. **Create the local PostgreSQL database and configure `.env`**
   * Ensure the local PostgreSQL service is running and create the `mfs_reconcile` database.
   * Add your PostgreSQL credentials and webhook token in `.env` (loaded via `python-dotenv`).

4. **Run migrations, seed accounts, and run tests**
   ```powershell
   python manage.py makemigrations reconciliation
   python manage.py migrate
   python manage.py seed_accounts
   python manage.py test
   ```

5. **Start the development server**
   ```powershell
   python manage.py runserver
   ```

---

## API Usage

### Ingest MFS Payment Webhook

* **Endpoint**: `POST /api/payments/ingest/`
* **Headers**:
  * `Content-Type: application/json`
  * `X-Webhook-Token: <your-webhook-token>`

Example request (PowerShell):

```powershell
Invoke-RestMethod -Uri "http://127.0.0.1:8000/api/payments/ingest/" `
  -Method Post `
  -Headers @{"Content-Type"="application/json"; "X-Webhook-Token"="local-dev-webhook-token"} `
  -Body '{"provider":"bkash","trx_id":"TRX-10001","amount":"1500.00","sender_ref":"01711111111","order_ref":"ORD-2001"}'
```

* **Replaying the same `(provider, trx_id)`** is idempotent and does not apply the payment twice.
* **Payments without a matching order** are recorded as `unmatched` and routed to suspense so an operator can review and reconcile them.

---

## Operator UI & Django Admin

* **Reconciliation Queue (`/`)**: Review `unmatched` and `partial` payment events, select an open order, record a reconciliation reason, and execute manual matching.
* **Orders & Payments (`/overview/`)**: Create orders from the browser, inspect order balances (`paid_amount` vs. `total_amount`) and statuses, view recent payment events, and audit manual reconciliation history.
* **Ledger & Audit (`/ledger/`)**: Inspect `LedgerTransaction` records, paired `debit`/`credit` `LedgerEntry` lines, and per-transaction balance status.
* **Django Admin (`/admin/`)**: Staff inspection and search across orders, payment events, accounts, audit logs, and ledger transactions with inline ledger entries.