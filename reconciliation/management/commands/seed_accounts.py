from django.core.management.base import BaseCommand
from reconciliation.models import LedgerAccount

DEFAULT_ACCOUNTS = [
    ("1010", "MFS Clearing Asset", LedgerAccount.AccountType.ASSET),
    ("2010", "Customer Advance Liability", LedgerAccount.AccountType.LIABILITY),
    ("4010", "Merchant Revenue", LedgerAccount.AccountType.REVENUE),
    ("2090", "Unmatched Payment Suspense", LedgerAccount.AccountType.LIABILITY),
    ("5010", "Gateway Fee Expense", LedgerAccount.AccountType.EXPENSE),
]


class Command(BaseCommand):
    help = "Seed default chart of accounts for MFS reconciliation"

    def handle(self, *args, **options):
        for code, name, account_type in DEFAULT_ACCOUNTS:
            LedgerAccount.objects.get_or_create(
                code=code,
                defaults={"name": name, "account_type": account_type, "is_active": True},
            )
        self.stdout.write(self.style.SUCCESS("Default ledger accounts seeded."))