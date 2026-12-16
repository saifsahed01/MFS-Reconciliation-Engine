from django.urls import path
from reconciliation.views import ingest_payment

urlpatterns = [
    path("api/payments/ingest/", ingest_payment, name="ingest_payment"),
]