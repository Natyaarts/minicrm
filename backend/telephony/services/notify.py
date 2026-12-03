"""
"Missed call" push to the salesperson who owns the dialled Smartflo number.

Reuses the existing Expo sender (notifications.push.send_expo_batch) and the follow-up token lookup
(crm send_task_reminders.push_tokens_for) without changing them. Sent at most once per call
(SmartfloCall.missed_push_sent_at), after the webhook's transaction commits, in a background thread so
the webhook reply to Smartflo is never delayed by Expo.

App payload: data = {type: 'SMARTFLO_MISSED', callId, leadId | null}. Android channel: 'followups'
(created by the app's useFollowupPush).
"""
import logging
import threading

from django.db import close_old_connections, transaction
from django.utils import timezone

from ..models import SmartfloCall

logger = logging.getLogger(__name__)

CHANNEL_ID = 'followups'
PUSH_TYPE = 'SMARTFLO_MISSED'


def _dispatch(fn, *args):
    """Run fn in a daemon thread (patched to run inline in tests)."""
    def runner():
        try:
            fn(*args)
        finally:
            close_old_connections()
    threading.Thread(target=runner, daemon=True).start()


def caller_label(call):
    if call.lead_id and call.lead:
        name = f"{call.lead.first_name or ''} {call.lead.last_name or ''}".strip()
        if name:
            return name
    return call.customer_number_e164 or 'an unknown number'


def queue_missed_call_push(call):
    """Call inside the webhook transaction, with the SmartfloCall row locked."""
    if call.direction != SmartfloCall.DIRECTION_INBOUND or call.status != SmartfloCall.MISSED:
        return False
    if call.missed_push_sent_at or not call.interaction_id or not call.agent_id:
        return False
    call.missed_push_sent_at = timezone.now()
    call.save(update_fields=['missed_push_sent_at', 'updated_at'])
    call_id = call.pk
    transaction.on_commit(lambda: _dispatch(send_missed_call_push, call_id))
    return True


def send_missed_call_push(call_id):
    from crm.management.commands.send_task_reminders import push_tokens_for
    from notifications.models import Notification
    from notifications.push import send_expo_batch

    call = SmartfloCall.objects.select_related('agent', 'lead').filter(pk=call_id).first()
    if call is None or call.agent is None:
        return None
    title = 'Missed call'
    body = f'Missed call from {caller_label(call)}'
    try:
        Notification.objects.create(
            user=call.agent, title=title, message=body, notification_type='INFO',
            target_url=f'/sales?student={call.lead_id}' if call.lead_id else None,
        )
    except Exception:
        logger.exception('[smartflo] could not create missed-call notification for call %s', call_id)

    data = {'type': PUSH_TYPE, 'callId': call.pk, 'leadId': call.lead_id}
    messages = [
        {'to': token, 'title': title, 'body': body, 'sound': 'default', 'channelId': CHANNEL_ID,
         'priority': 'high', 'data': data}
        for token in push_tokens_for(call.agent)
    ]
    if not messages:
        return {'sent': 0, 'errors': 0, 'skipped': 0, 'deactivated': 0}
    summary = send_expo_batch(messages)
    logger.info('[smartflo] missed-call push for call %s: %s', call_id, summary)
    return summary
