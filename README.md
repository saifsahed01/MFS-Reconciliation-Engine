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

## System Architecture

```mermaid
flowchart TB
    subgraph Clients["Clients & Operators"]
        MFS["MFS Webhook Sender\n(bKash / Nagad / etc.)"]
        OP["Operator / Staff\n(Browser & Django Admin)"]
    end

    subgraph DjangoApp["Django Application (Python)"]
        API["Webhook Ingestion API\nPOST /api/payments/ingest/\n(X-Webhook-Token check)"]
        UI["Operator Web Views\n/ · /overview/ · /ledger/"]
        ADMIN["Django Admin\n/admin/"]
        SVC["Reconciliation Service Layer\n(services.py)\nIdempotency · select_for_update()\nPartial Match · Manual Match · Audit"]
    end

    subgraph DataLayer["PostgreSQL Database (psycopg · DECIMAL(12, 2))"]
        ORDERS[("Order")]
        PEVENTS[("PaymentEvent\nUNIQUE(provider, trx_id)")]
        ACCTS[("LedgerAccount")]
        TXNS[("LedgerTransaction")]
        ENTRIES[("LedgerEntry\nDebit / Credit")]
        AUDIT[("ReconciliationAuditLog")]
    end

    MFS -->|"JSON Payload + Token"| API
    OP -->|"Create Order / Match / Inspect"| UI
    OP -->|"Staff CRUD & Inline Entries"| ADMIN

    API -->|"Atomic Transaction"| SVC
    UI -->|"Atomic Transaction"| SVC
    ADMIN --> ORDERS
    ADMIN --> PEVENTS
    ADMIN --> TXNS

    SVC --> PEVENTS
    SVC --> ORDERS
    SVC --> TXNS
    SVC --> ENTRIES
    SVC --> ACCTS
    SVC --> AUDIT

    TXNS ---|"1 : N"| ENTRIES
    ACCTS ---|"1 : N"| ENTRIES
    ORDERS ---|"1 : N"| PEVENTS
    PEVENTS ---|"1 : N"| AUDIT
    ORDERS -.->|"0..1 : N"| AUDIT
```

---

## Domain & Ledger Class Diagram

```mermaid
classDiagram
    class Order {
        +int id
        +CharField order_code
        +DecimalField total_amount
        +DecimalField paid_amount
        +CharField expected_sender_ref
        +CharField status
        +DateTimeField created_at
        +DateTimeField updated_at
    }

    class PaymentEvent {
        +int id
        +CharField provider
        +CharField trx_id
        +DecimalField amount
        +CharField sender_ref
        +CharField status
        +ForeignKey matched_order
        +DateTimeField occurred_at
        +DateTimeField created_at
    }

    class LedgerAccount {
        +int id
        +CharField code
        +CharField name
        +CharField account_type
        +BooleanField is_active
    }

    class LedgerTransaction {
        +int id
        +CharField reference_type
        +CharField reference_id
        +CharField description
        +DateTimeField created_at
    }

    class LedgerEntry {
        +int id
        +ForeignKey transaction
        +ForeignKey account
        +CharField direction
        +DecimalField amount
        +DateTimeField created_at
    }

    class ReconciliationAuditLog {
        +int id
        +ForeignKey payment_event
        +ForeignKey order
        +CharField actor
        +CharField action
        +TextField reason
        +JSONField before_state
        +JSONField after_state
        +DateTimeField created_at
    }

    Order "1" <-- "0..*" PaymentEvent : matched_order
    LedgerTransaction "1" <-- "2..*" LedgerEntry : transaction
    LedgerAccount "1" <-- "0..*" LedgerEntry : account
    PaymentEvent "1" <-- "0..*" ReconciliationAuditLog : payment_event
    Order "0..1" <-- "0..*" ReconciliationAuditLog : order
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

### 2. Operator Console & Admin Routes

* **`/overview/`**: Create orders from the form, inspect order `paid_amount` vs. `total_amount` and status, review recent payment events, and view audit logs.
* **`/`**: Work through `unmatched` and `partial` payment events in the reconciliation queue with an operator reason.
* **`/ledger/`**: Inspect `LedgerTransaction` records, paired `debit`/`credit` entries, and transaction balance checks.
* **`/admin/`**: Inspect and manage records in Django Admin, including inline `LedgerEntry` items on transactions.

---

## License

Distributed under the **MIT License**. See [LICENSE](LICENSE) for details.