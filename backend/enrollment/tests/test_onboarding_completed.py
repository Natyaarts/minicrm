"""Last step: HANDED_OVER -> ONBOARDING_COMPLETED by the Academics team or an Admin (real token logins)."""
from enrollment.models import EnrollmentWorkflow as W
from enrollment.tests.base import EnrollmentTestBase

LIST = '/api/enrollment/workflows/'


class OnboardingCompletedTests(EnrollmentTestBase):
    def handed_over(self, **extra):
        mover = self.user('mover', 'ADMIN')  # a fresh user per call: stays under the API's rate limit
        s = self.student(batch=self.batch, **extra)
        self.convert(s, by=mover)
        wf = self.wf(s)
        self.assertEqual(self.advance(mover, wf, W.STAGE_MENTOR_COMPLETED).status_code, 200)
        self.assertEqual(self.advance(mover, wf, W.STAGE_ORIENTATION_COMPLETED).status_code, 200)
        wf.refresh_from_db()
        self.assertEqual(wf.stage, W.STAGE_HANDED_OVER)
        return wf

    def complete(self, user, wf, **extra):
        return self.advance(user, wf, W.STAGE_ONBOARDING_COMPLETED, **extra)

    def test_allowed_roles_mark_it_with_date_user_note_and_history(self):
        allowed = [('ACADEMIC', self.academic), ('ACADEMIC_COORDINATOR', self.coordinator),
                   ('ADMIN', self.admin), ('SUPER_ADMIN', self.super_admin)]
        for label, user in allowed:
            wf = self.handed_over()
            listed = self.client_for(user).get(LIST, {'view': 'handed_over', 'stage': 'HANDED_OVER'}).data['results']
            row = next(r for r in listed if r['id'] == wf.pk)
            self.assertEqual(row['allowed_moves'], [W.STAGE_ONBOARDING_COMPLETED], label)

            res = self.complete(user, wf, note='Joined the class group', version=wf.version)
            self.assertEqual(res.status_code, 200, (label, res.content))
            self.assertEqual(res.data['stage'], W.STAGE_ONBOARDING_COMPLETED)
            self.assertEqual(res.data['stage_display'], 'Onboarding completed')
            self.assertEqual(res.data['onboarding_completed_by']['id'], user.pk)
            self.assertIsNotNone(res.data['onboarding_completed_at'])
            self.assertEqual(res.data['allowed_moves'], [], label)  # view only from now on (no cancel either)
            self.assertEqual(res.data['version'], wf.version + 1)

            wf.refresh_from_db()
            self.assertEqual((wf.stage, wf.onboarding_completed_by), (W.STAGE_ONBOARDING_COMPLETED, user))
            last = wf.history.order_by('-id').first()
            self.assertEqual((last.from_stage, last.to_stage, last.actor, last.note),
                             (W.STAGE_HANDED_OVER, W.STAGE_ONBOARDING_COMPLETED, user, 'Joined the class group'))
            hist = self.client_for(user).get(f'{LIST}{wf.pk}/history/').data
            self.assertEqual(hist[-1]['to_stage'], W.STAGE_ONBOARDING_COMPLETED)
            self.assertEqual(hist[-1]['actor']['id'], user.pk)

    def test_superuser_with_staff_role_counts_as_admin(self):
        wf = self.handed_over()
        su = self.user('su_sales', 'SALES', is_superuser=True, is_staff=True)
        self.assertEqual(self.complete(su, wf).status_code, 200)

    def test_mentors_sales_and_lead_without_role_are_refused(self):
        lead_mentor = self.user('lead_mentor', 'MENTOR')  # Admin Lead whose role is not Academics / Admin
        self.settings.academic_admin_leads.set([lead_mentor])
        wf = self.handed_over()
        refused = [('primary mentor', self.mentor, 403), ('secondary mentor', self.secondary, 403),
                   ('mentor head', self.head, 403), ('Admin Lead (MENTOR role)', lead_mentor, None),
                   ('sales', self.sales, 404)]
        for label, user, code in refused:
            res = self.complete(user, wf, version=wf.version)
            self.assertIn(res.status_code, (403, 404) if code is None else (code,), (label, res.content))
            listed = self.client_for(user).get(LIST, {'view': 'handed_over'}).data['results']
            for r in listed:
                self.assertNotIn(W.STAGE_ONBOARDING_COMPLETED, r['allowed_moves'], label)
        wf.refresh_from_db()
        self.assertEqual((wf.stage, wf.onboarding_completed_at), (W.STAGE_HANDED_OVER, None))

    def test_admin_lead_sees_it_but_cannot_mark_it(self):
        lead_mentor = self.user('lead_mentor', 'MENTOR')
        self.settings.academic_admin_leads.set([lead_mentor])
        wf = self.handed_over()
        listed = self.client_for(lead_mentor).get(LIST, {'view': 'handed_over'}).data['results']
        self.assertEqual([(r['id'], r['allowed_moves']) for r in listed], [(wf.pk, [])])
        self.assertEqual(self.complete(lead_mentor, wf).status_code, 403)

    def test_double_click_and_stale_version_get_409(self):
        wf = self.handed_over()
        old = wf.version
        self.assertEqual(self.complete(self.academic, wf, version=old).status_code, 200)
        again = self.complete(self.coordinator, wf, version=old)
        self.assertEqual(again.status_code, 409)
        self.assertEqual(again.data['current']['stage'], W.STAGE_ONBOARDING_COMPLETED)
        no_version = self.complete(self.coordinator, wf)
        self.assertEqual(no_version.status_code, 409)
        wf.refresh_from_db()
        self.assertEqual(wf.onboarding_completed_by, self.academic)
        self.assertEqual(wf.history.filter(to_stage=W.STAGE_ONBOARDING_COMPLETED).count(), 1)

    def test_cannot_skip_to_it(self):
        s = self.student(batch=self.batch)
        self.convert(s)
        wf = self.wf(s)
        self.assertEqual(self.complete(self.admin, wf).status_code, 409)
        self.advance(self.admin, wf, W.STAGE_MENTOR_COMPLETED)
        self.advance(self.admin, wf, W.STAGE_ADMIN_CONTACTED)
        wf.refresh_from_db()
        self.assertEqual(self.complete(self.admin, wf).status_code, 409)

    def test_workflow_off_refuses_everyone_but_admins(self):
        wf = self.handed_over()
        self.settings.go_live_at = None
        self.settings.save()
        res = self.complete(self.academic, wf)
        self.assertEqual(res.status_code, 403, res.content)
        self.assertEqual(self.complete(self.coordinator, wf).status_code, 403)
        wf.refresh_from_db()
        self.assertEqual(wf.stage, W.STAGE_HANDED_OVER)
        self.assertEqual(self.complete(self.super_admin, wf).status_code, 200)

    def test_student_no_longer_converted_is_refused(self):
        wf = self.handed_over()
        wf.student.__class__.objects.filter(pk=wf.student_id).update(lead_status=self.new_lead)
        self.assertEqual(self.complete(self.academic, wf).status_code, 400)

    def test_lists(self):
        active = self.handed_over()
        done = self.handed_over()
        self.complete(self.academic, done)
        progress = self.student(batch=self.batch)
        self.convert(progress)

        def ids(user, **params):
            return {r['id'] for r in self.client_for(user).get(LIST, params).data['results']}

        for user in (self.academic, self.sandra, self.admin):
            # every "Handed over" list (Sandra's, the mentor's, Settings) still shows both
            self.assertEqual(ids(user, view='handed_over'), {active.pk, done.pk})
            self.assertEqual(ids(user, view='handed_over', stage='HANDED_OVER'), {active.pk})
            self.assertEqual(ids(user, view='handed_over', stage='ONBOARDING_COMPLETED'), {done.pk})
            self.assertEqual(ids(user, view='active'), {self.wf(progress).pk})
        self.assertEqual(ids(self.mentor, view='handed_over'), {active.pk, done.pk})
        self.assertEqual(ids(self.sales, view='handed_over'), set())

    def test_not_cancellable_and_no_pending_count_change(self):
        wf = self.handed_over()
        before = self.client_for(self.admin).get(f'{LIST}pending_count/').data['count']
        self.assertEqual(before, 0)  # HANDED_OVER is not counted (unchanged)
        self.assertEqual(self.advance(self.admin, wf, W.STAGE_CANCELLED).status_code, 409)
        self.complete(self.academic, wf)
        wf.refresh_from_db()
        self.assertEqual(self.advance(self.admin, wf, W.STAGE_CANCELLED).status_code, 409)
        self.assertEqual(self.advance(self.admin, wf, W.STAGE_HANDED_OVER).status_code, 400)
