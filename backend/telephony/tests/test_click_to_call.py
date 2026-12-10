import datetime
from unittest import mock

from django.core.exceptions import ValidationError
from django.test import override_settings
from django.utils import timezone

from crm.models import LeadInteraction
from telephony.models import SmartfloAuthToken, SmartfloCall, TelephonyAgent

from .base import OTHER_DID, TelephonyTestCase, fake_response

C2C = '/api/telephony/click-to-call/'


class ClickToCallTests(TelephonyTestCase):
    def post(self, user, lead_id, response):
        self.client.force_authenticate(user=user)
        with mock.patch('telephony.client.requests.request', return_value=response) as req:
            resp = self.client.post(C2C, {'lead_id': lead_id}, format='json')
        return resp, req

    def test_success_sends_documented_fields_with_salesperson_did(self):
        resp, req = self.start_click_to_call(ref_id='REF-9')
        self.assertEqual(resp.status_code, 202, resp.data)
        # The app recognises the ring-back of this call by the lead's number
        self.assertEqual(resp.data['customer_number'], '+919876543210')
        method, url = req.call_args.args
        kwargs = req.call_args.kwargs
        self.assertEqual(method, 'POST')
        self.assertEqual(url, 'https://smartflo.test/v1/click_to_call')
        self.assertEqual(kwargs['headers']['Authorization'], 'Bearer static-token')
        body = kwargs['json']
        self.assertEqual(body['agent_number'], '0501234001')        # Smartflo agent id wins when set
        self.assertEqual(body['destination_number'], '919876543210')
        self.assertEqual(body['caller_id'], '918041110001')         # this salesperson's own Tata number
        self.assertEqual(body['async'], 1)
        call = SmartfloCall.objects.get()
        self.assertEqual(body['custom_identifier']['crm_call_id'], str(call.pk))
        self.assertEqual(call.ref_id, 'REF-9')
        self.assertEqual(call.status, SmartfloCall.INITIATED)
        self.assertEqual(call.agent, self.sales)
        self.assertEqual(call.lead, self.lead)
        self.assertEqual(call.did_number, '+918041110001')
        # Nothing reaches the sales reports until Smartflo confirms the lead was dialled
        self.assertEqual(LeadInteraction.objects.count(), 0)

    def test_slow_reply_is_pending_and_still_returns_the_lead_number(self):
        import requests
        self.client.force_authenticate(user=self.sales)
        with mock.patch('telephony.client.requests.request', side_effect=requests.exceptions.ReadTimeout('slow')):
            resp = self.client.post(C2C, {'lead_id': self.lead.pk}, format='json')
        self.assertEqual(resp.status_code, 202, resp.data)
        self.assertEqual(resp.data['status'], 'pending')
        self.assertEqual(resp.data['customer_number'], '+919876543210')

    def test_agent_mobile_used_when_no_agent_id(self):
        self.agent.smartflo_agent_id = ''
        self.agent.save()
        _, req = self.start_click_to_call()
        self.assertEqual(req.call_args.kwargs['json']['agent_number'], '919900000001')

    @override_settings(SMARTFLO_AUTH_SCHEME='')
    def test_raw_token_header_is_configurable(self):
        _, req = self.start_click_to_call()
        self.assertEqual(req.call_args.kwargs['headers']['Authorization'], 'static-token')

    def test_one_active_call_per_agent(self):
        self.assertEqual(self.start_click_to_call(ref_id='A')[0].status_code, 202)
        resp, req = self.start_click_to_call(ref_id='B')
        self.assertEqual(resp.status_code, 409)
        req.assert_not_called()

    def test_lead_must_be_visible(self):
        other_lead = self.make_lead('Other', '+919811100000', assigned_to=self.sales2)
        resp, req = self.post(self.sales, other_lead.pk, fake_response(200, {'success': True, 'ref_id': 'X'}))
        self.assertEqual(resp.status_code, 404)
        req.assert_not_called()

    def test_disabled_agent_forbidden(self):
        self.agent.is_enabled = False
        self.agent.save()
        resp, req = self.post(self.sales, self.lead.pk, fake_response(200, {'success': True, 'ref_id': 'X'}))
        self.assertEqual(resp.status_code, 403)
        req.assert_not_called()

    def test_user_without_agent_forbidden(self):
        lead = self.make_lead('Mine', '+919811100001', assigned_to=self.sales2)
        resp, _ = self.post(self.sales2, lead.pk, fake_response(200, {'success': True}))
        self.assertEqual(resp.status_code, 403)

    def test_agent_blocked(self):
        resp, _ = self.post(self.sales, self.lead.pk, fake_response(400, {'success': False, 'message': 'Agent is Blocked'}))
        self.assertEqual(resp.status_code, 400)
        self.assertEqual(resp.data['code'], 'agent_blocked')
        call = SmartfloCall.objects.get()
        self.assertEqual(call.status, SmartfloCall.FAILED)
        self.assertIn('blocked', call.error_message)

    def test_originate_failed(self):
        resp, _ = self.post(self.sales, self.lead.pk, fake_response(400, {'success': False, 'message': 'Originate failed'}))
        self.assertEqual(resp.status_code, 502)
        self.assertEqual(resp.data['code'], 'originate_failed')

    def test_rate_limited(self):
        resp, _ = self.post(self.sales, self.lead.pk, fake_response(429, {'success': 'false', 'message': 'Too many requests.'}))
        self.assertEqual(resp.status_code, 429)
        self.assertEqual(resp.data['code'], 'rate_limit')

    def test_bad_token(self):
        resp, _ = self.post(self.sales, self.lead.pk, fake_response(401, {}))
        self.assertEqual(resp.status_code, 502)
        self.assertEqual(resp.data['code'], 'auth')

    def _answered_call_updated(self, minutes_ago):
        self.assertEqual(self.start_click_to_call(ref_id='A')[0].status_code, 202)
        when = timezone.now() - datetime.timedelta(minutes=minutes_ago)
        # .update() skips auto_now, so updated_at keeps the value set here
        SmartfloCall.objects.filter(ref_id='A').update(status=SmartfloCall.ANSWERED, created_at=when, updated_at=when)

    def test_stale_answered_call_does_not_block(self):
        self._answered_call_updated(46)
        self.assertEqual(self.start_click_to_call(ref_id='B')[0].status_code, 202)

    def test_fresh_answered_call_blocks(self):
        self._answered_call_updated(10)
        resp, req = self.start_click_to_call(ref_id='B')
        self.assertEqual(resp.status_code, 409)
        req.assert_not_called()

    @override_settings(SMARTFLO_ACTIVE_ANSWERED_MINUTES='5')
    def test_answered_busy_window_is_configurable(self):
        self._answered_call_updated(10)
        self.assertEqual(self.start_click_to_call(ref_id='B')[0].status_code, 202)

    def test_failed_call_does_not_block_next_call(self):
        self.post(self.sales, self.lead.pk, fake_response(400, {'success': False, 'message': 'Originate failed'}))
        self.assertEqual(self.start_click_to_call(ref_id='OK')[0].status_code, 202)

    @override_settings(SMARTFLO_API_TOKEN='', SMARTFLO_LOGIN_EMAIL='ops@example.com', SMARTFLO_LOGIN_PASSWORD='pw')
    def test_login_token_is_fetched_cached_and_refreshed_on_401(self):
        login = fake_response(200, {'success': True, 'access_token': 'tok-1', 'expires_in': 3600})
        login2 = fake_response(200, {'success': True, 'access_token': 'tok-2', 'expires_in': 3600})
        with mock.patch('telephony.client.requests.post', side_effect=[login, login2]) as post, \
                mock.patch('telephony.client.requests.request',
                           side_effect=[fake_response(200, {'success': True, 'ref_id': 'R1'}),
                                        fake_response(401, {}),
                                        fake_response(200, {'success': True, 'ref_id': 'R2'})]) as req:
            self.client.force_authenticate(user=self.sales)
            self.assertEqual(self.client.post(C2C, {'lead_id': self.lead.pk}, format='json').status_code, 202)
            SmartfloCall.objects.update(status=SmartfloCall.COMPLETED)
            self.assertEqual(self.client.post(C2C, {'lead_id': self.lead.pk}, format='json').status_code, 202)
        self.assertEqual(post.call_count, 2)
        self.assertEqual(req.call_args_list[0].kwargs['headers']['Authorization'], 'Bearer tok-1')
        self.assertEqual(req.call_args_list[1].kwargs['headers']['Authorization'], 'Bearer tok-1')
        self.assertEqual(req.call_args_list[2].kwargs['headers']['Authorization'], 'Bearer tok-2')
        self.assertEqual(SmartfloAuthToken.objects.get().access_token, 'tok-2')


class MentorIsolationClickToCallTests(TelephonyTestCase):
    def test_mentor_cannot_be_registered_as_agent(self):
        agent = TelephonyAgent(user=self.mentor, agent_number='+919900000009', did_number=OTHER_DID, is_enabled=True)
        with self.assertRaises(ValidationError):
            agent.full_clean()

    def test_mentor_cannot_click_to_call_even_with_agent_row(self):
        TelephonyAgent.objects.create(user=self.mentor, agent_number='+919900000009', did_number=OTHER_DID,
                                      is_enabled=True)
        self.client.force_authenticate(user=self.mentor)
        with mock.patch('telephony.client.requests.request') as req:
            resp = self.client.post(C2C, {'lead_id': self.lead.pk}, format='json')
        self.assertEqual(resp.status_code, 403)
        req.assert_not_called()

    def test_config_says_disabled_for_mentor(self):
        self.client.force_authenticate(user=self.mentor)
        resp = self.client.get('/api/telephony/config/')
        self.assertEqual(resp.status_code, 200)
        self.assertEqual(resp.data, {'enabled': False, 'did_number': None, 'smartflo_numbers': []})


class ConfigTests(TelephonyTestCase):
    def test_enabled_agent_gets_all_smartflo_numbers(self):
        TelephonyAgent.objects.create(user=self.sales2, agent_number='+919900000002', did_number=OTHER_DID)
        self.client.force_authenticate(user=self.sales)
        resp = self.client.get('/api/telephony/config/')
        self.assertEqual(resp.data['enabled'], True)
        self.assertEqual(resp.data['did_number'], '+918041110001')
        self.assertEqual(resp.data['smartflo_numbers'], ['+918041110001', OTHER_DID])


@override_settings(SMARTFLO_ENABLED=False)
class FeatureFlagOffTests(TelephonyTestCase):
    def test_click_to_call_disabled(self):
        self.client.force_authenticate(user=self.sales)
        with mock.patch('telephony.client.requests.request') as req:
            resp = self.client.post(C2C, {'lead_id': self.lead.pk}, format='json')
        self.assertEqual(resp.status_code, 404)
        req.assert_not_called()

    def test_webhook_disabled(self):
        resp = self.webhook({'event': 'hangup', 'call_id': 'X', 'direction': 'inbound'})
        self.assertEqual(resp.status_code, 404)
        self.assertEqual(SmartfloCall.objects.count(), 0)

    def test_config_reports_disabled(self):
        self.client.force_authenticate(user=self.sales)
        resp = self.client.get('/api/telephony/config/')
        self.assertEqual(resp.data['enabled'], False)
        self.assertEqual(resp.data['smartflo_numbers'], [])


class TaskLeadClickToCallTests(TelephonyTestCase):
    """Leads handed out in a lead task (unassigned, duplicates, other BDEs' leads) can be called by the task's BDE,
    always with the BDE's own Smartflo number. Nothing else is widened."""

    def setUp(self):
        super().setUp()
        from crm.models import LeadTask
        self.task = LeadTask.objects.create(title='Re-Marketing Leads', assigned_to=self.sales)

    def add_to_task(self, lead, assignee=None):
        from crm.models import LeadTaskItem
        return LeadTaskItem.objects.create(task=self.task, lead=lead, assigned_to=assignee or self.sales)

    def call(self, lead):
        return self.start_click_to_call(user=self.sales, lead=lead)

    def assert_called_with_own_did(self, resp, req, lead):
        self.assertEqual(resp.status_code, 202, resp.data)
        self.assertEqual(req.call_args.kwargs['json']['caller_id'], '918041110001')
        call = SmartfloCall.objects.get(pk=resp.data['call_id'])
        self.assertEqual((call.agent, call.lead, call.did_number), (self.sales, lead, '+918041110001'))

    def test_bde_can_call_unassigned_task_lead(self):
        lead = self.make_lead('Unowned', '+919811100010', assigned_to=None)
        self.add_to_task(lead)
        resp, req = self.call(lead)
        self.assert_called_with_own_did(resp, req, lead)

    def test_bde_can_call_task_lead_owned_by_another_bde(self):
        TelephonyAgent.objects.create(user=self.sales2, agent_number='+919900000002', did_number=OTHER_DID,
                                      is_enabled=True)
        lead = self.make_lead('Theirs', '+919811100011', assigned_to=self.sales2)
        self.add_to_task(lead)
        resp, req = self.call(lead)
        self.assert_called_with_own_did(resp, req, lead)  # never the owner's number for a salesperson

    def test_bde_can_call_duplicate_task_lead_logged_on_that_record(self):
        original = self.make_lead('Original', '+919811100012', assigned_to=self.sales2)
        duplicate = self.make_lead('Original', '+919811100012', assigned_to=None, lead_status='DUPLICATE',
                                   duplicate_of=original)
        self.add_to_task(duplicate)
        resp, req = self.call(duplicate)
        self.assert_called_with_own_did(resp, req, duplicate)

    def test_bde_cannot_call_non_task_lead_they_do_not_own(self):
        lead = self.make_lead('Random', '+919811100013', assigned_to=self.sales2)
        resp, req = self.call(lead)
        self.assertEqual(resp.status_code, 404)
        req.assert_not_called()

    def test_task_item_assigned_to_another_bde_is_not_callable(self):
        lead = self.make_lead('Unowned', '+919811100014', assigned_to=None)
        self.add_to_task(lead, assignee=self.sales2)
        resp, req = self.call(lead)
        self.assertEqual(resp.status_code, 404)
        req.assert_not_called()

    def test_inactive_task_lead_is_not_callable(self):
        lead = self.make_lead('Gone', '+919811100015', assigned_to=None, is_active=False)
        self.add_to_task(lead)
        resp, req = self.call(lead)
        self.assertEqual(resp.status_code, 404)
        req.assert_not_called()

    def test_mentor_with_task_item_still_forbidden(self):
        lead = self.make_lead('Unowned', '+919811100016', assigned_to=None)
        self.add_to_task(lead, assignee=self.mentor)
        TelephonyAgent.objects.filter(user=self.mentor).delete()
        resp, req = self.start_click_to_call(user=self.mentor, lead=lead)
        self.assertEqual(resp.status_code, 403)
        req.assert_not_called()

    def test_task_lead_does_not_widen_recording_access(self):
        from telephony.access import callable_leads, visible_leads
        lead = self.make_lead('Unowned', '+919811100017', assigned_to=None)
        self.add_to_task(lead)
        self.assertTrue(callable_leads(self.sales).filter(pk=lead.pk).exists())
        self.assertFalse(visible_leads(self.sales).filter(pk=lead.pk).exists())

    def test_task_item_serializer_exposes_lead_owner_id(self):
        from crm.serializers import LeadTaskItemSerializer
        owned = self.add_to_task(self.make_lead('Owned', '+919811100018', assigned_to=self.sales2))
        unowned = self.add_to_task(self.make_lead('Unowned', '+919811100019', assigned_to=None))
        self.assertEqual(LeadTaskItemSerializer(owned).data['owner_id'], self.sales2.pk)
        self.assertIsNone(LeadTaskItemSerializer(unowned).data['owner_id'])
