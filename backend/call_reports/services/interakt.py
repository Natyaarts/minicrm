"""
Interakt template send (https://www.interakt.shop/resource-center/how-to-send-whatsapp-templates-using-apis-webhooks/):

    POST https://api.interakt.ai/v1/public/message/
    Authorization: Basic <INTERAKT_API_KEY>        (the key exactly as shown in Developer Settings; not re-encoded)
    {"countryCode": "+91", "phoneNumber": "<10 digits>", "type": "Template", "callbackData": "<send-log id>",
     "template": {"name": <code name>, "languageCode": "en", "bodyValues": [16 values]}}     (text only: no header)
    -> 201 {"result": true, "message": "...", "id": "<message id>"}

The id means Interakt ACCEPTED (queued) the message, not that WhatsApp delivered it.

Outcome rules (a retry must never send the report twice):
- InteraktRejected (retryable): HTTP 4xx (400 bad request, 401 key, 429 rate limit, ...), or no connection could be
  made at all (DNS failure, connection refused): Interakt certainly did not queue it.
- InteraktOutcomeUnknown (never retried automatically): any timeout, HTTP 5xx, a dropped connection after the
  request was sent, or a success status without {"result": true, "id": ...}.
The API key is removed from every error text (redact).
"""
import requests

CONNECT_TIMEOUT = 10
READ_TIMEOUT = 30


class InteraktError(Exception):
    retryable = True

    def __init__(self, message):
        super().__init__(message)
        self.message = message


class InteraktRejected(InteraktError):
    retryable = True


class InteraktOutcomeUnknown(InteraktError):
    retryable = False


def redact(text, cfg, extra=()):
    """Removes the Interakt key (and any extra values) from text."""
    text = str(text or '')
    for value in (*cfg.secrets, *extra):
        if value:
            text = text.replace(value, '***')
    return text[:1000]


def split_indian_number(e164):
    """'+919876543210' -> ('+91', '9876543210'). Recipients are checked to be +91 mobiles in conf.py."""
    if not (e164.startswith('+91') and len(e164) == 13 and e164[3:].isdigit()):
        raise InteraktRejected('Only Indian (+91) mobile numbers are supported.')
    return '+91', e164[3:]


def message_body(cfg, to_e164, params, callback_data):
    country_code, phone_number = split_indian_number(to_e164)
    return {
        'countryCode': country_code,
        'phoneNumber': phone_number,
        'type': 'Template',
        'callbackData': str(callback_data)[:512],
        'template': {
            'name': cfg.template_name,
            'languageCode': cfg.template_lang,
            # WhatsApp refuses newlines, tabs and long runs of spaces in template variables
            'bodyValues': [' '.join(str(p).split()) for p in params],
        },
    }


def _not_connected(exc):
    """No TCP connection was made (so nothing reached Interakt). Timeouts are NOT included: they count as unknown."""
    if isinstance(exc, requests.exceptions.Timeout):
        return False
    text = repr(exc)
    return isinstance(exc, requests.exceptions.ConnectionError) and any(
        marker in text for marker in ('NewConnectionError', 'NameResolutionError', 'Failed to resolve'))


def _reply(resp):
    try:
        data = resp.json()
    except ValueError:
        return {}
    return data if isinstance(data, dict) else {}


def send_template(cfg, to_e164, params, callback_data):
    """Interakt's message id. Raises InteraktRejected or InteraktOutcomeUnknown (messages already redacted)."""
    hide = ()
    if not cfg.interakt_api_key:
        raise InteraktRejected('INTERAKT_API_KEY is not set.')
    body = message_body(cfg, to_e164, params, callback_data)
    try:
        resp = requests.post(cfg.interakt_api_url, json=body, timeout=(CONNECT_TIMEOUT, READ_TIMEOUT),
                             headers={'Authorization': f'Basic {cfg.interakt_api_key}',
                                      'Content-Type': 'application/json'})
    except requests.RequestException as exc:
        text = redact(f'{type(exc).__name__}: {exc}', cfg, hide)
        if _not_connected(exc):
            raise InteraktRejected(f'Could not connect to Interakt: {text}')
        raise InteraktOutcomeUnknown(f'No answer from Interakt after sending: {text}')

    data = _reply(resp)
    detail = redact(data.get('message') or '', cfg, hide)
    if 400 <= resp.status_code < 500:
        retry_after = resp.headers.get('Retry-After') if hasattr(resp, 'headers') else None
        extra = f' (retry after {retry_after}s)' if resp.status_code == 429 and retry_after else ''
        raise InteraktRejected(f'Interakt rejected the message: HTTP {resp.status_code}{extra}: {detail}'.rstrip(': '))
    if resp.status_code >= 500:
        raise InteraktOutcomeUnknown(f'Interakt answered HTTP {resp.status_code}: {detail}'.rstrip(': '))
    message_id = data.get('id')
    if data.get('result') is True and message_id:
        return str(message_id)[:128]
    raise InteraktOutcomeUnknown(f'Interakt answered HTTP {resp.status_code} without an accepted message id: '
                                 f'{detail}'.rstrip(': '))
