from django.apps import AppConfig


class InventoryConfig(AppConfig):
    default_auto_field = "django.db.models.BigAutoField"
    name = "apps.inventory"

    def ready(self):
        from apps.core import audit
        from django.apps import apps as registry

        audit.register(*registry.get_app_config("inventory").get_models())
