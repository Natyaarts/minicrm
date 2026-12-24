"""Academic Admin Lead picker: GET /api/enrollment/staff/?search= (real token logins)."""
from enrollment.tests.base import EnrollmentTestBase, User

URL = '/api/enrollment/staff/'
OLD_URL = '/api/auth/management/users/'
PAGE = 20  # REST_FRAMEWORK PAGE_SIZE


class StaffSearchTests(EnrollmentTestBase):
    def setUp(self):
        super().setUp()
        # Older staff user (lower id), then more matching students than one page holds (newer ids)
        self.sandra_c = User.objects.create_user(username='Sandra', password='x', role='ACADEMIC_COORDINATOR',
                                                 first_name='Sandra', last_name='Kurian',
                                                 email='sandra.k@example.com')
        for i in range(PAGE + 5):
            User.objects.create_user(username=f'sandra_student_{i}', password='x', role='STUDENT',
                                     first_name='Sandra', last_name=f'Stu{i}')
        self.gone = User.objects.create_user(username='sandra_left', password='x', role='ACADEMIC',
                                             first_name='Sandra', last_name='Former', is_active=False)

    def search(self, term, user=None, **extra):
        return self.client_for(user or self.admin).get(URL, dict({'search': term}, **extra))

    def ids(self, res):
        return [r['id'] for r in res.data['results']]

    def test_old_users_list_misses_her_because_it_pages_before_removing_students(self):
        """The cause: page 1 of the general users list is all students, so the browser filter left nothing."""
        res = self.client_for(self.admin).get(OLD_URL, {'search': 'san', 'page': 1})
        self.assertEqual(res.status_code, 200)
        rows = res.data['results']
        self.assertEqual(len(rows), PAGE)
        self.assertNotIn(self.sandra_c.pk, [r['id'] for r in rows])
        self.assertNotIn('is_active', rows[0])  # so the browser's is_active check never removes anyone
        # What the old browser filter kept from page 1: only the INACTIVE user, never the active coordinator
        kept = [r['id'] for r in rows if r.get('is_active') is not False and r['role'] != 'STUDENT']
        self.assertEqual(kept, [self.gone.pk])

    def test_finds_her_with_many_matching_students(self):
        for term in ('san', 'sandra', 'Sandra', 'SANDRA', 'sAnDr'):
            res = self.search(term)
            self.assertEqual(res.status_code, 200, (term, res.content))
            self.assertIn(self.sandra_c.pk, self.ids(res), term)
            roles = {r['role'] for r in res.data['results']}
            self.assertNotIn('STUDENT', roles, term)

    def test_matches_every_field(self):
        for term in ('Sandra', 'kurian', 'sandra kurian', 'SANDRA KURIAN', 'Sandra  Kurian', 'sandra.k@example',
                     'EXAMPLE.COM'):
            self.assertIn(self.sandra_c.pk, self.ids(self.search(term)), term)
        self.assertEqual(self.ids(self.search('nobody-matches-this')), [])

    def test_result_shows_name_username_and_role(self):
        row = next(r for r in self.search('kurian').data['results'] if r['id'] == self.sandra_c.pk)
        self.assertEqual(row, {'id': self.sandra_c.pk, 'name': 'Sandra Kurian', 'username': 'Sandra',
                               'role': 'ACADEMIC_COORDINATOR', 'role_display': self.sandra_c.get_role_display()})

    def test_excludes_inactive_users_and_students(self):
        ids = self.ids(self.search('sandra', page_size=100))
        self.assertNotIn(self.gone.pk, ids)
        self.assertEqual(ids, [self.sandra_c.pk])

    def test_staff_are_paged_after_filtering(self):
        for i in range(PAGE + 3):
            User.objects.create_user(username=f'zq_staff_{i:02d}', password='x', role='MENTOR', first_name='Zq')
        first = self.search('zq_staff')
        self.assertEqual(first.data['count'], PAGE + 3)
        self.assertEqual(len(first.data['results']), PAGE)
        second = self.search('zq_staff', page=2)
        self.assertEqual(len(second.data['results']), 3)
        self.assertFalse(set(self.ids(first)) & set(self.ids(second)))

    def test_admin_only(self):
        su_sales = self.user('su_sales', 'SALES', is_superuser=True, is_staff=True)
        for user in (self.admin, self.super_admin, su_sales):
            self.assertEqual(self.search('sandra', user).status_code, 200, user.role)
        for user in (self.mentor, self.sandra, self.coordinator, self.sales):
            self.assertEqual(self.search('sandra', user).status_code, 403, user.role)
        self.assertEqual(self.client_for(None).get(URL, {'search': 'sandra'}).status_code, 401)

    def test_short_search_is_refused(self):
        for term in ('', ' ', 's', ' s '):
            res = self.search(term)
            self.assertEqual(res.status_code, 400, term)
            self.assertIn('at least 2', res.data['detail'])

    def test_found_user_can_be_saved_as_lead_and_settings_show_username(self):
        res = self.client_for(self.admin).patch('/api/enrollment/settings/',
                                                {'academic_admin_leads': [self.sandra_c.pk]}, format='json')
        self.assertEqual(res.status_code, 200, res.content)
        self.assertEqual(res.data['academic_admin_leads'][0]['username'], 'Sandra')
        self.assertEqual(res.data['academic_admin_leads'][0]['role'], 'ACADEMIC_COORDINATOR')
