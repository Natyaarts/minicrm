"""
Lead actions from a Smartflo call screen: "Create lead from this call" and post-call notes / follow-up.

Lead creation follows the same steps as the existing creation paths in crm/views.py (WebhookReceiveView):
lead-creation lock -> shared duplicate lookup -> STUDENT user -> next CRM ID -> canonical "new lead" stage.
If the number already belongs to a lead, the call is linked to that lead instead of creating a duplicate.
"""
import uuid

from django.contrib.auth import get_user_model
from django.db import transaction

from ..models import SmartfloCall
from . import ledger


class LeadActionError(Exception):
    def __init__(self, message, http_status=400):
        super().__init__(message)
        self.message = message
        self.http_status = http_status


def create_lead_from_call(call_id, user, first_name='', last_name=''):
    """Returns (lead, created). The new lead is assigned to the salesperson who owns the call."""
    from core.models import Program, Student
    from crm.services.deduplication import acquire_lead_creation_lock, lookup_existing_student, normalize_lead_phone
    from crm.utils import get_canonical_new_lead_stage_id

    User = get_user_model()
    with transaction.atomic():
        call = SmartfloCall.objects.select_for_update(of=('self',)).select_related('agent').filter(pk=call_id).first()
        if call is None:
            raise LeadActionError('Call not found.', 404)
        if call.lead_id:
            raise LeadActionError('This call is already linked to a lead.', 409)
        clean_phone = normalize_lead_phone(call.customer_number_e164)
        if not clean_phone:
            raise LeadActionError('This call has no usable caller number.')
        owner = call.agent or user

        acquire_lead_creation_lock()
        existing, _reason = lookup_existing_student(mobile=clean_phone)
        if existing:
            ledger.link_lead(call, existing)
            return existing, False

        username = f'lead_{clean_phone}'
        if User.objects.filter(username=username).exists():
            username = f'{username}_{uuid.uuid4().hex[:6]}'
        lead_user = User.objects.create_user(username=username, email=f'{username}@webhook.temp',
                                             password='welcome123', role='STUDENT')
        program = Program.objects.exclude(name='Wise Import').first() or Program.objects.first()
        lead = Student.objects.create(
            user=lead_user,
            crm_student_id=Student.generate_next_crm_id(),
            first_name=(first_name or '').strip()[:50] or 'Caller',
            last_name=(last_name or '').strip()[:50] or None,
            mobile=clean_phone,
            program_type=program,
            sales_section=getattr(owner, 'sales_section', None) or 'BOTH',
            assigned_to=owner,
            lead_status=get_canonical_new_lead_stage_id(),
            is_active=True,
        )
        ledger.link_lead(call, lead)
        return lead, True


def save_call_notes(call, user, notes='', next_followup_date=None, pipeline_status=''):
    """Pop-up save: notes on the call's LeadInteraction, optional stage change and follow-up task.
    Follow-up/stage behave like LeadInteractionViewSet.create (Task source AUTO_FOLLOWUP)."""
    from crm.models import Task

    notes = (notes or '').strip()
    with transaction.atomic():
        call = SmartfloCall.objects.select_for_update(of=('self',)).select_related('lead').get(pk=call.pk)
        if notes:
            ledger.save_agent_notes(call, notes)
        lead = call.lead
        task = None
        if lead is not None:
            pipeline_status = str(pipeline_status or '').strip()
            if pipeline_status:
                lead.lead_status = pipeline_status
                lead.save(update_fields=['lead_status'])
            if next_followup_date:
                task = Task.objects.create(
                    source=Task.SOURCE_AUTO_FOLLOWUP,
                    created_by=user,
                    title=f"Follow-up: {lead.first_name} {lead.last_name or ''}".strip(),
                    student=lead,
                    assigned_to=user,
                    task_type='CALL',
                    status='PENDING',
                    due_date=next_followup_date,
                    notes=notes or 'Follow-up from previous call interaction.',
                )
        return call, task
