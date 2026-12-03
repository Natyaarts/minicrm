"""SUPER_ADMIN Smartflo agents page: /api/telephony/agents/."""
import datetime

from django.core.files.base import ContentFile
from django.test import override_settings
from django.utils import timezone

from crm.models import LeadInteraction
from telephony.models import SmartfloCall, TelephonyAgent, TelephonyAgentChange

from .base import LEAD_MOBILE, OTHER_DID, SALES_DID, TelephonyTestCase, User

AGENTS = '/api/telephony/agents/'


def detail(pk):
    return f'{AGENTS}{pk}/'


class AgentApiBase(TelephonyTestCase):
    def setUp(self):
        super().setUp()
        self.superadmin = User.objects.create_user(username='sf_super', password='x', role='SUPER_ADMIN',
                                                   first_name='Suma', last_name='Super')
        self.admin = User.objects.create_user(username='sf_admin', password='x', role='ADMIN')
        self.admin_superuser = User.objects.create_user(username='sf_admin_su', password='x', role='ADMIN',
                                                        is_superuser=True, is_staff=True)
        self.client.force_authenticate(user=self.superadmin)

    def as_user(self, user):
        self.client.force_authenticate(user=user)

    def create(self, **data):
        body = {'user_id': self.sales2.pk, 'smartflo_agent_id': '0501234002', 'agent_number': '9900000002',
                'did_number': OTHER_DID, 'is_enabled': True}
        body.update(data)
        return self.client.post(AGENTS, body, format='json')

    def make_call(self, agent_user=None, age=datetime.timedelta(days=3), status=SmartfloCall.COMPLETED, **extra):
        call = SmartfloCall.objects.create(direction=SmartfloCall.DIRECTION_INBOUND, agent=agent_user or self.sales,
                                           lead=self.lead, customer_number_e164=LEAD_MOBILE,
                                           did_number=SALES_DID, status=status, **extra)
        when = timezone.now() - age
        SmartfloCall.objects.filter(pk=call.pk).update(created_at=when, updated_at=when)
        call.refresh_from_db()
        return call


class PermissionTests(AgentApiBase):
    def test_super_admin_allowed(self):
        resp = self.client.get(AGENTS)
        self.assertEqual(resp.status_code, 200)
        row = resp.data['results'][0]
        self.assertEqual(row['user']['id'], self.sales.pk)
        self.assertEqual(row['did_number'], SALES_DID)
        self.assertEqual(row['smartflo_agent_id'], '0501234001')
        self.assertEqual(row['agent_number'], '+919900000001')
        self.assertTrue(row['is_enabled'])
        self.assertIsNone(row['last_call_at'])

    def test_last_call_date(self):
        call = self.make_call()
        row = self.client.get(AGENTS).data['results'][0]
        self.assertEqual(row['last_call_at'], call.created_at)

    def test_others_forbidden_on_every_endpoint(self):
        pk = self.agent.pk
        endpoints = [('get', AGENTS), ('post', AGENTS), ('get', detail(pk)), ('patch', detail(pk)),
                     ('delete', detail(pk)), ('post', f'{detail(pk)}toggle/'), ('get', f'{detail(pk)}delete-check/'),
                     ('get', f'{AGENTS}eligible-users/'), ('get', f'{AGENTS}changes/')]
        for user in (self.admin, self.admin_superuser, self.sales, self.mentor):
            self.as_user(user)
            for method, url in endpoints:
                resp = getattr(self.client, method)(url, {}, format='json')
                self.assertEqual(resp.status_code, 403, f'{user.role} {method} {url}')
        self.assertTrue(TelephonyAgent.objects.filter(pk=pk, is_enabled=True).exists())

    def test_anonymous_refused(self):
        self.client.force_authenticate(user=None)
        self.assertIn(self.client.get(AGENTS).status_code, (401, 403))

    def test_eligible_users_are_sales_roles_without_an_agent(self):
        ids = {u['id'] for u in self.client.get(f'{AGENTS}eligible-users/').data['results']}
        self.assertIn(self.sales2.pk, ids)
        self.assertIn(self.superadmin.pk, ids)
        self.assertNotIn(self.sales.pk, ids)      # already has a row
        self.assertNotIn(self.mentor.pk, ids)
        self.assertNotIn(self.admin.pk, ids)


class CreateValidationTests(AgentApiBase):
    def test_create_normalises_numbers_and_sets_audit(self):
        resp = self.create()
        self.assertEqual(resp.status_code, 201, resp.data)
        agent = TelephonyAgent.objects.get(user=self.sales2)
        self.assertEqual(agent.agent_number, '+919900000002')
        self.assertEqual(agent.did_number, OTHER_DID)
        self.assertEqual(agent.created_by, self.superadmin)
        self.assertEqual(agent.updated_by, self.superadmin)
        self.assertEqual(resp.data['created_by_name'], 'Suma Super')
        log = TelephonyAgentChange.objects.get(agent_pk=agent.pk)
        self.assertEqual(log.action, TelephonyAgentChange.CREATED)
        self.assertEqual(log.changed_by, self.superadmin)
        self.assertEqual(log.salesperson, self.sales2)
        self.assertEqual(log.changes['did_number'], [None, OTHER_DID])

    def test_mentor_refused(self):
        resp = self.create(user_id=self.mentor.pk)
        self.assertEqual(resp.status_code, 400)
        self.assertIn('user', resp.data['errors'])
        self.assertFalse(TelephonyAgent.objects.filter(user=self.mentor).exists())

    def test_admin_refused(self):
        resp = self.create(user_id=self.admin.pk)
        self.assertEqual(resp.status_code, 400)
        self.assertIn('user', resp.data['errors'])

    def test_duplicate_tata_number_refused_in_any_format(self):
        for did in (SALES_DID, '08041110001', '918041110001'):
            resp = self.create(did_number=did)
            self.assertEqual(resp.status_code, 400, did)
            self.assertIn('did_number', resp.data['errors'])
        self.assertFalse(TelephonyAgent.objects.filter(user=self.sales2).exists())

    def test_bad_number_format_refused(self):
        for field, value in (('did_number', '12345'), ('did_number', 'abc'), ('agent_number', '99-00')):
            resp = self.create(**{field: value})
            self.assertEqual(resp.status_code, 400, (field, value))
            self.assertIn(field, resp.data['errors'])
        self.assertFalse(TelephonyAgent.objects.filter(user=self.sales2).exists())

    def test_number_required_except_for_super_admin(self):
        self.assertEqual(self.create(did_number='').status_code, 400)
        resp = self.create(user_id=self.superadmin.pk, did_number='')
        self.assertEqual(resp.status_code, 201, resp.data)
        self.assertIsNone(TelephonyAgent.objects.get(user=self.superadmin).did_number)

    def test_agent_id_or_mobile_required(self):
        self.assertEqual(self.create(smartflo_agent_id='', agent_number='').status_code, 400)

    def test_second_row_for_same_user_refused(self):
        self.assertEqual(self.create(user_id=self.sales.pk).status_code, 400)


class UpdateToggleTests(AgentApiBase):
    def test_edit_fields_and_log(self):
        resp = self.client.patch(detail(self.agent.pk), {'did_number': '080 4111 0009', 'smartflo_agent_id': 'X9'},
                                 format='json')
        self.assertEqual(resp.status_code, 200, resp.data)
        self.agent.refresh_from_db()
        self.assertEqual(self.agent.did_number, '+918041110009')
        self.assertEqual(self.agent.smartflo_agent_id, 'X9')
        self.assertEqual(self.agent.updated_by, self.superadmin)
        log = TelephonyAgentChange.objects.get(agent_pk=self.agent.pk)
        self.assertEqual(log.action, TelephonyAgentChange.UPDATED)
        self.assertEqual(log.changes['did_number'], [SALES_DID, '+918041110009'])

    def test_salesperson_cannot_change(self):
        resp = self.client.patch(detail(self.agent.pk), {'user_id': self.sales2.pk}, format='json')
        self.assertEqual(resp.status_code, 400)
        self.agent.refresh_from_db()
        self.assertEqual(self.agent.user, self.sales)

    def test_edit_validation(self):
        TelephonyAgent.objects.create(user=self.sales2, smartflo_agent_id='A2', did_number=OTHER_DID)
        self.assertEqual(self.client.patch(detail(self.agent.pk), {'did_number': OTHER_DID}, format='json')
                         .status_code, 400)
        self.assertEqual(self.client.patch(detail(self.agent.pk), {'did_number': ''}, format='json').status_code, 400)
        self.assertEqual(self.client.patch(detail(self.agent.pk), {'agent_number': '1'}, format='json').status_code, 400)
        self.agent.refresh_from_db()
        self.assertEqual(self.agent.did_number, SALES_DID)

    def test_no_op_edit_logs_nothing(self):
        self.client.patch(detail(self.agent.pk), {'did_number': SALES_DID}, format='json')
        self.assertFalse(TelephonyAgentChange.objects.exists())

    def test_inactive_agent_cannot_call_and_config_disabled(self):
        old_call = self.make_call()
        resp = self.client.post(f'{detail(self.agent.pk)}toggle/', {'is_enabled': False}, format='json')
        self.assertEqual(resp.status_code, 200)
        self.assertFalse(resp.data['is_enabled'])
        log = TelephonyAgentChange.objects.get(agent_pk=self.agent.pk)
        self.assertEqual((log.action, log.changed_by), (TelephonyAgentChange.DISABLED, self.superadmin))

        c2c, _ = self.start_click_to_call()
        self.assertEqual(c2c.status_code, 403)
        self.as_user(self.sales)
        self.assertEqual(self.client.get('/api/telephony/config/').data['enabled'], False)
        # Past call untouched
        before = (old_call.agent_id, old_call.status, old_call.did_number)
        old_call.refresh_from_db()
        self.assertEqual((old_call.agent_id, old_call.status, old_call.did_number), before)

        self.as_user(self.superadmin)
        resp = self.client.post(f'{detail(self.agent.pk)}toggle/', {}, format='json')  # flip back
        self.assertTrue(resp.data['is_enabled'])
        self.assertEqual(TelephonyAgentChange.objects.filter(action=TelephonyAgentChange.ENABLED).count(), 1)
        self.as_user(self.sales)
        self.assertEqual(self.client.get('/api/telephony/config/').data['enabled'], True)


class DeleteTests(AgentApiBase):
    def test_blocked_with_call_in_last_24_hours(self):
        self.make_call(age=datetime.timedelta(hours=5))
        check = self.client.get(f'{detail(self.agent.pk)}delete-check/')
        self.assertFalse(check.data['can_delete'])
        resp = self.client.delete(detail(self.agent.pk))
        self.assertEqual(resp.status_code, 409)
        self.assertIn('Make inactive', resp.data['error'])
        self.assertTrue(TelephonyAgent.objects.filter(pk=self.agent.pk).exists())
        self.assertFalse(TelephonyAgentChange.objects.exists())

    def test_blocked_with_call_on_its_number_by_someone_else(self):
        # e.g. a SUPER_ADMIN emergency call that showed this salesperson's number
        self.make_call(agent_user=self.superadmin, age=datetime.timedelta(hours=1))
        self.assertEqual(self.client.delete(detail(self.agent.pk)).status_code, 409)

    def test_blocked_with_call_in_progress(self):
        call = self.make_call(age=datetime.timedelta(hours=30), status=SmartfloCall.ANSWERED)
        SmartfloCall.objects.filter(pk=call.pk).update(updated_at=timezone.now() - datetime.timedelta(minutes=10))
        resp = self.client.delete(detail(self.agent.pk))
        self.assertEqual(resp.status_code, 409)
        self.assertIn('in progress', resp.data['error'])

    def test_allowed_otherwise_and_history_unchanged(self):
        li = LeadInteraction.objects.create(student=self.lead, author=self.sales, interaction_type='CALL',
                                            call_status='CONNECTED', call_duration=42, notes='Talked about fees',
                                            source_name='SMARTFLO', source_event_id='CALL-OLD',
                                            telephony_provider='SMARTFLO')
        call = self.make_call(interaction=li, billsec=42, call_id='CALL-OLD', recording_url_raw='https://x/r.mp3')
        call.recording_file.save('old.mp3', ContentFile(b'ID3audio'), save=True)
        self.addCleanup(call.recording_file.delete, save=False)
        call.refresh_from_db()
        li.refresh_from_db()
        call_before = {f.attname: getattr(call, f.attname) for f in SmartfloCall._meta.concrete_fields}
        li_before = {f.attname: getattr(li, f.attname) for f in LeadInteraction._meta.concrete_fields}

        self.assertTrue(self.client.get(f'{detail(self.agent.pk)}delete-check/').data['can_delete'])
        agent_pk = self.agent.pk
        resp = self.client.delete(detail(agent_pk))
        self.assertEqual(resp.status_code, 204)

        self.assertFalse(TelephonyAgent.objects.filter(pk=agent_pk).exists())
        self.assertTrue(User.objects.filter(pk=self.sales.pk).exists())
        call.refresh_from_db()
        li.refresh_from_db()
        self.assertEqual({f.attname: getattr(call, f.attname) for f in SmartfloCall._meta.concrete_fields},
                         call_before)
        self.assertEqual({f.attname: getattr(li, f.attname) for f in LeadInteraction._meta.concrete_fields},
                         li_before)
        self.assertTrue(call.recording_file.storage.exists(call.recording_file.name))

        log = TelephonyAgentChange.objects.get(agent_pk=agent_pk)
        self.assertEqual(log.action, TelephonyAgentChange.DELETED)
        self.assertEqual(log.changed_by, self.superadmin)
        self.assertEqual(log.salesperson_name, 'Sita Sales')
        self.assertEqual(log.did_number, SALES_DID)
        changes = self.client.get(f'{AGENTS}changes/').data['results']
        self.assertEqual(changes[0]['action'], 'DELETED')
        self.assertEqual(changes[0]['changed_by_name'], 'Suma Super')

    def test_future_inbound_call_to_deleted_number_not_linked(self):
        self.client.delete(detail(self.agent.pk))
        self.webhook({'event': 'hangup', 'call_id': 'IN-AFTER', 'direction': 'inbound',
                      'caller_id_number': LEAD_MOBILE, 'call_to_number': SALES_DID, 'call_status': 'missed'})
        call = SmartfloCall.objects.get(call_id='IN-AFTER')
        self.assertIsNone(call.agent_id)
        self.assertIsNone(call.interaction_id)

    def test_missing_agent_404(self):
        self.assertEqual(self.client.delete(detail(999999)).status_code, 404)


@override_settings(SMARTFLO_ENABLED=True)
class AdminFormValidationTests(AgentApiBase):
    """The model validation the API reuses is also what the Django admin form runs."""

    def test_full_clean_normalises_before_unique_check(self):
        from django.core.exceptions import ValidationError
        dup = TelephonyAgent(user=self.sales2, smartflo_agent_id='A', did_number='08041110001')
        with self.assertRaises(ValidationError) as ctx:
            dup.full_clean()
        self.assertIn('did_number', ctx.exception.message_dict)
