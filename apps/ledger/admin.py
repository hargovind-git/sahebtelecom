from django.contrib import admin

from .models import Account, JournalEntry, JournalLine, PeriodLock


@admin.register(Account)
class AccountAdmin(admin.ModelAdmin):
    list_display = ("code", "name", "type", "subtype", "is_system", "is_active")
    list_filter = ("type", "is_active")
    search_fields = ("code", "name")

    def get_readonly_fields(self, request, obj=None):
        return ("code", "type", "subtype", "is_system") if obj and obj.is_system else ()

    def has_delete_permission(self, request, obj=None):
        return False


class LineInline(admin.TabularInline):
    model = JournalLine
    extra = 0
    can_delete = False
    readonly_fields = ("account", "debit", "credit", "party_type", "party_id", "memo")

    def has_add_permission(self, request, obj=None):
        return False


@admin.register(JournalEntry)
class JournalEntryAdmin(admin.ModelAdmin):
    """Read-only: entries are created by the modules and fixed only by reversal."""

    list_display = ("number", "entry_date", "narration", "source_type", "status")
    list_filter = ("status", "source_type")
    search_fields = ("number", "narration")
    date_hierarchy = "entry_date"
    inlines = [LineInline]

    def has_add_permission(self, request):
        return False

    def has_change_permission(self, request, obj=None):
        return False

    def has_delete_permission(self, request, obj=None):
        return False


@admin.register(PeriodLock)
class PeriodLockAdmin(admin.ModelAdmin):
    def has_add_permission(self, request):
        return not PeriodLock.objects.exists()

    def has_delete_permission(self, request, obj=None):
        return False
