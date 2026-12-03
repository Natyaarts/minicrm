from .models import SmartfloCall

FINAL_STATUSES = {SmartfloCall.COMPLETED, SmartfloCall.MISSED, SmartfloCall.CUSTOMER_MISSED,
                  SmartfloCall.AGENT_MISSED, SmartfloCall.FAILED}


def _stage_name(value):
    from crm.models import PipelineStage
    if value in (None, ''):
        return 'New Lead'
    s = str(value).strip()
    if s.isdigit():
        stage = PipelineStage.objects.filter(pk=int(s)).first()
        if stage:
            return stage.name
    return s


def lead_summary(lead):
    if lead is None:
        return None
    from crm.models import LeadInteraction
    last = (LeadInteraction.objects.filter(student=lead).exclude(notes='')
            .exclude(telephony_provider='MOBILE_DUPLICATE').order_by('-date').values('notes', 'date').first())
    owner = lead.assigned_to
    return {
        'id': lead.pk,
        'name': f"{lead.first_name or ''} {lead.last_name or ''}".strip() or lead.crm_student_id,
        'crm_id': lead.crm_student_id,
        'mobile': lead.mobile,
        'lead_status': lead.lead_status,
        'stage_name': _stage_name(lead.lead_status),
        'assigned_to_name': (owner.get_full_name() or owner.username) if owner else None,
        'last_note': last['notes'] if last else '',
        'last_note_at': last['date'] if last else None,
    }


def call_summary(call, in_progress):
    return {
        'id': call.pk,
        'direction': call.direction,
        'status': call.status,
        'in_progress': in_progress,
        'is_final': call.status in FINAL_STATUSES,
        'customer_number': call.customer_number_e164,
        'did_number': call.did_number,
        'started_at': call.start_at or call.created_at,
        'billsec': call.billsec,
        'interaction_id': call.interaction_id,
        'notes': call.agent_notes,
        'lead': lead_summary(call.lead),
    }


def unmatched_call_row(call):
    return {
        'id': call.pk,
        'interaction_id': call.interaction_id,
        'direction': call.direction,
        'status': call.status,
        'customer_number': call.customer_number_e164,
        'date': call.start_at or call.created_at,
    }
