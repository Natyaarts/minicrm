import itertools
from unittest import mock

from django.contrib.auth import get_user_model
from django.test import TestCase, override_settings
from rest_framework.test import APIClient

from core.models import Program, Student
from telephony.models import TelephonyAgent

User = get_user_model()

SECRET = 'test-webhook-secret'
SALES_DID = '+918041110001'
OTHER_DID = '+918041110002'
LEAD_MOBILE = '+919876543210'

SMARTFLO_ON = dict(
    SMARTFLO_ENABLED=True,
    SMARTFLO_WEBHOOK_SECRET=SECRET,
    SMARTFLO_WEBHOOK_SECRET_HEADER='X-Smartflo-Secret',
    SMARTFLO_ALLOWED_IPS='',
    SMARTFLO_API_TOKEN='static-token',
    SMARTFLO_AUTH_SCHEME='Bearer',
    SMARTFLO_NUMBER_FORMAT='digits',
    SMARTFLO_BASE_URL='https://smartflo.test',
    SMARTFLO_TIMEZONE='Asia/Kolkata',
)

_seq = itertools.count(1)


def fake_response(status_code=200, data=None):
    resp = mock.Mock()
    resp.status_code = status_code
    resp.json.return_value = data if data is not None else {}
    return resp


@override_settings(**SMARTFLO_ON)
class TelephonyTestCase(TestCase):
    def setUp(self):
        # DRF throttle history lives in the cache and outlives each test's DB rollback; clear it so the
        # 30 writes/min user throttle can't make these tests flaky
        from django.core.cache import cache
        cache.clear()
        # No real network in these tests: any HTTP request or socket connection that a test did not mock fails it
        for target in ('requests.adapters.HTTPAdapter.send', 'socket.create_connection'):
            patcher = mock.patch(target, side_effect=AssertionError(f'Real network call attempted ({target})'))
            patcher.start()
            self.addCleanup(patcher.stop)
        self.client = APIClient()
        self.program = Program.objects.create(name=f'Telephony Program {next(_seq)}')
        self.sales = User.objects.create_user(username='sf_sales', password='x', role='SALES',
                                              first_name='Sita', last_name='Sales')
        self.sales2 = User.objects.create_user(username='sf_sales2', password='x', role='SALES')
        self.mentor = User.objects.create_user(username='sf_mentor', password='x', role='MENTOR')
        self.agent = TelephonyAgent.objects.create(user=self.sales, smartflo_agent_id='0501234001',
                                                   agent_number='+919900000001', did_number=SALES_DID,
                                                   is_enabled=True)
        self.lead = self.make_lead('Ananya', LEAD_MOBILE, assigned_to=self.sales)

    def make_lead(self, first_name, mobile, assigned_to=None, **extra):
        n = next(_seq)
        user = User.objects.create_user(username=f'sf_student_{n}', password='x', role='STUDENT')
        fields = dict(user=user, crm_student_id=f'SF-{n:04d}', first_name=first_name, last_name='Lead',
                      mobile=mobile, program_type=self.program, is_active=True, lead_status='NEW',
                      assigned_to=assigned_to)
        fields.update(extra)
        return Student.objects.create(**fields)

    def webhook(self, payload, secret=SECRET, fmt='json'):
        headers = {'HTTP_X_SMARTFLO_SECRET': secret} if secret is not None else {}
        self.client.force_authenticate(user=None)
        return self.client.post('/api/telephony/smartflo/webhook/', payload, format=fmt, **headers)

    def start_click_to_call(self, user=None, lead=None, ref_id='REF-1'):
        user = user or self.sales
        lead = lead or self.lead
        self.client.force_authenticate(user=user)
        with mock.patch('telephony.client.requests.request',
                        return_value=fake_response(200, {'success': True, 'message': 'ok', 'ref_id': ref_id})) as req:
            resp = self.client.post('/api/telephony/click-to-call/', {'lead_id': lead.pk}, format='json')
        self.client.force_authenticate(user=None)
        return resp, req
