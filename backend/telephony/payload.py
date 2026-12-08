"""
Normalises a Smartflo webhook / call-record payload into a ParsedEvent.

Smartflo webhooks are configured in the portal (API Connect > Webhook) with a body built from
variables such as $call_id, $ref_id, $direction ... The docs show the variables with a '$' prefix, so
keys are accepted with or without it, as JSON or form-encoded.

Recommended webhook body (Content-Type application/json, Date Time Format ISO 8601). Add one webhook per
trigger and set "event" to a fixed value per trigger, so the CRM does not have to guess what happened:

  {"event": "<see EVENT_STATUS below>", "call_id": "$call_id", "uuid": "$uuid", "ref_id": "$ref_id",
   "direction": "$direction", "call_status": "$call_status",
   "caller_id_number": "$caller_id_number", "call_to_number": "$call_to_number",
   "customer_number_with_prefix": "$customer_number_with_prefix",
   "answered_agent_number": "$answered_agent_number",
   "start_stamp": "$start_stamp", "answer_stamp": "$answer_stamp", "end_stamp": "$end_stamp",
   "duration": "$duration", "billsec": "$billsec", "recording_url": "$recording_url",
   "hangup_cause": "$hangup_cause_description", "custom_identifier": "$custom_identifier"}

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
