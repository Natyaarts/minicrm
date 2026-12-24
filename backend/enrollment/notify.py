"""
In-app Notification rows + Expo push for the enrollment workflow.

Reuses notifications.push.send_expo_batch and the CRM reminders' device-token rules (push_tokens_for), both
unchanged. Rows are created directly (no receiver in notifications/signals.py fires for them); pushes are sent
after the surrounding transaction commits. Every function is safe to call: failures are logged, never raised.
Callers set the matching *_notified_at guard under a row lock first, so nobody is notified twice.
"""
import logging

from django.contrib.auth import get_user_model
from django.db import transaction

from notifications.models import Notification
from notifications.push import send_expo_batch

logger = logging.getLogger(__name__)

MENTOR_URL = '/mentor'      # the mobile app already routes this to the Mentor Module
ACADEMIC_URL = '/academic'  # ... and this to Academic Hierarchy

# Notification titles the web app recognises (served by GET /api/enrollment/workflows/me/, never hard-coded in
# the frontend). A Notification has no 'kind' field, and the stored link stays /academic so the mobile app keeps
# opening Academic Hierarchy; on web the Admin Lead's notification opens /enrollment and the hand-over one opens
# the Academic page's "Newly Enrolled" tab. Change a title here and the web app follows.
TITLE_ADMIN_LEAD = 'Mentor follow-up done'
TITLE_HANDED_OVER = 'Student handed over to Academics'


def display_name(user):
    if user is None:
        return 'Someone'
    full = f"{user.first_name or ''} {user.last_name or ''}".strip()
    return full or user.username


def student_name(student):
    return f"{student.first_name or ''} {student.last_name or ''}".strip() or student.crm_student_id


def _push_tokens_for(user):
    from crm.management.commands.send_task_reminders import push_tokens_for
    return push_tokens_for(user)


def _recipients(users, actor=None):
    result, seen = [], set()
    for user in users:
        if user is None or not user.is_active or user.pk in seen:
            continue
        if actor is not None and user.pk == actor.pk:
            continue
        seen.add(user.pk)
        result.append(user)
    return result


def send(users, title, body, target_url, notification_type, data, actor=None):
    """Notification row per recipient (skips None / inactive / the actor), one push batch after commit."""
    try:
        recipients = _recipients(users, actor)
        if not recipients:
            return []
        # Savepoint: a failed insert must not poison the caller's transaction (Postgres)
        with transaction.atomic():
            for user in recipients:
                Notification.objects.create(user=user, title=title, message=body,
                                            notification_type=notification_type, target_url=target_url)
    except Exception:
        logger.exception('enrollment: notification rows failed (%s)', title)
        return []

    push_data = dict(data, type='ENROLLMENT', url=target_url)

    def _push():
        try:
            messages = []
            for user in recipients:
                try:
                    tokens = _push_tokens_for(user)
                except Exception:
                    logger.exception('enrollment: push token lookup failed for user %s', user.pk)
                    continue
                messages.extend({'to': t, 'title': title, 'body': body, 'sound': 'default', 'priority': 'high',
                                 'data': push_data} for t in tokens)
            if messages:
                send_expo_batch(messages)
        except Exception:
            logger.exception('enrollment: push failed (%s)', title)

    transaction.on_commit(_push)
    return recipients


def notify_mentor_new_student(workflow, mentor, actor=None):
    name = student_name(workflow.student)
    return send([mentor], 'New student enrolled',
                f"{name} has enrolled. Please contact the student and complete the onboarding steps.",
                MENTOR_URL, 'BATCH',
                {'kind': 'mentor_new', 'workflowId': workflow.pk, 'studentId': workflow.student_id}, actor=actor)


def notify_mentor_summary(mentor, count, actor=None):
    """One message for many students (bulk batch assignment, batch handed to a new mentor)."""
    return send([mentor], 'New students enrolled',
                f"{count} newly enrolled students were added to your list. Please contact them.",
                MENTOR_URL, 'BATCH', {'kind': 'mentor_summary', 'count': count}, actor=actor)


def notify_admin_leads(workflow, lead_users, actor=None):
    """Step 4. With no Academic Admin Lead set (or none active), Admins are alerted instead."""
    name = student_name(workflow.student)
    mentor_name = display_name(actor or workflow.mentor_completed_by or workflow.mentor)
    data = {'kind': 'admin_lead', 'workflowId': workflow.pk, 'studentId': workflow.student_id}
    leads = _recipients(lead_users)
    if leads:
        return send(leads, TITLE_ADMIN_LEAD, f"Mentor {mentor_name} has contacted {name}.",
                    ACADEMIC_URL, 'INFO', data, actor=actor)
    admins = get_user_model().objects.filter(is_active=True, role__in=['ADMIN', 'SUPER_ADMIN'])
    logger.warning('enrollment: no Academic Admin Lead set; alerting admins for workflow %s', workflow.pk)
    return send(list(admins), 'No Academic Admin Lead set',
                f"Mentor {mentor_name} has contacted {name}, but no Academic Admin Lead is set to follow up. "
                f"Choose one in Enrollment settings.",
                ACADEMIC_URL, 'WARNING', dict(data, kind='admin_lead_missing'))


def notify_academics_team(workflow, actor=None):
    team = get_user_model().objects.filter(is_active=True, role__in=['ACADEMIC', 'ACADEMIC_COORDINATOR'])
    name = student_name(workflow.student)
    return send(list(team), TITLE_HANDED_OVER,
                f"{name} has completed orientation and is now with the Academics team.",
                ACADEMIC_URL, 'INFO',
                {'kind': 'handed_over', 'workflowId': workflow.pk, 'studentId': workflow.student_id}, actor=actor)
