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


def _call_window(call):
    start = call.start_at or call.created_at
    end = call.end_at or start + datetime.timedelta(seconds=call.duration or 0)
    if end < start:
        end = start
    return start - DUPLICATE_WINDOW, end + DUPLICATE_WINDOW


def _matching_smartflo_call(agent_user, numbers, when):
    candidates = SmartfloCall.objects.filter(
        agent=agent_user,
        created_at__gte=when - MAX_CALL_SPAN - DUPLICATE_WINDOW,
        created_at__lte=when + DUPLICATE_WINDOW,
    ).exclude(status=SmartfloCall.FAILED).exclude(customer_number_e164='')
    for call in candidates:
        lo, hi = _call_window(call)
        if lo <= when <= hi and any(same_number(call.customer_number_e164, n) for n in numbers):
            return call
    return None


def mobile_call_provider(user, numbers, default, direction=None, when=None):
    """Provider label for a call posted by the phone app: MOBILE_DUPLICATE or `default` (unchanged)."""
    if not getattr(settings, 'SMARTFLO_ENABLED', False):
        return default
    if enabled_agent_for(user) is None:  # also None for mentors and anonymous users
        return default
    numbers = [n for n in numbers if n]
    if not numbers:
        return default
    # Rule 1: a Smartflo number
    for did in TelephonyAgent.objects.values_list('did_number', flat=True):
        if any(same_number(did, n) for n in numbers):
            return MOBILE_DUPLICATE
    # Rule 2: same salesperson, same customer, same time as a Smartflo call (incoming phone rows only)
    if str(direction or '').upper() == 'INCOMING':
        if _matching_smartflo_call(user, numbers, _as_datetime(when) or timezone.now()):
            return MOBILE_DUPLICATE
    return default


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
    lo, hi = _call_window(call)
    rows = (LeadInteraction.objects
            .filter(author_id=call.agent_id, interaction_type='CALL', call_direction='INCOMING')
            .filter(Q(telephony_provider__in=MOBILE_PROVIDERS) | Q(telephony_provider__isnull=True))
            .filter(Q(start_time__range=(lo, hi)) | Q(start_time__isnull=True, date__range=(lo, hi))))
    if call.interaction_id:
        rows = rows.exclude(pk=call.interaction_id)
    ids = [r.pk for r in rows.only('pk', 'customer_number', 'caller_number')
           if same_number(r.customer_number or r.caller_number, call.customer_number_e164)]
    if not ids:
        return 0
    return LeadInteraction.objects.filter(pk__in=ids).update(telephony_provider=MOBILE_DUPLICATE)
