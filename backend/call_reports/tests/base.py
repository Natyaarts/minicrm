import datetime
import itertools
from unittest import mock

from django.contrib.auth import get_user_model
from django.test import TestCase, override_settings

from call_reports import conf
from call_reports.conf import IST
from crm.models import LeadInteraction
from telephony.models import SmartfloCall, TelephonyAgent
from telephony.services import ledger

User = get_user_model()
_seq = itertools.count(1)

TOKEN = 'SU5URVJBS1QtU0VDUkVULUtFWS0xMjM='   # the Interakt API key (already base64, as Interakt shows it)
AWS_SECRET = 'aws-secret-key-do-not-show'
SIGNATURE = 'deadbeefc0ffee0123456789signature'
CEO = '+919800000001'
ME = '+919800000002'

REPORT_SETTINGS = dict(
    PASSWORD_HASHERS=['django.contrib.auth.hashers.MD5PasswordHasher'],
    SMARTFLO_ENABLED=False,
    CALL_REPORT_ENABLED=True,
    CALL_REPORT_RECIPIENTS=CEO,
    CALL_REPORT_TEST_RECIPIENTS=ME,
    CALL_REPORT_SEND_TIME='21:00',
    CALL_REPORT_CUTOFF_TIME='23:30',
    CALL_REPORT_SKIP_WEEKDAYS='',
    CALL_REPORT_MAX_ATTEMPTS='3',
    CALL_REPORT_ALERT_USERNAMES='boss',
    CALL_REPORT_STUCK_MINUTES='15',
    CALL_REPORT_FONT_PATH='',
    CALL_REPORT_TEMPLATE_NAME='daily_sales_call_report',
    CALL_REPORT_TEMPLATE_LANG='en',
    INTERAKT_API_KEY=TOKEN,
    INTERAKT_API_URL='https://api.interakt.ai/v1/public/message/',
    CALL_REPORT_S3_BUCKET='crm-private-reports',
    CALL_REPORT_S3_REGION='ap-south-1',
    CALL_REPORT_S3_PREFIX='daily-call-reports/',
    CALL_REPORT_IMAGE_URL_HOURS='24',
    CALL_REPORT_AWS_ACCESS_KEY_ID='AKIAFAKEKEYID',
    CALL_REPORT_AWS_SECRET_ACCESS_KEY=AWS_SECRET,
)

DAY = datetime.date(2026, 12, 21)  # a Monday


def ist(day, hour, minute=0):
    return datetime.datetime.combine(day, datetime.time(hour, minute), tzinfo=IST)


def fake_response(status_code=200, data=None, headers=None):
    resp = mock.Mock()
    resp.status_code = status_code
    resp.json.return_value = data if data is not None else {}
    resp.headers = headers or {}
    return resp


@override_settings(**REPORT_SETTINGS)
class ReportTestCase(TestCase):
    def setUp(self):
        for target in ('requests.adapters.HTTPAdapter.send', 'socket.create_connection'):
            patcher = mock.patch(target, side_effect=AssertionError(f'Real network call attempted ({target})'))
            patcher.start()
            self.addCleanup(patcher.stop)
        self.bde = self.make_user('bde_asha', 'SALES', 'Asha', 'Bde')
        self.bde_agent = self.make_agent(self.bde, '+918041110001', '+919900000001')
        self.superadmin = self.make_user('boss', 'SUPER_ADMIN', 'Super', 'Admin')
        TelephonyAgent.objects.create(user=self.superadmin, smartflo_agent_id='0501239999',
                                      agent_number='+919900000099', did_number=None, is_enabled=True)

    # --- fixtures ---
    def make_user(self, username, role, first='', last='', **extra):
        return User.objects.create_user(username=username, password=None, role=role, first_name=first,
                                        last_name=last, **extra)

    def make_agent(self, user, did, mobile, enabled=True):
        return TelephonyAgent.objects.create(user=user, smartflo_agent_id=f'05{next(_seq):08d}',
                                             agent_number=mobile, did_number=did, is_enabled=enabled)

    def make_call(self, user, direction, status, start, billsec=0, call_id=None, did=None):
        """A Smartflo call logged the real way (telephony.services.ledger)."""
        n = next(_seq)
        call = SmartfloCall.objects.create(
            direction=SmartfloCall.DIRECTION_OUTBOUND if direction == 'out' else SmartfloCall.DIRECTION_INBOUND,
            agent=user, status=status, start_at=start, billsec=billsec,
            call_id=call_id or f'CALL-{n}', customer_number_e164=f'+9197{n:08d}',
            did_number=did or getattr(getattr(user, 'telephony_agent', None), 'did_number', '') or '',
        )
        li = ledger.sync_interaction(call)
        assert li is not None, 'ledger did not log the call'
        return li

    def cfg(self, **overrides):
        cfg = conf.load()
        for key, value in overrides.items():
            setattr(cfg, key, value)
        return cfg


class FakeS3:
    """Stands in for the boto3 S3 client (call_reports.services.image_store._client)."""

    def __init__(self, fail=None):
        self.fail = fail
        self.puts = []
        self.presigned = []

    def put_object(self, **kwargs):
        if self.fail:
            raise self.fail
        self.puts.append(kwargs)

    def generate_presigned_url(self, operation, Params, ExpiresIn):
        self.presigned.append((operation, Params, ExpiresIn))
        return (f"https://{Params['Bucket']}.s3.ap-south-1.amazonaws.com/{Params['Key']}"
                f"?X-Amz-Algorithm=AWS4-HMAC-SHA256&X-Amz-Credential=AKIAFAKEKEYID%2F20261221%2Fap-south-1%2Fs3"
                f"&X-Amz-Expires={ExpiresIn}&X-Amz-Signature={SIGNATURE}")


class InteraktMock:
    """Stands in for requests.post in call_reports.services.interakt. `sends` lists the outcome of each call:
    'ok', 'r400', 'r401', 'r429', 'r500', 'timeout', 'connect_timeout', 'noconnect', 'noid' or an Exception."""

    def __init__(self, sends=None):
        self.sends = list(sends or [])
        self.calls = []

    def __call__(self, url, **kwargs):
        import requests
        self.calls.append({'url': url, **kwargs})
        outcome = self.sends.pop(0) if self.sends else 'ok'
        if isinstance(outcome, Exception):
            raise outcome
        if outcome == 'ok':
            return fake_response(201, {'result': True, 'message': 'Message created successfully',
                                       'id': f'msg-{len(self.calls)}'})
        if outcome in ('r400', 'r401', 'r429', 'r500'):
            code = int(outcome[1:])
            return fake_response(code, {'result': False, 'message': f'error {code}'},
                                 headers={'Retry-After': '20'} if code == 429 else {})
        if outcome == 'noid':
            return fake_response(201, {'result': False, 'message': 'queued?'})
        if outcome == 'timeout':
            raise requests.exceptions.ReadTimeout('read timed out')
        if outcome == 'connect_timeout':
            raise requests.exceptions.ConnectTimeout('connect timed out')
        if outcome == 'noconnect':
            raise requests.exceptions.ConnectionError('NewConnectionError: Failed to establish a new connection')
        raise AssertionError(outcome)

    @property
    def sent_to(self):
        return [c['json']['phoneNumber'] for c in self.calls]


def interactions():
    return LeadInteraction.objects.all()
