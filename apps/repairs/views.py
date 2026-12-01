from datetime import timedelta

from django.contrib import messages
from django.db import transaction
from django.db.models import Q
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone
from django.utils.dateparse import parse_date
from django.views.decorators.http import require_POST

from apps.core.models import BusinessSettings
from apps.core.permissions import owner_required
from apps.ledger.services import LedgerError

from . import forms, services
from .models import RepairJob


def repair_list(request):
    today = timezone.localdate()
    start = parse_date(request.GET.get("from", "")) or today
    end = parse_date(request.GET.get("to", "")) or start
    q = request.GET.get("q", "").strip()
    status = request.GET.get("status", "")
    jobs = RepairJob.objects.select_related("customer", "assigned_to").filter(
        opened_on__gte=start, opened_on__lte=end
    )
    if q:
        jobs = jobs.filter(Q(customer__name__icontains=q) | Q(customer__phone__contains=q) |
                           Q(device__icontains=q) | Q(number__icontains=q))
    if status:
        jobs = jobs.filter(job_status=status)
    return render(request, "repairs/list.html", {
        "jobs": jobs, "start": start, "end": end, "q": q, "status": status,
        "statuses": RepairJob.JobStatus.choices,
        "yesterday": today - timedelta(days=1), "today": today, "month_start": today.replace(day=1),
        "summary": services.repairs_summary(start, end),
    })


def job_new(request):
    form = forms.JobForm(request.POST or None)
    lines = forms.JobLineFormSet(request.POST or None, prefix="l")
    if request.method == "POST" and form.is_valid() and lines.is_valid():
        d = form.cleaned_data
        try:
            with transaction.atomic():
                job = services.create_job(
                    opened_on=d["opened_on"], customer=form.customer(),
                    device=d["device"], reported_problem=d["reported_problem"],
                    estimate=d.get("estimate") or 0, deposit=d.get("deposit") or 0,
                    deposit_method=d.get("deposit_method"), promised_by=d.get("promised_by"),
                    imei=d.get("imei") or "", user=request.user,
                )
                for row in lines.cleaned_data:
                    if not row.get("service") and not row.get("variant"):
                        continue
                    services.add_line(job=job, service=row.get("service"), variant=row.get("variant"),
                                      qty=row.get("qty") or 1, unit_price=row.get("unit_price"), user=request.user)
        except LedgerError as exc:
            form.add_error(None, str(exc))
        else:
            messages.success(request, f"Job {job.number} opened.")
            return redirect("repairs:job", pk=job.pk)
    return render(request, "repairs/job_form.html", {"form": form, "lines": lines})


def job_detail(request, pk):
    job = get_object_or_404(RepairJob.objects.select_related("customer", "assigned_to"), pk=pk)
    line_form = None
    status_form = None
    deliver_form = None
    if not job.is_cancelled and job.job_status != RepairJob.JobStatus.DELIVERED:
        line_form = forms.JobLineForm(prefix="line")
        if job.job_status != RepairJob.JobStatus.WAITING or True:
            status_form = forms.StatusForm()
        deliver_form = forms.DeliverForm()
        if request.method == "POST":
            action = request.POST.get("action")
            if action == "add_line" and request.user.is_owner:
                line_form = forms.JobLineForm(request.POST, prefix="line")
                if line_form.is_valid():
                    d = line_form.cleaned_data
                    if d.get("service") or d.get("variant"):
                        try:
                            with transaction.atomic():
                                services.add_line(job=job, service=d.get("service"), variant=d.get("variant"),
                                                  qty=d.get("qty") or 1, unit_price=d.get("unit_price"), user=request.user)
                            messages.success(request, "Line added.")
                            return redirect("repairs:job", pk=pk)
                        except LedgerError as exc:
                            line_form.add_error(None, str(exc))
                    else:
                        messages.warning(request, "Choose a service or part.")
                        return redirect("repairs:job", pk=pk)
            elif action == "set_status":
                status_form = forms.StatusForm(request.POST)
                if status_form.is_valid():
                    try:
                        with transaction.atomic():
                            services.update_job_status(job, status_form.cleaned_data["job_status"], user=request.user)
                        messages.success(request, "Status updated.")
                        return redirect("repairs:job", pk=pk)
                    except LedgerError as exc:
                        messages.error(request, str(exc))
            elif action == "deliver" and request.user.is_owner:
                deliver_form = forms.DeliverForm(request.POST)
                if deliver_form.is_valid():
                    d = deliver_form.cleaned_data
                    try:
                        with transaction.atomic():
                            services.deliver_job(job, payment_method=d.get("payment_method"),
                                                 payment_reference=d.get("payment_reference", ""),
                                                 delivered_on=d.get("delivered_on"), user=request.user)
                        job.refresh_from_db()
                        messages.success(request, "Job delivered.")
                        return redirect("repairs:job", pk=pk)
                    except LedgerError as exc:
                        deliver_form.add_error(None, str(exc))
    return render(request, "repairs/job.html", {
        "job": job, "lines": job.lines.select_related("variant", "service"),
        "receipts": job.receipts.select_related("payment_method"),
        "balance_due": services.job_balance_due(job),
        "line_form": line_form, "status_form": status_form, "deliver_form": deliver_form,
        "can_edit": request.user.is_owner and not job.is_cancelled and job.job_status != RepairJob.JobStatus.DELIVERED,
    })


def job_print(request, pk):
    job = get_object_or_404(RepairJob.objects.select_related("customer"), pk=pk)
    return render(request, "repairs/print.html", {
        "job": job, "lines": job.lines.select_related("variant", "service"),
        "shop": BusinessSettings.load(), "balance_due": services.job_balance_due(job),
    })


@owner_required
@require_POST
def job_cancel(request, pk):
    job = get_object_or_404(RepairJob, pk=pk)
    form = forms.CancelForm(request.POST)
    try:
        if not form.is_valid():
            raise LedgerError("Give a reason for cancelling.")
        with transaction.atomic():
            services.cancel_job(job, reason=form.cleaned_data["reason"], user=request.user)
        messages.success(request, "Job cancelled. Parts put back in stock.")
    except LedgerError as exc:
        messages.error(request, str(exc))
    return redirect("repairs:job", pk=pk)


@owner_required
@require_POST
def remove_line(request, pk, line_pk):
    job = get_object_or_404(RepairJob, pk=pk)
    from .models import RepairLine
    line = get_object_or_404(RepairLine, pk=line_pk, job=job)
    try:
        with transaction.atomic():
            services.remove_line(line=line, user=request.user)
        messages.success(request, "Line removed.")
    except LedgerError as exc:
        messages.error(request, str(exc))
    return redirect("repairs:job", pk=pk)
