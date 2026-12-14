import datetime
from unittest import mock
from zoneinfo import ZoneInfo

from django.contrib.auth import get_user_model
from django.test import TestCase
from rest_framework import status
from rest_framework.test import APIClient

from core.models import Program, Student
from crm.models import PipelineStage
from crm.utils import ist_date_bounds, resolve_date_preset
from users.models import RolePermission

User = get_user_model()
IST = ZoneInfo('Asia/Kolkata')

# 14 Dec 2026 00:30 IST == 13 Dec 2026 19:00 UTC: a different calendar day in UTC
AT_0030_IST_14DEC = datetime.datetime(2026, 12, 14, 0, 30, tzinfo=IST)


class LeadDateFilterISTTests(TestCase):
    """start_date / end_date / date_preset on /api/students/ use India calendar days."""

    def setUp(self):
        self.admin = User.objects.create_superuser(
            username='admin_ist', password='pw', email='admin_ist@example.com', role='SUPER_ADMIN'
        )
        self.rep_a = User.objects.create_user(username='rep_a_ist', password='pw', role='SALES')
        self.rep_b = User.objects.create_user(username='rep_b_ist', password='pw', role='SALES')
        for mod in ['SALES', 'CRM_LEADS_TABLE', 'CRM_DASHBOARD']:
            RolePermission.objects.get_or_create(
                role='SALES', module=mod,
                defaults={'can_view': True, 'can_add': True, 'can_edit': True, 'can_delete': True},
            )

        self.admin_client = APIClient()
        self.admin_client.force_authenticate(user=self.admin)
        self.rep_a_client = APIClient()
        self.rep_a_client.force_authenticate(user=self.rep_a)

        self.prog = Program.objects.create(name='IST Test Program')
        self.stage_new = PipelineStage.objects.create(name='New Lead', order=1)

        # rep A: one lead at 00:30 IST on 14 Dec, one on 13 Dec evening IST
        self.a_14 = self._lead('A14', self.rep_a, AT_0030_IST_14DEC)
        self.a_13 = self._lead('A13', self.rep_a, datetime.datetime(2026, 12, 13, 22, 0, tzinfo=IST))
        # rep B: one lead on 14 Dec, must never be visible to rep A
        self.b_14 = self._lead('B14', self.rep_b, datetime.datetime(2026, 12, 14, 11, 0, tzinfo=IST))
        # legacy row with empty created_at: dated by user.date_joined (00:15 IST on 14 Dec)
        self.legacy = self._lead('LEGACY', self.rep_a, None,
                                 joined=datetime.datetime(2026, 12, 14, 0, 15, tzinfo=IST))

    def _lead(self, key, owner, created_at, joined=None):
        u = User.objects.create_user(username=f'stu_{key.lower()}', password='pw', role='STUDENT')
        User.objects.filter(pk=u.pk).update(date_joined=joined or created_at)
        st = Student.objects.create(
            user=u, crm_student_id=f'IST-{key}', first_name=key, last_name='Lead',
            program_type=self.prog, assigned_to=owner, lead_status=str(self.stage_new.id), is_active=True,
        )
        Student.objects.filter(pk=st.pk).update(created_at=created_at)
        return st

    def _ids(self, client, query=''):
        res = client.get(f'/api/students/?page_size=100{query}')
        self.assertEqual(res.status_code, status.HTTP_200_OK)
        data = res.data if isinstance(res.data, list) else res.data.get('results', [])
        return {r['crm_student_id'] for r in data}

    def test_ist_date_bounds(self):
        start, end = ist_date_bounds(datetime.date(2026, 12, 14), datetime.date(2026, 12, 14))
        self.assertEqual(start, datetime.datetime(2026, 12, 13, 18, 30, tzinfo=datetime.timezone.utc))
        self.assertEqual(end, datetime.datetime(2026, 12, 14, 18, 30, tzinfo=datetime.timezone.utc))
        self.assertEqual(ist_date_bounds(None, None), (None, None))

    def test_0030_ist_lead_matches_its_ist_day_not_previous_day(self):
        ids_14 = self._ids(self.admin_client, '&start_date=2026-12-14&end_date=2026-12-14')
        self.assertIn('IST-A14', ids_14)
        self.assertNotIn('IST-A13', ids_14)

        ids_13 = self._ids(self.admin_client, '&start_date=2026-12-13&end_date=2026-12-13')
        self.assertNotIn('IST-A14', ids_13)
        self.assertIn('IST-A13', ids_13)

    def test_open_ended_ranges(self):
        self.assertNotIn('IST-A13', self._ids(self.admin_client, '&start_date=2026-12-14'))
        self.assertIn('IST-A14', self._ids(self.admin_client, '&start_date=2026-12-14'))
        self.assertEqual(self._ids(self.admin_client, '&end_date=2026-12-13'), {'IST-A13'})

    def test_date_preset_today_between_midnight_and_0530_ist(self):
        # At 00:30 IST the UTC date is still 13 Dec; "today" must be 14 Dec
        with mock.patch('django.utils.timezone.now', return_value=AT_0030_IST_14DEC):
            self.assertEqual(resolve_date_preset('today'), ('2026-12-14', '2026-12-14'))
            self.assertEqual(resolve_date_preset('yesterday'), ('2026-12-13', '2026-12-13'))
            ids = self._ids(self.admin_client, '&date_preset=today')
        self.assertIn('IST-A14', ids)
        self.assertIn('IST-B14', ids)
        self.assertNotIn('IST-A13', ids)

    def test_sales_exec_with_date_filter_sees_only_own_leads(self):
        ids = self._ids(self.rep_a_client, '&start_date=2026-12-14&end_date=2026-12-14')
        self.assertIn('IST-A14', ids)
        self.assertNotIn('IST-B14', ids)
        self.assertNotIn('IST-A13', ids)
        # A wide range still never leaks rep B's lead
        wide = self._ids(self.rep_a_client, '&start_date=2000-01-01&end_date=2100-01-01')
        self.assertNotIn('IST-B14', wide)

    def test_no_date_params_returns_everything_as_before(self):
        self.assertEqual(self._ids(self.admin_client), {'IST-A14', 'IST-A13', 'IST-B14', 'IST-LEGACY'})
        self.assertEqual(self._ids(self.rep_a_client), {'IST-A14', 'IST-A13', 'IST-LEGACY'})

    def test_empty_created_at_falls_back_to_date_joined_in_ist(self):
        self.assertIsNone(Student.objects.get(pk=self.legacy.pk).created_at)
        self.assertIn('IST-LEGACY', self._ids(self.admin_client, '&start_date=2026-12-14&end_date=2026-12-14'))
        self.assertNotIn('IST-LEGACY', self._ids(self.admin_client, '&start_date=2026-12-13&end_date=2026-12-13'))

    def test_dashboard_total_matches_table_for_same_ist_day(self):
        query = 'start_date=2026-12-14&end_date=2026-12-14'
        res = self.admin_client.get(f'/api/crm/dashboard-stats/?{query}')
        self.assertEqual(res.status_code, status.HTTP_200_OK)
        table_ids = self._ids(self.admin_client, f'&{query}')
        self.assertEqual(res.data['total_leads'], len(table_ids))
