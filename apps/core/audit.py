"""Audit trail: who changed what, when, from where."""

import json

from django.core.serializers.json import DjangoJSONEncoder
from django.db.models.fields.files import FieldFile
from django.db.models.signals import post_delete, post_save, pre_save
from django.forms.models import model_to_dict

from .middleware import get_current_request

# Never copied into the audit log.
_SECRET_FIELDS = {"password", "key", "secret", "totp_secret", "last_login"}


def snapshot(instance) -> dict:
    data = model_to_dict(instance)
    data = {k: v for k, v in data.items() if k not in _SECRET_FIELDS}
    for k, v in list(data.items()):
        if isinstance(v, FieldFile):
            data[k] = v.name or ""
        elif isinstance(v, list):
            data[k] = [getattr(x, "pk", x) for x in v]
    return json.loads(json.dumps(data, cls=DjangoJSONEncoder, default=str))


def record(action, *, instance=None, table_name="", record_id="", summary="", before=None, after=None, user=None, request=None):
    from .models import AuditLog

    request = request or get_current_request()
    if user is None and request is not None and getattr(request, "user", None) and request.user.is_authenticated:
        user = request.user
    if instance is not None:
        table_name = table_name or instance._meta.db_table
        record_id = record_id or str(instance.pk)
    return AuditLog.objects.create(
        user=user if (user and user.pk) else None,
        username=getattr(user, "username", "") or "",
        action=action,
        table_name=table_name,
        record_id=record_id,
        summary=summary[:255],
        before=before,
        after=after,
        ip=getattr(request, "client_ip", "") if request else "",
    )


def _pre_save(sender, instance, **kwargs):
    instance._audit_before = None
    if instance.pk:
        old = sender.objects.filter(pk=instance.pk).first()
        if old is not None:
            instance._audit_before = snapshot(old)


def _post_save(sender, instance, created, raw=False, **kwargs):
    if raw:
        return
    after = snapshot(instance)
    before = getattr(instance, "_audit_before", None)
    if not created and before == after:
        return
    record("create" if created else "update", instance=instance, before=before, after=after, summary=str(instance))


def _post_delete(sender, instance, **kwargs):
    record("delete", instance=instance, before=snapshot(instance), summary=str(instance))


def register(*models):
    for model in models:
        uid = f"audit-{model._meta.label}"
        pre_save.connect(_pre_save, sender=model, dispatch_uid=uid + "-pre")
        post_save.connect(_post_save, sender=model, dispatch_uid=uid + "-post")
        post_delete.connect(_post_delete, sender=model, dispatch_uid=uid + "-del")
