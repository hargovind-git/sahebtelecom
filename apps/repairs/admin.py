from django.contrib import admin

from .models import RepairJob, RepairLine, RepairReceipt


class RepairLineInline(admin.TabularInline):
    model = RepairLine
    extra = 0
    readonly_fields = ["unit_cost", "cost_total"]


@admin.register(RepairJob)
class RepairJobAdmin(admin.ModelAdmin):
    list_display = ["number", "opened_on", "customer", "device", "job_status", "total"]
    list_filter = ["job_status", "opened_on"]
    search_fields = ["number", "customer__name", "device"]
    inlines = [RepairLineInline]
    readonly_fields = ["number", "total", "cost_total", "labour_total", "parts_total"]


@admin.register(RepairReceipt)
class RepairReceiptAdmin(admin.ModelAdmin):
    list_display = ["number", "job", "received_on", "amount", "payment_method"]
    readonly_fields = ["number"]
