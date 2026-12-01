import pytest
from django.urls import reverse
from django_otp.oath import totp
from django_otp.plugins.otp_totp.models import TOTPDevice

from apps.core.models import AuditLog

pytestmark = pytest.mark.django_db
PASSWORD = "a-long-Password-123"


def login(client, password=PASSWORD):
    return client.post(reverse("core:login"), {"username": "aneesh", "password": password}, REMOTE_ADDR="10.0.0.5")


def code(device):
    return f"{totp(device.bin_key, step=device.step, t0=device.t0, digits=device.digits):06d}"


def test_public_home_is_open(client):
    assert client.get("/").status_code == 200


def test_erp_requires_login(client):
    r = client.get(reverse("core:dashboard"))
    assert r.status_code == 302 and r.url.startswith(reverse("core:login"))
    r = client.get("/erp/admin/")
    assert r.status_code == 302 and r.url.startswith(reverse("core:login"))


def test_first_login_forces_authenticator_setup_then_dashboard(client, owner):
    assert login(client).status_code == 302
    r = client.get(reverse("core:dashboard"))
    assert r.url == reverse("core:otp_setup")
    page = client.get(reverse("core:otp_setup"))
    assert b"data:image/svg+xml" in page.content
    device = TOTPDevice.objects.get(user=owner)
    assert client.post(reverse("core:otp_setup"), {"token": "000000"}).status_code == 200
    device.refresh_from_db()
    device.throttle_reset()  # wrong codes slow down further attempts; skip the wait in the test
    r = client.post(reverse("core:otp_setup"), {"token": code(device)})
    assert r.url == reverse("core:dashboard")
    assert client.get(reverse("core:dashboard")).status_code == 200
    assert AuditLog.objects.filter(action="otp_setup", user=owner).exists()


def test_password_alone_is_not_enough_once_2fa_is_on(client, owner):
    device = TOTPDevice.objects.create(user=owner, name="phone", confirmed=True)
    login(client)
    r = client.get(reverse("core:dashboard"))
    assert r.url.startswith(reverse("core:otp_verify"))
    r = client.post(reverse("core:otp_verify"), {"token": "123456"})
    assert r.status_code == 200 and b"Wrong or expired" in r.content
    device.refresh_from_db()
    device.throttle_reset()
    r = client.post(reverse("core:otp_verify") + "?next=/erp/", {"token": code(device)})
    assert r.status_code == 302
    assert client.get(reverse("core:dashboard")).status_code == 200


def test_open_redirect_is_blocked(client, owner):
    device = TOTPDevice.objects.create(user=owner, name="phone", confirmed=True)
    login(client)
    r = client.post(reverse("core:otp_verify") + "?next=https://evil.example/", {"token": code(device)})
    assert r.url == reverse("core:dashboard")


def test_five_wrong_passwords_lock_the_account(client, owner):
    for _ in range(5):
        login(client, password="wrong-password")
    r = login(client)  # correct password, still locked
    assert r.status_code == 429
    assert AuditLog.objects.filter(action="login_failed").count() >= 5


def test_passwords_are_hashed_with_argon2(owner):
    assert owner.password.startswith("argon2")


def test_login_and_user_changes_are_audited(client, owner):
    login(client)
    assert AuditLog.objects.filter(action="login", user=owner).exists()
    owner.first_name = "Aneesh"
    owner.save()
    entry = AuditLog.objects.filter(action="update", table_name="core_user").latest("at")
    assert entry.after["first_name"] == "Aneesh"
    assert "password" not in entry.after


def test_security_headers(client):
    r = client.get("/")
    assert "frame-ancestors 'none'" in r["Content-Security-Policy"]
    assert r["X-Frame-Options"] == "DENY"
