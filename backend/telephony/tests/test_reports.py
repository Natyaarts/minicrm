"""MOBILE_DUPLICATE guard on /api/crm/interactions/ and its exclusion from the three sales reports."""
from django.test import override_settings

from crm.models import LeadInteraction
from telephony.models import TelephonyAgent

from .base import LEAD_MOBILE, OTHER_DID, SALES_DID, TelephonyTestCase

INTERACTIONS = '/api/crm/interactions/'


class MobileDuplicateGuardTests(TelephonyTestCase):
    def post_phone_call(self, user, number, direction='INCOMING', duration=30):
        self.client.force_authenticate(user=user)
        resp = self.client.post(INTERACTIONS, {
            'customer_number': number, 'caller_number': number, 'interaction_type': 'CALL',
            'call_direction': direction, 'call_status': 'CONNECTED', 'call_duration': duration,
            'mobile_call_id': f'm-{user.pk}-{number}-{direction}',
        }, format='json')
        self.assertEqual(resp.status_code, 201, resp.data)
        return LeadInteraction.objects.get(pk=resp.data['id'])

    def test_call_from_own_did_marked_duplicate_not_rejected(self):
        li = self.post_phone_call(self.sales, '08041110001')
        self.assertEqual(li.telephony_provider, 'MOBILE_DUPLICATE')
        self.assertEqual(li.author, self.sales)

    def test_call_from_any_smartflo_did_marked_duplicate(self):
        TelephonyAgent.objects.create(user=self.sales2, agent_number='+919900000002', did_number=OTHER_DID)
        li = self.post_phone_call(self.sales, OTHER_DID)
        self.assertEqual(li.telephony_provider, 'MOBILE_DUPLICATE')

    def test_normal_call_unchanged(self):
        li = self.post_phone_call(self.sales, LEAD_MOBILE, direction='OUTGOING')
        self.assertEqual(li.telephony_provider, 'MOBILE_APP')
        self.assertEqual(li.student, self.lead)

    def test_non_agent_unchanged(self):
        li = self.post_phone_call(self.sales2, SALES_DID)
        self.assertEqual(li.telephony_provider, 'MOBILE_APP')

    def test_mentor_unchanged(self):
        li = self.post_phone_call(self.mentor, SALES_DID)
        self.assertEqual(li.telephony_provider, 'MOBILE_APP')

    def test_disabled_agent_unchanged(self):
        self.agent.is_enabled = False
        self.agent.save()
        li = self.post_phone_call(self.sales, SALES_DID)
        self.assertEqual(li.telephony_provider, 'MOBILE_APP')

    @override_settings(SMARTFLO_ENABLED=False)
    def test_flag_off_unchanged(self):
        li = self.post_phone_call(self.sales, SALES_DID)
        self.assertEqual(li.telephony_provider, 'MOBILE_APP')


class ReportExclusionTests(TelephonyTestCase):
    def setUp(self):
        super().setUp()
        self.admin = self.sales.__class__.objects.create_user(username='sf_admin', password='x', role='ADMIN')

        def call(provider, status='CONNECTED', duration=60, key=None):
            return LeadInteraction.objects.create(
                student=self.lead, author=self.sales, interaction_type='CALL', call_direction='OUTGOING',
                call_status=status, call_duration=duration, telephony_provider=provider,
                customer_number=LEAD_MOBILE, source_name='SMARTFLO' if provider == 'SMARTFLO' else None,
                source_event_id=key)

        call('MOBILE_APP', duration=60)
        call('SMARTFLO', duration=45, key='REF-R1')
        call('MOBILE_DUPLICATE', duration=50)
        call('MOBILE_DUPLICATE', status='MISSED', duration=0)

    def test_call_analytics_excludes_duplicates(self):
        self.client.force_authenticate(user=self.admin)
        resp = self.client.get('/api/crm/call-analytics/')
        self.assertEqual(resp.status_code, 200)
        self.assertEqual(resp.data['summary']['total_calls'], 2)
        self.assertEqual(resp.data['summary']['total_duration'], 105)
        self.assertEqual(resp.data['quick_stats']['connected'], 2)
        self.assertEqual(resp.data['total_history'], 2)

    def test_dashboard_leaderboard_excludes_duplicates(self):
        self.client.force_authenticate(user=self.admin)
        resp = self.client.get('/api/crm/dashboard-stats/')
        self.assertEqual(resp.status_code, 200, resp.data)
        self.assertEqual(resp.data['total_call_duration'], 105)
        self.assertEqual(resp.data['missed_calls'], 0)
        row = next(r for r in resp.data['leaderboard'] if r['id'] == self.sales.id)
        self.assertEqual(row['total_calls'], 2)
        self.assertEqual(row['connected_calls'], 2)
        self.assertEqual(row['total_call_duration'], 105)

    def test_bde_report_excludes_duplicates(self):
        self.client.force_authenticate(user=self.admin)
        resp = self.client.get(f'/api/crm/bde-report/{self.sales.id}/')
        self.assertEqual(resp.status_code, 200, resp.data)
        self.assertEqual(resp.data['metrics']['total_calls'], 2)
        self.assertEqual(resp.data['metrics']['total_call_duration'], 105)
        self.assertEqual(resp.data['metrics']['total_interactions'], 2)
