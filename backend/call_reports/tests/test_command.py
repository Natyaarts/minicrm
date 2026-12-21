"""The management command: --dry-run without Interakt / AWS keys, --test writes, option checks, config errors."""
import io
import os
import subprocess
import sys
import tempfile
from unittest import mock

from django.core.management import CommandError, call_command
from django.conf import settings
from django.test import override_settings

from call_reports import conf
from call_reports.models import DailyCallReportSend
from crm.models import LeadInteraction
from notifications.models import Notification
from telephony.models import SmartfloCall as SC

from .base import AWS_SECRET, CEO, DAY, ME, SIGNATURE, TOKEN, FakeS3, InteraktMock, ReportTestCase, ist

POST = 'call_reports.services.interakt.requests.post'
S3 = 'call_reports.services.image_store._client'
NO_KEYS = dict(INTERAKT_API_KEY='', CALL_REPORT_S3_BUCKET='', CALL_REPORT_AWS_ACCESS_KEY_ID='',
               CALL_REPORT_AWS_SECRET_ACCESS_KEY='', CALL_REPORT_ENABLED=False)


class CommandTests(ReportTestCase):
    def call(self, *args):
        out = io.StringIO()
        call_command('send_daily_call_report', *args, stdout=out)
        return out.getvalue()

    def counts(self):
        return (DailyCallReportSend.objects.count(), LeadInteraction.objects.count(), SC.objects.count())

    @override_settings(**NO_KEYS)
    def test_dry_run_without_any_keys_writes_only_the_local_png(self):
        self.make_call(self.bde, 'out', SC.COMPLETED, ist(DAY, 10), billsec=60)
        before = self.counts()
        path = os.path.join(tempfile.mkdtemp(), 'r.png')
        with mock.patch(POST) as post, mock.patch(S3) as s3, \
                mock.patch('call_reports.services.cdr_today.sync_today') as sync:
            out = self.call('--dry-run', '--date', str(DAY), '--out', path)
        post.assert_not_called()
        s3.assert_not_called()
        sync.assert_not_called()
        self.assertEqual(self.counts(), before)            # no database writes at all
        self.assertTrue(open(path, 'rb').read().startswith(b'\x89PNG'))
        self.assertIn('Asha Bde', out)
        self.assertIn('TOTAL', out)
        self.assertIn("'21 Dec 2026'", out)
        self.assertIn('Interakt + S3 configured: no', out)

    def test_dry_run_masks_numbers_and_hides_secrets(self):
        out = self.call('--dry-run', '--date', str(DAY), '--out', os.path.join(tempfile.mkdtemp(), 'r.png'))
        for secret in (TOKEN, AWS_SECRET, '9800000001'):
            self.assertNotIn(secret, out)
        self.assertIn('+91******0001', out)

    def test_test_send_writes_only_a_test_row_and_one_private_image(self):
        fake, s3 = InteraktMock(), FakeS3()
        before = self.counts()
        notes = Notification.objects.count()
        with mock.patch(POST, side_effect=fake), mock.patch(S3, return_value=s3), \
                mock.patch('call_reports.services.cdr_today.sync_today') as sync, \
                mock.patch('call_reports.services.cdr_compare.compare') as compare:
            out = self.call('--test', '--to', '+91 98000 00009')
        sync.assert_not_called()                            # --test never runs the CDR sync
        compare.assert_not_called()                         # nor the CDR comparison
        self.assertEqual(Notification.objects.count(), notes)   # nor admin alerts
        self.assertEqual(fake.sent_to, ['9800000009'])
        self.assertEqual(fake.calls[0]['json']['countryCode'], '+91')
        self.assertEqual(len(s3.puts), 1)
        row = DailyCallReportSend.objects.get()
        self.assertEqual((row.is_test, row.status, row.recipient), (True, DailyCallReportSend.ACCEPTED, '+919800000009'))
        self.assertEqual(self.counts(), (before[0] + 1, before[1], before[2]))   # nothing else written
        self.assertIn('accepted by Interakt', out)
        self.assertNotIn(SIGNATURE, out)
        self.assertNotIn(TOKEN, out)

    def test_option_checks(self):
        for args in (['--to', ME], ['--test', '--force'], ['--dry-run', '--test'], ['--date', '21-12-2026'],
                     ['--test', '--to', '+14155550100']):
            with self.subTest(args=args), self.assertRaises(CommandError):
                self.call(*args)

    @override_settings(CALL_REPORT_SEND_TIME='9pm')
    def test_bad_setting_is_a_clear_error(self):
        with self.assertRaisesMessage(CommandError, 'CALL_REPORT_SEND_TIME must be HH:MM'):
            self.call('--dry-run')


class ConfTests(ReportTestCase):
    def test_parsers(self):
        self.assertEqual(conf.parse_weekdays('Sat, sunday'), {5, 6})
        self.assertEqual(conf.parse_weekdays('6'), {6})
        with self.assertRaises(conf.ConfigError):
            conf.parse_weekdays('someday')
        self.assertEqual(conf.parse_numbers('+919800000001, 919800000001', 'X'), ['+919800000001'])
        with self.assertRaises(conf.ConfigError):
            conf.parse_numbers('12', 'X')
        with self.assertRaises(conf.ConfigError):
            conf.parse_indian_numbers('+14155550100', 'X')

    @override_settings(CALL_REPORT_SEND_TIME='23:40', CALL_REPORT_CUTOFF_TIME='23:30')
    def test_cutoff_must_be_after_send_time(self):
        with self.assertRaises(conf.ConfigError):
            conf.load()

    @override_settings(CALL_REPORT_IMAGE_URL_HOURS='200')
    def test_signed_link_at_most_7_days(self):
        with self.assertRaises(conf.ConfigError):
            conf.load()

    @override_settings(CALL_REPORT_AWS_ACCESS_KEY_ID='AKIAONLYHALF', CALL_REPORT_AWS_SECRET_ACCESS_KEY='')
    def test_report_aws_keys_both_or_neither(self):
        with self.assertRaises(conf.ConfigError):
            conf.load()

    def test_enabled_accepts_only_true_false_1_0_empty(self):
        for value, expected in (('true', True), ('TRUE', True), (' 1 ', True), (True, True), ('false', False),
                                ('False', False), ('0', False), ('', False), (None, False), (False, False)):
            with self.subTest(value=value):
                self.assertIs(conf.parse_bool(value, 'X'), expected)
        for value in ('True # on', 'ture', 'yes', 'on', 't', '2', 'off', 'no'):
            with self.subTest(value=value), override_settings(CALL_REPORT_ENABLED=value), \
                    self.assertRaises(conf.ConfigError):
                conf.load()

    def test_site_still_starts_with_a_bad_enabled_value(self):
        code = ('import django; django.setup(); from django.conf import settings; '
                'print(repr(settings.CALL_REPORT_ENABLED)); from call_reports import conf\n'
                'try:\n    conf.load()\nexcept conf.ConfigError as e:\n    print("ConfigError:", e)')
        env = {**os.environ, 'DJANGO_SETTINGS_MODULE': 'config.settings', 'CALL_REPORT_ENABLED': 'True  # on'}
        done = subprocess.run([sys.executable, '-c', code], cwd=settings.BASE_DIR, env=env, capture_output=True,
                              text=True, timeout=120)
        self.assertEqual(done.returncode, 0, done.stderr[-2000:])
        self.assertIn("'True  # on'", done.stdout)
        self.assertIn('ConfigError: CALL_REPORT_ENABLED must be true, false, 1, 0 or empty', done.stdout)

    def test_bad_phone_number_error_is_masked(self):
        with override_settings(CALL_REPORT_RECIPIENTS='+919800000001 / 98000000019'), \
                self.assertRaises(conf.ConfigError) as caught:
            conf.load()
        self.assertNotIn('9800000001', str(caught.exception))

    def test_secrets_not_in_repr(self):
        text = repr(conf.load())
        for secret in (TOKEN, AWS_SECRET):
            self.assertNotIn(secret, text)


class ScheduledConfigErrorTests(ReportTestCase):
    def call(self, *args):
        call_command('send_daily_call_report', *args, stdout=io.StringIO())

    def alerts(self):
        return list(Notification.objects.filter(user=self.superadmin).values_list('title', 'message'))

    @override_settings(CALL_REPORT_ENABLED='True  # the on/off switch')
    def test_scheduled_run_alerts_admins_then_fails(self):
        with mock.patch(POST) as post, mock.patch(S3) as s3:
            for _ in range(3):                                   # every 5-minute run: one alert per 12 hours
                with self.assertRaisesMessage(CommandError, 'CALL_REPORT_ENABLED must be'):
                    self.call()
        post.assert_not_called()
        s3.assert_not_called()
        self.assertEqual(DailyCallReportSend.objects.count(), 0)
        alerts = self.alerts()
        self.assertEqual(len(alerts), 1)
        self.assertEqual(alerts[0][0], 'Daily call report: settings error')
        self.assertIn('CALL_REPORT_ENABLED must be true, false, 1, 0 or empty', alerts[0][1])

    @override_settings(CALL_REPORT_RECIPIENTS=CEO + ' / 98000000019')
    def test_alert_text_masks_numbers_and_has_no_secrets(self):
        with self.assertRaises(CommandError):
            self.call()
        (title, message), = self.alerts()
        for secret in ('9800000001', TOKEN, AWS_SECRET):
            self.assertNotIn(secret, message)

    @override_settings(CALL_REPORT_ENABLED='ture')
    def test_manual_commands_fail_without_alerting(self):
        for args in (['--dry-run'], ['--test', '--to', ME], ['--date', str(DAY)], ['--force']):
            with self.subTest(args=args), self.assertRaises(CommandError):
                self.call(*args)
        self.assertEqual(self.alerts(), [])
