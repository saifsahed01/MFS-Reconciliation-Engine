# MFS & Payment Reconciliation Engine

An idempotent, double-entry payment reconciliation backend and operator console built with **Python**, **Django**, and **PostgreSQL**. Designed to ingest Mobile Financial Service (MFS) webhook events safely under retries, match payments to orders (including partial payments and suspense routing), support auditable manual reconciliation, and enforce strict double-entry ledger balance.

---

## 1. What This Project Is

The **MFS & Payment Reconciliation Engine** is a transactional backend service and operator web console built with **Python**, **Django**, and **PostgreSQL** (`psycopg`, `python-dotenv`). It models how a commerce or fintech platform ingests asynchronous Mobile Financial Service (MFS) payment notifications, matches money received against customer orders, maintains a balanced double-entry accounting ledger, and gives operations staff a structured workflow to resolve exceptions.

---

## 2. Why This Project Exists

In real-world payment integrations—especially mobile wallet and MFS flows—things rarely arrive in a clean, one-to-one sequence:

* **Network retries and duplicate webhooks:** Payment gateways or webhook senders retry failed HTTP calls, creating the risk of recording the same transaction twice.
* **Missing or mistyped order references:** Customers often pay from a different phone number or omit an order code, leaving incoming funds unlinked to any order.
* **Split or partial payments:** A single order may be settled across multiple smaller payments rather than one exact transfer.
* **Concurrent updates:** Two callbacks or an operator match and an automated webhook can hit the same order or payment record at the same time.
* **Floating-point rounding bugs:** Binary floats (`float`) introduce precision errors on currency arithmetic.

This project was built to solve those problems cleanly using database-enforced invariants, fixed-point decimals, row-level locking, and auditable double-entry accounting rather than ad-hoc status flags.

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

## 5. Class Diagram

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

## 6. End-to-End Flow Guide

### Flow 1: Order Creation (Browser / Admin / API Setup)
1. An operator opens `/overview/` and submits **Create New Order** (`order_code`, `total_amount`, optional `expected_sender_ref`).
2. `orders_and_payments` validates `order_code`, parses `total_amount` as a positive `Decimal` rounded to `0.01`, checks for duplicates, and creates an `Order` with `paid_amount = 0.00` and `status = pending`.

### Flow 2: Webhook Ingestion, Idempotency & Auto-Matching
1. A provider webhook hits `POST /api/payments/ingest/` with `X-Webhook-Token` and JSON payload (`provider`, `trx_id`, `amount`, optional `sender_ref` and `order_ref`).
2. Inside `ingest_and_reconcile` (`transaction.atomic()`):
   * **Idempotency check:** If `(provider, trx_id)` already exists, return the existing `PaymentEvent` (`created = False`) without creating duplicate ledger entries or re-applying funds.
   * **Persistence & locking:** Create the `PaymentEvent` and lock any candidate `Order` row via `select_for_update()`.
   * **Matched vs. Unmatched path:**
     * **Matched / Partial:** Increment `Order.paid_amount`, transition `Order.status` (`partially_paid` if `paid_amount < total_amount`, `paid` if `paid_amount >= total_amount`), set `PaymentEvent.status` (`partial` or `matched`), and post balanced double-entry `LedgerEntry` lines.
     * **Unmatched:** Set `PaymentEvent.status = unmatched` with `matched_order = None`, and post a balanced suspense entry so funds are accounted for without guessing an order.

### Flow 3: Manual Reconciliation & Audit Trail
1. An operator opens `/` (**Reconciliation Queue**), sees `unmatched` (and `partial`) `PaymentEvent` rows, chooses an open `Order`, enters a `reason`, and clicks **Match**.
2. Inside `reconcile_payment_to_order` (`transaction.atomic()`):
   * Lock the `PaymentEvent` and target `Order` rows with `select_for_update()`.
   * Capture `before_state`, link `PaymentEvent.matched_order`, update `Order.paid_amount` and `Order.status`, and post a balanced `LedgerTransaction` moving funds out of suspense into order/revenue settlement.
   * Create a `ReconciliationAuditLog` record storing `actor`, `action`, `reason`, `before_state`, and `after_state`.
   * Surface a confirmation message and refresh the queue, `/overview/`, and `/ledger/` views.

---

## 7. Tech Stack & Repository Structure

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

## 8. Local Setup (Windows, VS Code, Local PostgreSQL)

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

## 9. API Usage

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

## 10. Operator UI & Django Admin

* **Reconciliation Queue (`/`)**: Review `unmatched` and `partial` payment events, select an open order, record a reconciliation reason, and execute manual matching.
* **Orders & Payments (`/overview/`)**: Create orders from the browser, inspect order balances (`paid_amount` vs. `total_amount`) and statuses, view recent payment events, and audit manual reconciliation history.
* **Ledger & Audit (`/ledger/`)**: Inspect `LedgerTransaction` records, paired `debit`/`credit` `LedgerEntry` lines, and per-transaction balance status.
* **Django Admin (`/admin/`)**: Staff inspection and search across orders, payment events, accounts, audit logs, and ledger transactions with inline ledger entries.