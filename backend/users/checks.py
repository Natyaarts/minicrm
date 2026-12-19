"""Startup system checks for the users app."""
from django.core.checks import Warning, register


@register()
def user_claims_key_check(app_configs, **kwargs):
    """Warn when USER_CLAIMS_PRIVATE_KEY is missing or unreadable (responses then omit user_claims)."""
    from . import user_claims

    try:
        private_key, _kid, _pem = user_claims.load_signing_key()
    except user_claims.UserClaimsKeyError as exc:
        return [Warning(
            'Signed user claims are disabled: %s.' % exc,
            hint=(
                'Set USER_CLAIMS_PRIVATE_KEY in the backend .env to the single-line base64 of the claims '
                'private key PEM. Web and mobile builds that verify user_claims log every user out '
                'against a backend without it.'
            ),
            id='users.W001',
        )]

    # The claims key must not be the login-encryption key (compared by fingerprint, not by kid).
    fingerprint = user_claims.kid_for_public_key(private_key.public_key())
    try:
        from .login_crypto import public_key_info
        _login_pem, login_kid = public_key_info()
    except Exception:
        return []
    if login_kid == fingerprint:
        return [Warning(
            'USER_CLAIMS_PRIVATE_KEY is the same key as LOGIN_RSA_PRIVATE_KEY_PATH.',
            hint='Generate a separate RSA key pair for user claims.',
            id='users.W002',
        )]
    return []
