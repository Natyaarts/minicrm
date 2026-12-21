"""
Daily BDE call report to the CEO on WhatsApp, text only (run every 5 minutes by
deploy/systemd/minicrm-daily-call-report.timer; sends once a day between CALL_REPORT_SEND_TIME (17:35) and
CALL_REPORT_CUTOFF_TIME (21:00), IST). The report for date D covers calls started from D-1 17:30 IST up to, not
including, D 17:30 IST (CALL_REPORT_WINDOW_END), whenever it is sent.

    python manage.py send_daily_call_report                      # scheduled run (does nothing outside the window)
    python manage.py send_daily_call_report --dry-run            # print the exact message; sends nothing, writes
                                                                 # nothing, needs no Interakt key
    python manage.py send_daily_call_report --dry-run --date 2026-12-20
    python manage.py send_daily_call_report --test               # real send to CALL_REPORT_TEST_RECIPIENTS
    python manage.py send_daily_call_report --test --to +919876543210
    python manage.py send_daily_call_report --date 2026-12-20    # send the window ending 20 Dec 17:30, if not
                                                                 # accepted yet
    python manage.py send_daily_call_report --date 2026-12-20 --force   # resend even if already accepted

Without --date: the last window that has ended (today's after 17:30 IST, else yesterday's).
Sent through Interakt (WhatsApp template, 16 text values, no header). "Accepted" in the send log means Interakt
queued the message; it is not a delivery receipt. The Interakt API key is never printed or logged.
"""
import datetime

from django.core.management.base import BaseCommand, CommandError
from django.utils import timezone

from call_reports import conf
from call_reports.services import alerts, daily_calls, runner


class Command(BaseCommand):
    help = 'Send the daily BDE call report (text: team total + one line per salesperson) to the CEO on WhatsApp.'

    def add_arguments(self, parser):
        parser.add_argument('--dry-run', action='store_true',
                            help='Build the report and print the exact message. Sends nothing, writes nothing to '
                                 'the database, needs no Interakt key.')
        parser.add_argument('--test', action='store_true',
                            help='Real send to the test number(s) only (works with the feature switched off).')
        parser.add_argument('--to', action='append', default=[],
                            help='With --test: number to send to (E.164). Repeat for more.')
        parser.add_argument('--date', help='Report date YYYY-MM-DD (IST): the window ending that day at 17:30. Default: the last ended window.')
        parser.add_argument('--force', action='store_true',
                            help='Send now even outside the window, and resend even if already accepted.')

    def handle(self, *args, **opts):
        try:
            cfg = conf.load()
        except conf.ConfigError as exc:
            if not (opts['dry_run'] or opts['test'] or opts['date'] or opts['force']):
                # The timer run: nobody is watching its output, so tell the admins (same alert at most once per
                # 12 hours), then fail the run. Error texts never contain keys; phone numbers are masked.
                alerts.notify_admins('settings error',
                                     f'{exc} Nothing is sent until the .env setting is fixed (no restart needed).')
            raise CommandError(str(exc))
        report_date = None
        if opts['date']:
            try:
                report_date = datetime.date.fromisoformat(opts['date'])
            except ValueError:
                raise CommandError('--date must be YYYY-MM-DD.')
        if opts['to'] and not opts['test']:
            raise CommandError('--to only works with --test (real recipients come from CALL_REPORT_RECIPIENTS).')
        if opts['test'] and opts['force']:
            raise CommandError('--force is for the real report; --test always sends.')
        if opts['dry_run'] and (opts['test'] or opts['force']):
            raise CommandError('--dry-run cannot be combined with --test or --force.')

        if opts['dry_run']:
            return self.dry_run(cfg, report_date)

        if opts['test']:
            try:
                recipients = (conf.parse_indian_numbers(','.join(opts['to']), '--to') if opts['to']
                              else cfg.test_recipients)
            except conf.ConfigError as exc:
                raise CommandError(str(exc))
            if not recipients:
                raise CommandError('No test number: pass --to +91... or set CALL_REPORT_TEST_RECIPIENTS.')
            outcome = runner.run_test(cfg, recipients, report_date=report_date, write=self.stdout.write)
        else:
            outcome = runner.run_scheduled(cfg, report_date=report_date, force=opts['force'], write=self.stdout.write)
        self.stdout.write(outcome)

    def dry_run(self, cfg, report_date):
        now = timezone.now()
        local = runner.now_ist(now)
        report_date = report_date or cfg.latest_report_date(local)
        start, end = cfg.window(report_date)
        report = runner.build(cfg, report_date, now)

        w = self.stdout.write
        w(f'[dry-run] report {report_date}: calls started {start:%Y-%m-%d %H:%M} IST up to, not including, '
          f'{end:%Y-%m-%d %H:%M} IST')
        if end > now:
            w('NOTE: this window has not ended yet; the numbers are so far.')
        w(f"{'Name':<28}{'Calls':>6}{'Out':>6}{'In':>6}{'Conn':>6}{'NotPick':>8}{'Missed':>7}")
        for r in [*report['rows'], {**report['totals'], 'name': 'TEAM TOTAL', 'agent_enabled': True}]:
            name = r['name'] + ('' if r.get('agent_enabled', True) else ' (agent off)')
            w(f"{name[:27]:<28}{r['total']:>6}{r['outgoing']:>6}{r['incoming']:>6}{r['connected']:>6}"
              f"{r['not_picked_up']:>8}{r['missed']:>7}")
        if report['admin_calls']:
            w(f"Not counted: {report['admin_calls']} SUPER_ADMIN call(s).")
        if report['others']:
            w(f"WARNING: {report['people']} people, {daily_calls.PERSON_LINES} lines: the last line combines "
              f"{report['others']} people (a scheduled run alerts the alert users).")
        w(f"Template {cfg.template_name} ({cfg.template_lang}), {len(report['values'])} body values:")
        for n, value in enumerate(report['values'], 1):
            w(f'  {{{{{n}}}}} {value}')
        w(f"----- exact message ({len(report['message'])} characters, limit {daily_calls.MAX_MESSAGE_CHARS}"
          f"{'' if report['name_limit'] >= daily_calls.NAME_MAX else ', names shortened to ' + str(report['name_limit'])}) -----")
        w(report['message'])
        w('----- end of message -----')
        ok, reason = cfg.in_window(local)
        w(f"Feature: {'ON' if cfg.enabled else 'OFF'}; recipients: "
          f"{', '.join(conf.mask_number(n) for n in cfg.recipients) or '(none)'}; test: "
          f"{', '.join(conf.mask_number(n) for n in cfg.test_recipients) or '(none)'}")
        users, unmatched = alerts.resolve_alert_users()
        w(f"Alerts (bell + push) go to: {', '.join(u.username for u in users) or 'NOBODY'}")
        if not alerts.alert_usernames():
            w(f'WARNING: {alerts.SETTING} is empty: no one will be told when the report fails.')
        elif not users:
            w(f'WARNING: no username in {alerts.SETTING} matches an active CRM user: no one will be told when the '
              'report fails.')
        if unmatched:
            w(f"WARNING: {alerts.SETTING}: no active CRM user named {', '.join(unmatched)}")
        w(f"Interakt configured: {'yes' if cfg.whatsapp_configured else 'no'}; send window "
          f"{cfg.send_time:%H:%M}-{cfg.cutoff_time:%H:%M} IST; a scheduled run now would "
          f"{'try to send' if ok else 'do nothing (' + reason + ')'}")
