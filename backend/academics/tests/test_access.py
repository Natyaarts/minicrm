from academics.models import AcademicTask
from users.models import RolePermission

from .base import ASSIGNABLE_URL, TASKS_URL, AcademicTaskTestBase, task_url


class ScopingTests(AcademicTaskTestBase):
    def setUp(self):
        super().setUp()
        self.t_head_coord = self.make_task(self.coord, self.head)        # head -> coord
        self.t_coord_teacher = self.make_task(self.teacher, self.coord)  # coord -> teacher
        self.t_coord_mentor = self.make_task(self.mentor, self.coord)    # coord -> mentor
        self.t_coord2_teacher2 = self.make_task(self.teacher2, self.coord2)
        self.t_admin_teacher2 = self.make_task(self.teacher2, self.admin)
        self.t_deleted = self.make_task(self.teacher, self.coord, is_deleted=True)
        self.all_live = {t.pk for t in (self.t_head_coord, self.t_coord_teacher, self.t_coord_mentor,
                                        self.t_coord2_teacher2, self.t_admin_teacher2)}

    def test_admin_and_superadmin_see_all_live_tasks(self):
        self.assertEqual(self.list_ids(self.admin), self.all_live)
        self.assertEqual(self.list_ids(self.superadmin), self.all_live)

    def test_head_sees_own_and_subtree(self):
        self.assertEqual(self.list_ids(self.head),
                         {self.t_head_coord.pk, self.t_coord_teacher.pk, self.t_coord_mentor.pk})

    def test_coordinator_sees_created_assigned_and_subtree(self):
        self.assertEqual(self.list_ids(self.coord),
                         {self.t_head_coord.pk, self.t_coord_teacher.pk, self.t_coord_mentor.pk})
        self.assertEqual(self.list_ids(self.coord2), {self.t_coord2_teacher2.pk, self.t_admin_teacher2.pk})

    def test_teacher_and_mentor_see_only_their_own(self):
        self.assertEqual(self.list_ids(self.teacher), {self.t_coord_teacher.pk})
        self.assertEqual(self.list_ids(self.mentor), {self.t_coord_mentor.pk})
        self.assertEqual(self.list_ids(self.teacher2), {self.t_coord2_teacher2.pk, self.t_admin_teacher2.pk})

    def test_soft_deleted_is_404_for_everyone(self):
        for user in (self.admin, self.coord, self.teacher):
            self.assertEqual(self.api(user).get(task_url(self.t_deleted.pk)).status_code, 404)

    def test_out_of_scope_ids_are_404_on_every_endpoint(self):
        other = self.t_coord2_teacher2
        for user in (self.coord, self.head, self.teacher, self.mentor):
            api = self.api(user)
            with self.subTest(user=user.username):
                self.assertEqual(api.get(task_url(other.pk)).status_code, 404)
                self.assertEqual(api.patch(task_url(other.pk), {'title': 'x'}, format='json').status_code, 404)
                if user.role in ('TEACHER', 'MENTOR'):
                    # No delete flag at all: 403 before any lookup, identical for a missing id (no existence oracle)
                    self.assertEqual(api.delete(task_url(other.pk)).status_code, 403)
                    self.assertEqual(api.delete(task_url(999999)).status_code, 403)
                else:
                    self.assertEqual(api.delete(task_url(other.pk)).status_code, 404)
                self.assertEqual(api.post(task_url(other.pk, 'status/'), {'status': 'DONE'},
                                          format='json').status_code, 404)
                self.assertEqual(api.get(task_url(other.pk, 'comments/')).status_code, 404)
                self.assertEqual(api.post(task_url(other.pk, 'comments/'), {'content': 'hi'},
                                          format='json').status_code, 404)
                self.assertEqual(api.get(task_url(other.pk, 'attachments/')).status_code, 404)
                self.assertEqual(api.get(task_url(other.pk, 'history/')).status_code, 404)
        other.refresh_from_db()
        self.assertEqual(other.status, 'OPEN')
        self.assertFalse(other.is_deleted)
        self.assertFalse(other.comments.exists())

    def test_teacher_cannot_see_sibling_task(self):
        self.assertEqual(self.api(self.teacher).get(task_url(self.t_coord_mentor.pk)).status_code, 404)

    def test_non_academic_roles_get_403_everywhere(self):
        for user in (self.sales, self.employee, self.marketer, self.student):
            api = self.api(user)
            with self.subTest(user=user.username):
                self.assertEqual(api.get(TASKS_URL).status_code, 403)
                self.assertEqual(api.get(ASSIGNABLE_URL).status_code, 403)
                self.assertEqual(api.post(TASKS_URL, {'title': 'x', 'assigned_to': [self.teacher.pk]},
                                          format='json').status_code, 403)
                self.assertEqual(api.get(task_url(self.t_coord_teacher.pk)).status_code, 403)

    def test_stray_permission_row_does_not_open_module_to_sales(self):
        RolePermission.objects.create(role='SALES', module='ACADEMIC_TASKS', can_view=True, can_add=True,
                                      can_edit=True, can_delete=True)
        self.assertEqual(self.api(self.sales).get(TASKS_URL).status_code, 403)

    def test_role_without_permission_row_is_denied(self):
        RolePermission.objects.filter(role='TEACHER', module='ACADEMIC_TASKS').delete()
        self.assertEqual(self.api(self.teacher).get(TASKS_URL).status_code, 403)

    def test_anonymous_is_rejected(self):
        from rest_framework.test import APIClient
        self.assertIn(APIClient().get(TASKS_URL).status_code, (401, 403))

    def test_tabs(self):
        self.assertEqual(self.list_ids(self.coord, tab='assigned_to_me'), {self.t_head_coord.pk})
        self.assertEqual(self.list_ids(self.coord, tab='created_by_me'),
                         {self.t_coord_teacher.pk, self.t_coord_mentor.pk})
        self.assertEqual(self.list_ids(self.head, tab='my_team'),
                         {self.t_head_coord.pk, self.t_coord_teacher.pk, self.t_coord_mentor.pk})
        self.assertEqual(self.list_ids(self.teacher, tab='my_team'), set())


class AssignmentRulesTests(AcademicTaskTestBase):
    def assignable(self, user):
        res = self.api(user).get(ASSIGNABLE_URL)
        self.assertEqual(res.status_code, 200, res.content)
        return {row['id'] for row in res.json()}

    def test_assignable_users_per_role(self):
        academic_staff = {self.head.pk, self.coord.pk, self.teacher.pk, self.mentor.pk, self.coord2.pk,
                          self.teacher2.pk}
        self.assertEqual(self.assignable(self.admin), academic_staff)
        self.assertEqual(self.assignable(self.head), {self.coord.pk, self.teacher.pk, self.mentor.pk})
        self.assertEqual(self.assignable(self.coord), {self.teacher.pk, self.mentor.pk})
        self.assertEqual(self.assignable(self.teacher), set())

    def test_inactive_users_are_not_assignable(self):
        self.mentor.is_active = False
        self.mentor.save()
        self.assertNotIn(self.mentor.pk, self.assignable(self.coord))
        self.assertEqual(self.create_via_api(self.coord, [self.mentor]).status_code, 400)

    def test_coordinator_assigns_inside_subtree(self):
        res = self.create_via_api(self.coord, [self.teacher])
        self.assertEqual(res.status_code, 201, res.content)

    def test_assigning_outside_subtree_is_rejected(self):
        res = self.create_via_api(self.coord, [self.teacher2])
        self.assertEqual(res.status_code, 400)
        res = self.create_via_api(self.coord, [self.teacher, self.teacher2])  # one bad id rejects the whole call
        self.assertEqual(res.status_code, 400)
        self.assertFalse(AcademicTask.objects.exists())

    def test_assigning_to_sales_or_non_academic_is_rejected(self):
        for target in (self.sales, self.employee, self.student, self.admin):
            with self.subTest(target=target.username):
                self.assertEqual(self.create_via_api(self.coord, [target]).status_code, 400)
                self.assertEqual(self.create_via_api(self.admin, [target]).status_code, 400)
        self.assertFalse(AcademicTask.objects.exists())

    def test_coordinator_cannot_assign_to_self_or_manager(self):
        self.assertEqual(self.create_via_api(self.coord, [self.coord]).status_code, 400)
        self.assertEqual(self.create_via_api(self.coord, [self.head]).status_code, 400)

    def test_teacher_and_mentor_cannot_create(self):
        for user in (self.teacher, self.mentor):
            self.assertEqual(self.create_via_api(user, [self.teacher]).status_code, 403)

    def test_teacher_cannot_create_even_with_add_flag(self):
        RolePermission.objects.filter(role='TEACHER', module='ACADEMIC_TASKS').update(can_add=True)
        self.assertEqual(self.create_via_api(self.teacher, [self.mentor]).status_code, 403)

    def test_body_assigned_by_role_status_group_are_ignored(self):
        res = self.create_via_api(self.coord, [self.teacher], assigned_by=self.admin.pk, role='SUPER_ADMIN',
                                  status='DONE', group_id='00000000-0000-0000-0000-000000000000',
                                  completed_by=self.admin.pk, is_deleted=True)
        self.assertEqual(res.status_code, 201, res.content)
        task = AcademicTask.objects.get()
        self.assertEqual(task.assigned_by, self.coord)
        self.assertEqual(task.status, 'OPEN')
        self.assertIsNone(task.completed_by)
        self.assertFalse(task.is_deleted)
        self.assertNotEqual(str(task.group_id), '00000000-0000-0000-0000-000000000000')

    def test_teacher_claiming_admin_role_in_body_cannot_edit(self):
        task = self.make_task(self.teacher, self.coord)
        res = self.api(self.teacher).patch(task_url(task.pk), {'title': 'hacked', 'role': 'SUPER_ADMIN',
                                                               'assigned_by': self.teacher.pk}, format='json')
        self.assertEqual(res.status_code, 403)
        task.refresh_from_db()
        self.assertEqual(task.title, 'task for teacher')
        self.assertEqual(task.assigned_by, self.coord)

    def test_multiple_assignees_one_row_each_same_group(self):
        res = self.create_via_api(self.coord, [self.teacher, self.mentor, self.teacher], priority='HIGH')
        self.assertEqual(res.status_code, 201, res.content)
        body = res.json()
        tasks = AcademicTask.objects.order_by('id')
        self.assertEqual(tasks.count(), 2)  # duplicate id collapsed
        self.assertEqual({t.assigned_to_id for t in tasks}, {self.teacher.pk, self.mentor.pk})
        self.assertEqual(len({t.group_id for t in tasks}), 1)
        self.assertEqual(body['group_id'], str(tasks[0].group_id))
        self.assertEqual(len(body['tasks']), 2)
        self.assertTrue(all(t.priority == 'HIGH' and t.assigned_by_id == self.coord.pk for t in tasks))
        # each assignee sees only their own copy
        self.assertEqual(self.list_ids(self.teacher), {tasks.get(assigned_to=self.teacher).pk})

    def test_single_id_is_accepted(self):
        res = self.api(self.coord).post(TASKS_URL, {'title': 'x', 'assigned_to': self.teacher.pk}, format='json')
        self.assertEqual(res.status_code, 201, res.content)


class EditDeleteStatusTests(AcademicTaskTestBase):
    def setUp(self):
        super().setUp()
        self.task = self.make_task(self.teacher, self.coord)

    def test_creator_can_edit_and_reassign_within_subtree(self):
        res = self.api(self.coord).patch(task_url(self.task.pk), {'title': 'New', 'assigned_to': self.mentor.pk},
                                         format='json')
        self.assertEqual(res.status_code, 200, res.content)
        self.task.refresh_from_db()
        self.assertEqual((self.task.title, self.task.assigned_to), ('New', self.mentor))

    def test_reassign_outside_subtree_rejected(self):
        res = self.api(self.coord).patch(task_url(self.task.pk), {'assigned_to': self.teacher2.pk}, format='json')
        self.assertEqual(res.status_code, 400)
        res = self.api(self.coord).patch(task_url(self.task.pk), {'assigned_to': self.sales.pk}, format='json')
        self.assertEqual(res.status_code, 400)

    def test_status_cannot_be_set_through_patch(self):
        self.api(self.coord).patch(task_url(self.task.pk), {'status': 'DONE'}, format='json')
        self.task.refresh_from_db()
        self.assertEqual(self.task.status, 'OPEN')

    def test_head_can_edit_subtree_task_but_not_delete(self):
        self.assertEqual(self.api(self.head).patch(task_url(self.task.pk), {'priority': 'URGENT'},
                                                   format='json').status_code, 200)
        self.assertEqual(self.api(self.head).delete(task_url(self.task.pk)).status_code, 403)

    def test_coordinator_cannot_edit_task_assigned_to_them(self):
        t = self.make_task(self.coord, self.head)
        self.assertEqual(self.api(self.coord).patch(task_url(t.pk), {'title': 'x'}, format='json').status_code, 403)
        self.assertEqual(self.api(self.coord).delete(task_url(t.pk)).status_code, 403)

    def test_worker_cannot_edit_or_delete(self):
        for user in (self.teacher,):
            self.assertEqual(self.api(user).patch(task_url(self.task.pk), {'title': 'x'},
                                                  format='json').status_code, 403)
            self.assertEqual(self.api(user).delete(task_url(self.task.pk)).status_code, 403)

    def test_soft_delete(self):
        self.assertEqual(self.api(self.coord).delete(task_url(self.task.pk)).status_code, 204)
        self.task.refresh_from_db()
        self.assertTrue(self.task.is_deleted)
        self.assertNotIn(self.task.pk, self.list_ids(self.admin))

    def test_admin_can_edit_and_delete_any(self):
        self.assertEqual(self.api(self.admin).patch(task_url(self.task.pk), {'title': 'A'},
                                                    format='json').status_code, 200)
        self.assertEqual(self.api(self.admin).delete(task_url(self.task.pk)).status_code, 204)

    def test_assignee_status_flow_with_completion_note(self):
        api = self.api(self.teacher)
        self.assertEqual(api.post(task_url(self.task.pk, 'status/'), {'status': 'IN_PROGRESS'},
                                  format='json').status_code, 200)
        res = api.post(task_url(self.task.pk, 'status/'), {'status': 'DONE', 'completion_note': 'All done'},
                       format='json')
        self.assertEqual(res.status_code, 200, res.content)
        self.task.refresh_from_db()
        self.assertEqual(self.task.status, 'DONE')
        self.assertEqual(self.task.completion_note, 'All done')
        self.assertEqual(self.task.completed_by, self.teacher)
        self.assertIsNotNone(self.task.completed_at)

    def test_assignee_cannot_cancel_or_reopen(self):
        api = self.api(self.teacher)
        self.assertEqual(api.post(task_url(self.task.pk, 'status/'), {'status': 'CANCELLED'},
                                  format='json').status_code, 403)
        api.post(task_url(self.task.pk, 'status/'), {'status': 'DONE'}, format='json')
        self.assertEqual(api.post(task_url(self.task.pk, 'status/'), {'status': 'OPEN'},
                                  format='json').status_code, 403)

    def test_creator_can_reopen_and_cancel(self):
        self.api(self.teacher).post(task_url(self.task.pk, 'status/'), {'status': 'DONE'}, format='json')
        api = self.api(self.coord)
        self.assertEqual(api.post(task_url(self.task.pk, 'status/'), {'status': 'OPEN'},
                                  format='json').status_code, 200)
        self.task.refresh_from_db()
        self.assertIsNone(self.task.completed_at)
        self.assertEqual(api.post(task_url(self.task.pk, 'status/'), {'status': 'CANCELLED'},
                                  format='json').status_code, 200)

    def test_invalid_and_same_status(self):
        api = self.api(self.teacher)
        self.assertEqual(api.post(task_url(self.task.pk, 'status/'), {'status': 'BOGUS'},
                                  format='json').status_code, 400)
        self.assertEqual(api.post(task_url(self.task.pk, 'status/'), {'status': 'OPEN'},
                                  format='json').status_code, 400)

    def test_detail_exposes_permissions_for_ui(self):
        data = self.api(self.teacher).get(task_url(self.task.pk)).json()
        self.assertFalse(data['permissions']['can_edit'])
        self.assertEqual(data['permissions']['allowed_statuses'], ['DONE', 'IN_PROGRESS'])
        data = self.api(self.coord).get(task_url(self.task.pk)).json()
        self.assertTrue(data['permissions']['can_edit'] and data['permissions']['can_delete'])


class FilterTests(AcademicTaskTestBase):
    def test_filters(self):
        from datetime import timedelta
        from django.utils import timezone
        now = timezone.now()
        overdue = self.make_task(self.teacher, self.coord, due_date=now - timedelta(days=1), priority='HIGH')
        future = self.make_task(self.mentor, self.coord, due_date=now + timedelta(days=5), title='Syllabus plan')
        done_late = self.make_task(self.teacher, self.coord, due_date=now - timedelta(days=2), status='DONE')
        self.assertEqual(self.list_ids(self.coord, overdue='true'), {overdue.pk})
        self.assertEqual(self.list_ids(self.coord, status='DONE'), {done_late.pk})
        self.assertEqual(self.list_ids(self.coord, priority='HIGH'), {overdue.pk})
        self.assertEqual(self.list_ids(self.coord, assigned_to=self.mentor.pk), {future.pk})
        self.assertEqual(self.list_ids(self.coord, search='syllabus'), {future.pk})
        self.assertEqual(self.list_ids(self.coord, due_after=(now + timedelta(days=1)).date().isoformat()),
                         {future.pk})
        self.assertEqual(self.list_ids(self.coord, due_before=now.date().isoformat()), {overdue.pk, done_late.pk})
        row = next(r for r in self.api(self.coord).get(TASKS_URL).json()['results'] if r['id'] == overdue.pk)
        self.assertTrue(row['is_overdue'])
