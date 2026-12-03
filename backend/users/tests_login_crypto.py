"""
Tests for RSA-OAEP credential encryption (users/login_crypto.py).

A throwaway key pair is generated in a temp directory for each test run; no key is ever committed.
"""
import base64
import json
import shutil
import tempfile
import time
from pathlib import Path
from unittest import mock

from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import padding, rsa
from django.contrib.auth import get_user_model
from django.core.cache import cache
from django.test import TestCase, override_settings
from rest_framework.test import APIClient

from users import login_crypto
from users.models import UserAuthToken

User = get_user_model()

PUBLIC_KEY_URL = '/api/auth/public-key/'
LOGIN_URL = '/api/auth/login/'
CHANGE_PASSWORD_URL = '/api/auth/change-password/'

OAEP = padding.OAEP(mgf=padding.MGF1(algorithm=hashes.SHA256()), algorithm=hashes.SHA256(), label=None)

_TEST_CACHES = {'default': {'BACKEND': 'django.core.cache.backends.locmem.LocMemCache', 'LOCATION': 'login-crypto-tests'}}


class CredentialEncryptionTestBase(TestCase):
    key_dir = None

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.key_dir = tempfile.mkdtemp(prefix='minicrm-login-key-')
        key = rsa.generate_private_key(public_exponent=65537, key_size=2048)  # 2048 keeps the tests fast
        cls.key_path = str(Path(cls.key_dir) / 'login_private.pem')
        Path(cls.key_path).write_bytes(key.private_bytes(
            serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8, serialization.NoEncryption()
        ))
        cls.key_override = override_settings(
            LOGIN_RSA_PRIVATE_KEY_PATH=cls.key_path,
            LOGIN_NONCE_TTL=60,
            LOGIN_ALLOW_PLAINTEXT=False,
            CACHES=_TEST_CACHES,
        )
        cls.key_override.enable()

    @classmethod
    def tearDownClass(cls):
        cls.key_override.disable()
        login_crypto.reset_key_cache()
        shutil.rmtree(cls.key_dir, ignore_errors=True)
        super().tearDownClass()

    def setUp(self):
        cache.clear()  # nonces and throttle counters
        login_crypto.reset_key_cache()
        self.client = APIClient()
        self.password = 'Str0ng!Passw0rd#2026'
        self.user = User.objects.create_user(
            username='crypto_user', email='crypto_user@example.com', password=self.password, role='SALES'
        )

    def fetch_key(self):
        res = self.client.get(PUBLIC_KEY_URL)
        self.assertEqual(res.status_code, 200)
        self.assertEqual(res['Cache-Control'], 'no-store')
        return res.json()

    def encrypt(self, fields, *, nonce=None, kid=None):
        """Build {"enc", "kid"} the way the web and mobile clients do."""
        info = self.fetch_key()
        public_key = serialization.load_pem_public_key(info['public_key'].encode('ascii'))
        plaintext = json.dumps({'nonce': nonce or info['nonce'], 'fields': fields}).encode('utf-8')
        return {
            'enc': base64.b64encode(public_key.encrypt(plaintext, OAEP)).decode('ascii'),
            'kid': kid or info['kid'],
        }


class PublicKeyEndpointTests(CredentialEncryptionTestBase):
    def test_returns_key_kid_and_nonce(self):
        info = self.fetch_key()
        self.assertIn('BEGIN PUBLIC KEY', info['public_key'])
        self.assertEqual(len(info['kid']), 16)
        self.assertGreaterEqual(len(info['nonce']), 43)  # 32 random bytes, base64url

    def test_missing_key_returns_503(self):
        with override_settings(LOGIN_RSA_PRIVATE_KEY_PATH=None):
            login_crypto.reset_key_cache()
            self.assertEqual(self.client.get(PUBLIC_KEY_URL).status_code, 503)
        with override_settings(LOGIN_RSA_PRIVATE_KEY_PATH=str(Path(self.key_dir) / 'missing.pem')):
            login_crypto.reset_key_cache()
            self.assertEqual(self.client.get(PUBLIC_KEY_URL).status_code, 503)


class EncryptedLoginTests(CredentialEncryptionTestBase):
    def test_encrypted_login_succeeds(self):
        payload = self.encrypt({'username': 'crypto_user', 'password': self.password})
        res = self.client.post(LOGIN_URL, {**payload, 'device_name': 'Test'}, format='json')
        self.assertEqual(res.status_code, 200)
        self.assertIn('token', res.json())
        self.assertNotIn(self.password, res.content.decode())

    def test_encrypted_login_with_wrong_password_fails(self):
        payload = self.encrypt({'username': 'crypto_user', 'password': 'wrong-password'})
        res = self.client.post(LOGIN_URL, payload, format='json')
        self.assertEqual(res.status_code, 400)
        self.assertEqual(res.json()['error'], 'Invalid Credentials')

    def test_reused_nonce_is_rejected(self):
        payload = self.encrypt({'username': 'crypto_user', 'password': self.password})
        self.assertEqual(self.client.post(LOGIN_URL, payload, format='json').status_code, 200)
        replay = self.client.post(LOGIN_URL, payload, format='json')
        self.assertEqual(replay.status_code, 400)
        self.assertNotIn('token', replay.json())

    def test_unknown_nonce_is_rejected(self):
        payload = self.encrypt({'username': 'crypto_user', 'password': self.password}, nonce='x' * 43)
        self.assertEqual(self.client.post(LOGIN_URL, payload, format='json').status_code, 400)

    def test_expired_nonce_is_rejected(self):
        payload = self.encrypt({'username': 'crypto_user', 'password': self.password})
        later = time.time() + 61
        with mock.patch('users.login_crypto.time.time', return_value=later):
            res = self.client.post(LOGIN_URL, payload, format='json')
        self.assertEqual(res.status_code, 400)

    def test_wrong_kid_is_rejected(self):
        payload = self.encrypt({'username': 'crypto_user', 'password': self.password}, kid='0' * 16)
        self.assertEqual(self.client.post(LOGIN_URL, payload, format='json').status_code, 400)

    def test_tampered_ciphertext_is_rejected(self):
        payload = self.encrypt({'username': 'crypto_user', 'password': self.password})
        raw = bytearray(base64.b64decode(payload['enc']))
        raw[10] ^= 0x01
        payload['enc'] = base64.b64encode(bytes(raw)).decode('ascii')
        self.assertEqual(self.client.post(LOGIN_URL, payload, format='json').status_code, 400)

    def test_garbage_ciphertext_is_rejected(self):
        info = self.fetch_key()
        payload = {'enc': 'not base64 !!', 'kid': info['kid']}
        self.assertEqual(self.client.post(LOGIN_URL, payload, format='json').status_code, 400)

    def test_plaintext_login_rejected_by_default(self):
        res = self.client.post(LOGIN_URL, {'username': 'crypto_user', 'password': self.password}, format='json')
        self.assertEqual(res.status_code, 400)
        self.assertNotIn('token', res.json())

    def test_plaintext_login_accepted_when_allowed(self):
        with override_settings(LOGIN_ALLOW_PLAINTEXT=True):
            res = self.client.post(LOGIN_URL, {'username': 'crypto_user', 'password': self.password}, format='json')
        self.assertEqual(res.status_code, 200)
        self.assertIn('token', res.json())

    def test_plaintext_fields_next_to_enc_are_ignored(self):
        payload = self.encrypt({'username': 'crypto_user', 'password': self.password})
        payload['password'] = 'something-else'
        self.assertEqual(self.client.post(LOGIN_URL, payload, format='json').status_code, 200)


class EncryptedPasswordChangeTests(CredentialEncryptionTestBase):
    def setUp(self):
        super().setUp()
        self.token = UserAuthToken.objects.create(user=self.user)
        self.client.credentials(HTTP_AUTHORIZATION=f'Token {self.token.key}')

    def test_encrypted_change_password_works(self):
        new_password = 'An0ther!Passw0rd#2026'
        payload = self.encrypt({'old_password': self.password, 'new_password': new_password})
        res = self.client.post(CHANGE_PASSWORD_URL, payload, format='json')
        self.assertEqual(res.status_code, 200)
        self.user.refresh_from_db()
        self.assertTrue(self.user.check_password(new_password))

    def test_plaintext_change_password_rejected_by_default(self):
        res = self.client.post(
            CHANGE_PASSWORD_URL, {'old_password': self.password, 'new_password': 'An0ther!Passw0rd#2026'}, format='json'
        )
        self.assertEqual(res.status_code, 400)
        self.user.refresh_from_db()
        self.assertTrue(self.user.check_password(self.password))


class EncryptedAdminPasswordTests(CredentialEncryptionTestBase):
    """UserViewSet / TeacherViewSet / HRMS employees go through EncryptedFieldsMixin."""

    def setUp(self):
        super().setUp()
        self.admin = User.objects.create_user(
            username='crypto_admin', email='crypto_admin@example.com', password=self.password, role='SUPER_ADMIN'
        )
        self.client.credentials(HTTP_AUTHORIZATION=f'Token {UserAuthToken.objects.create(user=self.admin).key}')

    def test_admin_sets_password_encrypted(self):
        new_password = 'Res3t!Passw0rd#2026'
        payload = {'first_name': 'Changed', **self.encrypt({'password': new_password})}
        res = self.client.patch(f'/api/auth/management/users/{self.user.id}/', payload, format='json')
        self.assertEqual(res.status_code, 200, res.content)
        self.user.refresh_from_db()
        self.assertTrue(self.user.check_password(new_password))
        self.assertEqual(self.user.first_name, 'Changed')

    def test_admin_plaintext_password_rejected_by_default(self):
        res = self.client.patch(
            f'/api/auth/management/users/{self.user.id}/', {'password': 'Res3t!Passw0rd#2026'}, format='json'
        )
        self.assertEqual(res.status_code, 400)
        self.user.refresh_from_db()
        self.assertTrue(self.user.check_password(self.password))

    def test_update_without_password_needs_no_encryption(self):
        res = self.client.patch(f'/api/auth/management/users/{self.user.id}/', {'first_name': 'Plain'}, format='json')
        self.assertEqual(res.status_code, 200, res.content)
