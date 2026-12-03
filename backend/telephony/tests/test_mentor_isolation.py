"""
Mentor isolation, end to end. Together with:
- test_click_to_call.MentorIsolationClickToCallTests (no agent row for mentors, no click-to-call, config off)
- test_webhook.MentorIsolationWebhookTests (no StudentFeedback writes, hand-made mentor agent row ignored)
- test_reports.MobileDuplicateGuardTests.test_mentor_unchanged (mentor phone-app calls untouched)
"""
import datetime

from core.models import StudentFeedback
from crm.models import LeadInteraction
from telephony.models import SmartfloCall

from .base import LEAD_MOBILE, OTHER_DID, SALES_DID, TelephonyTestCase


class MentorIsolationEndToEndTests(TelephonyTestCase):
    def setUp(self):
        super().setUp()
        # A mentor whose own phone number is a Smartflo DID and also the salesperson's agent mobile
        self.mentor.phone_number = SALES_DID
        self.mentor.save()
        self.student = self.make_lead('Enrolled', '+919812300000', assigned_to=self.sales, lead_status='ENROLLED')
        self.feedback = StudentFeedback.objects.create(
            student=self.student, mentor=self.mentor, feedback_date=datetime.date(2026, 11, 30),
            status='CALL_DONE', feedback='Weekly check-in', call_status='CONNECTED', call_duration=120,
            call_direction='OUTGOING', customer_number='+919812300000', mobile_call_id='mentor-call-1')

    def snapshot(self):
        return list(StudentFeedback.objects.order_by('pk').values())

    def test_full_sales_flow_leaves_mentor_data_untouched(self):
        before = self.snapshot()
        # click-to-call -> answered -> hangup -> notes
        self.start_click_to_call(ref_id='R-ISO')
        self.webhook({'event': 'customer_answered', 'ref_id': 'R-ISO', 'direction': 'click_to_call'})
        self.webhook({'event': 'hangup', 'ref_id': 'R-ISO', 'direction': 'click_to_call',
                      'call_status': 'answered', 'billsec': 50})
        call = SmartfloCall.objects.get(ref_id='R-ISO')
        self.client.force_authenticate(user=self.sales)
        self.client.post(f'/api/telephony/calls/{call.pk}/notes/', {'notes': 'ok'}, format='json')
        # inbound missed + unknown caller -> create lead
        self.webhook({'event': 'hangup', 'call_id': 'IN-ISO-1', 'direction': 'inbound',
                      'caller_id_number': LEAD_MOBILE, 'call_to_number': SALES_DID, 'call_status': 'missed'})
        self.webhook({'event': 'hangup', 'call_id': 'IN-ISO-2', 'direction': 'inbound',
                      'caller_id_number': '+971501230000', 'call_to_number': SALES_DID,
                      'call_status': 'answered', 'billsec': 9})
        unmatched = SmartfloCall.objects.get(call_id='IN-ISO-2')
        self.client.force_authenticate(user=self.sales)
        self.client.post(f'/api/telephony/calls/{unmatched.pk}/create-lead/', {'first_name': 'X'}, format='json')

        self.assertEqual(self.snapshot(), before)
        self.assertFalse(LeadInteraction.objects.filter(author=self.mentor).exists())
        self.assertFalse(SmartfloCall.objects.filter(agent=self.mentor).exists())

    def test_mentor_is_never_found_by_phone_number(self):
        # The dialled number equals the mentor's profile phone, but only TelephonyAgent.did_number counts
        self.webhook({'event': 'hangup', 'call_id': 'IN-ISO-3', 'direction': 'inbound',
                      'caller_id_number': LEAD_MOBILE, 'call_to_number': SALES_DID,
                      'call_status': 'answered', 'billsec': 12})
        call = SmartfloCall.objects.get(call_id='IN-ISO-3')
        self.assertEqual(call.agent, self.sales)
        self.assertEqual(call.interaction.author, self.sales)

    def test_unknown_did_never_falls_back_to_a_mentor(self):
        self.mentor.phone_number = OTHER_DID
        self.mentor.save()
        self.webhook({'event': 'hangup', 'call_id': 'IN-ISO-4', 'direction': 'inbound',
                      'caller_id_number': LEAD_MOBILE, 'call_to_number': OTHER_DID,
                      'call_status': 'answered', 'billsec': 12})
        self.assertIsNone(SmartfloCall.objects.get(call_id='IN-ISO-4').agent)
        self.assertEqual(LeadInteraction.objects.count(), 0)

    def test_mentors_student_calling_sales_number_is_a_sales_call_only(self):
        before = self.snapshot()
        self.webhook({'event': 'hangup', 'call_id': 'IN-ISO-5', 'direction': 'inbound',
                      'caller_id_number': '+919812300000', 'call_to_number': SALES_DID,
                      'call_status': 'answered', 'billsec': 20})
        li = SmartfloCall.objects.get(call_id='IN-ISO-5').interaction
        self.assertEqual((li.author, li.student), (self.sales, self.student))
        self.assertEqual(self.snapshot(), before)

    def test_mentor_gets_nothing_from_phase2_endpoints(self):
        self.start_click_to_call(ref_id='R-ISO2')
        call = SmartfloCall.objects.get(ref_id='R-ISO2')
        self.client.force_authenticate(user=self.mentor)
        self.assertEqual(self.client.get('/api/telephony/active-call/').status_code, 403)
        self.assertEqual(self.client.get('/api/telephony/calls/unmatched/').data, {'results': []})
        self.assertEqual(self.client.post(f'/api/telephony/calls/{call.pk}/notes/', {'notes': 'x'},
                                          format='json').status_code, 403)
        self.assertEqual(self.client.post(f'/api/telephony/calls/{call.pk}/create-lead/', {},
                                          format='json').status_code, 403)
