"""The report's numbers: filter, columns, IST day, who is listed, the 'Yesterday final' line."""
import datetime

from rest_framework.test import APIClient

from call_reports.models import DailyCallReportSend
from call_reports.services import daily_calls
from crm.models import LeadInteraction
from telephony.models import SmartfloCall as SC

from .base import DAY, ReportTestCase, ist

NOW = ist(DAY, 21, 0)


class ColumnTests(ReportTestCase):
    def setUp(self):
        super().setUp()
        self.make_call(self.bde, 'out', SC.COMPLETED, ist(DAY, 10), billsec=120)
        self.make_call(self.bde, 'out', SC.CUSTOMER_MISSED, ist(DAY, 11))
        self.make_call(self.bde, 'out', SC.AGENT_MISSED, ist(DAY, 12))
        self.make_call(self.bde, 'in', SC.COMPLETED, ist(DAY, 13), billsec=60)
        self.make_call(self.bde, 'in', SC.MISSED, ist(DAY, 14))

    def row(self, report, user):
        return next(r for r in report['rows'] if r['user_id'] == user.pk)

    def test_columns_and_no_overlap(self):
        report = daily_calls.build_report(DAY, NOW)
        r = self.row(report, self.bde)
        self.assertEqual((r['total'], r['outgoing'], r['incoming'], r['connected'], r['not_picked_up'], r['missed'],
                          r['talk_seconds']), (5, 3, 2, 2, 2, 1, 180))
        # AGENT_MISSED (salesperson did not answer their own leg) is in Not picked up
        self.assertEqual(r['connected'] + r['not_picked_up'] + r['missed'], r['total'])
        self.assertEqual(r['outgoing'] + r['incoming'], r['total'])
        self.assertEqual(report['totals']['total'], 5)

    def test_matches_web_call_analytics_for_smartflo_calls(self):
        sales_head = self.make_user('head', 'SALES_HEAD', 'Hema', 'Head')
        self.make_agent(sales_head, '+918041110005', '+919900000005')
        self.make_call(sales_head, 'out', SC.COMPLETED, ist(DAY, 15), billsec=45)
        client = APIClient()
        client.force_authenticate(self.superadmin)
        web = client.get(f'/api/crm/call-analytics/?start_date={DAY}&end_date={DAY}').data
        report = daily_calls.build_report(DAY, NOW)
        by_id = {e['id']: e for e in web['employee_summary']}
        for row in report['rows']:
            self.assertEqual(row['total'], by_id[row['user_id']]['total_calls'])
            self.assertEqual(row['connected'], by_id[row['user_id']]['connected_calls'])
            self.assertEqual(row['talk_seconds'], by_id[row['user_id']]['total_duration'])
        t = report['totals']
        self.assertEqual(t['outgoing'], web['summary']['outgoing_calls'])
        self.assertEqual(t['incoming'], web['summary']['incoming_calls'])
        self.assertEqual(t['not_picked_up'] + t['missed'], web['summary']['missed_calls'])
        self.assertEqual(t['talk_seconds'], web['summary']['total_duration'])


class FilterTests(ReportTestCase):
    def test_ist_day_edges_and_up_to_time(self):
        self.make_call(self.bde, 'out', SC.COMPLETED, ist(DAY, 0, 5), billsec=10)            # 00:05 IST: in
        self.make_call(self.bde, 'out', SC.COMPLETED, ist(DAY - datetime.timedelta(days=1), 23, 55), billsec=10)
        self.make_call(self.bde, 'out', SC.COMPLETED, ist(DAY, 20, 59), billsec=10)          # in
        self.make_call(self.bde, 'out', SC.COMPLETED, ist(DAY, 21, 5), billsec=10)           # after build: out
        report = daily_calls.build_report(DAY, NOW)
        self.assertEqual(report['totals']['total'], 2)
        self.assertEqual(report['up_to_label'], '9:00 PM')
        # the same date built the next day covers the whole day
        full = daily_calls.build_report(DAY, ist(DAY + datetime.timedelta(days=1), 10))
        self.assertEqual(full['totals']['total'], 3)
        self.assertEqual(full['up_to_label'], '11:59 PM')

    def test_superadmin_left_out_with_footnote_and_sales_head_under_own_name(self):
        self.make_call(self.superadmin, 'out', SC.COMPLETED, ist(DAY, 10), billsec=30, did=self.bde_agent.did_number)
        self.make_call(self.superadmin, 'out', SC.CUSTOMER_MISSED, ist(DAY, 11), did=self.bde_agent.did_number)
        head = self.make_user('head', 'SALES_HEAD', 'Hema', 'Head')
        self.make_agent(head, '+918041110005', '+919900000005')
        self.make_call(head, 'out', SC.COMPLETED, ist(DAY, 12), billsec=20)
        report = daily_calls.build_report(DAY, NOW)
        names = {r['name']: r for r in report['rows']}
        self.assertNotIn('Super Admin', names)
        self.assertEqual(names['Asha Bde']['total'], 0)  # the superadmin used her number: not her calls
        self.assertEqual(names['Hema Head']['total'], 1)
        self.assertEqual(report['totals']['total'], 1)
        self.assertEqual(report['admin_calls'], 2)

    def test_duplicates_fakes_phone_rows_and_mentors_excluded(self):
        real = self.make_call(self.bde, 'out', SC.COMPLETED, ist(DAY, 10), billsec=30)
        common = dict(author=self.bde, interaction_type='CALL', call_direction='INCOMING', call_status='CONNECTED',
                      call_duration=30)
        for provider in ('MOBILE_DUPLICATE', 'MOBILE_APP', 'SMARTFLO'):  # SMARTFLO label but no SmartfloCall
            li = LeadInteraction.objects.create(telephony_provider=provider, **common)
            LeadInteraction.objects.filter(pk=li.pk).update(date=ist(DAY, 11))
        mentor = self.make_user('mentor', 'MENTOR')
        # a mentor row linked to a Smartflo call (the ledger refuses this; made by hand)
        li = LeadInteraction.objects.create(author=mentor, interaction_type='CALL', call_direction='OUTGOING',
                                            call_status='CONNECTED', call_duration=40, telephony_provider='SMARTFLO',
                                            source_name='SMARTFLO', source_event_id='MENTOR-1')
        LeadInteraction.objects.filter(pk=li.pk).update(date=ist(DAY, 12))
        SC.objects.create(direction=SC.DIRECTION_OUTBOUND, agent=mentor, status=SC.COMPLETED, call_id='M-1',
                          interaction=li)
        report = daily_calls.build_report(DAY, NOW)
        self.assertEqual(report['totals']['total'], 1)
        self.assertEqual(report['totals']['talk_seconds'], real.call_duration)
        self.assertNotIn(mentor.pk, {r['user_id'] for r in report['rows']})

    def test_enabled_agents_listed_with_zero_and_disabled_agent_only_with_calls(self):
        quiet = self.make_user('quiet', 'SALES', 'Quiet', 'Person')
        self.make_agent(quiet, '+918041110006', '+919900000006')
        off_with_calls = self.make_user('offcalls', 'BDE', 'Off', 'Calls')
        agent = self.make_agent(off_with_calls, '+918041110007', '+919900000007')
        self.make_call(off_with_calls, 'out', SC.COMPLETED, ist(DAY, 9), billsec=15)
        agent.is_enabled = False
        agent.save()
        off_no_calls = self.make_user('offnone', 'SALES', 'Off', 'None')
        self.make_agent(off_no_calls, '+918041110008', '+919900000008', enabled=False)
        report = daily_calls.build_report(DAY, NOW)
        rows = {r['user_id']: r for r in report['rows']}
        self.assertEqual(rows[quiet.pk]['total'], 0)
        self.assertTrue(rows[quiet.pk]['agent_enabled'])
        self.assertEqual(rows[off_with_calls.pk]['total'], 1)
        self.assertFalse(rows[off_with_calls.pk]['agent_enabled'])
        self.assertNotIn(off_no_calls.pk, rows)
        self.assertEqual(set(rows), {self.bde.pk, quiet.pk, off_with_calls.pk})
        self.assertEqual(report['rows'][0]['user_id'], off_with_calls.pk)  # most calls first

    def test_template_params_order_and_format(self):
        self.make_call(self.bde, 'out', SC.COMPLETED, ist(DAY, 10), billsec=3725)
        self.make_call(self.bde, 'out', SC.CUSTOMER_MISSED, ist(DAY, 11))
        self.make_call(self.bde, 'in', SC.MISSED, ist(DAY, 12))
        params = daily_calls.template_params(daily_calls.build_report(DAY, NOW))
        self.assertEqual(params, ['21 Dec 2026', '9:00 PM', '3', '1', '1', '1', '1h 02m'])
        self.assertEqual(daily_calls.format_talk(754), '12m 34s')
        self.assertEqual(daily_calls.format_talk(0), '0m')


class YesterdayFinalTests(ReportTestCase):
    def setUp(self):
        super().setUp()
        self.yesterday = DAY - datetime.timedelta(days=1)
        self.make_call(self.bde, 'out', SC.COMPLETED, ist(self.yesterday, 10), billsec=60)
        self.make_call(self.bde, 'out', SC.CUSTOMER_MISSED, ist(self.yesterday, 11))
        sent_report = daily_calls.build_report(self.yesterday, ist(self.yesterday, 21))
        self.sent = DailyCallReportSend.objects.create(report_date=self.yesterday, recipient='+919800000001',
                                                       status=DailyCallReportSend.ACCEPTED, snapshot=sent_report,
                                                       accepted_at=ist(self.yesterday, 21, 1))

    def test_no_line_when_yesterday_unchanged(self):
        self.assertIsNone(daily_calls.build_report(DAY, NOW)['yesterday_final'])

    def test_line_when_a_late_call_changed_yesterday(self):
        self.make_call(self.bde, 'in', SC.MISSED, ist(self.yesterday, 22, 30))   # after the 21:00 report
        self.make_call(self.bde, 'out', SC.COMPLETED, ist(self.yesterday, 23, 10), billsec=40)
        y = daily_calls.build_report(DAY, NOW)['yesterday_final']
        self.assertEqual(y, {'date': str(self.yesterday), 'total': 4, 'connected': 2, 'not_picked_up': 1,
                             'missed': 1})

    def test_only_a_real_sent_report_counts(self):
        self.sent.status = DailyCallReportSend.FAILED
        self.sent.save()
        DailyCallReportSend.objects.create(report_date=self.yesterday, recipient='+919800000002', is_test=True,
                                           status=DailyCallReportSend.ACCEPTED, snapshot={'totals': {'total': 99}})
        self.make_call(self.bde, 'in', SC.MISSED, ist(self.yesterday, 22, 30))
        self.assertIsNone(daily_calls.build_report(DAY, NOW)['yesterday_final'])
