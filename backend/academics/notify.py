"""
In-app + push notifications for Academic Tasks.

Notification rows are created directly (no post_save receiver in notifications/signals.py). Pushes go through the
shared Expo batch sender after the surrounding transaction commits, using the same device-token rules as the CRM
reminders (push_tokens_for). Failures are logged and never break the request.
"""
import logging

from django.db import transaction

from notifications.models import Notification
from notifications.push import send_expo_batch

logger = logging.getLogger(__name__)

NOTIFICATION_TYPE = 'TASK'


def task_url(task):
    return f"/academic-tasks/{task.pk}"


def display_name(user):
    if user is None:
        return 'Someone'
    full = f"{user.first_name or ''} {user.last_name or ''}".strip()
    return full or user.username


def _push_tokens_for(user):
    # Imported lazily: same token rules as the CRM reminders (DeviceToken, legacy expo_push_token fallback)
    from crm.management.commands.send_task_reminders import push_tokens_for
    return push_tokens_for(user)


def build_push_messages(task, tokens, title, body, kind):
    data = {'type': 'ACADEMIC_TASK', 'kind': kind, 'taskId': task.pk, 'url': task_url(task)}
    return [
        {'to': token, 'title': title, 'body': body, 'sound': 'default', 'priority': 'high', 'data': data}
        for token in tokens
    ]


def send_pushes(messages):
    if not messages:
        return {'sent': 0, 'errors': 0, 'skipped': 0, 'deactivated': 0}
    try:
        return send_expo_batch(messages)
    except Exception:  # send_expo_batch never raises, but a push must never break a request
        logger.exception('Academic task push failed')
        return {'sent': 0, 'errors': len(messages), 'skipped': 0, 'deactivated': 0}


def notify_users(users, task, title, body, kind, actor=None):
    """
    Notification row per recipient (skipping None, inactive users and the actor), then one push batch after commit.
    """
    recipients, seen = [], set()
    for user in users:
        if user is None or not user.is_active or user.pk in seen:
            continue
        if actor is not None and user.pk == actor.pk:
            continue
        seen.add(user.pk)
        recipients.append(user)
    if not recipients:
        return []

    for user in recipients:
        Notification.objects.create(
            user=user, title=title, message=body,
            notification_type=NOTIFICATION_TYPE, target_url=task_url(task),
        )

    def _push():
        messages = []
        for user in recipients:
            try:
                messages.extend(build_push_messages(task, _push_tokens_for(user), title, body, kind))
            except Exception:
                logger.exception('Academic task push token lookup failed for user %s', user.pk)
        send_pushes(messages)

    transaction.on_commit(_push)
    return recipients


def notify_assigned(task, actor, reassigned=False):
    title = 'Academic task reassigned to you' if reassigned else 'New academic task'
    body = f"{task.title} (from {display_name(actor)})"
    return notify_users([task.assigned_to], task, title, body, 'assigned', actor=actor)


def notify_done(task, actor):
    body = f"{display_name(actor)} completed: {task.title}"
    return notify_users([task.assigned_by], task, 'Academic task completed', body, 'done', actor=actor)


def notify_comment(task, actor, content):
    """The other party: assignee and creator, minus the author (a manager commenting reaches both)."""
    snippet = content if len(content) <= 120 else content[:117] + '...'
    body = f"{display_name(actor)} on \"{task.title}\": {snippet}"
    return notify_users([task.assigned_to, task.assigned_by], task, 'New comment on academic task', body,
                        'comment', actor=actor)
