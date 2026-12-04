"""/crm/tasks/ visibility: non-sales roles see only their own tasks; sales and admin behaviour unchanged."""
from datetime import timedelta

from django.contrib.auth import get_user_model
from django.core.cache import cache
from django.test import TestCase
from django.utils import timezone
from rest_framework.test import APIClient

from core.models import Program, Student
from crm.models import Task

User = get_user_model()
URL = '/api/crm/tasks/'


class TaskVisibilityTests(TestCase):
    def setUp(self):
        cache.clear()  # DRF throttle counters live in the LocMem cache
        self.mentor = User.objects.create_user(username='mentor', password='x', role='MENTOR')
        self.teacher = User.objects.create_user(username='teacher', password='x', role='TEACHER')
        self.sales = User.objects.create_user(username='bde', password='x', role='SALES')
        self.sales2 = User.objects.create_user(username='bde2', password='x', role='SALES')
        self.admin = User.objects.create_user(username='admin', password='x', role='ADMIN')
        program = Program.objects.create(name='Dance Academy', slug='dance')
        lead_user = User.objects.create_user(username='lead', password='x', role='STUDENT')
        self.lead = Student.objects.create(user=lead_user, crm_student_id='TV-1', first_name='Ana', last_name='K',
                                           mobile='+919800000101', program_type=program, assigned_to=self.sales)
        due = timezone.now() + timedelta(days=1)
        self.t_mentor = Task.objects.create(title='mentor own', assigned_to=self.mentor, due_date=due)
        self.t_sales = Task.objects.create(title='bde own', assigned_to=self.sales, student=self.lead, due_date=due)
        self.t_sales2 = Task.objects.create(title='bde2 own', assigned_to=self.sales2, due_date=due)
        self.t_unassigned = Task.objects.create(title='nobody', due_date=due)

    def ids(self, user, **params):
        api = APIClient()
        api.force_authenticate(user)
        res = api.get(URL, {'page_size': 100, **params})
        self.assertEqual(res.status_code, 200, res.content)
        data = res.json()
        rows = data['results'] if isinstance(data, dict) else data
        return sorted(r['id'] for r in rows)

    def test_mentor_without_assigned_to_me_sees_only_own(self):
        self.assertEqual(self.ids(self.mentor), [self.t_mentor.id])

    def test_mentor_with_assigned_to_me_unchanged(self):
        self.assertEqual(self.ids(self.mentor, assigned_to_me='true'), [self.t_mentor.id])

    def test_teacher_with_no_tasks_sees_none(self):
        self.assertEqual(self.ids(self.teacher), [])

    def test_non_sales_sees_tasks_on_leads_they_own(self):
        self.lead.assigned_to = self.teacher
        self.lead.save()
        self.assertEqual(self.ids(self.teacher), [self.t_sales.id])

    def test_mentor_cannot_open_or_edit_others_tasks(self):
        api = APIClient()
        api.force_authenticate(self.mentor)
        self.assertEqual(api.get(f'{URL}{self.t_sales.id}/').status_code, 404)
        self.assertEqual(api.patch(f'{URL}{self.t_sales.id}/', {'status': 'COMPLETED'}, format='json').status_code, 404)
        self.assertEqual(api.patch(f'{URL}{self.t_mentor.id}/', {'status': 'COMPLETED'}, format='json').status_code, 200)

    def test_sales_unchanged(self):
        # A non-manager BDE saw only own tasks before, and still does
        self.assertEqual(self.ids(self.sales), [self.t_sales.id])

    def test_admin_unchanged_sees_everything(self):
        self.assertEqual(self.ids(self.admin), sorted(t.id for t in Task.objects.all()))

    def test_superuser_sees_everything(self):
        su = User.objects.create_user(username='root', password='x', role='EMPLOYEE', is_superuser=True)
        self.assertEqual(len(self.ids(su)), Task.objects.count())

    def test_mentor_who_manages_people_keeps_full_list(self):
        # check_is_sales_manager: anyone with subordinates counts as a manager (same rule sales uses)
        User.objects.create_user(username='junior', password='x', role='MENTOR', reports_to=self.mentor)
        self.assertEqual(len(self.ids(self.mentor)), Task.objects.count())


# --------------------------------------------------------------------------------------------
# "Head - Sales": sees every sales task (lead tasks and sales follow-ups), like ADMIN.
# Team Lead / BDE / mentor behaviour must not change.
# --------------------------------------------------------------------------------------------

from hrms.models import Department, Designation, EmployeeProfile
from crm.models import LeadTask
from crm.utils import is_sales_head

LEAD_TASKS_URL = '/api/crm/lead-tasks/'
SALES_USERS_URL = '/api/crm/sales-users/'


class HeadSalesVisibilityTests(TestCase):
    """Hierarchy (HRMS reporting_to): head -> tl -> exec1.  exec2 has no reporting line."""

    def setUp(self):
        cache.clear()
        sales = Department.objects.create(name='Sales')
        academics = Department.objects.create(name='Academics')
        self.d_head = Designation.objects.create(name='Head - Sales', department=sales, permission_role='SALES')
        self.d_tl = Designation.objects.create(name='Team Lead', department=sales, permission_role='SALES')
        self.d_bde = Designation.objects.create(name='BDE', department=sales, permission_role='SALES')
        self.d_mentor_head = Designation.objects.create(name='Head - Mentors', department=academics, permission_role='MENTOR')

        self.head = self.make_user('head', 'SALES', self.d_head, section='REGULAR')
        self.tl = self.make_user('tl', 'SALES', self.d_tl, reports_to=self.head)
        self.exec1 = self.make_user('exec1', 'SALES', self.d_bde, reports_to=self.tl)
        self.exec2 = self.make_user('exec2', 'SALES', self.d_bde, section='CAREER_ACADEMY')
        self.mentor = User.objects.create_user(username='mentor', password='x', role='MENTOR')
        self.admin = User.objects.create_user(username='admin', password='x', role='ADMIN')

        self.lt_tl = LeadTask.objects.create(title='tl task', assigned_to=self.tl, created_by=self.tl)
        self.lt_exec1 = LeadTask.objects.create(title='exec1 task', assigned_to=self.exec1, created_by=self.tl)
        self.lt_exec2 = LeadTask.objects.create(title='exec2 task', assigned_to=self.exec2, created_by=self.admin)

        due = timezone.now() + timedelta(days=1)
        self.t_exec1 = Task.objects.create(title='exec1 follow-up', assigned_to=self.exec1, due_date=due)
        self.t_exec2 = Task.objects.create(title='exec2 follow-up', assigned_to=self.exec2, due_date=due)
        self.t_unassigned = Task.objects.create(title='nobody', due_date=due)
        self.t_mentor = Task.objects.create(title='mentor follow-up', assigned_to=self.mentor, due_date=due)

    def make_user(self, username, role, designation, reports_to=None, section='BOTH'):
        user = User.objects.create_user(username=username, password='x', role=role, sales_section=section)
        # hrms post_save signal already created a bare EmployeeProfile: fill it in
        profile = EmployeeProfile.objects.get(user=user)
        profile.department = designation.department
        profile.designation = designation
        profile.reporting_to = reports_to.hrms_profile if reports_to else None
        profile.save()
        user.refresh_from_db()
        return user

    def get_rows(self, user, url, **params):
        api = APIClient()
        api.force_authenticate(user)
        res = api.get(url, {'page_size': 100, **params})
        self.assertEqual(res.status_code, 200, res.content)
        data = res.json()
        return data['results'] if isinstance(data, dict) and 'results' in data else data

    def ids(self, user, url, **params):
        return sorted(r['id'] for r in self.get_rows(user, url, **params))

    # --- is_sales_head ---------------------------------------------------------------------
    def test_is_sales_head_detection(self):
        self.assertTrue(is_sales_head(self.head))
        self.assertFalse(is_sales_head(self.tl))
        self.assertFalse(is_sales_head(self.exec1))
        self.assertFalse(is_sales_head(self.admin))
        self.assertFalse(is_sales_head(self.mentor))

    def test_mentor_head_is_not_a_sales_head(self):
        mentor_head = self.make_user('mhead', 'MENTOR', self.d_mentor_head)
        self.assertEqual(mentor_head.role, 'MENTOR')
        self.assertFalse(is_sales_head(mentor_head))
        # Still no lead tasks (mentor side), and still the full /crm/tasks/ list it had before
        self.assertEqual(self.ids(mentor_head, LEAD_TASKS_URL), [])
        self.assertEqual(len(self.ids(mentor_head, URL)), Task.objects.count())

    def test_mentor_with_sales_department_head_title_is_not_a_sales_head(self):
        odd = self.make_user('odd', 'MENTOR', Designation.objects.create(
            name='Head - Outreach', department=Department.objects.get(name='Sales'), permission_role='MENTOR'))
        self.assertFalse(is_sales_head(odd))

    def test_admin_with_head_title_unchanged(self):
        admin_head = self.make_user('adminhead', 'ADMIN', Designation.objects.create(
            name='Head - Ops', department=Department.objects.get(name='Sales'), permission_role='ADMIN'))
        self.assertFalse(is_sales_head(admin_head))
        self.assertEqual(len(self.ids(admin_head, URL)), Task.objects.count())  # mentor task still visible to admin

    def test_head_linked_to_employee_role_in_sales_department(self):
        d = Designation.objects.create(name='Head - Sales North', department=Department.objects.get(name='Sales'),
                                       permission_role='EMPLOYEE')
        emp_head = self.make_user('emphead', 'EMPLOYEE', d)
        self.assertEqual(emp_head.role, 'EMPLOYEE')
        self.assertTrue(is_sales_head(emp_head))
        self.assertEqual(self.ids(emp_head, LEAD_TASKS_URL), sorted(LeadTask.objects.values_list('id', flat=True)))

    # --- lead tasks ------------------------------------------------------------------------
    def test_head_with_two_level_team_sees_all_lead_tasks(self):
        # Before the fix: only lt_tl (direct report), not exec1 (under the TL) or exec2 (no reporting line)
        self.assertEqual(self.ids(self.head, LEAD_TASKS_URL),
                         sorted([self.lt_tl.id, self.lt_exec1.id, self.lt_exec2.id]))

    def test_head_with_no_reports_sees_all_lead_tasks(self):
        EmployeeProfile.objects.filter(reporting_to=self.head.hrms_profile).update(reporting_to=None)
        self.assertEqual(self.ids(self.head, LEAD_TASKS_URL),
                         sorted([self.lt_tl.id, self.lt_exec1.id, self.lt_exec2.id]))

    def test_head_assigned_to_filter_still_works(self):
        self.assertEqual(self.ids(self.head, LEAD_TASKS_URL, assigned_to=self.exec1.id), [self.lt_exec1.id])

    def test_team_lead_lead_tasks_unchanged(self):
        # TL with a report: own team only
        self.assertEqual(self.ids(self.tl, LEAD_TASKS_URL), sorted([self.lt_tl.id, self.lt_exec1.id]))

    def test_team_lead_without_reports_unchanged(self):
        EmployeeProfile.objects.filter(reporting_to=self.tl.hrms_profile).update(reporting_to=None)
        self.assertEqual(self.ids(self.tl, LEAD_TASKS_URL),
                         sorted([self.lt_tl.id, self.lt_exec1.id, self.lt_exec2.id]))

    def test_bde_lead_tasks_unchanged(self):
        self.assertEqual(self.ids(self.exec1, LEAD_TASKS_URL), [self.lt_exec1.id])
        self.assertEqual(self.ids(self.exec2, LEAD_TASKS_URL), [self.lt_exec2.id])

    def test_mentor_lead_tasks_unchanged(self):
        self.assertEqual(self.ids(self.mentor, LEAD_TASKS_URL), [])

    def test_head_can_reassign_to_executive_two_levels_down_or_outside_tree(self):
        api = APIClient()
        api.force_authenticate(self.head)
        res = api.post(f'{LEAD_TASKS_URL}{self.lt_tl.id}/reassign/', {'new_assignee_id': self.exec2.id}, format='json')
        self.assertNotEqual(res.status_code, 403, res.content)

    def test_team_lead_reassign_outside_team_still_forbidden(self):
        api = APIClient()
        api.force_authenticate(self.tl)
        res = api.post(f'{LEAD_TASKS_URL}{self.lt_tl.id}/reassign/', {'new_assignee_id': self.exec2.id}, format='json')
        self.assertEqual(res.status_code, 403, res.content)

    # --- executive dropdown ------------------------------------------------------------------
    def test_head_sales_users_lists_all_executives(self):
        ids = {r['id'] for r in self.get_rows(self.head, SALES_USERS_URL)}
        self.assertTrue({self.head.id, self.tl.id, self.exec1.id, self.exec2.id} <= ids)

    def test_team_lead_sales_users_unchanged(self):
        ids = {r['id'] for r in self.get_rows(self.tl, SALES_USERS_URL)}
        self.assertEqual(ids, {self.tl.id, self.exec1.id})

    # --- /crm/tasks/ follow-ups ----------------------------------------------------------------
    def test_head_sees_all_sales_follow_ups_but_not_mentor_tasks(self):
        # head.sales_section is REGULAR; exec2 is CAREER_ACADEMY: the section filter no longer hides it
        self.assertEqual(self.ids(self.head, URL),
                         sorted([self.t_exec1.id, self.t_exec2.id, self.t_unassigned.id]))

    def test_team_lead_follow_ups_unchanged(self):
        # role SALES (not TEAM_LEAD), manager, section BOTH: full list, as before
        self.assertEqual(len(self.ids(self.tl, URL)), Task.objects.count())

    def test_bde_follow_ups_unchanged(self):
        self.assertEqual(self.ids(self.exec1, URL), [self.t_exec1.id])

    # --- pagination ------------------------------------------------------------------------------
    def test_more_than_20_reachable_via_pagination(self):
        due = timezone.now() + timedelta(days=2)
        for i in range(25):
            LeadTask.objects.create(title=f'bulk {i}', assigned_to=self.exec1, created_by=self.tl)
            Task.objects.create(title=f'bulk {i}', assigned_to=self.exec1, due_date=due)
        api = APIClient()
        api.force_authenticate(self.head)
        for url, model in ((LEAD_TASKS_URL, LeadTask), (URL, Task)):
            seen, page = [], 1
            while True:
                res = api.get(url, {'page': page})  # default page size (20), as the clients request it
                self.assertEqual(res.status_code, 200, res.content)
                body = res.json()
                self.assertLessEqual(len(body['results']), 20)
                seen += [r['id'] for r in body['results']]
                if not body['next']:
                    break
                page += 1
            self.assertEqual(page, 2, url)
            expected = model.objects.count() - (1 if model is Task else 0)  # minus the mentor follow-up
            self.assertEqual(len(seen), expected, url)
            self.assertEqual(len(set(seen)), len(seen), url)


# --------------------------------------------------------------------------------------------
# /crm/lead-tasks/ list query: visibility conditions run in an id subquery (performance fix).
# The visible set must be exactly what the old single-query + .distinct() logic returned.
# --------------------------------------------------------------------------------------------
from django.db import connection
from django.db.models import Q
from django.test.utils import CaptureQueriesContext

from crm.models import LeadTaskItem
from crm.utils import check_is_sales_manager


def old_lead_task_ids(user, assigned_to=None, status=None):
    """Copy of LeadTaskViewSet.get_queryset filtering before the subquery change (joins + .distinct())."""
    roles = ['SALES', 'SALES_HEAD', 'SALES_MANAGER', 'MANAGER', 'SALES_LEAD', 'SUPER_ADMIN', 'ADMIN', 'TEAM_LEAD']
    head = is_sales_head(user)
    if user.role not in roles and not user.is_superuser and not head:
        return []
    qs = LeadTask.objects.all().select_related('assigned_to', 'created_by')
    if not check_is_sales_manager(user):
        qs = qs.filter(Q(assigned_to=user) | Q(assigned_bdes=user) | Q(items__assigned_to=user)).distinct()
    else:
        sec = user.sales_section
        if sec and sec != 'BOTH' and not head:
            qs = qs.filter(Q(assigned_to__sales_section=sec) | Q(created_by__sales_section=sec) |
                           Q(items__lead__sales_section=sec) | Q(assigned_bdes__sales_section=sec)).distinct()
        if user.role not in ['SUPER_ADMIN', 'ADMIN'] and not user.is_superuser and not head:
            subs = user.get_all_subordinates()
            if not subs:
                subs = [p.user for p in user.hrms_profile.subordinates.select_related('user').all() if p.user]
            if subs:
                team = [user.id] + [s.id for s in subs]
                qs = qs.filter(Q(assigned_to_id__in=team) | Q(created_by_id__in=team) |
                               Q(assigned_bdes__id__in=team) | Q(items__assigned_to_id__in=team)).distinct()
        if assigned_to:
            qs = qs.filter(Q(assigned_to_id=assigned_to) | Q(assigned_bdes__id=assigned_to) |
                           Q(items__assigned_to_id=assigned_to)).distinct()
        if status:
            qs = qs.filter(status=status.upper())
    return sorted(qs.values_list('id', flat=True))


class LeadTaskListQueryTests(TestCase):
    # Same org fixture as HeadSalesVisibilityTests (head -> tl -> exec1; exec2 outside; mentor; admin)
    setUp_base = HeadSalesVisibilityTests.setUp
    make_user = HeadSalesVisibilityTests.make_user
    get_rows = HeadSalesVisibilityTests.get_rows

    def setUp(self):
        self.setUp_base()
        self.exec3 = self.make_user('exec3', 'SALES', self.d_bde, reports_to=self.tl, section='REGULAR')
        self.tl.sales_section = 'REGULAR'  # manager with subordinates AND a section filter
        self.tl.save(update_fields=['sales_section'])
        program = Program.objects.create(name='Dance Academy', slug='dance')
        leads = []
        for i, sec in enumerate(['REGULAR', 'CAREER_ACADEMY', 'BOTH', 'REGULAR', 'CAREER_ACADEMY', 'BOTH']):
            lu = User.objects.create_user(username=f'lead{i}', password='x', role='STUDENT')
            leads.append(Student.objects.create(user=lu, crm_student_id=f'LQ-{i}', first_name=f'L{i}', last_name='X',
                                                mobile=f'+91980000{i:04d}', program_type=program, sales_section=sec))
        # Tasks with several items / leads / assignees, so the old joins produced many rows per task
        specs = [
            # (assigned_to, created_by, assigned_bdes, [(lead index, item assignee)], status)
            (None, self.tl, [self.exec1, self.exec3, self.exec2], [(0, self.exec1), (1, self.exec3), (2, self.exec2)], 'PENDING'),
            (None, self.admin, [self.exec2, self.exec1], [(1, self.exec2), (4, self.exec1), (5, None)], 'IN_PROGRESS'),
            (self.exec2, self.admin, [], [(1, self.exec2), (4, self.exec2)], 'PENDING'),
            (None, self.admin, [self.exec2], [(3, self.exec3), (4, self.exec2)], 'COMPLETED'),
            (self.exec1, self.head, [self.exec1, self.exec3], [(0, None), (3, self.exec3), (5, self.exec1)], 'PENDING'),
            (None, self.admin, [], [(2, self.exec2), (5, self.exec2)], 'PENDING'),
        ]
        for n, (assignee, creator, bdes, items, st) in enumerate(specs):
            t = LeadTask.objects.create(title=f'multi {n}', assigned_to=assignee, created_by=creator, status=st)
            t.assigned_bdes.set(bdes)
            for lead_idx, item_assignee in items:
                LeadTaskItem.objects.create(task=t, lead=leads[lead_idx], assigned_to=item_assignee)

    def assert_same_as_old(self, user, **params):
        rows = self.get_rows(user, LEAD_TASKS_URL, **params)
        got = [r['id'] for r in rows]
        self.assertEqual(len(got), len(set(got)), f'duplicates for {user.username} {params}')
        self.assertEqual(sorted(got), old_lead_task_ids(user, params.get('assigned_to'), params.get('status')),
                         f'{user.username} {params}')
        return got

    def test_visible_ids_identical_to_old_logic_for_every_role(self):
        mentor_head = self.make_user('mhead', 'MENTOR', self.d_mentor_head)
        superuser = User.objects.create_user(username='root', password='x', role='EMPLOYEE', is_superuser=True)
        users = [self.tl, self.head, self.exec1, self.exec2, self.exec3, self.admin, self.mentor, mentor_head, superuser]
        for u in users:
            self.assert_same_as_old(u)
        # Query params that add more conditions (only applied for managers)
        for u in (self.tl, self.head, self.admin):
            self.assert_same_as_old(u, assigned_to=self.exec1.id)
            self.assert_same_as_old(u, assigned_to=self.exec2.id, status='pending')
            self.assert_same_as_old(u, status='completed')
        # Sanity: the manager with subordinates + section actually narrows the list (the case being optimised)
        tl_ids = self.assert_same_as_old(self.tl)
        self.assertTrue(0 < len(tl_ids) < LeadTask.objects.count())

    def test_retrieve_and_actions_still_scoped(self):
        api = APIClient()
        api.force_authenticate(self.exec3)
        hidden = LeadTask.objects.exclude(id__in=old_lead_task_ids(self.exec3)).first()
        visible = LeadTask.objects.get(id=old_lead_task_ids(self.exec3)[0])
        self.assertEqual(api.get(f'{LEAD_TASKS_URL}{hidden.id}/').status_code, 404)
        self.assertEqual(api.get(f'{LEAD_TASKS_URL}{visible.id}/').status_code, 200)

    def test_list_query_has_no_distinct_over_joined_tables(self):
        api = APIClient()
        api.force_authenticate(self.tl)
        with CaptureQueriesContext(connection) as ctx:
            res = api.get(LEAD_TASKS_URL, {'assigned_to': self.exec1.id, 'status': 'pending'})
        self.assertEqual(res.status_code, 200, res.content)
        sqls = [q['sql'] for q in ctx.captured_queries]
        self.assertFalse([s for s in sqls if 'DISTINCT' in s.upper()], 'a query still uses DISTINCT')
        page = [s for s in sqls if s.lstrip().upper().startswith('SELECT "CRM_LEADTASK"."ID", "CRM_LEADTASK"."TITLE"')]
        self.assertEqual(len(page), 1, sqls)
        outer = page[0].split(' IN (SELECT', 1)[0]
        # The page query itself only joins the select_related users; items / M2M joins live in the id subquery
        self.assertNotIn('crm_leadtaskitem', outer)
        self.assertNotIn('crm_leadtask_assigned_bdes', outer)
        self.assertNotIn('core_student', outer)
        self.assertIn('IN (SELECT', page[0])
