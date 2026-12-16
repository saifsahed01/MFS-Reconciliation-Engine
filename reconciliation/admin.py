from django.contrib import admin
from reconciliation.models import (
    LedgerAccount,
    LedgerEntry,
    LedgerTransaction,
    Order,
    PaymentEvent,
    ReconciliationAuditLog,
)


class LedgerEntryInline(admin.TabularInline):
    model = LedgerEntry
    extra = 0
    can_delete = False
    readonly_fields = ("account", "direction", "amount", "created_at")


@admin.register(Order)
class OrderAdmin(admin.ModelAdmin):
    list_display = ("order_code", "status", "total_amount", "paid_amount", "expected_sender_ref", "created_at")
    list_filter = ("status", "created_at")
    search_fields = ("order_code", "expected_sender_ref")
    readonly_fields = ("created_at", "updated_at")


@admin.register(PaymentEvent)
class PaymentEventAdmin(admin.ModelAdmin):
    list_display = ("provider", "trx_id", "amount", "status", "matched_order", "sender_ref", "occurred_at")
    list_filter = ("provider", "status", "occurred_at")
    search_fields = ("trx_id", "sender_ref", "matched_order__order_code")
    readonly_fields = ("created_at",)


@admin.register(LedgerTransaction)
class LedgerTransactionAdmin(admin.ModelAdmin):
    list_display = ("id", "reference_type", "reference_id", "description", "created_at")
    list_filter = ("reference_type", "created_at")
    search_fields = ("reference_id", "description")
    readonly_fields = ("created_at",)
    inlines = [LedgerEntryInline]


@admin.register(ReconciliationAuditLog)
class ReconciliationAuditLogAdmin(admin.ModelAdmin):
    list_display = ("id", "action", "actor", "payment_event", "order", "reason", "created_at")
    list_filter = ("action", "created_at")
    search_fields = ("actor", "reason", "payment_event__trx_id", "order__order_code")
    readonly_fields = ("payment_event", "order", "actor", "action", "reason", "before_state", "after_state", "created_at")


@admin.register(LedgerAccount)
class LedgerAccountAdmin(admin.ModelAdmin):
    list_display = ("code", "name", "account_type", "is_active")
    list_filter = ("account_type", "is_active")
    search_fields = ("code", "name")