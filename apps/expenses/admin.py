from django.contrib import admin

from .models import Expense


@admin.register(Expense)
class ExpenseAdmin(admin.ModelAdmin):
    list_display = ["number", "expense_date", "category", "amount", "payment_method", "status"]
    list_filter = ["category", "status", "payment_method"]
    search_fields = ["number", "note"]
    date_hierarchy = "expense_date"
    readonly_fields = ["number", "status", "journal_entry", "cancel_reason"]
