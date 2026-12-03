"""
Smartflo call recordings: download into our storage and serve them through
GET /api/telephony/calls/<id>/recording/.

Access to that URL (views.CallRecordingView):
- a signed link: LeadInteraction.recording_url holds an absolute URL with ?sig=<HMAC of the call id>, so
  the existing players (web <audio src>, Expo Audio.Sound) work unchanged - they send no auth header and
  the web app has no session login. Like the existing /api/media/ call recordings this is link-based access,
  but the link cannot be guessed from the call id;
- or a signed-in user who may see the call: its salesperson, anyone who can see its lead, or an admin.

Smartflo's own recording_url carries a token whose lifetime is not documented, so recordings are copied
into our storage by the CDR sync job (or on first play).
"""
import logging
import mimetypes
import os
from urllib.parse import urlparse

import requests
from django.conf import settings
from django.core.files.base import ContentFile
from django.core.signing import Signer
from django.utils.crypto import constant_time_compare

logger = logging.getLogger(__name__)

SALT = 'telephony.smartflo.recording'
MAX_BYTES = 50 * 1024 * 1024
EXTENSIONS = {
    'audio/mpeg': '.mp3', 'audio/mp3': '.mp3', 'audio/wav': '.wav', 'audio/x-wav': '.wav', 'audio/wave': '.wav',
    'audio/mp4': '.m4a', 'audio/x-m4a': '.m4a', 'audio/aac': '.aac', 'audio/ogg': '.ogg', 'audio/webm': '.webm',
}
AUDIO_EXTENSIONS = set(EXTENSIONS.values()) | {'.amr', '.gsm'}


def signature(call_id):
    return Signer(salt=SALT).signature(str(call_id))


def valid_signature(call_id, sig):
    return bool(sig) and constant_time_compare(str(sig), signature(call_id))


def proxy_url(call):
    base = (getattr(settings, 'SMARTFLO_PUBLIC_BASE_URL', '') or '').rstrip('/')
    return f'{base}/api/telephony/calls/{call.pk}/recording/?sig={signature(call.pk)}'


def has_recording(call):
    return bool(call.recording_file) or bool(call.recording_url_raw)


def _extension(content_type, url):
    ct = (content_type or '').split(';')[0].strip().lower()
    if ct in EXTENSIONS:
        return EXTENSIONS[ct]
    ext = os.path.splitext(urlparse(url).path)[1].lower()
    if ext in AUDIO_EXTENSIONS:
        return ext
    return '.mp3'


def _fetch(url, headers=None):
    timeout = float(getattr(settings, 'SMARTFLO_REQUEST_TIMEOUT', 15) or 15) * 2
    return requests.get(url, headers=headers or {}, timeout=timeout, stream=True)


def download_recording(call):
    """Copy Smartflo's recording into call.recording_file. Returns True on success; never raises."""
    if call.recording_file or not call.recording_url_raw:
        return bool(call.recording_file)
    url = call.recording_url_raw
    try:
        resp = _fetch(url)
        if resp.status_code in (401, 403):
            # The documented URL carries its own token; fall back to the API token just in case
            from .client import _auth_header_value, get_token
            resp.close()
            resp = _fetch(url, headers={'Authorization': _auth_header_value(get_token())})
        if resp.status_code != 200:
            logger.warning('[smartflo] recording download for call %s failed: HTTP %s', call.pk, resp.status_code)
            return False
        chunks, size = [], 0
        for chunk in resp.iter_content(64 * 1024):
            size += len(chunk)
            if size > MAX_BYTES:
                logger.warning('[smartflo] recording for call %s is larger than %s bytes; skipped', call.pk, MAX_BYTES)
                return False
            chunks.append(chunk)
        data = b''.join(chunks)
        content_type = resp.headers.get('Content-Type', '')
        if not data or content_type.lower().startswith(('text/', 'application/json')):
            logger.warning('[smartflo] recording for call %s is not audio (%s, %d bytes)', call.pk, content_type, len(data))
            return False
        call.recording_file.save(f'smartflo_{call.pk}{_extension(content_type, url)}', ContentFile(data), save=False)
        call.save(update_fields=['recording_file', 'updated_at'])
        return True
    except Exception as exc:  # network errors, storage errors
        logger.warning('[smartflo] recording download for call %s failed: %s', call.pk, exc)
        return False


def content_type_for(call):
    guessed, _ = mimetypes.guess_type(call.recording_file.name or '')
    return guessed or 'audio/mpeg'
