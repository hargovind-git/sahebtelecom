import base64
from io import BytesIO

import qrcode
import qrcode.image.svg
from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.shortcuts import redirect, render
from django.utils import timezone
from django.utils.http import url_has_allowed_host_and_scheme
from django.views.decorators.http import require_GET
from django_otp import login as otp_login
from django_otp import user_has_device
from django_otp.plugins.otp_totp.models import TOTPDevice

from apps.ledger import services as ledger

from . import audit
from .forms import TokenForm
from .models import BusinessSettings
from .permissions import owner_required


def _safe_next(request, default="core:dashboard"):
    nxt = request.GET.get("next") or request.POST.get("next")
    if nxt and url_has_allowed_host_and_scheme(nxt, allowed_hosts={request.get_host()}, require_https=request.is_secure()):
        return nxt
    return default


@require_GET
def home(request):
    from apps.catalogue.models import Service
    return render(request, "core/home.html", {
        "business": BusinessSettings.load(),
        "services": Service.objects.alive()[:8],
    })


@require_GET
def services_page(request):
    from apps.catalogue.models import Service
    return render(request, "core/services.html", {
        "business": BusinessSettings.load(),
        "services": Service.objects.alive(),
    })


@require_GET
def contact_page(request):
    return render(request, "core/contact.html", {"business": BusinessSettings.load()})


@login_required
def otp_setup(request):
    """First login: link an authenticator app (Google Authenticator, Authy, Microsoft Authenticator)."""
    if user_has_device(request.user, confirmed=True):
        return redirect("core:otp_verify")
    device = TOTPDevice.objects.filter(user=request.user, confirmed=False).first()
    if device is None:
        device = TOTPDevice.objects.create(user=request.user, name="Authenticator", confirmed=False)
    form = TokenForm(request.POST or None)
    if request.method == "POST" and form.is_valid():
        if device.verify_token(form.cleaned_data["token"]):
            device.confirmed = True
            device.save()
            otp_login(request, device)
            audit.record("otp_setup", instance=request.user, summary="Two-factor login enabled")
            messages.success(request, "Two-factor login is on.")
            return redirect("core:dashboard")
        form.add_error("token", "That code did not match. Check the phone's time and try again.")
    img = qrcode.make(device.config_url, image_factory=qrcode.image.svg.SvgPathImage, box_size=8)
    buf = BytesIO()
    img.save(buf)
    qr = "data:image/svg+xml;base64," + base64.b64encode(buf.getvalue()).decode()
    secret = base64.b32encode(device.bin_key).decode().rstrip("=")
    return render(request, "core/otp_setup.html", {"form": form, "qr": qr, "secret": secret})


@login_required
def otp_verify(request):
    if request.user.is_verified():
        return redirect(_safe_next(request))
    if not user_has_device(request.user, confirmed=True):
        return redirect("core:otp_setup")
    form = TokenForm(request.POST or None)
    if request.method == "POST" and form.is_valid():
        for device in TOTPDevice.objects.filter(user=request.user, confirmed=True):
            allowed, _ = device.verify_is_allowed()
            if allowed and device.verify_token(form.cleaned_data["token"]):
                otp_login(request, device)
                return redirect(_safe_next(request))
        form.add_error("token", "Wrong or expired code. Wait for a new code and try again.")
        audit.record("login_failed", instance=request.user, summary="Wrong 2FA code")
    return render(request, "core/otp_verify.html", {"form": form, "next": request.GET.get("next", "")})


@login_required
@owner_required
def reports(request):
    from datetime import date
    from decimal import Decimal

    from django.db.models import Sum

    from apps.catalogue.models import ProductVariant
    from apps.expenses.models import Expense
    from apps.repairs.models import RepairJob
    from apps.repairs.services import repairs_summary
    from apps.sales.models import SalesInvoice, SalesLine
    from apps.sales.services import sales_summary

    today = timezone.localdate()

    def _parse_date(key, default):
        try:
            return date.fromisoformat(request.GET.get(key, ""))
        except (ValueError, TypeError):
            return default

    start = _parse_date("start", today.replace(day=1))
    end = min(_parse_date("end", today), today)
    if start > end:
        start = end.replace(day=1)

    sales = sales_summary(start, end)
    repairs = repairs_summary(start, end)

    expense_qs = Expense.objects.filter(expense_date__gte=start, expense_date__lte=end)
    expense_total = expense_qs.aggregate(s=Sum("amount"))["s"] or Decimal("0")
    expense_by_cat = expense_qs.values("category").annotate(total=Sum("amount")).order_by("-total")
    cat_labels = dict(Expense.CATEGORIES)
    expense_breakdown = [
        {"label": cat_labels.get(r["category"], r["category"]), "total": r["total"]}
        for r in expense_by_cat
    ]

    net_profit = (sales["profit"] + repairs["profit"]) - expense_total

    active_repairs = RepairJob.objects.exclude(
        job_status__in=[RepairJob.JobStatus.DELIVERED, RepairJob.JobStatus.CANCELLED]
    ).count()

    top_items = (
        SalesLine.objects.filter(
            invoice__status=SalesInvoice.Status.POSTED,
            invoice__invoice_date__gte=start,
            invoice__invoice_date__lte=end,
            variant__isnull=False,
        )
        .values("description")
        .annotate(qty=Sum("qty"), revenue=Sum("line_total"))
        .order_by("-revenue")[:10]
    )

    low_stock = (
        ProductVariant.objects.filter(deleted_at__isnull=True)
        .select_related("product")
        .extra(where=["qty_on_hand <= reorder_level OR qty_on_hand < 3"])
        .order_by("qty_on_hand")[:20]
    )
    total_stock_value = ProductVariant.objects.aggregate(v=Sum("stock_value"))["v"] or Decimal("0")

    return render(request, "core/reports.html", {
        "start": start,
        "end": end,
        "today": today,
        "sales": sales,
        "repairs": repairs,
        "active_repairs": active_repairs,
        "expense_total": expense_total,
        "expense_breakdown": expense_breakdown,
        "net_profit": net_profit,
        "top_items": top_items,
        "low_stock": low_stock,
        "total_stock_value": total_stock_value,
    })


@login_required
def dashboard(request):
    from apps.repairs.services import repairs_summary
    from apps.sales.services import sales_summary

    today = timezone.localdate()
    month_start = today.replace(day=1)
    context = {
        "sales_today": sales_summary(today, today),
        "sales_month": sales_summary(month_start, today),
        "repairs_today": repairs_summary(today, today),
        "repairs_month": repairs_summary(month_start, today),
        "business": BusinessSettings.load(),
        "money": ledger.cash_and_bank(end=today),
        "pl": ledger.income_statement(start=month_start, end=today),
        "month_start": month_start,
        "today": today,
    }
    return render(request, "core/dashboard.html", context)
