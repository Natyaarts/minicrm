"""The report's numbers and text: filter, columns, the fixed 17:30 window, who is listed, the 16 template values."""
import datetime

from rest_framework.test import APIClient

from call_reports import conf
from call_reports.services import daily_calls
from crm.models import LeadInteraction
from telephony.models import SmartfloCall as SC

from .base import DAY, ReportTestCase, ist

NOW = ist(DAY, 17, 35)
PREV = DAY - datetime.timedelta(days=1)
NEXT = DAY + datetime.timedelta(days=1)


def at(day, hour, minute=0, second=0, micro=0):
    return datetime.datetime.combine(day, datetime.time(hour, minute, second, micro), tzinfo=conf.IST)


class ReportCase(ReportTestCase):
    def build(self, report_date=DAY, now=NOW):
        cfg = self.cfg()
        return daily_calls.build_report(report_date, *cfg.window(report_date), now)

    def add_people(self, n, calls_each=None):
        """n more enabled sales agents; calls_each(i) calls for the i-th (outgoing, connected)."""
        people = []
        for i in range(n):
            u = self.make_user(f'bde{i:02d}', 'BDE', f'Person{i:02d}', 'Test')
            self.make_agent(u, f'+9180411{i:05d}', f'+9199001{i:05d}')
            for k in range(calls_each(i) if calls_each else 0):
                self.make_call(u, 'out', SC.COMPLETED, ist(DAY, 9, k % 60), billsec=30)
            people.append(u)
        return people


class ColumnTests(ReportCase):
    def setUp(self):
        super().setUp()
        self.make_call(self.bde, 'out', SC.COMPLETED, ist(DAY, 10), billsec=120)
        self.make_call(self.bde, 'out', SC.CUSTOMER_MISSED, ist(DAY, 11))
        self.make_call(self.bde, 'out', SC.AGENT_MISSED, ist(DAY, 12))
        self.make_call(self.bde, 'in', SC.COMPLETED, ist(DAY, 13), billsec=60)
        self.make_call(self.bde, 'in', SC.MISSED, ist(DAY, 14))

    def test_columns_and_no_overlap(self):
        report = self.build()
        r = next(r for r in report['rows'] if r['user_id'] == self.bde.pk)
        self.assertEqual((r['total'], r['outgoing'], r['incoming'], r['connected'], r['not_picked_up'], r['missed']),
                         (5, 3, 2, 2, 2, 1))
        # AGENT_MISSED (salesperson did not answer their own leg) is in Not picked
        self.assertEqual(r['connected'] + r['not_picked_up'] + r['missed'], r['total'])
        self.assertEqual(report['values'][4], 'Asha Bde: 5 calls, Connected 2, Not picked 2, Missed 1')
        self.assertEqual(report['values'][3], '5 calls, Connected 2, Not picked 2, Missed 1')

    def test_matches_web_call_analytics_for_smartflo_calls(self):
        # all calls are on DAY before 17:30, so the web's calendar day and the report window hold the same calls
        sales_head = self.make_user('head', 'SALES_HEAD', 'Hema', 'Head')
        self.make_agent(sales_head, '+918041110005', '+919900000005')
        self.make_call(sales_head, 'out', SC.COMPLETED, ist(DAY, 15), billsec=45)
        client = APIClient()
        client.force_authenticate(self.superadmin)
        web = client.get(f'/api/crm/call-analytics/?start_date={DAY}&end_date={DAY}').data
        report = self.build()
        by_id = {e['id']: e for e in web['employee_summary']}
        for row in report['rows']:
            self.assertEqual(row['total'], by_id[row['user_id']]['total_calls'])
            self.assertEqual(row['connected'], by_id[row['user_id']]['connected_calls'])
        t = report['totals']
        self.assertEqual(t['outgoing'], web['summary']['outgoing_calls'])
        self.assertEqual(t['incoming'], web['summary']['incoming_calls'])
        self.assertEqual(t['not_picked_up'] + t['missed'], web['summary']['missed_calls'])


class WindowTests(ReportCase):
    def test_1730_edges(self):
        self.make_call(self.bde, 'out', SC.COMPLETED, at(PREV, 17, 29, 59, 999999), billsec=10)   # previous report
        self.make_call(self.bde, 'out', SC.COMPLETED, at(PREV, 17, 30), billsec=10)               # first in
        self.make_call(self.bde, 'out', SC.COMPLETED, at(DAY, 0, 0), billsec=10)                  # midnight: in
        self.make_call(self.bde, 'out', SC.COMPLETED, at(DAY, 17, 29, 59, 999999), billsec=10)    # last in
        self.make_call(self.bde, 'out', SC.COMPLETED, at(DAY, 17, 30), billsec=10)                # next report
        self.assertEqual(self.build()['totals']['total'], 3)
        self.assertEqual(self.build(PREV)['totals']['total'], 1)
        self.assertEqual(self.build(NEXT, now=ist(NEXT, 17, 35))['totals']['total'], 1)

    def test_no_call_counted_twice_across_days(self):
        moments = [at(PREV, h, m) for h in (0, 9, 17, 18, 23) for m in (0, 29, 30, 59)]
        moments += [at(DAY, h, m) for h in (0, 9, 17, 18, 23) for m in (0, 29, 30, 59)]
        for when in moments:
            self.make_call(self.bde, 'out', SC.COMPLETED, when, billsec=5)
        cfg = self.cfg()
        seen = []
        for d in (PREV - datetime.timedelta(days=1), PREV, DAY, NEXT):
            start, end = cfg.window(d)
            ids = list(daily_calls.smartflo_sales_calls(start, end).values_list('id', flat=True))
            self.assertEqual(self.build(d, now=ist(NEXT, 18))['totals']['total'], len(ids))
            seen += ids
        self.assertEqual(len(seen), len(moments))          # every call in some report...
        self.assertEqual(len(set(seen)), len(seen))        # ...and in only one

    def test_window_is_fixed_whatever_time_it_is_built(self):
        self.make_call(self.bde, 'out', SC.COMPLETED, ist(DAY, 12), billsec=10)
        self.make_call(self.bde, 'out', SC.COMPLETED, ist(DAY, 19), billsec=10)   # after 17:30: tomorrow's report
        a, b = self.build(now=ist(DAY, 17, 35)), self.build(now=ist(DAY, 20, 59))
        c = self.build(now=ist(NEXT, 10))
        self.assertEqual(a['values'], b['values'])
        self.assertEqual(a['values'], c['values'])
        self.assertEqual(a['values'][:3], ['21 Dec 2026', '5:30 PM, 20 Dec', '5:30 PM, 21 Dec'])
        self.assertEqual(a['totals']['total'], 1)

    def test_latest_report_date_and_window_settings(self):
        cfg = self.cfg()
        self.assertEqual(cfg.latest_report_date(ist(DAY, 17, 29)), PREV)
        self.assertEqual(cfg.latest_report_date(ist(DAY, 17, 30)), DAY)
        self.assertEqual(cfg.window(DAY), (at(PREV, 17, 30), at(DAY, 17, 30)))
        self.assertEqual((cfg.window_end, cfg.send_time, cfg.cutoff_time),
                         (datetime.time(17, 30), datetime.time(17, 35), datetime.time(21, 0)))


class FilterTests(ReportCase):
    def test_superadmin_left_out_and_sales_head_under_own_name(self):
        self.make_call(self.superadmin, 'out', SC.COMPLETED, ist(DAY, 10), billsec=30, did=self.bde_agent.did_number)
        self.make_call(self.superadmin, 'out', SC.CUSTOMER_MISSED, ist(DAY, 11), did=self.bde_agent.did_number)
        head = self.make_user('head', 'SALES_HEAD', 'Hema', 'Head')
        self.make_agent(head, '+918041110005', '+919900000005')
        self.make_call(head, 'out', SC.COMPLETED, ist(DAY, 12), billsec=20)
        report = self.build()
        names = {r['name']: r for r in report['rows']}
        self.assertNotIn('Super Admin', names)
        self.assertNotIn('Super Admin', report['message'])
        self.assertEqual(names['Asha Bde']['total'], 0)  # the superadmin used her number: not her calls
        self.assertEqual(names['Hema Head']['total'], 1)
        self.assertEqual(report['totals']['total'], 1)
        self.assertEqual(report['admin_calls'], 2)

    def test_duplicates_fakes_phone_rows_and_mentors_excluded(self):
        self.make_call(self.bde, 'out', SC.COMPLETED, ist(DAY, 10), billsec=30)
        common = dict(author=self.bde, interaction_type='CALL', call_direction='INCOMING', call_status='CONNECTED',
                      call_duration=30)
        for provider in ('MOBILE_DUPLICATE', 'MOBILE_APP', 'SMARTFLO'):  # SMARTFLO label but no SmartfloCall
            li = LeadInteraction.objects.create(telephony_provider=provider, **common)
            LeadInteraction.objects.filter(pk=li.pk).update(date=ist(DAY, 11))
        mentor = self.make_user('mentor', 'MENTOR')
        li = LeadInteraction.objects.create(author=mentor, interaction_type='CALL', call_direction='OUTGOING',
                                            call_status='CONNECTED', call_duration=40, telephony_provider='SMARTFLO',
                                            source_name='SMARTFLO', source_event_id='MENTOR-1')
        LeadInteraction.objects.filter(pk=li.pk).update(date=ist(DAY, 12))
        SC.objects.create(direction=SC.DIRECTION_OUTBOUND, agent=mentor, status=SC.COMPLETED, call_id='M-1',
                          interaction=li)
        report = self.build()
        self.assertEqual(report['totals']['total'], 1)
        self.assertNotIn(mentor.pk, {r['user_id'] for r in report['rows']})

    def test_enabled_agents_listed_with_zero_most_calls_first(self):
        quiet = self.make_user('quiet', 'SALES', 'Quiet', 'Person')
        self.make_agent(quiet, '+918041110006', '+919900000006')
        busy = self.make_user('busy', 'BDE', 'Busy', 'Caller')
        self.make_agent(busy, '+918041110009', '+919900000009')
        for h in (9, 10):
            self.make_call(busy, 'out', SC.COMPLETED, ist(DAY, h), billsec=15)
        self.make_call(self.bde, 'out', SC.COMPLETED, ist(DAY, 9), billsec=15)
        off_with_calls = self.make_user('offcalls', 'BDE', 'Off', 'Calls')
        agent = self.make_agent(off_with_calls, '+918041110007', '+919900000007')
        self.make_call(off_with_calls, 'out', SC.COMPLETED, ist(DAY, 9), billsec=15)
        agent.is_enabled = False
        agent.save()
        off_no_calls = self.make_user('offnone', 'SALES', 'Off', 'None')
        self.make_agent(off_no_calls, '+918041110008', '+919900000008', enabled=False)
        report = self.build()
        self.assertEqual([r['name'] for r in report['rows']], ['Busy Caller', 'Asha Bde', 'Off Calls', 'Quiet Person'])
        self.assertEqual(report['values'][4:8], [
            'Busy Caller: 2 calls, Connected 2, Not picked 0, Missed 0',
            'Asha Bde: 1 call, Connected 1, Not picked 0, Missed 0',
            'Off Calls: 1 call, Connected 1, Not picked 0, Missed 0',     # switched off later: calls still count
            'Quiet Person: 0 calls, Connected 0, Not picked 0, Missed 0',
        ])
        self.assertNotIn('Off None', report['message'])
        self.assertEqual(report['totals']['total'], 4)


class PeopleCountTests(ReportCase):
    def lines(self, report):
        self.assertEqual(len(report['values']), 16)
        return report['values'][4:]

    def test_zero_people(self):
        self.bde_agent.is_enabled = False
        self.bde_agent.save()
        report = self.build()
        self.assertEqual(report['rows'], [])
        self.assertEqual(report['values'][3], '0 calls, Connected 0, Not picked 0, Missed 0')
        self.assertEqual(self.lines(report), ['-'] * 12)
        self.assertEqual(report['others'], 0)

    def test_ten_people(self):
        self.add_people(9, calls_each=lambda i: i)          # + Asha = 10
        lines = self.lines(self.build())
        self.assertEqual(lines[0], 'Person08 Test: 8 calls, Connected 8, Not picked 0, Missed 0')
        self.assertEqual(sum(1 for line in lines if line != '-'), 10)
        self.assertEqual(lines[10:], ['-', '-'])

    def test_twelve_people_no_others_line(self):
        self.add_people(11, calls_each=lambda i: 1)
        report = self.build()
        lines = self.lines(report)
        self.assertNotIn('-', lines)
        self.assertFalse(any(line.startswith('+') for line in lines))
        self.assertEqual(report['others'], 0)

    def test_thirteen_people_last_line_combines_the_rest(self):
        self.add_people(12, calls_each=lambda i: 12 - i)    # 12..1 calls; Asha 0 -> the two smallest are combined
        report = self.build()
        lines = self.lines(report)
        self.assertEqual(report['people'], 13)
        self.assertEqual(report['others'], 2)
        self.assertEqual(lines[0], 'Person00 Test: 12 calls, Connected 12, Not picked 0, Missed 0')
        self.assertEqual(lines[10], 'Person10 Test: 2 calls, Connected 2, Not picked 0, Missed 0')
        self.assertEqual(lines[11], '+2 others: 1 call, Connected 1, Not picked 0, Missed 0')   # Person11 + Asha
        self.assertEqual(report['totals']['total'], sum(range(1, 13)))


class MessageTests(ReportCase):
    HEADER = ('21 Dec 2026', '5:30 PM, 20 Dec', '5:30 PM, 21 Dec',
              '41200 calls, Connected 23600, Not picked 12800, Missed 4800')

    def rows(self, n, name='Venkata Subramanya Lakshminarayana Bhattacharya', big=True):
        c = dict(total=4120, outgoing=4000, incoming=120, connected=2360, not_picked_up=1280, missed=480) if big \
            else dict(total=50, outgoing=45, incoming=5, connected=29, not_picked_up=16, missed=5)
        return [{**c, 'user_id': i, 'name': f'{name} {i}', 'agent_enabled': True} for i in range(n)]

    def test_line_formats(self):
        c = dict(total=50, connected=29, not_picked_up=16, missed=5)
        self.assertEqual(f"Asha: {daily_calls.counts_text(c)}", 'Asha: 50 calls, Connected 29, Not picked 16, Missed 5')
        self.assertEqual(daily_calls.counts_text(dict(total=412, connected=236, not_picked_up=128, missed=48)),
                         '412 calls, Connected 236, Not picked 128, Missed 48')

    def test_message_under_1024_with_long_names_and_big_numbers(self):
        for n in (1, 10, 12, 13, 40):
            values, text, limit = daily_calls.compose(self.HEADER, self.rows(n))
            with self.subTest(people=n):
                self.assertLess(len(text), daily_calls.MAX_MESSAGE_CHARS)
                self.assertEqual(len(values), 16)
                self.assertEqual(text, daily_calls.render(values))
                if n >= 10:
                    self.assertLess(limit, daily_calls.NAME_MAX)      # names had to be shortened
                    for line in values[4:]:
                        if line != '-' and not line.startswith('+'):
                            self.assertTrue(line.split(':')[0].endswith('.'), line)

    def test_names_not_shortened_when_it_fits(self):
        values, text, limit = daily_calls.compose(self.HEADER[:3] + ('412 calls, Connected 236, Not picked 128, '
                                                                     'Missed 48',),
                                                  self.rows(12, name='Asha Rao', big=False))
        self.assertEqual(limit, daily_calls.NAME_MAX)
        self.assertIn('Asha Rao 0: 50 calls, Connected 29, Not picked 16, Missed 5', values)
        self.assertLess(len(text), 1024)

    def test_report_message_is_the_filled_template(self):
        self.make_call(self.bde, 'out', SC.COMPLETED, ist(DAY, 10), billsec=60)
        report = self.build()
        self.assertEqual(report['message'].splitlines()[:4], [
            'Daily BDE call report - 21 Dec 2026', 'Calls from 5:30 PM, 20 Dec to 5:30 PM, 21 Dec IST', '',
            'Team: 1 call, Connected 1, Not picked 0, Missed 0'])
        self.assertEqual(daily_calls.template_params(report), report['values'])
        self.assertEqual(daily_calls.TEMPLATE_BODY.count('{{'), 16)

    def test_shorten(self):
        self.assertEqual(daily_calls.shorten('Asha Rao', 10), 'Asha Rao')
        self.assertEqual(daily_calls.shorten('Bharathkumar Reddy', 10), 'Bharathku.')
        self.assertEqual(daily_calls.shorten('Ab Cdefgh', 4), 'Ab.')
