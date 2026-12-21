"""
Daily sales call report to the CEO on WhatsApp (run every 5 minutes by
deploy/systemd/minicrm-daily-call-report.timer; sends once a day between CALL_REPORT_SEND_TIME and
CALL_REPORT_CUTOFF_TIME, IST).

    python manage.py send_daily_call_report                      # scheduled run (does nothing outside the window)
    python manage.py send_daily_call_report --dry-run            # print + write PNG locally; no Interakt, no S3,
                                                                 # no database writes, no keys needed
    python manage.py send_daily_call_report --dry-run --out /tmp/r.png --date 2026-12-20
    python manage.py send_daily_call_report --test               # real send to CALL_REPORT_TEST_RECIPIENTS
    python manage.py send_daily_call_report --test --to +919876543210
    python manage.py send_daily_call_report --date 2026-12-20    # send a past day not accepted yet
    python manage.py send_daily_call_report --date 2026-12-20 --force   # resend even if already accepted

Sent through Interakt (WhatsApp template, image header = a 24-hour pre-signed link to a private S3 object).
"Accepted" in the send log means Interakt queued the message; it is not a delivery receipt.
The Interakt API key and the signed image link are never printed or logged.
"""
import datetime

from django.core.management.base import BaseCommand, CommandError
from django.utils import timezone

from call_reports import conf
from call_reports.services import alerts, daily_calls, report_image, runner


class Command(BaseCommand):
    help = 'Send the daily sales call report (image table + totals) to the CEO on WhatsApp.'

    def add_arguments(self, parser):
        parser.add_argument('--dry-run', action='store_true',
                            help='Build the report, print it and write the PNG. Sends nothing, writes nothing to '
                                 'the database, uploads nothing, needs no Interakt or AWS keys.')
        parser.add_argument('--out', help='PNG path for --dry-run (default: ./daily_call_report_<date>.png)')
        parser.add_argument('--test', action='store_true',
                            help='Real send to the test number(s) only (works with the feature switched off).')
        parser.add_argument('--to', action='append', default=[],
                            help='With --test: number to send to (E.164). Repeat for more.')
        parser.add_argument('--date', help='Report date YYYY-MM-DD (IST). Default: today.')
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
            return self.dry_run(cfg, report_date, opts['out'])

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

    def dry_run(self, cfg, report_date, out):
        now = timezone.now()
        local = runner.now_ist(now)
        report_date = report_date or local.date()
        report = daily_calls.build_report(report_date, now)
        png = report_image.render_png(report, font_path=cfg.font_path)
        path = out or f'daily_call_report_{report_date}.png'
        with open(path, 'wb') as fh:
            fh.write(png)

        w = self.stdout.write
        w(f"[dry-run] Sales calls {report['date_label']}, 12:00 AM - {report['up_to_label']} IST")
        w(f"{'Name':<28}{'Out':>6}{'In':>6}{'Conn':>6}{'NotPU':>7}{'Missed':>8}{'Talk':>10}")
        for r in [*report['rows'], {**report['totals'], 'name': 'TOTAL', 'agent_enabled': True}]:
            name = r['name'] + ('' if r.get('agent_enabled', True) else ' *')
            w(f"{name[:27]:<28}{r['outgoing']:>6}{r['incoming']:>6}{r['connected']:>6}{r['not_picked_up']:>7}"
              f"{r['missed']:>8}{daily_calls.format_talk(r['talk_seconds']):>10}")
        for _, line in report_image.footer_lines(report):
            w(line)
        w(f'Template {cfg.template_name} ({cfg.template_lang}) body: {daily_calls.template_params(report)}')
        w(f"PNG written: {path} ({len(png)} bytes)")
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
        w(f"Interakt + S3 configured: {'yes' if cfg.whatsapp_configured else 'no'}; window "
          f"{cfg.send_time:%H:%M}-{cfg.cutoff_time:%H:%M} IST; a scheduled run now would "
          f"{'try to send' if ok else 'do nothing (' + reason + ')'}")
