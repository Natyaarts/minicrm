"""
Webhook request checks. Smartflo documents no webhook signature; it does support custom headers on a
webhook, so a shared secret is sent in SMARTFLO_WEBHOOK_SECRET_HEADER (default 'X-Smartflo-Secret').
Fails closed: with no secret configured every webhook is rejected.
Optional SMARTFLO_ALLOWED_IPS (comma separated); Smartflo does not publish its source IPs, so it is off by default.
"""
import hmac

from django.conf import settings
from rest_framework.throttling import BaseThrottle

DEFAULT_SECRET_HEADER = 'X-Smartflo-Secret'


def client_ip(request):
    # Same proxy handling as DRF throttling (REST_FRAMEWORK['NUM_PROXIES'])
    return BaseThrottle().get_ident(request) or ''


def allowed_ips():
    raw = getattr(settings, 'SMARTFLO_ALLOWED_IPS', '') or ''
    if isinstance(raw, (list, tuple)):
        return [str(ip).strip() for ip in raw if str(ip).strip()]
    return [ip.strip() for ip in str(raw).split(',') if ip.strip()]


def check_webhook_request(request):
    """Returns (ok, reason)."""
    secret = getattr(settings, 'SMARTFLO_WEBHOOK_SECRET', '') or ''
    if not secret:
        return False, 'webhook secret not configured'
    header = getattr(settings, 'SMARTFLO_WEBHOOK_SECRET_HEADER', '') or DEFAULT_SECRET_HEADER
    supplied = request.headers.get(header, '') or ''
    if not supplied or not hmac.compare_digest(str(supplied), str(secret)):
        return False, 'bad or missing secret'
    ips = allowed_ips()
    if ips and client_ip(request) not in ips:
        return False, f'ip {client_ip(request)} not allowed'
    return True, ''
