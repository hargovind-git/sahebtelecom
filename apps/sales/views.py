from datetime import timedelta

from django.contrib import messages
from django.db import transaction
from django.db.models import Q
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone
from django.utils.dateparse import parse_date
from django.views.decorators.http import require_POST

from apps.capital.forms import CancelForm
from apps.core.models import BusinessSettings
from apps.core.permissions import owner_required
from apps.ledger.services import LedgerError
from apps.parties.models import Customer

from . import forms, services
from .models import SalesInvoice


def sales_list(request):
    today = timezone.localdate()
    start = parse_date(request.GET.get("from", "")) or today
    end = parse_date(request.GET.get("to", "")) or start
    invoices = SalesInvoice.objects.filter(invoice_date__gte=start, invoice_date__lte=end).select_related("customer")
    return render(request, "sales/list.html", {
        "invoices": invoices, "start": start, "end": end, "summary": services.sales_summary(start, end),
        "yesterday": today - timedelta(days=1), "today": today, "month_start": today.replace(day=1),
    })


def bill_new(request):
    form = forms.BillForm(request.POST or None)
    rows = forms.BillRowFormSet(request.POST or None, prefix="r")
    if request.method == "POST" and form.is_valid() and rows.is_valid():
        items = [
            services.SaleItem(variant=r.get("variant"), service=r.get("service"), qty=r.get("qty") or 1, unit_price=r.get("unit_price"),
                              discount=r.get("discount") or 0, imei=r.get("imei") or "")
            for r in rows.cleaned_data if r.get("variant") or r.get("service")
        ]
        try:
            with transaction.atomic():
                inv = services.create_invoice(invoice_date=form.cleaned_data["invoice_date"], items=items, payments=form.payments(),
                                              customer=form.customer(), bill_discount=form.cleaned_data["bill_discount"] or 0,
                                              note=form.cleaned_data["note"], user=request.user)
        except LedgerError as exc:
            form.add_error(None, str(exc))
        else:
            messages.success(request, f"Bill {inv.number} saved.")
            return redirect("sales:invoice", pk=inv.pk)
    return render(request, "sales/bill_form.html", {"form": form, "rows": rows})


def invoice_detail(request, pk):
    inv = get_object_or_404(SalesInvoice.objects.select_related("customer"), pk=pk)
    return_form = None
    if request.user.is_owner and not inv.is_cancelled:
        return_form = forms.ReturnForm(request.POST or None, invoice=inv)
        if request.method == "POST" and return_form.is_valid():
            d = return_form.cleaned_data
            try:
                with transaction.atomic():
                    services.return_items(line=inv.lines.get(pk=d["line"]), qty=d["qty"], returned_on=d["returned_on"],
                                          refund_amount=d["refund_amount"], refund_method=d["refund_method"], restock=d["restock"],
                                          reason=d["reason"], user=request.user)
            except LedgerError as exc:
                return_form.add_error(None, str(exc))
            else:
                messages.success(request, "Return saved.")
                return redirect("sales:invoice", pk=pk)
    return render(request, "sales/invoice.html", {
        "inv": inv, "lines": inv.lines.select_related("serial"), "receipts": inv.receipts.select_related("payment_method"),
        "due": services.invoice_due(inv), "return_form": return_form if return_form and return_form.fields["line"].choices else None,
        "returns": [r for l in inv.lines.all() for r in l.returns.all()],
    })


def invoice_print(request, pk):
    inv = get_object_or_404(SalesInvoice.objects.select_related("customer"), pk=pk)
    return render(request, "sales/print.html", {
        "inv": inv, "lines": inv.lines.select_related("serial"), "shop": BusinessSettings.load(),
        "receipts": inv.receipts.filter(status="posted").select_related("payment_method"), "due": services.invoice_due(inv),
    })


@owner_required
@require_POST
def invoice_cancel(request, pk):
    inv = get_object_or_404(SalesInvoice, pk=pk)
    form = CancelForm(request.POST)
    try:
        if not form.is_valid():
            raise LedgerError("Give a reason for cancelling.")
        with transaction.atomic():
            services.cancel_invoice(inv, reason=form.cleaned_data["reason"], user=request.user)
        messages.success(request, "Bill cancelled. Stock and money are back as before.")
    except LedgerError as exc:
        messages.error(request, str(exc))
    return redirect("sales:invoice", pk=pk)


def customers(request):
    q = request.GET.get("q", "").strip()
    qs = Customer.objects.alive()
    if q:
        qs = qs.filter(Q(name__icontains=q) | Q(phone__contains=q))
    rows = [(c, services.customer_due(c)) for c in qs[:300]]
    if request.GET.get("udhaar"):
        rows = [r for r in rows if r[1] > 0]
    rows.sort(key=lambda r: -r[1])
    return render(request, "sales/customers.html", {"rows": rows, "q": q, "total_due": sum((d for _, d in rows if d > 0), 0)})


def customer_new(request):
    form = forms.CustomerForm(request.POST or None)
    if request.method == "POST" and form.is_valid():
        c = form.save(commit=False)
        c.created_by = c.updated_by = request.user
        c.save()
        return redirect("sales:customer", pk=c.pk)
    return render(request, "capital/form.html", {"form": form, "title": "Add a customer", "back": "sales:customers", "intro": ""})


def customer_detail(request, pk):
    c = get_object_or_404(Customer, pk=pk)
    form = forms.ReceiveForm(request.POST or None)
    if request.method == "POST" and form.is_valid():
        try:
            with transaction.atomic():
                services.receive_payment(customer=c, user=request.user, **form.cleaned_data)
        except LedgerError as exc:
            form.add_error(None, str(exc))
        else:
            messages.success(request, "Payment received.")
            return redirect(request.path)
    return render(request, "sales/customer.html", {
        "c": c, "due": services.customer_due(c), "form": form,
        "invoices": c.invoices.all()[:50], "receipts": c.receipts.select_related("payment_method")[:50],
    })
