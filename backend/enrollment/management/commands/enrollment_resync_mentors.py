"""
Re-point early-stage enrollment workflows (AWAITING_MENTOR / PENDING_MENTOR) at each student's current batch
primary mentor. For changes made outside the app's code paths (scripts using queryset.update, shell, SQL).
Dry run by default; --apply to write (each newly responsible mentor gets one message).
"""
from django.core.management.base import BaseCommand

from enrollment.models import EnrollmentWorkflow as W
from enrollment.services import current_mentor, early_workflow_ids, get_settings, is_enabled, resync_many


class Command(BaseCommand):
    help = 'Re-point early-stage enrollment workflows at the current batch primary mentor (dry run by default).'

    def add_arguments(self, parser):
        parser.add_argument('--apply', action='store_true', help='Write the changes (default: dry run).')

    def handle(self, *args, **options):
        if not is_enabled(get_settings()):
            self.stdout.write('Enrollment workflow is off (no go-live time); nothing to do.')
            return
        ids = early_workflow_ids()
        stale = []
        for wf in W.objects.filter(pk__in=ids).select_related('student__batch__primary_mentor'):
            mentor = current_mentor(wf.student)
            if (mentor.pk if mentor else None) != wf.mentor_id:
                stale.append(wf.pk)
        self.stdout.write(f'{len(ids)} early-stage workflow(s), {len(stale)} with a changed mentor.')
        if not options['apply']:
            self.stdout.write('Dry run: nothing changed. Use --apply to update.')
            return
        sent = resync_many(stale)
        self.stdout.write(f'Updated {len(stale)} workflow(s); notified {len(sent)} mentor(s).')
