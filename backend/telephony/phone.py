"""
Strict phone handling for Smartflo calls.

Wraps (does not change) the shared crm.utils helpers. Differences from crm.utils.match_lead_by_phone:
- Full E.164 match first. The last-10-digit fallback is used ONLY for Indian (+91) numbers, so an
  overseas number never matches a different lead that happens to share its last 10 digits.
- Prefers active, non-duplicate leads, then leads owned by the given salesperson.
"""
from django.db.models import Case, IntegerField, Q, Value, When

DEFAULT_COUNTRY_CODE = '91'


def to_e164(raw, default_cc=DEFAULT_COUNTRY_CODE):
    """'+91 98765-43210' / '09876543210' / '919876543210' / '00971501234567' -> '+919876543210' / '+971501234567'.
    Returns '' when there is no usable number."""
    if raw is None:
        return ''
    s = str(raw).strip()
    if s.lower().startswith('tel:'):
        s = s[4:]
    has_plus = s.startswith('+')
    digits = ''.join(c for c in s if c.isdigit())
    if not digits:
        return ''
    if has_plus:
        return f'+{digits}'
    if digits.startswith('00') and len(digits) > 4:
        return f'+{digits[2:]}'
    if len(digits) == 11 and digits.startswith('0'):
        return f'+{default_cc}{digits[1:]}'
    if len(digits) == 10:
        return f'+{default_cc}{digits}'
    if len(digits) == 12 and digits.startswith(default_cc):
        return f'+{digits}'
    if len(digits) > 10:
        return f'+{digits}'
    return ''  # too short to be a real phone number


def is_indian(e164):
    return bool(e164) and e164.startswith('+91') and len(e164) == 13


def same_number(a, b):
    """True when two raw numbers are the same phone (E.164 equal, or same last 10 digits for +91)."""
    ea, eb = to_e164(a), to_e164(b)
    if not ea or not eb:
        return False
    if ea == eb:
        return True
    return is_indian(ea) and is_indian(eb) and ea[-10:] == eb[-10:]


def match_lead(raw_number, prefer_owner=None):
    """Returns (Student or None, is_matched)."""
    from core.models import Student

    e164 = to_e164(raw_number)
    if not e164:
        return None, False

    query = Q(mobile=e164)
    if is_indian(e164):
        query |= Q(mobile__endswith=e164[-10:])
    qs = Student.objects.filter(query)

    ordering = [
        Case(When(is_active=True, then=Value(0)), default=Value(1), output_field=IntegerField()),
        Case(When(lead_status__iexact='DUPLICATE', then=Value(1)), default=Value(0), output_field=IntegerField()),
        Case(When(mobile=e164, then=Value(0)), default=Value(1), output_field=IntegerField()),
    ]
    if prefer_owner is not None:
        ordering.append(Case(When(assigned_to=prefer_owner, then=Value(0)), default=Value(1), output_field=IntegerField()))
    lead = qs.order_by(*ordering, '-id').first()
    return lead, lead is not None


def format_for_smartflo(e164, fmt='digits'):
    """Number format sent to the Smartflo API.
    'digits' -> '919876543210' (default), 'e164' -> '+919876543210', 'national' -> '9876543210' (Indian only)."""
    if not e164:
        return ''
    if fmt == 'e164':
        return e164
    if fmt == 'national' and is_indian(e164):
        return e164[-10:]
    return e164.lstrip('+')
