# MFS & Payment Reconciliation Engine

An idempotent, double-entry payment reconciliation engine and operator console for Mobile Financial Service (MFS) transactions, built with **Python**, **Django**, and **PostgreSQL**. It handles webhook retries, partial order settlements, suspense routing, auditable manual matching, and strict debit/credit ledger balancing.

| Area | Summary |
| :--- | :--- |
| **Repository** | `https://github.com/saifsahed01/MFS-Reconciliation-Engine` |
| **Tech Stack** | Python, Django, PostgreSQL (`psycopg`), `python-dotenv` |
| **Core Invariants** | `DECIMAL(12, 2)` precision, `(provider, trx_id)` idempotency, `select_for_update()`, balanced ledger entries |
| **Interfaces** | Webhook API (`POST /api/payments/ingest/`), Operator UI (`/`, `/overview/`, `/ledger/`), Django Admin (`/admin/`) |
| **Test Suite** | `python manage.py test` (engine, ledger balance invariants, and order creation UI) |

---

## Why This Project Exists

MFS payment callbacks and order settlements rarely arrive in a clean, linear order:

* **Duplicate deliveries & retries:** Gateways and network proxies retry requests, risking duplicate order credits or double ledger postings.
* **Missing or mismatched references:** Customers sometimes pay from an unexpected number or omit an order code, requiring safe suspense handling instead of silent drops.
* **Partial settlements:** Orders may be paid across multiple installments rather than a single transfer.
* **Concurrent writes:** Simultaneous webhook callbacks or operator actions can race on the same `Order` or `PaymentEvent`.
* **Float rounding errors:** Binary floating-point math causes precision drift on currency calculations.

---

## 3. What It Does & Why It Is Impactful

### Capabilities
* **Idempotent Webhook Ingestion (`POST /api/payments/ingest/`):** Protected by `X-Webhook-Token` and backed by a unique constraint on `(provider, trx_id)` so retries return the existing `PaymentEvent` without double-posting ledger entries or double-counting payments.
* **Order Matching & Partial Settlements:** Matches payments to `Order` records via `order_ref` (or `expected_sender_ref`), accumulates `paid_amount` incrementally across partial payments, transitions order state (`pending` $\rightarrow$ `partially_paid` $\rightarrow$ `paid`), and routes unmatched funds to `unmatched` status.
* **Double-Entry Ledger & Manual Reconciliation:** Posts balanced `debit` and `credit` `LedgerEntry` lines per `LedgerTransaction` using `select_for_update()` inside `transaction.atomic()`, paired with operator UI views (`/`, `/overview/`, `/ledger/`), Django Admin (`/admin/`), and `ReconciliationAuditLog` tracking.

### Why It Is Impactful
* **Demonstrates production financial engineering fundamentals:** Idempotency keys, `Decimal` math, `select_for_update()`, `transaction.atomic()`, double-entry accounting, and audit logs address core fintech reliability requirements.
* **Eliminates silent money loss and accounting drift:** Unmatched funds are safely captured, partial payments are tracked accurately, and every state change has balanced ledger entries and an audit trail (`actor`, `reason`, before/after state).
* **Bridges backend logic with operational usability:** Combines the reconciliation engine with an operator queue, browser order creation form, audit log viewer, and automated test suite (`python manage.py test`).

---

## 4. Core Architecture & Financial Invariants

* **Fixed-Point Decimal Math (`Decimal`, `DECIMAL(12, 2)`)**: Monetary values use fixed-point decimals rather than binary floating-point numbers to prevent rounding drift across order totals, partial payments, and ledger postings.
* **Strict Webhook Idempotency**: Enforces uniqueness on `(provider, trx_id)` so duplicate webhook deliveries or provider retries return the existing `PaymentEvent` without double-posting ledger entries or double-counting order payments.
* **Row-Level Concurrency Control (`select_for_update()`)**: Wraps matching, partial accumulation, manual reconciliation, and ledger posting inside atomic database transactions (`transaction.atomic()`) with row-level locks on `Order` and `PaymentEvent` rows.
* **Balanced Double-Entry Ledger**: Every `LedgerTransaction` pairs `LedgerEntry` rows with `debit` and `credit` directions such that total debits equal total credits across the chart of accounts (`LedgerAccount`).
* **Auditable Manual Reconciliation**: Operator actions that match `unmatched` or `partial` payments to open orders post a balanced suspense-to-revenue transfer and write a `ReconciliationAuditLog` entry with before/after state and operator reason.

### System Architecture Diagram

```text
+-----------------------------------------------------------------------+
|                        Clients & Operator UI                          |
|                                                                       |
|  MFS Webhook Sender        Operator Browser           Django Admin    |
|  POST /api/payments/       /, /overview/, /ledger/    /admin/         |
|  ingest/ (X-Webhook-Token) Create Order & Match       Model/Inline    |
+------------|---------------------------|----------------------|--------+
             |                           |                      |
             v                           v                      |
+-----------------------------------------------------------------------+
|                       Django Views & URLs                             |
|  reconciliation/urls.py -> views.py (validation, auth, messages)    |
+------------------------------------|----------------------------------+
                                     |
                                     v
+-----------------------------------------------------------------------+
|                   Reconciliation Service Layer                        |
|  reconciliation/services.py                                           |
|  - ingest_and_reconcile(payload)                                      |
|  - reconcile_payment_to_order(payment_event_id, order_code, ...)    |
|  - transaction.atomic() + select_for_update() + Decimal arithmetic    |
+------------|---------------------------------------|------------------+
             |                                       |
             v                                       v
+-------------------------------+       +-------------------------------+
|   Domain & Audit Models       |       |    Double-Entry Ledger        |
|                               |       |                               |
|  Order                        |       |  LedgerAccount                |
|  PaymentEvent                 |       |  LedgerTransaction            |
|  ReconciliationAuditLog       |       |  LedgerEntry (debit / credit) |
+-------------------------------+       +-------------------------------+
             |                                       |
             +-------------------+-------------------+
                                 |
                                 v
+-----------------------------------------------------------------------+
|                 PostgreSQL (psycopg + python-dotenv)                  |
|  - UNIQUE (provider, trx_id)                                          |
|  - UNIQUE order_code                                                  |
|  - DECIMAL(12, 2) fixed-point columns                                 |
|  - Row locks during atomic transactions                               |
+-----------------------------------------------------------------------+
```

---

## Domain & Ledger Class Diagram

```text
+-----------------------------------+
|               Order               |
+-----------------------------------+
| + order_code : CharField (unique) |
| + total_amount : Decimal(12, 2)   |
| + paid_amount : Decimal(12, 2)    |
| + expected_sender_ref : CharField |
| + status : CharField              |
|   [pending|partially_paid|paid]   |
| + created_at : DateTimeField      |
| + updated_at : DateTimeField      |
+-----------------------------------+
                  ^
                  | matched_order (FK, 0..1 to 0..*)
                  |
+-----------------------------------+        1        * +---------------------------+
|           PaymentEvent            |------------------>|   ReconciliationAuditLog  |
+-----------------------------------+                   +---------------------------+
| + provider : CharField            |                   | + payment_event : FK      |
| + trx_id : CharField              |                   | + order : FK (nullable)   |
| + amount : Decimal(12, 2)         |                   | + actor : CharField       |
| + sender_ref : CharField          |                   | + action : CharField      |
| + order_ref : CharField           |                   | + reason : TextField      |
| + status : CharField              |                   | + before_state : JSONField|
|   [unmatched|partial|matched]     |                   | + after_state : JSONField |
| + occurred_at : DateTimeField     |                   | + created_at : DateTimeField|
| + created_at : DateTimeField      |                   +---------------------------+
| --                                |                                 ^
| UNIQUE (provider, trx_id)         |                                 | order (FK, 0..1 to 0..*)
+-----------------------------------+                   +---------------+-----------+
                                                        |           Order           |
                                                        +---------------------------+

+-----------------------------------+        1        * +---------------------------+
|         LedgerTransaction         |------------------>|        LedgerEntry        |
+-----------------------------------+                   +---------------------------+
| + reference_type : CharField      |                   | + transaction : FK        |
| + reference_id : CharField        |                   | + account : FK            |
| + description : CharField         |                   | + direction : CharField   |
| + created_at : DateTimeField      |                   |   [debit | credit]        |
+-----------------------------------+                   | + amount : Decimal(12, 2) |
                  ^                                     | + created_at : DateTimeField|
                  |                                     +---------------------------+
                  |                                                   *
                  |                                                   | account (FK)
                  |                                                   v
                  |                                     +---------------------------+
                  |                                     |       LedgerAccount       |
                  |                                     +---------------------------+
                  |                                     | + code : CharField (unique)|
                  |                                     | + name : CharField        |
                  |                                     | + account_type : CharField|
                  |                                     | + is_active : BooleanField|
                  |                                     +---------------------------+
```

---

## Core Financial Invariants

* **Fixed-Point Currency Arithmetic:** All order amounts, payment amounts, and ledger entries use `Decimal` (`DECIMAL(12, 2)`)—never binary `float`.
* **Webhook Idempotency:** A unique constraint on `(provider, trx_id)` ensures duplicate deliveries return the existing `PaymentEvent` without creating a second transaction or altering balances twice.
* **Pessimistic Row Locking:** State updates and ledger postings run inside `transaction.atomic()` with `select_for_update()` on locked rows to prevent race conditions.
* **Balanced Double-Entry Accounting:** Every `LedgerTransaction` groups balanced `debit` and `credit` `LedgerEntry` records where total debits equal total credits.
* **Full Audit Trail:** Manual reconciliation writes a `ReconciliationAuditLog` entry capturing `actor`, `action`, `reason`, and before/after state snapshots.

---

## Repository Structure

```text
MFS-Reconciliation-Engine/
├── manage.py
├── LICENSE
├── README.md
└── reconciliation/
    ├── models.py
    ├── services.py
    ├── views.py
    ├── urls.py
    ├── admin.py
    ├── tests.py
    └── management/
        └── commands/
            └── seed_accounts.py
```

---

## Local Setup (Windows, VS Code, Local PostgreSQL)

1. **Clone the repository and enter the project folder**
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
   * Start your local PostgreSQL service and create the target database (for example, `mfs_reconcile`).
   * Add your PostgreSQL connection settings and webhook secret token to `.env` (loaded via `python-dotenv`).

4. **Apply migrations, seed accounts, and run tests**
   ```powershell
   python manage.py makemigrations reconciliation
   python manage.py migrate
   python manage.py seed_accounts
   python manage.py test
   ```

5. **Run the development server**
   ```powershell
   python manage.py runserver
   ```

---

## API & Operator Workflow Examples

### 1. Ingest a Payment Webhook

* **Endpoint:** `POST /api/payments/ingest/`
* **Headers:** `Content-Type: application/json`, `X-Webhook-Token: <your-token>`

```powershell
Invoke-RestMethod -Uri "http://127.0.0.1:8000/api/payments/ingest/" `
  -Method Post `
  -Headers @{"Content-Type"="application/json"; "X-Webhook-Token"="local-dev-webhook-token"} `
  -Body '{"provider":"bkash","trx_id":"TRX-6001","amount":"1500.00","sender_ref":"01711111111","order_ref":"ORD-6001"}'
```

* Re-sending the same `provider` and `trx_id` hits the idempotency path without double-posting.
* Payments without a matching order land in `unmatched` status so an operator can review and reconcile them.

---

## 10. Operator UI & Django Admin

* **Reconciliation Queue (`/`)**: Review `unmatched` and `partial` payment events, select an open order, record a reconciliation reason, and execute manual matching.
* **Orders & Payments (`/overview/`)**: Create orders from the browser, inspect order balances (`paid_amount` vs. `total_amount`) and statuses, view recent payment events, and audit manual reconciliation history.
* **Ledger & Audit (`/ledger/`)**: Inspect `LedgerTransaction` records, paired `debit`/`credit` `LedgerEntry` lines, and per-transaction balance status.
* **Django Admin (`/admin/`)**: Staff inspection and search across orders, payment events, accounts, audit logs, and ledger transactions with inline ledger entries.