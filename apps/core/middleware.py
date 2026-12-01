"""Request-scoped helpers and access control for the ERP area."""

import threading

from django.conf import settings
from django.shortcuts import redirect
from django.urls import reverse

from .utils import client_ip

_local = threading.local()


def get_current_request():
    return getattr(_local, "request", None)


class CurrentRequestMiddleware:
    """Keeps the current request available to the audit log."""

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        _local.request = request
        request.client_ip = client_ip(request)
        try:
            return self.get_response(request)
        finally:
            _local.request = None


# Paths under /erp/ that do not need a verified second factor.
_OPEN_ERP_PATHS = ("/erp/login/", "/erp/logout/", "/erp/2fa/")


class ERPAccessMiddleware:
    """Everything under /erp/ needs a logged-in, active user who passed 2FA.

    A user with no authenticator yet is sent to set one up first.
    """

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        path = request.path
        if path.startswith("/erp/") and not path.startswith(_OPEN_ERP_PATHS):
            user = request.user
            if not user.is_authenticated:
                return redirect(f"{reverse(settings.LOGIN_URL)}?next={path}")
            if not user.is_verified():
                from django_otp import user_has_device

                if user_has_device(user, confirmed=True):
                    return redirect(f"{reverse('core:otp_verify')}?next={path}")
                return redirect("core:otp_setup")
        return self.get_response(request)


class SecurityHeadersMiddleware:
    """Content Security Policy and a few extra headers."""

    CSP = (
        "default-src 'self'; img-src 'self' data:; style-src 'self'; script-src 'self'; "
        "frame-ancestors 'none'; form-action 'self'; base-uri 'self'"
    )

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        response = self.get_response(request)
        response.setdefault("Content-Security-Policy", self.CSP)
        response.setdefault("Permissions-Policy", "camera=(), microphone=(), geolocation=()")
        return response
