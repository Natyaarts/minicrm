from unittest import mock

from django.core.exceptions import ValidationError
from django.test import override_settings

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
