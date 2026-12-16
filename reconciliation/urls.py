from django.urls import path
from reconciliation.views import (
    ingest_payment,
    ledger_explorer,
    orders_and_payments,
    reconciliation_queue,
)

urlpatterns = [
    path("", reconciliation_queue, name="reconciliation_queue"),
    path("overview/", orders_and_payments, name="orders_and_payments"),
    path("ledger/", ledger_explorer, name="ledger_explorer"),
    path("api/payments/ingest/", ingest_payment, name="ingest_payment"),
]