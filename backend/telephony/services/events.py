"""
Applies one Smartflo event (webhook or call record) to its SmartfloCall, then syncs the ledger.

Matching:
- Outbound: ref_id (from our click-to-call), then custom_identifier.crm_call_id, then call_id.
- Inbound:  call_id.
- Salesperson on inbound calls: the DIALLED number -> TelephonyAgent.did_number. User phone numbers are
  never searched (that would match mentors).

Inbound: status never moves backwards. Order: INITIATED < FAILED < missed (AGENT_MISSED / CUSTOMER_MISSED /
MISSED) < ANSWERED < COMPLETED. Within the "missed" tier an explicit event may correct a status inferred from a
generic hangup payload, never the other way round.

Outbound (click-to-call), see outbound_transition / payload.outbound_verdict:
- CONNECTED (COMPLETED) only when a hangup payload says the CUSTOMER answered (call_status); everything else
  is missed. Agent-leg signals (billsec, answer_stamp, x_call_connected) never make a call connected.
- A final hangup verdict sets status_explicit=True and corrects any earlier non-final status, up or down.
  Between two final verdicts FINAL_PRECEDENCE decides (COMPLETED > AGENT_MISSED > CUSTOMER_MISSED), so the
  result does not depend on the order events arrive in. Non-final events never change a final verdict.
- SmartfloCall.billsec holds the customer's talk time (billsec - customer_ring_time), 0 for missed calls.
- Call records (cdr.py) are never final, never override a webhook verdict and never turn missed into connected.
"""
import logging

from django.db import IntegrityError, transaction

from ..guards import mark_mobile_duplicates
from ..models import SmartfloCall, TelephonyAgent
from ..payload import FINAL_PRECEDENCE, outbound_verdict, parse_payload, status_from_event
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


def is_final(status, explicit):
    """An outbound status that came from a final hangup verdict."""
    return bool(explicit) and status in FINAL_PRECEDENCE


def _talk(old, new):
    """Two final 'customer answered' verdicts: the smaller non-zero talk time (the one that removed the
    customer's ringing); order independent."""
    values = [v for v in (old or 0, new or 0) if v > 0]
    return min(values) if values else 0


def outbound_transition(status, explicit, billsec, ev):
    """Pure: (status, status_explicit, billsec) of an OUTBOUND call after event ev, plus a reason.
    Used by apply_event and by the smartflo_fix_outbound_status replay, so both apply the same rule."""
    v = outbound_verdict(ev, current_status=status)
    if v.status is None:
        return status, explicit, billsec, f'no change: {v.reason}'
    new_billsec = v.talk if v.status == SmartfloCall.COMPLETED else 0
    final = v.final

    if ev.from_call_records:
        if is_final(status, explicit):
            return status, explicit, billsec, f'call record ignored: webhook verdict {status} already set'
        if RANK.get(status) == MISSED_TIER and v.status in (SmartfloCall.ANSWERED, SmartfloCall.COMPLETED):
            return status, explicit, billsec, f'call record ignored: never turns {status} into connected'
        final = False

    if final:
        if not is_final(status, explicit) or FINAL_PRECEDENCE[v.status] > FINAL_PRECEDENCE[status]:
            return v.status, True, new_billsec, v.reason
        if v.status == status == SmartfloCall.COMPLETED:
            return status, True, _talk(billsec, new_billsec), f'repeat final verdict: {v.reason}'
        return status, explicit, billsec, f'kept final {status} over {v.status}: {v.reason}'

    if is_final(status, explicit):
        return status, explicit, billsec, f'kept final {status}; non-final event: {v.reason}'
    if RANK[v.status] > RANK[status]:
        return v.status, False, (new_billsec if v.status == SmartfloCall.COMPLETED else 0), v.reason
    if v.status == status == SmartfloCall.COMPLETED and not billsec:
        return status, False, new_billsec, v.reason
    if (RANK[v.status] == MISSED_TIER == RANK[status] and v.status == SmartfloCall.AGENT_MISSED
            and status == SmartfloCall.CUSTOMER_MISSED):
        return v.status, False, 0, v.reason
    return status, explicit, billsec, f'no change: {v.reason}'


def apply_event(call, ev):
    """Mutates and saves call. Fills missing fields only. Inbound status never moves backwards; outbound
    status follows outbound_transition."""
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
    if ev.recording_url and not call.recording_url_raw:
        call.recording_url_raw = ev.recording_url[:1000]
    if ev.hangup_cause and not call.hangup_cause:
        call.hangup_cause = ev.hangup_cause

    # Status
    if call.direction == SmartfloCall.DIRECTION_OUTBOUND:
        call.status, call.status_explicit, call.billsec, _reason = outbound_transition(
            call.status, call.status_explicit, call.billsec, ev)
    else:
        call.billsec = max(call.billsec or 0, ev.billsec or 0)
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
