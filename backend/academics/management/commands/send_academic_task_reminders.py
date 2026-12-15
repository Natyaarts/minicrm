"""
Send one "Academic task due" push per Academic Task that is due within the next 24 hours or already overdue.

Independent of crm send_task_reminders (which only reads crm.Task). Meant to run hourly
(deploy/systemd/minicrm-academic-task-reminders.timer). Safe to run concurrently: each task is claimed with a
conditional UPDATE of reminder_sent_at before anything is sent, so a task is reminded at most once per due date
(AcademicTask.save() clears reminder_sent_at when due_date or the assignee changes).

    python manage.py send_academic_task_reminders            # send
    python manage.py send_academic_task_reminders --dry-run  # list what would be sent, change nothing
"""
import logging
from datetime import timedelta

from django.core.management.base import BaseCommand
from django.utils import timezone

from academics.models import AcademicTask
from academics.notify import NOTIFICATION_TYPE, _push_tokens_for, build_push_messages, send_pushes, task_url
from notifications.models import Notification

logger = logging.getLogger(__name__)

DEFAULT_WINDOW_HOURS = 24
DEFAULT_LIMIT = 500


def due_tasks(now, window_hours=DEFAULT_WINDOW_HOURS):
    """Open / in-progress, not deleted, due by now + window (overdue included), not reminded yet."""
    return (
        AcademicTask.objects.filter(
            is_deleted=False,
            status__in=AcademicTask.ACTIVE_STATUSES,
            reminder_sent_at__isnull=True,
            due_date__isnull=False,
            due_date__lte=now + timedelta(hours=window_hours),
        )
        .select_related('assigned_to', 'assigned_by')
        .order_by('due_date', 'pk')
    )


def claim_task(task_id, now):
    """Atomically mark a task as reminded. True only for the caller that actually claimed it."""
    return AcademicTask.objects.filter(pk=task_id, reminder_sent_at__isnull=True).update(reminder_sent_at=now) == 1


def reminder_content(task, now):
    if task.due_date <= now:
        return 'Academic task overdue', f"{task.title} was due {timezone.localtime(task.due_date):%d %b %Y %H:%M}"
    return 'Academic task due soon', f"{task.title} is due {timezone.localtime(task.due_date):%d %b %Y %H:%M}"


class Command(BaseCommand):
    help = 'Send one push per Academic Task due within the next 24 hours or overdue (once per due date).'

    def add_arguments(self, parser):
        parser.add_argument('--dry-run', action='store_true', help='List what would be sent; change nothing.')
        parser.add_argument('--window-hours', type=int, default=DEFAULT_WINDOW_HOURS,
                            help='Remind tasks due within this many hours (default 24).')
        parser.add_argument('--limit', type=int, default=DEFAULT_LIMIT, help='Maximum tasks per run (default 500).')

    def handle(self, *args, **options):
        dry_run = options['dry_run']
        now = timezone.now()
        tasks = list(due_tasks(now, options['window_hours'])[:options['limit']])

        messages = []
        claimed = skipped_inactive = skipped_no_device = 0
        for task in tasks:
            recipient = task.assigned_to
            title, body = reminder_content(task, now)
            active = recipient is not None and recipient.is_active
            tokens = _push_tokens_for(recipient) if active else []

            if dry_run:
                self.stdout.write(
                    f"[dry-run] academic_task={task.pk} due={task.due_date.isoformat()} "
                    f"to={recipient.username if recipient else '-'} devices={len(tokens)} title={title!r}"
                )
                continue

            if not claim_task(task.pk, now):
                continue
            claimed += 1
            if not active:
                skipped_inactive += 1
                continue
            Notification.objects.create(user=recipient, title=title, message=body,
                                        notification_type=NOTIFICATION_TYPE, target_url=task_url(task))
            if not tokens:
                skipped_no_device += 1
                continue
            messages.extend(build_push_messages(task, tokens, title, body, 'due'))

        if dry_run:
            self.stdout.write(f"[dry-run] {len(tasks)} academic task(s) due; nothing was sent or changed.")
            return

        summary = send_pushes(messages)
        line = (f"due={len(tasks)} claimed={claimed} inactive={skipped_inactive} no_device={skipped_no_device} "
                f"pushed={summary['sent']} push_errors={summary['errors']} deactivated_tokens={summary['deactivated']}")
        if tasks or options.get('verbosity', 1) >= 2:
            if tasks:
                logger.info('send_academic_task_reminders: %s', line)
            self.stdout.write(line)
