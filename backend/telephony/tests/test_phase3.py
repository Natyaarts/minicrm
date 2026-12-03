import datetime
import shutil
import tempfile
from io import StringIO
from unittest import mock

from django.core.management import call_command
from django.core.management.base import CommandError
from django.test import override_settings
from django.utils import timezone

from core.models import StudentFeedback
from crm.models import LeadInteraction
from telephony.client import SmartfloError
from telephony.models import SmartfloCall
from telephony.recordings import signature

from .base import LEAD_MOBILE, OTHER_DID, SALES_DID, TelephonyTestCase

AUDIO = b'ID3' + b'\x00' * 2048
REC_URL = 'https://cloudphone.example/file/recording?callId=C-1&type=rec&token=abc'


def audio_response(status=200, content=AUDIO, content_type='audio/mpeg'):
    resp = mock.Mock()
    resp.status_code = status
    resp.headers = {'Content-Type': content_type}
    resp.iter_content.return_value = [content]
    return resp


class MediaRootMixin:
    def setUp(self):
        super().setUp()
        self._media = tempfile.mkdtemp(prefix='smartflo-test-media-')
        self._media_override = override_settings(MEDIA_ROOT=self._media, SMARTFLO_PUBLIC_BASE_URL='https://crm.test')
        self._media_override.enable()

    def tearDown(self):
        self._media_override.disable()
        shutil.rmtree(self._media, ignore_errors=True)
        super().tearDown()


class RecordingProxyTests(MediaRootMixin, TelephonyTestCase):
    def setUp(self):
        super().setUp()
        self.webhook({'event': 'hangup', 'call_id': 'IN-REC', 'direction': 'inbound',
                      'caller_id_number': LEAD_MOBILE, 'call_to_number': SALES_DID,
                      'call_status': 'answered', 'billsec': 42, 'recording_url': REC_URL})
        self.call = SmartfloCall.objects.get(call_id='IN-REC')
        self.url = f'/api/telephony/calls/{self.call.pk}/recording/'

    def get(self, user=None, sig=None):
        self.client.force_authenticate(user=user)
        params = {'sig': sig} if sig is not None else {}
        return self.client.get(self.url, params)

    def test_interaction_points_to_signed_absolute_proxy_link(self):
        li = self.call.interaction
        self.assertEqual(li.recording_url, f'https://crm.test{self.url}?sig={signature(self.call.pk)}')
        self.assertEqual(li.call_duration, 42)  # recording never changes Smartflo's billsec
        self.assertFalse(li.audio_recording)

    def test_missed_call_has_no_recording_link(self):
        self.webhook({'event': 'hangup', 'call_id': 'IN-MISS', 'direction': 'inbound',
                      'caller_id_number': LEAD_MOBILE, 'call_to_number': SALES_DID,
                      'call_status': 'missed', 'recording_url': REC_URL})
        self.assertIsNone(SmartfloCall.objects.get(call_id='IN-MISS').interaction.recording_url)

    def test_signed_link_downloads_once_then_streams_stored_copy(self):
        with mock.patch('telephony.recordings.requests.get', return_value=audio_response()) as get:
            first = self.get(sig=signature(self.call.pk))
            second = self.get(sig=signature(self.call.pk))
        self.assertEqual(first.status_code, 200)
        self.assertEqual(b''.join(first.streaming_content), AUDIO)
        self.assertEqual(first['Content-Type'], 'audio/mpeg')
        self.assertEqual(b''.join(second.streaming_content), AUDIO)
        self.assertEqual(get.call_count, 1)
        self.call.refresh_from_db()
        self.assertTrue(self.call.recording_file.name.endswith('.mp3'))

    def test_bad_or_missing_signature_for_anonymous(self):
        self.assertEqual(self.get(sig='forged').status_code, 403)
        self.assertEqual(self.get().status_code, 403)
        other = SmartfloCall.objects.create(direction='INBOUND', call_id='OTHER', status=SmartfloCall.COMPLETED)
        self.assertEqual(self.get(sig=signature(other.pk)).status_code, 403)  # signature of another call

    def test_signed_in_users_by_visibility(self):
        with mock.patch('telephony.recordings.requests.get', return_value=audio_response()):
            self.assertEqual(self.get(user=self.sales).status_code, 200)      # the call's salesperson
            self.assertEqual(self.get(user=self.sales2).status_code, 403)     # cannot see the lead
            self.assertEqual(self.get(user=self.mentor).status_code, 403)
            admin = self.sales.__class__.objects.create_user(username='rec_admin', password='x', role='ADMIN')
            self.assertEqual(self.get(user=admin).status_code, 200)

    def test_retries_with_api_token_when_link_is_refused(self):
        with mock.patch('telephony.recordings.requests.get',
                        side_effect=[audio_response(status=403), audio_response()]) as get:
            self.assertEqual(self.get(sig=signature(self.call.pk)).status_code, 200)
        self.assertEqual(get.call_args_list[1].kwargs['headers'], {'Authorization': 'Bearer static-token'})

    def test_download_failures(self):
        with mock.patch('telephony.recordings.requests.get', return_value=audio_response(status=404)):
            self.assertEqual(self.get(sig=signature(self.call.pk)).status_code, 502)
        with mock.patch('telephony.recordings.requests.get',
                        return_value=audio_response(content=b'<html>login</html>', content_type='text/html')):
            self.assertEqual(self.get(sig=signature(self.call.pk)).status_code, 502)
        self.call.refresh_from_db()
        self.assertFalse(self.call.recording_file)

    @override_settings(SMARTFLO_ENABLED=False)
    def test_flag_off(self):
        self.assertEqual(self.get(sig=signature(self.call.pk)).status_code, 404)


def record(**over):
    base = {
        'call_id': 'CDR-1', 'uuid': 'u-1', 'direction': 'inbound', 'status': 'answered', 'service': 'Inbound',
        'date': '2026-12-01', 'time': '11:00:00', 'end_stamp': '2026-12-01 11:01:30',
        'call_duration': 90, 'answered_seconds': 75, 'agent_number': '919900000001',
        'client_number': '919876543210', 'did_number': '918041110001', 'recording_url': REC_URL,
        'hangup_cause': 'NORMAL_CLEARING',
    }
    base.update(over)
    return base


def pages(*page_results, count=None):
    total = count if count is not None else sum(len(p) for p in page_results)
    return [{'count': total, 'limit': 100, 'page': i + 1, 'results': r} for i, r in enumerate(page_results)]


class CdrSyncTests(MediaRootMixin, TelephonyTestCase):
    def run_sync(self, responses, **kwargs):
        out = StringIO()
        with mock.patch('telephony.client.fetch_call_records', side_effect=responses), \
                mock.patch('telephony.recordings.requests.get', return_value=audio_response()):
            call_command('smartflo_sync_cdr', stdout=out, **kwargs)
        return out.getvalue()

    def test_inbound_call_missed_by_webhooks_is_logged_with_recording(self):
        output = self.run_sync(pages([record()]))
        self.assertIn("'processed': 1", output)
        call = SmartfloCall.objects.get(call_id='CDR-1')
        li = call.interaction
        self.assertEqual((li.author, li.student, li.call_duration, li.call_status),
                         (self.sales, self.lead, 75, 'CONNECTED'))
        IST = datetime.timezone(datetime.timedelta(hours=5, minutes=30))
        self.assertEqual(li.date, datetime.datetime(2026, 12, 1, 11, 0, tzinfo=IST))
        call.refresh_from_db()
        self.assertTrue(call.recording_file)  # downloaded by the same run
        self.assertIn('/recording/?sig=', li.recording_url)

    def test_call_known_from_webhook_is_completed_not_duplicated(self):
        self.webhook({'event': 'dialed_on_agent', 'call_id': 'CDR-1', 'direction': 'inbound',
                      'caller_id_number': LEAD_MOBILE, 'call_to_number': SALES_DID})
        self.run_sync(pages([record()]))
        self.assertEqual(SmartfloCall.objects.count(), 1)
        self.assertEqual(LeadInteraction.objects.filter(telephony_provider='SMARTFLO').count(), 1)
        self.assertEqual(SmartfloCall.objects.get().status, SmartfloCall.COMPLETED)

    def test_click_to_call_without_webhooks_is_attached_to_our_call(self):
        self.start_click_to_call(ref_id='REF-CDR')
        ours = SmartfloCall.objects.get(ref_id='REF-CDR')
        start = timezone.localtime(ours.created_at, datetime.timezone(datetime.timedelta(hours=5, minutes=30)))
        self.run_sync(pages([record(call_id='CDR-OUT', direction='outbound', service='Click to Call',
                                    date=start.strftime('%Y-%m-%d'), time=start.strftime('%H:%M:%S'))]))
        self.assertEqual(SmartfloCall.objects.count(), 1)
        ours.refresh_from_db()
        self.assertEqual((ours.call_id, ours.status, ours.billsec), ('CDR-OUT', SmartfloCall.COMPLETED, 75))
        self.assertEqual(ours.interaction.student, self.lead)
        self.assertEqual(ours.interaction.call_direction, 'OUTGOING')

    def test_second_run_skips_complete_calls(self):
        self.run_sync(pages([record()]))
        output = self.run_sync(pages([record()]))
        self.assertIn("'skipped': 1", output)
        self.assertEqual(LeadInteraction.objects.filter(telephony_provider='SMARTFLO').count(), 1)

    def test_pagination(self):
        first = [record(call_id=f'P-{i}', client_number=f'9198765{i:05d}') for i in range(100)]
        second = [record(call_id='P-LAST')]
        output = self.run_sync(pages(first, second, count=101))
        self.assertIn("'records': 101", output)
        self.assertEqual(SmartfloCall.objects.count(), 101)

    def test_dry_run_writes_nothing(self):
        output = self.run_sync(pages([record()]), dry_run=True)
        self.assertIn('would process', output)
        self.assertEqual(SmartfloCall.objects.count(), 0)

    def test_unknown_did_and_mentor_data_untouched(self):
        before = StudentFeedback.objects.count()
        self.run_sync(pages([record(did_number=OTHER_DID.lstrip('+'))]))
        self.assertIsNone(SmartfloCall.objects.get().agent)
        self.assertEqual(LeadInteraction.objects.count(), 0)
        self.assertEqual(StudentFeedback.objects.count(), before)

    def test_api_error_fails_the_command(self):
        with mock.patch('telephony.client.fetch_call_records',
                        side_effect=SmartfloError('auth', 'Smartflo rejected the API token.', 401)):
            with self.assertRaises(CommandError):
                call_command('smartflo_sync_cdr', stdout=StringIO())

    @override_settings(SMARTFLO_ENABLED=False)
    def test_flag_off_does_nothing(self):
        out = StringIO()
        with mock.patch('telephony.client.fetch_call_records') as fetch:
            call_command('smartflo_sync_cdr', stdout=out)
        fetch.assert_not_called()
        self.assertIn('SMARTFLO_ENABLED is off', out.getvalue())

    def test_fetch_call_records_request(self):
        from telephony import client
        with mock.patch('telephony.client.requests.request',
                        return_value=mock.Mock(status_code=200, json=lambda: {'count': 0, 'results': []})) as req:
            client.fetch_call_records(from_dt=datetime.datetime(2026, 12, 1, 5, 30, tzinfo=datetime.timezone.utc),
                                      to_dt=datetime.datetime(2026, 12, 1, 7, 30, tzinfo=datetime.timezone.utc))
        method, url = req.call_args.args
        self.assertEqual((method, url), ('GET', 'https://smartflo.test/v1/call/records'))
        self.assertEqual(req.call_args.kwargs['params']['from_date'], '2026-12-01 11:00:00')  # IST
        self.assertEqual(req.call_args.kwargs['params']['to_date'], '2026-12-01 13:00:00')
