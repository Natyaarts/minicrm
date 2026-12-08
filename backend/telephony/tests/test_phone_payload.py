from django.test import SimpleTestCase

from telephony.payload import parse_payload, status_from_event
from telephony.phone import format_for_smartflo, same_number, to_e164

from .base import LEAD_MOBILE, TelephonyTestCase


class E164Tests(SimpleTestCase):
    def test_indian_formats(self):
        for raw in ('9876543210', '09876543210', '919876543210', '+91 98765-43210', 'tel:+919876543210'):
            self.assertEqual(to_e164(raw), '+919876543210', raw)

    def test_international(self):
        self.assertEqual(to_e164('+971 50 123 4567'), '+971501234567')
        self.assertEqual(to_e164('00971501234567'), '+971501234567')
        self.assertEqual(to_e164('971501234567'), '+971501234567')

    def test_garbage(self):
        for raw in (None, '', 'abc', '12345'):
            self.assertEqual(to_e164(raw), '')

    def test_same_number(self):
        self.assertTrue(same_number('08041110001', '+918041110001'))
        self.assertFalse(same_number('+449876543210', '+919876543210'))

    def test_format_for_smartflo(self):
        self.assertEqual(format_for_smartflo('+919876543210', 'digits'), '919876543210')
        self.assertEqual(format_for_smartflo('+919876543210', 'e164'), '+919876543210')
        self.assertEqual(format_for_smartflo('+919876543210', 'national'), '9876543210')
        self.assertEqual(format_for_smartflo('+971501234567', 'national'), '971501234567')


class LeadMatchTests(TelephonyTestCase):
    def test_prefers_active_non_duplicate(self):
        from telephony.phone import match_lead
        dup = self.make_lead('Dup', '9876543210')
        dup.lead_status = 'DUPLICATE'
        dup.save()
        lead, matched = match_lead('09876543210')
        self.assertTrue(matched)
        self.assertEqual(lead, self.lead)

    def test_prefers_owner(self):
        from telephony.phone import match_lead
        other = self.make_lead('Other owner', LEAD_MOBILE, assigned_to=self.sales2)
        self.assertEqual(match_lead(LEAD_MOBILE, prefer_owner=self.sales)[0], self.lead)
        self.assertEqual(match_lead(LEAD_MOBILE, prefer_owner=self.sales2)[0], other)


class PayloadTests(SimpleTestCase):
    def test_direction_values(self):
        for raw in ('click_to_call', 'clicktocall', '_outbound', 'outbound'):
            self.assertEqual(parse_payload({'direction': raw, 'call_id': '1'}).direction, 'OUTBOUND', raw)
        for raw in ('_inbound', 'inbound', 'Inbound'):
            self.assertEqual(parse_payload({'direction': raw, 'call_id': '1'}).direction, 'INBOUND', raw)

    def test_unfilled_template_variables_ignored(self):
        ev = parse_payload({'call_id': '1', 'ref_id': '$ref_id', 'recording_url': '$recording_url'})
        self.assertIsNone(ev.ref_id)
        self.assertEqual(ev.recording_url, '')

    def test_generic_hangup_status(self):
        answered = parse_payload({'call_status': 'Answered', 'billsec': '20', 'end_stamp': '2026-12-01 10:00:00'})
        self.assertEqual(status_from_event(answered, 'INBOUND'), ('COMPLETED', True))
        missed = parse_payload({'call_status': 'Missed', 'end_stamp': '2026-12-01 10:00:00'})
        self.assertEqual(status_from_event(missed, 'INBOUND'), ('MISSED', True))
        self.assertEqual(status_from_event(missed, 'OUTBOUND'), ('CUSTOMER_MISSED', False))
        agent_missed = parse_payload({'call_status': 'Missed', 'hangup_cause': 'Missed by agent'})
        self.assertEqual(status_from_event(agent_missed, 'OUTBOUND'), ('AGENT_MISSED', False))

    def test_hangup_event_is_always_final(self):
        bare = parse_payload({'event': 'hangup', 'ref_id': 'R1'})  # no billsec, call_status or end_stamp
        self.assertEqual(status_from_event(bare, 'OUTBOUND', current_status='ANSWERED'), ('COMPLETED', True))
        self.assertEqual(status_from_event(bare, 'OUTBOUND', current_status='INITIATED'), ('CUSTOMER_MISSED', False))
        self.assertEqual(status_from_event(bare, 'INBOUND', current_status='INITIATED'), ('MISSED', True))
        self.assertEqual(status_from_event(bare, None), ('MISSED', True))  # direction unknown
        talked = parse_payload({'event': 'hangup', 'ref_id': 'R1', 'billsec': '7'})
        self.assertEqual(status_from_event(talked, 'OUTBOUND', current_status='INITIATED'), ('COMPLETED', True))
        by_status = parse_payload({'event': 'hangup', 'ref_id': 'R1', 'call_status': 'Answered'})
        self.assertEqual(status_from_event(by_status, 'OUTBOUND', current_status='INITIATED'), ('COMPLETED', True))
        agent_missed = parse_payload({'event': 'hangup', 'ref_id': 'R1', 'missed_agents': '0501234001'})
        self.assertEqual(status_from_event(agent_missed, 'OUTBOUND', current_status='INITIATED'),
                         ('AGENT_MISSED', False))

    def test_non_hangup_events_unchanged(self):
        ringing = parse_payload({'event': 'dialed_on_agent', 'ref_id': 'R1'})
        self.assertEqual(status_from_event(ringing, 'OUTBOUND', current_status='INITIATED'), ('INITIATED', True))
        leg = parse_payload({'event': 'agent_answered', 'ref_id': 'R1'})
        self.assertEqual(status_from_event(leg, 'OUTBOUND', current_status='INITIATED'), (None, True))
        no_event = parse_payload({'ref_id': 'R1'})  # no event and nothing to go on: still no status
        self.assertEqual(status_from_event(no_event, 'OUTBOUND', current_status='ANSWERED'), (None, False))

    def test_epoch_timestamps(self):
        ev = parse_payload({'start_stamp': '1764583200'})
        self.assertEqual(ev.start_at.timestamp(), 1764583200)
