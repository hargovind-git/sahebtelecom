from django.apps import AppConfig


class SalesConfig(AppConfig):
    default_auto_field = "django.db.models.BigAutoField"
    name = "apps.sales"

    def ready(self):
        from apps.core import audit
        from django.apps import apps as registry

        audit.register(*registry.get_app_config("sales").get_models())
