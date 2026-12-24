"""
Which HTTP request (if any) is running right now, so a Student post_save can tell a staff conversion from a Wise
sync, a script, a timer or an anonymous request - without adding middleware or touching the views that convert.

Filled from Django's request_started signal (WSGI environ or ASGI scope) and cleared on request_finished. A
background thread or a management command has no request context, so the workflow never starts automatically
there. The user is resolved lazily from the same credentials the API accepts (DRF token / Django session).
"""
import contextvars
import logging

logger = logging.getLogger(__name__)

_current = contextvars.ContextVar('enrollment_request_context', default=None)

# Requests under these paths never start the workflow automatically (Wise LMS sync lives here)
NO_AUTO_START_PATH_PREFIXES = ('/api/integrations/',)


def _from_environ(environ):
    return {
        'path': environ.get('PATH_INFO') or '',
        'authorization': environ.get('HTTP_AUTHORIZATION') or '',
        'cookie': environ.get('HTTP_COOKIE') or '',
    }


def _from_scope(scope):
    headers = {k.decode('latin-1').lower(): v.decode('latin-1') for k, v in (scope.get('headers') or [])}
    return {
        'path': scope.get('path') or '',
        'authorization': headers.get('authorization', ''),
        'cookie': headers.get('cookie', ''),
    }


def on_request_started(sender, environ=None, scope=None, **kwargs):
    try:
        if environ is not None:
            ctx = _from_environ(environ)
        elif scope is not None:
            ctx = _from_scope(scope)
        else:
            ctx = {'path': '', 'authorization': '', 'cookie': ''}
        ctx['cache'] = {}
        _current.set(ctx)
    except Exception:  # never break a request
        logger.exception('enrollment: could not record request context')
        _current.set(None)


def on_request_finished(sender, **kwargs):
    _current.set(None)


def snapshot():
    """The current request context (a dict shared for the whole request), or None outside a request."""
    return _current.get()


def auto_start_allowed_for_path(ctx):
    path = (ctx or {}).get('path') or ''
    return not any(path.startswith(prefix) for prefix in NO_AUTO_START_PATH_PREFIXES)


class _Request:
    """The few attributes the real auth code reads from a request."""
    def __init__(self, authorization='', session=None):
        self.META = {'HTTP_AUTHORIZATION': authorization} if authorization else {}
        self.session = session


def _user_from_token(authorization):
    """
    Exactly the API's token login: ExpiringTokenAuthentication's own header parsing (keyword 'Token' only) and
    credential check (revoked, inactive, expiry). Returns (header_used, user). When the header is a Token header
    the API never falls back to the session, even if the token is refused, so neither do we.
    """
    from rest_framework.exceptions import AuthenticationFailed
    from users.authentication import ExpiringTokenAuthentication
    try:
        result = ExpiringTokenAuthentication().authenticate(_Request(authorization=authorization))
    except AuthenticationFailed:
        return True, None
    if result is None:  # not a Token header (e.g. Bearer): the API ignores it and tries the session
        return False, None
    return True, result[0]


def _user_from_session(cookie):
    """Exactly Django's session login: django.contrib.auth.get_user (backend and password-hash check)."""
    from http.cookies import SimpleCookie
    from importlib import import_module
    from django.conf import settings
    from django.contrib.auth import get_user

    jar = SimpleCookie()
    jar.load(cookie)
    morsel = jar.get(settings.SESSION_COOKIE_NAME)
    if not morsel or not morsel.value:
        return None
    store = import_module(settings.SESSION_ENGINE).SessionStore(session_key=morsel.value)
    user = get_user(_Request(session=store))
    return user if getattr(user, 'is_authenticated', False) else None


def resolve_user(ctx):
    """The logged-in user of the request context, or None (anonymous, invalid credentials, no request)."""
    if not ctx:
        return None
    cache = ctx.setdefault('cache', {})
    if 'user' in cache:
        return cache['user']
    user = None
    try:
        token_header_used = False
        if ctx.get('authorization'):
            token_header_used, user = _user_from_token(ctx['authorization'])
        if user is None and not token_header_used and ctx.get('cookie'):
            user = _user_from_session(ctx['cookie'])
    except Exception:
        logger.exception('enrollment: could not resolve the request user')
        user = None
    if user is not None and not user.is_active:
        user = None
    cache['user'] = user
    return user


def set_test_context(path='/api/students/', user=None):
    """Tests only: pretend a request by `user` is running (force_authenticate sends no credentials)."""
    ctx = {'path': path, 'authorization': '', 'cookie': '', 'cache': {'user': user}}
    return _current.set(ctx)


def reset_test_context(token):
    _current.reset(token)
