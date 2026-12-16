import json
from decimal import Decimal, InvalidOperation
import os
from django.http import JsonResponse
from django.views.decorators.csrf import csrf_exempt
from django.views.decorators.http import require_POST
from reconciliation.services import ingest_and_reconcile

VALID_PROVIDERS = {"bkash", "nagad", "bank"}


def _authorized(request) -> bool:
    expected = os.environ.get("WEBHOOK_SHARED_TOKEN", "").strip()
    if not expected:
        return True
    provided = request.headers.get("X-Webhook-Token", "").strip()
    return provided == expected


@csrf_exempt
@require_POST
def ingest_payment(request):
    if not _authorized(request):
        return JsonResponse({"error": "Invalid or missing webhook token"}, status=401)

    try:
        data = json.loads(request.body.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError):
        return JsonResponse({"error": "Invalid JSON body"}, status=400)

    provider = str(data.get("provider", "")).strip().lower()
    trx_id = str(data.get("trx_id", "")).strip()
    raw_amount = data.get("amount")

    if provider not in VALID_PROVIDERS:
        return JsonResponse({"error": "Unsupported provider"}, status=400)
    if not trx_id:
        return JsonResponse({"error": "trx_id is required"}, status=400)

    try:
        amount = Decimal(str(raw_amount))
    except (InvalidOperation, TypeError):
        return JsonResponse({"error": "amount must be a valid decimal"}, status=400)

    if amount <= Decimal("0.00"):
        return JsonResponse({"error": "amount must be greater than 0.00"}, status=400)

    payload = {
        "provider": provider,
        "trx_id": trx_id,
        "amount": str(amount),
        "sender_ref": str(data.get("sender_ref", "")).strip(),
        "order_ref": str(data.get("order_ref", "")).strip(),
        "occurred_at": data.get("occurred_at"),
        "raw": data,
    }

    event, created_new = ingest_and_reconcile(payload)

    return JsonResponse(
        {
            "id": event.id,
            "provider": event.provider,
            "trx_id": event.trx_id,
            "amount": str(event.amount),
            "status": event.status,
            "matched_order": event.matched_order.order_code if event.matched_order else None,
            "idempotent_replay": not created_new,
        },
        status=201 if created_new else 200,
    )







#UI VIEWS ADDED
from decimal import Decimal, InvalidOperation
from django.contrib import messages
from django.db import IntegrityError, transaction
from django.db.models import Prefetch, Q, Sum
from django.shortcuts import redirect, render
from reconciliation.models import (
    LedgerEntry,
    LedgerTransaction,
    Order,
    PaymentEvent,
    ReconciliationAuditLog,
)
from reconciliation.services import reconcile_payment_to_order


def reconciliation_queue(request):
    if request.method == "POST":
        payment_id = request.POST.get("payment_id")
        order_code = request.POST.get("order_code", "").strip()
        reason = request.POST.get("reason", "").strip()
        actor = request.POST.get("actor", "").strip() or "operator"

        if not payment_id or not order_code:
            messages.error(request, "Please select an order before reconciling.")
            return redirect("reconciliation_queue")

        try:
            event = reconcile_payment_to_order(
                payment_event_id=int(payment_id),
                order_code=order_code,
                actor=actor,
                reason=reason,
            )
            messages.success(
                request,
                f"Reconciled {event.trx_id} ({event.amount}) to {order_code} [{event.status}].",
            )
        except Exception as exc:
            messages.error(request, f"Could not reconcile payment: {exc}")

        return redirect("reconciliation_queue")

    pending_events = (
        PaymentEvent.objects.select_related("matched_order")
        .filter(status__in=[PaymentEvent.Status.UNMATCHED, PaymentEvent.Status.PARTIAL])
        .order_by("-created_at")
    )
    open_orders = Order.objects.exclude(status=Order.Status.PAID).order_by("created_at")

    return render(
        request,
        "reconciliation/queue.html",
        {
            "pending_events": pending_events,
            "open_orders": open_orders,
        },
    )


def orders_and_payments(request):
    if request.method == "POST":
        order_code = request.POST.get("order_code", "").strip()
        raw_amount = request.POST.get("total_amount", "").strip()
        expected_sender_ref = request.POST.get("expected_sender_ref", "").strip()

        if not order_code:
            messages.error(request, "Order code is required.")
            return redirect("orders_and_payments")

        try:
            total_amount = Decimal(raw_amount).quantize(Decimal("0.01"))
        except (InvalidOperation, ValueError):
            messages.error(request, "Total amount must be a valid decimal number.")
            return redirect("orders_and_payments")

        if total_amount <= Decimal("0.00"):
            messages.error(request, "Total amount must be greater than 0.00.")
            return redirect("orders_and_payments")

        if Order.objects.filter(order_code=order_code).exists():
            messages.error(request, f"Order code '{order_code}' already exists.")
            return redirect("orders_and_payments")

        try:
            with transaction.atomic():
                order = Order.objects.create(
                    order_code=order_code,
                    total_amount=total_amount,
                    expected_sender_ref=expected_sender_ref,
                )
            messages.success(
                request,
                f"Created order {order.order_code} for {order.total_amount}.",
            )
        except IntegrityError:
            messages.error(request, f"Order code '{order_code}' already exists.")

        return redirect("orders_and_payments")

    orders = Order.objects.prefetch_related("payment_events").order_by("-created_at")
    payments = PaymentEvent.objects.select_related("matched_order").order_by("-created_at")[:50]
    audit_logs = ReconciliationAuditLog.objects.select_related("payment_event", "order").order_by("-created_at")[:30]

    return render(
        request,
        "reconciliation/overview.html",
        {
            "orders": orders,
            "payments": payments,
            "audit_logs": audit_logs,
        },
    )

def ledger_explorer(request):
    transactions = (
        LedgerTransaction.objects.prefetch_related(
            Prefetch("entries", queryset=LedgerEntry.objects.select_related("account").order_by("id"))
        )
        .annotate(
            debit_total=Sum(
                "entries__amount",
                filter=Q(entries__direction=LedgerEntry.Direction.DEBIT),
                default=Decimal("0.00"),
            ),
            credit_total=Sum(
                "entries__amount",
                filter=Q(entries__direction=LedgerEntry.Direction.CREDIT),
                default=Decimal("0.00"),
            ),
        )
        .order_by("-created_at")[:50]
    )

    return render(
        request,
        "reconciliation/ledger.html",
        {"transactions": transactions},
    )