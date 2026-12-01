"""Create the owner login: python manage.py create_owner aneesh"""

import getpass

from django.contrib.auth import get_user_model
from django.contrib.auth.models import Group
from django.contrib.auth.password_validation import validate_password
from django.core.management import call_command
from django.core.management.base import BaseCommand, CommandError


class Command(BaseCommand):
    help = "Create (or promote) a user with the Owner role"

    def add_arguments(self, parser):
        parser.add_argument("username")
        parser.add_argument("--staff", action="store_true", help="Give the Staff role instead of Owner")

    def handle(self, username, staff=False, **opts):
        call_command("setup_roles", verbosity=0)
        User = get_user_model()
        user, created = User.objects.get_or_create(username=username)
        if created:
            pw = getpass.getpass("Password (10+ characters): ")
            if pw != getpass.getpass("Again: "):
                raise CommandError("Passwords did not match.")
            validate_password(pw, user)
            user.set_password(pw)
        role = "Staff" if staff else "Owner"
        user.is_staff = not staff  # Owner can open the data admin screens
        user.is_superuser = not staff
        user.save()
        user.groups.set([Group.objects.get(name=role)])
        self.stdout.write(self.style.SUCCESS(f"{username} is {role}. Log in at /erp/ and scan the QR code to turn on 2FA."))
