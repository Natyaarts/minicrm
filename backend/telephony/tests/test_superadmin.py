"""SUPER_ADMIN emergency click-to-call (outbound-only agent rows)."""
import datetime
from unittest import mock

from django.contrib.admin.sites import site
from django.core.exceptions import ValidationError
from django.test import RequestFactory, override_settings
from django.utils import timezone

from core.models import StudentFeedback
from crm.models import LeadInteraction
from telephony.models import SmartfloCall, TelephonyAgent

from .base import LEAD_MOBILE, OTHER_DID, SALES_DID, TelephonyTestCase, fake_response

C2C = '/api/telephony/click-to-call/'
ADMIN_DID = '+918041110099'


class SuperAdminTestCase(TelephonyTestCase):
    def setUp(self):
        super().setUp()
        User = self.sales.__class__
        self.superadmin = User.objects.create_user(username='sf_superadmin', password='x', role='SUPER_ADMIN')
        self.admin_agent = TelephonyAgent.objects.create(user=self.superadmin, smartflo_agent_id='0501234099',
                                                         agent_number='+919900000099', did_number=None,
                                                         is_enabled=True)

    def call_as_superadmin(self, lead=None, response=None):
        self.client.force_authenticate(user=self.superadmin)
        response = response or fake_response(200, {'success': True, 'ref_id': 'REF-SA'})
        with mock.patch('telephony.client.requests.request', return_value=response) as req:
            resp = self.client.post(C2C, {'lead_id': (lead or self.lead).pk}, format='json')
        self.client.force_authenticate(user=None)
        return resp, req


class SuperAdminAgentRowTests(SuperAdminTestCase):
    def admin_form(self, data):
        request = RequestFactory().get('/admin/')
        request.user = self.superadmin
        form_class = site._registry[TelephonyAgent].get_form(request)
        return form_class(data={'smartflo_agent_id': '', 'is_enabled': 'on', **data})

    def test_admin_form_accepts_superadmin_without_own_number(self):
        other = self.sales.__class__.objects.create_user(username='sf_superadmin2', password='x', role='SUPER_ADMIN')
        form = self.admin_form({'user': other.pk, 'agent_number': '+919900000098', 'did_number': ''})
        self.assertTrue(form.is_valid(), form.errors)
        row = form.save()
        self.assertIsNone(row.did_number)  # two number-less rows must not collide on the unique index

    def test_admin_form_still_refuses_mentors_and_sales_without_number(self):
        mentor_form = self.admin_form({'user': self.mentor.pk, 'agent_number': '+919900000097', 'did_number': OTHER_DID})
        self.assertFalse(mentor_form.is_valid())
        self.assertIn('user', mentor_form.errors)
        sales_form = self.admin_form({'user': self.sales2.pk, 'agent_number': '+919900000096', 'did_number': ''})
        self.assertFalse(sales_form.is_valid())
        self.assertIn('did_number', sales_form.errors)

    def test_admin_role_is_refused(self):
        admin = self.sales.__class__.objects.create_user(username='sf_plain_admin', password='x', role='ADMIN')
        form = self.admin_form({'user': admin.pk, 'agent_number': '+919900000094', 'did_number': OTHER_DID})
        self.assertFalse(form.is_valid())
        self.assertIn('user', form.errors)
        with self.assertRaises(ValidationError):
            TelephonyAgent(user=admin, agent_number='+919900000094', did_number=OTHER_DID).full_clean()
        # A row made outside the admin form still gives no calling rights and no config
        TelephonyAgent.objects.create(user=admin, agent_number='+919900000094', did_number=OTHER_DID, is_enabled=True)
        self.client.force_authenticate(user=admin)
        with mock.patch('telephony.client.requests.request') as req:
            resp = self.client.post(C2C, {'lead_id': self.lead.pk}, format='json')
        self.assertEqual(resp.status_code, 403)
        req.assert_not_called()
        self.assertFalse(self.client.get('/api/telephony/config/').data['enabled'])

    def test_model_validation(self):
        self.admin_agent.full_clean()
        teacher = self.sales.__class__.objects.create_user(username='sf_teacher', password='x', role='TEACHER')
        with self.assertRaises(ValidationError):
            TelephonyAgent(user=teacher, agent_number='+919900000095', did_number=OTHER_DID).full_clean()

    def test_config_for_superadmin_lists_only_real_numbers(self):
        self.client.force_authenticate(user=self.superadmin)
        data = self.client.get('/api/telephony/config/').data
        self.assertEqual(data, {'enabled': True, 'did_number': None, 'smartflo_numbers': [SALES_DID],
                                'helper': True, 'owner_caller_id_user_ids': [self.sales.pk]})

    def test_config_owner_ids_skip_disabled_and_numberless_agents(self):
        TelephonyAgent.objects.create(user=self.sales2, agent_number='+919900000093', did_number=OTHER_DID,
                                      is_enabled=False)
        self.client.force_authenticate(user=self.superadmin)
        self.assertEqual(self.client.get('/api/telephony/config/').data['owner_caller_id_user_ids'], [self.sales.pk])
        self.agent.is_enabled = False
        self.agent.save()
        self.assertEqual(self.client.get('/api/telephony/config/').data['owner_caller_id_user_ids'], [])

    @override_settings(SMARTFLO_ADMIN_CALLER_ID_MODE='own')
    def test_config_owner_ids_empty_in_own_mode(self):
        self.client.force_authenticate(user=self.superadmin)
        self.assertEqual(self.client.get('/api/telephony/config/').data['owner_caller_id_user_ids'], [])

    def test_config_for_salesperson_has_no_helper_fields(self):
        self.client.force_authenticate(user=self.sales)
        data = self.client.get('/api/telephony/config/').data
        self.assertNotIn('helper', data)
        self.assertNotIn('owner_caller_id_user_ids', data)


class SuperAdminCallerIdTests(SuperAdminTestCase):
    def test_superadmin_calls_any_visible_lead_with_owners_number(self):
        resp, req = self.call_as_superadmin()
        self.assertEqual(resp.status_code, 202, resp.data)
        body = req.call_args.kwargs['json']
        self.assertEqual(body['caller_id'], '918041110001')       # the lead owner's Tata number
        self.assertEqual(body['agent_number'], '0501234099')      # the superadmin's phone rings
        call = SmartfloCall.objects.get()
        self.assertEqual((call.agent, call.lead, call.did_number), (self.superadmin, self.lead, SALES_DID))

    def test_owner_without_enabled_number_falls_back_to_own_number(self):
        self.admin_agent.did_number = ADMIN_DID
        self.admin_agent.save()
        self.agent.is_enabled = False
        self.agent.save()
        resp, req = self.call_as_superadmin()
        self.assertEqual(resp.status_code, 202, resp.data)
        self.assertEqual(req.call_args.kwargs['json']['caller_id'], '918041110099')

    def test_unassigned_lead_falls_back_to_own_number(self):
        self.admin_agent.did_number = ADMIN_DID
        self.admin_agent.save()
        lead = self.make_lead('Nobody', '+919811100002', assigned_to=None)
        resp, req = self.call_as_superadmin(lead=lead)
        self.assertEqual(req.call_args.kwargs['json']['caller_id'], '918041110099')

    def test_refused_when_no_owner_number_and_no_own_number(self):
        lead = self.make_lead('NoNumberOwner', '+919811100003', assigned_to=self.sales2)  # sales2 has no agent row
        resp, req = self.call_as_superadmin(lead=lead)
        self.assertEqual(resp.status_code, 400)
        self.assertEqual(resp.data['code'], 'no_caller_id')
        self.assertIn('no Smartflo number', resp.data['error'])
        req.assert_not_called()
        self.assertEqual(SmartfloCall.objects.count(), 0)

    @override_settings(SMARTFLO_ADMIN_CALLER_ID_MODE='own')
    def test_own_mode_uses_own_number(self):
        self.admin_agent.did_number = ADMIN_DID
        self.admin_agent.save()
        resp, req = self.call_as_superadmin()
        self.assertEqual(req.call_args.kwargs['json']['caller_id'], '918041110099')

    @override_settings(SMARTFLO_ADMIN_CALLER_ID_MODE='own')
    def test_own_mode_without_own_number_refused(self):
        resp, req = self.call_as_superadmin()
        self.assertEqual(resp.status_code, 400)
        self.assertEqual(resp.data['code'], 'no_caller_id')
        req.assert_not_called()

    @override_settings(SMARTFLO_ADMIN_CALLER_ID_MODE='own')
    def test_salesperson_unaffected_by_admin_mode(self):
        _, req = self.start_click_to_call(ref_id='REF-S')
        self.assertEqual(req.call_args.kwargs['json']['caller_id'], '918041110001')

    def test_mentor_still_refused(self):
        TelephonyAgent.objects.create(user=self.mentor, agent_number='+919900000009', did_number=OTHER_DID,
                                      is_enabled=True)
        self.client.force_authenticate(user=self.mentor)
        with mock.patch('telephony.client.requests.request') as req:
            resp = self.client.post(C2C, {'lead_id': self.lead.pk}, format='json')
        self.assertEqual(resp.status_code, 403)
        req.assert_not_called()


class SuperAdminAttributionTests(SuperAdminTestCase):
    def hangup(self, ref='REF-SA', **extra):
        payload = {'event': 'hangup', 'ref_id': ref, 'call_id': f'C-{ref}', 'direction': 'click_to_call',
                   'call_status': 'answered', 'billsec': 33, 'start_stamp': timezone.now().isoformat()}
        payload.update(extra)
        return self.webhook(payload)

    def test_interaction_author_is_superadmin_not_salesperson(self):
        self.call_as_superadmin()
        self.hangup()
        li = LeadInteraction.objects.get(telephony_provider='SMARTFLO')
        self.assertEqual((li.author, li.student, li.call_duration), (self.superadmin, self.lead, 33))
        self.assertEqual(li.caller_number, SALES_DID)

    def test_superadmin_call_not_counted_under_the_salesperson(self):
        self.call_as_superadmin()
        self.hangup()
        self.client.force_authenticate(user=self.superadmin)
        bde = self.client.get(f'/api/crm/bde-report/{self.sales.id}/').data
        self.assertEqual(bde['metrics']['total_calls'], 0)
        dashboard = self.client.get('/api/crm/dashboard-stats/').data
        row = next(r for r in dashboard['leaderboard'] if r['id'] == self.sales.id)
        self.assertEqual((row['total_calls'], row['total_call_duration']), (0, 0))
        analytics = self.client.get('/api/crm/call-analytics/').data
        by_id = {e['id']: e for e in analytics['employee_summary']}
        self.assertNotIn(self.sales.id, by_id)
        self.assertEqual(by_id[self.superadmin.id]['total_calls'], 1)
        self.client.force_authenticate(user=self.sales)
        own = self.client.get('/api/crm/call-analytics/').data
        self.assertEqual(own['summary']['total_calls'], 0)

    def test_unmatched_outbound_event_credited_to_the_agent_who_answered_not_the_number_owner(self):
        # e.g. a call record with no webhook history: shows the owner's number, superadmin's phone took the call
        self.webhook({'event': 'hangup', 'call_id': 'C-ORPHAN', 'direction': 'outbound',
                      'caller_id_number': SALES_DID, 'call_to_number': LEAD_MOBILE,
                      'answered_agent_number': '+919900000099', 'call_status': 'answered', 'billsec': 20})
        call = SmartfloCall.objects.get(call_id='C-ORPHAN')
        self.assertEqual(call.agent, self.superadmin)
        self.assertEqual(call.interaction.author, self.superadmin)

    def test_salesperson_orphan_outbound_still_credited_to_salesperson(self):
        self.webhook({'event': 'hangup', 'call_id': 'C-ORPHAN-S', 'direction': 'outbound',
                      'caller_id_number': SALES_DID, 'call_to_number': LEAD_MOBILE,
                      'answered_agent_number': '+919900000001', 'call_status': 'answered', 'billsec': 20})
        self.assertEqual(SmartfloCall.objects.get(call_id='C-ORPHAN-S').agent, self.sales)


class SuperAdminInboundTests(SuperAdminTestCase):
    def inbound(self, did, call_id):
        self.webhook({'event': 'hangup', 'call_id': call_id, 'direction': 'inbound', 'caller_id_number': LEAD_MOBILE,
                      'call_to_number': did, 'call_status': 'answered', 'billsec': 15})
        return SmartfloCall.objects.get(call_id=call_id)

    def test_callback_after_superadmin_call_goes_to_number_owner(self):
        self.call_as_superadmin()
        self.webhook({'event': 'hangup', 'ref_id': 'REF-SA', 'direction': 'click_to_call',
                      'call_status': 'answered', 'billsec': 10})
        callback = self.inbound(SALES_DID, 'IN-CB')
        self.assertEqual(callback.agent, self.sales)
        self.assertEqual(callback.interaction.author, self.sales)

    def test_superadmin_without_number_never_gets_inbound(self):
        call = self.inbound('+918041119999', 'IN-UNKNOWN')
        self.assertIsNone(call.agent)
        self.assertFalse(LeadInteraction.objects.filter(author=self.superadmin).exists())

    def test_superadmin_own_number_dialled_goes_to_superadmin(self):
        self.admin_agent.did_number = ADMIN_DID
        self.admin_agent.save()
        self.assertEqual(self.inbound(ADMIN_DID, 'IN-OWN').agent, self.superadmin)
        self.assertEqual(self.inbound(SALES_DID, 'IN-SALES').agent, self.sales)

    def test_no_student_feedback_written(self):
        before = StudentFeedback.objects.count()
        self.call_as_superadmin()
        self.webhook({'event': 'hangup', 'ref_id': 'REF-SA', 'direction': 'click_to_call',
                      'call_status': 'answered', 'billsec': 10})
        self.assertEqual(StudentFeedback.objects.count(), before)


class SuperAdminDuplicateSuppressionTests(SuperAdminTestCase):
    def phone_post(self, number, start=None, key='p'):
        payload = {'customer_number': number, 'caller_number': number, 'interaction_type': 'CALL',
                   'call_direction': 'INCOMING', 'call_status': 'CONNECTED', 'call_duration': 20,
                   'mobile_call_id': f'sa-{key}'}
        if start:
            payload['start_time'] = start.isoformat()
        self.client.force_authenticate(user=self.superadmin)
        resp = self.client.post('/api/crm/interactions/', payload, format='json')
        self.assertEqual(resp.status_code, 201, resp.data)
        return LeadInteraction.objects.get(pk=resp.data['id'])

    def test_phone_copy_showing_owner_number_is_duplicate(self):
        self.call_as_superadmin()
        self.assertEqual(self.phone_post(SALES_DID, key='did').telephony_provider, 'MOBILE_DUPLICATE')

    def test_safety_net_webhook_first_and_phone_first(self):
        now = timezone.now()
        self.call_as_superadmin()
        self.webhook({'event': 'hangup', 'ref_id': 'REF-SA', 'direction': 'click_to_call', 'call_status': 'answered',
                      'billsec': 30, 'start_stamp': (now - datetime.timedelta(seconds=40)).isoformat()})
        self.assertEqual(self.phone_post(LEAD_MOBILE, key='wf').telephony_provider, 'MOBILE_DUPLICATE')

        SmartfloCall.objects.update(status=SmartfloCall.COMPLETED)
        early = self.phone_post(LEAD_MOBILE, start=now, key='pf')  # phone first, before the second call's webhook
        self.call_as_superadmin(response=fake_response(200, {'success': True, 'ref_id': 'REF-SA2'}))
        self.webhook({'event': 'hangup', 'ref_id': 'REF-SA2', 'direction': 'click_to_call', 'call_status': 'answered',
                      'billsec': 25, 'start_stamp': now.isoformat()})
        early.refresh_from_db()
        self.assertEqual(early.telephony_provider, 'MOBILE_DUPLICATE')
        self.assertEqual(LeadInteraction.objects.filter(telephony_provider='SMARTFLO', author=self.superadmin).count(), 2)
