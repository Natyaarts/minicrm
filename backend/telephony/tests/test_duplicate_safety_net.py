"""
Rule 2 of telephony/guards.py: a phone-app INCOMING row for the same salesperson and customer as a
SmartfloCall within +-2 minutes is MOBILE_DUPLICATE, whatever number the phone showed. Both orders.
"""
import datetime

from django.test import override_settings
from django.utils import timezone

from crm.models import LeadInteraction
from telephony.models import SmartfloCall, TelephonyAgent

from .base import LEAD_MOBILE, OTHER_DID, SALES_DID, TelephonyTestCase

INTERACTIONS = '/api/crm/interactions/'


def iso(dt):
    return dt.isoformat()


class DuplicateSafetyNetTests(TelephonyTestCase):
    _seq = 0

    def phone_post(self, user=None, number=LEAD_MOBILE, direction='INCOMING', start=None, status='CONNECTED',
                   duration=30):
        DuplicateSafetyNetTests._seq += 1
        payload = {'customer_number': number, 'caller_number': number, 'interaction_type': 'CALL',
                   'call_direction': direction, 'call_status': status, 'call_duration': duration,
                   'mobile_call_id': f'phone-{DuplicateSafetyNetTests._seq}'}
        if start is not None:
            payload['start_time'] = iso(start)
        self.client.force_authenticate(user=user or self.sales)
        resp = self.client.post(INTERACTIONS, payload, format='json')
        self.assertEqual(resp.status_code, 201, resp.data)
        return LeadInteraction.objects.get(pk=resp.data['id'])

    def c2c_completed(self, start, billsec=40, ref='REF-SN'):
        self.start_click_to_call(ref_id=ref)
        self.webhook({'event': 'hangup', 'ref_id': ref, 'call_id': f'C-{ref}', 'direction': 'click_to_call',
                      'call_status': 'answered', 'billsec': billsec, 'duration': billsec + 10,
                      'start_stamp': iso(start), 'end_stamp': iso(start + datetime.timedelta(seconds=billsec + 10))})
        return SmartfloCall.objects.get(ref_id=ref)

    def inbound(self, start, caller=LEAD_MOBILE, call_id='IN-SN', status='answered', billsec=30):
        self.webhook({'event': 'hangup', 'call_id': call_id, 'direction': 'inbound', 'caller_id_number': caller,
                      'call_to_number': SALES_DID, 'call_status': status, 'billsec': billsec,
                      'start_stamp': iso(start), 'end_stamp': iso(start + datetime.timedelta(seconds=billsec + 5))})
        return SmartfloCall.objects.get(call_id=call_id)

    # ── webhook first ──
    def test_webhook_first_then_phone_row_with_customer_number(self):
        now = timezone.now()
        self.c2c_completed(now - datetime.timedelta(seconds=60))
        row = self.phone_post(start=now - datetime.timedelta(seconds=55))
        self.assertEqual(row.telephony_provider, 'MOBILE_DUPLICATE')

    def test_webhook_first_phone_row_without_start_time_uses_post_time(self):
        self.c2c_completed(timezone.now() - datetime.timedelta(seconds=90))
        self.assertEqual(self.phone_post().telephony_provider, 'MOBILE_DUPLICATE')

    def test_long_call_matches_until_two_minutes_after_its_end(self):
        start = timezone.now() - datetime.timedelta(minutes=20)
        self.inbound(start, billsec=19 * 60)  # ended ~1 minute ago
        self.assertEqual(self.phone_post().telephony_provider, 'MOBILE_DUPLICATE')

    # ── phone first ──
    def test_phone_first_then_webhook_relabels_phone_row(self):
        now = timezone.now()
        row = self.phone_post(start=now - datetime.timedelta(seconds=30))
        self.assertEqual(row.telephony_provider, 'MOBILE_APP')
        self.inbound(now - datetime.timedelta(seconds=40))
        row.refresh_from_db()
        self.assertEqual(row.telephony_provider, 'MOBILE_DUPLICATE')
        smartflo_rows = LeadInteraction.objects.filter(telephony_provider='SMARTFLO')
        self.assertEqual(smartflo_rows.count(), 1)

    def test_phone_first_missed_call_auto_logged_then_webhook(self):
        row = self.phone_post(status='MISSED', duration=0)  # app auto-logs a missed call, no start_time
        self.inbound(timezone.now() - datetime.timedelta(seconds=20), status='missed', billsec=0)
        row.refresh_from_db()
        self.assertEqual(row.telephony_provider, 'MOBILE_DUPLICATE')

    def test_reports_count_the_call_once_in_both_orders(self):
        now = timezone.now()
        self.phone_post(start=now - datetime.timedelta(seconds=30))   # phone first
        self.inbound(now - datetime.timedelta(seconds=35))
        self.inbound(now - datetime.timedelta(seconds=10), call_id='IN-SN-2')   # webhook first
        self.phone_post(start=now - datetime.timedelta(seconds=8))
        admin = self.sales.__class__.objects.create_user(username='sn_admin', password='x', role='ADMIN')
        self.client.force_authenticate(user=admin)
        resp = self.client.get('/api/crm/call-analytics/')
        self.assertEqual(resp.data['summary']['total_calls'], 2)

    def test_lead_timeline_hides_duplicates_but_keeps_rows(self):
        now = timezone.now()
        self.inbound(now - datetime.timedelta(seconds=40))
        dup = self.phone_post(start=now - datetime.timedelta(seconds=35))
        self.assertEqual((dup.telephony_provider, dup.student), ('MOBILE_DUPLICATE', self.lead))
        self.client.force_authenticate(user=self.sales)
        timeline = self.client.get('/api/crm/interactions/', {'student_id': self.lead.pk}).data
        rows = timeline.get('results', timeline)
        self.assertEqual([r['telephony_provider'] for r in rows], ['SMARTFLO'])
        self.assertTrue(LeadInteraction.objects.filter(pk=dup.pk).exists())
        # The plain list (no student_id, e.g. the app's call history and recording sync) hides it too
        listed = self.client.get('/api/crm/interactions/', {'interaction_type': 'CALL'}).data
        self.assertNotIn(dup.pk, [r['id'] for r in listed.get('results', listed)])

    # ── must NOT be marked ──
    def test_outside_window_not_marked(self):
        self.inbound(timezone.now() - datetime.timedelta(minutes=10), billsec=60)  # ended ~8.9 min ago
        self.assertEqual(self.phone_post().telephony_provider, 'MOBILE_APP')

    def test_phone_first_outside_window_not_relabelled(self):
        row = self.phone_post(start=timezone.now() - datetime.timedelta(minutes=10))
        self.inbound(timezone.now() - datetime.timedelta(seconds=30))
        row.refresh_from_db()
        self.assertEqual(row.telephony_provider, 'MOBILE_APP')

    def test_outgoing_sim_retry_after_agent_missed_is_kept(self):
        self.start_click_to_call(ref_id='REF-AM')
        self.webhook({'event': 'agent_missed', 'ref_id': 'REF-AM', 'direction': 'click_to_call'})
        row = self.phone_post(direction='OUTGOING')
        self.assertEqual(row.telephony_provider, 'MOBILE_APP')

    def test_failed_click_to_call_never_matches(self):
        from unittest import mock
        from .base import fake_response
        self.client.force_authenticate(user=self.sales)
        with mock.patch('telephony.client.requests.request',
                        return_value=fake_response(400, {'success': False, 'message': 'Originate failed'})):
            self.client.post('/api/telephony/click-to-call/', {'lead_id': self.lead.pk}, format='json')
        self.assertEqual(SmartfloCall.objects.get().status, SmartfloCall.FAILED)
        self.assertEqual(self.phone_post().telephony_provider, 'MOBILE_APP')

    def test_different_customer_not_marked(self):
        self.inbound(timezone.now() - datetime.timedelta(seconds=30))
        self.assertEqual(self.phone_post(number='+919811199999').telephony_provider, 'MOBILE_APP')

    def test_other_salespersons_call_not_used(self):
        TelephonyAgent.objects.create(user=self.sales2, agent_number='+919900000002', did_number=OTHER_DID,
                                      is_enabled=True)
        self.inbound(timezone.now() - datetime.timedelta(seconds=30))  # sales' call
        self.assertEqual(self.phone_post(user=self.sales2).telephony_provider, 'MOBILE_APP')

    def test_phone_first_rows_of_other_users_never_relabelled(self):
        mentor_row = self.phone_post(user=self.mentor)
        other_row = self.phone_post(user=self.sales2)
        self.inbound(timezone.now() - datetime.timedelta(seconds=20))
        mentor_row.refresh_from_db()
        other_row.refresh_from_db()
        self.assertEqual((mentor_row.telephony_provider, other_row.telephony_provider), ('MOBILE_APP', 'MOBILE_APP'))

    def test_disabled_agent_not_marked(self):
        self.inbound(timezone.now() - datetime.timedelta(seconds=30))
        self.agent.is_enabled = False
        self.agent.save()
        self.assertEqual(self.phone_post().telephony_provider, 'MOBILE_APP')

    @override_settings(SMARTFLO_ENABLED=False)
    def test_flag_off_not_marked(self):
        SmartfloCall.objects.create(direction='INBOUND', agent=self.sales, call_id='X',
                                    customer_number_e164=LEAD_MOBILE, status=SmartfloCall.COMPLETED,
                                    start_at=timezone.now())
        self.assertEqual(self.phone_post().telephony_provider, 'MOBILE_APP')
