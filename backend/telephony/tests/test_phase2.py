from unittest import mock

from django.test import override_settings

from core.models import Student
from crm.models import LeadInteraction, Task
from notifications.models import DeviceToken, Notification
from telephony.models import SmartfloCall, TelephonyAgent

from .base import LEAD_MOBILE, OTHER_DID, SALES_DID, TelephonyTestCase

TOKEN = 'ExponentPushToken[sales-device]'


def run_inline(fn, *args):
    fn(*args)


class ActiveCallTests(TelephonyTestCase):
    def get(self, user):
        self.client.force_authenticate(user=user)
        return self.client.get('/api/telephony/active-call/')

    def test_no_call(self):
        self.assertEqual(self.get(self.sales).data, {'call': None})

    def test_click_to_call_shows_lead_summary_then_ended_call(self):
        self.start_click_to_call(ref_id='R-A')
        data = self.get(self.sales).data['call']
        self.assertTrue(data['in_progress'])
        self.assertEqual(data['direction'], 'OUTBOUND')
        self.assertEqual(data['lead']['id'], self.lead.pk)
        self.assertEqual(data['lead']['name'], 'Ananya Lead')
        self.assertIsNone(data['interaction_id'])

        self.webhook({'event': 'hangup', 'ref_id': 'R-A', 'call_id': 'C-A', 'direction': 'click_to_call',
                      'call_status': 'answered', 'billsec': 25})
        data = self.get(self.sales).data['call']
        self.assertFalse(data['in_progress'])
        self.assertTrue(data['is_final'])
        self.assertIsNotNone(data['interaction_id'])

    def test_ringing_inbound_call_for_unknown_number(self):
        self.webhook({'event': 'dialed_on_agent', 'call_id': 'IN-R', 'direction': 'inbound',
                      'caller_id_number': '+971501234567', 'call_to_number': SALES_DID})
        data = self.get(self.sales).data['call']
        self.assertTrue(data['in_progress'])
        self.assertIsNone(data['lead'])
        self.assertEqual(data['customer_number'], '+971501234567')

    def test_other_salesperson_call_not_visible(self):
        TelephonyAgent.objects.create(user=self.sales2, agent_number='+919900000002', did_number=OTHER_DID,
                                      is_enabled=True)
        self.start_click_to_call(ref_id='R-B')
        self.assertEqual(self.get(self.sales2).data, {'call': None})

    def test_non_agent_forbidden(self):
        self.assertEqual(self.get(self.sales2).status_code, 403)

    @override_settings(SMARTFLO_ENABLED=False)
    def test_flag_off(self):
        self.assertEqual(self.get(self.sales).status_code, 404)


@mock.patch('telephony.services.notify._dispatch', side_effect=run_inline)
@mock.patch('notifications.push.send_expo_batch', return_value={'sent': 1, 'errors': 0, 'skipped': 0, 'deactivated': 0})
class MissedCallPushTests(TelephonyTestCase):
    def setUp(self):
        super().setUp()
        DeviceToken.objects.create(user=self.sales, token=TOKEN, platform='android')

    def inbound(self, caller=LEAD_MOBILE, call_id='IN-P', **extra):
        payload = {'event': 'hangup', 'call_id': call_id, 'direction': 'inbound', 'caller_id_number': caller,
                   'call_to_number': SALES_DID, 'call_status': 'missed'}
        payload.update(extra)
        with self.captureOnCommitCallbacks(execute=True):
            self.webhook(payload)

    def test_missed_inbound_pushes_once_to_did_owner(self, send, _dispatch):
        self.inbound()
        self.inbound()  # Smartflo retry
        self.assertEqual(send.call_count, 1)
        message = send.call_args.args[0][0]
        self.assertEqual(message['to'], TOKEN)
        self.assertEqual(message['body'], 'Missed call from Ananya Lead')
        self.assertEqual(message['data']['type'], 'SMARTFLO_MISSED')
        self.assertEqual(message['data']['leadId'], self.lead.pk)
        self.assertEqual(message['channelId'], 'followups')
        self.assertEqual(Notification.objects.filter(user=self.sales, title='Missed call').count(), 1)

    def test_unknown_caller_push_shows_number(self, send, _dispatch):
        self.inbound(caller='+971501234567')
        message = send.call_args.args[0][0]
        self.assertEqual(message['body'], 'Missed call from +971501234567')
        self.assertIsNone(message['data']['leadId'])

    def test_answered_inbound_no_push(self, send, _dispatch):
        self.inbound(call_status='answered', billsec=10)
        send.assert_not_called()

    def test_outbound_customer_missed_no_push(self, send, _dispatch):
        self.start_click_to_call(ref_id='R-P')
        with self.captureOnCommitCallbacks(execute=True):
            self.webhook({'event': 'customer_missed', 'ref_id': 'R-P', 'direction': 'click_to_call'})
        send.assert_not_called()

    def test_disabled_agent_no_push(self, send, _dispatch):
        self.agent.is_enabled = False
        self.agent.save()
        self.inbound()
        send.assert_not_called()


class CreateLeadFromCallTests(TelephonyTestCase):
    def setUp(self):
        super().setUp()
        self.webhook({'event': 'hangup', 'call_id': 'IN-U', 'direction': 'inbound',
                      'caller_id_number': '+971501234567', 'call_to_number': SALES_DID,
                      'call_status': 'answered', 'billsec': 30})
        self.call = SmartfloCall.objects.get(call_id='IN-U')

    def post(self, user, call_id=None, **data):
        self.client.force_authenticate(user=user)
        return self.client.post(f'/api/telephony/calls/{call_id or self.call.pk}/create-lead/', data, format='json')

    def test_unmatched_list_then_create_lead_assigned_to_did_owner(self):
        self.client.force_authenticate(user=self.sales)
        rows = self.client.get('/api/telephony/calls/unmatched/').data['results']
        self.assertEqual([r['id'] for r in rows], [self.call.pk])
        self.assertEqual(rows[0]['interaction_id'], self.call.interaction_id)

        resp = self.post(self.sales, first_name='Rahul', last_name='Abroad')
        self.assertEqual(resp.status_code, 201, resp.data)
        lead = Student.objects.get(pk=resp.data['lead_id'])
        self.assertEqual(lead.assigned_to, self.sales)
        self.assertEqual(lead.mobile, '+971501234567')
        self.assertEqual(lead.first_name, 'Rahul')
        li = LeadInteraction.objects.get(pk=self.call.interaction_id)
        self.assertEqual(li.student, lead)
        self.assertTrue(li.is_matched)
        self.assertEqual(li.author, self.sales)
        self.client.force_authenticate(user=self.sales)
        self.assertEqual(self.client.get('/api/telephony/calls/unmatched/').data['results'], [])

    def test_existing_lead_is_linked_not_duplicated(self):
        existing = self.make_lead('Already', '+971501234567', assigned_to=self.sales2)
        before = Student.objects.count()
        resp = self.post(self.sales)
        self.assertEqual(resp.status_code, 200, resp.data)
        self.assertFalse(resp.data['created'])
        self.assertEqual(resp.data['lead_id'], existing.pk)
        self.assertEqual(Student.objects.count(), before)
        existing.refresh_from_db()
        self.assertEqual(existing.assigned_to, self.sales2)  # never reassigned

    def test_already_linked(self):
        self.post(self.sales)
        self.assertEqual(self.post(self.sales).status_code, 409)

    def test_other_users_call_not_found(self):
        TelephonyAgent.objects.create(user=self.sales2, agent_number='+919900000002', did_number=OTHER_DID,
                                      is_enabled=True)
        self.assertEqual(self.post(self.sales2).status_code, 404)

    def test_non_agent_forbidden(self):
        self.assertEqual(self.post(self.sales2).status_code, 403)


class CallNotesTests(TelephonyTestCase):
    def notes(self, call, **data):
        self.client.force_authenticate(user=self.sales)
        return self.client.post(f'/api/telephony/calls/{call.pk}/notes/', data, format='json')

    def test_notes_before_webhook_are_used_when_interaction_is_created(self):
        self.start_click_to_call(ref_id='R-N')
        call = SmartfloCall.objects.get(ref_id='R-N')
        self.assertEqual(self.notes(call, notes='Interested in weekend batch').status_code, 200)
        self.webhook({'event': 'hangup', 'ref_id': 'R-N', 'direction': 'click_to_call',
                      'call_status': 'answered', 'billsec': 40})
        li = LeadInteraction.objects.get(telephony_provider='SMARTFLO')
        self.assertEqual(li.notes, 'Interested in weekend batch')

    def test_notes_never_change_status_or_duration(self):
        # Answered, hangup not received yet: CONNECTED with 0s. A PATCH would have flipped it to MISSED.
        self.start_click_to_call(ref_id='R-M')
        self.webhook({'event': 'customer_answered', 'ref_id': 'R-M', 'direction': 'click_to_call'})
        call = SmartfloCall.objects.get(ref_id='R-M')
        self.notes(call, notes='Talking now')
        li = LeadInteraction.objects.get(telephony_provider='SMARTFLO')
        self.assertEqual(li.call_status, 'CONNECTED')
        self.assertEqual(li.notes, 'Talking now')
        self.webhook({'event': 'hangup', 'ref_id': 'R-M', 'direction': 'click_to_call',
                      'call_status': 'answered', 'billsec': 61})
        li.refresh_from_db()
        self.assertEqual((li.call_status, li.call_duration, li.notes), ('CONNECTED', 61, 'Talking now'))

    def test_followup_and_stage(self):
        self.start_click_to_call(ref_id='R-F')
        call = SmartfloCall.objects.get(ref_id='R-F')
        resp = self.notes(call, notes='Call back', next_followup_date='2026-12-05T10:00:00+05:30',
                          pipeline_status='FOLLOW_UP')
        self.assertEqual(resp.status_code, 200, resp.data)
        task = Task.objects.get(pk=resp.data['task_id'])
        self.assertEqual(task.source, Task.SOURCE_AUTO_FOLLOWUP)
        self.assertEqual(task.assigned_to, self.sales)
        self.assertEqual(task.student, self.lead)
        self.lead.refresh_from_db()
        self.assertEqual(self.lead.lead_status, 'FOLLOW_UP')

    def test_bad_date(self):
        self.start_click_to_call(ref_id='R-D')
        call = SmartfloCall.objects.get(ref_id='R-D')
        self.assertEqual(self.notes(call, next_followup_date='tomorrow').status_code, 400)
