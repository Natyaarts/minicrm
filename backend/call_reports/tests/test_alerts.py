"""Alerts go only to CALL_REPORT_ALERT_USERNAMES: never to every superadmin (the CEO is one), never a fallback."""
import io
import os
import tempfile
from unittest import mock

from django.core.management import CommandError, call_command
from django.test import override_settings

from call_reports.models import DailyCallReportSend as Log
from call_reports.services import alerts, runner
from notifications.models import DeviceToken, Notification
from telephony.models import SmartfloCall as SC

from .base import CEO, DAY, FakeS3, InteraktMock, ReportTestCase, ist

PUSH = 'notifications.push.send_expo_batch'
POST = 'call_reports.services.interakt.requests.post'
S3 = 'call_reports.services.image_store._client'
SYNC = 'call_reports.services.cdr_today.sync_today'
COMPARE = 'call_reports.services.cdr_compare.compare'


class AlertRecipientTests(ReportTestCase):
    def setUp(self):
        super().setUp()
        # The CEO: a SUPER_ADMIN (and Django superuser) with the app installed, NOT in CALL_REPORT_ALERT_USERNAMES
        self.ceo = self.make_user('ceo', 'SUPER_ADMIN', 'The', 'Ceo', is_superuser=True, is_staff=True)
        DeviceToken.objects.create(user=self.ceo, token='ExponentPushToken[ceo-phone]', platform='ios')
        # The listed alert user (any role works) with a device
        self.tech = self.make_user('tech_ops', 'SALES', 'Tech', 'Ops')
        DeviceToken.objects.create(user=self.tech, token='ExponentPushToken[tech-phone]', platform='android')
        self.push = mock.patch(PUSH).start()
        self.addCleanup(mock.patch.stopall)

    def pushed_to(self):
        return sorted(m['to'] for call in self.push.call_args_list for m in call.args[0])

    def bells(self, user):
        return Notification.objects.filter(user=user).count()

    @override_settings(CALL_REPORT_ALERT_USERNAMES='tech_ops')
    def test_unlisted_superadmin_gets_no_bell_and_no_push(self):
        self.assertEqual(alerts.notify_admins('test', 'something broke'), 1)
        self.assertEqual((self.bells(self.tech), self.bells(self.ceo), self.bells(self.superadmin)), (1, 0, 0))
        self.assertEqual(self.pushed_to(), ['ExponentPushToken[tech-phone]'])

    @override_settings(CALL_REPORT_ALERT_USERNAMES=' tech_ops , boss,tech_ops ')
    def test_several_usernames_trimmed_and_deduplicated(self):
        self.assertEqual(alerts.alert_usernames(), ['tech_ops', 'boss'])
        self.assertEqual(alerts.notify_admins('test', 'x'), 2)
        self.assertEqual((self.bells(self.tech), self.bells(self.superadmin), self.bells(self.ceo)), (1, 1, 0))

    def test_empty_or_unmatched_alerts_nobody_and_logs_an_error(self):
        for value in ('', ' , ', 'nobody_here', 'CEO_TYPO'):
            with self.subTest(value=value), override_settings(CALL_REPORT_ALERT_USERNAMES=value), \
                    self.assertLogs('call_reports.services.alerts', 'ERROR') as logs:
                self.assertEqual(alerts.notify_admins('test', f'x {value}'), 0)
            self.assertIn('alert NOT delivered to anyone', '\n'.join(logs.output))
        self.assertEqual(Notification.objects.count(), 0)        # never a fallback to the superadmins
        self.push.assert_not_called()

    @override_settings(CALL_REPORT_ALERT_USERNAMES='tech_ops,ghost')
    def test_partly_unmatched_alerts_the_match_and_logs_the_rest(self):
        with self.assertLogs('call_reports.services.alerts', 'ERROR') as logs:
            self.assertEqual(alerts.notify_admins('test', 'x'), 1)
        self.assertIn('no active CRM user named ghost', '\n'.join(logs.output))
        self.assertEqual(self.bells(self.tech), 1)

    @override_settings(CALL_REPORT_ALERT_USERNAMES='tech_ops')
    def test_inactive_user_is_not_alerted(self):
        self.tech.is_active = False
        self.tech.save()
        with self.assertLogs('call_reports.services.alerts', 'ERROR'):
            self.assertEqual(alerts.notify_admins('test', 'x'), 0)
        self.assertEqual(Notification.objects.count(), 0)
        self.push.assert_not_called()

    @override_settings(CALL_REPORT_ALERT_USERNAMES='tech_ops')
    def test_same_alert_once_per_12_hours(self):
        self.assertEqual(alerts.notify_admins('test', 'x'), 1)
        self.assertEqual(alerts.notify_admins('test', 'x'), 0)
        self.assertEqual(self.bells(self.tech), 1)


class ReportStillSentTests(ReportTestCase):
    def setUp(self):
        super().setUp()
        self.ceo = self.make_user('ceo', 'SUPER_ADMIN', 'The', 'Ceo', is_superuser=True)
        DeviceToken.objects.create(user=self.ceo, token='ExponentPushToken[ceo-phone]', platform='ios')
        self.make_call(self.bde, 'out', SC.COMPLETED, ist(DAY, 10), billsec=60)
        self.push = mock.patch(PUSH).start()
        mock.patch(SYNC, return_value={'status': 'failed', 'error': 'HTTP 503'}).start()   # -> an alert
        mock.patch(COMPARE, return_value={'status': 'match'}).start()
        self.addCleanup(mock.patch.stopall)

    @override_settings(CALL_REPORT_ALERT_USERNAMES='')
    def test_no_alert_users_the_report_is_still_sent(self):
        fake = InteraktMock()
        with mock.patch(POST, side_effect=fake), mock.patch(S3, return_value=FakeS3()), \
                self.assertLogs('call_reports.services.alerts', 'ERROR') as logs:
            runner.run_scheduled(self.cfg(), now=ist(DAY, 21, 0))
        self.assertEqual(fake.sent_to, [CEO[3:]])
        self.assertEqual(Log.objects.get().status, Log.ACCEPTED)
        self.assertIn('Smartflo sync failed', '\n'.join(logs.output))
        self.assertEqual(Notification.objects.count(), 0)
        self.push.assert_not_called()

    def test_ceo_superadmin_never_alerted_by_a_run(self):
        fake = InteraktMock()
        with mock.patch(POST, side_effect=fake), mock.patch(S3, return_value=FakeS3()):
            runner.run_scheduled(self.cfg(), now=ist(DAY, 21, 0))
        self.assertEqual(Notification.objects.filter(user=self.ceo).count(), 0)
        self.assertEqual(Notification.objects.filter(user=self.superadmin).count(), 1)   # 'boss' is listed
        self.assertNotIn('ExponentPushToken[ceo-phone]',
                         [m['to'] for call in self.push.call_args_list for m in call.args[0]])

    @override_settings(CALL_REPORT_ALERT_USERNAMES='boss', CALL_REPORT_CUTOFF_TIME='bad')
    def test_config_error_in_another_setting_still_alerts_the_listed_users(self):
        with self.assertRaises(CommandError):
            call_command('send_daily_call_report', stdout=io.StringIO())
        self.assertEqual(list(Notification.objects.values_list('user__username', 'title')),
                         [('boss', 'Daily call report: settings error')])


class DryRunAlertListTests(ReportTestCase):
    def dry(self):
        out = io.StringIO()
        call_command('send_daily_call_report', '--dry-run', '--out', os.path.join(tempfile.mkdtemp(), 'r.png'),
                     stdout=out)
        return out.getvalue()

    def test_prints_the_alert_users(self):
        out = self.dry()
        self.assertIn('Alerts (bell + push) go to: boss', out)
        self.assertNotIn('WARNING', out)

    @override_settings(CALL_REPORT_ALERT_USERNAMES='')
    def test_warns_when_empty(self):
        out = self.dry()
        self.assertIn('go to: NOBODY', out)
        self.assertIn('WARNING: CALL_REPORT_ALERT_USERNAMES is empty', out)

    @override_settings(CALL_REPORT_ALERT_USERNAMES='ghost')
    def test_warns_when_nothing_matches(self):
        out = self.dry()
        self.assertIn('go to: NOBODY', out)
        self.assertIn('matches an active CRM user', out)
        self.assertIn('no active CRM user named ghost', out)

    @override_settings(CALL_REPORT_ALERT_USERNAMES='boss,ghost')
    def test_warns_for_an_unmatched_username(self):
        out = self.dry()
        self.assertIn('go to: boss', out)
        self.assertIn('WARNING: CALL_REPORT_ALERT_USERNAMES: no active CRM user named ghost', out)
        self.assertEqual(Notification.objects.count(), 0)       # dry-run alerts nobody
