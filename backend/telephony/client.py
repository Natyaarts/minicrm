"""
Tata Smartflo HTTP client (https://docs.smartflo.tatatelebusiness.com).

Verified against the docs (Dec 2026):
- POST {base}/v1/click_to_call  body: agent_number, destination_number, caller_id, async=1, custom_identifier
  success: {"success": true, "message": "...", "ref_id": "..."}; failure: {"success": false, "message": "..."}
- POST {base}/v1/auth/login body: email, password -> access_token, expires_in (seconds)
- GET  {base}/v1/call/records  params: from_date, to_date ('Y-m-d H:i:s'), page, limit
- All APIs share one account rate limit (= trunk CPS). Over it: HTTP 429.

Unclear in the docs, therefore configurable:
- Authorization header: the auth page shows 'Authorization: <token>', the click-to-call page shows
  'Authorization: Bearer <token>'. SMARTFLO_AUTH_SCHEME='Bearer' (default) or '' for the raw token.
- Number format for agent_number / destination_number / caller_id: SMARTFLO_NUMBER_FORMAT
  ('digits' = 919876543210 default, 'e164', 'national').
"""
import datetime
import logging

import requests
from django.conf import settings
from django.utils import timezone

logger = logging.getLogger(__name__)

DEFAULT_BASE_URL = 'https://api-smartflo.tatateleservices.com'


class SmartfloError(Exception):
    """kind: 'config' | 'auth' | 'rate_limit' | 'agent_blocked' | 'originate_failed' | 'network' | 'rejected'"""

    def __init__(self, kind, message, http_status=None):
        super().__init__(message)
        self.kind = kind
        self.message = message
        self.http_status = http_status


class SmartfloCallPending(Exception):
    """click_to_call: Smartflo's reply timed out after the request was sent. It usually still places the call."""


# click_to_call only: 5s to connect, 45s for Smartflo's reply (it rings the agent before it answers)
CLICK_TO_CALL_TIMEOUT = (5, 45)


def _setting(name, default=None):
    return getattr(settings, name, default)


def base_url():
    return (_setting('SMARTFLO_BASE_URL') or DEFAULT_BASE_URL).rstrip('/')


def _timeout():
    try:
        return float(_setting('SMARTFLO_REQUEST_TIMEOUT', 15) or 15)
    except (TypeError, ValueError):
        return 15.0


def _auth_header_value(token):
    scheme = (_setting('SMARTFLO_AUTH_SCHEME', 'Bearer') or '').strip()
    return f'{scheme} {token}' if scheme else token


def _login():
    email = _setting('SMARTFLO_LOGIN_EMAIL') or ''
    password = _setting('SMARTFLO_LOGIN_PASSWORD') or ''
    if not email or not password:
        raise SmartfloError('config', 'Smartflo API credentials are not configured.')
    try:
        resp = requests.post(f'{base_url()}/v1/auth/login', json={'email': email, 'password': password},
                             headers={'Accept': 'application/json', 'Content-Type': 'application/json'},
                             timeout=_timeout())
    except requests.RequestException as exc:
        raise SmartfloError('network', f'Could not reach Smartflo: {exc}')
    data = _json(resp)
    token = data.get('access_token')
    if resp.status_code != 200 or not token:
        raise SmartfloError('auth', 'Smartflo login failed. Check SMARTFLO_LOGIN_EMAIL / SMARTFLO_LOGIN_PASSWORD.',
                            resp.status_code)
    try:
        expires_in = int(data.get('expires_in') or 3600)
    except (TypeError, ValueError):
        expires_in = 3600
    from .models import SmartfloAuthToken
    # Refresh 5 minutes before Smartflo's expiry
    expires_at = timezone.now() + datetime.timedelta(seconds=max(60, expires_in - 300))
    SmartfloAuthToken.objects.all().delete()
    SmartfloAuthToken.objects.create(access_token=token, expires_at=expires_at)
    return token


def get_token(force_refresh=False):
    """Static SMARTFLO_API_TOKEN wins. Otherwise a login token cached in SmartfloAuthToken."""
    static = (_setting('SMARTFLO_API_TOKEN') or '').strip()
    if static:
        return static
    if not force_refresh:
        from .models import SmartfloAuthToken
        row = SmartfloAuthToken.objects.order_by('-updated_at').first()
        if row and row.expires_at > timezone.now():
            return row.access_token
    return _login()


def _json(resp):
    try:
        data = resp.json()
        return data if isinstance(data, dict) else {'data': data}
    except ValueError:
        return {}


def _request(method, path, *, json_body=None, params=None, timeout=None, read_timeout_pending=False):
    """One retry after a 401 when login credentials are used (token may have expired early).
    read_timeout_pending: a read timeout raises SmartfloCallPending instead of SmartfloError (never retried)."""
    can_refresh = not (_setting('SMARTFLO_API_TOKEN') or '').strip()
    for attempt in range(2):
        token = get_token(force_refresh=attempt > 0)
        headers = {'Authorization': _auth_header_value(token), 'Accept': 'application/json'}
        if json_body is not None:
            headers['Content-Type'] = 'application/json'
        try:
            resp = requests.request(method, f'{base_url()}{path}', json=json_body, params=params,
                                    headers=headers, timeout=timeout or _timeout())
        except requests.RequestException as exc:
            if read_timeout_pending and isinstance(exc, requests.exceptions.ReadTimeout):
                raise SmartfloCallPending(str(exc))
            raise SmartfloError('network', f'Could not reach Smartflo: {exc}')
        if resp.status_code == 401 and can_refresh and attempt == 0:
            continue
        return resp
    return resp


def _raise_for_response(resp, data):
    if resp.status_code == 401:
        raise SmartfloError('auth', 'Smartflo rejected the API token. Ask an admin to check the Smartflo settings.', 401)
    if resp.status_code == 429:
        raise SmartfloError('rate_limit', 'Smartflo is busy (too many requests). Please try again in a few seconds.', 429)
    message = str(data.get('message') or data.get('error') or f'HTTP {resp.status_code}')
    lowered = message.lower()
    if 'blocked' in lowered:
        raise SmartfloError('agent_blocked', 'Your Smartflo agent is blocked. Please contact your admin.', resp.status_code)
    if 'originate' in lowered:
        raise SmartfloError('originate_failed', 'Smartflo could not start the call. Please try again.', resp.status_code)
    raise SmartfloError('rejected', f'Smartflo rejected the call: {message}', resp.status_code)


def click_to_call(*, agent_number, destination_number, caller_id, custom_identifier=None, call_timeout=None):
    """Returns the Smartflo ref_id. Raises SmartfloError, or SmartfloCallPending when Smartflo's reply times out.
    The call itself is asynchronous (webhooks follow)."""
    body = {
        'agent_number': agent_number,
        'destination_number': destination_number,
        'caller_id': caller_id,
        'async': 1,
    }
    if custom_identifier:
        body['custom_identifier'] = custom_identifier
    if call_timeout:
        body['call_timeout'] = int(call_timeout)
    resp = _request('POST', '/v1/click_to_call', json_body=body,
                    timeout=CLICK_TO_CALL_TIMEOUT, read_timeout_pending=True)
    data = _json(resp)
    success = data.get('success') in (True, 'true', 'True', 1, '1')
    if resp.status_code == 200 and success:
        ref_id = data.get('ref_id')
        if not ref_id:
            logger.warning('[smartflo] click_to_call accepted without ref_id: %s', data)
        return ref_id
    _raise_for_response(resp, data)


def fetch_call_records(*, from_dt, to_dt, page=1, limit=100):
    """One page of GET /v1/call/records. Datetimes are sent in SMARTFLO_TIMEZONE as 'Y-m-d H:i:s'."""
    from zoneinfo import ZoneInfo
    tz = ZoneInfo(_setting('SMARTFLO_TIMEZONE', 'Asia/Kolkata') or 'Asia/Kolkata')
    params = {
        'from_date': from_dt.astimezone(tz).strftime('%Y-%m-%d %H:%M:%S'),
        'to_date': to_dt.astimezone(tz).strftime('%Y-%m-%d %H:%M:%S'),
        'page': page,
        'limit': limit,
    }
    resp = _request('GET', '/v1/call/records', params=params)
    data = _json(resp)
    if resp.status_code != 200:
        _raise_for_response(resp, data)
    return data
