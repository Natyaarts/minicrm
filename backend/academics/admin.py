from django.contrib import admin

from .models import AcademicTask, AcademicTaskComment, AcademicTaskHistory


@admin.register(AcademicTask)
class AcademicTaskAdmin(admin.ModelAdmin):
    list_display = ('id', 'title', 'assigned_to', 'assigned_by', 'status', 'priority', 'due_date', 'is_deleted')
    list_filter = ('status', 'priority', 'is_deleted')
    search_fields = ('title', 'assigned_to__username', 'assigned_by__username')
    raw_id_fields = ('assigned_to', 'assigned_by', 'completed_by')
    readonly_fields = ('group_id', 'reminder_sent_at', 'created_at', 'updated_at')


@admin.register(AcademicTaskComment)
class AcademicTaskCommentAdmin(admin.ModelAdmin):
    list_display = ('id', 'task', 'author', 'created_at')
    raw_id_fields = ('task', 'author')


@admin.register(AcademicTaskHistory)
class AcademicTaskHistoryAdmin(admin.ModelAdmin):
    list_display = ('id', 'task', 'action', 'actor', 'created_at')
    list_filter = ('action',)
    raw_id_fields = ('task', 'actor')
    readonly_fields = ('task', 'actor', 'action', 'old_values', 'new_values', 'created_at')

# Attachments are intentionally not registered: the admin would render a file link through MEDIA_URL,
# and these files must only be downloaded through the scoped API endpoint.
