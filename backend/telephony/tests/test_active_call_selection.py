"""Which call GET /telephony/active-call/ returns for the call pop-up (wrong-lead "Call completed" sheet fix)."""
import datetime
from unittest import mock

from django.utils import timezone

from telephony.models import SmartfloCall, TelephonyAgent

from .base import OTHER_DID, SALES_DID, TelephonyTestCase

NOW = timezone.make_aware(datetime.datetime(2026, 12, 19, 12, 0, 0))


def minutes_ago(n):
    return NOW - datetime.timedelta(minutes=n)


class ActiveCallSelectionTests(TelephonyTestCase):
    def setUp(self):
        super().setUp()
        patcher = mock.patch('telephony.views.timezone.now', return_value=NOW)
        patcher.start()
        self.addCleanup(patcher.stop)
        self.diya = self.make_lead('Diya', '+919811100101', assigned_to=self.sales)
        self.mariam = self.make_lead('Mariam', '+919811100102', assigned_to=self.sales)

    def make_call(self, lead, status, created, agent=None, end_at=None, updated=None, notes=''):
        call = SmartfloCall.objects.create(
            direction=SmartfloCall.DIRECTION_OUTBOUND, agent=agent or self.sales, lead=lead,
            customer_number_e164=lead.mobile, did_number=SALES_DID, status=status, agent_notes=notes)
        # auto_now / auto_now_add fields: set the timestamps afterwards, bypassing save()
        SmartfloCall.objects.filter(pk=call.pk).update(created_at=created, end_at=end_at,
                                                       updated_at=updated or end_at or created)
        return call

    def get(self, user=None, **params):
        self.client.force_authenticate(user=user or self.sales)
        return self.client.get('/api/telephony/active-call/', params)

    def test_new_initiated_call_wins_over_older_call_with_fresh_note(self):
        # Diya: completed, note saved 1 minute ago (updated_at is the newest of all)
        self.make_call(self.diya, SmartfloCall.COMPLETED, created=minutes_ago(8), end_at=minutes_ago(6),
                       updated=minutes_ago(1), notes='Interested, call back Monday')
        # Mariam: click-to-call 3 minutes ago, no webhook yet (stale INITIATED)
        mariam_call = self.make_call(self.mariam, SmartfloCall.INITIATED, created=minutes_ago(3))

        data = self.get().data['call']
        self.assertEqual(data['id'], mariam_call.pk)
        self.assertEqual(data['lead']['id'], self.mariam.pk)
        self.assertTrue(data['in_progress'])
        self.assertFalse(data['is_final'])

    def test_response_shape_unchanged(self):
        self.make_call(self.diya, SmartfloCall.COMPLETED, created=minutes_ago(5), end_at=minutes_ago(4))
        data = self.get().data['call']
        self.assertEqual(set(data), {'id', 'direction', 'status', 'in_progress', 'is_final', 'customer_number',
                                     'did_number', 'started_at', 'billsec', 'interaction_id', 'notes', 'lead'})

    def test_call_id_of_other_agents_call_is_404(self):
        TelephonyAgent.objects.create(user=self.sales2, agent_number='+919900000002', did_number=OTHER_DID,
                                      is_enabled=True)
        others = self.make_call(self.diya, SmartfloCall.COMPLETED, created=minutes_ago(2), agent=self.sales2)
        resp = self.get(call_id=others.pk)
        self.assertEqual(resp.status_code, 404)
        self.assertNotIn('call', resp.data)

    def test_call_id_unknown_or_not_a_number_is_404(self):
        self.assertEqual(self.get(call_id=999999).status_code, 404)
        self.assertEqual(self.get(call_id='abc').status_code, 404)

    def test_call_id_of_own_old_call_is_returned(self):
        old = self.make_call(self.diya, SmartfloCall.COMPLETED, created=minutes_ago(120), end_at=minutes_ago(115))
        self.assertEqual(self.get().data, {'call': None})  # outside the 15-minute window without call_id
        data = self.get(call_id=old.pk).data['call']
        self.assertEqual(data['id'], old.pk)
        self.assertFalse(data['in_progress'])
        self.assertTrue(data['is_final'])

    def test_call_id_returns_that_call_even_when_a_newer_one_exists(self):
        diya_call = self.make_call(self.diya, SmartfloCall.COMPLETED, created=minutes_ago(6), end_at=minutes_ago(4))
        self.make_call(self.mariam, SmartfloCall.INITIATED, created=minutes_ago(1))
        self.assertEqual(self.get(call_id=diya_call.pk).data['call']['id'], diya_call.pk)

    def test_calls_older_than_window_ignored(self):
        self.make_call(self.diya, SmartfloCall.COMPLETED, created=minutes_ago(30), end_at=minutes_ago(25),
                       updated=minutes_ago(1), notes='note saved late')
        self.make_call(self.mariam, SmartfloCall.INITIATED, created=minutes_ago(20))
        self.assertEqual(self.get().data, {'call': None})

    def test_long_call_that_just_ended_still_shown_without_call_id(self):
        # Backward compatibility for apps without call_id: a 25-minute call is created > 15 min ago
        long_call = self.make_call(self.diya, SmartfloCall.COMPLETED, created=minutes_ago(26), end_at=minutes_ago(1))
        self.assertEqual(self.get().data['call']['id'], long_call.pk)

    def test_long_answered_call_still_shown_while_connected(self):
        live = self.make_call(self.diya, SmartfloCall.ANSWERED, created=minutes_ago(40), updated=minutes_ago(39))
        data = self.get().data['call']
        self.assertEqual(data['id'], live.pk)
        self.assertTrue(data['in_progress'])
