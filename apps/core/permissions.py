from functools import wraps

from django.core.exceptions import PermissionDenied


def owner_required(view):
    """Only the Owner role (or a superuser) may open this page."""

    @wraps(view)
    def wrapped(request, *args, **kwargs):
        if not request.user.is_owner:
            raise PermissionDenied("Only the owner can see this page.")
        return view(request, *args, **kwargs)

    return wrapped
