"""
The numbers of the daily sales call report. Read-only.

Which calls: crm.LeadInteraction rows written by the Smartflo ledger (telephony/services/ledger.py) and still
linked to their SmartfloCall. telephony_provider alone is not trusted (clients can post any value), and the
phone-app copies (MOBILE_DUPLICATE) are excluded the same way as in CallAnalyticsView. Only authors with a
sales role count; SUPER_ADMIN calls are left out of the rows and the TOTAL and only counted for the footnote.

When: calls that STARTED from 00:00 IST of the report date up to the moment the report is built
(LeadInteraction.date, which the ledger sets to the call's start time).

Columns (same rules as CallAnalyticsView, split so that nothing is counted twice):
  Outgoing / Incoming   call_direction
  Connected             call_status CONNECTED
  Not picked up         OUTGOING and missed (includes AGENT_MISSED: the salesperson did not answer their own leg)
  Missed                INCOMING and missed
  Talk time             Sum(call_duration); missed rows are always 0
For Smartflo rows Connected + Not picked up + Missed = Outgoing + Incoming = Total.
"""
import datetime

from django.contrib.auth import get_user_model
from django.db.models import Count, Q, Sum

from crm.models import LeadInteraction
from telephony.models import SALES_ROLES, TelephonyAgent

from ..conf import IST

ADMIN_ROLE = 'SUPER_ADMIN'
REPORT_ROLES = sorted(SALES_ROLES - {ADMIN_ROLE})
MISSED_STATUSES = ['MISSED', 'UNANSWERED', 'missed', 'unanswered']
COUNT_KEYS = ('total', 'outgoing', 'incoming', 'connected', 'not_picked_up', 'missed')
CORRECTION_KEYS = ('total', 'connected', 'not_picked_up', 'missed')


def day_bounds(report_date):
    start = datetime.datetime.combine(report_date, datetime.time.min, tzinfo=IST)
    return start, start + datetime.timedelta(days=1)


def report_window(report_date, now):
    """(start, end) of the calls in a report built at `now`: today up to now, a past date in full."""
    start, day_end = day_bounds(report_date)
    end = min(now, day_end)
    return start, max(end, start)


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
    talk_seconds=Sum('call_duration'),
)


def _empty():
    return {**{k: 0 for k in COUNT_KEYS}, 'talk_seconds': 0}


def display_name(user):
    return (user.get_full_name() or '').strip() or user.username


def totals_for_day(report_date):
    """Full-day totals (00:00 to 24:00 IST) of the sales rows, for the 'Yesterday final' line."""
    start, end = day_bounds(report_date)
    agg = smartflo_sales_calls(start, end).filter(author__role__in=REPORT_ROLES).aggregate(**AGGREGATES)
    return {k: int(agg[k] or 0) for k in (*COUNT_KEYS, 'talk_seconds')}


def build_rows(start, end):
    """(rows, totals, admin_calls). Rows: every enabled sales agent (even with 0 calls) plus anyone else with a
    sales role who has calls in the window (e.g. an agent disabled later in the day)."""
    calls = smartflo_sales_calls(start, end)
    admin_calls = calls.filter(author__role=ADMIN_ROLE).count()
    per_author = {
        r['author_id']: r
        for r in calls.filter(author__role__in=REPORT_ROLES).order_by().values('author_id').annotate(**AGGREGATES)
    }
    enabled = dict(TelephonyAgent.objects.filter(is_enabled=True, user__role__in=REPORT_ROLES, user__is_active=True)
                   .values_list('user_id', 'is_enabled'))
    user_ids = set(enabled) | set(per_author)
    agent_enabled = dict(TelephonyAgent.objects.filter(user_id__in=user_ids).values_list('user_id', 'is_enabled'))
    users = get_user_model().objects.in_bulk(user_ids)

    rows = []
    for uid in user_ids:
        agg = per_author.get(uid) or {}
        row = _empty()
        row.update({k: int(agg.get(k) or 0) for k in row})
        row.update({'user_id': uid, 'name': display_name(users[uid]),
                    'agent_enabled': bool(agent_enabled.get(uid, False))})
        rows.append(row)
    rows.sort(key=lambda r: (-r['total'], r['name'].lower()))

    totals = _empty()
    for row in rows:
        for k in totals:
            totals[k] += row[k]
    return rows, totals, admin_calls


def format_talk(seconds):
    """3725 -> '1h 02m'; 754 -> '12m 34s'; 0 -> '0m'."""
    seconds = int(seconds or 0)
    hours, rest = divmod(seconds, 3600)
    minutes, secs = divmod(rest, 60)
    if hours:
        return f'{hours}h {minutes:02d}m'
    if minutes or secs:
        return f'{minutes}m {secs:02d}s'
    return '0m'


def format_time(dt):
    """12-hour IST clock without a leading zero: '9:00 PM'."""
    t = dt.astimezone(IST)
    return f"{t.hour % 12 or 12}:{t.minute:02d} {'AM' if t.hour < 12 else 'PM'}"


def format_date(d):
    return f'{d.day} {d:%b %Y}'


def yesterday_correction(report_date):
    """
    {'date', 'total', 'connected', 'not_picked_up', 'missed'} when yesterday's report was accepted (for a real
    recipient) and yesterday's full-day totals now differ from what it showed (late calls, late webhooks or the
    CDR sync); None otherwise.
    """
    from ..models import DailyCallReportSend

    yesterday = report_date - datetime.timedelta(days=1)
    sent = (DailyCallReportSend.objects.filter(report_date=yesterday, is_test=False,
                                               status=DailyCallReportSend.ACCEPTED)
            .order_by('accepted_at', 'id').first())
    if sent is None:
        return None
    shown = (sent.snapshot or {}).get('totals') or {}
    if not shown:
        return None
    final = totals_for_day(yesterday)
    if all(int(shown.get(k) or 0) == final[k] for k in CORRECTION_KEYS):
        return None
    return {'date': yesterday.isoformat(), **{k: final[k] for k in CORRECTION_KEYS}}


def build_report(report_date, now):
    """Everything the image, the template and the send log need. JSON-serialisable."""
    start, end = report_window(report_date, now)
    rows, totals, admin_calls = build_rows(start, end)
    return {
        'date': report_date.isoformat(),
        'date_label': format_date(report_date),
        'window_start': start.isoformat(),
        'up_to': end.isoformat(),
        'up_to_label': format_time(end) if end < day_bounds(report_date)[1] else '11:59 PM',
        'built_at': now.isoformat(),
        'rows': rows,
        'totals': totals,
        'admin_calls': admin_calls,
        'yesterday_final': yesterday_correction(report_date),
    }


def template_params(report):
    """The 7 body variables of the daily_sales_call_report template, in order:
    date, up-to time, total, connected, not picked up, missed, talk time."""
    t = report['totals']
    return [report['date_label'], report['up_to_label'], str(t['total']), str(t['connected']),
            str(t['not_picked_up']), str(t['missed']), format_talk(t['talk_seconds'])]
