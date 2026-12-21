"""Today's CDR sync before the report (shared lock) and the read-only CDR comparison."""
import datetime
from unittest import mock

from django.test import override_settings

from call_reports.services import cdr_compare, cdr_today
from crm.models import LeadInteraction
from telephony.client import SmartfloError
from telephony.models import SmartfloCall as SC

from .base import DAY, ReportTestCase, ist

NOW = ist(DAY, 17, 35)
START = ist(DAY - datetime.timedelta(days=1), 17, 30)
END = ist(DAY, 17, 30)


class _Lock:
    def __init__(self, value):
        self.value = value

    def __call__(self, path, wait):
        self.args = (path, wait)
        return self

    def __enter__(self):
        return self.value

    def __exit__(self, *exc):
        return False


@override_settings(SMARTFLO_ENABLED=True)
class SyncWindowTests(ReportTestCase):
    def test_runs_existing_sync_for_the_whole_window_under_the_shared_lock(self):
        lock = _Lock(True)
        with mock.patch.object(cdr_today, 'shared_sync_lock', lock), \
                mock.patch('telephony.services.cdr.sync_window', return_value={'records': 3}) as sync:
            result = cdr_today.sync_window(self.cfg(), DAY, START, END, NOW)
        self.assertEqual(result['status'], 'ok')
        sync.assert_called_once_with(START, END)          # previous day 17:30 up to 17:30
        self.assertEqual((result['from'], result['to']), (START.isoformat(), END.isoformat()))
        self.assertEqual(lock.args, ('/tmp/minicrm-smartflo-sync.lock', 90))

    def test_window_not_ended_is_synced_up_to_now(self):
        with mock.patch.object(cdr_today, 'shared_sync_lock', _Lock(True)), \
                mock.patch('telephony.services.cdr.sync_window', return_value={}) as sync:
            cdr_today.sync_window(self.cfg(), DAY, START, END, ist(DAY, 12))
        sync.assert_called_once_with(START, ist(DAY, 12))

    def test_busy_lock(self):
        with mock.patch.object(cdr_today, 'shared_sync_lock', _Lock(False)), \
                mock.patch('telephony.services.cdr.sync_window') as sync:
            self.assertEqual(cdr_today.sync_window(self.cfg(), DAY, START, END, NOW)['status'], 'busy')
        sync.assert_not_called()

    def test_failure_is_returned_not_raised(self):
        with mock.patch.object(cdr_today, 'shared_sync_lock', _Lock(True)), \
                mock.patch('telephony.services.cdr.sync_window', side_effect=SmartfloError('http', 'HTTP 503')):
            result = cdr_today.sync_window(self.cfg(), DAY, START, END, NOW)
        self.assertEqual((result['status'], result['error']), ('failed', 'HTTP 503'))

    @override_settings(SMARTFLO_ENABLED=False)
    def test_skipped_when_smartflo_off(self):
        self.assertEqual(cdr_today.sync_window(self.cfg(), DAY, START, END, NOW)['status'], 'skipped')

    def test_lock_permission_error_skips_sync_and_reports_it(self):
        def denied(path, wait):
            raise cdr_today.LockFileError(f'cannot open the shared lock file {path} (Permission denied)')
        with mock.patch.object(cdr_today, 'shared_sync_lock', denied), \
                mock.patch('telephony.services.cdr.sync_window') as sync:
            result = cdr_today.sync_window(self.cfg(), DAY, START, END, NOW)
        sync.assert_not_called()                      # never runs the sync without the shared lock
        self.assertEqual((result['status'], result['reason']), ('failed', 'lock_permission'))
        self.assertIn('Permission denied', result['error'])

    def test_existing_lock_file_opened_without_create(self):
        import os
        with mock.patch('os.open', return_value=7) as os_open:
            self.assertEqual(cdr_today.open_lock_file('/tmp/x.lock'), 7)
        os_open.assert_called_once_with('/tmp/x.lock', os.O_RDONLY)   # no O_CREAT: fs.protected_regular safe
        with mock.patch('os.open', side_effect=[FileNotFoundError(), 8]) as os_open:
            self.assertEqual(cdr_today.open_lock_file('/tmp/x.lock'), 8)
        self.assertEqual(os_open.call_args.args[1], os.O_RDONLY | os.O_CREAT)
        with mock.patch('os.open', side_effect=PermissionError(13, 'Permission denied')), \
                self.assertRaises(cdr_today.LockFileError):
            cdr_today.open_lock_file('/tmp/x.lock')

    def test_real_lock_is_exclusive_on_linux(self):
        try:
            import fcntl  # noqa: F401
        except ImportError:
            self.skipTest('flock is not available on this platform')
        import tempfile
        path = tempfile.mktemp()
        with cdr_today.shared_sync_lock(path, 0) as first:
            with cdr_today.shared_sync_lock(path, 0) as second:
                self.assertEqual((first, second), (True, False))


def record(call_id, direction, did, client='+919711112222', agent_number=None):
    rec = {'call_id': call_id, 'direction': direction, 'status': 'answered', 'date': '2026-12-21',
           'time': '10:00:00', 'did_number': did, 'client_number': client}
    if agent_number:
        rec['agent_number'] = agent_number
    return rec


class CompareTests(ReportTestCase):
    def setUp(self):
        super().setUp()
        self.make_call(self.bde, 'out', SC.COMPLETED, ist(DAY, 10), billsec=60, call_id='C1')
        self.make_call(self.bde, 'in', SC.MISSED, ist(DAY, 11), call_id='C2')
        self.make_call(self.superadmin, 'out', SC.COMPLETED, ist(DAY, 12), billsec=20, call_id='C3',
                       did=self.bde_agent.did_number)
        self.did = self.bde_agent.did_number

    def compare(self, records):
        with mock.patch('telephony.client.fetch_call_records', return_value={'results': records, 'count': len(records)}):
            return cdr_compare.compare(ist(DAY, 0), NOW)

    def test_match(self):
        result = self.compare([
            record('C1', 'outbound', self.did, agent_number='+919900000001'),
            record('C2', 'inbound', self.did),
            record('C3', 'outbound', self.did, agent_number='+919900000099'),  # superadmin's phone answered
        ])
        self.assertEqual(result['status'], 'match', result)
        self.assertEqual(result['cdr_admin_records'], 1)

    def test_mismatch_lists_people_and_ids(self):
        result = self.compare([
            record('C1', 'outbound', self.did, agent_number='+919900000001'),
            record('C9', 'inbound', self.did),                                  # never reached the CRM
            record('X1', 'inbound', '+918049999999'),                           # not a CRM agent's number
        ])
        self.assertEqual(result['status'], 'mismatch')
        self.assertEqual(result['missing_in_crm'], ['C9'])
        self.assertEqual(sorted(result['missing_in_cdr']), ['C2', 'C3'])
        self.assertEqual(result['cdr_unattributed'], 1)
        # Asha's counts happen to agree (1 out, 1 in) although the calls differ: only the ids catch that
        self.assertEqual(result['per_person'], [])
        text = cdr_compare.summary_text(result)
        self.assertIn('1 Smartflo call(s) not in the CRM', text)

    def test_per_person_count_difference(self):
        result = self.compare([record('C1', 'outbound', self.did, agent_number='+919900000001')])
        self.assertEqual(result['status'], 'mismatch')
        self.assertEqual(result['per_person'], [{'user_id': self.bde.pk, 'name': 'Asha Bde',
                                                 'crm': {'outgoing': 1, 'incoming': 1},
                                                 'cdr': {'outgoing': 1, 'incoming': 0}}])
        self.assertIn('Asha Bde: CRM out 1/in 1, Smartflo out 1/in 0', cdr_compare.summary_text(result))

    def test_compare_is_read_only(self):
        before = (SC.objects.count(), LeadInteraction.objects.count())
        self.compare([record('C9', 'inbound', self.did)])
        self.assertEqual((SC.objects.count(), LeadInteraction.objects.count()), before)
