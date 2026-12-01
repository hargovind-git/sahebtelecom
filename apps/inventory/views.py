from datetime import timedelta

from django.contrib import messages
from django.db import transaction
from django.db.models import F, Q
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone
from django.views.decorators.http import require_POST

from apps.catalogue.models import ProductVariant
from apps.core.models import BusinessSettings
from apps.core.permissions import owner_required
from apps.ledger.services import LedgerError

from . import forms, services
from .models import SerialItem, StockAdjustment


def parse_imeis(text: str) -> list[services.SerialIn]:
    return [services.SerialIn(imei1=line.strip()) for line in (text or "").splitlines() if line.strip()]


def stock_list(request):
    q = request.GET.get("q", "").strip()
    items = ProductVariant.objects.alive().select_related("product__category", "product__brand")
    if q:
        items = items.filter(Q(product__name__icontains=q) | Q(name__icontains=q) | Q(sku__iexact=q) | Q(serials__imei1=q, serials__status="in_stock")).distinct()
    if request.GET.get("low"):
        items = items.filter(qty_on_hand__lte=F("reorder_level"))
    low_count = ProductVariant.objects.alive().filter(qty_on_hand__lte=F("reorder_level")).count()
    return render(request, "inventory/list.html", {
        "items": items.order_by("product__name", "name")[:300], "q": q, "low_count": low_count,
        "check": services.stock_check() if request.user.is_owner else None,
    })


def item_detail(request, pk):
    v = get_object_or_404(ProductVariant.objects.select_related("product"), pk=pk)
    form = forms.VariantForm(request.POST or None, instance=v) if request.user.is_owner else None
    if form and request.method == "POST" and form.is_valid():
        form.instance.updated_by = request.user
        form.save()
        messages.success(request, "Saved.")
        return redirect("inventory:item", pk=v.pk)
    return render(request, "inventory/item.html", {
        "v": v, "form": form,
        "serials": v.serials.filter(status=SerialItem.Status.IN_STOCK),
        "movements": v.movements.all()[:50],
    })


def product_new(request):
    form = forms.ProductForm(request.POST or None)
    if request.method == "POST" and form.is_valid():
        v = form.save(user=request.user)
        messages.success(request, f"{v.label} added. Its stock is 0 until you enter a purchase or starting stock.")
        return redirect("inventory:item", pk=v.pk)
    return render(request, "capital/form.html", {"form": form, "title": "Add an item", "back": "inventory:list",
                                                 "intro": "Anything you sell: accessories, phones, spare parts."})


@owner_required
def adjust(request):
    form = forms.AdjustForm(request.POST or None)
    if request.method == "POST" and form.is_valid():
        try:
            with transaction.atomic():
                services.adjust(form.save(commit=False), user=request.user)
        except LedgerError as exc:
            form.add_error(None, str(exc))
        else:
            messages.success(request, "Stock corrected.")
            return redirect("inventory:list")
    return render(request, "capital/form.html", {"form": form, "title": "Correct stock", "back": "inventory:list",
                                                 "intro": "Broken, lost or extra pieces found when counting. Lost or broken pieces count as a loss."})


@owner_required
def starting_stock(request):
    form = forms.StartingStockForm(request.POST or None)
    go_live = BusinessSettings.load().go_live_date
    on = (go_live - timedelta(days=1)) if go_live else timezone.localdate()
    if request.method == "POST" and form.is_valid():
        d = form.cleaned_data
        try:
            with transaction.atomic():
                services.add_starting_stock(d["variant"], qty=d["qty"], unit_cost=d["unit_cost"], on=on, serials=parse_imeis(d["imeis"]))
        except LedgerError as exc:
            form.add_error(None, str(exc))
        else:
            messages.success(request, f"Added {d['qty']} × {d['variant'].label}.")
            return redirect("inventory:starting")
    return render(request, "inventory/starting.html", {"form": form, "check": services.stock_check(), "on": on})


@owner_required
@require_POST
def match_books(request):
    go_live = BusinessSettings.load().go_live_date
    on = (go_live - timedelta(days=1)) if go_live else timezone.localdate()
    try:
        with transaction.atomic():
            services.match_books_to_items(on=on, user=request.user)
        messages.success(request, "Stock value now matches your item list.")
    except LedgerError as exc:
        messages.error(request, str(exc))
    return redirect("inventory:starting")

