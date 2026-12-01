from django.apps import AppConfig


class CoreConfig(AppConfig):
    default_auto_field = "django.db.models.BigAutoField"
    name = "apps.core"
    verbose_name = "Core"

    def ready(self):
        from django.contrib.auth.models import Group
        from django.contrib.auth.signals import user_logged_in, user_logged_out, user_login_failed

        from . import audit
        from .models import BusinessSettings, User

        audit.register(User, Group, BusinessSettings)

        def on_login(sender, request, user, **kw):
            audit.record("login", instance=user, user=user, request=request, summary="Logged in")

        def on_logout(sender, request, user, **kw):
            if user:
                audit.record("logout", instance=user, user=user, request=request, summary="Logged out")

        def on_failed(sender, credentials, request=None, **kw):
            audit.record(
                "login_failed",
                table_name="core_user",
                summary=f"Failed login for {credentials.get('username', '')}"[:255],
                request=request,
            )

        user_logged_in.connect(on_login, dispatch_uid="audit-login", weak=False)
        user_logged_out.connect(on_logout, dispatch_uid="audit-logout", weak=False)
        user_login_failed.connect(on_failed, dispatch_uid="audit-login-failed", weak=False)
