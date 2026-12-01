import pytest
from django.db import connection


@pytest.fixture
def flush_constraints():
    """Run the deferred (commit-time) ledger checks now, inside the test transaction."""

    def _flush():
        with connection.cursor() as cur:
            cur.execute("SET CONSTRAINTS ALL IMMEDIATE")
            cur.execute("SET CONSTRAINTS ALL DEFERRED")

    return _flush


@pytest.fixture
def owner(django_user_model):
    from django.core.management import call_command

    call_command("setup_roles", verbosity=0)
    user = django_user_model.objects.create_user("aneesh", password="a-long-Password-123")
    from django.contrib.auth.models import Group

    user.groups.add(Group.objects.get(name="Owner"))
    return user


@pytest.fixture(autouse=True)
def _plain_static_storage(settings):
    settings.STORAGES = {
        **settings.STORAGES,
        "staticfiles": {"BACKEND": "django.contrib.staticfiles.storage.StaticFilesStorage"},
    }
