"""Every path that sets or changes a student's batch or a batch's mentor."""
import datetime
from io import StringIO

from django.core.management import call_command

from core.models import Batch
from enrollment.models import EnrollmentWorkflow as W, EnrollmentWorkflowHistory as H

from .base import EnrollmentTestBase

NEW_STUDENT = 'New student enrolled'
SUMMARY = 'New students enrolled'


class BatchPathTests(EnrollmentTestBase):
    def awaiting(self, name='Nila'):
        s = self.student(name=name)
        self.convert(s)
        self.assertEqual(self.wf(s).stage, W.STAGE_AWAITING_MENTOR)
        return s

    def batch_action(self, batch, name, payload):
        with self.captureOnCommitCallbacks(execute=True):
            return self.client_for(self.super_admin).post(f'/api/batches/{batch.pk}/{name}/', payload, format='json')

    def test_add_student_moves_to_pending_and_keeps_existing_notification(self):
        s = self.awaiting()
        res = self.batch_action(self.batch, 'add_student', {'student_id': s.pk})
        self.assertEqual(res.status_code, 200, res.content)
        wf = self.wf(s)
        self.assertEqual((wf.stage, wf.mentor), (W.STAGE_PENDING_MENTOR, self.mentor))
        self.assertEqual(self.notes(self.mentor, NEW_STUDENT).count(), 1)
        self.assertEqual(self.notes(self.mentor, 'New Student Assigned').count(), 1)  # existing, unchanged

    def test_bulk_add_sends_one_summary_per_mentor(self):
        students = [self.awaiting(f'Bulk{i}') for i in range(3)]
        res = self.batch_action(self.batch, 'bulk_add_students', {'student_ids': [s.pk for s in students]})
        self.assertEqual(res.status_code, 200, res.content)
        for s in students:
            self.assertEqual(self.wf(s).stage, W.STAGE_PENDING_MENTOR)
        self.assertEqual(self.notes(self.mentor, SUMMARY).count(), 1)
        self.assertIn('3 newly enrolled', self.notes(self.mentor, SUMMARY).get().message)
        self.assertFalse(self.notes(self.mentor, NEW_STUDENT).exists())
        self.assertEqual(self.notes(self.mentor, 'Student Assigned').count(), 3)  # existing, unchanged
        # Running it again notifies nobody twice
        self.batch_action(self.batch, 'bulk_add_students', {'student_ids': [s.pk for s in students]})
        self.assertEqual(self.notes(self.mentor, SUMMARY).count(), 1)

    def test_bulk_add_of_students_without_workflow_starts_nothing(self):
        s = self.student(status=self.converted)  # converted outside a request: no workflow
        self.batch_action(self.batch, 'bulk_add_students', {'student_ids': [s.pk]})
        self.assertFalse(W.objects.exists())

    def test_edit_form_batch_change_renotifies_new_mentor(self):
        s = self.student(batch=self.batch)
        self.convert(s)
        self.convert(s, batch=self.other_batch.id)
        wf = self.wf(s)
        self.assertEqual((wf.stage, wf.mentor), (W.STAGE_PENDING_MENTOR, self.other_mentor))
        self.assertEqual(self.notes(self.other_mentor, NEW_STUDENT).count(), 1)
        self.assertEqual(wf.history.filter(action=H.ACTION_MENTOR_CHANGED).count(), 1)

    def test_remove_student_goes_back_to_awaiting(self):
        s = self.student(batch=self.batch)
        self.convert(s)
        res = self.batch_action(self.batch, 'remove_student', {'student_id': s.pk})
        self.assertEqual(res.status_code, 200)
        wf = self.wf(s)
        self.assertEqual((wf.stage, wf.mentor), (W.STAGE_AWAITING_MENTOR, None))

    def test_batch_reassign_notifies_new_mentor(self):
        s = self.student(batch=self.batch)
        self.convert(s)
        new_mentor = self.user('newmentor', 'MENTOR')
        res = self.batch_action(self.batch, 'reassign', {'new_mentor_id': new_mentor.pk, 'reason': 'leave'})
        self.assertEqual(res.status_code, 200, res.content)
        self.assertEqual(self.wf(s).mentor, new_mentor)
        self.assertEqual(self.notes(new_mentor, NEW_STUDENT).count(), 1)
        self.assertEqual(self.notes(new_mentor, 'Batch Reassigned').count(), 1)  # existing, unchanged

    def test_batch_edit_with_many_pending_sends_summary(self):
        students = [self.student(batch=self.batch, name=f'Many{i}') for i in range(2)]
        for s in students:
            self.convert(s)
        new_mentor = self.user('newmentor', 'MENTOR')
        with self.captureOnCommitCallbacks(execute=True):
            res = self.client_for(self.super_admin).patch(f'/api/batches/{self.batch.pk}/',
                                                          {'primary_mentor': new_mentor.pk}, format='json')
        self.assertEqual(res.status_code, 200, res.content)
        self.assertEqual(self.notes(new_mentor, SUMMARY).count(), 1)
        self.assertFalse(self.notes(new_mentor, NEW_STUDENT).exists())

    def test_mentor_change_after_mentor_acted_is_ignored(self):
        s = self.student(batch=self.batch)
        self.convert(s)
        self.advance(self.mentor, self.wf(s), W.STAGE_MENTOR_COMPLETED)
        self.convert(s, batch=self.other_batch.id)
        wf = self.wf(s)
        self.assertEqual((wf.stage, wf.mentor), (W.STAGE_MENTOR_COMPLETED, self.mentor))
        self.assertFalse(self.notes(self.other_mentor, NEW_STUDENT).exists())

    def test_script_update_fixed_by_resync_command(self):
        s = self.student(batch=self.batch)
        self.convert(s)
        new_mentor = self.user('scripted', 'MENTOR')
        Batch.objects.filter(pk=self.batch.pk).update(primary_mentor=new_mentor)  # skips signals
        out = StringIO()
        call_command('enrollment_resync_mentors', stdout=out)
        self.assertEqual(self.wf(s).mentor, self.mentor)  # dry run
        with self.captureOnCommitCallbacks(execute=True):
            call_command('enrollment_resync_mentors', '--apply', stdout=out)
        self.assertEqual(self.wf(s).mentor, new_mentor)
        self.assertEqual(self.notes(new_mentor, NEW_STUDENT).count(), 1)

    def test_new_batch_creation_is_ignored(self):
        Batch.objects.create(name='Fresh', course=self.batch.course, start_date=datetime.date(2026, 2, 1),
                             primary_mentor=self.other_mentor)
        self.assertFalse(W.objects.exists())


class SettingsApiTests(EnrollmentTestBase):
    def test_admin_only(self):
        for user in (self.mentor, self.sandra, self.academic):
            self.assertEqual(self.client_for(user).get('/api/enrollment/settings/').status_code, 403)
            self.assertEqual(self.client_for(user).patch('/api/enrollment/settings/', {}, format='json').status_code,
                             403)

    def test_admin_updates_go_live_and_leads(self):
        client = self.client_for(self.admin)
        res = client.patch('/api/enrollment/settings/',
                           {'go_live_at': None, 'academic_admin_leads': [self.coordinator.pk]}, format='json')
        self.assertEqual(res.status_code, 200, res.content)
        self.assertFalse(res.data['is_on'])
        self.assertEqual([u['id'] for u in res.data['academic_admin_leads']], [self.coordinator.pk])
        bad = client.patch('/api/enrollment/settings/', {'academic_admin_leads': [self.student().user.pk]},
                           format='json')
        self.assertEqual(bad.status_code, 400)
