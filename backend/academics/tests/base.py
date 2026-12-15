import shutil
import tempfile
from unittest import mock

from django.contrib.auth import get_user_model
from django.core.cache import cache
from django.test import TestCase, override_settings
from rest_framework.test import APIClient

from academics.management.commands.seed_academic_task_permissions import seed
from academics.models import AcademicTask

User = get_user_model()

TASKS_URL = '/api/academics/tasks/'
ASSIGNABLE_URL = '/api/academics/assignable-users/'


def task_url(task_id, suffix=''):
    return f"{TASKS_URL}{task_id}/{suffix}"


class AcademicTaskTestBase(TestCase):
    """
    Hierarchy (User.reports_to):
        head (ACADEMIC)
          coord (ACADEMIC_COORDINATOR)
            teacher (TEACHER)
            mentor (MENTOR)
        coord2 (ACADEMIC_COORDINATOR)
          teacher2 (TEACHER)
        admin (ADMIN), superadmin (SUPER_ADMIN)
        sales (SALES, reports_to coord: must still never be assignable), employee, marketer, student
    """

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls._private_root = tempfile.mkdtemp(prefix='acad_private_')
        cls._media_root = tempfile.mkdtemp(prefix='acad_media_')
        cls._settings = override_settings(PRIVATE_MEDIA_ROOT=cls._private_root, MEDIA_ROOT=cls._media_root)
        cls._settings.enable()

    @classmethod
    def tearDownClass(cls):
        cls._settings.disable()
        shutil.rmtree(cls._private_root, ignore_errors=True)
        shutil.rmtree(cls._media_root, ignore_errors=True)
        super().tearDownClass()

    def setUp(self):
        cache.clear()
        # The write throttles (30/min, 5/sec) are not under test here
        patcher = mock.patch('core.throttling.WriteRateThrottle.allow_request', return_value=True)
        patcher.start()
        self.addCleanup(patcher.stop)
        push = mock.patch('academics.notify.send_expo_batch',
                          return_value={'sent': 0, 'errors': 0, 'skipped': 0, 'deactivated': 0})
        self.push_mock = push.start()
        self.addCleanup(push.stop)

        seed(write=lambda *_: None)

        mk = self.make_user
        self.superadmin = mk('superadmin', 'SUPER_ADMIN')
        self.admin = mk('admin', 'ADMIN')
        self.head = mk('head', 'ACADEMIC')
        self.coord = mk('coord', 'ACADEMIC_COORDINATOR', reports_to=self.head)
        self.teacher = mk('teacher', 'TEACHER', reports_to=self.coord)
        self.mentor = mk('mentor', 'MENTOR', reports_to=self.coord)
        self.coord2 = mk('coord2', 'ACADEMIC_COORDINATOR')
        self.teacher2 = mk('teacher2', 'TEACHER', reports_to=self.coord2)
        self.sales = mk('sales', 'SALES', reports_to=self.coord)
        self.employee = mk('employee', 'EMPLOYEE')
        self.marketer = mk('marketer', 'MARKETER')
        self.student = mk('student', 'STUDENT')

    def make_user(self, username, role, reports_to=None, **extra):
        # password=None: unusable password, skips slow hashing (tests authenticate with force_authenticate)
        return User.objects.create_user(username=username, password=None, role=role, reports_to=reports_to,
                                        first_name=username.title(), **extra)

    def api(self, user):
        client = APIClient()
        client.force_authenticate(user)
        return client

    def make_task(self, assigned_to, assigned_by, **extra):
        return AcademicTask.objects.create(title=extra.pop('title', f'task for {assigned_to.username}'),
                                           assigned_to=assigned_to, assigned_by=assigned_by, **extra)

    def create_via_api(self, user, assignees, **body):
        payload = {'title': body.pop('title', 'Prepare syllabus'), 'assigned_to': [u.pk for u in assignees], **body}
        return self.api(user).post(TASKS_URL, payload, format='json')

    def list_ids(self, user, **params):
        res = self.api(user).get(TASKS_URL, {'page_size': 500, **params})
        self.assertEqual(res.status_code, 200, res.content)
        return {row['id'] for row in res.json()['results']}
