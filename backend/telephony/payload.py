"""
Normalises a Smartflo webhook / call-record payload into a ParsedEvent.

Smartflo webhooks are configured in the portal (API Connect > Webhook) with a body built from
variables such as $call_id, $ref_id, $direction ... The docs show the variables with a '$' prefix, so
keys are accepted with or without it, as JSON or form-encoded.

Recommended webhook body (Content-Type application/json, Date Time Format ISO 8601). Add one webhook per
trigger and set "event" to a fixed value per trigger (see EVENT_STATUS below):

  {"event": "<fixed value>", "call_id": "$call_id", "uuid": "$uuid", "ref_id": "$ref_id",
   "direction": "$direction", "call_status": "$call_status",
   "caller_id_number": "$caller_id_number", "call_to_number": "$call_to_number",
   "customer_number_with_prefix": "$customer_number_with_prefix",
   "answered_agent_number": "$answered_agent_number",
   "start_stamp": "$start_stamp", "answer_stamp": "$answer_stamp", "end_stamp": "$end_stamp",
   "duration": "$duration", "billsec": "$billsec", "customer_ring_time": "$customer_ring_time",
   "recording_url": "$recording_url",
   "hangup_cause": "$hangup_cause_description", "custom_identifier": "$custom_identifier"}

Click-to-call (outbound) hangup triggers: BOTH "Call hangup (Missed or Answered)" and "Call missed by
Customer (Click to call)" send "event": "hangup". The CRM does not trust the trigger for the result: the
final status comes from the payload (see outbound_verdict):
- call_status "answered" (hangup_cause e.g. "disconnected_by_caller") = the customer picked up -> COMPLETED
  (LeadInteraction CONNECTED); call_status "missed" (hangup_cause e.g. "cancel") = the customer did not
  pick up / rejected / was busy -> CUSTOMER_MISSED (LeadInteraction MISSED, 0 sec, no recording link).
- billsec is NOT the talk time on outbound calls: it starts when the SALESPERSON answers and includes the
  customer's ringing (missed calls show billsec > 0). x_call_connected is "1" even for missed calls.
  Neither is used to decide the outcome. Talk time = billsec - customer_ring_time (see outbound_talk_time).
- Older setups that send "event": "customer_missed" for the second trigger are handled the same way.

ASSUMPTIONS to confirm with a test call: the exact $direction values (docs list both 'click_to_call' and
'clicktocall'), whether custom_identifier is echoed in webhooks (ref_id is the documented match key),
and which number field holds the customer on click-to-call calls.
"""
import datetime
import json
from dataclasses import dataclass, field
from typing import Optional
from zoneinfo import ZoneInfo

from django.conf import settings
from django.utils import timezone
from django.utils.dateparse import parse_datetime

from .phone import to_e164

# Fixed "event" values for the recommended webhook setup -> SmartfloCall status
EVENT_STATUS = {
    'dialed_on_agent': 'INITIATED',        # "Dialed on Agent" (ringing the salesperson)
    'call_received': 'INITIATED',          # "Call received on Server"
    'agent_answered': 'ANSWERED',          # "Call answered by Agent" (inbound connected; outbound: first leg only)
    'customer_answered': 'ANSWERED',       # "Call answered by Customer (Click to call)"
    'customer_missed': 'CUSTOMER_MISSED',  # "Call missed by Customer (Click to call)"
    'agent_missed': 'AGENT_MISSED',        # "Call missed by Agent (Hangup)"
    'hangup': None,                        # "Call hangup (Missed or Answered)": derived from call_status/billsec
}

# Outbound events whose payload carries the final result of the call (see outbound_verdict)
OUTBOUND_HANGUP_EVENTS = ('hangup', 'customer_missed')
# Precedence between final verdicts of one outbound call, so the result does not depend on event order:
# a customer who talked proves both legs answered; explicit evidence the salesperson missed beats a plain miss.
FINAL_PRECEDENCE = {'COMPLETED': 3, 'AGENT_MISSED': 2, 'CUSTOMER_MISSED': 1}
# hangup_cause values that mean the customer leg was answered (backup when call_status is missing)
ANSWERED_CAUSES = ('disconnected_by_caller', 'disconnected_by_callee', 'disconnected by caller',
                   'disconnected by callee')

MISSED_WORDS = ('miss', 'noanswer', 'no_answer', 'no answer', 'unanswer', 'busy', 'cancel', 'reject', 'fail', 'not answered')


def _flatten(payload):
    """QueryDict / dict -> plain dict with '$' stripped from keys and lists collapsed to their first item."""
    out = {}
    if payload is None:
        return out
    items = payload.lists() if hasattr(payload, 'lists') else payload.items()
    for key, value in items:
        if isinstance(value, list) and hasattr(payload, 'lists'):
            value = value[0] if len(value) == 1 else value
        k = str(key).strip().lstrip('$').strip().lower()
        out[k] = value
    return out


def _get(d, *keys):
    for k in keys:
        v = d.get(k)
        if v is None:
            continue
        if isinstance(v, str):
            v = v.strip()
            # An unfilled template variable comes through literally ("$ref_id")
            if not v or v.startswith('$') or v.lower() in ('null', 'none', 'undefined'):
                continue
        return v
    return None


def _int(v):
    try:
        return max(0, int(float(v)))
    except (TypeError, ValueError):
        return 0


def parse_ts(value):
    if value in (None, '', 0, '0'):
        return None
    if isinstance(value, datetime.datetime):
        dt = value
    else:
        s = str(value).strip()
        if s.isdigit():
            n = int(s)
            if n <= 0:
                return None
            if n > 10 ** 12:  # milliseconds
                n //= 1000
            return datetime.datetime.fromtimestamp(n, tz=datetime.timezone.utc)
        try:
            dt = parse_datetime(s.replace('T', ' ').replace('Z', '+00:00')) or parse_datetime(s)
        except ValueError:
            dt = None
        if dt is None:
            return None
    if timezone.is_naive(dt):
        tz = ZoneInfo(getattr(settings, 'SMARTFLO_TIMEZONE', 'Asia/Kolkata') or 'Asia/Kolkata')
        dt = dt.replace(tzinfo=tz)
    return dt


def _custom_identifier(d):
    raw = d.get('custom_identifier')
    if isinstance(raw, str):
        raw = raw.strip()
        if not raw or raw.startswith('$'):
            return {}
        try:
            raw = json.loads(raw)
        except ValueError:
            return {}
    if isinstance(raw, list):
        merged = {}
        for item in raw:
            if isinstance(item, dict):
                merged.update(item)
        raw = merged
    return raw if isinstance(raw, dict) else {}


def classify_direction(raw):
    s = str(raw or '').lower()
    if not s:
        return None
    if 'click' in s or 'c2c' in s or 'outbound' in s or 'outgoing' in s or 'dialer' in s:
        return 'OUTBOUND'
    if 'inbound' in s or 'incoming' in s:
        return 'INBOUND'
    return None


@dataclass
class ParsedEvent:
    event: str = ''
    direction: Optional[str] = None
    ref_id: Optional[str] = None
    call_id: Optional[str] = None
    crm_call_id: Optional[int] = None
    caller_e164: str = ''
    called_e164: str = ''
    customer_e164: str = ''
    answered_agent_number: str = ''
    answered_agent_id: str = ''
    raw_status: str = ''
    start_at: Optional[datetime.datetime] = None
    answer_at: Optional[datetime.datetime] = None
    end_at: Optional[datetime.datetime] = None
    duration: int = 0
    billsec: int = 0
    billsec_present: bool = False
    customer_ring_time: Optional[int] = None
    from_call_records: bool = False
    recording_url: str = ''
    hangup_cause: str = ''
    agent_missed_evidence: bool = False
    raw: dict = field(default_factory=dict)


def parse_payload(payload):
    d = _flatten(payload)
    ci = _custom_identifier(d)
    crm_call_id = ci.get('crm_call_id') or ci.get('crmcallid')
    try:
        crm_call_id = int(crm_call_id) if crm_call_id not in (None, '') else None
    except (TypeError, ValueError):
        crm_call_id = None

    hangup = str(_get(d, 'hangup_cause_description', 'hangup_cause', 'hangup_cause_key', 'reason') or '')
    missed_agents = _get(d, 'missed_agents', 'missed_agent')
    event = str(_get(d, 'event', 'trigger', 'event_type', 'webhook_event') or '').strip().lower()

    ev = ParsedEvent(
        event=event,
        direction=classify_direction(_get(d, 'direction', 'call_direction', 'call_type')),
        ref_id=(str(_get(d, 'ref_id')) if _get(d, 'ref_id') is not None else None),
        call_id=(str(_get(d, 'call_id', 'uuid')) if _get(d, 'call_id', 'uuid') is not None else None),
        crm_call_id=crm_call_id,
        caller_e164=to_e164(_get(d, 'caller_id_number', 'caller_number', 'from')),
        called_e164=to_e164(_get(d, 'call_to_number', 'did_number', 'destination', 'to')),
        customer_e164=to_e164(_get(d, 'customer_number_with_prefix', 'customer_number', 'client_number')),
        answered_agent_number=to_e164(_get(d, 'answered_agent_number', 'agent_number')),
        answered_agent_id=str(_get(d, 'answered_agent', 'agent_id') or ''),
        raw_status=str(_get(d, 'call_status', 'status') or '').strip().lower(),
        start_at=parse_ts(_get(d, 'start_stamp', 'start_time', 'date_time')),
        answer_at=parse_ts(_get(d, 'answer_stamp', 'answer_time')),
        end_at=parse_ts(_get(d, 'end_stamp', 'end_time')),
        duration=_int(_get(d, 'duration', 'call_duration')),
        billsec=_int(_get(d, 'billsec', 'answered_seconds')),
        billsec_present=_get(d, 'billsec', 'answered_seconds') is not None,
        customer_ring_time=(_int(_get(d, 'customer_ring_time'))
                            if _get(d, 'customer_ring_time') is not None else None),
        from_call_records=str(_get(d, 'source') or '') == 'call_records',
        recording_url=str(_get(d, 'recording_url') or ''),
        hangup_cause=hangup[:255],
        agent_missed_evidence=bool(missed_agents) or ('agent' in hangup.lower() and any(w in hangup.lower() for w in MISSED_WORDS)),
        raw=d,
    )
    if ev.direction is None and (ev.ref_id or ev.crm_call_id):
        ev.direction = 'OUTBOUND'
    return ev


def _missed_status(ev, direction):
    """(missed status, explicit) for a call that ended unanswered. MISSED when the direction is unknown."""
    if direction == 'OUTBOUND':
        return ('AGENT_MISSED' if ev.agent_missed_evidence else 'CUSTOMER_MISSED'), False
    return 'MISSED', True


def status_from_event(ev, direction, current_status=None):
    """(status or None, explicit). explicit=False means it was inferred from a generic hangup payload.

    current_status: the call's status before this event. A 'hangup' event always returns a final status
    (never None), so a call can never stay INITIATED / ANSWERED after Smartflo said it ended: COMPLETED if
    it was answered (billsec, call_status or an earlier ANSWERED), otherwise a missed status."""
    if ev.event in EVENT_STATUS and EVENT_STATUS[ev.event] is not None:
        status = EVENT_STATUS[ev.event]
        if direction == 'INBOUND' and status in ('AGENT_MISSED', 'CUSTOMER_MISSED'):
            status = 'MISSED'
        if direction == 'OUTBOUND' and ev.event == 'agent_answered':
            return None, True  # only the salesperson's leg: nothing to record yet
        return status, True

    s = ev.raw_status
    answered = ev.billsec > 0 or (s and ('answer' in s or 'complete' in s or 'connected' in s)
                                  and not any(w in s for w in ('miss', 'noanswer', 'no_answer', 'unanswer', 'not answered')))
    if ev.event == 'hangup':
        if answered or current_status == 'ANSWERED':
            return 'COMPLETED', True
        return _missed_status(ev, direction)
    if answered:
        finished = ev.event == 'hangup' or bool(ev.end_at) or ev.billsec > 0
        return ('COMPLETED' if finished else 'ANSWERED'), True
    if (s and any(w in s for w in MISSED_WORDS)) or (ev.end_at and ev.billsec == 0):
        if direction == 'INBOUND':
            return 'MISSED', True
        return ('AGENT_MISSED' if ev.agent_missed_evidence else 'CUSTOMER_MISSED'), False
    return None, False


# ── Click-to-call (outbound) result ─────────────────────────────────────────────────────────────────────

def customer_leg(ev):
    """('answered' | 'missed' | None, reason) for the CUSTOMER leg of an outbound call, from the payload.
    call_status decides; hangup_cause is the backup when call_status is missing or unclear.
    Agent-leg signals (answer_stamp, billsec, x_call_connected, answered_agent_number) are never used."""
    s = ev.raw_status
    if s:
        if any(w in s for w in MISSED_WORDS):
            return 'missed', f'call_status={s!r}'
        if 'answer' in s or 'connected' in s or 'complete' in s:
            return 'answered', f'call_status={s!r}'
    cause = (ev.hangup_cause or '').strip().lower()
    if cause:
        if any(w in cause for w in MISSED_WORDS):
            return 'missed', f'hangup_cause={cause!r} (call_status {s or "missing"!r})'
        if any(c in cause for c in ANSWERED_CAUSES):
            return 'answered', f'hangup_cause={cause!r} (call_status {s or "missing"!r})'
    return None, f'no customer-leg result (call_status={s or None!r}, hangup_cause={cause or None!r})'


def outbound_talk_time(ev):
    """(seconds, how) the customer talked on an answered outbound call.

    billsec starts when the salesperson answers, so it includes the customer's ringing:
    1. billsec - customer_ring_time                      (both in the payload; the normal case)
    2. end_stamp - (answer_stamp + customer_ring_time)   (no billsec)
    3. billsec                                           (no customer_ring_time: over-counts by the ringing)
    4. end_stamp - answer_stamp                          (neither: same over-count)
    5. 0                                                 (no timing at all)"""
    ring = ev.customer_ring_time
    span = None
    if ev.answer_at and ev.end_at:
        span = max(0, int((ev.end_at - ev.answer_at).total_seconds()))
    if ring is not None and ev.billsec_present:
        return max(0, ev.billsec - ring), f'billsec {ev.billsec} - customer_ring_time {ring}'
    if ring is not None and span is not None:
        return max(0, span - ring), f'end_stamp - (answer_stamp + customer_ring_time {ring})'
    if ev.billsec_present:
        return ev.billsec, f'billsec {ev.billsec} (no customer_ring_time; includes customer ringing)'
    if span is not None:
        return span, 'end_stamp - answer_stamp (no billsec / customer_ring_time; includes customer ringing)'
    return 0, 'no timing in payload'


@dataclass
class OutboundVerdict:
    status: Optional[str]   # SmartfloCall status, or None (event says nothing about the result)
    final: bool             # an explicit end-of-call result from the payload
    talk: int = 0           # customer talk time (COMPLETED only)
    reason: str = ''


def outbound_verdict(ev, current_status=None):
    """Status for an OUTBOUND (click-to-call) call from one event.

    Final verdicts (final=True) come from hangup events ("hangup" / "customer_missed", either trigger) whose
    payload says what the customer leg did, and from the explicit "agent_missed" trigger:
    - customer answered -> COMPLETED with talk = outbound_talk_time
    - customer missed   -> CUSTOMER_MISSED, or AGENT_MISSED with evidence the salesperson missed the first leg
    A hangup with no customer-leg result is not final: COMPLETED only if "customer_answered" was seen before
    (current_status ANSWERED), else a missed status; a later explicit result corrects it.
    An outbound call is never CONNECTED because of agent-leg signals (billsec, answer_stamp, x_call_connected)."""
    missed_status = 'AGENT_MISSED' if ev.agent_missed_evidence else 'CUSTOMER_MISSED'
    if ev.event == 'agent_missed':
        return OutboundVerdict('AGENT_MISSED', True, 0, 'agent_missed event')
    if ev.event in OUTBOUND_HANGUP_EVENTS:
        leg, why = customer_leg(ev)
        if leg == 'answered':
            talk, how = outbound_talk_time(ev)
            return OutboundVerdict('COMPLETED', True, talk, f'{ev.event}: customer answered ({why}); talk = {how}')
        if leg == 'missed':
            return OutboundVerdict(missed_status, True, 0, f'{ev.event}: customer did not answer ({why})'
                                   + ('; salesperson missed the first leg' if ev.agent_missed_evidence else ''))
        if ev.event == 'customer_missed':
            return OutboundVerdict(missed_status, True, 0, f'customer_missed event without call_status ({why})')
        if current_status == 'ANSWERED':
            talk, how = outbound_talk_time(ev)
            return OutboundVerdict('COMPLETED', False, talk,
                                   f'hangup after customer_answered event ({why}); talk = {how}')
        return OutboundVerdict(missed_status, False, 0, f'hangup ({why}): treated as missed')
    if ev.event == 'customer_answered':
        return OutboundVerdict('ANSWERED', False, 0, 'customer_answered event')
    if ev.event == 'agent_answered':
        return OutboundVerdict(None, False, 0, 'agent_answered: salesperson leg only')
    if ev.event in EVENT_STATUS:  # dialed_on_agent / call_received
        return OutboundVerdict('INITIATED', False, 0, f'{ev.event} event')
    # No (known) event: only the customer leg in call_status can say something; billsec is never used
    leg, why = customer_leg(ev)
    if leg == 'answered':
        talk, how = outbound_talk_time(ev)
        return OutboundVerdict('COMPLETED' if ev.end_at else 'ANSWERED', False, talk, f'{why}; talk = {how}')
    if leg == 'missed':
        return OutboundVerdict(missed_status, False, 0, why)
    return OutboundVerdict(None, False, 0, why)
