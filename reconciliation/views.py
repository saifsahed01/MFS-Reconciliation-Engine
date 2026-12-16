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