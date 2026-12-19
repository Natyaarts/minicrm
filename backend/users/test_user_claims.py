"""
Tests for signed user claims (users/user_claims.py).

A throwaway key pair is generated in memory for each test run; no key is ever committed.
The claims are for the clients' integrity check only: the last tests show the backend ignores them.
"""
import base64
import json
from unittest import mock

from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec, padding, rsa
from django.contrib.auth import get_user_model
from django.core.cache import cache
from django.test import TestCase, override_settings
from rest_framework.test import APIClient

from users import login_crypto, user_claims
from users.checks import user_claims_key_check
from users.models import RolePermission, UserAuthToken

User = get_user_model()

ME_URL = '/api/auth/me/'
LOGIN_URL = '/api/auth/login/'
ADMIN_USERS_URL = '/api/auth/management/users/'


def _encode_private_key(key):
    pem = key.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8, serialization.NoEncryption())
    return base64.b64encode(pem).decode('ascii')


def _b64url_decode(part):
    return base64.urlsafe_b64decode(part + '=' * (-len(part) % 4))


def _split(token):
    header_b64, payload_b64, signature_b64 = token.split('.')
    return (
        json.loads(_b64url_decode(header_b64)),
        json.loads(_b64url_decode(payload_b64)),
        (header_b64 + '.' + payload_b64).encode('ascii'),
        _b64url_decode(signature_b64),
    )


def _verify(token, public_key):
    """Client-side verification, as the web and mobile apps do it (test helper only)."""
    header, payload, signing_input, signature = _split(token)
    public_key.verify(signature, signing_input, padding.PKCS1v15(), hashes.SHA256())
    return header, payload


# Hermetic: ignore whatever USER_CLAIMS_* the developer's .env sets; each test sets its own key.
@override_settings(USER_CLAIMS_PRIVATE_KEY='', USER_CLAIMS_KID='')
class UserClaimsTestBase(TestCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.private_key = rsa.generate_private_key(public_exponent=65537, key_size=2048)  # 2048 keeps tests fast
        cls.public_key = cls.private_key.public_key()
        cls.encoded_key = _encode_private_key(cls.private_key)

    def setUp(self):
        user_claims.reset_key_cache()
        cache.clear()
        self.client = APIClient()
        self.addCleanup(user_claims.reset_key_cache)

    def make_user(self, username, role, **extra):
        return User.objects.create_user(username=username, password='Str0ng!Passw0rd', role=role, **extra)

    def auth(self, user):
        token = UserAuthToken.objects.create(user=user)
        self.client.credentials(HTTP_AUTHORIZATION='Token ' + token.key)


class SigningTests(UserClaimsTestBase):
    def test_token_is_rs256_with_kid_and_verifies(self):
        with override_settings(USER_CLAIMS_PRIVATE_KEY=self.encoded_key):
            token = user_claims.sign_claims({'id': 1, 'role': 'SALES'})
        header, payload = _verify(token, self.public_key)
        self.assertEqual(header['alg'], 'RS256')
        self.assertEqual(header['typ'], 'JWT')
        self.assertEqual(header['kid'], user_claims.kid_for_public_key(self.public_key))
        self.assertEqual(len(header['kid']), 16)
        self.assertEqual(payload, {'id': 1, 'role': 'SALES'})

    def test_claims_contain_exactly_the_documented_fields_and_12h_exp(self):
        claims = user_claims.build_claims(
            {'id': 7, 'role': 'ADMIN', 'sales_section': 'BOTH', 'permissions': {}, 'is_manager': True,
             'username': 'not-in-claims'},
            now=1_000_000,
        )
        self.assertEqual(set(claims), {'id', 'role', 'sales_section', 'permissions', 'is_manager', 'iat', 'exp'})
        self.assertEqual(claims['iat'], 1_000_000)
        self.assertEqual(claims['exp'] - claims['iat'], 12 * 60 * 60)

    def test_tampered_payload_fails_verification(self):
        with override_settings(USER_CLAIMS_PRIVATE_KEY=self.encoded_key):
            token = user_claims.sign_claims({'id': 1, 'role': 'SALES'})
        header_b64, _payload_b64, signature_b64 = token.split('.')
        forged_payload = base64.urlsafe_b64encode(b'{"id":1,"role":"SUPER_ADMIN"}').rstrip(b'=').decode()
        with self.assertRaises(InvalidSignature):
            _verify('.'.join([header_b64, forged_payload, signature_b64]), self.public_key)

    def test_kid_override_for_dev_key(self):
        with override_settings(USER_CLAIMS_PRIVATE_KEY=self.encoded_key, USER_CLAIMS_KID='dev-1'):
            token = user_claims.sign_claims({'id': 1})
        header, _payload = _verify(token, self.public_key)
        self.assertEqual(header['kid'], 'dev-1')

    def test_invalid_kid_override_disables_claims(self):
        with override_settings(USER_CLAIMS_PRIVATE_KEY=self.encoded_key, USER_CLAIMS_KID='bad kid!'):
            with self.assertLogs('users.user_claims', level='ERROR'):
                self.assertIsNone(user_claims.signed_user_claims({'id': 1}))

    def test_base64_value_may_contain_whitespace(self):
        wrapped = '\n'.join(self.encoded_key[i:i + 64] for i in range(0, len(self.encoded_key), 64))
        with override_settings(USER_CLAIMS_PRIVATE_KEY=wrapped):
            token = user_claims.sign_claims({'id': 1})
        _verify(token, self.public_key)


class ResponseTests(UserClaimsTestBase):
    def test_me_keeps_all_plain_fields_and_adds_matching_claims(self):
        RolePermission.objects.create(role='SALES', module='CRM_REPORTS', can_view=False)
        user = self.make_user('sales1', 'SALES', sales_section='REGULAR')
        self.auth(user)

        with override_settings(USER_CLAIMS_PRIVATE_KEY=''):
            user_claims.reset_key_cache()
            old = self.client.get(ME_URL).json()
        user_claims.reset_key_cache()
        with override_settings(USER_CLAIMS_PRIVATE_KEY=self.encoded_key):
            new = self.client.get(ME_URL).json()

        self.assertNotIn('user_claims', old)
        token = new.pop('user_claims')
        self.assertEqual(new, old)  # nothing removed or changed for older app versions
        _header, payload = _verify(token, self.public_key)
        for field in ('id', 'role', 'sales_section', 'permissions', 'is_manager'):
            self.assertEqual(payload[field], new[field], field)
        self.assertEqual(payload['role'], 'SALES')
        self.assertIn('CRM_DASHBOARD', payload['permissions'])

    @override_settings(LOGIN_ALLOW_PLAINTEXT=True)
    def test_login_keeps_fields_and_adds_claims(self):
        self.make_user('admin1', 'ADMIN')
        with override_settings(USER_CLAIMS_PRIVATE_KEY=self.encoded_key):
            response = self.client.post(LOGIN_URL, {'username': 'admin1', 'password': 'Str0ng!Passw0rd'}, format='json')
        self.assertEqual(response.status_code, 200)
        body = response.json()
        self.assertTrue({'token', 'user', 'expires_in', 'user_claims'} <= set(body))
        _header, payload = _verify(body['user_claims'], self.public_key)
        self.assertEqual(payload['role'], 'ADMIN')
        self.assertEqual(payload['id'], body['user']['id'])
        self.assertIs(payload['is_manager'], True)

    @override_settings(LOGIN_ALLOW_PLAINTEXT=True)
    def test_failed_login_has_no_claims(self):
        self.make_user('admin2', 'ADMIN')
        with override_settings(USER_CLAIMS_PRIVATE_KEY=self.encoded_key):
            response = self.client.post(LOGIN_URL, {'username': 'admin2', 'password': 'wrong'}, format='json')
        self.assertEqual(response.status_code, 400)
        self.assertNotIn('user_claims', response.json())


class MissingKeyTests(UserClaimsTestBase):
    def test_missing_key_omits_field_and_logs_error_once(self):
        user = self.make_user('mentor1', 'MENTOR')
        self.auth(user)
        with override_settings(USER_CLAIMS_PRIVATE_KEY=''):
            with self.assertLogs('users.user_claims', level='ERROR') as logs:
                first = self.client.get(ME_URL)
                second = self.client.get(ME_URL)
        self.assertEqual(first.status_code, 200)
        self.assertEqual(second.status_code, 200)
        self.assertNotIn('user_claims', first.json())
        self.assertEqual(first.json()['role'], 'MENTOR')
        self.assertEqual(len(logs.records), 1)

    def test_broken_keys_omit_field_without_leaking_key_material(self):
        small = rsa.generate_private_key(public_exponent=65537, key_size=1024)
        ec_key = ec.generate_private_key(ec.SECP256R1())
        cases = {
            'not base64': '%%% not base64 %%%',
            'not a pem': base64.b64encode(b'hello').decode(),
            'too small': _encode_private_key(small),
            'not rsa': _encode_private_key(ec_key),
        }
        for name, value in cases.items():
            with self.subTest(name), override_settings(USER_CLAIMS_PRIVATE_KEY=value):
                user_claims.reset_key_cache()
                with self.assertLogs('users.user_claims', level='ERROR') as logs:
                    self.assertIsNone(user_claims.signed_user_claims({'id': 1}))
                self.assertNotIn(value[:40], ' '.join(logs.output))

    def test_system_check_warns_without_key(self):
        with override_settings(USER_CLAIMS_PRIVATE_KEY=''):
            warnings = user_claims_key_check(None)
        self.assertEqual([w.id for w in warnings], ['users.W001'])

    def test_system_check_quiet_with_separate_key(self):
        with override_settings(USER_CLAIMS_PRIVATE_KEY=self.encoded_key, LOGIN_RSA_PRIVATE_KEY_PATH=None):
            self.assertEqual(user_claims_key_check(None), [])

    def test_system_check_warns_when_reusing_login_key(self):
        fingerprint = user_claims.kid_for_public_key(self.public_key)
        with override_settings(USER_CLAIMS_PRIVATE_KEY=self.encoded_key, USER_CLAIMS_KID='dev-1'):
            _private, _kid, pem = user_claims.load_signing_key()
            with mock.patch.object(login_crypto, 'public_key_info', return_value=(pem, fingerprint)):
                warnings = user_claims_key_check(None)
        self.assertEqual([w.id for w in warnings], ['users.W002'])


class BackendIgnoresClaimsTests(UserClaimsTestBase):
    """Authorisation still comes from the database user behind the token, never from claims."""

    def _forged_admin_claims(self, user):
        with override_settings(USER_CLAIMS_PRIVATE_KEY=self.encoded_key):
            # Even a correctly signed SUPER_ADMIN claim must not grant anything.
            return user_claims.sign_claims({'id': user.id, 'role': 'SUPER_ADMIN', 'permissions': {}, 'is_manager': True})

    def test_sales_token_gets_403_on_admin_api_whatever_claims_are_sent(self):
        sales = self.make_user('sales2', 'SALES')
        self.auth(sales)
        claims = self._forged_admin_claims(sales)
        with override_settings(USER_CLAIMS_PRIVATE_KEY=self.encoded_key):
            plain = self.client.get(ADMIN_USERS_URL)
            with_header = self.client.get(ADMIN_USERS_URL, HTTP_X_USER_CLAIMS=claims)
            with_query = self.client.get(ADMIN_USERS_URL, {'user_claims': claims})
            with_body = self.client.post(ADMIN_USERS_URL, {'user_claims': claims, 'role': 'SUPER_ADMIN', 'username': 'x'}, format='json')
        for response in (plain, with_header, with_query, with_body):
            self.assertEqual(response.status_code, 403)
        self.assertFalse(User.objects.filter(username='x').exists())

    def test_me_reports_database_role_not_sent_claims(self):
        sales = self.make_user('sales3', 'SALES')
        self.auth(sales)
        claims = self._forged_admin_claims(sales)
        with override_settings(USER_CLAIMS_PRIVATE_KEY=self.encoded_key):
            body = self.client.get(ME_URL, {'user_claims': claims}, HTTP_X_USER_CLAIMS=claims).json()
        self.assertEqual(body['role'], 'SALES')
        _header, payload = _verify(body['user_claims'], self.public_key)
        self.assertEqual(payload['role'], 'SALES')

    def test_no_backend_code_decodes_claims(self):
        # The module exposes signing only; there is no verify/decode function to misuse in a view.
        public_names = {n for n in dir(user_claims) if not n.startswith('_')}
        self.assertFalse({n for n in public_names if 'verify' in n.lower() or 'decode' in n.lower()})
