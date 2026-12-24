from django.contrib import admin

from .models import EnrollmentSettings, EnrollmentWorkflow, EnrollmentWorkflowHistory


@admin.register(EnrollmentSettings)
class EnrollmentSettingsAdmin(admin.ModelAdmin):
    list_display = ('__str__', 'go_live_at', 'updated_at')
    filter_horizontal = ('academic_admin_leads',)
    readonly_fields = ('updated_at', 'updated_by')

    def has_add_permission(self, request):
        return not EnrollmentSettings.objects.exists() and super().has_add_permission(request)


class HistoryInline(admin.TabularInline):
    model = EnrollmentWorkflowHistory
    extra = 0
    can_delete = False
    readonly_fields = ('created_at', 'actor', 'action', 'from_stage', 'to_stage', 'note', 'details')

    def has_add_permission(self, request, obj=None):
        return False


@admin.register(EnrollmentWorkflow)
class EnrollmentWorkflowAdmin(admin.ModelAdmin):
    """Read-only: stage changes go through the API so rules, history and notifications apply."""
    list_display = ('student', 'stage', 'mentor', 'source', 'enrolled_at', 'updated_at')
    list_filter = ('stage', 'source')
    search_fields = ('student__first_name', 'student__last_name', 'student__crm_student_id', 'student__mobile')
    raw_id_fields = ('student',)
    inlines = [HistoryInline]

    def has_add_permission(self, request):
        return False

    def has_change_permission(self, request, obj=None):
        return False
