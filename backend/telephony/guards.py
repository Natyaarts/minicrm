"""
Server-side duplicate guard for calls logged by the phone app.

With Smartflo, every call reaches the salesperson's own mobile as an INCOMING call (the first leg of a
click-to-call, or an inbound call forwarded to them). The phone app would log that call too, while the
webhook already logs the real call. Such phone rows are kept (never rejected) but marked MOBILE_DUPLICATE,
and the sales reports exclude them. Needed even after the app update, because old app versions stay in use.

Two independent rules, both only for an enabled sales agent with SMARTFLO_ENABLED:
1. The phone row's number is a Smartflo number (DID) - whatever the time.
2. Safety net that does not depend on which number the phone shows: an INCOMING phone row whose customer
   number matches a SmartfloCall of the same salesperson within DUPLICATE_WINDOW of that call
   (from start - 2 min to end + 2 min). Applied when the phone row is posted (webhook first) and again
   when a webhook arrives (phone first). Outgoing phone rows are never matched: a SIM call the salesperson
   dials (e.g. a retry after a failed Smartflo call) is a real, separate call.
   Rule 2 also covers what the phone app really receives for a Smartflo call (see match_phone_row):
   - a truncated number ("+91" + last 6 digits of the customer's number): matched when its digits (6 or more,
     after removing +91 / 0) equal the END of the SmartfloCall's customer number;
   - an empty / hidden number (a second Save of the same phone call): matched to the only Smartflo call;
   both only when exactly ONE non-failed Smartflo call of that salesperson overlaps the time (never when two do).
   A phone row without start_time is placed at (save time - its duration), with NO_START_EXTRA more slack.
"""
import datetime

from django.conf import settings
from django.db.models import Q
from django.utils import timezone
from django.utils.dateparse import parse_datetime

from .access import enabled_agent_for
from .models import SmartfloCall, TelephonyAgent
from .phone import same_number

MOBILE_DUPLICATE = 'MOBILE_DUPLICATE'
DUPLICATE_WINDOW = datetime.timedelta(minutes=2)
# Extra slack when the phone row has no start_time (its start is estimated as save time - duration)
NO_START_EXTRA = datetime.timedelta(minutes=3)
# Shortest truncated number accepted for the "ends with" match
MIN_TAIL_DIGITS = 6
# Longest call considered when searching by time (the exact window is checked per call below)
MAX_CALL_SPAN = datetime.timedelta(hours=3)
MOBILE_PROVIDERS = ('MOBILE_APP', '')


def _as_datetime(value):
    if isinstance(value, datetime.datetime):
        dt = value
    elif value:
        try:
            dt = parse_datetime(str(value))
        except ValueError:
            dt = None
    else:
        dt = None
    if dt is not None and timezone.is_naive(dt):
        dt = timezone.make_aware(dt, datetime.timezone.utc)
    return dt


def _call_window(call, slack=DUPLICATE_WINDOW):
    start = call.start_at or call.created_at
    end = call.end_at or start + datetime.timedelta(seconds=call.duration or 0)
    if end < start:
        end = start
    return start - slack, end + slack


def _digits(raw):
    return ''.join(c for c in str(raw or '') if c.isdigit())


def _number_tail(raw):
    """Digits of a phone number after removing +91 / leading 0, e.g. '+91719073' -> '719073'."""
    s = str(raw or '').strip()
    digits = _digits(s)
    if s.startswith('+91') or (len(digits) == 12 and digits.startswith('91')):
        digits = digits[2:]
    return digits.lstrip('0')


def _ends_with_tail(customer_e164, raw):
    tail = _number_tail(raw)
    return len(tail) >= MIN_TAIL_DIGITS and _digits(customer_e164).endswith(tail)


def match_phone_row(agent_user, numbers, start=None, saved_at=None, duration=0):
    """Rule 2 for one INCOMING phone row of `agent_user` (an enabled sales agent; checked by the callers).
    Returns (SmartfloCall, reason) for the Smartflo call this row is a copy of, or (None, '')."""
    start = _as_datetime(start)
    if start is not None:
        when, slack = start, DUPLICATE_WINDOW
    else:
        try:
            secs = max(0, int(duration or 0))
        except (TypeError, ValueError):
            secs = 0
        when = (_as_datetime(saved_at) or timezone.now()) - datetime.timedelta(seconds=secs)
        slack = DUPLICATE_WINDOW + NO_START_EXTRA
    candidates = SmartfloCall.objects.filter(
        agent=agent_user,
        created_at__gte=when - MAX_CALL_SPAN - slack,
        created_at__lte=when + slack,
    ).exclude(status=SmartfloCall.FAILED)
    overlapping = []
    for call in candidates:
        lo, hi = _call_window(call, slack)
        if lo <= when <= hi:
            overlapping.append(call)
    numbers = [n for n in numbers if _digits(n)]
    # Full number (unchanged rule): any overlapping call with the same customer
    for call in overlapping:
        if call.customer_number_e164 and any(same_number(call.customer_number_e164, n) for n in numbers):
            return call, 'same customer number'
    # Truncated / empty number: only when one Smartflo call overlaps (two = ambiguous)
    if len(overlapping) != 1:
        return None, ''
    call = overlapping[0]
    if not numbers:
        return call, 'no number on phone row; only Smartflo call of this agent at that time'
    if call.customer_number_e164:
        for n in numbers:
            if _ends_with_tail(call.customer_number_e164, n):
                return call, f'truncated number {n!r} ends the customer number'
    return None, ''


def mobile_call_provider(user, numbers, default, direction=None, when=None, duration=None):
    """Provider label for a call posted by the phone app: MOBILE_DUPLICATE or `default` (unchanged).
    `when` is the row's start_time (may be missing), `duration` its call duration in seconds."""
    if not getattr(settings, 'SMARTFLO_ENABLED', False):
        return default
    if enabled_agent_for(user) is None:  # also None for mentors and anonymous users
        return default
    numbers = [n for n in numbers if n]
    # Rule 1: a Smartflo number
    if numbers:
        for did in TelephonyAgent.objects.values_list('did_number', flat=True):
            if any(same_number(did, n) for n in numbers):
                return MOBILE_DUPLICATE
    # Rule 2: same salesperson and time as a Smartflo call, same / truncated / no number (incoming phone rows only)
    if str(direction or '').upper() == 'INCOMING':
        call, _reason = match_phone_row(user, numbers, start=when, saved_at=timezone.now(), duration=duration)
        if call is not None:
            return MOBILE_DUPLICATE
    return default


def number_identifies_smartflo_call(agent_user, numbers, start=None, saved_at=None, duration=0):
    """For a MOBILE_DUPLICATE phone row: True when its NUMBER itself ties it to a Smartflo call - a Smartflo
    number (DID), the matched call's full customer number, or "+91" + 6 digits ending it. Only then is the
    phone's recording dropped (Smartflo has its own). False for a blank / hidden number ("Unknown"): such a row
    is labelled by time alone and may be a genuine call from a private number, so its recording is kept."""
    numbers = [n for n in numbers if _digits(n)]
    if not numbers:
        return False
    for did in TelephonyAgent.objects.values_list('did_number', flat=True):
        if did and any(same_number(did, n) for n in numbers):
            return True
    if agent_user is None:
        return False
    # With a number, match_phone_row only matches by the same or a truncated number, never by time alone
    call, _reason = match_phone_row(agent_user, numbers, start=start, saved_at=saved_at, duration=duration)
    return call is not None


def mark_mobile_duplicates(call):
    """Rule 2 for the phone-first order: relabel phone rows posted before this call's webhook.
    Returns the number of rows relabelled. Only touches the salesperson's own INCOMING phone-app rows."""
    from crm.models import LeadInteraction

    if not getattr(settings, 'SMARTFLO_ENABLED', False):
        return 0
    if not call.agent_id or not call.customer_number_e164 or call.status == SmartfloCall.FAILED:
        return 0
    if enabled_agent_for(call.agent) is None:
        return 0
    lo, hi = _call_window(call, DUPLICATE_WINDOW + NO_START_EXTRA)
    rows = (LeadInteraction.objects
            .filter(author_id=call.agent_id, interaction_type='CALL', call_direction='INCOMING')
            .filter(Q(telephony_provider__in=MOBILE_PROVIDERS) | Q(telephony_provider__isnull=True))
            .filter(Q(start_time__range=(lo, hi)) | Q(start_time__isnull=True, date__range=(lo, hi + MAX_CALL_SPAN))))
    if call.interaction_id:
        rows = rows.exclude(pk=call.interaction_id)
    ids = []
    for r in rows.only('pk', 'customer_number', 'caller_number', 'start_time', 'date', 'call_duration'):
        match, _reason = match_phone_row(call.agent, [r.customer_number, r.caller_number],
                                         start=r.start_time, saved_at=r.date, duration=r.call_duration)
        if match is not None:
            ids.append(r.pk)
    if not ids:
        return 0
    return LeadInteraction.objects.filter(pk__in=ids).update(telephony_provider=MOBILE_DUPLICATE)
