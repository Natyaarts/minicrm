"""
RSA-OAEP encryption for passwords and other credentials sent by the web and mobile clients.

Flow
  1. Client: GET /api/auth/public-key/  ->  {"public_key": <PEM>, "kid": <key id>, "nonce": <one-time value>}
  2. Client encrypts  {"nonce": <nonce>, "fields": {"password": "...", ...}}  with RSA-OAEP
     (SHA-256 hash, MGF1-SHA-256, no label) and sends  {"enc": <base64 ciphertext>, "kid": <key id>}
     next to the request's other, non-sensitive JSON fields.
  3. Server: decrypt_payload() checks the kid, decrypts, and burns the nonce (single use, TTL
     LOGIN_NONCE_TTL seconds), so a captured request cannot be replayed.

Never log or echo the request body, the ciphertext or the decrypted values in this module.
"""
import base64
import hashlib
import hmac
import json
import logging
import re
import secrets
import time
from functools import lru_cache

from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import padding, rsa
from django.conf import settings
from django.core.cache import cache
from django.http import QueryDict
from rest_framework import status
from rest_framework.exceptions import APIException

logger = logging.getLogger(__name__)

NONCE_PREFIX = 'login_nonce:'
ENC_FIELD = 'enc'
KID_FIELD = 'kid'
MIN_KEY_BITS = 2048
_NONCE_RE = re.compile(r'^[A-Za-z0-9_-]{32,128}$')
_MAX_ENC_LENGTH = 4096  # base64 of a 4096-bit ciphertext is 684 chars; anything far larger is junk

_OAEP = padding.OAEP(
    mgf=padding.MGF1(algorithm=hashes.SHA256()),
    algorithm=hashes.SHA256(),
    label=None,
)


class CredentialPayloadError(APIException):
    """Missing, malformed, tampered, replayed or expired encrypted payload. Always the same message."""
    status_code = status.HTTP_400_BAD_REQUEST
    default_detail = 'Invalid or expired request. Please try again.'
    default_code = 'invalid_credentials_payload'


class LoginKeyUnavailable(APIException):
    """The server's private key is not configured or cannot be read."""
    status_code = status.HTTP_503_SERVICE_UNAVAILABLE
    default_detail = 'Secure sign-in is temporarily unavailable. Please try again later.'
    default_code = 'login_key_unavailable'


# --------------------------------------------------------------------------- keys

@lru_cache(maxsize=4)
def _load_key_material(path):
    """Load the private key once per path. Exceptions are not cached, so a fixed file is picked up."""
    with open(path, 'rb') as f:
        private_key = serialization.load_pem_private_key(f.read(), password=None)
    if not isinstance(private_key, rsa.RSAPrivateKey) or private_key.key_size < MIN_KEY_BITS:
        raise ValueError('not an RSA key of at least %d bits' % MIN_KEY_BITS)
    public_key = private_key.public_key()
    der = public_key.public_bytes(
        serialization.Encoding.DER, serialization.PublicFormat.SubjectPublicKeyInfo
    )
    pem = public_key.public_bytes(
        serialization.Encoding.PEM, serialization.PublicFormat.SubjectPublicKeyInfo
    ).decode('ascii')
    kid = hashlib.sha256(der).hexdigest()[:16]
    return private_key, pem, kid


def _key_material():
    path = getattr(settings, 'LOGIN_RSA_PRIVATE_KEY_PATH', None)
    if not path:
        logger.error('Credential encryption is not configured: LOGIN_RSA_PRIVATE_KEY_PATH is not set.')
        raise LoginKeyUnavailable()
    try:
        return _load_key_material(str(path))
    except Exception as exc:
        # Only the exception type: the message could contain file paths or key details.
        logger.error('Credential encryption key could not be loaded (%s).', type(exc).__name__)
        raise LoginKeyUnavailable() from None


def reset_key_cache():
    """Forget loaded keys (tests, or after replacing the key file without a restart)."""
    _load_key_material.cache_clear()


def public_key_info():
    """Return (public_key_pem, kid). Raises LoginKeyUnavailable."""
    _private_key, pem, kid = _key_material()
    return pem, kid


# --------------------------------------------------------------------------- nonces

def _nonce_ttl():
    return int(getattr(settings, 'LOGIN_NONCE_TTL', 60) or 60)


def issue_nonce():
    """Create a one-time nonce (32 random bytes) that stays valid for LOGIN_NONCE_TTL seconds."""
    nonce = secrets.token_urlsafe(32)
    cache.set(NONCE_PREFIX + nonce, time.time(), timeout=_nonce_ttl())
    return nonce


def _consume_nonce(nonce):
    if not isinstance(nonce, str) or not _NONCE_RE.match(nonce):
        raise CredentialPayloadError()
    key = NONCE_PREFIX + nonce
    issued_at = cache.get(key)
    # delete() must succeed: if two requests race with the same nonce only one of them wins.
    if issued_at is None or not cache.delete(key):
        raise CredentialPayloadError()
    # Check the age as well, because some cache backends (LocMemCache) delete expired keys successfully.
    try:
        age = time.time() - float(issued_at)
    except (TypeError, ValueError):
        raise CredentialPayloadError() from None
    if age < 0 or age > _nonce_ttl():
        raise CredentialPayloadError()


# --------------------------------------------------------------------------- decryption

def has_encrypted_payload(request_data):
    value = request_data.get(ENC_FIELD) if hasattr(request_data, 'get') else None
    return value not in (None, '')


def decrypt_payload(request_data, allowed_fields=None):
    """
    Validate and decrypt {"enc": <base64>, "kid": <str>} from request_data, burn its nonce and
    return the decrypted fields as a dict of strings. If allowed_fields is given, other decrypted
    fields are dropped. Raises CredentialPayloadError (400) or LoginKeyUnavailable (503).
    """
    if not hasattr(request_data, 'get'):
        raise CredentialPayloadError()
    enc = request_data.get(ENC_FIELD)
    kid = request_data.get(KID_FIELD)
    if not isinstance(enc, str) or not enc or len(enc) > _MAX_ENC_LENGTH or not isinstance(kid, str):
        raise CredentialPayloadError()

    private_key, _pem, current_kid = _key_material()
    if not hmac.compare_digest(kid.encode('utf-8'), current_kid.encode('ascii')):
        raise CredentialPayloadError()

    try:
        plaintext = private_key.decrypt(base64.b64decode(enc, validate=True), _OAEP)
        data = json.loads(plaintext.decode('utf-8'))
        nonce = data['nonce']
        fields = data['fields']
        if not isinstance(fields, dict):
            raise ValueError
    except Exception:
        # "from None" keeps decryption/JSON details (which may quote the plaintext) out of tracebacks.
        raise CredentialPayloadError() from None

    _consume_nonce(nonce)

    result = {}
    for name, value in fields.items():
        if allowed_fields is not None and name not in allowed_fields:
            continue
        if not isinstance(value, str):
            raise CredentialPayloadError()
        result[name] = value
    return result


def extract_sensitive_fields(request_data, field_names):
    """
    Return {name: value} for the sensitive fields of a request.

    - With "enc": the fields come only from the decrypted payload; plain-text copies are ignored.
    - Without "enc": non-empty plain-text values are accepted only when LOGIN_ALLOW_PLAINTEXT is
      True; otherwise CredentialPayloadError (400) is raised.
    Fields the request doesn't contain are absent from the result.
    """
    if has_encrypted_payload(request_data):
        return decrypt_payload(request_data, allowed_fields=set(field_names))

    plain = {}
    for name in field_names:
        value = request_data.get(name) if hasattr(request_data, 'get') else None
        if value not in (None, ''):
            plain[name] = value
    if plain and not getattr(settings, 'LOGIN_ALLOW_PLAINTEXT', False):
        raise CredentialPayloadError()
    return plain


def merge_sensitive_fields(request_data, field_names):
    """
    Return a copy of request_data for a serializer: "enc"/"kid" removed and the sensitive fields
    replaced by their decrypted values (see extract_sensitive_fields). Works with dicts and with
    QueryDicts (multipart forms) without deep-copying uploaded files.
    """
    if not has_encrypted_payload(request_data):
        extract_sensitive_fields(request_data, field_names)  # enforces the plain-text policy
        return request_data

    resolved = extract_sensitive_fields(request_data, field_names)
    dropped = {ENC_FIELD, KID_FIELD, *field_names}
    if isinstance(request_data, QueryDict):
        merged = QueryDict(mutable=True)
        for key in request_data.keys():
            if key not in dropped:
                merged.setlist(key, request_data.getlist(key))
        for key, value in resolved.items():
            merged[key] = value
        return merged

    merged = {key: value for key, value in request_data.items() if key not in dropped}
    merged.update(resolved)
    return merged


class EncryptedFieldsMixin:
    """
    For DRF generic views/viewsets: before a serializer is built with request data, decrypt
    `encrypted_fields` from "enc" (or enforce the plain-text policy if there is no "enc").
    """
    encrypted_fields = ('password',)

    def get_serializer(self, *args, **kwargs):
        if kwargs.get('data') is not None and self.request.method in ('POST', 'PUT', 'PATCH'):
            kwargs['data'] = merge_sensitive_fields(kwargs['data'], self.encrypted_fields)
        return super().get_serializer(*args, **kwargs)
