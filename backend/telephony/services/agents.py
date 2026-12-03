"""
Managing TelephonyAgent rows (SUPER_ADMIN page /api/telephony/agents/ and the Django admin), with a change log.

What links an agent to calls: nothing holds a foreign key to TelephonyAgent.
- SmartfloCall.agent -> the salesperson's User (SET_NULL), SmartfloCall.did_number -> a plain string copy.
- SmartfloCall.interaction -> crm.LeadInteraction (SET_NULL); recordings live on SmartfloCall.recording_file.
- Webhooks and the CDR sync use TelephonyAgent only to pick the salesperson of a call that has none yet
  (by DID / Smartflo agent ID / agent mobile). Once a call has its agent and interaction they are never re-derived.
So deleting or disabling an agent row never changes past calls, their LeadInteractions or recordings; it only
means future calls to that number are not linked to anyone (deleted) or not logged by the webhook (disabled).
"""
import datetime

from django.core.exceptions import ValidationError
from django.db import transaction
from django.db.models import Q
from django.utils import timezone

from ..models import SmartfloCall, TelephonyAgent, TelephonyAgentChange

EDITABLE_FIELDS = ('smartflo_agent_id', 'agent_number', 'did_number', 'is_enabled')
DELETE_BLOCK_WINDOW = datetime.timedelta(hours=24)
# Same windows as views.ActiveCallView: what counts as "a call in progress"
ACTIVE_INITIATED_WINDOW = datetime.timedelta(minutes=2)
ACTIVE_ANSWERED_WINDOW = datetime.timedelta(hours=2)


class AgentActionError(Exception):
    def __init__(self, message, code='invalid'):
        super().__init__(message)
        self.message = message
        self.code = code


def display_name(user):
    if user is None:
        return ''
    return (user.get_full_name() or '').strip() or user.username


def _snapshot(agent):
    return {f: getattr(agent, f) for f in EDITABLE_FIELDS}


def log_change(agent, action, by, changes=None):
    return TelephonyAgentChange.objects.create(
        agent_pk=agent.pk, action=action,
        salesperson=agent.user, salesperson_name=display_name(agent.user),
        did_number=agent.did_number or '', changes=changes or {},
        changed_by=by, changed_by_name=display_name(by),
    )


def _validate(agent):
    """The model's own validation (role, E.164 numbers, unique DID, DID optional only for SUPER_ADMIN)."""
    agent.full_clean(exclude=['created_by', 'updated_by'])


def create_agent(by, user, **fields):
    agent = TelephonyAgent(user=user, created_by=by, updated_by=by,
                           **{k: v for k, v in fields.items() if k in EDITABLE_FIELDS})
    if user is not None and TelephonyAgent.objects.filter(user=user).exists():
        raise ValidationError({'user': 'This salesperson already has a Smartflo agent row. Edit that one instead.'})
    with transaction.atomic():
        _validate(agent)
        agent.save()
        log_change(agent, TelephonyAgentChange.CREATED, by,
                   {f: [None, v] for f, v in _snapshot(agent).items() if v not in (None, '')})
    return agent


def update_agent(agent, by, **fields):
    """Changes any editable field; the linked salesperson never changes. Returns the field diff."""
    with transaction.atomic():
        agent = TelephonyAgent.objects.select_for_update().select_related('user').get(pk=agent.pk)
        before = _snapshot(agent)
        for key, value in fields.items():
            if key in EDITABLE_FIELDS:
                setattr(agent, key, value)
        _validate(agent)
        after = _snapshot(agent)
        diff = {f: [before[f], after[f]] for f in EDITABLE_FIELDS if before[f] != after[f]}
        if not diff:
            return agent, diff
        agent.updated_by = by
        agent.save()
        enabled_diff = diff.pop('is_enabled', None)
        if diff:
            log_change(agent, TelephonyAgentChange.UPDATED, by, diff)
        if enabled_diff:
            log_change(agent, TelephonyAgentChange.ENABLED if after['is_enabled'] else TelephonyAgentChange.DISABLED,
                       by, {'is_enabled': enabled_diff})
            diff['is_enabled'] = enabled_diff
    return agent, diff


def set_enabled(agent, by, enabled):
    return update_agent(agent, by, is_enabled=bool(enabled))


def calls_for_agent(agent):
    """Smartflo calls of this agent: placed/answered by the salesperson, or made with their number."""
    q = Q(agent_id=agent.user_id)
    if agent.did_number:
        q |= Q(did_number=agent.did_number)
    return SmartfloCall.objects.filter(q)


def delete_blocker(agent, now=None):
    """A user-facing reason why this agent must not be deleted now, or None."""
    now = now or timezone.now()
    calls = calls_for_agent(agent)
    in_progress = calls.filter(
        Q(status=SmartfloCall.INITIATED, updated_at__gte=now - ACTIVE_INITIATED_WINDOW)
        | Q(status=SmartfloCall.ANSWERED, updated_at__gte=now - ACTIVE_ANSWERED_WINDOW)
    ).exists()
    if in_progress:
        return ('This agent has a Smartflo call in progress, so the row cannot be deleted now. '
                'Use "Make inactive" instead, or try again after the call ends.')
    if calls.filter(created_at__gte=now - DELETE_BLOCK_WINDOW).exists():
        return ('This agent had a Smartflo call in the last 24 hours. Calls still being finished by Smartflo '
                '(missed-call updates, recordings) need the row, so it cannot be deleted yet. '
                'Use "Make inactive" instead.')
    return None


def delete_agent(agent, by):
    """Deletes only the TelephonyAgent row. Nothing references it, so calls, LeadInteractions and recordings
    are untouched. Raises AgentActionError when blocked."""
    with transaction.atomic():
        # Same row lock as ClickToCallView: no new click-to-call can start between the check and the delete
        agent = TelephonyAgent.objects.select_for_update().select_related('user').get(pk=agent.pk)
        reason = delete_blocker(agent)
        if reason:
            raise AgentActionError(reason, code='recent_calls')
        log_change(agent, TelephonyAgentChange.DELETED, by,
                   {f: [v, None] for f, v in _snapshot(agent).items() if v not in (None, '')})
        agent.delete()
