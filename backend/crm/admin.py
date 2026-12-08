from django.contrib import admin
from .models import PipelineStage, LeadInteraction, Campaign, WebhookEndpoint, WebhookLog

@admin.register(PipelineStage)
class PipelineStageAdmin(admin.ModelAdmin):
    list_display = ('name', 'order', 'is_default')
    list_editable = ('order', 'is_default')

from django.utils.safestring import mark_safe

@admin.register(LeadInteraction)
class LeadInteractionAdmin(admin.ModelAdmin):
    list_display = ('student', 'author', 'interaction_type', 'date', 'audio_recording_display')
    list_filter = ('interaction_type', 'date')
    readonly_fields = ('audio_recording_display',)

    def audio_recording_display(self, obj):
        if obj.audio_recording:
            return mark_safe(f'<audio src="{obj.audio_recording.url}" controls>Your browser does not support the audio element.</audio>')
        return "No Recording"
    audio_recording_display.short_description = "Call Recording"

@admin.register(Campaign)
class CampaignAdmin(admin.ModelAdmin):
    list_display = ('name', 'platform', 'status', 'section', 'budget', 'start_date', 'get_leads_count')
    list_filter = ('platform', 'status', 'section')
    search_fields = ('name', 'description')

    def get_leads_count(self, obj):
        return obj.leads.count()
    get_leads_count.short_description = "Total Leads"

@admin.register(WebhookEndpoint)
class WebhookEndpointAdmin(admin.ModelAdmin):
    list_display = ('name', 'secret_token', 'is_active', 'created_at')
    readonly_fields = ('secret_token', 'created_at')

@admin.register(WebhookLog)
class WebhookLogAdmin(admin.ModelAdmin):
    list_display = ('endpoint', 'status', 'timestamp')
    list_filter = ('status', 'endpoint')
    readonly_fields = ('timestamp',)


from .models import LeadOwnershipLog


@admin.register(LeadOwnershipLog)
class LeadOwnershipLogAdmin(admin.ModelAdmin):
    """Read-only history of lead owner changes."""
    list_display = ('lead', 'old_owner', 'new_owner', 'changed_by', 'source', 'task', 'crm_task', 'timestamp')
    list_filter = ('source', 'timestamp')
    search_fields = ('lead__first_name', 'lead__last_name', 'lead__crm_student_id')
    raw_id_fields = ('lead', 'old_owner', 'new_owner', 'changed_by', 'task', 'crm_task')

    def has_add_permission(self, request):
        return False

    def has_change_permission(self, request, obj=None):
        return False
