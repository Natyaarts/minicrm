"""
Working access hardening (follow-up to the lead ownership / working-access feature):

- working access opens ONLY list / retrieve / update / partial_update of a lead; every other Student action
  (permanent_delete, restore, set_credentials, destroy, payments, messages, feedback...) keeps owner/manager scope
- permanent_delete and restore are Super Admin only (owners included)
- mentor / academic roles never change a sales lead's pipeline status through interactions
- both bulk-assign endpoints notify the new and the previous owners (grouped, after commit)
- the report_working_access command is read-only and splits old (created_by NULL) and new tasks
- the working-access helper is a lazy subquery with per-request caching
"""
from io import StringIO

from django.core.management import call_command
from django.db import connection
from django.db.models import QuerySet
from django.test import override_settings
from django.test.utils import CaptureQueriesContext
from rest_framework import status

from core.models import Student
from crm.models import LeadInteraction, LeadOwnershipLog, LeadTaskItem, Task
from crm.test_lead_ownership_transfer import OwnershipTestBase, User
from crm.utils import has_working_access, working_access_lead_ids
from notifications.models import Notification

SUCCESS = range(200, 300)


class Base(OwnershipTestBase):
    def setUp(self):
        from django.core.cache import cache
        cache.clear()  # DRF throttle counters live in the LocMem cache: keep 429s out of these tests
        super().setUp()

# Every detail action of StudentViewSet except list/retrieve/update/partial_update: (method, url suffix, body)
OTHER_DETAIL_ACTIONS = [
    ('post', 'restore/', {}),
    ('post', 'set_credentials/', {'username': 'takeover_user', 'password': 'Zz123456!xy'}),
    ('post', 'permanent_delete/', {}),
    ('post', 'record_payment/', {'amount': 100}),
    ('post', 'record-payment/', {'amount': 100}),
    ('post', 'update_fee/', {'total_fee': 1000}),
    ('get', 'fee_logs/', None),
    ('get', 'payment_records/', None),
    ('post', 'edit_payment/', {'amount': 1}),
    ('post', 'delete_payment/', {}),
    ('post', 'handover_teacher/', {}),
    ('post', 'take_break/', {}),
    ('post', 'rejoin/', {}),
    ('post', 'discontinue/', {}),
    ('post', 'update_fee_details/', {'total_fee': 1000}),
    ('post', 'update-fee-details/', {'total_fee': 1000}),
    ('post', 'mark_as_paid/', {}),
    ('post', 'mark-paid/', {}),
    ('post', 'unmark-paid/', {}),
    ('get', 'payment-history/', None),
    ('post', 'send_message/', {'message': 'hi'}),
    ('post', 'mark_welcome_sent/', {}),
    ('post', 'add_feedback/', {'notes': 'x'}),
    ('post', 'feedback-recording/', {}),
    ('get', 'feedbacks/', None),
]


class WorkingAccessBase(Base):
    """B works on A's lead through an open bulk task (unticked: A stays the owner)."""

    def setUp(self):
        super().setUp()
        self.super_admin = User.objects.create_user(username='wa_super', password='pw', role='SUPER_ADMIN')
        res = self.create_lead_task([self.b], [self.lead])
        self.assertEqual(res.status_code, status.HTTP_201_CREATED, res.data)

    def url(self, suffix=''):
        return f'/api/students/{self.lead.id}/{suffix}'


class WorkingAccessActionScopeTests(WorkingAccessBase):
    def test_allowed_actions_still_work(self):
        b = self.api(self.b)
        self.assertEqual(b.get(self.url()).status_code, status.HTTP_200_OK)
        ids = [row['id'] for row in b.get('/api/students/').data.get('results', [])]
        self.assertIn(self.lead.id, ids)
        res = b.patch(self.url(), {'lead_status': 'INTERESTED'}, format='json')
        self.assertEqual(res.status_code, status.HTTP_200_OK, res.data)

    @override_settings(LOGIN_ALLOW_PLAINTEXT=True)
    def test_every_other_detail_action_is_closed_to_working_access(self):
        from django.core.cache import cache
        b = self.api(self.b)
        for method, suffix, body in OTHER_DETAIL_ACTIONS:
            cache.clear()  # many writes in one test: keep the write throttle (429) out of the result
            with self.subTest(action=suffix):
                if body is None:
                    res = getattr(b, method)(self.url(suffix))
                else:
                    res = getattr(b, method)(self.url(suffix), body, format='json')
                self.assertNotIn(res.status_code, SUCCESS, f'{suffix} -> {res.status_code}')
                self.assertIn(res.status_code, (status.HTTP_403_FORBIDDEN, status.HTTP_404_NOT_FOUND))
        self.lead.refresh_from_db()
        self.assertTrue(Student.objects.filter(pk=self.lead.pk).exists())
        self.assertEqual(self.lead.assigned_to, self.a)
        self.assertEqual(self.lead.user.username, 'own_stu_1')

    def test_permanent_delete_restore_set_credentials_destroy(self):
        b = self.api(self.b)
        self.assertIn(b.post(self.url('permanent_delete/')).status_code, (403, 404))
        self.assertIn(b.post(self.url('restore/')).status_code, (403, 404))
        with override_settings(LOGIN_ALLOW_PLAINTEXT=True):
            res = b.post(self.url('set_credentials/'), {'username': 'stolen', 'password': 'Zz123456!xy'}, format='json')
        self.assertIn(res.status_code, (403, 404))
        self.assertIn(b.delete(self.url()).status_code, (403, 404))
        self.lead.refresh_from_db()
        self.assertTrue(self.lead.is_active)
        self.assertFalse(User.objects.filter(username='stolen').exists())

    def test_working_access_ends_on_completion_for_allowed_actions_too(self):
        LeadTaskItem.objects.filter(lead=self.lead).update(is_completed=True)
        self.assertEqual(self.api(self.b).get(self.url()).status_code, status.HTTP_404_NOT_FOUND)

    def test_working_access_only_flag(self):
        res_b = self.api(self.b).get(self.url())
        self.assertTrue(res_b.data['working_access_only'])
        rows = {r['id']: r for r in self.api(self.b).get('/api/students/').data.get('results', [])}
        self.assertTrue(rows[self.lead.id]['working_access_only'])
        self.assertFalse(self.api(self.a).get(self.url()).data['working_access_only'])
        self.assertFalse(self.api(self.admin).get(self.url()).data['working_access_only'])


class SuperAdminOnlyDeleteRestoreTests(WorkingAccessBase):
    def test_owner_cannot_permanently_delete_or_restore(self):
        a = self.api(self.a)
        res = a.post(self.url('permanent_delete/'))
        self.assertEqual(res.status_code, status.HTTP_403_FORBIDDEN)
        self.assertTrue(Student.objects.filter(pk=self.lead.pk).exists())
        self.assertEqual(a.post(self.url('restore/')).status_code, status.HTTP_403_FORBIDDEN)

    def test_admin_and_manager_cannot_permanently_delete(self):
        for user in (self.admin, self.manager):
            with self.subTest(user=user.username):
                self.assertEqual(self.api(user).post(self.url('permanent_delete/')).status_code,
                                 status.HTTP_403_FORBIDDEN)
        self.assertTrue(Student.objects.filter(pk=self.lead.pk).exists())

    def test_super_admin_can_restore_and_permanently_delete(self):
        Student.objects.filter(pk=self.lead.pk).update(is_active=False)
        sa = self.api(self.super_admin)
        self.assertEqual(sa.post(self.url('restore/')).status_code, status.HTTP_200_OK)
        self.lead.refresh_from_db()
        self.assertTrue(self.lead.is_active)
        self.assertEqual(sa.post(self.url('permanent_delete/')).status_code, status.HTTP_200_OK)
        self.assertFalse(Student.objects.filter(pk=self.lead.pk).exists())


class MentorStatusChangeTests(Base):
    def setUp(self):
        super().setUp()
        self.mentor = User.objects.create_user(username='wa_mentor', password='pw', role='MENTOR')

    def post(self, user, **extra):
        body = {'student': self.lead.id, 'interaction_type': 'NOTE', 'notes': 'n'}
        body.update(extra)
        return self.api(user).post('/api/crm/interactions/', body, format='json')

    def test_mentor_cannot_change_sales_lead_status(self):
        res = self.post(self.mentor, pipeline_status='ENROLLED')
        self.assertEqual(res.status_code, status.HTTP_403_FORBIDDEN)
        self.lead.refresh_from_db()
        self.assertEqual(self.lead.lead_status, 'FOLLOW_UP')

    def test_mentor_with_an_open_task_still_cannot_change_status(self):
        Task.objects.create(title='Mentor call', student=self.lead, assigned_to=self.mentor, created_by=self.manager)
        res = self.post(self.mentor, pipeline_status='ENROLLED')
        self.assertEqual(res.status_code, status.HTTP_403_FORBIDDEN)

    def test_mentor_non_status_interaction_still_works(self):
        res = self.post(self.mentor)
        self.assertEqual(res.status_code, status.HTTP_201_CREATED, res.data)
        self.assertTrue(LeadInteraction.objects.filter(student=self.lead, author=self.mentor).exists())

    def test_academic_roles_cannot_change_status(self):
        for role in ('ACADEMIC', 'ACADEMIC_COORDINATOR', 'TEACHER'):
            with self.subTest(role=role):
                user = User.objects.create_user(username=f'wa_{role.lower()}', password='pw', role=role)
                self.assertEqual(self.post(user, pipeline_status='ENROLLED').status_code, status.HTTP_403_FORBIDDEN)

    def test_sales_owner_and_admin_unchanged(self):
        self.assertEqual(self.post(self.a, pipeline_status='INTERESTED').status_code, status.HTTP_201_CREATED)
        self.assertEqual(self.post(self.admin, pipeline_status='ENROLLED').status_code, status.HTTP_201_CREATED)


class BulkAssignNotificationTests(Base):
    def test_crm_bulk_assign_notifies_new_and_old_owners_grouped(self):
        lead2 = self.make_lead(self.a)
        lead3 = self.make_lead(self.e)
        already_b = self.make_lead(self.b)
        Notification.objects.all().delete()
        with self.captureOnCommitCallbacks(execute=True):
            res = self.api(self.manager).post('/api/crm/leads/bulk_assign/', {
                'lead_ids': [self.lead.id, lead2.id, lead3.id, already_b.id], 'sales_user_id': self.b.id,
            }, format='json')
        self.assertEqual(res.status_code, status.HTTP_200_OK, res.data)
        new_owner = Notification.objects.filter(user=self.b, title='New Lead Assigned')
        self.assertEqual(new_owner.count(), 1)
        self.assertIn('3 new leads', new_owner.get().message)
        self.assertEqual(Notification.objects.filter(user=self.a, title='Lead Moved').count(), 1)
        self.assertIn('2 of your leads', Notification.objects.get(user=self.a, title='Lead Moved').message)
        self.assertEqual(Notification.objects.filter(user=self.e, title='Lead Moved').count(), 1)
        self.assertEqual(LeadOwnershipLog.objects.filter(source=LeadOwnershipLog.SOURCE_BULK_ASSIGN).count(), 3)

    def test_student_bulk_assign_and_unassign_notify(self):
        with self.captureOnCommitCallbacks(execute=True):
            res = self.api(self.admin).post('/api/students/bulk_assign/', {
                'student_ids': [self.lead.id], 'user_id': self.c.id,
            }, format='json')
        self.assertEqual(res.status_code, status.HTTP_200_OK, res.data)
        self.assertEqual(Notification.objects.filter(user=self.c, title='New Lead Assigned').count(), 1)
        self.assertEqual(Notification.objects.filter(user=self.a, title='Lead Moved').count(), 1)

        Notification.objects.all().delete()
        with self.captureOnCommitCallbacks(execute=True):
            res = self.api(self.admin).post('/api/students/bulk_assign/', {'student_ids': [self.lead.id]}, format='json')
        self.assertEqual(res.status_code, status.HTTP_200_OK, res.data)
        moved = Notification.objects.get(user=self.c, title='Lead Moved')
        self.assertIn('unassigned', moved.message)
        self.assertFalse(Notification.objects.filter(title='New Lead Assigned').exists())
        self.lead.refresh_from_db()
        self.assertIsNone(self.lead.assigned_to)

    def test_no_notification_before_commit_or_when_nothing_changes(self):
        with self.captureOnCommitCallbacks(execute=True):
            res = self.api(self.manager).post('/api/crm/leads/bulk_assign/', {
                'lead_ids': [self.lead.id], 'sales_user_id': self.a.id,  # already A's
            }, format='json')
        self.assertEqual(res.status_code, status.HTTP_200_OK)
        self.assertFalse(Notification.objects.exists())


class ReportWorkingAccessCommandTests(Base):
    def test_report_splits_old_and_new_tasks_and_writes_nothing(self):
        old_lead = self.make_lead(self.a)
        new_lead = self.make_lead(self.a)
        bulk_lead = self.make_lead(self.e)
        own_lead = self.make_lead(self.b)
        old_task = Task.objects.create(title='old', student=old_lead, assigned_to=self.b)
        Task.objects.filter(pk=old_task.pk).update(created_by=None, source=None)
        Task.objects.create(title='new', student=new_lead, assigned_to=self.b, created_by=self.manager)
        Task.objects.create(title='own lead', student=own_lead, assigned_to=self.b, created_by=self.manager)
        Task.objects.create(title='self', student=self.lead, assigned_to=self.b, created_by=self.b)
        self.assertEqual(self.create_lead_task([self.b], [bulk_lead]).status_code, 201)

        counts_before = (Task.objects.count(), LeadTaskItem.objects.count(), Student.objects.count(),
                         LeadOwnershipLog.objects.count())
        out = StringIO()
        call_command('report_working_access', '--details', stdout=out)
        text = out.getvalue()
        row = next(line for line in text.splitlines() if line.strip().startswith(str(self.b.id)) and 'own_b' in line)
        old_n, new_n, bulk_n, total_n, only_old_n = [int(x) for x in row.split()[-5:]]
        self.assertEqual((old_n, new_n, bulk_n, total_n, only_old_n), (1, 1, 1, 3, 1))
        self.assertIn(f'user {self.b.id} only_old lead ids: {old_lead.id}', text)
        counts_after = (Task.objects.count(), LeadTaskItem.objects.count(), Student.objects.count(),
                        LeadOwnershipLog.objects.count())
        self.assertEqual(counts_before, counts_after)

    def test_report_with_no_access(self):
        out = StringIO()
        call_command('report_working_access', stdout=out)
        self.assertIn('No user gains working access', out.getvalue())


class WorkingAccessHelperTests(Base):
    def test_helper_is_a_lazy_subquery(self):
        self.create_lead_task([self.b], [self.lead])
        qs = working_access_lead_ids(self.b)
        self.assertIsInstance(qs, QuerySet)
        self.assertEqual(list(qs.values_list('pk', flat=True)), [self.lead.pk])
        self.assertTrue(has_working_access(self.b, self.lead.pk))
        self.assertFalse(has_working_access(self.c, self.lead.pk))
        self.assertFalse(has_working_access(self.b, 'not-a-number'))

    def test_per_request_cache(self):
        self.create_lead_task([self.b], [self.lead])

        class FakeRequest:
            pass
        request = FakeRequest()
        self.assertTrue(has_working_access(self.b, self.lead.pk, request))
        with CaptureQueriesContext(connection) as ctx:
            self.assertTrue(has_working_access(self.b, self.lead.pk, request))
        self.assertEqual(len(ctx.captured_queries), 0)

    def test_patch_status_query_count_with_30_task_leads(self):
        leads = [self.make_lead(self.a) for _ in range(30)]
        self.create_lead_task([self.b], leads)
        b = self.api(self.b)
        with CaptureQueriesContext(connection) as ctx:
            res = b.patch(f'/api/students/{leads[0].id}/', {'lead_status': 'INTERESTED'}, format='json')
        self.assertEqual(res.status_code, status.HTTP_200_OK, res.data)
        print(f'\n[working access] PATCH status with 30 task leads: {len(ctx.captured_queries)} queries')
        # 55 before the helper rewrite, 37 after; the guard leaves room for unrelated changes but catches an N+1
        self.assertLessEqual(len(ctx.captured_queries), 45)
