"""
Bulk ownership transfer for EXISTING open tasks: the task popup button
(POST /api/crm/lead-tasks/{id}/transfer-ownership/), the transfer_task_ownership command and its --undo,
plus the two reassign fixes (completed items keep their worker / owner).
"""
import uuid
from io import StringIO
from unittest import mock

from django.core.management import call_command
from django.core.management.base import CommandError
from rest_framework import status

from core.models import Student
from crm.models import LeadOwnershipLog, LeadTask, LeadTaskItem, Task
from crm.services import ownership
from crm.test_lead_ownership_transfer import OwnershipTestBase, User
from crm.views import LeadTaskViewSet
from notifications.models import Notification


class BulkBase(OwnershipTestBase):
    def setUp(self):
        super().setUp()
        self.marketer = User.objects.create_user(username='own_mkt', password='pw', role='MARKETER', first_name='Mark')

    def make_task(self, assignee, leads, workers=None, title='Old task', completed=()):
        task = LeadTask.objects.create(title=title, assigned_to=assignee, created_by=self.manager)
        for i, lead in enumerate(leads):
            LeadTaskItem.objects.create(task=task, lead=lead,
                                        assigned_to=(workers[i] if workers else None),
                                        is_completed=lead in completed)
        return task

    def popup(self, user, task, dry_run=False):
        body = {'dry_run': True} if dry_run else {}
        return self.api(user).post(f'/api/crm/lead-tasks/{task.id}/transfer-ownership/', body, format='json')

    def owners(self, leads):
        return {l.pk: Student.objects.get(pk=l.pk).assigned_to_id for l in leads}

    def run_cmd(self, *args):
        out = StringIO()
        with self.captureOnCommitCallbacks(execute=True):
            call_command('transfer_task_ownership', *[str(a) for a in args], stdout=out, stderr=StringIO())
        return out.getvalue()


class PopupTransferTests(BulkBase):
    def setUp(self):
        super().setUp()
        # Task assigned to B; worker B for all its items unless stated
        self.l_clean = self.lead                                   # A -> B
        self.l_unassigned = self.make_lead(None)                   # NULL -> B
        self.l_marketer = self.make_lead(self.marketer)            # MARKETER -> B
        self.l_owned = self.make_lead(self.b)                      # already B
        self.l_conflict = self.make_lead(self.a)                   # also open with C elsewhere -> conflict
        self.l_resolved = self.make_lead(self.c)                   # also open with C elsewhere, owner C -> resolved
        self.l_inactive = self.make_lead(self.a)
        Student.objects.filter(pk=self.l_inactive.pk).update(is_active=False)
        self.l_converted = self.make_lead(self.a, status_value='CONVERTED')
        self.l_dup = self.make_lead(self.a, status_value='DUPLICATE')
        self.l_done = self.make_lead(self.a)                       # completed item: not open
        self.leads = [self.l_clean, self.l_unassigned, self.l_marketer, self.l_owned, self.l_conflict,
                      self.l_resolved, self.l_inactive, self.l_converted, self.l_dup, self.l_done]
        self.task = self.make_task(self.b, self.leads, completed=[self.l_done])
        self.other = self.make_task(self.c, [self.l_conflict], title='Other open task')
        # crm.Task assigned by a manager to C: counts for the conflict check
        Task.objects.create(title='Call', student=self.l_resolved, assigned_to=self.c, created_by=self.manager)
        Notification.objects.all().delete()

    def test_dry_run_breakdown_and_saves_nothing(self):
        before = self.owners(self.leads)
        res = self.popup(self.admin, self.task, dry_run=True)
        self.assertEqual(res.status_code, status.HTTP_200_OK, res.data)
        p = res.data['transfer_preview']
        self.assertEqual(p['total'], 3)
        self.assertEqual(p['from_unassigned'], 1)
        self.assertEqual(p['from_non_sales'], 1)
        self.assertEqual(p['skipped_conflict'], 1)
        self.assertEqual(p['resolved_conflict'], 1)
        self.assertEqual(p['skipped_inactive'], 1)
        self.assertEqual(p['skipped_converted'], 1)
        self.assertEqual(p['skipped_duplicate'], 1)
        self.assertEqual(p['skipped_already_owned'], 1)
        self.assertTrue(p['message'].startswith('3 leads will move: '))
        self.assertIn('no owner today', p['message'])
        self.assertIn('non-sales user (Mark: 1)', p['message'])
        self.assertIn('1 skipped: also in another open task', p['message'])
        self.assertTrue(p['message'].endswith('Task assignee stays Bala.'), p['message'])
        self.assertEqual([c['lead_id'] for c in p['skipped_conflict_leads']], [self.l_conflict.pk])
        self.assertEqual(self.owners(self.leads), before)
        self.assertFalse(LeadOwnershipLog.objects.exists())
        self.assertFalse(Notification.objects.exists())

    def test_apply_moves_only_clean_leads_and_logs(self):
        before = self.owners(self.leads)
        with self.captureOnCommitCallbacks(execute=True):
            res = self.popup(self.admin, self.task)
        self.assertEqual(res.status_code, status.HTTP_200_OK, res.data)
        moved = {self.l_clean.pk, self.l_unassigned.pk, self.l_marketer.pk}
        after = self.owners(self.leads)
        for lead in self.leads:
            if lead.pk in moved:
                self.assertEqual(after[lead.pk], self.b.id)
            else:
                self.assertEqual(after[lead.pk], before[lead.pk], lead.pk)
        result = res.data['transfer_result']
        self.assertEqual(result['total'], 3)
        self.assertTrue(result['message'].startswith('3 leads moved: '), result['message'])
        logs = LeadOwnershipLog.objects.all()
        self.assertEqual(set(logs.values_list('lead_id', flat=True)), moved)
        batch_ids = set(logs.values_list('batch_id', flat=True))
        self.assertEqual(len(batch_ids), 1)
        self.assertEqual(str(batch_ids.pop()), result['batch_id'])
        for log in logs:
            self.assertEqual(log.source, LeadOwnershipLog.SOURCE_BULK_TASK_TRANSFER)
            self.assertEqual(log.task_id, self.task.id)
            self.assertIsNone(log.crm_task_id)
            self.assertEqual(log.changed_by, self.admin)
        # Task assignee unchanged; popup response shows the new owner
        self.task.refresh_from_db()
        self.assertEqual(self.task.assigned_to, self.b)
        owner_by_lead = {i['lead']: i['owner_name'] for i in res.data['items']}
        self.assertEqual(owner_by_lead[self.l_clean.pk], self.b.get_full_name() or self.b.username)
        # Grouped notifications: one for B, one each for the previous owners A and Mark
        self.assertEqual(Notification.objects.filter(user=self.b, title='New Lead Assigned').count(), 1)
        self.assertIn('3 new leads', Notification.objects.get(user=self.b).message)
        self.assertEqual(Notification.objects.filter(user=self.a, title='Lead Moved').count(), 1)
        self.assertEqual(Notification.objects.filter(user=self.marketer, title='Lead Moved').count(), 1)

    def test_non_manager_gets_403(self):
        res = self.popup(self.b, self.task, dry_run=True)
        self.assertEqual(res.status_code, status.HTTP_403_FORBIDDEN)
        res = self.popup(self.b, self.task)
        self.assertEqual(res.status_code, status.HTTP_403_FORBIDDEN)
        self.assertFalse(LeadOwnershipLog.objects.exists())

    def test_cap(self):
        self.assertEqual(LeadTaskViewSet.TRANSFER_OWNERSHIP_CAP, 500)
        with mock.patch.object(LeadTaskViewSet, 'TRANSFER_OWNERSHIP_CAP', 5):
            res = self.popup(self.admin, self.task, dry_run=True)
            self.assertEqual(res.status_code, status.HTTP_400_BAD_REQUEST)
            self.assertIn('transfer_task_ownership', res.data['error'])
            self.assertEqual(res.data['open_leads'], 9)
            res = self.popup(self.admin, self.task)
            self.assertEqual(res.status_code, status.HTTP_400_BAD_REQUEST)
        with mock.patch.object(LeadTaskViewSet, 'TRANSFER_OWNERSHIP_CAP', 9):
            self.assertEqual(self.popup(self.admin, self.task, dry_run=True).status_code, status.HTTP_200_OK)
        self.assertFalse(LeadOwnershipLog.objects.exists())


class TeamScopeTests(BulkBase):
    def setUp(self):
        super().setUp()
        self.tl = User.objects.create_user(username='own_tl', password='pw', role='TEAM_LEAD', first_name='Tara')
        User.objects.filter(pk__in=[self.a.id, self.b.id]).update(reports_to=self.tl)
        self.in_team = self.make_lead(self.a)          # A -> B, both in team
        self.owner_out = self.make_lead(self.e)        # E (outside) -> B
        self.worker_out = self.make_lead(self.a)       # A -> D (outside)
        self.no_owner = self.make_lead(None)           # NULL -> B
        self.task = self.make_task(self.b, [self.in_team, self.owner_out, self.worker_out, self.no_owner],
                                   workers=[self.b, self.b, self.d, self.b])
        Notification.objects.all().delete()

    def test_team_lead_limited_to_team(self):
        with self.captureOnCommitCallbacks(execute=True):
            res = self.popup(self.tl, self.task)
        self.assertEqual(res.status_code, status.HTTP_200_OK, res.data)
        self.assertEqual(res.data['transfer_result']['skipped_out_of_scope'], 2)
        after = self.owners([self.in_team, self.owner_out, self.worker_out, self.no_owner])
        self.assertEqual(after[self.in_team.pk], self.b.id)
        self.assertEqual(after[self.no_owner.pk], self.b.id)
        self.assertEqual(after[self.owner_out.pk], self.e.id)
        self.assertEqual(after[self.worker_out.pk], self.a.id)

    def test_admin_moves_everything(self):
        res = self.popup(self.admin, self.task)
        self.assertEqual(res.status_code, status.HTTP_200_OK, res.data)
        self.assertEqual(res.data['transfer_result']['total'], 4)


class CommandTests(BulkBase):
    def setUp(self):
        super().setUp()
        self.leads = [self.lead] + [self.make_lead(self.a) for _ in range(4)]   # 5 leads A -> B
        self.task = self.make_task(self.b, self.leads)
        # Single crm.Task by a manager: lead E -> C; auto follow-up and self-created ones are not selected
        self.crm_lead = self.make_lead(self.e)
        self.crm_task = Task.objects.create(title='Call back', student=self.crm_lead, assigned_to=self.c,
                                            created_by=self.manager)
        self.auto_lead = self.make_lead(self.e)
        Task.objects.create(title='Auto', student=self.auto_lead, assigned_to=self.d, created_by=self.d,
                            source=Task.SOURCE_AUTO_FOLLOWUP)
        self.self_lead = self.make_lead(self.e)
        Task.objects.create(title='Mine', student=self.self_lead, assigned_to=self.d, created_by=self.d)
        self.conv_lead = self.make_lead(self.a, status_value='ENROLLED')
        self.conv_task = self.make_task(self.c, [self.conv_lead], title='Converted lead task')
        Notification.objects.all().delete()

    def test_dry_run_saves_nothing(self):
        out = self.run_cmd('--as-user', self.admin.id)
        self.assertIn('DRY RUN', out)
        self.assertIn('Will move: 6', out)
        self.assertIn('Asha -> Bala: 5', out)
        self.assertIn('Esha -> Chitra: 1', out)
        self.assertIn('converted (use --include-converted): 1', out)
        self.assertFalse(LeadOwnershipLog.objects.exists())
        self.assertFalse(Notification.objects.exists())
        self.assertEqual(Student.objects.get(pk=self.lead.pk).assigned_to, self.a)

    def test_apply_in_batches_logs_and_notifies_once(self):
        out = self.run_cmd('--as-user', self.admin.id, '--apply', '--batch-size', 2)
        self.assertIn('Moved 6 lead(s) in 3 batch(es).', out)
        for lead in self.leads:
            self.assertEqual(Student.objects.get(pk=lead.pk).assigned_to, self.b)
        self.assertEqual(Student.objects.get(pk=self.crm_lead.pk).assigned_to, self.c)
        for lead in (self.auto_lead, self.self_lead):
            self.assertEqual(Student.objects.get(pk=lead.pk).assigned_to, self.e)
        self.assertEqual(Student.objects.get(pk=self.conv_lead.pk).assigned_to, self.a)

        logs = LeadOwnershipLog.objects.all()
        self.assertEqual(logs.count(), 6)
        batch_id = logs.first().batch_id
        self.assertIsNotNone(batch_id)
        self.assertEqual(set(logs.values_list('batch_id', flat=True)), {batch_id})
        self.assertIn(f'Batch id: {batch_id}', out)
        self.assertEqual(set(logs.values_list('source', flat=True)), {LeadOwnershipLog.SOURCE_BULK_TASK_TRANSFER})
        crm_log = logs.get(lead=self.crm_lead)
        self.assertEqual((crm_log.task_id, crm_log.crm_task_id), (None, self.crm_task.id))
        for log in logs.exclude(lead=self.crm_lead):
            self.assertEqual((log.task_id, log.crm_task_id), (self.task.id, None))
            self.assertEqual(log.changed_by, self.admin)
        # Grouped across all 3 batches: one notification per new owner / previous owner
        self.assertEqual(Notification.objects.filter(user=self.b, title='New Lead Assigned').count(), 1)
        self.assertIn('5 new leads', Notification.objects.get(user=self.b).message)
        self.assertEqual(Notification.objects.filter(user=self.c, title='New Lead Assigned').count(), 1)
        self.assertEqual(Notification.objects.filter(user=self.a, title='Lead Moved').count(), 1)
        self.assertEqual(Notification.objects.filter(user=self.e, title='Lead Moved').count(), 1)

    def test_one_transaction_per_batch(self):
        real_move = ownership._move_group
        calls = {'n': 0}

        def flaky(new_owner_id, lead_ids):
            calls['n'] += 1
            if calls['n'] == 2:
                raise RuntimeError('boom')
            return real_move(new_owner_id, lead_ids)

        with mock.patch.object(ownership, '_move_group', side_effect=flaky):
            out = self.run_cmd('--as-user', self.admin.id, '--apply', '--batch-size', 2, '--task', self.task.id)
        self.assertIn('Moved 2 lead(s) in 1 batch(es).', out)
        moved = [l for l in self.leads if Student.objects.get(pk=l.pk).assigned_to_id == self.b.id]
        self.assertEqual(len(moved), 2)
        self.assertEqual(LeadOwnershipLog.objects.count(), 2)

    def test_filters(self):
        out = self.run_cmd('--as-user', self.admin.id, '--task', self.task.id)
        self.assertIn('Will move: 5', out)
        out = self.run_cmd('--as-user', self.admin.id, '--worker', self.c.id)
        self.assertIn('Will move: 1', out)
        out = self.run_cmd('--as-user', self.admin.id, '--owner', self.e.id)
        self.assertIn('Will move: 1', out)
        out = self.run_cmd('--as-user', self.admin.id, '--created-before', '2000-01-01')
        self.assertIn('Will move: 0', out)

    def test_include_converted_flag(self):
        self.run_cmd('--as-user', self.admin.id, '--apply', '--task', self.conv_task.id)
        self.assertEqual(Student.objects.get(pk=self.conv_lead.pk).assigned_to, self.a)
        self.run_cmd('--as-user', self.admin.id, '--apply', '--task', self.conv_task.id, '--include-converted')
        self.assertEqual(Student.objects.get(pk=self.conv_lead.pk).assigned_to, self.c)

    def test_as_user_must_be_manager(self):
        with self.assertRaises(CommandError):
            self.run_cmd('--as-user', self.b.id)

    def test_undo_restores_only_unchanged_leads(self):
        self.run_cmd('--as-user', self.admin.id, '--apply', '--task', self.task.id)
        batch_id = LeadOwnershipLog.objects.first().batch_id
        # Someone moves one lead on afterwards: undo must leave it alone
        changed = self.leads[0]
        Student.objects.filter(pk=changed.pk).update(assigned_to=self.d)
        Notification.objects.all().delete()

        out = self.run_cmd('--as-user', self.admin.id, '--undo', batch_id)
        self.assertIn('Will restore: 4', out)
        self.assertEqual(Student.objects.get(pk=self.leads[1].pk).assigned_to, self.b)  # dry run
        self.assertFalse(LeadOwnershipLog.objects.filter(source=LeadOwnershipLog.SOURCE_BULK_UNDO).exists())

        out = self.run_cmd('--as-user', self.admin.id, '--undo', batch_id, '--apply', '--batch-size', 3)
        self.assertIn('Restored: 4', out)
        self.assertIn(f'lead {changed.pk}', out)
        self.assertEqual(Student.objects.get(pk=changed.pk).assigned_to, self.d)
        for lead in self.leads[1:]:
            self.assertEqual(Student.objects.get(pk=lead.pk).assigned_to, self.a)
        undo_logs = LeadOwnershipLog.objects.filter(source=LeadOwnershipLog.SOURCE_BULK_UNDO)
        self.assertEqual(undo_logs.count(), 4)
        self.assertEqual(len(set(undo_logs.values_list('batch_id', flat=True))), 1)
        self.assertNotEqual(undo_logs.first().batch_id, batch_id)
        for log in undo_logs:
            self.assertEqual((log.old_owner_id, log.new_owner_id, log.task_id), (self.b.id, self.a.id, self.task.id))
        self.assertEqual(Notification.objects.filter(user=self.a, title='New Lead Assigned').count(), 1)
        self.assertEqual(Notification.objects.filter(user=self.b, title='Lead Moved').count(), 1)

    def test_undo_unknown_batch(self):
        with self.assertRaises(CommandError):
            self.run_cmd('--as-user', self.admin.id, '--undo', uuid.uuid4())


class CollectPairsTests(BulkBase):
    def test_owner_is_one_of_the_workers_resolved_not_moved(self):
        lead = self.make_lead(self.c)
        self.make_task(self.b, [lead])
        self.make_task(self.c, [lead])
        res = ownership.collect_open_task_pairs()
        self.assertEqual(res['pairs'], [])
        self.assertEqual([r['lead_id'] for r in res['skipped']['resolved']], [lead.pk])

    def test_completed_item_does_not_count_as_conflict(self):
        lead = self.make_lead(self.a)
        task = self.make_task(self.b, [lead])
        self.make_task(self.c, [lead], completed=[lead])
        res = ownership.collect_open_task_pairs(lead_task_ids=[task.id])
        self.assertEqual([(p[0].pk, p[1].pk) for p in res['pairs']], [(lead.pk, self.b.id)])

    def test_item_worker_overrides_task_assignee(self):
        lead = self.make_lead(self.a)
        task = self.make_task(self.b, [lead], workers=[self.d])
        res = ownership.collect_open_task_pairs(lead_task_ids=[task.id])
        self.assertEqual(res['pairs'][0][1], self.d)

    def test_old_two_tuple_pairs_still_work(self):
        with self.captureOnCommitCallbacks(execute=True):
            result = ownership.apply_transfer([(self.lead, self.b)], changed_by=self.manager)
        self.assertEqual(result['total'], 1)
        log = LeadOwnershipLog.objects.get()
        self.assertEqual((log.source, log.batch_id, log.task_id), (LeadOwnershipLog.SOURCE_TASK_TRANSFER, None, None))


class ReassignFixTests(BulkBase):
    def setUp(self):
        super().setUp()
        self.l_open = self.lead
        self.l_done = self.make_lead(self.a)
        self.task = self.make_task(self.b, [self.l_open, self.l_done], workers=[self.b, self.b],
                                   completed=[self.l_done])

    def test_whole_task_reassign_keeps_completed_items_worker(self):
        res = self.api(self.manager).post(f'/api/crm/lead-tasks/{self.task.id}/reassign/',
                                          {'new_assignee_id': self.c.id}, format='json')
        self.assertEqual(res.status_code, status.HTTP_200_OK, res.data)
        self.assertEqual(LeadTaskItem.objects.get(task=self.task, lead=self.l_open).assigned_to, self.c)
        self.assertEqual(LeadTaskItem.objects.get(task=self.task, lead=self.l_done).assigned_to, self.b)

    def test_single_lead_reassign_on_completed_item_does_not_transfer(self):
        url = f'/api/crm/lead-tasks/{self.task.id}/reassign/'
        body = {'new_assignee_id': self.c.id, 'lead_id': self.l_done.id, 'transfer_ownership': True}
        res_dry = self.api(self.manager).post(url, {**body, 'dry_run': True}, format='json')
        self.assertEqual(res_dry.status_code, status.HTTP_200_OK, res_dry.data)
        self.assertEqual(res_dry.data['transfer_preview']['total'], 0)
        res = self.api(self.manager).post(url, body, format='json')
        self.assertEqual(res.status_code, status.HTTP_200_OK, res.data)
        self.assertEqual(Student.objects.get(pk=self.l_done.pk).assigned_to, self.a)
        self.assertFalse(LeadOwnershipLog.objects.exists())

    def test_single_lead_reassign_on_open_item_still_transfers(self):
        res = self.api(self.manager).post(f'/api/crm/lead-tasks/{self.task.id}/reassign/', {
            'new_assignee_id': self.c.id, 'lead_id': self.l_open.id, 'transfer_ownership': True,
        }, format='json')
        self.assertEqual(res.status_code, status.HTTP_200_OK, res.data)
        self.assertEqual(Student.objects.get(pk=self.l_open.pk).assigned_to, self.c)
