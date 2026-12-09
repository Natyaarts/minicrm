import datetime

from django.test import override_settings

from core.models import StudentFeedback
from crm.models import LeadInteraction
from telephony.models import SmartfloCall, SmartfloEvent, TelephonyAgent

from .base import LEAD_MOBILE, OTHER_DID, SALES_DID, TelephonyTestCase

IST = datetime.timezone(datetime.timedelta(hours=5, minutes=30))


def smartflo_li():
    return LeadInteraction.objects.filter(telephony_provider='SMARTFLO')


class OutboundWebhookTests(TelephonyTestCase):
    def setUp(self):
        super().setUp()
        resp, _ = self.start_click_to_call(ref_id='REF-100')
        self.assertEqual(resp.status_code, 202, resp.data)
        self.call = SmartfloCall.objects.get(ref_id='REF-100')

    def answered(self, **extra):
        payload = {'event': 'customer_answered', 'ref_id': 'REF-100', 'call_id': 'CALL-100',
                   'direction': 'click_to_call', 'start_stamp': '2026-12-01T10:00:00+05:30',
                   'answer_stamp': '2026-12-01T10:00:12+05:30'}
        payload.update(extra)
        return self.webhook(payload)

    def hangup(self, billsec=45, **extra):
        payload = {'event': 'hangup', 'ref_id': 'REF-100', 'call_id': 'CALL-100', 'direction': 'click_to_call',
                   'call_status': 'answered', 'start_stamp': '2026-12-01T10:00:00+05:30',
                   'end_stamp': '2026-12-01T10:01:00+05:30', 'duration': 60, 'billsec': billsec,
                   'recording_url': 'https://cloudphone.example/file/recording?callId=CALL-100&token=t'}
        payload.update(extra)
        return self.webhook(payload)

    def test_answered_then_hangup_creates_one_interaction(self):
        self.assertEqual(self.answered().status_code, 200)
        self.assertEqual(self.hangup().status_code, 200)
        self.assertEqual(smartflo_li().count(), 1)
        li = smartflo_li().get()
        self.assertEqual(li.author, self.sales)
        self.assertEqual(li.student, self.lead)
        self.assertTrue(li.is_matched)
        self.assertEqual(li.interaction_type, 'CALL')
        self.assertEqual(li.call_direction, 'OUTGOING')
        self.assertEqual(li.call_status, 'CONNECTED')
        self.assertEqual(li.customer_number, LEAD_MOBILE)
        self.call.refresh_from_db()
        self.assertEqual(self.call.status, SmartfloCall.COMPLETED)
        self.assertEqual(self.call.call_id, 'CALL-100')
        self.assertEqual(self.call.interaction, li)

    def test_call_duration_equals_billsec_and_no_audio_attached(self):
        self.hangup(billsec=45)
        li = smartflo_li().get()
        self.assertEqual(li.call_duration, 45)
        self.assertFalse(li.audio_recording)

    def test_interaction_date_equals_call_start_time(self):
        self.hangup()
        li = smartflo_li().get()
        self.assertEqual(li.date, datetime.datetime(2026, 12, 1, 10, 0, 0, tzinfo=IST))

    def test_same_event_twice_is_idempotent(self):
        self.hangup()
        self.hangup()
        self.assertEqual(smartflo_li().count(), 1)
        self.assertEqual(smartflo_li().get().call_duration, 45)
        self.assertEqual(SmartfloCall.objects.count(), 1)
        self.assertEqual(SmartfloEvent.objects.filter(processed=True).count(), 2)

    def test_out_of_order_hangup_before_answered(self):
        self.hangup(billsec=30)
        self.answered()
        self.assertEqual(smartflo_li().count(), 1)
        li = smartflo_li().get()
        self.assertEqual(li.call_status, 'CONNECTED')
        self.assertEqual(li.call_duration, 30)
        self.call.refresh_from_db()
        self.assertEqual(self.call.status, SmartfloCall.COMPLETED)

    def test_status_never_goes_backwards(self):
        self.hangup(billsec=20)
        self.webhook({'event': 'customer_missed', 'ref_id': 'REF-100', 'direction': 'click_to_call'})
        self.webhook({'event': 'dialed_on_agent', 'ref_id': 'REF-100', 'direction': 'click_to_call'})
        self.call.refresh_from_db()
        self.assertEqual(self.call.status, SmartfloCall.COMPLETED)
        li = smartflo_li().get()
        self.assertEqual(li.call_status, 'CONNECTED')
        self.assertEqual(li.call_duration, 20)

    def test_agent_missed_creates_missed_interaction(self):
        self.webhook({'event': 'agent_missed', 'ref_id': 'REF-100', 'call_id': 'CALL-100',
                      'direction': 'click_to_call', 'call_status': 'missed'})
        # A generic hangup for the same call must not turn it into a lead call
        self.webhook({'event': 'hangup', 'ref_id': 'REF-100', 'call_id': 'CALL-100',
                      'direction': 'click_to_call', 'call_status': 'missed', 'billsec': 0})
        self.call.refresh_from_db()
        self.assertEqual(self.call.status, SmartfloCall.AGENT_MISSED)
        li = smartflo_li().get()  # salesperson did not answer: a MISSED row, 0 sec, note
        self.assertEqual((li.call_status, li.call_duration, li.author), ('MISSED', 0, self.sales))
        self.assertEqual(li.notes, 'Salesperson did not answer (Smartflo)')

    def test_inferred_customer_missed_corrected_by_explicit_agent_missed(self):
        self.webhook({'event': 'hangup', 'ref_id': 'REF-100', 'direction': 'click_to_call',
                      'call_status': 'missed', 'billsec': 0, 'end_stamp': '2026-12-01T10:00:40+05:30'})
        self.assertEqual(smartflo_li().count(), 1)
        self.assertEqual(smartflo_li().get().call_status, 'MISSED')
        self.webhook({'event': 'agent_missed', 'ref_id': 'REF-100', 'direction': 'click_to_call'})
        self.call.refresh_from_db()
        self.assertEqual(self.call.status, SmartfloCall.AGENT_MISSED)
        self.assertEqual(smartflo_li().count(), 1)  # same row kept (never deleted), still MISSED
        self.assertEqual(smartflo_li().get().notes, 'Salesperson did not answer (Smartflo)')

    def test_customer_missed_is_logged_as_missed(self):
        self.webhook({'event': 'customer_missed', 'ref_id': 'REF-100', 'call_id': 'CALL-100',
                      'direction': 'click_to_call', 'start_stamp': '2026-12-01T10:00:00+05:30'})
        li = smartflo_li().get()
        self.assertEqual(li.call_status, 'MISSED')
        self.assertEqual(li.call_duration, 0)
        self.assertEqual(li.author, self.sales)

    def test_bare_hangup_completes_answered_call(self):
        self.answered()
        self.call.refresh_from_db()
        self.assertEqual(self.call.status, SmartfloCall.ANSWERED)
        # Hangup without billsec, call_status or end_stamp: the call is over, so it must not stay ANSWERED
        self.webhook({'event': 'hangup', 'ref_id': 'REF-100', 'call_id': 'CALL-100', 'direction': 'click_to_call'})
        self.call.refresh_from_db()
        self.assertEqual(self.call.status, SmartfloCall.COMPLETED)
        li = smartflo_li().get()
        self.assertEqual(li.call_status, 'CONNECTED')  # COMPLETED is still counted as connected
        self.assertEqual(li.call_duration, 0)          # no billsec reported: duration stays 0
        # The salesperson can call again straight away
        self.assertEqual(self.start_click_to_call(ref_id='REF-101')[0].status_code, 202)

    def test_hangup_with_zero_billsec_on_initiated_call_is_missed(self):
        self.webhook({'event': 'hangup', 'ref_id': 'REF-100', 'call_id': 'CALL-100', 'direction': 'click_to_call',
                      'billsec': 0})
        self.call.refresh_from_db()
        self.assertEqual(self.call.status, SmartfloCall.CUSTOMER_MISSED)
        self.assertFalse(self.call.status_explicit)  # an explicit agent_missed event may still correct it
        self.assertEqual(smartflo_li().get().call_status, 'MISSED')
        self.assertEqual(self.start_click_to_call(ref_id='REF-101')[0].status_code, 202)

    def test_match_by_custom_identifier_when_ref_id_missing(self):
        self.webhook({'event': 'customer_answered', 'call_id': 'CALL-100', 'direction': 'click_to_call',
                      'custom_identifier': '{"crm_call_id": "%d"}' % self.call.pk})
        self.call.refresh_from_db()
        self.assertEqual(self.call.call_id, 'CALL-100')
        self.assertEqual(self.call.status, SmartfloCall.ANSWERED)
        self.assertEqual(SmartfloCall.objects.count(), 1)

    def test_form_encoded_dollar_keys(self):
        resp = self.webhook({'$event': 'hangup', '$ref_id': 'REF-100', '$call_id': 'CALL-100',
                             '$direction': 'click_to_call', '$call_status': 'Answered', '$billsec': '12',
                             '$start_stamp': '2026-12-01 10:00:00'}, fmt='multipart')
        self.assertEqual(resp.status_code, 200)
        li = smartflo_li().get()
        self.assertEqual(li.call_duration, 12)
        # A timestamp without a zone is read in SMARTFLO_TIMEZONE (IST)
        self.assertEqual(li.date, datetime.datetime(2026, 12, 1, 10, 0, 0, tzinfo=IST))


class InboundWebhookTests(TelephonyTestCase):
    def inbound(self, caller, did=SALES_DID, call_id='IN-1', **extra):
        payload = {'event': 'hangup', 'call_id': call_id, 'direction': 'inbound',
                   'caller_id_number': caller, 'call_to_number': did,
                   'start_stamp': '2026-12-01T11:00:00+05:30', 'end_stamp': '2026-12-01T11:02:00+05:30'}
        payload.update(extra)
        return self.webhook(payload)

    def test_salesperson_resolved_by_dialled_number(self):
        # Dialled number arrives without '+' and the caller as a 10-digit number
        self.inbound('9876543210', did='918041110001', call_status='answered', billsec=90)
        li = smartflo_li().get()
        self.assertEqual(li.author, self.sales)
        self.assertEqual(li.student, self.lead)
        self.assertEqual(li.call_direction, 'INCOMING')
        self.assertEqual(li.call_status, 'CONNECTED')
        self.assertEqual(li.call_duration, 90)
        self.assertEqual(li.receiver_number, SALES_DID)

    def test_salesperson_is_never_found_by_user_phone_number(self):
        # sales2 has the dialled number as their profile phone, but owns no DID
        self.sales2.phone_number = OTHER_DID
        self.sales2.save()
        self.inbound(LEAD_MOBILE, did=OTHER_DID, call_status='answered', billsec=10)
        call = SmartfloCall.objects.get(call_id='IN-1')
        self.assertIsNone(call.agent)
        self.assertEqual(LeadInteraction.objects.count(), 0)

    def test_inbound_missed_logged_under_did_owner(self):
        self.inbound(LEAD_MOBILE, call_status='missed', billsec=0)
        li = smartflo_li().get()
        self.assertEqual(li.author, self.sales)
        self.assertEqual(li.call_status, 'MISSED')
        self.assertEqual(li.call_duration, 0)
        self.assertEqual(SmartfloCall.objects.get(call_id='IN-1').status, SmartfloCall.MISSED)

    def test_unknown_caller_logged_unmatched_under_did_owner(self):
        self.inbound('+971501234567', call_status='answered', billsec=33)
        li = smartflo_li().get()
        self.assertIsNone(li.student)
        self.assertFalse(li.is_matched)
        self.assertEqual(li.author, self.sales)
        self.assertEqual(li.customer_number, '+971501234567')

    def test_overseas_number_does_not_match_on_last_10_digits(self):
        # Same last 10 digits as an Indian lead, different country
        self.inbound('+449876543210', call_status='answered', billsec=5)
        li = smartflo_li().get()
        self.assertIsNone(li.student)

    def test_disabled_agent_gets_no_interaction(self):
        self.agent.is_enabled = False
        self.agent.save()
        self.inbound(LEAD_MOBILE, call_status='answered', billsec=10)
        call = SmartfloCall.objects.get(call_id='IN-1')
        self.assertEqual(call.agent, self.sales)
        self.assertEqual(LeadInteraction.objects.count(), 0)

    def test_ringing_then_hangup_single_row(self):
        self.webhook({'event': 'dialed_on_agent', 'call_id': 'IN-1', 'direction': 'inbound',
                      'caller_id_number': LEAD_MOBILE, 'call_to_number': SALES_DID})
        self.assertEqual(LeadInteraction.objects.count(), 0)
        self.inbound(LEAD_MOBILE, call_status='answered', billsec=40)
        self.assertEqual(smartflo_li().count(), 1)
        self.assertEqual(SmartfloCall.objects.count(), 1)


class WebhookSecurityTests(TelephonyTestCase):
    PAYLOAD = {'event': 'hangup', 'call_id': 'SEC-1', 'direction': 'inbound',
               'caller_id_number': LEAD_MOBILE, 'call_to_number': SALES_DID, 'billsec': 5,
               'call_status': 'answered'}

    def test_bad_secret_rejected(self):
        resp = self.webhook(self.PAYLOAD, secret='wrong')
        self.assertEqual(resp.status_code, 403)
        self.assertEqual(SmartfloEvent.objects.count(), 0)
        self.assertEqual(SmartfloCall.objects.count(), 0)

    def test_missing_secret_rejected(self):
        self.assertEqual(self.webhook(self.PAYLOAD, secret=None).status_code, 403)
        self.assertEqual(SmartfloEvent.objects.count(), 0)

    @override_settings(SMARTFLO_WEBHOOK_SECRET='')
    def test_unconfigured_secret_rejects_everything(self):
        self.assertEqual(self.webhook(self.PAYLOAD, secret='').status_code, 403)

    @override_settings(SMARTFLO_ALLOWED_IPS='10.9.9.9')
    def test_ip_allowlist(self):
        self.assertEqual(self.webhook(self.PAYLOAD).status_code, 403)

    def test_not_throttled(self):
        # Default anon/write throttles are 100/min and 30/min; Smartflo posts from few IPs
        for i in range(40):
            payload = dict(self.PAYLOAD, call_id=f'SEC-{i}')
            self.assertEqual(self.webhook(payload).status_code, 200)
        self.assertEqual(SmartfloCall.objects.count(), 40)

    def test_unusable_event_still_200_and_kept(self):
        resp = self.webhook({'event': 'hangup', 'direction': 'inbound'})
        self.assertEqual(resp.status_code, 200)
        event = SmartfloEvent.objects.get()
        self.assertFalse(event.processed)
        self.assertIn('neither call_id nor ref_id', event.error)


class MentorIsolationWebhookTests(TelephonyTestCase):
    def test_webhooks_never_write_student_feedback(self):
        before = StudentFeedback.objects.count()
        self.webhook({'event': 'hangup', 'call_id': 'M-1', 'direction': 'inbound',
                      'caller_id_number': LEAD_MOBILE, 'call_to_number': SALES_DID,
                      'call_status': 'answered', 'billsec': 15})
        self.webhook({'event': 'hangup', 'call_id': 'M-2', 'direction': 'inbound',
                      'caller_id_number': LEAD_MOBILE, 'call_to_number': SALES_DID,
                      'call_status': 'missed'})
        self.assertEqual(StudentFeedback.objects.count(), before)
        self.assertFalse(LeadInteraction.objects.filter(author=self.mentor).exists())

    def test_mentor_with_a_did_row_is_still_ignored(self):
        # Even if someone bypasses admin validation, a mentor never becomes an active agent
        TelephonyAgent.objects.create(user=self.mentor, agent_number='+919900000009',
                                      did_number=OTHER_DID, is_enabled=True)
        self.webhook({'event': 'hangup', 'call_id': 'M-3', 'direction': 'inbound',
                      'caller_id_number': LEAD_MOBILE, 'call_to_number': OTHER_DID,
                      'call_status': 'answered', 'billsec': 15})
        self.assertEqual(StudentFeedback.objects.count(), 0)
        self.assertEqual(LeadInteraction.objects.count(), 0)
