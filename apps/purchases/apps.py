from django.apps import AppConfig


class PurchasesConfig(AppConfig):
    default_auto_field = "django.db.models.BigAutoField"
    name = "apps.purchases"

    def ready(self):
        from apps.core import audit
        from django.apps import apps as registry

        audit.register(*registry.get_app_config("purchases").get_models())
