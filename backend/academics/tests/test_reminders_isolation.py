from datetime import timedelta
from io import StringIO

from django.core.management import call_command
from django.utils import timezone

from academics.models import AcademicTask
from crm.models import Task as CrmTask
from notifications.models import DeviceToken, Notification

from .base import AcademicTaskTestBase, task_url


def run(cmd, *args):
    out = StringIO()
    call_command(cmd, *args, stdout=out)
    return out.getvalue()


class ReminderCommandTests(AcademicTaskTestBase):
    def setUp(self):
        super().setUp()
        now = timezone.now()
        self.overdue = self.make_task(self.teacher, self.coord, due_date=now - timedelta(days=3))
        self.soon = self.make_task(self.teacher, self.coord, due_date=now + timedelta(hours=5),
                                   status='IN_PROGRESS')
        self.later = self.make_task(self.mentor, self.coord, due_date=now + timedelta(days=3))
        self.no_due = self.make_task(self.mentor, self.coord)
        self.done = self.make_task(self.teacher, self.coord, due_date=now - timedelta(hours=1), status='DONE')
        self.cancelled = self.make_task(self.teacher, self.coord, due_date=now, status='CANCELLED')
        self.deleted = self.make_task(self.teacher, self.coord, due_date=now, is_deleted=True)
        DeviceToken.objects.create(user=self.teacher, token='ExponentPushToken[t1]')

    def reminded(self):
        return set(AcademicTask.objects.filter(reminder_sent_at__isnull=False).values_list('pk', flat=True))

    def test_dry_run_changes_nothing(self):
        out = run('send_academic_task_reminders', '--dry-run')
        self.assertIn(f'academic_task={self.overdue.pk}', out)
        self.assertIn(f'academic_task={self.soon.pk}', out)
        self.assertNotIn(f'academic_task={self.later.pk}', out)
        self.assertEqual(self.reminded(), set())
        self.push_mock.assert_not_called()

    def test_only_due_or_overdue_active_tasks_once(self):
        run('send_academic_task_reminders')
        self.assertEqual(self.reminded(), {self.overdue.pk, self.soon.pk})
        self.assertEqual(Notification.objects.filter(user=self.teacher, notification_type='TASK').count(), 2)
        self.assertEqual(self.push_mock.call_count, 1)
        self.assertEqual(len(self.push_mock.call_args[0][0]), 2)

        run('send_academic_task_reminders')  # second run: nothing new
        self.assertEqual(Notification.objects.filter(user=self.teacher, notification_type='TASK').count(), 2)
        self.assertEqual(self.push_mock.call_count, 1)

    def test_due_date_change_rearms_reminder(self):
        run('send_academic_task_reminders')
        self.overdue.refresh_from_db()
        self.assertIsNotNone(self.overdue.reminder_sent_at)
        res = self.api(self.coord).patch(task_url(self.overdue.pk),
                                         {'due_date': (timezone.now() + timedelta(hours=2)).isoformat()},
                                         format='json')
        self.assertEqual(res.status_code, 200, res.content)
        self.overdue.refresh_from_db()
        self.assertIsNone(self.overdue.reminder_sent_at)
        run('send_academic_task_reminders')
        self.overdue.refresh_from_db()
        self.assertIsNotNone(self.overdue.reminder_sent_at)

    def test_edit_without_due_change_keeps_reminder(self):
        run('send_academic_task_reminders')
        self.api(self.coord).patch(task_url(self.overdue.pk), {'title': 'renamed'}, format='json')
        self.overdue.refresh_from_db()
        self.assertIsNotNone(self.overdue.reminder_sent_at)

    def test_crm_reminder_command_ignores_academic_tasks(self):
        out = run('send_task_reminders', '--dry-run', '--skip-mentor-digest')
        self.assertIn('0 task(s) due', out)
        self.assertNotIn('academic', out.lower())
        run('send_task_reminders', '--skip-mentor-digest')
        self.assertEqual(self.reminded(), set())


class IsolationFromCrmAndHrmsTests(AcademicTaskTestBase):
    def setUp(self):
        super().setUp()
        self.task = self.make_task(self.teacher, self.coord, title='ACADEMIC-ONLY-TASK',
                                   due_date=timezone.now() - timedelta(minutes=5))

    def test_not_in_crm_tasks_api(self):
        for user in (self.admin, self.superadmin, self.teacher):
            res = self.api(user).get('/api/crm/tasks/', {'page_size': 500})
            self.assertEqual(res.status_code, 200, res.content)
            self.assertNotIn('ACADEMIC-ONLY-TASK', res.content.decode())
        self.assertEqual(CrmTask.objects.count(), 0)

    def test_not_in_hrms_tasks_api(self):
        for user in (self.superadmin, self.teacher, self.coord):
            res = self.api(user).get('/api/hrms/tasks/', {'page_size': 500})
            self.assertEqual(res.status_code, 200, res.content)
            self.assertNotIn('ACADEMIC-ONLY-TASK', res.content.decode())

    def test_crm_task_reminder_dry_run_does_not_list_it(self):
        out = run('send_task_reminders', '--dry-run', '--skip-mentor-digest')
        self.assertNotIn('ACADEMIC-ONLY-TASK', out)
        self.assertIn('0 task(s) due', out)
