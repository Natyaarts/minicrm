"""
Rule 2 of telephony/guards.py for what the phone app really logs for a Smartflo call: a number truncated to
"+91" + last 6 digits of the customer's number, and a second Save of the same phone call with no number.
Also the smartflo_mark_phone_duplicates cleanup command, and what a MOBILE_DUPLICATE row does with the phone's
recording (never stored) and in the interaction lists (hidden, still reachable by id).
"""
import datetime
import shutil
import struct
import tempfile
from io import StringIO

from django.core.files.uploadedfile import SimpleUploadedFile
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


_audio_seq = 0


def m4a(seconds=21):
    """Minimal M4A bytes (mvhd with this duration), unique per call so the cross-call audio hash check passes."""
    global _audio_seq
    _audio_seq += 1
    mvhd = b'mvhd' + bytes(4) + bytes(8) + struct.pack('>II', 1000, seconds * 1000)
    return SimpleUploadedFile(f'call_{_audio_seq}.m4a', b'ftypM4A ' + struct.pack('>I', _audio_seq) + mvhd,
                              content_type='audio/m4a')


class DuplicateRecordingAndListTests(TelephonyTestCase):
    """The phone's copy of a Smartflo call: label returned, phone recording never stored, hidden in lists."""
    c2c = TruncatedNumberDuplicateTests.c2c
    inbound = TruncatedNumberDuplicateTests.inbound
    phone_post = TruncatedNumberDuplicateTests.phone_post

    def setUp(self):
        super().setUp()
        media = tempfile.mkdtemp(prefix='smartflo-dup-media-')
        self.addCleanup(shutil.rmtree, media, ignore_errors=True)
        media_override = override_settings(MEDIA_ROOT=media)
        media_override.enable()
        self.addCleanup(media_override.disable)

    def post_with_audio(self, number, user=None, start=None, mobile_call_id=None, duration=21):
        DuplicateRecordingAndListTests._seq = getattr(DuplicateRecordingAndListTests, '_seq', 0) + 1
        payload = {'customer_number': number, 'caller_number': number, 'interaction_type': 'CALL',
                   'call_direction': 'INCOMING', 'call_status': 'CONNECTED', 'call_duration': duration,
                   'mobile_call_id': mobile_call_id or f'audio-{DuplicateRecordingAndListTests._seq}',
                   'audio_recording': m4a(duration)}
        if start is not None:
            payload['start_time'] = iso(start)
        self.client.force_authenticate(user=user or self.sales)
        return self.client.post(INTERACTIONS, payload, format='multipart')

    def patch_audio(self, row, user=None):
        self.client.force_authenticate(user=user or self.sales)
        return self.client.patch(f'{INTERACTIONS}{row.pk}/', {'audio_recording': m4a()}, format='multipart')

    def list_ids(self, **params):
        self.client.force_authenticate(user=self.sales)
        resp = self.client.get(INTERACTIONS, params)
        self.assertEqual(resp.status_code, 200, resp.data)
        data = resp.data.get('results', resp.data) if isinstance(resp.data, dict) else resp.data
        return {row['id'] for row in data}

    # ── create ──
    def test_duplicate_create_returns_label_and_stores_no_recording(self):
        self.c2c(THENMOZHI_LEAD, ago(60))
        resp = self.post_with_audio('+91719073', start=ago(55))
        self.assertEqual(resp.status_code, 201, resp.data)
        self.assertEqual(resp.data['telephony_provider'], 'MOBILE_DUPLICATE')
        self.assertIs(resp.data['skip_recording_upload'], True)
        row = LeadInteraction.objects.get(pk=resp.data['id'])
        self.assertFalse(row.audio_recording)
        self.assertIsNone(row.audio_file_hash)
        # The rest of the row is kept as before (status and duration from the phone)
        self.assertEqual((row.call_status, row.call_duration), ('CONNECTED', 21))

    def test_real_incoming_call_still_stores_its_recording(self):
        self.c2c(THENMOZHI_LEAD, ago(60))
        resp = self.post_with_audio('+919812300000', start=ago(55))   # another caller: a real call
        self.assertEqual(resp.status_code, 201, resp.data)
        self.assertEqual(resp.data['telephony_provider'], 'MOBILE_APP')
        self.assertIs(resp.data['skip_recording_upload'], False)
        self.assertTrue(LeadInteraction.objects.get(pk=resp.data['id']).audio_recording)

    def test_mentor_recording_unchanged(self):
        self.c2c(THENMOZHI_LEAD, ago(60))
        resp = self.post_with_audio('+91719073', user=self.mentor, start=ago(55))
        self.assertEqual(resp.status_code, 201, resp.data)
        self.assertEqual(resp.data['telephony_provider'], 'MOBILE_APP')
        self.assertTrue(LeadInteraction.objects.get(pk=resp.data['id']).audio_recording)

    def test_repeated_save_of_a_duplicate_does_not_attach_the_recording(self):
        self.c2c(THENMOZHI_LEAD, ago(60))
        first = self.phone_post('+91719073', start=ago(55))
        self.assertEqual(first.telephony_provider, 'MOBILE_DUPLICATE')
        resp = self.post_with_audio('+91719073', start=ago(55), mobile_call_id=first.mobile_call_id)
        self.assertEqual(resp.status_code, 200, resp.data)
        self.assertEqual(resp.data['telephony_provider'], 'MOBILE_DUPLICATE')
        self.assertIs(resp.data['skip_recording_upload'], True)
        first.refresh_from_db()
        self.assertFalse(first.audio_recording)

    def test_full_lead_number_and_smartflo_number_duplicates_store_no_recording(self):
        self.c2c(THENMOZHI_LEAD, ago(60))
        for number in (THENMOZHI_LEAD, SALES_DID):   # rule 2 by the full number, rule 1 (Smartflo number)
            resp = self.post_with_audio(number, start=ago(55))
            self.assertEqual(resp.status_code, 201, resp.data)
            self.assertEqual(resp.data['telephony_provider'], 'MOBILE_DUPLICATE', number)
            self.assertIs(resp.data['skip_recording_upload'], True, number)
            self.assertFalse(LeadInteraction.objects.get(pk=resp.data['id']).audio_recording, number)

    # ── hidden / private number: labelled by time alone, may be a genuine call -> recording kept ──
    def test_hidden_number_duplicate_keeps_its_recording(self):
        self.c2c(THENMOZHI_LEAD, ago(60))
        for number in ('', 'Unknown'):
            resp = self.post_with_audio(number)
            self.assertEqual(resp.status_code, 201, resp.data)
            self.assertEqual(resp.data['telephony_provider'], 'MOBILE_DUPLICATE', number)  # still labelled
            self.assertIs(resp.data['skip_recording_upload'], False, number)               # app uploads it
            row = LeadInteraction.objects.get(pk=resp.data['id'])
            self.assertTrue(row.audio_recording, number)
            self.assertTrue(row.audio_file_hash, number)

    def test_patch_recording_onto_hidden_number_duplicate_is_stored(self):
        self.c2c(THENMOZHI_LEAD, ago(60))
        row = self.phone_post('', duration=21)
        self.assertEqual(row.telephony_provider, 'MOBILE_DUPLICATE')
        resp = self.patch_audio(row)
        self.assertEqual(resp.status_code, 200, resp.data)
        row.refresh_from_db()
        self.assertEqual(row.telephony_provider, 'MOBILE_DUPLICATE')
        self.assertTrue(row.audio_recording)

    # ── PATCH (background upload of older app versions) ──
    def test_patch_recording_onto_duplicate_is_dropped(self):
        self.c2c(THENMOZHI_LEAD, ago(60))
        row = self.phone_post('+91719073', start=ago(55))
        resp = self.patch_audio(row)
        self.assertEqual(resp.status_code, 200, resp.data)
        self.assertEqual(resp.data['telephony_provider'], 'MOBILE_DUPLICATE')
        row.refresh_from_db()
        self.assertFalse(row.audio_recording)
        self.assertEqual((row.call_status, row.call_duration), ('CONNECTED', 21))

    def test_patch_recording_onto_phone_relabelled_after_webhook_is_dropped(self):
        self.make_lead('Inbound', THENMOZHI_LEAD, assigned_to=self.sales)
        row = self.phone_post('+91719073', start=ago(30), duration=25)
        self.assertEqual(row.telephony_provider, 'MOBILE_APP')
        self.inbound(THENMOZHI_LEAD, ago(35))   # webhook arrives later and relabels the phone row
        resp = self.patch_audio(row)
        self.assertEqual(resp.status_code, 200, resp.data)
        row.refresh_from_db()
        self.assertEqual(row.telephony_provider, 'MOBILE_DUPLICATE')
        self.assertFalse(row.audio_recording)

    def test_patch_recording_onto_real_call_still_stored(self):
        row = self.phone_post('+919812300000', start=ago(55))
        resp = self.patch_audio(row)
        self.assertEqual(resp.status_code, 200, resp.data)
        self.assertEqual(resp.data['telephony_provider'], 'MOBILE_APP')
        row.refresh_from_db()
        self.assertTrue(row.audio_recording)

    # ── lists ──
    def test_lists_hide_duplicates_but_the_row_stays_reachable(self):
        self.c2c(THENMOZHI_LEAD, ago(60))
        dup = self.phone_post('+91719073', start=ago(55))
        real = self.phone_post('+919812300000', start=ago(30))
        smartflo_row = LeadInteraction.objects.get(telephony_provider='SMARTFLO')
        self.assertEqual(dup.telephony_provider, 'MOBILE_DUPLICATE')
        self.assertIsNone(dup.student_id)

        plain = self.list_ids()
        self.assertNotIn(dup.pk, plain)
        self.assertIn(real.pk, plain)
        self.assertIn(smartflo_row.pk, plain)
        unmatched = self.list_ids(student_id='unmatched')
        self.assertNotIn(dup.pk, unmatched)
        self.assertIn(real.pk, unmatched)
        self.assertNotIn(dup.pk, self.list_ids(interaction_type='CALL', call_status='CONNECTED'))

        self.client.force_authenticate(user=self.sales)
        resp = self.client.get(f'{INTERACTIONS}{dup.pk}/')
        self.assertEqual(resp.status_code, 200)
        self.assertEqual(resp.data['telephony_provider'], 'MOBILE_DUPLICATE')
        self.assertEqual(LeadInteraction.objects.filter(pk=dup.pk).count(), 1)  # kept, never deleted

    # ── start_time from the review screen (the app now sends it for Smartflo users) ──
    def test_late_save_matched_by_start_time(self):
        call = self.c2c(THENMOZHI_LEAD, ago(15 * 60))
        # A real click-to-call row is created when the call starts (the guard searches by created_at)
        SmartfloCall.objects.filter(pk=call.pk).update(created_at=call.start_at)
        # Save tapped ~15 minutes after the call: with the real start time it is still recognised ...
        self.assertEqual(self.phone_post('+91719073', start=ago(15 * 60 - 5)).telephony_provider, 'MOBILE_DUPLICATE')
        # ... without it the guard can only guess from the save time, and misses it (as before)
        self.assertEqual(self.phone_post('+91719073').telephony_provider, 'MOBILE_APP')
