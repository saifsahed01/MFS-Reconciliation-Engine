from decimal import Decimal
from django.core.management import call_command
from django.test import TestCase
from django.urls import reverse
from django.utils import timezone
from reconciliation.models import (
    LedgerEntry,
    LedgerTransaction,
    Order,
    PaymentEvent,
    ReconciliationAuditLog,
)
from reconciliation.services import ingest_and_reconcile, reconcile_payment_to_order


class ReconciliationEngineTests(TestCase):
    def setUp(self):
        call_command("seed_accounts")
        self.order = Order.objects.create(
            order_code="ORD-2001",
            total_amount=Decimal("1500.00"),
            expected_sender_ref="01711111111",
        )

    def assertAllTransactionsBalanced(self):
        for tx in LedgerTransaction.objects.prefetch_related("entries").all():
            debits = sum(
                (e.amount for e in tx.entries.all() if e.direction == LedgerEntry.Direction.DEBIT),
                Decimal("0.00"),
            )
            credits = sum(
                (e.amount for e in tx.entries.all() if e.direction == LedgerEntry.Direction.CREDIT),
                Decimal("0.00"),
            )
            self.assertEqual(debits, credits, f"Unbalanced transaction {tx.pk}")
            self.assertGreater(debits, Decimal("0.00"))

    def test_idempotent_duplicate_webhook(self):
        payload = {
            "provider": "bkash",
            "trx_id": "TRX-DUP-1",
            "amount": "1500.00",
            "sender_ref": "01711111111",
            "order_ref": "ORD-2001",
            "occurred_at": timezone.now().isoformat(),
        }
        ev1, created1 = ingest_and_reconcile(payload)
        ev2, created2 = ingest_and_reconcile(payload)

        self.assertTrue(created1)
        self.assertFalse(created2)
        self.assertEqual(ev1.id, ev2.id)
        self.assertEqual(PaymentEvent.objects.count(), 1)
        self.assertEqual(LedgerTransaction.objects.count(), 1)
        self.order.refresh_from_db()
        self.assertEqual(self.order.status, Order.Status.PAID)
        self.assertEqual(self.order.paid_amount, Decimal("1500.00"))
        self.assertAllTransactionsBalanced()

    def test_partial_payments_complete_order(self):
        ingest_and_reconcile(
            {
                "provider": "bkash",
                "trx_id": "TRX-PART-1",
                "amount": "600.00",
                "order_ref": "ORD-2001",
            }
        )
        self.order.refresh_from_db()
        self.assertEqual(self.order.status, Order.Status.PARTIALLY_PAID)
        self.assertEqual(self.order.paid_amount, Decimal("600.00"))

        ingest_and_reconcile(
            {
                "provider": "bkash",
                "trx_id": "TRX-PART-2",
                "amount": "900.00",
                "order_ref": "ORD-2001",
            }
        )
        self.order.refresh_from_db()
        self.assertEqual(self.order.status, Order.Status.PAID)
        self.assertEqual(self.order.paid_amount, Decimal("1500.00"))
        self.assertAllTransactionsBalanced()

    def test_unmatched_payment_and_manual_reconciliation(self):
        event, created = ingest_and_reconcile(
            {
                "provider": "nagad",
                "trx_id": "TRX-UNM-1",
                "amount": "1500.00",
                "sender_ref": "01899999999",
            }
        )
        self.assertTrue(created)
        self.assertEqual(event.status, PaymentEvent.Status.UNMATCHED)
        self.assertIsNone(event.matched_order)

        reconciled = reconcile_payment_to_order(
            payment_event_id=event.id,
            order_code="ORD-2001",
            actor="admin_user",
            reason="Verified sender via support ticket",
        )
        self.assertEqual(reconciled.status, PaymentEvent.Status.MATCHED)
        self.assertEqual(reconciled.matched_order.order_code, "ORD-2001")
        self.assertEqual(ReconciliationAuditLog.objects.filter(payment_event=event).count(), 1)

        self.order.refresh_from_db()
        self.assertEqual(self.order.status, Order.Status.PAID)
        self.assertAllTransactionsBalanced()


class CreateOrderUITests(TestCase):
    def test_create_order_valid_submission(self):
        response = self.client.post(
            reverse("orders_and_payments"),
            data={
                "order_code": "ORD-AUTO-1",
                "total_amount": "1850.50",
                "expected_sender_ref": "01722222222",
            },
            follow=True,
        )
        self.assertEqual(response.status_code, 200)
        order = Order.objects.get(order_code="ORD-AUTO-1")
        self.assertEqual(order.total_amount, Decimal("1850.50"))
        self.assertEqual(order.expected_sender_ref, "01722222222")
        self.assertContains(response, "Created order ORD-AUTO-1 for 1850.50.")

    def test_create_order_rejects_duplicate_code(self):
        Order.objects.create(order_code="ORD-DUP", total_amount=Decimal("500.00"))
        response = self.client.post(
            reverse("orders_and_payments"),
            data={
                "order_code": "ORD-DUP",
                "total_amount": "500.00",
            },
            follow=True,
        )
        self.assertEqual(Order.objects.filter(order_code="ORD-DUP").count(), 1)
        self.assertContains(response, "already exists.")

    def test_create_order_rejects_non_positive_amount(self):
        response = self.client.post(
            reverse("orders_and_payments"),
            data={
                "order_code": "ORD-ZERO",
                "total_amount": "0.00",
            },
            follow=True,
        )
        self.assertFalse(Order.objects.filter(order_code="ORD-ZERO").exists())
        self.assertContains(response, "Total amount must be greater than 0.00.")