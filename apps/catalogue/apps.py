from django.apps import AppConfig


class CatalogueConfig(AppConfig):
    default_auto_field = "django.db.models.BigAutoField"
    name = "apps.catalogue"

    def ready(self):
        from apps.core import audit
        from django.apps import apps as registry

        audit.register(*registry.get_app_config("catalogue").get_models())
