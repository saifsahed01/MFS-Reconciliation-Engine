from decimal import Decimal
from django.db import IntegrityError, transaction
from django.utils import timezone
from reconciliation.models import (
    LedgerAccount,
    LedgerEntry,
    LedgerTransaction,
    Order,
    PaymentEvent,
)


def post_balanced_transaction(reference_type: str, reference_id: str, description: str, postings: list[tuple[str, str, Decimal]]):
    """postings is a list of (account_code, direction, amount)."""
    total_debits = sum((amt for _, direction, amt in postings if direction == LedgerEntry.Direction.DEBIT), Decimal("0.00"))
    total_credits = sum((amt for _, direction, amt in postings if direction == LedgerEntry.Direction.CREDIT), Decimal("0.00"))
    if total_debits != total_credits or total_debits <= Decimal("0.00"):
        raise ValueError("Ledger transaction must have equal, positive debit and credit totals.")

    tx = LedgerTransaction.objects.create(
        reference_type=reference_type,
        reference_id=reference_id,
        description=description,
    )
    accounts = {acc.code: acc for acc in LedgerAccount.objects.filter(code__in=[c for c, _, _ in postings])}
    for code, direction, amount in postings:
        LedgerEntry.objects.create(
            transaction=tx,
            account=accounts[code],
            direction=direction,
            amount=amount,
        )
    return tx


def ingest_and_reconcile(payload: dict) -> tuple[PaymentEvent, bool]:
    """Returns (payment_event, created_new)."""
    provider = payload["provider"]
    trx_id = payload["trx_id"].strip()
    amount = Decimal(str(payload["amount"])).quantize(Decimal("0.01"))
    sender_ref = payload.get("sender_ref", "").strip()
    order_code = payload.get("order_ref", "").strip()
    occurred_at = payload.get("occurred_at") or timezone.now()

    try:
        with transaction.atomic():
            event = PaymentEvent.objects.create(
                provider=provider,
                trx_id=trx_id,
                amount=amount,
                sender_ref=sender_ref,
                status=PaymentEvent.Status.RECEIVED,
                raw_payload=payload,
                occurred_at=occurred_at,
            )

            candidate_qs = Order.objects.select_for_update().exclude(status=Order.Status.PAID)
            if order_code:
                order = candidate_qs.filter(order_code=order_code).first()
            elif sender_ref:
                order = candidate_qs.filter(expected_sender_ref=sender_ref).order_by("created_at").first()
            else:
                order = None

            if not order:
                event.status = PaymentEvent.Status.UNMATCHED
                event.save(update_fields=["status"])
                post_balanced_transaction(
                    reference_type="payment_event",
                    reference_id=f"{provider}:{trx_id}",
                    description=f"Unmatched payment {trx_id} held in suspense",
                    postings=[
                        ("1010", LedgerEntry.Direction.DEBIT, amount),
                        ("2090", LedgerEntry.Direction.CREDIT, amount),
                    ],
                )
                return event, True

            remaining = (order.total_amount - order.paid_amount).quantize(Decimal("0.01"))
            event.matched_order = order

            if amount <= remaining:
                order.paid_amount = (order.paid_amount + amount).quantize(Decimal("0.01"))
                if order.paid_amount >= order.total_amount:
                    order.status = Order.Status.PAID
                    event.status = PaymentEvent.Status.MATCHED
                else:
                    order.status = Order.Status.PARTIALLY_PAID
                    event.status = PaymentEvent.Status.PARTIAL
                order.save(update_fields=["paid_amount", "status", "updated_at"])
                event.save(update_fields=["matched_order", "status"])

                post_balanced_transaction(
                    reference_type="order_payment",
                    reference_id=f"{order.order_code}:{trx_id}",
                    description=f"Payment {trx_id} applied to {order.order_code}",
                    postings=[
                        ("1010", LedgerEntry.Direction.DEBIT, amount),
                        ("4010", LedgerEntry.Direction.CREDIT, amount),
                    ],
                )
            else:
                # Overpayment: flag for manual review and park in suspense until operator resolves
                event.status = PaymentEvent.Status.UNMATCHED
                event.save(update_fields=["matched_order", "status"])
                post_balanced_transaction(
                    reference_type="payment_event",
                    reference_id=f"{provider}:{trx_id}",
                    description=f"Overpayment {trx_id} on {order.order_code} held for review",
                    postings=[
                        ("1010", LedgerEntry.Direction.DEBIT, amount),
                        ("2090", LedgerEntry.Direction.CREDIT, amount),
                    ],
                )

            return event, True

    except IntegrityError:
        existing = PaymentEvent.objects.filter(provider=provider, trx_id=trx_id).first()
        if existing:
            return existing, False
        raise