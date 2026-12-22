"""App icon schedules: SUPER_ADMIN-only CRUD at /api/app-icon-schedules/, its choices endpoint, and the public
/api/app-config/. Both read AppIconSchedule.current_for_today(), so "Active now" in the ERP and the icon the
mobile app gets must always agree. "Today" is the Asia/Kolkata date; timezone.now is patched to pin it."""
import datetime
from unittest import mock

from django.contrib.auth import get_user_model
from django.core.cache import cache
from django.test import TestCase
from rest_framework.test import APIClient

from core.models import AppIconSchedule

User = get_user_model()

LIST_URL = '/api/app-icon-schedules/'
CHOICES_URL = '/api/app-icon-schedules/choices/'
CONFIG_URL = '/api/app-config/'

UTC = datetime.timezone.utc
# 2026-12-24 06:30 UTC = 2026-12-24 12:00 IST
NOON_IST_DEC_24 = datetime.datetime(2026, 12, 24, 6, 30, tzinfo=UTC)


def at(moment):
    return mock.patch('django.utils.timezone.now', return_value=moment)


def detail_url(pk):
    return f'{LIST_URL}{pk}/'


class NoThrottleClient(APIClient):
    """Throttle counters live in the cache; clear them so the write throttle never answers 429."""

    def generic(self, *args, **kwargs):
        cache.clear()
        return super().generic(*args, **kwargs)


class AppIconScheduleBase(TestCase):
    def setUp(self):
        cache.clear()
        self.client = NoThrottleClient()
        self.super_admin = User.objects.create_user(username='icon_sa', password='x', role='SUPER_ADMIN')

    def as_user(self, user):
        self.client.force_authenticate(user=user)

    def make(self, icon, start, end, note=''):
        return AppIconSchedule.objects.create(icon=icon, start=start, end=end, note=note)


class AccessTests(AppIconScheduleBase):
    def setUp(self):
        super().setUp()
        self.schedule = self.make('Christmas', '2026-12-20', '2026-12-31')
        self.others = {
            'ADMIN': User.objects.create_user(username='icon_admin', password='x', role='ADMIN'),
            'SALES': User.objects.create_user(username='icon_sales', password='x', role='SALES'),
            'superuser with SALES role': User.objects.create_user(
                username='icon_su', password='x', role='SALES', is_superuser=True, is_staff=True),
        }

    def test_anonymous_gets_401(self):
        for method, url in (('get', LIST_URL), ('get', CHOICES_URL), ('post', LIST_URL),
                            ('patch', detail_url(self.schedule.id)), ('delete', detail_url(self.schedule.id))):
            with self.subTest(method=method, url=url):
                self.assertEqual(getattr(self.client, method)(url, {}, format='json').status_code, 401)

    def test_non_super_admins_get_403(self):
        payload = {'icon': 'Christmas', 'start': '2027-12-20', 'end': '2027-12-26'}
        for label, user in self.others.items():
            self.as_user(user)
            with self.subTest(user=label):
                self.assertEqual(self.client.get(LIST_URL).status_code, 403)
                self.assertEqual(self.client.get(CHOICES_URL).status_code, 403)
                self.assertEqual(self.client.get(detail_url(self.schedule.id)).status_code, 403)
                self.assertEqual(self.client.post(LIST_URL, payload, format='json').status_code, 403)
                self.assertEqual(self.client.patch(detail_url(self.schedule.id), {'note': 'x'}, format='json').status_code, 403)
                self.assertEqual(self.client.delete(detail_url(self.schedule.id)).status_code, 403)
        self.assertEqual(AppIconSchedule.objects.count(), 1)
        self.schedule.refresh_from_db()
        self.assertEqual(self.schedule.note, '')


class CrudTests(AppIconScheduleBase):
    def setUp(self):
        super().setUp()
        self.as_user(self.super_admin)

    def test_create_list_update_delete(self):
        with at(NOON_IST_DEC_24):
            res = self.client.post(LIST_URL, {'icon': 'Christmas', 'start': '2026-12-20', 'end': '2026-12-31',
                                              'note': 'Xmas'}, format='json')
            self.assertEqual(res.status_code, 201, res.data)
            pk = res.data['id']
            self.assertEqual(res.data, {'id': pk, 'icon': 'Christmas', 'start': '2026-12-20', 'end': '2026-12-31',
                                        'note': 'Xmas', 'is_active_now': True})

            res = self.client.get(LIST_URL)
            self.assertEqual(res.status_code, 200)
            self.assertIsInstance(res.data, list)  # not paginated
            self.assertEqual([row['id'] for row in res.data], [pk])

            res = self.client.patch(detail_url(pk), {'end': '2026-12-22'}, format='json')
            self.assertEqual(res.status_code, 200, res.data)
            self.assertEqual(res.data['end'], '2026-12-22')
            self.assertFalse(res.data['is_active_now'])  # no longer covers Dec 24

            res = self.client.put(detail_url(pk), {'icon': 'Christmas', 'start': '2026-12-24', 'end': '2026-12-26',
                                                   'note': ''}, format='json')
            self.assertEqual(res.status_code, 200, res.data)
            self.assertTrue(res.data['is_active_now'])  # the response reflects the saved dates

            res = self.client.delete(detail_url(pk))
            self.assertEqual(res.status_code, 204)
            self.assertFalse(AppIconSchedule.objects.exists())

    def test_list_ordered_latest_start_first(self):
        older = self.make('Christmas', '2025-12-20', '2025-12-31')
        newer = self.make('Christmas', '2026-12-20', '2026-12-31')
        self.assertEqual([row['id'] for row in self.client.get(LIST_URL).data], [newer.id, older.id])

    def test_start_after_end_rejected_on_create(self):
        res = self.client.post(LIST_URL, {'icon': 'Christmas', 'start': '2026-12-26', 'end': '2026-12-24'},
                               format='json')
        self.assertEqual(res.status_code, 400)
        self.assertIn('end', res.data)
        self.assertFalse(AppIconSchedule.objects.exists())

    def test_start_equal_to_end_allowed(self):
        res = self.client.post(LIST_URL, {'icon': 'Christmas', 'start': '2026-12-25', 'end': '2026-12-25'},
                               format='json')
        self.assertEqual(res.status_code, 201, res.data)

    def test_partial_update_checked_against_stored_dates(self):
        s = self.make('Christmas', '2026-12-20', '2026-12-31')
        res = self.client.patch(detail_url(s.id), {'start': '2027-01-05'}, format='json')
        self.assertEqual(res.status_code, 400)
        self.assertIn('end', res.data)
        s.refresh_from_db()
        self.assertEqual(s.start, datetime.date(2026, 12, 20))

    def test_unknown_icon_and_missing_fields_rejected(self):
        res = self.client.post(LIST_URL, {'icon': 'Diwali', 'start': '2026-11-01', 'end': '2026-11-03'}, format='json')
        self.assertEqual(res.status_code, 400)
        self.assertIn('icon', res.data)
        res = self.client.post(LIST_URL, {'icon': 'Christmas'}, format='json')
        self.assertEqual(res.status_code, 400)
        self.assertIn('start', res.data)
        self.assertIn('end', res.data)

    def test_choices_come_from_the_model(self):
        res = self.client.get(CHOICES_URL)
        self.assertEqual(res.status_code, 200)
        self.assertEqual(res.data, [{'value': v, 'label': l} for v, l in AppIconSchedule.ICON_CHOICES])
        self.assertIn({'value': 'Christmas', 'label': 'Christmas'}, res.data)


class ActiveNowAgreesWithAppConfigTests(AppIconScheduleBase):
    """The ERP badge and the public endpoint must name the same schedule."""

    def setUp(self):
        super().setUp()
        self.as_user(self.super_admin)
        self.public = NoThrottleClient()  # no credentials, like the mobile app

    def check_agree(self, moment, expected_icon, expected_active_id):
        with at(moment):
            config = self.public.get(CONFIG_URL)
            rows = self.client.get(LIST_URL).data
        self.assertEqual(config.status_code, 200)
        self.assertEqual(config.json(), {'icon': expected_icon})
        active = [row['id'] for row in rows if row['is_active_now']]
        self.assertEqual(active, [expected_active_id] if expected_active_id else [])
        if expected_active_id:
            self.assertEqual(next(r['icon'] for r in rows if r['id'] == expected_active_id), config.json()['icon'])

    def test_no_schedules(self):
        self.check_agree(NOON_IST_DEC_24, 'Default', None)

    def test_single_covering_schedule(self):
        s = self.make('Christmas', '2026-12-20', '2026-12-31')
        self.check_agree(NOON_IST_DEC_24, 'Christmas', s.id)

    def test_schedule_not_covering_today(self):
        self.make('Christmas', '2026-12-25', '2026-12-31')
        self.check_agree(NOON_IST_DEC_24, 'Default', None)

    def test_overlap_latest_start_wins_once(self):
        self.make('Christmas', '2026-12-20', '2026-12-31')
        later = self.make('Default', '2026-12-24', '2026-12-24')
        self.check_agree(NOON_IST_DEC_24, 'Default', later.id)

    def test_same_start_newest_row_wins(self):
        self.make('Default', '2026-12-24', '2026-12-26')
        newest = self.make('Christmas', '2026-12-24', '2026-12-25')
        self.check_agree(NOON_IST_DEC_24, 'Christmas', newest.id)

    def test_today_is_the_india_date_not_utc(self):
        christmas_day = self.make('Christmas', '2026-12-25', '2026-12-25')
        # 2026-12-24 19:00 UTC is already 2026-12-25 00:30 in India
        self.check_agree(datetime.datetime(2026, 12, 24, 19, 0, tzinfo=UTC), 'Christmas', christmas_day.id)
        # 2026-12-25 18:45 UTC is 2026-12-26 00:15 in India: over
        self.check_agree(datetime.datetime(2026, 12, 25, 18, 45, tzinfo=UTC), 'Default', None)

    def test_detail_view_marks_active_too(self):
        s = self.make('Christmas', '2026-12-20', '2026-12-31')
        with at(NOON_IST_DEC_24):
            self.assertTrue(self.client.get(detail_url(s.id)).data['is_active_now'])

    def test_serializer_without_view_context_uses_helper(self):
        from core.serializers import AppIconScheduleSerializer
        s = self.make('Christmas', '2026-12-20', '2026-12-31')
        with at(NOON_IST_DEC_24):
            self.assertTrue(AppIconScheduleSerializer(s).data['is_active_now'])


class AppConfigPublicTests(AppIconScheduleBase):
    def test_public_and_ignores_bad_token(self):
        client = NoThrottleClient()
        client.credentials(HTTP_AUTHORIZATION='Token not-a-real-token')
        res = client.get(CONFIG_URL)
        self.assertEqual(res.status_code, 200)
        self.assertEqual(res.json(), {'icon': 'Default'})
