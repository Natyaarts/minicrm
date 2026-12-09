"""
Mark existing phone-app copies of Smartflo calls as MOBILE_DUPLICATE, using the same rules as
telephony/guards.py (rule 1: a Smartflo number; rule 2: match_phone_row - same, truncated or no number).

Dry run by default: nothing is written unless --apply is given. Never deletes anything, never touches
SMARTFLO rows, and only looks at INCOMING phone-app (MOBILE_APP / empty provider) CALL rows of enabled
Smartflo sales agents (mentors and other users are skipped).

    python manage.py smartflo_mark_phone_duplicates                      # dry run, last 30 days
    python manage.py smartflo_mark_phone_duplicates --since 2026-12-01 --agent thenmozhi
    python manage.py smartflo_mark_phone_duplicates --since 2026-12-01 --apply
"""
import datetime

from django.conf import settings
from django.contrib.auth import get_user_model
from django.core.management.base import BaseCommand, CommandError
from django.db.models import Q
from django.utils import timezone
from django.utils.dateparse import parse_date, parse_datetime

from telephony.access import enabled_agent_for
from telephony.guards import MOBILE_DUPLICATE, MOBILE_PROVIDERS, match_phone_row
from telephony.models import TelephonyAgent
from telephony.phone import same_number


class Command(BaseCommand):
    help = 'Mark phone-app copies of Smartflo calls as MOBILE_DUPLICATE (dry run unless --apply).'

    def add_arguments(self, parser):
        parser.add_argument('--since', help='Only rows saved on/after this date or datetime (default: 30 days ago)')
        parser.add_argument('--agent', help='Only this salesperson (username or user id)')
        parser.add_argument('--apply', action='store_true', help='Write the changes (default: dry run)')
        parser.add_argument('--dry-run', action='store_true', help='Do not write anything (the default)')

    def handle(self, *args, **opts):
        from crm.models import LeadInteraction

        if not getattr(settings, 'SMARTFLO_ENABLED', False):
            raise CommandError('SMARTFLO_ENABLED is off: nothing to do.')
        apply = bool(opts['apply']) and not opts['dry_run']
        since = self._parse_since(opts.get('since'))

        rows = (LeadInteraction.objects
                .filter(interaction_type='CALL', call_direction='INCOMING', date__gte=since)
                .filter(Q(telephony_provider__in=MOBILE_PROVIDERS) | Q(telephony_provider__isnull=True))
                .select_related('author')
                .order_by('date', 'pk'))
        if opts.get('agent'):
            rows = rows.filter(author=self._parse_agent(opts['agent']))

        dids = [d for d in TelephonyAgent.objects.values_list('did_number', flat=True) if d]
        mode = 'APPLY' if apply else 'DRY-RUN'
        self.stdout.write(f'[{mode}] INCOMING phone-app call rows saved since {since:%Y-%m-%d %H:%M %Z}'
                          + (f', agent {opts["agent"]}' if opts.get('agent') else ''))
        agent_ok = {}
        checked = changed = 0
        for row in rows.iterator():
            if row.author_id not in agent_ok:
                agent_ok[row.author_id] = enabled_agent_for(row.author) is not None
            if not agent_ok[row.author_id]:
                continue
            checked += 1
            numbers = [row.customer_number, row.caller_number]
            reason, call = '', None
            if any(same_number(d, n) for d in dids for n in numbers if n):
                reason = 'Smartflo number (DID)'
            else:
                call, reason = match_phone_row(row.author, numbers, start=row.start_time, saved_at=row.date,
                                               duration=row.call_duration)
            if not reason:
                continue
            changed += 1
            when = timezone.localtime(row.start_time or row.date)
            smartflo = (f' | Smartflo call #{call.pk} {call.status} {call.customer_number_e164}'
                        f' interaction #{call.interaction_id or "-"}') if call is not None else ''
            self.stdout.write(
                f'[{mode}] #{row.pk} {when:%Y-%m-%d %H:%M:%S} {row.author.username} {row.call_status or "-"} '
                f'{row.call_duration or 0}s number={row.customer_number or row.caller_number or "(empty)"!s} '
                f'{row.telephony_provider or "(none)"} -> {MOBILE_DUPLICATE} | {reason}{smartflo}')
            if apply:
                LeadInteraction.objects.filter(pk=row.pk).update(telephony_provider=MOBILE_DUPLICATE)

        verb = 'marked' if apply else 'would be marked'
        self.stdout.write(f'[{mode}] {checked} row(s) checked, {changed} {verb} {MOBILE_DUPLICATE}.')
        if not apply and changed:
            self.stdout.write('Dry run only: re-run with --apply to write these changes.')

    def _parse_since(self, value):
        if not value:
            return timezone.now() - datetime.timedelta(days=30)
        dt = parse_datetime(value)
        if dt is None:
            d = parse_date(value)
            if d is None:
                raise CommandError(f'--since: not a date or datetime: {value!r}')
            dt = datetime.datetime.combine(d, datetime.time.min)
        if timezone.is_naive(dt):
            dt = timezone.make_aware(dt, timezone.get_current_timezone())
        return dt

    def _parse_agent(self, value):
        User = get_user_model()
        user = User.objects.filter(username=value).first()
        if user is None and str(value).isdigit():
            user = User.objects.filter(pk=int(value)).first()
        if user is None:
            raise CommandError(f'--agent: no user {value!r}')
        return user
