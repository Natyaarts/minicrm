"""Stage moves, who may make them, notifications, history and concurrency."""
from enrollment.models import EnrollmentWorkflow as W, EnrollmentWorkflowHistory as H

from .base import EnrollmentTestBase

LEAD_TITLE = 'Mentor follow-up done'
HANDOVER_TITLE = 'Student handed over to Academics'


class FlowTests(EnrollmentTestBase):
    def setUp(self):
        super().setUp()
        self.s = self.student(batch=self.batch, name='Kavya')
        self.convert(self.s)
        self.w = self.wf(self.s)

    def refresh(self):
        self.w.refresh_from_db()
        return self.w

    def test_full_path_with_contacted_steps(self):
        self.assertEqual(self.advance(self.mentor, self.w, W.STAGE_MENTOR_CONTACTED, note='called').status_code, 200)
        self.assertFalse(self.notes(self.sandra, LEAD_TITLE).exists())  # lead is told on Completed only
        self.assertEqual(self.advance(self.mentor, self.w, W.STAGE_MENTOR_COMPLETED).status_code, 200)
        lead_note = self.notes(self.sandra, LEAD_TITLE).get()
        self.assertEqual(lead_note.message, f"Mentor Mentor has contacted Kavya {self.s.last_name}.")
        self.assertEqual(self.advance(self.sandra, self.refresh(), W.STAGE_ADMIN_CONTACTED).status_code, 200)
        res = self.advance(self.sandra, self.refresh(), W.STAGE_ORIENTATION_COMPLETED)
        self.assertEqual(res.status_code, 200, res.content)
        w = self.refresh()
        self.assertEqual(w.stage, W.STAGE_HANDED_OVER)
        self.assertIsNotNone(w.handed_over_at)
        self.assertEqual(w.orientation_completed_by, self.sandra)
        stages = list(w.history.filter(action=H.ACTION_STAGE_CHANGED).values_list('from_stage', 'to_stage'))
        self.assertEqual(stages, [
            (W.STAGE_PENDING_MENTOR, W.STAGE_MENTOR_CONTACTED),
            (W.STAGE_MENTOR_CONTACTED, W.STAGE_MENTOR_COMPLETED),
            (W.STAGE_MENTOR_COMPLETED, W.STAGE_ADMIN_CONTACTED),
            (W.STAGE_ADMIN_CONTACTED, W.STAGE_ORIENTATION_COMPLETED),
            (W.STAGE_ORIENTATION_COMPLETED, W.STAGE_HANDED_OVER),
        ])
        self.assertEqual(w.history.get(to_stage=W.STAGE_MENTOR_CONTACTED).note, 'called')
        for user in (self.academic, self.coordinator):
            self.assertEqual(self.notes(user, HANDOVER_TITLE).count(), 1)
        self.assertEqual(self.notes(self.sandra, LEAD_TITLE).count(), 1)

    def test_one_click_completed_fills_contacted(self):
        res = self.advance(self.mentor, self.w, W.STAGE_MENTOR_COMPLETED)
        self.assertEqual(res.status_code, 200, res.content)
        w = self.refresh()
        self.assertEqual(w.stage, W.STAGE_MENTOR_COMPLETED)
        self.assertEqual(w.mentor_contacted_by, self.mentor)
        self.assertIsNotNone(w.mentor_contacted_at)
        self.assertEqual(w.mentor_completed_by, self.mentor)
        # Lead: one click straight to Orientation Completed -> handed over
        self.assertEqual(self.advance(self.sandra, w, W.STAGE_ORIENTATION_COMPLETED).status_code, 200)
        w = self.refresh()
        self.assertEqual(w.stage, W.STAGE_HANDED_OVER)
        self.assertEqual(w.admin_contacted_by, self.sandra)

    def test_admin_lead_cannot_act_before_mentor_completed(self):
        self.assertEqual(self.advance(self.sandra, self.w, W.STAGE_ADMIN_CONTACTED).status_code, 409)
        self.assertEqual(self.advance(self.sandra, self.w, W.STAGE_ORIENTATION_COMPLETED).status_code, 409)
        self.assertEqual(self.advance(self.sandra, self.w, W.STAGE_MENTOR_COMPLETED).status_code, 403)
        self.assertEqual(self.refresh().stage, W.STAGE_PENDING_MENTOR)

    def test_mentor_cannot_do_admin_lead_steps(self):
        self.advance(self.mentor, self.w, W.STAGE_MENTOR_COMPLETED)
        self.assertEqual(self.advance(self.mentor, self.refresh(), W.STAGE_ORIENTATION_COMPLETED).status_code, 403)

    def test_secondary_mentor_and_manager_can_act(self):
        self.assertEqual(self.advance(self.secondary, self.w, W.STAGE_MENTOR_CONTACTED).status_code, 200)
        self.assertEqual(self.advance(self.head, self.refresh(), W.STAGE_MENTOR_COMPLETED).status_code, 200)
        self.assertEqual(self.refresh().mentor_completed_by, self.head)

    def test_other_mentor_has_no_access(self):
        client = self.client_for(self.other_mentor)
        self.assertEqual(client.get(f'/api/enrollment/workflows/{self.w.pk}/').status_code, 404)
        self.assertEqual(client.get(f'/api/enrollment/workflows/{self.w.pk}/history/').status_code, 404)
        self.assertEqual(self.advance(self.other_mentor, self.w, W.STAGE_MENTOR_COMPLETED).status_code, 404)
        # URL parameters cannot widen visibility
        res = client.get('/api/enrollment/workflows/?view=all&scope=academics&group=ACADEMIC')
        self.assertEqual(res.status_code, 200)
        self.assertEqual(res.data['count'], 0)

    def test_students_and_unrelated_staff_get_nothing(self):
        self.assertEqual(self.client_for(self.s.user).get('/api/enrollment/workflows/').status_code, 403)
        self.assertEqual(self.client_for(self.sales).get('/api/enrollment/workflows/').data['count'], 0)
        self.assertEqual(self.client_for(None).get('/api/enrollment/workflows/').status_code, 401)

    def test_handed_over_is_automatic_only(self):
        self.assertEqual(self.advance(self.admin, self.w, W.STAGE_HANDED_OVER).status_code, 400)

    def test_skipping_steps_is_refused(self):
        self.assertEqual(self.advance(self.admin, self.w, W.STAGE_ORIENTATION_COMPLETED).status_code, 409)
        self.assertEqual(self.advance(self.admin, self.w, 'NOT_A_STAGE').status_code, 400)

    def test_double_submit_and_stale_version_conflict(self):
        version = self.w.version
        self.assertEqual(self.advance(self.mentor, self.w, W.STAGE_MENTOR_COMPLETED, version=version).status_code,
                         200)
        # Same click again (or a second person with the old page)
        self.assertEqual(self.advance(self.secondary, self.w, W.STAGE_MENTOR_COMPLETED).status_code, 409)
        res = self.advance(self.sandra, self.w, W.STAGE_ADMIN_CONTACTED, version=version)
        self.assertEqual(res.status_code, 409)
        self.assertEqual(self.notes(self.sandra, LEAD_TITLE).count(), 1)

    def test_cancel_is_admin_only(self):
        self.assertEqual(self.advance(self.mentor, self.w, W.STAGE_CANCELLED).status_code, 403)
        self.assertEqual(self.advance(self.sandra, self.w, W.STAGE_CANCELLED).status_code, 403)
        self.assertEqual(self.advance(self.admin, self.w, W.STAGE_CANCELLED, note='dropped').status_code, 200)
        w = self.refresh()
        self.assertEqual((w.stage, w.cancelled_by), (W.STAGE_CANCELLED, self.admin))
        self.assertEqual(self.advance(self.admin, w, W.STAGE_MENTOR_COMPLETED).status_code, 409)

    def test_no_admin_lead_set_alerts_admins(self):
        self.settings.academic_admin_leads.clear()
        self.advance(self.mentor, self.w, W.STAGE_MENTOR_COMPLETED)
        for admin in (self.admin, self.super_admin):
            self.assertEqual(self.notes(admin, 'No Academic Admin Lead set').count(), 1)
        self.assertFalse(self.notes(self.sandra, LEAD_TITLE).exists())

    def test_multiple_admin_leads_for_cover(self):
        backup = self.user('backup', 'ACADEMIC_COORDINATOR')
        self.settings.academic_admin_leads.add(backup)
        self.advance(self.mentor, self.w, W.STAGE_MENTOR_COMPLETED)
        self.assertEqual(self.notes(self.sandra, LEAD_TITLE).count(), 1)
        self.assertEqual(self.notes(backup, LEAD_TITLE).count(), 1)
        self.assertEqual(self.advance(backup, self.refresh(), W.STAGE_ORIENTATION_COMPLETED).status_code, 200)

    def test_no_longer_converted_is_hidden_but_history_kept(self):
        self.convert(self.s, lead_status=self.new_lead)
        admin = self.client_for(self.admin)
        self.assertEqual(admin.get('/api/enrollment/workflows/').data['count'], 0)
        self.assertEqual(self.client_for(self.mentor).get('/api/enrollment/workflows/').data['count'], 0)
        self.assertEqual(admin.get(f'/api/enrollment/workflows/{self.w.pk}/history/').status_code, 200)
        self.assertEqual(self.advance(self.mentor, self.w, W.STAGE_MENTOR_COMPLETED).status_code, 400)
        self.assertEqual(self.advance(self.admin, self.w, W.STAGE_CANCELLED).status_code, 200)

    def test_lists_and_pending_count(self):
        mentor_client = self.client_for(self.mentor)
        res = mentor_client.get('/api/enrollment/workflows/')
        self.assertEqual(res.data['count'], 1)
        row = res.data['results'][0]
        self.assertEqual(row['allowed_moves'], [W.STAGE_MENTOR_COMPLETED, W.STAGE_MENTOR_CONTACTED])
        self.assertTrue(row['is_student_converted'])
        self.assertEqual(mentor_client.get('/api/enrollment/workflows/pending_count/').data['count'], 1)
        self.assertEqual(self.client_for(self.sandra).get('/api/enrollment/workflows/pending_count/').data['count'],
                         0)
        self.assertEqual(self.client_for(self.sandra).get('/api/enrollment/workflows/').data['count'], 1)
        self.advance(self.mentor, self.w, W.STAGE_MENTOR_COMPLETED)
        self.assertEqual(mentor_client.get('/api/enrollment/workflows/pending_count/').data['count'], 0)
        self.assertEqual(self.client_for(self.sandra).get('/api/enrollment/workflows/pending_count/').data['count'],
                         1)
        self.advance(self.sandra, self.refresh(), W.STAGE_ORIENTATION_COMPLETED)
        academics = self.client_for(self.academic)
        self.assertEqual(academics.get('/api/enrollment/workflows/').data['count'], 0)  # active list
        self.assertEqual(academics.get('/api/enrollment/workflows/?view=handed_over').data['count'], 1)
        self.assertEqual(self.advance(self.academic, self.refresh(), W.STAGE_CANCELLED).status_code, 409)

    def test_history_endpoint(self):
        self.advance(self.mentor, self.w, W.STAGE_MENTOR_COMPLETED, note='done')
        res = self.client_for(self.mentor).get(f'/api/enrollment/workflows/{self.w.pk}/history/')
        self.assertEqual(res.status_code, 200)
        self.assertEqual([r['action'] for r in res.data], [H.ACTION_STARTED, H.ACTION_STAGE_CHANGED])
        self.assertEqual(res.data[1]['actor']['id'], self.mentor.pk)
        self.assertEqual(res.data[1]['note'], 'done')
