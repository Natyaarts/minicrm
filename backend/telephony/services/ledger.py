"""
The ONLY code that creates / updates crm.LeadInteraction rows for Smartflo calls.

One SmartfloCall = at most one LeadInteraction, keyed by the existing unique constraint
(source_name='SMARTFLO', source_event_id=<ref_id or call_id>). The key never changes once the row exists,
so the existing sales reports (CallAnalyticsView, DashboardStatsView, BDEReportView) count each call once.

Rules:
- INITIATED / FAILED: no LeadInteraction (nothing happened yet).
- AGENT_MISSED (outbound: the salesperson did not answer their own phone): a MISSED row, 0 sec, author =
  the salesperson, note AGENT_MISSED_NOTE. A status corrected later updates the same row; rows are never deleted.
- Outbound CONNECTED only for COMPLETED / ANSWERED, which outbound calls reach only when the customer answered
  (see services/events.py); call_duration is then the customer's talk time.
- The audio file is never attached to LeadInteraction (its save() overwrites call_duration with the file
  length); call_duration is the call's billsec (inbound: Smartflo's billsec; outbound: the customer's talk
  time, billsec - customer_ring_time).
- LeadInteraction.date is auto-set on create, so it is reset to the call's start time afterwards.
- Notes and a lead linked later by the salesperson are never overwritten.
- Callers must hold a select_for_update lock on the SmartfloCall inside transaction.atomic().
"""
import logging

from crm.models import LeadInteraction

from .. import recordings
from ..models import SmartfloCall, TelephonyAgent, is_sales_role

logger = logging.getLogger(__name__)

SOURCE_NAME = 'SMARTFLO'
PROVIDER = 'SMARTFLO'

LEAD_INTERACTION_STATUS = {
    SmartfloCall.ANSWERED: 'CONNECTED',
    SmartfloCall.COMPLETED: 'CONNECTED',
    SmartfloCall.CUSTOMER_MISSED: 'MISSED',
    SmartfloCall.AGENT_MISSED: 'MISSED',
    SmartfloCall.MISSED: 'MISSED',
}

AGENT_MISSED_NOTE = 'Salesperson did not answer (Smartflo)'


def _agent_enabled(user_id):
    agent = TelephonyAgent.objects.select_related('user').filter(user_id=user_id, is_enabled=True).first()
    # Role re-checked here too: a mentor must never get sales call rows, even with a hand-made agent row
    return bool(agent) and is_sales_role(agent.user)


def _notes(call):
    if call.status == SmartfloCall.AGENT_MISSED:
        return AGENT_MISSED_NOTE
    direction = 'outgoing' if call.direction == SmartfloCall.DIRECTION_OUTBOUND else 'incoming'
    label = dict(SmartfloCall.STATUS_CHOICES).get(call.status, call.status)
    return f"Smartflo {direction} call: {label}"


def _auto_notes(call):
    """Every note _notes() can have written for this call's direction."""
    direction = 'outgoing' if call.direction == SmartfloCall.DIRECTION_OUTBOUND else 'incoming'
    return {AGENT_MISSED_NOTE} | {f"Smartflo {direction} call: {label}" for _, label in SmartfloCall.STATUS_CHOICES}


def sync_interaction(call):
    """Create/update (never delete) the LeadInteraction for this call. Returns the LeadInteraction or None."""
    li_status = LEAD_INTERACTION_STATUS.get(call.status)

    if li_status is None:
        return None

    if not call.agent_id:
        return None
    if call.interaction_id is None and not _agent_enabled(call.agent_id):
        # Disabled agent: the phone app still logs this call itself, so logging it here would double count.
        return None

    outbound = call.direction == SmartfloCall.DIRECTION_OUTBOUND
    if call.interaction_id:
        key = call.interaction.source_event_id
    else:
        key = (call.ref_id or call.call_id) if outbound else (call.call_id or call.ref_id)
    if not key:
        key = f'crm-{call.pk}'

    connected = li_status == 'CONNECTED'
    defaults = {
        'author_id': call.agent_id,
        'interaction_type': 'CALL',
        'call_direction': 'OUTGOING' if outbound else 'INCOMING',
        'call_status': li_status,
        'call_duration': call.billsec if connected else 0,
        'customer_number': call.customer_number_e164 or None,
        'caller_number': (call.did_number if outbound else call.customer_number_e164) or None,
        'receiver_number': (call.customer_number_e164 if outbound else call.did_number) or None,
        'start_time': call.start_at,
        'end_time': call.end_at,
        'provider_call_id': call.call_id or call.ref_id,
        'telephony_provider': PROVIDER,
        # Signed link to our proxy (never Smartflo's raw URL, whose token may expire); none for missed calls
        'recording_url': recordings.proxy_url(call) if connected and recordings.has_recording(call) else None,
    }
    create_defaults = dict(defaults)
    create_defaults.update({
        'student_id': call.lead_id,
        'is_matched': bool(call.lead_id),
        'notes': call.agent_notes or _notes(call),
    })

    li, created = LeadInteraction.objects.update_or_create(
        source_name=SOURCE_NAME, source_event_id=key,
        defaults=defaults, create_defaults=create_defaults,
    )

    # The automatic note follows a corrected status (e.g. "Missed by customer" -> salesperson did not answer);
    # a note typed by anyone is never overwritten
    if not created and not call.agent_notes and li.notes != _notes(call) and li.notes in _auto_notes(call):
        li.notes = _notes(call)
        LeadInteraction.objects.filter(pk=li.pk).update(notes=li.notes)

    if not created and li.student_id is None and call.lead_id:
        li.student_id = call.lead_id
        li.is_matched = True
        li.save(update_fields=['student', 'is_matched'])

    when = call.start_at or call.created_at
    if when and li.date != when:
        LeadInteraction.objects.filter(pk=li.pk).update(date=when)
        li.date = when

    if call.interaction_id != li.pk:
        call.interaction = li
        call.save(update_fields=['interaction', 'updated_at'])
    return li


def save_agent_notes(call, notes):
    """Notes from the call pop-up. Kept on the call (used when the LeadInteraction is created later) and,
    if it already exists, written straight to LeadInteraction.notes. .update() is used on purpose:
    LeadInteractionViewSet.update()'s call-status rules must not run on a Smartflo row."""
    call.agent_notes = notes
    call.save(update_fields=['agent_notes', 'updated_at'])
    if call.interaction_id:
        LeadInteraction.objects.filter(pk=call.interaction_id).update(notes=notes)


def link_lead(call, lead):
    """Attach a lead to a call (and its LeadInteraction) that had none, e.g. "Create lead from this call"."""
    call.lead = lead
    call.save(update_fields=['lead', 'updated_at'])
    if call.interaction_id:
        LeadInteraction.objects.filter(pk=call.interaction_id, student__isnull=True).update(
            student=lead, is_matched=True)
