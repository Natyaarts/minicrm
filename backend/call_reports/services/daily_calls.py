"""
The numbers and the text of the daily BDE call report. Read-only.

Which calls: crm.LeadInteraction rows written by the Smartflo ledger (telephony/services/ledger.py) and still
linked to their SmartfloCall. telephony_provider alone is not trusted (clients can post any value), and the
phone-app copies (MOBILE_DUPLICATE) are excluded the same way as in CallAnalyticsView. Only authors with a
sales role count; SUPER_ADMIN calls are left out (counted only for the log).

When: a fixed window. The report for date D covers calls that STARTED from D-1 at CALL_REPORT_WINDOW_END (17:30)
IST up to, not including, D at 17:30 IST (LeadInteraction.date, which the ledger sets to the call's start time).
Consecutive windows touch without overlapping, so no call is counted in two reports. The window does not depend
on when the report is built or sent.

Per person (same rules as CallAnalyticsView, split so that nothing is counted twice):
  calls          every Smartflo call (outgoing + incoming)
  Connected      call_status CONNECTED
  Not picked     OUTGOING and missed (includes AGENT_MISSED: the salesperson did not answer their own leg)
  Missed         INCOMING and missed
For Smartflo rows Connected + Not picked + Missed = calls.

The message: WhatsApp template CALL_REPORT_TEMPLATE_NAME (daily_bde_call_report) with 16 body values:
date, window start, window end, team total, then 12 person lines (see TEMPLATE_BODY).
"""
import datetime
import re

from django.contrib.auth import get_user_model
from django.db.models import Count, Q

from crm.models import LeadInteraction
from telephony.models import SALES_ROLES, TelephonyAgent

from ..conf import IST

ADMIN_ROLE = 'SUPER_ADMIN'
REPORT_ROLES = sorted(SALES_ROLES - {ADMIN_ROLE})
MISSED_STATUSES = ['MISSED', 'UNANSWERED', 'missed', 'unanswered']
COUNT_KEYS = ('total', 'outgoing', 'incoming', 'connected', 'not_picked_up', 'missed')

PERSON_LINES = 12
EMPTY_LINE = '-'
# WhatsApp limits a template body to 1024 characters with the values filled in
MAX_MESSAGE_CHARS = 1024
NAME_MAX = 100  # names are cut only when the message would otherwise be too long
NAME_MIN = 4

# The body of the approved Interakt template (README). Used to check the length and for --dry-run; if the
# approved wording changes, change it here too.
TEMPLATE_BODY = (
    'Daily BDE call report - {{1}}\n'
    'Calls from {{2}} to {{3}} IST\n'
    '\n'
    'Team: {{4}}\n'
    '\n'
    + '\n'.join('{{%d}}' % n for n in range(5, 5 + PERSON_LINES))
)
TEMPLATE_VALUES = 4 + PERSON_LINES


def smartflo_sales_calls(start, end):
    """Every Smartflo call row in [start, end) of any author (callers split sales / admin)."""
    return (LeadInteraction.objects
            .filter(interaction_type='CALL', source_name='SMARTFLO', smartflo_call__isnull=False,
                    author__isnull=False, date__gte=start, date__lt=end)
            .exclude(telephony_provider='MOBILE_DUPLICATE'))


AGGREGATES = dict(
    total=Count('id'),
    outgoing=Count('id', filter=Q(call_direction='OUTGOING')),
    incoming=Count('id', filter=Q(call_direction='INCOMING')),
    connected=Count('id', filter=Q(call_status='CONNECTED')),
    not_picked_up=Count('id', filter=Q(call_direction='OUTGOING', call_status__in=MISSED_STATUSES)),
    missed=Count('id', filter=Q(call_direction='INCOMING', call_status__in=MISSED_STATUSES)),
)


def _empty():
    return {k: 0 for k in COUNT_KEYS}


def display_name(user):
    return ' '.join(((user.get_full_name() or '').strip() or user.username).split())


def build_rows(start, end):
    """(rows, totals, admin_calls). Rows: every enabled sales agent (even with 0 calls) plus anyone else with a
    sales role who has calls in the window (e.g. an agent switched off after calling), so the lines always add up
    to the team total. Most calls first, then by name."""
    calls = smartflo_sales_calls(start, end)
    admin_calls = calls.filter(author__role=ADMIN_ROLE).count()
    per_author = {
        r['author_id']: r
        for r in calls.filter(author__role__in=REPORT_ROLES).order_by().values('author_id').annotate(**AGGREGATES)
    }
    enabled = set(TelephonyAgent.objects.filter(is_enabled=True, user__role__in=REPORT_ROLES, user__is_active=True)
                  .values_list('user_id', flat=True))
    user_ids = enabled | set(per_author)
    users = get_user_model().objects.in_bulk(user_ids)

    rows = []
    for uid in user_ids:
        agg = per_author.get(uid) or {}
        row = {k: int(agg.get(k) or 0) for k in COUNT_KEYS}
        row.update({'user_id': uid, 'name': display_name(users[uid]), 'agent_enabled': uid in enabled})
        rows.append(row)
    rows.sort(key=lambda r: (-r['total'], r['name'].lower(), r['user_id']))

    totals = _empty()
    for row in rows:
        for k in totals:
            totals[k] += row[k]
    return rows, totals, admin_calls


# ---- text ------------------------------------------------------------------------------------------------------

def format_time(dt):
    """12-hour IST clock without a leading zero: '5:30 PM'."""
    t = dt.astimezone(IST)
    return f"{t.hour % 12 or 12}:{t.minute:02d} {'AM' if t.hour < 12 else 'PM'}"


def format_date(d):
    return f'{d.day} {d:%b %Y}'


def format_moment(dt):
    """'5:30 PM, 20 Dec'."""
    t = dt.astimezone(IST)
    return f'{format_time(t)}, {t.day} {t:%b}'


def counts_text(c):
    """'412 calls, Connected 236, Not picked 128, Missed 48'."""
    return (f"{c['total']} call{'' if c['total'] == 1 else 's'}, Connected {c['connected']}, "
            f"Not picked {c['not_picked_up']}, Missed {c['missed']}")


def shorten(name, limit):
    """At most `limit` characters; a cut name ends with '.' ('Bharathkumar Reddy', 10 -> 'Bharathku.')."""
    if len(name) <= limit:
        return name
    return name[:max(limit - 1, 1)].rstrip() + '.'


def person_lines(rows, name_limit):
    """Exactly PERSON_LINES lines. More people than lines: the first PERSON_LINES - 1 (most calls first), then
    '+N others: ...' with the rest's combined numbers. Unused lines are '-'."""
    if len(rows) > PERSON_LINES:
        shown, rest = rows[:PERSON_LINES - 1], rows[PERSON_LINES - 1:]
    else:
        shown, rest = rows, []
    lines = [f"{shorten(r['name'], name_limit)}: {counts_text(r)}" for r in shown]
    if rest:
        combined = _empty()
        for r in rest:
            for k in combined:
                combined[k] += r[k]
        lines.append(f'+{len(rest)} others: {counts_text(combined)}')
    return lines + [EMPTY_LINE] * (PERSON_LINES - len(lines))


def clean_value(value):
    """WhatsApp refuses newlines, tabs and long runs of spaces in template values."""
    return ' '.join(str(value).split())


def render(values):
    """The message as the recipient sees it (TEMPLATE_BODY with the values filled in)."""
    return re.sub(r'\{\{(\d+)\}\}', lambda m: values[int(m.group(1)) - 1], TEMPLATE_BODY)


def compose(header, rows):
    """(16 template values, message text, name limit used). Names are shortened only as far as needed to keep the
    message under MAX_MESSAGE_CHARS."""
    values = text = None
    for limit in range(NAME_MAX, NAME_MIN - 1, -1):
        values = [clean_value(v) for v in (*header, *person_lines(rows, limit))]
        text = render(values)
        if len(text) < MAX_MESSAGE_CHARS:
            return values, text, limit
    return values, text, NAME_MIN   # numbers alone too long (not reachable with real counts); Interakt decides


def build_report(report_date, start, end, now):
    """Everything the message and the send log need. JSON-serialisable."""
    rows, totals, admin_calls = build_rows(start, end)
    header = (format_date(report_date), format_moment(start), format_moment(end), counts_text(totals))
    values, text, name_limit = compose(header, rows)
    return {
        'date': report_date.isoformat(),
        'window_start': start.isoformat(),
        'window_end': end.isoformat(),
        'built_at': now.isoformat(),
        'rows': rows,
        'totals': totals,
        'admin_calls': admin_calls,
        'people': len(rows),
        'others': max(len(rows) - (PERSON_LINES - 1), 0) if len(rows) > PERSON_LINES else 0,
        'name_limit': name_limit,
        'values': values,
        'message': text,
    }


def template_params(report):
    """The 16 body values of the template, in order."""
    return list(report['values'])
