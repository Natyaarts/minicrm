"""
Signed user claims (RS256 JWT) for FRONTEND INTEGRITY ONLY.

/api/auth/me/ and /api/auth/login/ return `user_claims` next to the plain user fields. The web and
mobile apps verify the signature with an embedded public key and build the user's role, permissions,
sales_section, is_manager and id only from the verified claims, so editing the response (e.g. with a
proxy) or the stored copy cannot make admin menus appear.

The backend NEVER reads these claims back and never uses them to grant access: every request is still
authorised from the user loaded from the database through the auth token.

Key
  USER_CLAIMS_PRIVATE_KEY = base64 of the private key PEM, on one line (see the rollout notes). It is
  a different key from the login-encryption key (LOGIN_RSA_PRIVATE_KEY_PATH).
  If it is missing or unreadable, an error is logged and `user_claims` is omitted from responses.
  USER_CLAIMS_KID (optional) = the JWT header kid. Default: the key fingerprint (production). Local
  development sets e.g. "dev-1" so the clients' dev-only key entry is easy to tell apart.

Implemented with `cryptography` only (no PyJWT).
"""
import base64
import binascii
import hashlib
import json
import logging
import re
import time
from functools import lru_cache

from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import padding, rsa
from django.conf import settings

logger = logging.getLogger(__name__)

MIN_KEY_BITS = 2048
CLAIMS_TTL_SECONDS = 12 * 60 * 60  # carried in `exp` for future use; the clients do not enforce it
RESPONSE_FIELD = 'user_claims'
CLAIM_FIELDS = ('id', 'role', 'sales_section', 'permissions', 'is_manager')
_KID_RE = re.compile(r'^[A-Za-z0-9._-]{1,64}$')


class UserClaimsKeyError(Exception):
    """The signing key is not configured or cannot be loaded. The message never contains key material."""


def _b64url(data):
    return base64.urlsafe_b64encode(data).rstrip(b'=').decode('ascii')


def _json_bytes(value):
    return json.dumps(value, separators=(',', ':'), sort_keys=True, ensure_ascii=True).encode('ascii')


def kid_for_public_key(public_key):
    """Key id: first 16 hex chars of SHA-256 over the DER SubjectPublicKeyInfo (same scheme as login_crypto)."""
    der = public_key.public_bytes(serialization.Encoding.DER, serialization.PublicFormat.SubjectPublicKeyInfo)
    return hashlib.sha256(der).hexdigest()[:16]


@lru_cache(maxsize=2)
def _load_key(encoded):
    """Decode USER_CLAIMS_PRIVATE_KEY once per value. Exceptions are not cached."""
    try:
        pem = base64.b64decode(''.join(encoded.split()), validate=True)
    except (binascii.Error, ValueError):
        raise UserClaimsKeyError('USER_CLAIMS_PRIVATE_KEY is not valid base64') from None
    try:
        private_key = serialization.load_pem_private_key(pem, password=None)
    except Exception:
        # "from None": the original exception could quote parts of the key.
        raise UserClaimsKeyError('USER_CLAIMS_PRIVATE_KEY is not an unencrypted PEM private key') from None
    if not isinstance(private_key, rsa.RSAPrivateKey) or private_key.key_size < MIN_KEY_BITS:
        raise UserClaimsKeyError('USER_CLAIMS_PRIVATE_KEY must be an RSA key of at least %d bits' % MIN_KEY_BITS)
    public_key = private_key.public_key()
    public_pem = public_key.public_bytes(
        serialization.Encoding.PEM, serialization.PublicFormat.SubjectPublicKeyInfo
    ).decode('ascii')
    return private_key, kid_for_public_key(public_key), public_pem


def load_signing_key():
    """Return (private_key, kid, public_pem). Raises UserClaimsKeyError."""
    encoded = getattr(settings, 'USER_CLAIMS_PRIVATE_KEY', '') or ''
    if not encoded.strip():
        raise UserClaimsKeyError('USER_CLAIMS_PRIVATE_KEY is not set')
    private_key, fingerprint_kid, public_pem = _load_key(encoded.strip())
    kid = (getattr(settings, 'USER_CLAIMS_KID', '') or '').strip() or fingerprint_kid
    if not _KID_RE.match(kid):
        raise UserClaimsKeyError('USER_CLAIMS_KID may only contain letters, digits, ".", "_" and "-" (max 64)')
    return private_key, kid, public_pem


def reset_key_cache():
    """Forget the loaded key (tests, or after changing the setting without a restart)."""
    _load_key.cache_clear()
    _last_logged_error.clear()


def build_claims(user_data, now=None):
    """Claims from the serialized user (UserSerializer.data), so they always equal the plain fields."""
    issued_at = int(now if now is not None else time.time())
    claims = {name: user_data.get(name) for name in CLAIM_FIELDS}
    claims['iat'] = issued_at
    claims['exp'] = issued_at + CLAIMS_TTL_SECONDS
    return claims


def sign_claims(claims):
    """Return the compact RS256 JWT for `claims`. Raises UserClaimsKeyError."""
    private_key, kid, _public_pem = load_signing_key()
    header = {'alg': 'RS256', 'typ': 'JWT', 'kid': kid}
    signing_input = _b64url(_json_bytes(header)) + '.' + _b64url(_json_bytes(claims))
    signature = private_key.sign(signing_input.encode('ascii'), padding.PKCS1v15(), hashes.SHA256())
    return signing_input + '.' + _b64url(signature)


# Log a missing/broken key once per distinct problem per process, not on every request.
_last_logged_error = set()


def signed_user_claims(user_data):
    """
    The `user_claims` value for a response, or None when the key is unavailable (the error is logged
    and the caller omits the field, so older and newer clients still receive the plain fields).
    """
    try:
        return sign_claims(build_claims(user_data))
    except UserClaimsKeyError as exc:
        message = str(exc)
        if message not in _last_logged_error:
            _last_logged_error.add(message)
            logger.error('Signed user claims are disabled: %s. Responses omit "%s".', message, RESPONSE_FIELD)
        return None


def add_user_claims(payload, user_data):
    """Add `user_claims` to a response dict in place when the key is available; return the dict."""
    token = signed_user_claims(user_data)
    if token:
        payload[RESPONSE_FIELD] = token
    return payload
