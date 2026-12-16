from decimal import Decimal
from django.db import models
from django.db.models import CheckConstraint, Q, UniqueConstraint


class Order(models.Model):
    class Status(models.TextChoices):
        PENDING = "pending", "Pending"
        PARTIALLY_PAID = "partially_paid", "Partially Paid"
        PAID = "paid", "Paid"
        DISPUTED = "disputed", "Disputed"

    order_code = models.CharField(max_length=64, unique=True)
    total_amount = models.DecimalField(max_digits=12, decimal_places=2)
    paid_amount = models.DecimalField(max_digits=12, decimal_places=2, default=Decimal("0.00"))
    expected_sender_ref = models.CharField(max_length=64, blank=True, db_index=True)
    status = models.CharField(max_length=20, choices=Status.choices, default=Status.PENDING, db_index=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        constraints = [
            CheckConstraint(condition=Q(total_amount__gt=Decimal("0.00")), name="order_total_amount_gt_zero"),
            CheckConstraint(condition=Q(paid_amount__gte=Decimal("0.00")), name="order_paid_amount_gte_zero"),
        ]

    def __str__(self) -> str:
        return f"{self.order_code} ({self.status})"


class PaymentEvent(models.Model):
    class Provider(models.TextChoices):
        BKASH = "bkash", "bKash"
        NAGAD = "nagad", "Nagad"
        BANK = "bank", "Bank Transfer"

    class Status(models.TextChoices):
        RECEIVED = "received", "Received"
        MATCHED = "matched", "Matched"
        PARTIAL = "partial", "Partial"
        UNMATCHED = "unmatched", "Unmatched"
        DUPLICATE = "duplicate", "Duplicate"

    provider = models.CharField(max_length=20, choices=Provider.choices)
    trx_id = models.CharField(max_length=100)
    amount = models.DecimalField(max_digits=12, decimal_places=2)
    sender_ref = models.CharField(max_length=64, blank=True, db_index=True)
    matched_order = models.ForeignKey(
        Order,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="payment_events",
    )
    status = models.CharField(max_length=20, choices=Status.choices, default=Status.RECEIVED, db_index=True)
    raw_payload = models.JSONField(default=dict, blank=True)
    occurred_at = models.DateTimeField()
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        constraints = [
            UniqueConstraint(fields=["provider", "trx_id"], name="unique_provider_trx_id"),
            CheckConstraint(condition=Q(amount__gt=Decimal("0.00")), name="payment_amount_gt_zero"),
        ]

    def __str__(self) -> str:
        return f"{self.provider}:{self.trx_id} ({self.amount})"


class LedgerAccount(models.Model):
    class AccountType(models.TextChoices):
        ASSET = "asset", "Asset"
        LIABILITY = "liability", "Liability"
        EQUITY = "equity", "Equity"
        REVENUE = "revenue", "Revenue"
        EXPENSE = "expense", "Expense"

    code = models.CharField(max_length=40, unique=True)
    name = models.CharField(max_length=120)
    account_type = models.CharField(max_length=20, choices=AccountType.choices)
    is_active = models.BooleanField(default=True)

    def __str__(self) -> str:
        return f"{self.code} - {self.name}"


class LedgerTransaction(models.Model):
    reference_type = models.CharField(max_length=50)
    reference_id = models.CharField(max_length=100)
    description = models.CharField(max_length=255, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        indexes = [models.Index(fields=["reference_type", "reference_id"])]

    def __str__(self) -> str:
        return f"TX#{self.pk} [{self.reference_type}:{self.reference_id}]"


class LedgerEntry(models.Model):
    class Direction(models.TextChoices):
        DEBIT = "debit", "Debit"
        CREDIT = "credit", "Credit"

    transaction = models.ForeignKey(LedgerTransaction, on_delete=models.CASCADE, related_name="entries")
    account = models.ForeignKey(LedgerAccount, on_delete=models.PROTECT, related_name="entries")
    direction = models.CharField(max_length=10, choices=Direction.choices)
    amount = models.DecimalField(max_digits=12, decimal_places=2)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        constraints = [
            CheckConstraint(condition=Q(amount__gt=Decimal("0.00")), name="ledger_entry_amount_gt_zero"),
        ]

    def __str__(self) -> str:
        return f"{self.direction.upper()} {self.amount} -> {self.account.code}"



class ReconciliationAuditLog(models.Model):
    payment_event = models.ForeignKey(
        PaymentEvent,
        on_delete=models.CASCADE,
        related_name="audit_logs",
    )
    order = models.ForeignKey(
        Order,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="audit_logs",
    )
    actor = models.CharField(max_length=120, default="system")
    action = models.CharField(max_length=60)
    reason = models.TextField(blank=True)
    before_state = models.JSONField(default=dict, blank=True)
    after_state = models.JSONField(default=dict, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    def __str__(self) -> str:
        return f"{self.action} on {self.payment_event} by {self.actor}"