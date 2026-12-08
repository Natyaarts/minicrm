"""
Tasks on leads owned by someone else: working access (default) and the optional ownership transfer.

Unticked (default): the owner keeps the lead; the task assignee gets working access while the task is open
(view, timeline, status, notes, log interactions), but cannot edit other fields, change the owner or hear the
owner's recordings. Ticked: each lead moves to its own worker, atomically, with a LeadOwnershipLog row per moved
lead and grouped notifications.
"""
from unittest import mock

from django.contrib.auth import get_user_model
from django.test import TestCase
from rest_framework import status
from rest_framework.test import APIClient

from core.models import Program, Student
from crm.models import LeadInteraction, LeadOwnershipLog, LeadTask, LeadTaskItem, Task
from notifications.models import Notification
from users.models import RolePermission

User = get_user_model()


class OwnershipTestBase(TestCase):
    def setUp(self):
        for mod in ['SALES', 'CRM_DASHBOARD', 'CRM_PIPELINE', 'CRM_LEADS_TABLE', 'CRM_TASKS']:
            for role in ['SALES', 'ADMIN']:
                RolePermission.objects.get_or_create(
                    role=role, module=mod,
                    defaults={'can_view': True, 'can_add': True, 'can_edit': True, 'can_delete': True},
                )

        self.admin = User.objects.create_user(username='own_admin', password='pw', role='ADMIN', is_staff=True)
        self.manager = User.objects.create_user(username='own_manager', password='pw', role='SALES_LEAD',
                                                first_name='Mona', last_name='Manager')
        self.a = User.objects.create_user(username='own_a', password='pw', role='SALES', first_name='Asha')
        self.b = User.objects.create_user(username='own_b', password='pw', role='SALES', first_name='Bala')
        self.c = User.objects.create_user(username='own_c', password='pw', role='SALES', first_name='Chitra')
        self.d = User.objects.create_user(username='own_d', password='pw', role='SALES', first_name='Dev')
        self.e = User.objects.create_user(username='own_e', password='pw', role='SALES', first_name='Esha')
        self.random = User.objects.create_user(username='own_random', password='pw', role='SALES', first_name='Ravi')

        self.program = Program.objects.create(name='Ownership Program')
        self._n = 0
        self.lead = self.make_lead(self.a, 'Lead', 'One')
        Notification.objects.all().delete()

    def make_lead(self, owner, first='Lead', last=None, status_value='FOLLOW_UP'):
        self._n += 1
        u = User.objects.create_user(username=f'own_stu_{self._n}', password='pw', role='STUDENT')
        return Student.objects.create(
            user=u, crm_student_id=f'OWN-{self._n:04d}', program_type=self.program,
            first_name=first, last_name=last or str(self._n), mobile=f'+91900000{self._n:04d}',
            email=f'own{self._n}@example.com', lead_status=status_value, assigned_to=owner,
        )

    def api(self, user):
        client = APIClient()
        client.force_authenticate(user=user)
        return client

    def create_lead_task(self, assignees, leads, transfer=False, dry_run=False, title='Re-engage'):
        payload = {
            'title': title,
            'assigned_to_ids': [u.id for u in assignees],
            'lead_ids': [l.id for l in leads],
        }
        if transfer:
            payload['transfer_ownership'] = True
        if dry_run:
            payload['dry_run'] = True
        return self.api(self.manager).post('/api/crm/lead-tasks/', payload, format='json')


class WorkingAccessTests(OwnershipTestBase):
    """Unticked (default): A keeps the lead, B gets working access while B's task is open."""

    def setUp(self):
        super().setUp()
        res = self.create_lead_task([self.b], [self.lead])
        self.assertEqual(res.status_code, status.HTTP_201_CREATED, res.data)
        self.task_id = res.data['id']

    def test_owner_stays_a(self):
        self.lead.refresh_from_db()
        self.assertEqual(self.lead.assigned_to, self.a)
        self.assertFalse(LeadOwnershipLog.objects.exists())

    def test_b_can_view_lead_and_list_it(self):
        b = self.api(self.b)
        res = b.get(f'/api/students/{self.lead.id}/')
        self.assertEqual(res.status_code, status.HTTP_200_OK)
        res_list = b.get('/api/students/')
        ids = [row['id'] for row in res_list.data.get('results', res_list.data)]
        self.assertIn(self.lead.id, ids)

    def test_unrelated_user_still_gets_404(self):
        res = self.api(self.random).get(f'/api/students/{self.lead.id}/')
        self.assertEqual(res.status_code, status.HTTP_404_NOT_FOUND)

    def test_b_can_change_status_and_notes(self):
        res = self.api(self.b).patch(f'/api/students/{self.lead.id}/',
                                     {'lead_status': 'INTERESTED', 'cre_update': 'Spoke to parent'}, format='json')
        self.assertEqual(res.status_code, status.HTTP_200_OK, res.data)
        self.lead.refresh_from_db()
        self.assertEqual(self.lead.lead_status, 'INTERESTED')
        self.assertEqual(self.lead.cre_update, 'Spoke to parent')
        self.assertEqual(self.lead.assigned_to, self.a)

    def test_b_cannot_edit_other_fields(self):
        res = self.api(self.b).patch(f'/api/students/{self.lead.id}/', {'first_name': 'Hacked'}, format='json')
        self.assertEqual(res.status_code, status.HTTP_403_FORBIDDEN)
        res_mixed = self.api(self.b).patch(f'/api/students/{self.lead.id}/',
                                           {'lead_status': 'INTERESTED', 'email': 'x@example.com'}, format='json')
        self.assertEqual(res_mixed.status_code, status.HTTP_403_FORBIDDEN)
        self.lead.refresh_from_db()
        self.assertEqual(self.lead.first_name, 'Lead')
        self.assertEqual(self.lead.lead_status, 'FOLLOW_UP')

    def test_b_cannot_change_owner(self):
        res = self.api(self.b).patch(f'/api/students/{self.lead.id}/', {'assigned_to': self.b.id}, format='json')
        self.assertEqual(res.status_code, status.HTTP_403_FORBIDDEN)
        self.lead.refresh_from_db()
        self.assertEqual(self.lead.assigned_to, self.a)

    def test_b_cannot_put_whole_lead(self):
        res = self.api(self.b).put(f'/api/students/{self.lead.id}/', {'lead_status': 'INTERESTED'}, format='json')
        self.assertEqual(res.status_code, status.HTTP_403_FORBIDDEN)

    def test_access_ends_after_task_completed(self):
        b = self.api(self.b)
        res = b.post(f'/api/crm/lead-tasks/{self.task_id}/update-lead/',
                     {'lead_id': self.lead.id, 'is_completed': True}, format='json')
        self.assertEqual(res.status_code, status.HTTP_200_OK)
        self.assertEqual(b.get(f'/api/students/{self.lead.id}/').status_code, status.HTTP_404_NOT_FOUND)
        res_patch = b.patch(f'/api/students/{self.lead.id}/', {'lead_status': 'INTERESTED'}, format='json')
        self.assertEqual(res_patch.status_code, status.HTTP_404_NOT_FOUND)

    def test_b_sees_full_timeline_but_not_a_recordings(self):
        a_call = LeadInteraction.objects.create(
            student=self.lead, author=self.a, interaction_type='CALL', call_status='CONNECTED',
            call_duration=60, recording_url='https://rec.example.com/a.mp3', notes='A call',
        )
        a_note = LeadInteraction.objects.create(student=self.lead, author=self.a, interaction_type='NOTE', notes='A note')
        b_call = LeadInteraction.objects.create(
            student=self.lead, author=self.b, interaction_type='CALL', call_status='CONNECTED',
            call_duration=30, recording_url='https://rec.example.com/b.mp3', notes='B call',
        )
        res = self.api(self.b).get(f'/api/crm/interactions/?student_id={self.lead.id}')
        self.assertEqual(res.status_code, status.HTTP_200_OK)
        rows = {r['id']: r for r in res.data.get('results', res.data)}
        self.assertIn(a_call.id, rows)
        self.assertIn(a_note.id, rows)
        self.assertIn(b_call.id, rows)
        self.assertIsNone(rows[a_call.id]['recording_url'])
        self.assertIsNone(rows[a_call.id]['recording_file_or_url'])
        self.assertTrue(rows[a_call.id]['recording_hidden'])
        self.assertEqual(rows[b_call.id]['recording_url'], 'https://rec.example.com/b.mp3')

        # The owner still hears their own recording
        res_a = self.api(self.a).get(f'/api/crm/interactions/?student_id={self.lead.id}')
        rows_a = {r['id']: r for r in res_a.data.get('results', res_a.data)}
        self.assertEqual(rows_a[a_call.id]['recording_url'], 'https://rec.example.com/a.mp3')

    def test_smartflo_recordings_stay_owner_only(self):
        # Smartflo recordings are gated by visible_leads (owner-only), which working access does not widen
        from telephony.access import visible_leads
        self.assertFalse(visible_leads(self.b).filter(pk=self.lead.pk).exists())
        self.assertTrue(visible_leads(self.a).filter(pk=self.lead.pk).exists())

    def test_b_can_log_interaction_with_status(self):
        res = self.api(self.b).post('/api/crm/interactions/', {
            'student': self.lead.id, 'interaction_type': 'NOTE', 'notes': 'Called back',
            'pipeline_status': 'INTERESTED',
        }, format='json')
        self.assertEqual(res.status_code, status.HTTP_201_CREATED, res.data)
        self.lead.refresh_from_db()
        self.assertEqual(self.lead.lead_status, 'INTERESTED')
        self.assertEqual(self.lead.assigned_to, self.a)


class SingleTaskWorkingAccessTests(OwnershipTestBase):
    def test_pending_crm_task_grants_access_until_completed(self):
        res = self.api(self.manager).post('/api/crm/tasks/', {
            'title': 'Call back', 'student': self.lead.id, 'assigned_to': self.b.id, 'status': 'PENDING',
        }, format='json')
        self.assertEqual(res.status_code, status.HTTP_201_CREATED, res.data)
        b = self.api(self.b)
        self.assertEqual(b.get(f'/api/students/{self.lead.id}/').status_code, status.HTTP_200_OK)
        self.lead.refresh_from_db()
        self.assertEqual(self.lead.assigned_to, self.a)

        Task.objects.filter(pk=res.data['id']).update(status='COMPLETED')
        self.assertEqual(b.get(f'/api/students/{self.lead.id}/').status_code, status.HTTP_404_NOT_FOUND)

    def test_self_created_task_does_not_grant_access(self):
        b = self.api(self.b)
        res = b.post('/api/crm/tasks/', {
            'title': 'Sneaky', 'student': self.lead.id, 'assigned_to': self.b.id, 'status': 'PENDING',
        }, format='json')
        self.assertEqual(res.status_code, status.HTTP_201_CREATED)
        self.assertEqual(b.get(f'/api/students/{self.lead.id}/').status_code, status.HTTP_404_NOT_FOUND)

    def test_non_owner_cannot_hand_someone_elses_lead_to_a_colleague(self):
        res = self.api(self.random).post('/api/crm/tasks/', {
            'title': 'Grant', 'student': self.lead.id, 'assigned_to': self.b.id, 'status': 'PENDING',
        }, format='json')
        self.assertEqual(res.status_code, status.HTTP_403_FORBIDDEN)
        self.assertEqual(self.api(self.b).get(f'/api/students/{self.lead.id}/').status_code,
                         status.HTTP_404_NOT_FOUND)


class TickedSingleTaskTests(OwnershipTestBase):
    def test_transfer_moves_owner_logs_and_notifies(self):
        with self.captureOnCommitCallbacks(execute=True):
            res = self.api(self.manager).post('/api/crm/tasks/', {
                'title': 'Take over', 'student': self.lead.id, 'assigned_to': self.b.id,
                'status': 'PENDING', 'transfer_ownership': True,
            }, format='json')
        self.assertEqual(res.status_code, status.HTTP_201_CREATED, res.data)
        self.lead.refresh_from_db()
        self.assertEqual(self.lead.assigned_to, self.b)

        log = LeadOwnershipLog.objects.get(lead=self.lead)
        self.assertEqual(log.old_owner, self.a)
        self.assertEqual(log.new_owner, self.b)
        self.assertEqual(log.changed_by, self.manager)
        self.assertEqual(log.source, LeadOwnershipLog.SOURCE_TASK_TRANSFER)
        self.assertEqual(log.crm_task_id, res.data['id'])

        self.assertEqual(Notification.objects.filter(user=self.b, title='New Lead Assigned').count(), 1)
        self.assertEqual(Notification.objects.filter(user=self.a, title='Lead Moved').count(), 1)

    def test_dry_run_returns_breakdown_and_changes_nothing(self):
        res = self.api(self.manager).post('/api/crm/tasks/', {
            'title': 'Take over', 'student': self.lead.id, 'assigned_to': self.b.id,
            'transfer_ownership': True, 'dry_run': True,
        }, format='json')
        self.assertEqual(res.status_code, status.HTTP_200_OK, res.data)
        self.assertTrue(res.data['dry_run'])
        self.assertEqual(res.data['transfer_preview']['total'], 1)
        self.assertIn('1 lead will move: 1 from Asha', res.data['transfer_preview']['message'])
        self.assertFalse(Task.objects.exists())
        self.lead.refresh_from_db()
        self.assertEqual(self.lead.assigned_to, self.a)

    def test_non_manager_cannot_tick_transfer(self):
        res = self.api(self.a).post('/api/crm/tasks/', {
            'title': 'Mine', 'student': self.lead.id, 'assigned_to': self.b.id,
            'transfer_ownership': True,
        }, format='json')
        self.assertEqual(res.status_code, status.HTTP_403_FORBIDDEN)
        self.assertFalse(Task.objects.exists())
        self.lead.refresh_from_db()
        self.assertEqual(self.lead.assigned_to, self.a)

    def test_non_manager_cannot_tick_transfer_on_update(self):
        task = Task.objects.create(title='T', student=self.lead, assigned_to=self.a, created_by=self.a)
        res = self.api(self.a).patch(f'/api/crm/tasks/{task.id}/', {
            'assigned_to': self.b.id, 'transfer_ownership': True,
        }, format='json')
        self.assertEqual(res.status_code, status.HTTP_403_FORBIDDEN)
        self.lead.refresh_from_db()
        self.assertEqual(self.lead.assigned_to, self.a)

    def test_manager_reassigning_single_task_with_transfer(self):
        task = Task.objects.create(title='T', student=self.lead, assigned_to=self.b, created_by=self.manager)
        res = self.api(self.manager).patch(f'/api/crm/tasks/{task.id}/', {
            'assigned_to': self.c.id, 'transfer_ownership': True,
        }, format='json')
        self.assertEqual(res.status_code, status.HTTP_200_OK, res.data)
        self.lead.refresh_from_db()
        self.assertEqual(self.lead.assigned_to, self.c)
        self.assertEqual(LeadOwnershipLog.objects.filter(lead=self.lead, new_owner=self.c).count(), 1)


class TickedBulkTaskTests(OwnershipTestBase):
    """Bulk task split across B, C and D: every lead goes to its own worker."""

    def setUp(self):
        super().setUp()
        # 6 leads, split 2/2/2 in order: [0,1] -> B, [2,3] -> C, [4,5] -> D
        self.leads = [
            self.lead,                          # A -> B
            self.make_lead(self.e),             # E -> B
            self.make_lead(self.c),             # already C -> skipped
            self.make_lead(self.a),             # A -> C
            self.make_lead(self.e),             # E -> D
            self.make_lead(None),               # unassigned -> D
        ]
        self.expected = [self.b, self.b, self.c, self.c, self.d, self.d]
        # Creating leads with an owner fires the existing "New Lead Assigned" signal: count only the transfer's
        Notification.objects.all().delete()

    def test_each_lead_goes_to_its_own_worker(self):
        with self.captureOnCommitCallbacks(execute=True):
            res = self.create_lead_task([self.b, self.c, self.d], self.leads, transfer=True)
        self.assertEqual(res.status_code, status.HTTP_201_CREATED, res.data)

        task = LeadTask.objects.get(pk=res.data['id'])
        for lead, worker in zip(self.leads, self.expected):
            lead.refresh_from_db()
            item = LeadTaskItem.objects.get(task=task, lead=lead)
            self.assertEqual(item.assigned_to, worker)
            self.assertEqual(lead.assigned_to, worker, f'lead {lead.pk}')

        # Log rows for every moved lead (5), none for the lead C already owned
        logs = LeadOwnershipLog.objects.filter(task=task)
        self.assertEqual(logs.count(), 5)
        self.assertFalse(logs.filter(lead=self.leads[2]).exists())
        for log in logs:
            item = LeadTaskItem.objects.get(task=task, lead_id=log.lead_id)
            self.assertEqual(log.new_owner_id, item.assigned_to_id)
            self.assertEqual(log.source, LeadOwnershipLog.SOURCE_TASK_TRANSFER)
            self.assertEqual(log.changed_by, self.manager)
        self.assertEqual(logs.get(lead=self.leads[5]).old_owner, None)

        # One grouped notification per new owner, one per previous owner
        self.assertEqual(Notification.objects.filter(user=self.b, title='New Lead Assigned').count(), 1)
        self.assertEqual(Notification.objects.filter(user=self.c, title='New Lead Assigned').count(), 1)
        self.assertEqual(Notification.objects.filter(user=self.d, title='New Lead Assigned').count(), 1)
        self.assertEqual(Notification.objects.filter(user=self.a, title='Lead Moved').count(), 1)
        self.assertEqual(Notification.objects.filter(user=self.e, title='Lead Moved').count(), 1)
        self.assertIn('2 new leads', Notification.objects.get(user=self.b, title='New Lead Assigned').message)
        self.assertEqual(res.data['transfer_result']['total'], 5)

    def test_dry_run_breakdown(self):
        res = self.create_lead_task([self.b, self.c, self.d], self.leads, transfer=True, dry_run=True)
        self.assertEqual(res.status_code, status.HTTP_200_OK, res.data)
        preview = res.data['transfer_preview']
        self.assertEqual(preview['total'], 5)
        self.assertEqual(preview['skipped_already_owned'], 1)
        from_counts = {row['user_id']: row['count'] for row in preview['from_owners']}
        self.assertEqual(from_counts, {self.a.id: 2, self.e.id: 2, None: 1})
        to_counts = {row['user_id']: row['count'] for row in preview['to_owners']}
        self.assertEqual(to_counts, {self.b.id: 2, self.c.id: 1, self.d.id: 2})
        self.assertTrue(preview['message'].startswith('5 leads will move: '))
        self.assertFalse(LeadTask.objects.exists())
        self.assertFalse(LeadOwnershipLog.objects.exists())

    def test_forced_failure_mid_way_rolls_back_everything(self):
        from crm.services import ownership
        real_move = ownership._move_group
        calls = {'n': 0}

        def flaky(new_owner_id, lead_ids):
            calls['n'] += 1
            if calls['n'] == 2:
                raise RuntimeError('database went away')
            return real_move(new_owner_id, lead_ids)

        before = {l.pk: l.assigned_to_id for l in self.leads}
        with mock.patch.object(ownership, '_move_group', side_effect=flaky):
            res = self.create_lead_task([self.b, self.c, self.d], self.leads, transfer=True)
        self.assertEqual(res.status_code, status.HTTP_500_INTERNAL_SERVER_ERROR)
        self.assertEqual(calls['n'], 2)  # the first group had really been moved before the failure
        after = dict(Student.objects.filter(pk__in=before).values_list('pk', 'assigned_to_id'))
        self.assertEqual(after, before)
        self.assertFalse(LeadOwnershipLog.objects.exists())
        self.assertFalse(LeadTask.objects.exists())
        self.assertFalse(Notification.objects.filter(title__in=['New Lead Assigned', 'Lead Moved']).exists())

    def test_unticked_bulk_task_keeps_owners(self):
        before = {l.pk: l.assigned_to_id for l in self.leads}
        res = self.create_lead_task([self.b, self.c, self.d], self.leads)
        self.assertEqual(res.status_code, status.HTTP_201_CREATED)
        after = dict(Student.objects.filter(pk__in=before).values_list('pk', 'assigned_to_id'))
        self.assertEqual(after, before)
        self.assertFalse(LeadOwnershipLog.objects.exists())

    def test_reassign_with_transfer_moves_open_items_only(self):
        res = self.create_lead_task([self.b], self.leads[:2])
        task = LeadTask.objects.get(pk=res.data['id'])
        LeadTaskItem.objects.filter(task=task, lead=self.leads[1]).update(is_completed=True)

        manager = self.api(self.manager)
        res_preview = manager.post(f'/api/crm/lead-tasks/{task.id}/reassign/',
                                   {'new_assignee_id': self.c.id, 'transfer_ownership': True, 'dry_run': True},
                                   format='json')
        self.assertEqual(res_preview.status_code, status.HTTP_200_OK)
        self.assertEqual(res_preview.data['transfer_preview']['total'], 1)
        task.refresh_from_db()
        self.assertEqual(task.assigned_to, self.b)

        res_go = manager.post(f'/api/crm/lead-tasks/{task.id}/reassign/',
                              {'new_assignee_id': self.c.id, 'transfer_ownership': True}, format='json')
        self.assertEqual(res_go.status_code, status.HTTP_200_OK, res_go.data)
        self.leads[0].refresh_from_db()
        self.leads[1].refresh_from_db()
        self.assertEqual(self.leads[0].assigned_to, self.c)
        self.assertEqual(self.leads[1].assigned_to, self.e)  # completed item: owner untouched
        self.assertEqual(LeadOwnershipLog.objects.filter(task=task).count(), 1)

    def test_reassign_single_lead_with_transfer(self):
        res = self.create_lead_task([self.b], self.leads[:2])
        task_id = res.data['id']
        res_go = self.api(self.manager).post(f'/api/crm/lead-tasks/{task_id}/reassign/', {
            'new_assignee_id': self.d.id, 'lead_id': self.leads[1].id, 'transfer_ownership': True,
        }, format='json')
        self.assertEqual(res_go.status_code, status.HTTP_200_OK, res_go.data)
        self.leads[0].refresh_from_db()
        self.leads[1].refresh_from_db()
        self.assertEqual(self.leads[0].assigned_to, self.a)
        self.assertEqual(self.leads[1].assigned_to, self.d)

    def test_non_manager_cannot_tick_transfer_on_bulk_task(self):
        res = self.api(self.a).post('/api/crm/lead-tasks/', {
            'title': 'X', 'assigned_to_ids': [self.b.id], 'lead_ids': [self.lead.id], 'transfer_ownership': True,
        }, format='json')
        self.assertEqual(res.status_code, status.HTTP_403_FORBIDDEN)
        self.lead.refresh_from_db()
        self.assertEqual(self.lead.assigned_to, self.a)


class HardeningTests(OwnershipTestBase):
    def test_random_user_cannot_change_status_via_interactions(self):
        res = self.api(self.random).post('/api/crm/interactions/', {
            'student': self.lead.id, 'interaction_type': 'NOTE', 'notes': 'x', 'pipeline_status': 'ENROLLED',
        }, format='json')
        self.assertEqual(res.status_code, status.HTTP_403_FORBIDDEN)
        self.lead.refresh_from_db()
        self.assertEqual(self.lead.lead_status, 'FOLLOW_UP')
        self.assertFalse(LeadInteraction.objects.filter(student=self.lead).exists())

    def test_random_user_cannot_change_status_via_phone_matched_call(self):
        res = self.api(self.random).post('/api/crm/interactions/', {
            'customer_number': self.lead.mobile, 'interaction_type': 'CALL', 'call_duration': 20,
            'pipeline_status': 'ENROLLED',
        }, format='json')
        self.assertEqual(res.status_code, status.HTTP_403_FORBIDDEN)
        self.lead.refresh_from_db()
        self.assertEqual(self.lead.lead_status, 'FOLLOW_UP')

    def test_random_user_cannot_change_status_via_interaction_update(self):
        own = LeadInteraction.objects.create(student=self.lead, author=self.a, interaction_type='NOTE', notes='n')
        res = self.api(self.random).patch(f'/api/crm/interactions/{own.id}/', {'pipeline_status': 'ENROLLED'},
                                          format='json')
        self.assertIn(res.status_code, [status.HTTP_403_FORBIDDEN, status.HTTP_404_NOT_FOUND])
        # Even an interaction the random user authored cannot be used to move someone else's lead
        theirs = LeadInteraction.objects.create(student=self.lead, author=self.random, interaction_type='NOTE')
        res2 = self.api(self.random).patch(f'/api/crm/interactions/{theirs.id}/', {'pipeline_status': 'ENROLLED'},
                                           format='json')
        self.assertEqual(res2.status_code, status.HTTP_403_FORBIDDEN)
        self.lead.refresh_from_db()
        self.assertEqual(self.lead.lead_status, 'FOLLOW_UP')

    def test_owner_and_manager_can_still_change_status_via_interactions(self):
        res = self.api(self.a).post('/api/crm/interactions/', {
            'student': self.lead.id, 'interaction_type': 'NOTE', 'pipeline_status': 'INTERESTED',
        }, format='json')
        self.assertEqual(res.status_code, status.HTTP_201_CREATED)
        res2 = self.api(self.manager).post('/api/crm/interactions/', {
            'student': self.lead.id, 'interaction_type': 'NOTE', 'pipeline_status': 'ENROLLED',
        }, format='json')
        self.assertEqual(res2.status_code, status.HTTP_201_CREATED)
        self.lead.refresh_from_db()
        self.assertEqual(self.lead.lead_status, 'ENROLLED')

    def test_non_manager_cannot_change_assigned_to(self):
        res = self.api(self.a).patch(f'/api/students/{self.lead.id}/',
                                     {'assigned_to': self.b.id, 'first_name': 'Renamed'}, format='json')
        self.assertEqual(res.status_code, status.HTTP_200_OK, res.data)
        self.lead.refresh_from_db()
        self.assertEqual(self.lead.assigned_to, self.a)  # ignored: read-only for non-managers
        self.assertEqual(self.lead.first_name, 'Renamed')
        self.assertFalse(LeadOwnershipLog.objects.exists())

    def test_manager_edit_form_owner_change_is_logged(self):
        res = self.api(self.admin).patch(f'/api/students/{self.lead.id}/', {'assigned_to': self.b.id}, format='json')
        self.assertEqual(res.status_code, status.HTTP_200_OK, res.data)
        self.lead.refresh_from_db()
        self.assertEqual(self.lead.assigned_to, self.b)
        log = LeadOwnershipLog.objects.get(lead=self.lead)
        self.assertEqual((log.old_owner, log.new_owner, log.changed_by, log.source),
                         (self.a, self.b, self.admin, LeadOwnershipLog.SOURCE_EDIT_FORM))

    def test_bulk_assign_is_logged(self):
        other = self.make_lead(self.b)
        res = self.api(self.manager).post('/api/crm/leads/bulk_assign/', {
            'lead_ids': [self.lead.id, other.id], 'sales_user_id': self.b.id,
        }, format='json')
        self.assertEqual(res.status_code, status.HTTP_200_OK, res.data)
        logs = LeadOwnershipLog.objects.filter(source=LeadOwnershipLog.SOURCE_BULK_ASSIGN)
        self.assertEqual(logs.count(), 1)  # `other` was already B's
        self.assertEqual((logs[0].lead_id, logs[0].old_owner, logs[0].new_owner), (self.lead.id, self.a, self.b))

    def test_student_bulk_assign_action_is_logged(self):
        res = self.api(self.admin).post('/api/students/bulk_assign/', {
            'student_ids': [self.lead.id], 'user_id': self.c.id,
        }, format='json')
        self.assertEqual(res.status_code, status.HTTP_200_OK, res.data)
        log = LeadOwnershipLog.objects.get(lead=self.lead)
        self.assertEqual((log.old_owner, log.new_owner, log.source), (self.a, self.c, LeadOwnershipLog.SOURCE_BULK_ASSIGN))
