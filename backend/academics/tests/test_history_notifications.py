from datetime import timedelta

from django.core.files.uploadedfile import SimpleUploadedFile
from django.utils import timezone

from academics.models import AcademicTask, AcademicTaskAttachment, AcademicTaskHistory
from notifications.models import DeviceToken, Notification

from .base import AcademicTaskTestBase, task_url
from .test_attachments import PDF_BYTES

H = AcademicTaskHistory


class HistoryTests(AcademicTaskTestBase):
    def actions(self, task):
        return list(task.history.values_list('action', flat=True))

    def test_every_action_writes_history(self):
        res = self.create_via_api(self.coord, [self.teacher])
        task = AcademicTask.objects.get(pk=res.json()['tasks'][0]['id'])
        coord, teacher = self.api(self.coord), self.api(self.teacher)

        coord.patch(task_url(task.pk), {'title': 'Edited', 'priority': 'HIGH'}, format='json')
        coord.patch(task_url(task.pk), {'due_date': (timezone.now() + timedelta(days=2)).isoformat()},
                    format='json')
        coord.patch(task_url(task.pk), {'assigned_to': self.mentor.pk}, format='json')
        mentor = self.api(self.mentor)
        mentor.post(task_url(task.pk, 'status/'), {'status': 'IN_PROGRESS'}, format='json')
        mentor.post(task_url(task.pk, 'attachments/'),
                    {'files': [SimpleUploadedFile('a.pdf', PDF_BYTES, content_type='application/pdf')]},
                    format='multipart')
        att = AcademicTaskAttachment.objects.get(task=task)
        mentor.delete(task_url(task.pk, f'attachments/{att.pk}/'))
        coord.delete(task_url(task.pk))

        self.assertEqual(self.actions(task), [
            H.ACTION_CREATED, H.ACTION_UPDATED, H.ACTION_DUE_DATE_CHANGED, H.ACTION_REASSIGNED,
            H.ACTION_STATUS_CHANGED, H.ACTION_ATTACHMENT_ADDED, H.ACTION_ATTACHMENT_REMOVED, H.ACTION_DELETED,
        ])
        edited = task.history.get(action=H.ACTION_UPDATED)
        self.assertEqual(edited.old_values, {'title': 'Prepare syllabus', 'priority': 'MEDIUM'})
        self.assertEqual(edited.new_values, {'title': 'Edited', 'priority': 'HIGH'})
        self.assertEqual(edited.actor, self.coord)
        reassigned = task.history.get(action=H.ACTION_REASSIGNED)
        self.assertEqual((reassigned.old_values, reassigned.new_values),
                         ({'assigned_to': self.teacher.pk}, {'assigned_to': self.mentor.pk}))
        self.assertEqual(teacher.get(task_url(task.pk, 'history/')).status_code, 404)  # reassigned + deleted

    def test_history_endpoint_scoped(self):
        task = self.make_task(self.teacher, self.coord)
        self.assertEqual(self.api(self.teacher).get(task_url(task.pk, 'history/')).status_code, 200)
        self.assertEqual(self.api(self.mentor).get(task_url(task.pk, 'history/')).status_code, 404)

    def test_noop_patch_writes_no_history(self):
        task = self.make_task(self.teacher, self.coord, title='Same')
        self.api(self.coord).patch(task_url(task.pk), {'title': 'Same'}, format='json')
        self.assertFalse(task.history.exists())


class NotificationTests(AcademicTaskTestBase):
    def notes(self, user):
        return Notification.objects.filter(user=user, notification_type='TASK')

    def test_assign_notifies_each_assignee_not_creator(self):
        res = self.create_via_api(self.coord, [self.teacher, self.mentor])
        ids = {t['id'] for t in res.json()['tasks']}
        self.assertEqual(self.notes(self.teacher).count(), 1)
        self.assertEqual(self.notes(self.mentor).count(), 1)
        self.assertEqual(self.notes(self.coord).count(), 0)
        n = self.notes(self.teacher).get()
        self.assertTrue(n.target_url.startswith('/academic-tasks/'))
        self.assertIn(int(n.target_url.rsplit('/', 1)[1]), ids)

    def test_reassign_notifies_new_assignee(self):
        task = self.make_task(self.teacher, self.coord)
        self.api(self.coord).patch(task_url(task.pk), {'assigned_to': self.mentor.pk}, format='json')
        self.assertEqual(self.notes(self.mentor).count(), 1)
        self.assertIn('reassigned', self.notes(self.mentor).get().title.lower())

    def test_done_notifies_creator(self):
        task = self.make_task(self.teacher, self.coord)
        self.api(self.teacher).post(task_url(task.pk, 'status/'), {'status': 'DONE'}, format='json')
        self.assertEqual(self.notes(self.coord).count(), 1)
        self.assertEqual(self.notes(self.teacher).count(), 0)

    def test_comment_notifies_other_party(self):
        task = self.make_task(self.teacher, self.coord)
        self.api(self.teacher).post(task_url(task.pk, 'comments/'), {'content': 'Question'}, format='json')
        self.assertEqual(self.notes(self.coord).count(), 1)
        self.assertEqual(self.notes(self.teacher).count(), 0)
        self.api(self.coord).post(task_url(task.pk, 'comments/'), {'content': 'Answer'}, format='json')
        self.assertEqual(self.notes(self.teacher).count(), 1)
        # a manager above both reaches assignee and creator
        self.api(self.head).post(task_url(task.pk, 'comments/'), {'content': 'FYI'}, format='json')
        self.assertEqual(self.notes(self.teacher).count(), 2)
        self.assertEqual(self.notes(self.coord).count(), 2)
        self.assertEqual(self.notes(self.head).count(), 0)

    def test_empty_comment_rejected(self):
        task = self.make_task(self.teacher, self.coord)
        res = self.api(self.teacher).post(task_url(task.pk, 'comments/'), {'content': '   '}, format='json')
        self.assertEqual(res.status_code, 400)

    def test_push_sent_after_commit_to_registered_device(self):
        DeviceToken.objects.create(user=self.teacher, token='ExponentPushToken[teacher-device]')
        with self.captureOnCommitCallbacks(execute=True):
            self.create_via_api(self.coord, [self.teacher])
        self.push_mock.assert_called_once()
        messages = self.push_mock.call_args[0][0]
        self.assertEqual([m['to'] for m in messages], ['ExponentPushToken[teacher-device]'])
        self.assertEqual(messages[0]['data']['type'], 'ACADEMIC_TASK')

    def test_no_signal_side_effects_on_direct_model_save(self):
        # Notifications come from the API only (no post_save receiver)
        self.make_task(self.teacher, self.coord)
        self.assertEqual(self.notes(self.teacher).count(), 0)
