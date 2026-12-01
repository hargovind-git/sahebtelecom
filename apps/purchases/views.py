from django.contrib import messages
from django.http import FileResponse, Http404
from django.db import transaction
from django.shortcuts import get_object_or_404, redirect, render
from django.views.decorators.http import require_POST

from apps.capital.forms import CancelForm
from apps.core.permissions import owner_required
from apps.inventory.views import parse_imeis
from apps.ledger.services import LedgerError
from apps.parties.models import Supplier

from . import forms, services
from .models import Buyback, PurchaseBill


@owner_required
def overview(request):
    dues = services.suppliers_with_dues()
    return render(request, "purchases/overview.html", {
        "dues": dues, "total_due": sum((d for _, d in dues), 0),
        "bills": PurchaseBill.objects.select_related("supplier")[:20],
    })


@owner_required
def supplier_new(request):
    form = forms.SupplierForm(request.POST or None)
    if request.method == "POST" and form.is_valid():
        s = form.save(commit=False)
        s.created_by = s.updated_by = request.user
        s.save()
        messages.success(request, "Supplier added.")
        return redirect("purchases:supplier", pk=s.pk)
    return render(request, "capital/form.html", {"form": form, "title": "Add a supplier", "back": "purchases:overview", "intro": ""})


@owner_required
def supplier_detail(request, pk):
    s = get_object_or_404(Supplier, pk=pk)
    kind = request.POST.get("kind") if request.method == "POST" else None
    pay_form = forms.PayForm(request.POST if kind == "pay" else None, prefix="pay")
    return_form = forms.ReturnForm(request.POST if kind == "return" else None, prefix="ret")
    if kind == "pay" and pay_form.is_valid():
        try:
            with transaction.atomic():
                services.pay_supplier(supplier=s, user=request.user, **pay_form.cleaned_data)
        except LedgerError as exc:
            pay_form.add_error(None, str(exc))
        else:
            messages.success(request, "Payment saved.")
            return redirect(request.path)
    if kind == "return" and return_form.is_valid():
        try:
            with transaction.atomic():
                services.return_to_supplier(supplier=s, user=request.user, **return_form.cleaned_data)
        except LedgerError as exc:
            return_form.add_error(None, str(exc))
        else:
            messages.success(request, "Return saved.")
            return redirect(request.path)
    return render(request, "purchases/supplier.html", {
        "s": s, "due": services.supplier_due(s), "bills": s.bills.all()[:30], "payments": s.payments.select_related("payment_method")[:30],
        "returns": s.returns.select_related("variant__product")[:30], "pay_form": pay_form, "return_form": return_form,
    })


@owner_required
def bill_new(request):
    header = forms.BillHeaderForm(request.POST or None, initial={"supplier": request.GET.get("supplier")})
    lines = forms.BillLineFormSet(request.POST or None, prefix="l")
    if request.method == "POST" and header.is_valid() and lines.is_valid():
        h = header.cleaned_data
        bill_lines = [
            services.BillLine(variant=f["variant"], qty=f["qty"], unit_price=f["unit_price"], serials=parse_imeis(f.get("imeis")))
            for f in lines.cleaned_data if f.get("variant")
        ]
        try:
            with transaction.atomic():
                bill = services.record_bill(
                    supplier=h["supplier"], bill_date=h["bill_date"], lines=bill_lines, freight=h["freight"] or 0,
                    supplier_bill_no=h["supplier_bill_no"], note=h["note"], paid_now=h["paid_now"] or 0,
                    payment_method=h["payment_method"], user=request.user,
                )
        except LedgerError as exc:
            header.add_error(None, str(exc))
        else:
            messages.success(request, f"Bill {bill.number} saved. Stock updated.")
            return redirect("purchases:bill", pk=bill.pk)
    return render(request, "purchases/bill_form.html", {"header": header, "lines": lines})


@owner_required
def bill_detail(request, pk):
    bill = get_object_or_404(PurchaseBill.objects.select_related("supplier"), pk=pk)
    return render(request, "purchases/bill.html", {"bill": bill, "lines": bill.lines.select_related("variant__product").prefetch_related("serials")})


@owner_required
@require_POST
def bill_cancel(request, pk):
    bill = get_object_or_404(PurchaseBill, pk=pk)
    form = CancelForm(request.POST)
    try:
        if not form.is_valid():
            raise LedgerError("Give a reason for cancelling.")
        with transaction.atomic():
            services.cancel_bill(bill, reason=form.cleaned_data["reason"], user=request.user)
        messages.success(request, "Bill cancelled. Stock and dues are back to what they were.")
    except LedgerError as exc:
        messages.error(request, str(exc))
    return redirect("purchases:bill", pk=pk)


def buyback_list(request):
    form = forms.BuybackForm(request.POST or None, request.FILES or None)
    if request.method == "POST" and form.is_valid():
        d = form.cleaned_data
        try:
            with transaction.atomic():
                services.record_buyback(
                    seller=form.seller(), bought_on=d["bought_on"], variant=d["variant"], imei1=d["imei1"], imei2=d["imei2"],
                    id_type=d["id_type"], id_number_last4=d["id_number_last4"], amount=d["amount"], payment_method=d["payment_method"],
                    condition_notes=d["condition_notes"], id_proof=d["id_proof"], user=request.user,
                )
        except LedgerError as exc:
            form.add_error(None, str(exc))
        else:
            messages.success(request, "Saved. The phone is now in stock as a used item.")
            return redirect("purchases:buyback")
    rows = Buyback.objects.select_related("seller", "variant__product", "serial")[:50]
    return render(request, "purchases/buyback.html", {"form": form, "rows": rows})


@owner_required
@require_POST
def buyback_cancel(request, pk):
    bb = get_object_or_404(Buyback, pk=pk)
    form = CancelForm(request.POST)
    try:
        if not form.is_valid():
            raise LedgerError("Give a reason for cancelling.")
        with transaction.atomic():
            services.cancel_buyback(bb, reason=form.cleaned_data["reason"], user=request.user)
        messages.success(request, "Cancelled.")
    except LedgerError as exc:
        messages.error(request, str(exc))
    return redirect("purchases:buyback")


@owner_required
def buyback_id_proof(request, pk):
    """ID photos are private: served only to the owner, never as public files."""
    bb = get_object_or_404(Buyback, pk=pk)
    if not bb.id_proof:
        raise Http404
    return FileResponse(bb.id_proof.open("rb"), as_attachment=False, filename=bb.id_proof.name.rsplit("/", 1)[-1])
