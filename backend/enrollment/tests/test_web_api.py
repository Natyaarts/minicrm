"""API additions for the web screens: me, candidates, course/program, stage lists, 409 `current`, workflow off."""
from rest_framework.test import APIClient

from enrollment import notify
from enrollment.models import EnrollmentWorkflow as W
from enrollment.tests.base import EnrollmentTestBase
from notifications.models import Notification


class MeTests(EnrollmentTestBase):
    def me(self, user):
        res = self.client_for(user).get('/api/enrollment/workflows/me/')
        self.assertEqual(res.status_code, 200, res.content)
        return res.data

    def test_flags_per_person(self):
        admin = self.me(self.admin)
        self.assertTrue(admin['enabled'] and admin['is_live'] and admin['is_admin'])
        self.assertFalse(admin['is_admin_lead'])

        lead = self.me(self.sandra)  # an ACADEMIC user who is on the settings list
        self.assertTrue(lead['is_admin_lead'] and lead['is_academics_team'])
        self.assertFalse(lead['is_admin'])

        other_academic = self.me(self.academic)  # same role, not on the list
        self.assertFalse(other_academic['is_admin_lead'])
        self.assertTrue(other_academic['is_academics_team'])

        self.assertTrue(self.me(self.mentor)['has_mentor_scope'])
        self.assertTrue(self.me(self.secondary)['has_mentor_scope'])
        self.assertTrue(self.me(self.head)['has_mentor_scope'])  # their report has a batch
        sales = self.me(self.sales)
        self.assertFalse(sales['has_mentor_scope'] or sales['is_admin'] or sales['is_admin_lead']
                         or sales['is_academics_team'])

    def test_lead_access_comes_from_the_settings_list_not_the_role(self):
        self.settings.academic_admin_leads.set([self.sales])
        self.assertTrue(self.me(self.sales)['is_admin_lead'])
        self.assertFalse(self.me(self.sandra)['is_admin_lead'])

    def test_titles_are_the_ones_notifications_use(self):
        data = self.me(self.admin)
        self.assertEqual(data['notification_titles'],
                         {'admin_lead': notify.TITLE_ADMIN_LEAD, 'handed_over': notify.TITLE_HANDED_OVER})
        s = self.student(batch=self.batch)
        self.convert(s)
        wf = self.wf(s)
        self.assertEqual(self.advance(self.mentor, wf, W.STAGE_MENTOR_COMPLETED).status_code, 200)
        self.assertTrue(Notification.objects.filter(user=self.sandra, title=notify.TITLE_ADMIN_LEAD,
                                                    target_url='/academic').exists())
        self.assertEqual(self.advance(self.sandra, wf, W.STAGE_ORIENTATION_COMPLETED).status_code, 200)
        self.assertTrue(Notification.objects.filter(user=self.academic, title=notify.TITLE_HANDED_OVER,
                                                    target_url='/academic').exists())

    def test_pending_count(self):
        self.convert(self.student(batch=self.batch))
        self.assertEqual(self.me(self.mentor)['pending_count'], 1)
        self.assertEqual(self.me(self.other_mentor)['pending_count'], 0)

    def test_student_is_refused(self):
        stu = self.student()
        self.assertEqual(self.client_for(stu.user).get('/api/enrollment/workflows/me/').status_code, 403)

    def test_anonymous_is_refused(self):
        self.assertIn(APIClient().get('/api/enrollment/workflows/me/').status_code, (401, 403))


class WorkflowOffTests(EnrollmentTestBase):
    def setUp(self):
        super().setUp()
        self.s = self.student(batch=self.batch)
        self.convert(self.s)
        self.wf_obj = self.wf(self.s)
        self.settings.go_live_at = None
        self.settings.save()

    def test_me_and_pending_count(self):
        me = self.client_for(self.mentor).get('/api/enrollment/workflows/me/').data
        self.assertFalse(me['enabled'] or me['is_live'])
        self.assertEqual(me['pending_count'], 0)
        res = self.client_for(self.mentor).get('/api/enrollment/workflows/pending_count/')
        self.assertEqual(res.data, {'count': 0})
        self.assertEqual(self.client_for(self.admin).get('/api/enrollment/workflows/pending_count/').data,
                         {'count': 0})

    def test_lists_empty_except_for_admins(self):
        for user in (self.mentor, self.sandra, self.academic):
            res = self.client_for(user).get('/api/enrollment/workflows/?view=all')
            self.assertEqual(res.data['count'], 0, user.username)
        self.assertEqual(self.client_for(self.admin).get('/api/enrollment/workflows/?view=all').data['count'], 1)

    def test_moves_refused_except_for_admins(self):
        res = self.advance(self.mentor, self.wf_obj, W.STAGE_MENTOR_CONTACTED)
        self.assertEqual(res.status_code, 403)
        self.assertIn('off', res.data['detail'])
        self.wf_obj.refresh_from_db()
        self.assertEqual(self.wf_obj.stage, W.STAGE_PENDING_MENTOR)
        res = self.advance(self.admin, self.wf_obj, W.STAGE_MENTOR_CONTACTED)
        self.assertEqual(res.status_code, 200, res.content)


class CandidateTests(EnrollmentTestBase):
    def search(self, user, term):
        return self.client_for(user).get('/api/enrollment/workflows/candidates/', {'search': term})

    def test_admin_only(self):
        for user in (self.sandra, self.mentor, self.academic, self.sales):
            self.assertEqual(self.search(user, 'Asha').status_code, 403)

    def test_search_required(self):
        for term in ('', ' ', 'a'):
            res = self.search(self.admin, term)
            self.assertEqual(res.status_code, 400)
            self.assertIn('at least 2', res.data['detail'])

    def test_only_active_converted_students_without_a_workflow(self):
        old = self.student(status=self.converted, batch=self.batch, name='Findme')  # no workflow: a candidate
        started = self.student(batch=self.batch, name='Findme')
        self.convert(started)                                                     # has a workflow
        self.student(name='Findme')                                               # not Converted
        self.student(status=self.converted, name='Findme', is_active=False)       # inactive
        res = self.search(self.admin, 'findme')
        self.assertEqual(res.status_code, 200)
        self.assertEqual([r['id'] for r in res.data['results']], [old.pk])
        row = res.data['results'][0]
        self.assertEqual(row['batch_name'], 'Batch A')
        self.assertEqual(row['course_name'], 'Enrol Course')
        self.assertEqual(row['primary_mentor_name'], 'Mentor')
        self.assertFalse(any('date' in k or k.endswith('_at') for k in row))  # no conversion date exists
        self.assertIn('count', res.data)

    def test_search_by_phone_and_start(self):
        s = self.student(status=self.converted, batch=self.batch)
        res = self.search(self.admin, s.mobile[-6:])
        self.assertEqual([r['id'] for r in res.data['results']], [s.pk])
        with self.captureOnCommitCallbacks(execute=True):
            started = self.client_for(self.admin).post('/api/enrollment/workflows/start/', {'student_id': s.pk},
                                                       format='json')
        self.assertEqual(started.status_code, 201, started.content)
        self.assertEqual(self.search(self.admin, s.mobile[-6:]).data['results'], [])


class ListAndAdvanceAdditionsTests(EnrollmentTestBase):
    def test_student_has_course_and_program(self):
        s = self.student(batch=self.batch)
        self.convert(s)
        row = self.client_for(self.admin).get('/api/enrollment/workflows/').data['results'][0]
        self.assertEqual(row['student']['course_name'], 'Enrol Course')
        self.assertEqual(row['student']['program_name'], self.program.name)

    def test_several_stages(self):
        a, b, c = (self.student(batch=self.batch) for _ in range(3))
        for s in (a, b, c):
            self.convert(s)
        self.advance(self.mentor, self.wf(b), W.STAGE_MENTOR_CONTACTED)
        self.advance(self.mentor, self.wf(c), W.STAGE_MENTOR_COMPLETED)
        res = self.client_for(self.sandra).get(
            '/api/enrollment/workflows/', {'stage': 'PENDING_MENTOR,mentor_contacted,BOGUS'})
        self.assertEqual(sorted(r['student']['id'] for r in res.data['results']), sorted([a.pk, b.pk]))
        res = self.client_for(self.sandra).get('/api/enrollment/workflows/', {'stage': 'MENTOR_COMPLETED'})
        self.assertEqual([r['student']['id'] for r in res.data['results']], [c.pk])

    def test_409_carries_the_current_row(self):
        s = self.student(batch=self.batch)
        self.convert(s)
        wf = self.wf(s)
        old_version = wf.version
        self.assertEqual(self.advance(self.mentor, wf, W.STAGE_MENTOR_CONTACTED,
                                      version=old_version).status_code, 200)
        res = self.advance(self.secondary, wf, W.STAGE_MENTOR_COMPLETED, version=old_version)
        self.assertEqual(res.status_code, 409)
        self.assertIn('Someone else updated', res.data['detail'])
        self.assertEqual(res.data['current']['stage'], W.STAGE_MENTOR_CONTACTED)
        self.assertEqual(res.data['current']['allowed_moves'], [W.STAGE_MENTOR_COMPLETED])

    def test_403_has_no_current(self):
        s = self.student(batch=self.batch)
        self.convert(s)
        res = self.advance(self.sandra, self.wf(s), W.STAGE_MENTOR_CONTACTED)
        self.assertEqual(res.status_code, 403)
        self.assertNotIn('current', res.data)
