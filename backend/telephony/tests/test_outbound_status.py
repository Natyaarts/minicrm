"""
Click-to-call (outbound) final status: CONNECTED only if the CUSTOMER answered (call_status of a hangup payload),
everything else MISSED with 0 sec and no recording link. Payloads follow the shape of production SmartfloCalls
279-285 (numbers anonymised): billsec counts from the salesperson answering and includes the customer's ringing,
x_call_connected is "1" even for missed calls.
"""
import itertools
from io import StringIO

from django.core.management import call_command

from crm.models import LeadInteraction
from telephony.models import SmartfloCall, SmartfloEvent
from telephony.services import cdr, events, ledger

from .base import LEAD_MOBILE, SALES_DID, TelephonyTestCase

AGENT_MOBILE = '+919900000001'
REF, CALL_ID = 'REF-OUT-1', 'CALL-OUT-1'


def base_payload(**extra):
    payload = {
        'ref_id': REF, 'call_id': CALL_ID, 'uuid': CALL_ID, 'direction': 'clicktocall',
        'caller_id_number': SALES_DID, 'call_to_number': LEAD_MOBILE,
        'customer_number_with_prefix': LEAD_MOBILE, 'answered_agent_number': AGENT_MOBILE,
        'start_stamp': '2026-12-05T10:00:00+05:30', 'answer_stamp': '2026-12-05T10:00:06+05:30',
        'x_call_connected': '1',
    }
    payload.update(extra)
    return payload


def answered_hangup(event='hangup'):
    # Like call 279: customer picked up and talked; billsec 245 includes 11 s of the customer's phone ringing
    return base_payload(event=event, call_status='answered', hangup_cause='disconnected_by_caller',
                        end_stamp='2026-12-05T10:04:11+05:30', duration=251, billsec=245, customer_ring_time=11,
                        recording_url='https://cloudphone.example/file/recording?callId=CALL-OUT-1&token=t')


def missed_hangup(event='hangup', billsec=22):
    # Like calls 280/282-285: salesperson answered, customer did not; billsec > 0 is the customer's ringing
    return base_payload(event=event, call_status='missed', hangup_cause='cancel',
                        end_stamp='2026-12-05T10:00:28+05:30', duration=28, billsec=billsec,
                        customer_ring_time=billsec,
                        recording_url='https://cloudphone.example/file/recording?callId=CALL-OUT-1&token=t')


def smartflo_li():
    return LeadInteraction.objects.filter(telephony_provider='SMARTFLO')


class OutboundStatusTests(TelephonyTestCase):
    def setUp(self):
        super().setUp()
        resp, _ = self.start_click_to_call(ref_id=REF)
        self.assertEqual(resp.status_code, 202, resp.data)
        self.call = SmartfloCall.objects.get(ref_id=REF)

    def send(self, *payloads):
        for p in payloads:
            self.assertEqual(self.webhook(p).status_code, 200)
        self.call.refresh_from_db()

    def assert_connected(self, seconds=234):
        self.assertEqual(self.call.status, SmartfloCall.COMPLETED)
        li = smartflo_li().get()
        self.assertEqual((li.call_status, li.call_duration), ('CONNECTED', seconds))
        self.assertTrue(li.recording_url)
        return li

    def assert_missed(self, status=SmartfloCall.CUSTOMER_MISSED):
        self.assertEqual(self.call.status, status)
        self.assertEqual(self.call.billsec, 0)
        li = smartflo_li().get()
        self.assertEqual((li.call_status, li.call_duration, li.recording_url), ('MISSED', 0, None))
        self.assertEqual(li.author, self.sales)
        self.assertEqual(li.student, self.lead)
        return li

    # ── customer answered ──
    def test_customer_answered_is_connected_with_talk_time(self):
        self.send(answered_hangup())
        li = self.assert_connected(245 - 11)
        self.assertTrue(self.call.status_explicit)
        self.assertEqual(li.call_direction, 'OUTGOING')

    def test_talk_time_from_timestamps_without_billsec(self):
        p = answered_hangup()
        del p['billsec']
        self.send(p)  # 10:04:11 - (10:00:06 + 11 s) = 234
        self.assert_connected(234)

    def test_talk_time_falls_back_to_billsec_without_ring_time(self):
        p = answered_hangup()
        del p['customer_ring_time']
        self.send(p)
        self.assert_connected(245)

    # ── customer missed, either trigger ──
    def test_customer_missed_hangup_trigger(self):
        for billsec in (5, 22, 24, 35):
            with self.subTest(billsec=billsec):
                SmartfloCall.objects.filter(pk=self.call.pk).update(status=SmartfloCall.INITIATED,
                                                                    status_explicit=False, billsec=0)
                self.send(missed_hangup(billsec=billsec))
                self.assert_missed()

    def test_customer_missed_customer_missed_trigger(self):
        self.send(missed_hangup(event='customer_missed'))
        self.assert_missed()

    def test_both_triggers_for_one_missed_call(self):
        self.send(missed_hangup(), missed_hangup(event='customer_missed'))
        self.assert_missed()
        self.assertEqual(smartflo_li().count(), 1)

    def test_agent_leg_signals_never_connect(self):
        # Agent answered, billsec 35, x_call_connected 1, but nothing says the customer answered
        p = missed_hangup(billsec=35)
        del p['call_status']  # hangup_cause "cancel" is the backup
        self.send(p)
        self.assert_missed()
        self.send(base_payload(event='agent_answered', billsec=35))
        self.assert_missed()

    def test_event_without_name_and_billsec_is_not_connected(self):
        self.send(base_payload(billsec=30, end_stamp='2026-12-05T10:00:36+05:30'))
        self.assertNotEqual(self.call.status, SmartfloCall.COMPLETED)
        self.assertFalse(smartflo_li().filter(call_status='CONNECTED').exists())

    # ── agent (salesperson) missed ──
    def test_agent_missed_creates_missed_row_with_note(self):
        self.send(base_payload(event='agent_missed', call_status='missed', answer_stamp=''))
        li = self.assert_missed(SmartfloCall.AGENT_MISSED)
        self.assertEqual(li.notes, ledger.AGENT_MISSED_NOTE)
        # The generic hangup of the same call does not change it
        self.send(missed_hangup(billsec=0))
        self.assert_missed(SmartfloCall.AGENT_MISSED)
        self.assertEqual(smartflo_li().count(), 1)

    def test_customer_missed_corrected_to_agent_missed_keeps_row_and_updates_note(self):
        self.send(missed_hangup())
        li = self.assert_missed()
        self.send(base_payload(event='agent_missed'))
        li2 = self.assert_missed(SmartfloCall.AGENT_MISSED)
        self.assertEqual(li2.pk, li.pk)
        self.assertEqual(li2.notes, ledger.AGENT_MISSED_NOTE)

    def test_typed_note_is_not_overwritten(self):
        self.send(missed_hangup())
        LeadInteraction.objects.filter(pk=smartflo_li().get().pk).update(notes='Will call back')
        self.send(base_payload(event='agent_missed'))
        self.assertEqual(smartflo_li().get().notes, 'Will call back')

    # ── order of events ──
    def test_answered_call_any_event_order(self):
        evs = [base_payload(event='agent_answered', billsec=0), base_payload(event='customer_answered'),
               answered_hangup()]
        for order in itertools.permutations(evs):
            with self.subTest(order=[e['event'] for e in order]):
                LeadInteraction.objects.all().delete()
                SmartfloCall.objects.filter(pk=self.call.pk).update(
                    status=SmartfloCall.INITIATED, status_explicit=False, billsec=0, interaction=None)
                self.send(*order)
                self.assert_connected(234)

    def test_missed_call_any_event_order(self):
        evs = [base_payload(event='agent_answered'), missed_hangup(), missed_hangup(event='customer_missed')]
        for order in itertools.permutations(evs):
            with self.subTest(order=[e['event'] for e in order]):
                LeadInteraction.objects.all().delete()
                SmartfloCall.objects.filter(pk=self.call.pk).update(
                    status=SmartfloCall.INITIATED, status_explicit=False, billsec=0, interaction=None)
                self.send(*order)
                self.assert_missed()

    def test_final_verdict_corrects_earlier_connected(self):
        self.send(base_payload(event='customer_answered'))
        self.assertEqual(smartflo_li().get().call_status, 'CONNECTED')
        self.send(missed_hangup())
        self.assert_missed()

    def test_final_verdict_corrects_earlier_missed(self):
        self.send(base_payload(event='hangup', billsec=0))  # no call_status / hangup_cause: inferred missed
        self.assertFalse(self.call.status_explicit)
        self.assertEqual(smartflo_li().get().call_status, 'MISSED')
        self.send(answered_hangup())
        self.assert_connected(234)
        self.assertEqual(smartflo_li().count(), 1)

    def test_conflicting_final_verdicts_connected_wins_either_order(self):
        for order in ((answered_hangup(), missed_hangup(event='customer_missed')),
                      (missed_hangup(event='customer_missed'), answered_hangup())):
            with self.subTest(first=order[0]['call_status']):
                LeadInteraction.objects.all().delete()
                SmartfloCall.objects.filter(pk=self.call.pk).update(
                    status=SmartfloCall.INITIATED, status_explicit=False, billsec=0, interaction=None)
                self.send(*order)
                self.assert_connected(234)

    # ── call-records sync ──
    def record(self, status='answered', answered_seconds=60):
        return {'call_id': CALL_ID, 'direction': 'click_to_call', 'status': status,
                'answered_seconds': answered_seconds, 'call_duration': answered_seconds + 5,
                'client_number': LEAD_MOBILE, 'did_number': SALES_DID, 'agent_number': AGENT_MOBILE,
                'date': '2026-12-05', 'time': '10:00:00', 'end_stamp': '2026-12-05 10:01:05',
                'recording_url': 'https://cloudphone.example/rec.mp3'}

    def test_sync_cannot_upgrade_final_missed(self):
        self.send(missed_hangup())
        events.process_payload(cdr.record_to_payload(self.record()))
        self.call.refresh_from_db()
        self.assert_missed()

    def test_sync_cannot_upgrade_inferred_missed(self):
        self.send(base_payload(event='hangup', billsec=0))
        events.process_payload(cdr.record_to_payload(self.record()))
        self.call.refresh_from_db()
        self.assert_missed()

    def test_sync_answered_is_not_final_and_webhook_corrects_it(self):
        self.send(base_payload(event='dialed_on_agent'))
        events.process_payload(cdr.record_to_payload(self.record()))
        self.call.refresh_from_db()
        self.assertEqual(self.call.status, SmartfloCall.COMPLETED)
        self.assertFalse(self.call.status_explicit)
        self.send(missed_hangup())
        self.assert_missed()

    def test_sync_missed_record_is_missed(self):
        self.send(base_payload(event='dialed_on_agent'))
        events.process_payload(cdr.record_to_payload(self.record(status='missed', answered_seconds=24)))
        self.call.refresh_from_db()
        self.assert_missed()


class InboundUnchangedTests(TelephonyTestCase):
    def inbound(self, **extra):
        payload = {'event': 'hangup', 'call_id': 'IN-9', 'direction': 'inbound', 'caller_id_number': LEAD_MOBILE,
                   'call_to_number': SALES_DID, 'start_stamp': '2026-12-05T11:00:00+05:30',
                   'end_stamp': '2026-12-05T11:02:00+05:30'}
        payload.update(extra)
        return self.webhook(payload)

    def test_inbound_answered_uses_billsec(self):
        self.inbound(call_status='answered', billsec=90, customer_ring_time=11)
        li = smartflo_li().get()
        self.assertEqual((li.call_status, li.call_duration), ('CONNECTED', 90))

    def test_inbound_billsec_without_status_still_connected(self):
        self.inbound(billsec=40)
        self.assertEqual(smartflo_li().get().call_status, 'CONNECTED')

    def test_inbound_missed(self):
        self.inbound(call_status='missed', billsec=0)
        li = smartflo_li().get()
        self.assertEqual((li.call_status, li.call_duration), ('MISSED', 0))
        self.assertEqual(SmartfloCall.objects.get(call_id='IN-9').status, SmartfloCall.MISSED)


class FixOutboundStatusCommandTests(TelephonyTestCase):
    def setUp(self):
        super().setUp()
        self.start_click_to_call(ref_id=REF)
        self.call = SmartfloCall.objects.get(ref_id=REF)

    def run_cmd(self, *args):
        out = StringIO()
        call_command('smartflo_fix_outbound_status', *args, stdout=out)
        return out.getvalue()

    def make_legacy_connected_missed_call(self):
        """A missed call that the old rule logged as CONNECTED 22 s with a recording link."""
        self.webhook(missed_hangup())
        li = smartflo_li().get()
        SmartfloCall.objects.filter(pk=self.call.pk).update(status=SmartfloCall.COMPLETED, status_explicit=True,
                                                            billsec=22)
        LeadInteraction.objects.filter(pk=li.pk).update(call_status='CONNECTED', call_duration=22,
                                                        recording_url='https://crm.example/rec?sig=x')
        return li

    def test_dry_run_writes_nothing(self):
        li = self.make_legacy_connected_missed_call()
        out = self.run_cmd('--show-events')
        self.assertIn('DRY RUN', out)
        self.assertIn('COMPLETED (22s) -> CUSTOMER_MISSED (0s)', out)
        self.assertIn(f'LI #{li.pk}: CONNECTED 22s rec=yes -> MISSED 0s rec=no', out)
        self.assertIn("call_status='missed'", out)
        li.refresh_from_db()
        self.call.refresh_from_db()
        self.assertEqual((li.call_status, li.call_duration, self.call.status), ('CONNECTED', 22, 'COMPLETED'))

    def test_apply_fixes_call_and_interaction(self):
        li = self.make_legacy_connected_missed_call()
        out = self.run_cmd('--apply')
        self.assertIn('call_changed=1', out)
        li.refresh_from_db()
        self.call.refresh_from_db()
        self.assertEqual((li.call_status, li.call_duration, li.recording_url), ('MISSED', 0, None))
        self.assertEqual((self.call.status, self.call.billsec), (SmartfloCall.CUSTOMER_MISSED, 0))
        # Second run: nothing left to do
        self.assertIn('call_changed=0, li_updated=0, li_created=0', self.run_cmd('--apply'))

    def test_apply_fixes_connected_talk_time(self):
        self.webhook(answered_hangup())
        SmartfloCall.objects.filter(pk=self.call.pk).update(billsec=245)
        LeadInteraction.objects.filter(telephony_provider='SMARTFLO').update(call_duration=245)
        self.run_cmd('--apply')
        self.assertEqual(smartflo_li().get().call_duration, 234)

    def test_creates_missed_row_for_past_agent_missed_call(self):
        self.webhook(base_payload(event='agent_missed'))
        smartflo_li().delete()  # as the old rule left it: no LeadInteraction
        out = self.run_cmd('--apply')
        self.assertIn('li_created=1', out)
        li = smartflo_li().get()
        self.assertEqual((li.call_status, li.call_duration, li.author, li.student),
                         ('MISSED', 0, self.sales, self.lead))
        self.assertEqual(li.notes, ledger.AGENT_MISSED_NOTE)

    def test_never_deletes_and_skips_calls_without_hangup_event(self):
        self.webhook(base_payload(event='customer_answered'))
        before = LeadInteraction.objects.count()
        out = self.run_cmd('--apply')
        self.assertIn('no_hangup_event=1', out)
        self.assertEqual(LeadInteraction.objects.count(), before)
        self.assertEqual(SmartfloEvent.objects.count(), 1)

    def test_since_filter(self):
        self.make_legacy_connected_missed_call()
        self.assertIn('examined=0', self.run_cmd('--since', '2100-01-01'))
