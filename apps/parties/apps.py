from django.apps import AppConfig


class PartiesConfig(AppConfig):
    default_auto_field = "django.db.models.BigAutoField"
    name = "apps.parties"

    def ready(self):
        from apps.core import audit
        from django.apps import apps as registry

        audit.register(*registry.get_app_config("parties").get_models())
