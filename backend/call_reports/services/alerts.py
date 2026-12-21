"""
Alerts of the daily call report: an in-app Notification (bell) plus an Expo push, sent ONLY to the active CRM users
named in CALL_REPORT_ALERT_USERNAMES. Not to every SUPER_ADMIN: the CEO who receives the report is a SUPER_ADMIN
and must not get technical alerts. Empty, or no active user matching: nobody is alerted and an error is logged;
there is never a fallback to the superadmins, and the report itself is still sent.

The setting is read here on its own (not through conf.load), so a bad value in any other CALL_REPORT_* setting
can still be reported to these users.

The same alert (title + message) is sent at most once per user per 12 hours, so a problem that repeats on every
5-minute run does not flood them. Never raises: an alert failure must not stop the report.
"""
import datetime
import logging

from django.conf import settings
from django.contrib.auth import get_user_model
from django.utils import timezone

logger = logging.getLogger(__name__)

TITLE_PREFIX = 'Daily call report'
DEDUPE_WINDOW = datetime.timedelta(hours=12)
SETTING = 'CALL_REPORT_ALERT_USERNAMES'


def alert_usernames():
    """CALL_REPORT_ALERT_USERNAMES -> list of usernames (comma separated; spaces trimmed; order kept; no repeats)."""
    names = []
    for part in str(getattr(settings, SETTING, '') or '').replace(';', ',').split(','):
        part = part.strip()
        if part and part not in names:
            names.append(part)
    return names


def resolve_alert_users():
    """(active users to alert, configured usernames that match no active user)."""
    names = alert_usernames()
    users = list(get_user_model().objects.filter(username__in=names, is_active=True).order_by('username'))
    found = {u.username for u in users}
    return users, [n for n in names if n not in found]


def notify_admins(title, message, level='ERROR'):
    """Alert the CALL_REPORT_ALERT_USERNAMES users. Returns the number notified (0 when already told, or when
    nobody is configured / matches: then an error is logged instead)."""
    title = f'{TITLE_PREFIX}: {title}'[:255]
    try:
        from crm.management.commands.send_task_reminders import push_tokens_for
        from notifications.models import Notification
        from notifications.push import send_expo_batch

        users, unmatched = resolve_alert_users()
        if unmatched:
            logger.error('[call_report] %s: no active CRM user named %s', SETTING, ', '.join(unmatched))
        if not users:
            logger.error('[call_report] alert NOT delivered to anyone: %s is %s. Alert was: %s - %s', SETTING,
                         'empty' if not alert_usernames() else 'set but matches no active user', title, message)
            return 0
        since = timezone.now() - DEDUPE_WINDOW
        notified, messages = 0, []
        for user in users:
            if Notification.objects.filter(user=user, title=title, message=message, created_at__gte=since).exists():
                continue
            Notification.objects.create(user=user, title=title, message=message, notification_type=level)
            notified += 1
            messages.extend({'to': token, 'title': title, 'body': message[:180], 'sound': 'default',
                             'priority': 'high', 'data': {'type': 'DAILY_CALL_REPORT'}}
                            for token in push_tokens_for(user))
        if messages:
            send_expo_batch(messages)
        logger.warning('[call_report] alert (%d notified): %s - %s', notified, title, message)
        return notified
    except Exception:  # never let an alert problem stop the report
        logger.exception('[call_report] could not send alert: %s', title)
        return 0
