from django.contrib import admin

from .models import SmartfloCall, SmartfloEvent, TelephonyAgent, TelephonyAgentChange
from .services.agents import EDITABLE_FIELDS, log_change


@admin.register(TelephonyAgent)
class TelephonyAgentAdmin(admin.ModelAdmin):
    list_display = ('user', 'did_number', 'smartflo_agent_id', 'agent_number', 'is_enabled', 'updated_at',
                    'updated_by')
    list_filter = ('is_enabled',)
    search_fields = ('user__username', 'user__first_name', 'user__last_name', 'did_number', 'agent_number',
                     'smartflo_agent_id')
    raw_id_fields = ('user',)
    readonly_fields = ('created_at', 'updated_at', 'created_by', 'updated_by')

    def save_model(self, request, obj, form, change):
        # Same change log as the SUPER_ADMIN page (/api/telephony/agents/)
        before = {}
        if change:
            old = TelephonyAgent.objects.filter(pk=obj.pk).first()
            before = {f: getattr(old, f) for f in EDITABLE_FIELDS} if old else {}
        else:
            obj.created_by = request.user
        obj.updated_by = request.user
        super().save_model(request, obj, form, change)
        after = {f: getattr(obj, f) for f in EDITABLE_FIELDS}
        if not change:
            log_change(obj, TelephonyAgentChange.CREATED, request.user,
                       {f: [None, v] for f, v in after.items() if v not in (None, '')})
            return
        diff = {f: [before.get(f), after[f]] for f in EDITABLE_FIELDS if before.get(f) != after[f]}
        enabled = diff.pop('is_enabled', None)
        if diff:
            log_change(obj, TelephonyAgentChange.UPDATED, request.user, diff)
        if enabled:
            log_change(obj, TelephonyAgentChange.ENABLED if obj.is_enabled else TelephonyAgentChange.DISABLED,
                       request.user, {'is_enabled': enabled})

    def delete_model(self, request, obj):
        log_change(obj, TelephonyAgentChange.DELETED, request.user,
                   {f: [getattr(obj, f), None] for f in EDITABLE_FIELDS if getattr(obj, f) not in (None, '')})
        super().delete_model(request, obj)

    def delete_queryset(self, request, queryset):
        for obj in queryset:
            self.delete_model(request, obj)


@admin.register(TelephonyAgentChange)
class TelephonyAgentChangeAdmin(admin.ModelAdmin):
    list_display = ('created_at', 'action', 'salesperson_name', 'did_number', 'changed_by_name')
    list_filter = ('action',)
    search_fields = ('salesperson_name', 'did_number', 'changed_by_name')

    def has_add_permission(self, request):
        return False

    def has_change_permission(self, request, obj=None):
        return False


@admin.register(SmartfloCall)
class SmartfloCallAdmin(admin.ModelAdmin):
    list_display = ('id', 'created_at', 'direction', 'status', 'agent', 'lead', 'customer_number_e164',
                    'did_number', 'billsec', 'ref_id', 'call_id')
    list_filter = ('direction', 'status')
    search_fields = ('ref_id', 'call_id', 'customer_number_e164', 'did_number', 'agent__username')
    raw_id_fields = ('agent', 'lead', 'interaction')
    readonly_fields = ('created_at', 'updated_at', 'last_payload')


@admin.register(SmartfloEvent)
class SmartfloEventAdmin(admin.ModelAdmin):
    list_display = ('id', 'received_at', 'processed', 'remote_ip', 'call', 'error')
    list_filter = ('processed',)
    readonly_fields = ('payload', 'headers', 'remote_ip', 'received_at', 'processed', 'error', 'call')
