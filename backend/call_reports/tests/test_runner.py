"""Scheduled run: window, once-only claim, retry, unknown, stuck rows, --force/--date/--test, CDR sync/compare."""
import datetime
import logging
from unittest import mock

from django.test import override_settings

from call_reports.models import DailyCallReportSend as Log
from call_reports.models import DailyCallReportState
from call_reports.services import cdr_today, runner
from notifications.models import Notification
from telephony.models import SmartfloCall as SC

from .base import AWS_SECRET, CEO, DAY, ME, SIGNATURE, TOKEN, FakeS3, InteraktMock, ReportTestCase, ist

POST = 'call_reports.services.interakt.requests.post'
S3 = 'call_reports.services.image_store._client'
SYNC = 'call_reports.services.cdr_today.sync_today'
COMPARE = 'call_reports.services.cdr_compare.compare'


class RunnerTestCase(ReportTestCase):
    def setUp(self):
        super().setUp()
        self.make_call(self.bde, 'out', SC.COMPLETED, ist(DAY, 10), billsec=60)
        self.make_call(self.bde, 'in', SC.MISSED, ist(DAY, 11))
        self.sync = mock.patch(SYNC, return_value={'status': 'ok', 'summary': {}}).start()
        self.compare = mock.patch(COMPARE, return_value={'status': 'match'}).start()
        self.addCleanup(mock.patch.stopall)

    def run_at(self, when, fake=None, s3=None, **kwargs):
        fake = fake if fake is not None else InteraktMock()
        self.s3 = s3 if s3 is not None else FakeS3()
        with mock.patch(POST, side_effect=fake), mock.patch(S3, return_value=self.s3):
            outcome = runner.run_scheduled(self.cfg(), now=when, **kwargs)
        return outcome, fake

    def alerts(self):
        return list(Notification.objects.filter(user=self.superadmin).values_list('title', flat=True))

    def row(self):
        return Log.objects.get(report_date=DAY, recipient=CEO, is_test=False)


class WindowTests(RunnerTestCase):
    def test_before_window_nothing(self):
        outcome, fake = self.run_at(ist(DAY, 20, 59))
        self.assertIn('before the send time', outcome)
        self.assertEqual((fake.calls, Log.objects.count()), ([], 0))
        self.sync.assert_not_called()

    def test_in_window_sends_once(self):
        outcome, fake = self.run_at(ist(DAY, 21, 0))
        self.assertEqual(fake.sent_to, [CEO[3:]])
        row = self.row()
        self.assertEqual((row.status, row.attempts, row.message_id), (Log.ACCEPTED, 1, 'msg-1'))
        self.assertIsNotNone(row.accepted_at)
        self.assertEqual(row.get_status_display(), 'Accepted by Interakt (delivery not confirmed)')
        # the image: private upload under a random .png name; Interakt gets the signed link, the log only the key
        put = self.s3.puts[0]
        self.assertEqual((put['Bucket'], put['ContentType'], put['ServerSideEncryption']),
                         ('crm-private-reports', 'image/png', 'AES256'))
        self.assertNotIn('ACL', put)
        self.assertRegex(put['Key'], r'^daily-call-reports/[A-Za-z0-9_-]{32}\.png$')
        self.assertEqual(row.image_key, put['Key'])
        self.assertEqual(self.s3.presigned[0][2], 24 * 3600)
        body = fake.calls[0]['json']
        self.assertIn(SIGNATURE, body['template']['headerValues'][0])
        self.assertEqual(body['callbackData'], str(row.pk))
        self.assertEqual(row.snapshot['totals']['total'], 2)
        self.assertEqual(row.cdr_sync['status'], 'ok')
        self.assertEqual(row.cdr_compare, {'status': 'match'})
        # every later 5-minute tick is a no-op: no upload, no Interakt call, no CDR sync
        outcome, fake2 = self.run_at(ist(DAY, 21, 5))
        self.assertIn('already accepted by Interakt', outcome)
        self.assertEqual((fake2.calls, self.s3.puts), ([], []))
        self.assertEqual(self.sync.call_count, 1)

    def test_after_cutoff_nothing(self):
        outcome, fake = self.run_at(ist(DAY, 23, 30))
        self.assertIn('after the cutoff', outcome)
        self.assertEqual(fake.calls, [])

    def test_not_sent_by_cutoff_alerts_once(self):
        self.run_at(ist(DAY, 23, 25), InteraktMock(sends=['r400']))   # 1 of 3 attempts, then the cutoff
        for minute in (30, 35, 40):
            outcome, fake = self.run_at(ist(DAY, 23, minute))
            self.assertEqual(fake.calls, [])
        self.assertEqual(self.alerts(), [f'Daily call report: {DAY} not sent by the cutoff'])

    def test_no_cutoff_alert_when_sent(self):
        self.run_at(ist(DAY, 21, 0))
        self.run_at(ist(DAY, 23, 40))
        self.assertEqual(self.alerts(), [])

    @override_settings(CALL_REPORT_SKIP_WEEKDAYS='Mon')
    def test_skipped_weekday(self):
        outcome, fake = self.run_at(ist(DAY, 21, 0))
        self.assertIn('Monday', outcome)
        self.assertEqual(fake.calls, [])

    @override_settings(CALL_REPORT_ENABLED=False)
    def test_feature_off(self):
        outcome, fake = self.run_at(ist(DAY, 21, 0))
        self.assertIn('off', outcome)
        self.assertEqual((fake.calls, self.s3.puts, Log.objects.count()), ([], [], 0))

    @override_settings(CALL_REPORT_RECIPIENTS='')
    def test_no_recipients_alerts(self):
        outcome, fake = self.run_at(ist(DAY, 21, 0))
        self.assertIn('empty', outcome)
        self.assertEqual(self.alerts(), ['Daily call report: no recipients'])


class ClaimRetryTests(RunnerTestCase):
    def test_claim_is_exclusive(self):
        row = Log.objects.create(report_date=DAY, recipient=CEO)
        now = ist(DAY, 21)
        self.assertTrue(runner.claim(row.pk, 3, now))
        self.assertFalse(runner.claim(row.pk, 3, now))

    def test_failure_retried_on_next_run(self):
        self.run_at(ist(DAY, 21, 0), InteraktMock(sends=['r400']))
        row = self.row()
        self.assertEqual((row.status, row.attempts), (Log.FAILED, 1))
        self.assertIn('HTTP 400', row.last_error)
        _, fake = self.run_at(ist(DAY, 21, 5))
        row = self.row()
        self.assertEqual((row.status, row.attempts, len(fake.calls)), (Log.ACCEPTED, 2, 1))
        self.assertEqual(self.alerts(), [])

    def test_gives_up_after_max_attempts_and_alerts_once(self):
        for minute in (0, 5, 10):
            self.run_at(ist(DAY, 21, minute), InteraktMock(sends=['noconnect']))
        _, fake = self.run_at(ist(DAY, 21, 15))
        row = self.row()
        self.assertEqual((row.status, row.attempts, fake.calls), (Log.FAILED, 3, []))
        self.assertEqual(self.alerts(), [f'Daily call report: {DAY} not sent'])
        self.assertIn(f'manage.py send_daily_call_report --date {DAY} --force',
                      Notification.objects.get(user=self.superadmin).message)

    def test_s3_failure_is_retryable_and_sends_nothing(self):
        outcome, fake = self.run_at(ist(DAY, 21, 0), s3=FakeS3(fail=RuntimeError('AccessDenied')))
        self.assertEqual((self.row().status, fake.calls), (Log.FAILED, []))
        self.assertIn('S3 upload failed', self.row().last_error)
        self.run_at(ist(DAY, 21, 5))
        self.assertEqual(self.row().status, Log.ACCEPTED)

    def test_timeout_becomes_unknown_never_retried(self):
        self.run_at(ist(DAY, 21, 0), InteraktMock(sends=['timeout']))
        self.assertEqual(self.row().status, Log.UNKNOWN)
        self.assertEqual(self.alerts(), [f'Daily call report: {DAY} status unknown'])
        _, fake = self.run_at(ist(DAY, 21, 5))
        self.assertEqual(fake.calls, [])
        self.assertEqual(self.row().status, Log.UNKNOWN)

    def test_stuck_sending_row_becomes_unknown(self):
        Log.objects.create(report_date=DAY, recipient=CEO, status=Log.SENDING, attempts=1,
                           claimed_at=ist(DAY, 21, 0))
        outcome, fake = self.run_at(ist(DAY, 21, 10))   # not stuck yet: left alone, not resent
        self.assertEqual((self.row().status, fake.calls), (Log.SENDING, []))
        outcome, fake = self.run_at(ist(DAY, 21, 20))   # 20 minutes > CALL_REPORT_STUCK_MINUTES
        row = self.row()
        self.assertEqual((row.status, fake.calls), (Log.UNKNOWN, []))
        self.assertEqual(row.history[-1]['event'], 'stuck_sending_to_unknown')
        self.assertEqual(self.alerts(), [f'Daily call report: {DAY} status unknown'])

    def test_force_resends_and_keeps_history(self):
        self.run_at(ist(DAY, 21, 0))
        _, fake = self.run_at(ist(DAY, 23, 45), force=True)  # outside the window, already sent
        row = self.row()
        self.assertEqual((row.status, row.message_id, len(fake.calls)), (Log.ACCEPTED, 'msg-1', 1))
        self.assertEqual(row.history[-1]['event'], 'forced_resend')
        self.assertEqual(row.history[-1]['previous_status'], Log.ACCEPTED)

    def test_date_sends_a_past_day_once_with_full_day_numbers(self):
        yesterday = DAY - datetime.timedelta(days=1)
        self.make_call(self.bde, 'out', SC.COMPLETED, ist(yesterday, 23, 50), billsec=5)
        outcome, fake = self.run_at(ist(DAY, 10), report_date=yesterday)
        row = Log.objects.get(report_date=yesterday)
        self.assertEqual((row.status, row.snapshot['totals']['total'], row.snapshot['up_to_label']),
                         (Log.ACCEPTED, 1, '11:59 PM'))
        self.assertEqual(row.cdr_sync['status'], 'skipped')   # sync only for today
        self.sync.assert_not_called()
        _, fake = self.run_at(ist(DAY, 10, 5), report_date=yesterday)
        self.assertEqual(fake.calls, [])


class CdrTests(RunnerTestCase):
    def test_sync_failure_still_sends_and_alerts(self):
        self.sync.return_value = {'status': 'failed', 'error': 'HTTP 503'}
        self.run_at(ist(DAY, 21, 0))
        row = self.row()
        self.assertEqual((row.status, row.cdr_sync['status']), (Log.ACCEPTED, 'failed'))
        self.assertEqual(self.alerts(), [f'Daily call report: {DAY} Smartflo sync failed'])
        message = Notification.objects.get(user=self.superadmin).message
        self.assertIn('The report will still be sent', message)   # the alert goes out before the send
        self.assertNotIn('was still sent', message)

    def test_lock_permission_failure_still_sends_and_alerts(self):
        self.sync.return_value = {'status': 'failed', 'reason': 'lock_permission',
                                  'error': 'cannot open the shared lock file (Permission denied)'}
        self.run_at(ist(DAY, 21, 0))
        self.assertEqual(self.row().status, Log.ACCEPTED)
        self.assertEqual(self.alerts(), [f'Daily call report: {DAY} Smartflo sync failed'])

    def test_sync_busy_sends_without_alert(self):
        self.sync.return_value = {'status': 'busy', 'reason': 'lock'}
        self.run_at(ist(DAY, 21, 0))
        self.assertEqual(self.row().status, Log.ACCEPTED)
        self.assertEqual(self.alerts(), [])

    def test_sync_runs_before_the_numbers_are_built(self):
        def late_call(cfg, report_date, now):  # the sync fills a call whose webhook was lost
            self.make_call(self.bde, 'out', SC.COMPLETED, ist(DAY, 20, 30), billsec=10)
            return {'status': 'ok'}
        self.sync.side_effect = late_call
        self.run_at(ist(DAY, 21, 0))
        self.assertEqual(self.row().snapshot['totals']['total'], 3)

    def test_compare_mismatch_goes_to_log_and_admins_only(self):
        self.compare.return_value = {'status': 'mismatch', 'per_person': [], 'missing_in_crm_count': 2}
        _, fake = self.run_at(ist(DAY, 21, 0))
        self.assertEqual(len(fake.calls), 1)      # the CEO got exactly the report
        self.assertEqual(self.row().cdr_compare['status'], 'mismatch')
        self.assertEqual(self.alerts(), [f'Daily call report: {DAY} Smartflo records differ'])

    def test_compare_crash_never_affects_the_send(self):
        self.compare.side_effect = RuntimeError('boom')
        self.run_at(ist(DAY, 21, 0))
        row = self.row()
        self.assertEqual((row.status, row.cdr_compare['status']), (Log.ACCEPTED, 'error'))

    def test_compare_runs_after_the_send(self):
        order = []
        self.compare.side_effect = lambda *a: order.append('compare') or {'status': 'match'}

        class RecordingS3(FakeS3):
            def put_object(inner, **kw):
                order.append('upload')
                return super().put_object(**kw)

        class Recording(InteraktMock):
            def __call__(inner, url, **kw):
                order.append('send')
                return super().__call__(url, **kw)
        self.run_at(ist(DAY, 21, 0), Recording(), s3=RecordingS3())
        self.assertEqual(order, ['upload', 'send', 'compare'])


class TestModeAndSecretsTests(RunnerTestCase):
    @override_settings(CALL_REPORT_ENABLED=False)
    def test_test_send_works_when_off_and_never_touches_ceo_rows(self):
        fake = InteraktMock()
        with mock.patch(POST, side_effect=fake), mock.patch(S3, return_value=FakeS3()):
            for _ in range(2):
                runner.run_test(self.cfg(), [ME], now=ist(DAY, 15))
        self.assertEqual(fake.sent_to, [ME[3:]] * 2)
        self.assertEqual(Log.objects.filter(is_test=True, status=Log.ACCEPTED).count(), 2)
        self.assertFalse(Log.objects.filter(is_test=False).exists())
        self.sync.assert_not_called()
        self.compare.assert_not_called()

    def test_secrets_and_signed_link_never_logged_or_stored(self):
        import requests
        leaks = [requests.exceptions.ReadTimeout(f'Authorization: Basic {TOKEN} url=https://x.s3.amazonaws.com/k.png'
                                                 f'?X-Amz-Signature={SIGNATURE}')]
        with self.assertLogs(level=logging.DEBUG) as logs:
            logging.getLogger('call_reports').warning('start')
            self.run_at(ist(DAY, 21, 0), InteraktMock(sends=leaks))
            self.run_at(ist(DAY, 22, 0), s3=FakeS3(fail=RuntimeError(f'denied for {AWS_SECRET}')), force=True)
        texts = ['\n'.join(logs.output), self.row().last_error, *Notification.objects.values_list('message', flat=True),
                 str(self.row().history), str(self.row().snapshot)]
        for text in texts:
            for secret in (TOKEN, SIGNATURE, AWS_SECRET):
                self.assertNotIn(secret, text)


class OutcomeRuleTests(RunnerTestCase):
    """400 / 401 / 429 / S3 failure = failed (retried within the limit); timeout / 5xx = unknown (never resent)."""

    def test_rules(self):
        cases = {'r400': Log.FAILED, 'r401': Log.FAILED, 'r429': Log.FAILED, 'noconnect': Log.FAILED,
                 'r500': Log.UNKNOWN, 'timeout': Log.UNKNOWN, 'connect_timeout': Log.UNKNOWN, 'noid': Log.UNKNOWN}
        for outcome, status in cases.items():
            with self.subTest(outcome=outcome):
                Log.objects.all().delete()
                self.run_at(ist(DAY, 21, 0), InteraktMock(sends=[outcome]))
                self.assertEqual(self.row().status, status)
                _, fake = self.run_at(ist(DAY, 21, 5))       # next tick
                expected = Log.ACCEPTED if status == Log.FAILED else Log.UNKNOWN
                self.assertEqual((self.row().status, len(fake.calls)), (expected, 1 if status == Log.FAILED else 0))

    def test_429_keeps_retry_after_in_the_log(self):
        self.run_at(ist(DAY, 21, 0), InteraktMock(sends=['r429']))
        self.assertIn('HTTP 429 (retry after 20s)', self.row().last_error)


NEXT = DAY + datetime.timedelta(days=1)
MISSED = f'Daily call report: {DAY} not sent by the cutoff'


class MissedDayTests(RunnerTestCase):
    """The server was down from before the cutoff until after midnight: the first run the next day alerts."""

    def test_down_over_the_cutoff_alerts_once_on_the_next_day(self):
        self.run_at(ist(DAY, 12, 0))                     # feature on, before the window; then the server dies
        self.assertEqual(self.alerts(), [])
        outcome, fake = self.run_at(ist(NEXT, 0, 5))     # first run after midnight
        self.assertEqual(fake.calls, [])                 # alert only, nothing is sent for yesterday
        self.assertEqual(self.alerts(), [MISSED])
        message = Notification.objects.get(user=self.superadmin).message
        self.assertIn('server or the timer was probably down', message)
        self.assertIn(f'--date {DAY}', message)
        self.assertIn('+91******0001', message)
        for when in (ist(NEXT, 0, 10), ist(NEXT, 13, 0), ist(NEXT, 20, 55)):   # also past the 12-hour dedupe
            self.run_at(when)
        self.assertEqual(self.alerts(), [MISSED])

    def test_no_alert_when_yesterday_was_accepted(self):
        self.run_at(ist(DAY, 21, 0))
        self.run_at(ist(NEXT, 0, 5))
        self.assertEqual(self.alerts(), [])

    def test_no_alert_when_already_alerted_at_the_cutoff(self):
        self.run_at(ist(DAY, 23, 25), InteraktMock(sends=['r400']))
        self.run_at(ist(DAY, 23, 30))
        self.run_at(ist(NEXT, 0, 5))
        self.assertEqual(self.alerts(), [MISSED])        # the cutoff alert only, no second next-day alert

    def test_failed_but_not_exhausted_counts_as_not_accepted(self):
        self.run_at(ist(DAY, 23, 25), InteraktMock(sends=['r400']))   # then down before the cutoff run
        self.run_at(ist(NEXT, 0, 5))
        self.assertEqual(self.alerts(), [MISSED])

    @override_settings(CALL_REPORT_SKIP_WEEKDAYS='Mon')   # DAY is a Monday
    def test_no_alert_for_a_skipped_weekday(self):
        self.run_at(ist(DAY, 12, 0))
        self.run_at(ist(NEXT, 0, 5))
        self.assertEqual(self.alerts(), [])

    def test_no_alert_when_switched_on_after_that_cutoff(self):
        self.run_at(ist(DAY, 23, 45))                    # first run with the feature on: after the cutoff
        self.run_at(ist(NEXT, 0, 5))
        self.assertEqual(self.alerts(), [])

    def test_no_alert_on_the_very_first_run(self):
        self.run_at(ist(NEXT, 0, 5))                     # never ran before: yesterday was before the switch-on
        self.assertEqual(self.alerts(), [])
        self.assertEqual(DailyCallReportState.objects.get().enabled_since, ist(NEXT, 0, 5))

    def test_switching_off_forgets_the_switch_on_time(self):
        self.run_at(ist(DAY, 12, 0))
        with override_settings(CALL_REPORT_ENABLED=False):
            self.run_at(ist(DAY, 13, 0))
        self.assertIsNone(DailyCallReportState.objects.get().enabled_since)
        self.run_at(ist(NEXT, 0, 5))                     # on again: yesterday counts as before the switch-on
        self.assertEqual(self.alerts(), [])

    @override_settings(CALL_REPORT_ENABLED=False)
    def test_feature_never_on_writes_no_state(self):
        self.run_at(ist(DAY, 12, 0))
        self.run_at(ist(NEXT, 0, 5))
        self.assertEqual((DailyCallReportState.objects.count(), self.alerts()), (0, []))

    def test_manual_runs_do_not_check_yesterday(self):
        self.run_at(ist(DAY, 12, 0))
        self.run_at(ist(NEXT, 0, 5), report_date=NEXT - datetime.timedelta(days=2))
        self.assertEqual(self.alerts(), [])
