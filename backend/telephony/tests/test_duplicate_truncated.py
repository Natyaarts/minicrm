"""
Rule 2 of telephony/guards.py for what the phone app really logs for a Smartflo call: a number truncated to
"+91" + last 6 digits of the customer's number, and a second Save of the same phone call with no number.
Also the smartflo_mark_phone_duplicates cleanup command.
"""
import datetime
from io import StringIO

from django.core.management import call_command
from django.test import override_settings
from django.utils import timezone

from crm.models import LeadInteraction
from telephony.models import SmartfloCall, TelephonyAgent

from .base import OTHER_DID, SALES_DID, TelephonyTestCase

INTERACTIONS = '/api/crm/interactions/'
THENMOZHI_LEAD = '+919847719073'
MANYA_LEAD = '+919876784951'
JINISHA_LEAD = '+919845821998'
RESHMI_LEAD = '+919812345678'


def iso(dt):
    return dt.isoformat()


def ago(seconds):
    return timezone.now() - datetime.timedelta(seconds=seconds)


class TruncatedNumberDuplicateTests(TelephonyTestCase):
    _seq = 0

    def phone_post(self, number, user=None, direction='INCOMING', start=None, status='CONNECTED', duration=21):
        TruncatedNumberDuplicateTests._seq += 1
        payload = {'customer_number': number, 'caller_number': number, 'interaction_type': 'CALL',
                   'call_direction': direction, 'call_status': status, 'call_duration': duration,
                   'mobile_call_id': f'trunc-{TruncatedNumberDuplicateTests._seq}'}
        if start is not None:
            payload['start_time'] = iso(start)
        self.client.force_authenticate(user=user or self.sales)
        resp = self.client.post(INTERACTIONS, payload, format='json')
        self.assertEqual(resp.status_code, 201, resp.data)
        return LeadInteraction.objects.get(pk=resp.data['id'])

    def c2c(self, lead_mobile, start, billsec=21, ref='REF-T', user=None):
        lead = self.make_lead('Lead', lead_mobile, assigned_to=user or self.sales)
        resp, _ = self.start_click_to_call(user=user, lead=lead, ref_id=ref)
        self.assertEqual(resp.status_code, 202, resp.data)
        payload = {'event': 'hangup', 'ref_id': ref, 'call_id': f'C-{ref}', 'direction': 'click_to_call',
                   'billsec': billsec, 'duration': billsec + 10, 'start_stamp': iso(start),
                   'end_stamp': iso(start + datetime.timedelta(seconds=billsec + 10))}
        if billsec:
            payload['call_status'] = 'answered'
        self.webhook(payload)
        return SmartfloCall.objects.get(ref_id=ref)

    def inbound(self, caller, start, call_id='IN-T', billsec=30):
        self.webhook({'event': 'hangup', 'call_id': call_id, 'direction': 'inbound', 'caller_id_number': caller,
                      'call_to_number': SALES_DID, 'call_status': 'answered', 'billsec': billsec,
                      'start_stamp': iso(start), 'end_stamp': iso(start + datetime.timedelta(seconds=billsec + 5))})
        return SmartfloCall.objects.get(call_id=call_id)

    def smartflo_call(self, number, start, ref, agent=None, status=SmartfloCall.COMPLETED, duration=40):
        return SmartfloCall.objects.create(direction='OUTBOUND', agent=agent or self.sales, ref_id=ref,
                                           customer_number_e164=number, status=status, start_at=start,
                                           end_at=start + datetime.timedelta(seconds=duration), duration=duration)

    def assertProviders(self, rows, expected):
        for r in rows:
            r.refresh_from_db()
        self.assertEqual([r.telephony_provider for r in rows], expected)

    # ── production cases ──
    def test_thenmozhi_truncated_number_and_empty_second_save(self):
        call = self.c2c(THENMOZHI_LEAD, ago(60), billsec=21)
        truncated = self.phone_post('+91719073', start=ago(55), duration=21)
        empty = self.phone_post('', duration=21)  # IDLE handler ran twice: second Save without a number
        self.assertProviders([truncated, empty], ['MOBILE_DUPLICATE', 'MOBILE_DUPLICATE'])
        self.assertEqual(call.status, SmartfloCall.COMPLETED)
        self.assertEqual(LeadInteraction.objects.filter(telephony_provider='SMARTFLO').count(), 1)

    def test_manya_truncated_number_without_start_time(self):
        self.c2c(MANYA_LEAD, ago(90), billsec=53)
        self.assertEqual(self.phone_post('+91784951', duration=53).telephony_provider, 'MOBILE_DUPLICATE')

    def test_jinisha_customer_missed_with_connected_and_missed_phone_rows(self):
        call = self.c2c(JINISHA_LEAD, ago(40), billsec=0)
        self.assertEqual(call.status, SmartfloCall.CUSTOMER_MISSED)
        connected = self.phone_post('+91821998', start=ago(38), duration=8)
        missed = self.phone_post('', status='MISSED', duration=0)
        self.assertProviders([connected, missed], ['MOBILE_DUPLICATE', 'MOBILE_DUPLICATE'])

    def test_phone_first_truncated_and_empty_rows_relabelled_by_inbound_webhook(self):
        self.make_lead('Inbound', THENMOZHI_LEAD, assigned_to=self.sales)
        truncated = self.phone_post('+91719073', start=ago(30), duration=25)
        empty = self.phone_post('Unknown', duration=25)
        self.assertProviders([truncated, empty], ['MOBILE_APP', 'MOBILE_APP'])
        self.inbound(THENMOZHI_LEAD, ago(35))
        self.assertProviders([truncated, empty], ['MOBILE_DUPLICATE', 'MOBILE_DUPLICATE'])

    def test_reshmi_full_number_inbound_still_marked(self):
        self.make_lead('Reshmi', RESHMI_LEAD, assigned_to=self.sales)
        self.inbound(RESHMI_LEAD, ago(40))
        self.assertEqual(self.phone_post(RESHMI_LEAD, start=ago(35)).telephony_provider, 'MOBILE_DUPLICATE')

    def test_full_number_still_matched_when_two_calls_overlap(self):
        self.smartflo_call(THENMOZHI_LEAD, ago(60), 'R-A')
        self.smartflo_call(MANYA_LEAD, ago(50), 'R-B')
        self.assertEqual(self.phone_post(MANYA_LEAD, start=ago(45)).telephony_provider, 'MOBILE_DUPLICATE')

    # ── must NOT be marked ──
    def test_two_overlapping_smartflo_calls_are_ambiguous(self):
        self.smartflo_call(THENMOZHI_LEAD, ago(60), 'R-A')
        self.smartflo_call(MANYA_LEAD, ago(50), 'R-B')
        truncated = self.phone_post('+91784951', start=ago(45))
        empty = self.phone_post('', start=ago(45))
        self.assertProviders([truncated, empty], ['MOBILE_APP', 'MOBILE_APP'])

    def test_two_overlapping_calls_phone_first_not_relabelled(self):
        from telephony.guards import mark_mobile_duplicates
        rows = [LeadInteraction.objects.create(author=self.sales, interaction_type='CALL', customer_number=n,
                                               caller_number=n, call_direction='INCOMING', call_status='CONNECTED',
                                               call_duration=21, start_time=ago(45), telephony_provider='MOBILE_APP')
                for n in ('+91784951', '')]
        self.smartflo_call(THENMOZHI_LEAD, ago(60), 'R-A')
        second = self.smartflo_call(MANYA_LEAD, ago(50), 'R-B')
        self.assertEqual(mark_mobile_duplicates(second), 0)
        self.assertProviders(rows, ['MOBILE_APP', 'MOBILE_APP'])

    def test_different_customer_truncated_number_not_marked(self):
        self.c2c(THENMOZHI_LEAD, ago(60))
        self.assertEqual(self.phone_post('+91784951', start=ago(55)).telephony_provider, 'MOBILE_APP')

    def test_too_short_number_not_matched(self):
        self.c2c(THENMOZHI_LEAD, ago(60))
        self.assertEqual(self.phone_post('+9119073', start=ago(55)).telephony_provider, 'MOBILE_APP')

    def test_other_agent_rows_not_marked(self):
        TelephonyAgent.objects.create(user=self.sales2, agent_number='+919900000002', did_number=OTHER_DID,
                                      is_enabled=True)
        self.c2c(THENMOZHI_LEAD, ago(60))  # sales' call
        rows = [self.phone_post('+91719073', user=self.sales2, start=ago(55)),
                self.phone_post('', user=self.sales2)]
        self.assertProviders(rows, ['MOBILE_APP', 'MOBILE_APP'])

    def test_mentor_rows_not_marked(self):
        self.smartflo_call(THENMOZHI_LEAD, ago(60), 'R-M', agent=self.mentor)
        self.c2c(THENMOZHI_LEAD, ago(60))
        rows = [self.phone_post('+91719073', user=self.mentor, start=ago(55)),
                self.phone_post('', user=self.mentor)]
        self.assertProviders(rows, ['MOBILE_APP', 'MOBILE_APP'])

    def test_outgoing_sim_call_not_marked(self):
        self.c2c(THENMOZHI_LEAD, ago(60))
        rows = [self.phone_post('+91719073', direction='OUTGOING', start=ago(55)),
                self.phone_post('', direction='OUTGOING')]
        self.assertProviders(rows, ['MOBILE_APP', 'MOBILE_APP'])

    def test_empty_number_outside_window_not_marked(self):
        self.c2c(THENMOZHI_LEAD, ago(15 * 60))
        self.assertEqual(self.phone_post('', duration=21).telephony_provider, 'MOBILE_APP')

    def test_failed_call_not_used(self):
        self.smartflo_call(THENMOZHI_LEAD, ago(60), 'R-F', status=SmartfloCall.FAILED)
        rows = [self.phone_post('+91719073', start=ago(55)), self.phone_post('')]
        self.assertProviders(rows, ['MOBILE_APP', 'MOBILE_APP'])

    @override_settings(SMARTFLO_ENABLED=False)
    def test_flag_off_not_marked(self):
        self.smartflo_call(THENMOZHI_LEAD, ago(60), 'R-OFF')
        rows = [self.phone_post('+91719073', start=ago(55)), self.phone_post('')]
        self.assertProviders(rows, ['MOBILE_APP', 'MOBILE_APP'])


class MarkPhoneDuplicatesCommandTests(TelephonyTestCase):
    def existing_row(self, number, user=None, direction='INCOMING', duration=21, start=None, provider='MOBILE_APP'):
        return LeadInteraction.objects.create(author=user or self.sales, interaction_type='CALL',
                                              customer_number=number, caller_number=number,
                                              call_direction=direction, call_status='CONNECTED',
                                              call_duration=duration, start_time=start, telephony_provider=provider)

    def run_cmd(self, **kwargs):
        out = StringIO()
        call_command('smartflo_mark_phone_duplicates', stdout=out, **kwargs)
        return out.getvalue()

    def setUp(self):
        super().setUp()
        start = ago(60)
        self.call = SmartfloCall.objects.create(direction='OUTBOUND', agent=self.sales, ref_id='R-CMD',
                                                customer_number_e164=THENMOZHI_LEAD, status=SmartfloCall.COMPLETED,
                                                start_at=start, end_at=start + datetime.timedelta(seconds=31),
                                                duration=31)
        self.smartflo_row = self.existing_row(THENMOZHI_LEAD, direction='OUTGOING', start=start, provider='SMARTFLO')
        self.truncated = self.existing_row('+91719073', start=ago(55))
        self.empty = self.existing_row('', duration=21)
        self.mentor_row = self.existing_row('', user=self.mentor)
        self.outgoing = self.existing_row('+91719073', direction='OUTGOING', start=ago(55))

    def providers(self):
        rows = [self.smartflo_row, self.truncated, self.empty, self.mentor_row, self.outgoing]
        for r in rows:
            r.refresh_from_db()
        return [r.telephony_provider for r in rows]

    def test_dry_run_by_default_changes_nothing(self):
        out = self.run_cmd()
        self.assertEqual(self.providers(), ['SMARTFLO', 'MOBILE_APP', 'MOBILE_APP', 'MOBILE_APP', 'MOBILE_APP'])
        self.assertIn(f'[DRY-RUN] #{self.truncated.pk} ', out)
        self.assertIn(f'[DRY-RUN] #{self.empty.pk} ', out)
        self.assertIn('truncated number', out)
        self.assertIn('no number on phone row', out)
        self.assertNotIn(f'#{self.mentor_row.pk} ', out)
        self.assertIn('2 would be marked', out)

    def test_apply_marks_only_phone_copies(self):
        self.run_cmd(apply=True)
        self.assertEqual(self.providers(),
                         ['SMARTFLO', 'MOBILE_DUPLICATE', 'MOBILE_DUPLICATE', 'MOBILE_APP', 'MOBILE_APP'])
        self.assertEqual(LeadInteraction.objects.count(), 5)  # nothing deleted

    def test_agent_and_since_filters(self):
        self.assertIn('0 would be marked', self.run_cmd(agent=self.sales2.username))
        tomorrow = (timezone.localdate() + datetime.timedelta(days=1)).isoformat()
        self.assertIn('0 would be marked', self.run_cmd(since=tomorrow))
        self.assertIn('2 would be marked', self.run_cmd(agent=self.sales.username, since='2020-01-01'))
