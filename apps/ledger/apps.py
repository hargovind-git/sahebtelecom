from django.apps import AppConfig


class LedgerConfig(AppConfig):
    default_auto_field = "django.db.models.BigAutoField"
    name = "apps.ledger"
    verbose_name = "Accounts and ledger"

    def ready(self):
        from apps.core import audit

        from .models import Account, PeriodLock

        audit.register(Account, PeriodLock)
