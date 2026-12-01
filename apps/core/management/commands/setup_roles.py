"""Create the Owner and Staff roles. Safe to run on every deploy."""

from django.contrib.auth.models import Group, Permission
from django.core.management.base import BaseCommand

# Staff can view the chart of accounts but cannot touch capital, period locks,
# users, settings or the audit log. Module permissions are added as modules arrive.
STAFF_PERMISSIONS = [
    "ledger.view_account",
]


class Command(BaseCommand):
    help = "Create or update the Owner and Staff roles"

    def handle(self, *args, **opts):
        owner, _ = Group.objects.get_or_create(name="Owner")
        owner.permissions.set(Permission.objects.all())
        staff, _ = Group.objects.get_or_create(name="Staff")
        perms = []
        for code in STAFF_PERMISSIONS:
            app_label, codename = code.split(".")
            perms += list(Permission.objects.filter(content_type__app_label=app_label, codename=codename))
        staff.permissions.set(perms)
        self.stdout.write(self.style.SUCCESS(f"Owner: {owner.permissions.count()} permissions; Staff: {staff.permissions.count()}"))
