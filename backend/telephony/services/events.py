"""
Applies one Smartflo event (webhook or call record) to its SmartfloCall, then syncs the ledger.

Matching:
- Outbound: ref_id (from our click-to-call), then custom_identifier.crm_call_id, then call_id.
- Inbound:  call_id.
- Salesperson on inbound calls: the DIALLED number -> TelephonyAgent.did_number. User phone numbers are
  never searched (that would match mentors).

Status never moves backwards. Order: INITIATED < FAILED < missed (AGENT_MISSED / CUSTOMER_MISSED / MISSED)
< ANSWERED < COMPLETED. Within the "missed" tier an explicit event ("agent_missed" / "customer_missed")
may correct a status inferred from a generic hangup payload, never the other way round.
"""
import logging

from django.db import IntegrityError, transaction

from ..guards import mark_mobile_duplicates
from ..models import SmartfloCall, TelephonyAgent
from ..payload import parse_payload, status_from_event
from ..phone import match_lead, same_number, to_e164
from . import ledger, notify

logger = logging.getLogger(__name__)

RANK = {
    SmartfloCall.INITIATED: 0,
    SmartfloCall.FAILED: 1,
    SmartfloCall.AGENT_MISSED: 2,
    SmartfloCall.CUSTOMER_MISSED: 2,
    SmartfloCall.MISSED: 2,
    SmartfloCall.ANSWERED: 3,
    SmartfloCall.COMPLETED: 4,
}
MISSED_TIER = 2


class EventError(Exception):
    pass


def agent_for_did(number):
    """TelephonyAgent owning this Smartflo number (enabled or not), or None."""
    e164 = to_e164(number)
    if not e164:
        return None
    agent = TelephonyAgent.objects.select_related('user').filter(did_number=e164).first()
    if agent:
        return agent
    for candidate in TelephonyAgent.objects.select_related('user').all():
        if same_number(candidate.did_number, e164):
            return candidate
    return None


def _agent_for_outbound(ev):
    """Outbound call not matched to our click-to-call: the caller is the agent whose phone took the first leg.
    The company number (DID) comes last: a SUPER_ADMIN emergency call shows the lead owner's number, and must
    still be credited to the superadmin, not the owner. For a salesperson both point to the same person."""
    if ev.answered_agent_id:
        agent = TelephonyAgent.objects.select_related('user').filter(smartflo_agent_id=ev.answered_agent_id).first()
        if agent:
            return agent
    if ev.answered_agent_number:
        for candidate in TelephonyAgent.objects.select_related('user').exclude(agent_number=''):
            if same_number(candidate.agent_number, ev.answered_agent_number):
                return candidate
    for number in (ev.caller_e164, ev.called_e164):
        agent = agent_for_did(number)
        if agent:
            return agent
    return None


def _locate(ev):
    qs = SmartfloCall.objects.select_for_update()
    if ev.ref_id:
        call = qs.filter(ref_id=ev.ref_id).first()
        if call:
            return call
    if ev.crm_call_id:
        call = qs.filter(pk=ev.crm_call_id, direction=SmartfloCall.DIRECTION_OUTBOUND).first()
        if call:
            return call
    if ev.call_id:
        return qs.filter(call_id=ev.call_id).first()
    return None


def _create(ev):
    if not (ev.call_id or ev.ref_id):
        raise EventError('Event has neither call_id nor ref_id; cannot be matched or stored idempotently.')
    direction = ev.direction
    if direction is None:
        raise EventError(f'Unknown call direction in event (direction={ev.raw.get("direction")!r}).')
    try:
        with transaction.atomic():
            return SmartfloCall.objects.create(
                direction=direction,
                ref_id=ev.ref_id or None,
                call_id=ev.call_id or None,
            )
    except IntegrityError:
        # The same call was created by a concurrent retry of this event
        call = _locate(ev)
        if call is None:
            raise
        return call


def _customer_number(ev, call):
    candidates = [ev.customer_e164]
    if call.direction == SmartfloCall.DIRECTION_INBOUND:
        candidates.append(ev.caller_e164)
    else:
        candidates.append(ev.called_e164)
    own = [call.did_number]
    if call.agent_id and hasattr(call.agent, 'telephony_agent'):
        own.append(call.agent.telephony_agent.agent_number)
    for number in candidates:
        if number and not any(same_number(number, o) for o in own if o):
            return number
    return ''


def apply_event(call, ev):
    """Mutates and saves call. Fills missing fields only; never moves status backwards."""
    if ev.call_id and not call.call_id:
        if SmartfloCall.objects.filter(call_id=ev.call_id).exclude(pk=call.pk).exists():
            logger.warning('[smartflo] call_id %s already belongs to another SmartfloCall; not linking to %s',
                           ev.call_id, call.pk)
        else:
            call.call_id = ev.call_id
    if ev.ref_id and not call.ref_id and not SmartfloCall.objects.filter(ref_id=ev.ref_id).exclude(pk=call.pk).exists():
        call.ref_id = ev.ref_id

    # Salesperson
    if not call.agent_id:
        if call.direction == SmartfloCall.DIRECTION_INBOUND:
            agent = agent_for_did(ev.called_e164)
        else:
            agent = _agent_for_outbound(ev)
        if agent:
            call.agent = agent.user
            call.did_number = call.did_number or agent.did_number
    if not call.did_number:
        did = ev.called_e164 if call.direction == SmartfloCall.DIRECTION_INBOUND else ev.caller_e164
        if did and agent_for_did(did):
            call.did_number = to_e164(did)

    # Customer and lead
    if not call.customer_number_e164:
        call.customer_number_e164 = _customer_number(ev, call)
    if not call.lead_id and call.customer_number_e164:
        lead, _ = match_lead(call.customer_number_e164, prefer_owner=call.agent)
        call.lead = lead

    # Times, durations, recording, hangup cause: fill only
    call.start_at = call.start_at or ev.start_at
    call.answer_at = call.answer_at or ev.answer_at
    call.end_at = call.end_at or ev.end_at
    call.duration = max(call.duration or 0, ev.duration or 0)
    call.billsec = max(call.billsec or 0, ev.billsec or 0)
    if ev.recording_url and not call.recording_url_raw:
        call.recording_url_raw = ev.recording_url[:1000]
    if ev.hangup_cause and not call.hangup_cause:
        call.hangup_cause = ev.hangup_cause

    # Status
    new_status, explicit = status_from_event(ev, call.direction, current_status=call.status)
    if new_status:
        current = call.status
        if RANK[new_status] > RANK[current]:
            call.status = new_status
            call.status_explicit = explicit
        elif (RANK[new_status] == MISSED_TIER == RANK[current] and explicit and not call.status_explicit):
            call.status = new_status
            call.status_explicit = True

    call.last_payload = ev.raw or {}
    call.save()
    return call


def process_payload(payload):
    """Returns the SmartfloCall. Raises EventError for payloads that cannot be used."""
    ev = parse_payload(payload)
    with transaction.atomic():
        call = _locate(ev) or _create(ev)
        apply_event(call, ev)
        ledger.sync_interaction(call)
        mark_mobile_duplicates(call)  # phone row posted before this webhook (see guards.py rule 2)
        notify.queue_missed_call_push(call)
    return call
