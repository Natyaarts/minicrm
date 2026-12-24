"""The workflow sees the same logged-in user as the API, and logs why a conversion did not start one."""
import datetime

from django.test import override_settings
from django.utils import timezone
from rest_framework.test import APIClient

from enrollment import context
from enrollment.models import EnrollmentWorkflow as W
from enrollment.tests.base import EnrollmentTestBase
from users.models import UserAuthToken


def ctx(auth='', cookie='', path='/api/students/'):
    return {'path': path, 'authorization': auth, 'cookie': cookie, 'cache': {}}


class LoginMatchesApiTests(EnrollmentTestBase):
    def test_token_accepted(self):
        token = UserAuthToken.objects.create(user=self.admin)
        self.assertEqual(context.resolve_user(ctx(f'Token {token.key}')), self.admin)
        self.assertIsNone(context.resolve_user(ctx('Token not-a-real-key')))
        self.assertIsNone(context.resolve_user(None))

    def test_bearer_is_ignored_like_the_api(self):
        token = UserAuthToken.objects.create(user=self.admin)
        self.assertIsNone(context.resolve_user(ctx(f'Bearer {token.key}')))
        api = APIClient()
        api.credentials(HTTP_AUTHORIZATION=f'Bearer {token.key}')
        self.assertEqual(api.get('/api/enrollment/workflows/').status_code, 401)

    def test_expired_token_is_rejected_like_the_api(self):
        old = UserAuthToken.objects.create(user=self.sales)
        UserAuthToken.objects.filter(pk=old.pk).update(created=timezone.now() - datetime.timedelta(days=30))
        with override_settings(AUTH_TOKEN_EXPIRATION_HOURS=1):
            self.assertIsNone(context.resolve_user(ctx(f'Token {old.key}')))
            api = APIClient()
            api.credentials(HTTP_AUTHORIZATION=f'Token {UserAuthToken.objects.create(user=self.sales).key}')
            self.assertEqual(api.get('/api/enrollment/workflows/').status_code, 200)  # a fresh token still works

    def test_refused_token_does_not_fall_back_to_session(self):
        c = APIClient()
        self.assertTrue(c.login(username=self.admin.username, password='x'))
        cookie = f"sessionid={c.cookies['sessionid'].value}"
        self.assertEqual(context.resolve_user(ctx(cookie=cookie)), self.admin)
        self.assertIsNone(context.resolve_user(ctx('Token not-a-real-key', cookie=cookie)))  # the API gives 401

    def test_session_after_password_change_is_rejected(self):
        c = APIClient()
        self.assertTrue(c.login(username=self.admin.username, password='x'))
        cookie = f"sessionid={c.cookies['sessionid'].value}"
        self.assertEqual(context.resolve_user(ctx(cookie=cookie)), self.admin)
        self.admin.set_password('changed')
        self.admin.save()
        self.assertIsNone(context.resolve_user(ctx(cookie=cookie)))
        self.assertEqual(c.get('/api/enrollment/workflows/').status_code, 401)  # the API agrees

    def test_bearer_conversion_through_api_is_refused_and_starts_nothing(self):
        s = self.student(batch=self.batch)
        api = APIClient()
        api.credentials(HTTP_AUTHORIZATION=f'Bearer {UserAuthToken.objects.create(user=self.admin).key}')
        with self.captureOnCommitCallbacks(execute=True):
            res = api.patch(f'/api/students/{s.pk}/', {'lead_status': self.converted}, format='json')
        self.assertIn(res.status_code, (401, 403))
        self.assertIsNone(self.wf(s))


class NotStartedLogTests(EnrollmentTestBase):
    def convert_in_context(self, path='/api/students/', user=None, student=None):
        s = student or self.student(batch=self.batch)
        token = context.set_test_context(path=path, user=user)
        try:
            with self.captureOnCommitCallbacks(execute=True):
                s.lead_status = self.converted
                s.save()
        finally:
            context.reset_test_context(token)
        return s

    def assert_logged(self, reason, **kwargs):
        with self.assertLogs('enrollment.services', level='INFO') as logs:
            s = self.convert_in_context(**kwargs)
        self.assertEqual(logs.output, [
            f'INFO:enrollment.services:enrollment: conversion of student {s.pk} did not start a workflow: {reason}'])
        return s

    def test_anonymous(self):
        s = self.assert_logged('no logged-in user on the request')
        self.assertIsNone(self.wf(s))

    def test_integrations_path(self):
        self.assert_logged('request path is excluded from automatic start (integrations)',
                           path='/api/integrations/wise/x/', user=self.admin)

    def test_non_staff_user(self):
        self.assert_logged('the logged-in user is not staff', user=self.student().user)

    def test_before_go_live_and_off(self):
        self.settings.go_live_at = timezone.now() + datetime.timedelta(days=1)
        self.settings.save()
        self.assert_logged('before the go-live time', user=self.admin)
        self.settings.go_live_at = None
        self.settings.save()
        self.assert_logged('workflow is off (no go-live time set)', user=self.admin)

    def test_no_request(self):
        s = self.student(batch=self.batch)
        with self.assertLogs('enrollment.services', level='INFO') as logs:
            with self.captureOnCommitCallbacks(execute=True):
                s.lead_status = self.converted
                s.save()
        self.assertEqual(len(logs.output), 1)
        self.assertIn('no HTTP request', logs.output[0])

    def test_log_has_no_personal_details(self):
        s = self.student(batch=self.batch, name='Privatename')
        with self.assertLogs('enrollment.services', level='INFO') as logs:
            self.convert_in_context(student=s)
        self.assertNotIn('Privatename', logs.output[0])
        self.assertNotIn(s.mobile, logs.output[0])

    def test_a_started_workflow_logs_nothing(self):
        with self.assertNoLogs('enrollment', level='INFO'):
            s = self.convert_in_context(user=self.admin)
        self.assertEqual(self.wf(s).stage, W.STAGE_PENDING_MENTOR)
