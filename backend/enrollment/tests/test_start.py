"""When the workflow starts (and when it must not)."""
import datetime
from unittest import mock

from django.utils import timezone

from core.models import Student
from enrollment import context
from enrollment.models import EnrollmentWorkflow as W, EnrollmentWorkflowHistory as H

from .base import EnrollmentTestBase

NEW_STUDENT = 'New student enrolled'


class StartTests(EnrollmentTestBase):
    def test_staff_conversion_starts_pending_mentor_and_notifies_once(self):
        s = self.student(batch=self.batch)
        self.convert(s)
        wf = self.wf(s)
        self.assertEqual(wf.stage, W.STAGE_PENDING_MENTOR)
        self.assertEqual(wf.source, W.SOURCE_CONVERSION)
        self.assertEqual(wf.mentor, self.mentor)
        self.assertEqual(wf.created_by, self.admin)
        self.assertEqual(self.notes(self.mentor, NEW_STUDENT).count(), 1)
        self.assertEqual(list(wf.history.values_list('action', flat=True)), [H.ACTION_STARTED])
        # Secondary mentors and managers are not notified
        self.assertFalse(self.notes(self.secondary, NEW_STUDENT).exists())
        self.assertFalse(self.notes(self.head, NEW_STUDENT).exists())

    def test_sales_owner_conversion_starts(self):
        s = self.student(batch=self.batch, assigned_to=self.sales)
        self.convert(s, by=self.sales)
        self.assertEqual(self.wf(s).created_by, self.sales)

    def test_public_lead_later_converted_by_staff_starts(self):
        res = self.client_for(None).post('/api/students/', {
            'program_type': self.program.id, 'first_name': 'Public', 'mobile': '9811100001',
            'lead_status': self.converted, 'batch': self.batch.id,
        }, format='multipart')
        self.assertEqual(res.status_code, 201, res.content)
        s = Student.objects.get(pk=res.data['id'])
        self.assertIsNone(self.wf(s))  # anonymous: never starts (and Part A saved it as New Lead)
        self.convert(s, batch=self.batch.id)
        self.assertEqual(self.wf(s).stage, W.STAGE_PENDING_MENTOR)

    def test_staff_create_directly_as_converted_starts(self):
        client = self.client_for(self.super_admin)
        with self.captureOnCommitCallbacks(execute=True):
            res = client.post('/api/students/', {
                'program_type': self.program.id, 'first_name': 'Direct', 'mobile': '9811100002',
                'lead_status': self.converted, 'batch': self.batch.id,
            }, format='multipart')
        self.assertEqual(res.status_code, 201, res.content)
        wf = self.wf(Student.objects.get(pk=res.data['id']))
        self.assertEqual(wf.source, W.SOURCE_STAFF_CREATE)
        self.assertEqual(wf.stage, W.STAGE_PENDING_MENTOR)

    def test_no_batch_awaits_mentor(self):
        s = self.student()
        self.convert(s)
        self.assertEqual(self.wf(s).stage, W.STAGE_AWAITING_MENTOR)
        self.assertFalse(self.notes(self.mentor, NEW_STUDENT).exists())

    def test_off_when_go_live_empty(self):
        self.settings.go_live_at = None
        self.settings.save()
        s = self.student(batch=self.batch)
        self.convert(s)
        self.assertFalse(W.objects.exists())
        self.assertFalse(self.notes(self.mentor, NEW_STUDENT).exists())

    def test_off_when_settings_never_saved(self):
        self.settings.delete()
        s = self.student(batch=self.batch)
        self.convert(s)
        self.assertFalse(W.objects.exists())

    def test_not_started_before_go_live(self):
        self.settings.go_live_at = timezone.now() + datetime.timedelta(days=1)
        self.settings.save()
        s = self.student(batch=self.batch)
        self.convert(s)
        self.assertFalse(W.objects.exists())

    def test_existing_converted_students_are_not_picked_up(self):
        s = self.student(status=self.converted, batch=self.batch)  # converted before / outside a request
        client = self.client_for(self.admin)
        with self.captureOnCommitCallbacks(execute=True):
            res = client.patch(f'/api/students/{s.pk}/', {'first_name': 'Renamed'}, format='json')
            res2 = client.patch(f'/api/students/{s.pk}/', {'lead_status': self.converted}, format='json')
        self.assertEqual(res.status_code, 200)
        self.assertEqual(res2.status_code, 200)
        self.assertFalse(W.objects.exists())

    def test_scripts_and_wise_do_not_start(self):
        # No request context (management command, script, timer, background thread)
        with self.captureOnCommitCallbacks(execute=True):
            s1 = self.student(batch=self.batch)
            s1.lead_status = self.converted
            s1.save()
            self.student(status=self.converted, batch=self.batch)
        # Wise sync runs under /api/integrations/ even for an admin
        token = context.set_test_context(path='/api/integrations/wise/sync-batch/', user=self.admin)
        try:
            with self.captureOnCommitCallbacks(execute=True):
                s2 = self.student(batch=self.batch)
                s2.lead_status = self.converted
                s2.save()
        finally:
            context.reset_test_context(token)
        self.assertFalse(W.objects.exists())

    def test_anonymous_request_context_never_starts(self):
        token = context.set_test_context(path='/api/students/', user=None)
        try:
            with self.captureOnCommitCallbacks(execute=True):
                s = self.student(batch=self.batch)
                s.lead_status = self.converted
                s.save()
        finally:
            context.reset_test_context(token)
        self.assertFalse(W.objects.exists())

    def test_student_role_request_never_starts(self):
        token = context.set_test_context(path='/api/students/', user=self.student().user)
        try:
            with self.captureOnCommitCallbacks(execute=True):
                self.student(status=self.converted, batch=self.batch)
        finally:
            context.reset_test_context(token)
        self.assertFalse(W.objects.exists())

    def test_reconversion_does_not_duplicate(self):
        s = self.student(batch=self.batch)
        self.convert(s)
        self.convert(s, lead_status=self.new_lead)  # back to New Lead ...
        self.convert(s)                              # ... and Converted again
        self.assertEqual(W.objects.filter(student=s).count(), 1)
        self.assertEqual(self.notes(self.mentor, NEW_STUDENT).count(), 1)

    def test_workflow_error_does_not_block_conversion(self):
        s = self.student(batch=self.batch)
        with mock.patch('enrollment.services.start_workflow', side_effect=RuntimeError('boom')), \
                self.assertLogs('enrollment.signals', level='ERROR'):
            self.convert(s)
        s.refresh_from_db()
        self.assertEqual(s.lead_status, self.converted)
        self.assertFalse(W.objects.exists())

    def test_notification_error_does_not_block_conversion_or_workflow(self):
        s = self.student(batch=self.batch)
        with mock.patch('enrollment.notify.Notification.objects.create', side_effect=RuntimeError('db down')), \
                self.assertLogs('enrollment.notify', level='ERROR'):
            self.convert(s)
        s.refresh_from_db()
        self.assertEqual(s.lead_status, self.converted)
        self.assertEqual(self.wf(s).stage, W.STAGE_PENDING_MENTOR)

    def test_rolled_back_save_starts_nothing(self):
        from django.db import transaction
        s = self.student(batch=self.batch)
        token = context.set_test_context(user=self.admin)
        try:
            with self.captureOnCommitCallbacks(execute=True):
                try:
                    with transaction.atomic():
                        s.lead_status = self.converted
                        s.save()
                        raise ValueError('rollback')
                except ValueError:
                    pass
        finally:
            context.reset_test_context(token)
        self.assertFalse(W.objects.exists())


class ManualStartTests(EnrollmentTestBase):
    def start(self, user, student_id):
        with self.captureOnCommitCallbacks(execute=True):
            return self.client_for(user).post('/api/enrollment/workflows/start/', {'student_id': student_id},
                                              format='json')

    def test_admin_can_start_converted_student_without_workflow(self):
        s = self.student(status=self.converted, batch=self.batch)  # e.g. imported from Wise
        res = self.start(self.admin, s.pk)
        self.assertEqual(res.status_code, 201, res.content)
        self.assertEqual(res.data['stage'], W.STAGE_PENDING_MENTOR)
        self.assertEqual(self.wf(s).source, W.SOURCE_MANUAL)
        self.assertEqual(self.notes(self.mentor, NEW_STUDENT).count(), 1)
        self.assertEqual(self.start(self.super_admin, s.pk).status_code, 409)  # already has one

    def test_only_admins_can_start(self):
        s = self.student(status=self.converted, batch=self.batch)
        for user in (self.mentor, self.sandra, self.academic, self.sales):
            self.assertEqual(self.start(user, s.pk).status_code, 403)
        self.assertFalse(W.objects.exists())

    def test_refused_for_non_converted_missing_or_when_off(self):
        self.assertEqual(self.start(self.admin, self.student(batch=self.batch).pk).status_code, 400)
        self.assertEqual(self.start(self.admin, 999999).status_code, 404)
        self.settings.go_live_at = None
        self.settings.save()
        s = self.student(status=self.converted, batch=self.batch)
        self.assertEqual(self.start(self.admin, s.pk).status_code, 400)
