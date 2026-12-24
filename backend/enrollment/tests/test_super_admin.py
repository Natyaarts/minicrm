"""SUPER_ADMIN has exactly ADMIN's enrollment access (real token logins), and how is_superuser accounts behave."""
from enrollment.models import EnrollmentWorkflow as W
from enrollment.tests.base import EnrollmentTestBase

ADMIN_ME = {'enabled': True, 'is_live': True, 'is_admin': True, 'is_admin_lead': False, 'is_academics_team': False}


class SuperAdminAccessTests(EnrollmentTestBase):
    def admins(self):
        # role SUPER_ADMIN (not a Django superuser), role ADMIN, and a Django superuser whose role is SALES
        superuser_sales = self.user('su_sales', 'SALES', is_superuser=True, is_staff=True)
        return [('SUPER_ADMIN', self.super_admin), ('ADMIN', self.admin), ('superuser SALES', superuser_sales)]

    def test_me(self):
        for label, user in self.admins():
            data = self.client_for(user).get('/api/enrollment/workflows/me/').data
            self.assertEqual({k: data[k] for k in ADMIN_ME}, ADMIN_ME, label)

    def test_lists_see_every_workflow(self):
        mine = self.student(batch=self.batch)
        other = self.student(batch=self.other_batch)
        self.convert(mine)
        self.convert(other)
        for label, user in self.admins():
            client = self.client_for(user)
            for view in ('active', 'all'):
                ids = {r['student']['id'] for r in client.get('/api/enrollment/workflows/', {'view': view}).data['results']}
                self.assertEqual(ids, {mine.pk, other.pk}, (label, view))
            res = client.get('/api/enrollment/workflows/', {'view': 'active', 'needs_action': 'true'})
            self.assertEqual(res.data['count'], 2, label)
            self.assertEqual(client.get('/api/enrollment/workflows/pending_count/').data['count'], 2, label)

    def test_lists_when_off(self):
        self.convert(self.student(batch=self.batch))
        self.settings.go_live_at = None
        self.settings.save()
        for label, user in self.admins():
            client = self.client_for(user)
            self.assertEqual(client.get('/api/enrollment/workflows/', {'view': 'all'}).data['count'], 1, label)
            self.assertEqual(client.get('/api/enrollment/workflows/me/').data['pending_count'], 0, label)

    def test_settings(self):
        for label, user in self.admins():
            client = self.client_for(user)
            self.assertEqual(client.get('/api/enrollment/settings/').status_code, 200, label)
            res = client.patch('/api/enrollment/settings/', {'academic_admin_leads': [self.academic.pk]}, format='json')
            self.assertEqual(res.status_code, 200, (label, res.content))
            self.assertEqual([u['id'] for u in res.data['academic_admin_leads']], [self.academic.pk])

    def test_candidates_and_manual_start(self):
        for label, user in self.admins():
            s = self.student(status=self.converted, batch=self.batch, name=f'Cand{user.pk}Zq')
            client = self.client_for(user)
            found = client.get('/api/enrollment/workflows/candidates/', {'search': f'Cand{user.pk}Zq'})
            self.assertEqual([r['id'] for r in found.data['results']], [s.pk], label)
            with self.captureOnCommitCallbacks(execute=True):
                res = client.post('/api/enrollment/workflows/start/', {'student_id': s.pk}, format='json')
            self.assertEqual(res.status_code, 201, (label, res.content))
            wf = self.wf(s)
            self.assertEqual((wf.source, wf.created_by, wf.stage), (W.SOURCE_MANUAL, user, W.STAGE_PENDING_MENTOR))

    def test_every_step_and_hand_over(self):
        for label, user in self.admins():
            s = self.student(batch=self.batch)
            self.convert(s, by=user)
            wf = self.wf(s)
            self.assertEqual(wf.created_by, user, label)
            for to_stage in (W.STAGE_MENTOR_CONTACTED, W.STAGE_MENTOR_COMPLETED, W.STAGE_ADMIN_CONTACTED,
                             W.STAGE_ORIENTATION_COMPLETED):
                wf.refresh_from_db()
                res = self.advance(user, wf, to_stage, note=f'{label} {to_stage}', version=wf.version)
                self.assertEqual(res.status_code, 200, (label, to_stage, res.content))
            wf.refresh_from_db()
            self.assertEqual(wf.stage, W.STAGE_HANDED_OVER, label)
            self.assertEqual(wf.orientation_completed_by, user)

    def test_one_click_completed_and_contacted_shortcut(self):
        for label, user in self.admins():
            s = self.student(batch=self.batch)
            self.convert(s)
            wf = self.wf(s)
            self.assertEqual(self.advance(user, wf, W.STAGE_MENTOR_COMPLETED).status_code, 200, label)
            self.assertEqual(self.advance(user, wf, W.STAGE_ORIENTATION_COMPLETED).status_code, 200, label)
            wf.refresh_from_db()
            self.assertEqual(wf.stage, W.STAGE_HANDED_OVER, label)

    def test_allowed_moves_and_cancel(self):
        for label, user in self.admins():
            s = self.student(batch=self.batch)
            self.convert(s)
            wf = self.wf(s)
            row = self.client_for(user).get(f'/api/enrollment/workflows/{wf.pk}/').data
            self.assertEqual(row['allowed_moves'], sorted([W.STAGE_MENTOR_CONTACTED, W.STAGE_MENTOR_COMPLETED,
                                                           W.STAGE_CANCELLED]), label)
            res = self.advance(user, wf, W.STAGE_CANCELLED, note='duplicate')
            self.assertEqual(res.status_code, 200, (label, res.content))
            wf.refresh_from_db()
            self.assertEqual((wf.stage, wf.cancelled_by), (W.STAGE_CANCELLED, user))

    def test_steps_allowed_when_off(self):
        s = self.student(batch=self.batch)
        self.convert(s)
        self.settings.go_live_at = None
        self.settings.save()
        res = self.advance(self.super_admin, self.wf(s), W.STAGE_MENTOR_CONTACTED)
        self.assertEqual(res.status_code, 200, res.content)


class SuperuserWithStudentRoleTests(EnrollmentTestBase):
    """A Django superuser whose role is STUDENT is treated as a student here: refused everywhere."""

    def test_refused(self):
        su_student = self.user('su_student', 'STUDENT', is_superuser=True, is_staff=True)
        s = self.student(batch=self.batch)
        self.convert(s)
        client = self.client_for(su_student)
        for url in ('/api/enrollment/workflows/me/', '/api/enrollment/workflows/', '/api/enrollment/settings/',
                    '/api/enrollment/workflows/candidates/?search=As'):
            self.assertEqual(client.get(url).status_code, 403, url)
        res = self.advance(su_student, self.wf(s), W.STAGE_CANCELLED)
        self.assertEqual(res.status_code, 403)

    def test_conversion_by_them_does_not_start(self):
        su_student = self.user('su_student2', 'STUDENT', is_superuser=True, is_staff=True)
        s = self.student(batch=self.batch)
        client = self.client_for(su_student)
        with self.captureOnCommitCallbacks(execute=True):
            res = client.patch(f'/api/students/{s.pk}/', {'lead_status': self.converted}, format='json')
        self.assertEqual(res.status_code, 404)  # the existing student API already hides the lead from them
        self.assertIsNone(self.wf(s))
        s.refresh_from_db()
        self.assertNotEqual(s.lead_status, self.converted)
