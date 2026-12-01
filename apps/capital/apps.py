from django.apps import AppConfig


class CapitalConfig(AppConfig):
    default_auto_field = "django.db.models.BigAutoField"
    name = "apps.capital"
    verbose_name = "Owner money, loans and investments"

    def ready(self):
        from apps.core import audit

        from .models import CapitalTransaction, Investment, Loan, LoanTransaction, OpeningBalance, PaymentMethod

        audit.register(PaymentMethod, CapitalTransaction, Loan, LoanTransaction, Investment, OpeningBalance)
