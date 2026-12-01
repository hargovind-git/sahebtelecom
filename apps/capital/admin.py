from django.contrib import admin

from .models import PaymentMethod


@admin.register(PaymentMethod)
class PaymentMethodAdmin(admin.ModelAdmin):
    list_display = ("name", "account", "is_active", "sort_order")

    def has_delete_permission(self, request, obj=None):
        return False
