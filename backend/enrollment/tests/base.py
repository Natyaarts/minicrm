import datetime
from itertools import count

from django.contrib.auth import get_user_model
from django.core.cache import cache
from django.test import TestCase
from django.utils import timezone
from rest_framework.test import APIClient

from core.models import Batch, Course, Program, Student, SubProgram
from crm.utils import get_canonical_converted_stage_id, get_canonical_new_lead_stage_id
from enrollment.models import EnrollmentSettings, EnrollmentWorkflow as W
from notifications.models import Notification
from users.models import UserAuthToken

User = get_user_model()
_seq = count(1)


class EnrollmentTestBase(TestCase):
    """Users, a batch with a mentor team, token clients (real credentials, so the request context resolves the
    user exactly like production) and helpers. Workflow ON by default (go_live_at an hour ago)."""

    def setUp(self):
        cache.clear()  # throttle counters
        self.converted = get_canonical_converted_stage_id()
        self.new_lead = get_canonical_new_lead_stage_id()

        self.head = self.user('head', 'MENTOR')
        self.mentor = self.user('mentor', 'MENTOR', reports_to=self.head)
        self.secondary = self.user('secondary', 'MENTOR')
        self.other_mentor = self.user('other', 'MENTOR')
        self.sandra = self.user('lead', 'ACADEMIC')
        self.academic = self.user('academic', 'ACADEMIC')
        self.coordinator = self.user('coord', 'ACADEMIC_COORDINATOR')
        self.admin = self.user('admin', 'ADMIN')
        self.super_admin = self.user('super', 'SUPER_ADMIN')
        self.sales = self.user('sales', 'SALES')

        program = Program.objects.create(name=f'Enrol Program {next(_seq)}')
        sub = SubProgram.objects.create(program=program, name='Enrol Sub')
        course = Course.objects.create(sub_program=sub, name='Enrol Course')
        self.program = program
        self.batch = Batch.objects.create(name='Batch A', course=course, start_date=datetime.date(2026, 1, 1),
                                          primary_mentor=self.mentor)
        self.batch.secondary_mentors.add(self.secondary)
        self.other_batch = Batch.objects.create(name='Batch B', course=course, start_date=datetime.date(2026, 1, 1),
                                                primary_mentor=self.other_mentor)

        self.settings = EnrollmentSettings.load()
        self.settings.go_live_at = timezone.now() - datetime.timedelta(hours=1)
        self.settings.save()
        self.settings.academic_admin_leads.set([self.sandra])

    # ------------------------------------------------------------ helpers
    def user(self, name, role, **extra):
        return User.objects.create_user(username=f'{name}_{next(_seq)}', password='x', role=role,
                                        first_name=name.title(), **extra)

    def client_for(self, user):
        client = APIClient()
        if user is not None:
            token = UserAuthToken.objects.create(user=user)
            client.credentials(HTTP_AUTHORIZATION=f'Token {token.key}')
        return client

    def student(self, status=None, batch=None, name='Asha', **extra):
        n = next(_seq)
        user = User.objects.create_user(username=f'stu_{n}', password='x', role='STUDENT')
        return Student.objects.create(user=user, crm_student_id=f'T-{n}', program_type=self.program,
                                      first_name=name, last_name=f'S{n}', mobile=f'+9190000{n:05d}',
                                      lead_status=status or self.new_lead, batch=batch, **extra)

    def convert(self, student, by=None, **extra):
        """Staff conversion through the real edit endpoint (StudentViewSet.partial_update)."""
        client = self.client_for(by or self.admin)
        payload = dict({'lead_status': self.converted}, **extra)
        with self.captureOnCommitCallbacks(execute=True):
            res = client.patch(f'/api/students/{student.pk}/', payload, format='json')
        self.assertEqual(res.status_code, 200, res.content)
        return res

    def wf(self, student):
        return W.objects.filter(student=student).first()

    def notes(self, user, title=None):
        qs = Notification.objects.filter(user=user)
        return qs.filter(title=title) if title else qs

    def advance(self, user, workflow, to_stage, **extra):
        client = self.client_for(user)
        with self.captureOnCommitCallbacks(execute=True):
            return client.post(f'/api/enrollment/workflows/{workflow.pk}/advance/',
                               dict({'to_stage': to_stage}, **extra), format='json')
