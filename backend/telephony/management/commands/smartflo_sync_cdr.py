"""
Smartflo call-records safety net (run every 15 minutes by deploy/systemd/minicrm-smartflo-sync.timer).

    python manage.py smartflo_sync_cdr                 # last 120 minutes + pending recordings
    python manage.py smartflo_sync_cdr --minutes 1440  # backfill a day
    python manage.py smartflo_sync_cdr --dry-run       # fetch and print, write nothing

Overlapping runs are prevented by `flock -n` in the systemd unit (same as minicrm-google-sync).
Does nothing unless SMARTFLO_ENABLED is true.
"""
from django.conf import settings
from django.core.management.base import BaseCommand, CommandError

from telephony.client import SmartfloError
from telephony.services import cdr


class Command(BaseCommand):
    help = 'Fetch Smartflo call records for a recent window, fill missed calls/durations and download recordings.'

    def add_arguments(self, parser):
        parser.add_argument('--minutes', type=int, default=120, help='Look-back window for call records (default 120)')
        parser.add_argument('--recording-days', type=int, default=2,
                            help='Download missing recordings of calls from the last N days (default 2)')
        parser.add_argument('--max-downloads', type=int, default=50, help='Recording downloads per run (default 50)')
        parser.add_argument('--dry-run', action='store_true', help='Fetch and print the mapped records; write nothing')

    def handle(self, *args, **options):
        if not getattr(settings, 'SMARTFLO_ENABLED', False):
            self.stdout.write('SMARTFLO_ENABLED is off; nothing to do.')
            return
        if options['minutes'] <= 0 or options['minutes'] > 7 * 24 * 60:
            raise CommandError('--minutes must be between 1 and 10080 (7 days).')
        try:
            summary = cdr.run(minutes=options['minutes'], recording_days=options['recording_days'],
                              max_downloads=options['max_downloads'], dry_run=options['dry_run'],
                              log=self.stdout.write)
        except SmartfloError as exc:
            raise CommandError(f'Smartflo call records request failed ({exc.kind}): {exc.message}')
        self.stdout.write(self.style.SUCCESS(f'Smartflo CDR sync done: {summary}'))
