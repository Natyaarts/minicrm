from django.contrib import admin

from .models import DailyCallReportSend, DailyCallReportState


@admin.register(DailyCallReportSend)
class DailyCallReportSendAdmin(admin.ModelAdmin):
    """Read-only: the send log is written only by send_daily_call_report."""
    list_display = ('report_date', 'recipient', 'is_test', 'status', 'attempts', 'accepted_at', 'updated_at')
    list_filter = ('status', 'is_test')
    date_hierarchy = 'report_date'

    def get_readonly_fields(self, request, obj=None):
        return [f.name for f in self.model._meta.fields]

    def has_add_permission(self, request):
        return False

    def has_delete_permission(self, request, obj=None):
        return False


@admin.register(DailyCallReportState)
class DailyCallReportStateAdmin(DailyCallReportSendAdmin):
    """Read-only: written only by scheduled runs."""
    list_display = ('enabled_since', 'missed_checked_through', 'updated_at')
    list_filter = ()
    date_hierarchy = None
