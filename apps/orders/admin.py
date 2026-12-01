from django.contrib import admin

from .models import OnlineOrder, OnlineOrderLine


class LineInline(admin.TabularInline):
    model = OnlineOrderLine
    extra = 0
    readonly_fields = ["variant", "qty", "unit_price", "line_total"]
    can_delete = False


@admin.register(OnlineOrder)
class OnlineOrderAdmin(admin.ModelAdmin):
    list_display = ["number", "customer_name", "customer_phone", "total", "status", "payment_type", "placed_at"]
    list_filter = ["status", "payment_type", "placed_at"]
    search_fields = ["number", "customer_name", "customer_phone"]
    readonly_fields = ["number", "placed_at", "total"]
    inlines = [LineInline]
