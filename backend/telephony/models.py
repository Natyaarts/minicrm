"""
Tata Smartflo telephony for the SALES team.

Isolation rules (see telephony/services/ledger.py):
- Only sales users can have a TelephonyAgent (validated in clean()).
- Nothing in this app reads or writes core.StudentFeedback or any mentor data.
- crm.LeadInteraction rows for Smartflo calls are written ONLY by telephony.services.ledger.
"""
import re

from django.conf import settings
from django.core.exceptions import ValidationError
from django.db import models

from .phone import to_e164

# Roles allowed to own a Smartflo number / place Smartflo calls. Mentor, teacher and academic roles
# are deliberately absent.
SALES_ROLES = {
    'SALES', 'BDE', 'TEAM_LEAD', 'SALES_HEAD', 'SALES_MANAGER', 'SALES_LEAD', 'MANAGER',
    'SUPER_ADMIN',  # outbound-only emergency calling; ADMIN is deliberately not allowed
}


E164_RE = re.compile(r'^\+[1-9]\d{7,14}$')


def is_sales_role(user):
    role = str(getattr(user, 'role', '') or '').upper().strip()
    return role in SALES_ROLES


def is_super_admin(user):
    """SUPER_ADMIN users may hold an outbound-only agent row (emergency calling) without their own number."""
    return str(getattr(user, 'role', '') or '').upper().strip() == 'SUPER_ADMIN'


class TelephonyAgent(models.Model):
    """One salesperson = one Smartflo number (DID). Incoming calls are attributed by the dialled DID."""
    user = models.OneToOneField(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name='telephony_agent')
    smartflo_agent_id = models.CharField(max_length=50, blank=True, default='',
                                         help_text='Smartflo agent ID (e.g. 050XXXXXX). Used as agent_number for click-to-call if set.')
    agent_number = models.CharField(max_length=20, blank=True, default='',
                                    help_text="Salesperson's personal mobile as registered in Smartflo (E.164).")
    did_number = models.CharField(max_length=20, unique=True, null=True, blank=True,
                                  help_text="This salesperson's own Tata Smartflo number (DID), E.164 e.g. +918041234567. "
                                            "Optional only for SUPER_ADMIN rows (outbound-only emergency calling).")
    is_enabled = models.BooleanField(default=False, help_text='Per-user switch. Off = app and CRM behave exactly as before.')
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)
    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True,
                                   related_name='+', editable=False)
    updated_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True,
                                   related_name='+', editable=False)

    class Meta:
        verbose_name = 'Telephony agent'
        ordering = ['user__username']

    def __str__(self):
        return f"{self.user} -> {self.did_number or 'no own number (outbound only)'}{'' if self.is_enabled else ' (disabled)'}"

    def clean(self):
        super().clean()
        if self.user_id and not is_sales_role(self.user):
            raise ValidationError({'user': 'Only sales users can be Smartflo telephony agents.'})
        # Numbers: normalised here (not only in save) so the unique check on did_number sees the stored form
        errors = {}
        for field, label in (('did_number', 'Smartflo number (DID)'), ('agent_number', 'Personal mobile')):
            raw = (getattr(self, field) or '').strip()
            if not raw:
                setattr(self, field, None if field == 'did_number' else '')
                continue
            e164 = to_e164(raw)
            if not E164_RE.match(e164):
                errors[field] = f'{label} "{raw}" is not a valid phone number. Use E.164, e.g. +918041234567.'
            else:
                setattr(self, field, e164)
        if errors:
            raise ValidationError(errors)
        self.smartflo_agent_id = (self.smartflo_agent_id or '').strip()
        if not self.smartflo_agent_id and not self.agent_number:
            raise ValidationError('Set the Smartflo agent ID or the registered agent mobile number.')
        if not self.did_number and not (self.user_id and is_super_admin(self.user)):
            raise ValidationError({'did_number': 'A Smartflo number (DID) is required. '
                                                 'Only SUPER_ADMIN rows may leave it empty.'})

    def save(self, *args, **kwargs):
        # Blank -> NULL so several number-less SUPER_ADMIN rows do not collide on the unique index
        self.did_number = (to_e164(self.did_number) or (self.did_number or '').strip()) or None
        if self.agent_number:
            self.agent_number = to_e164(self.agent_number) or self.agent_number
        self.smartflo_agent_id = (self.smartflo_agent_id or '').strip()
        super().save(*args, **kwargs)


class TelephonyAgentChange(models.Model):
    """Who added, edited, (de)activated or deleted a TelephonyAgent. Plain ids and name/number snapshots, not
    foreign keys to the agent, so the history outlives a deleted agent row."""
    CREATED = 'CREATED'
    UPDATED = 'UPDATED'
    ENABLED = 'ENABLED'
    DISABLED = 'DISABLED'
    DELETED = 'DELETED'
    ACTION_CHOICES = ((CREATED, 'Added'), (UPDATED, 'Edited'), (ENABLED, 'Made active'),
                      (DISABLED, 'Made inactive'), (DELETED, 'Deleted'))

    agent_pk = models.PositiveIntegerField(db_index=True)
    action = models.CharField(max_length=10, choices=ACTION_CHOICES)
    salesperson = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True,
                                    related_name='+')
    salesperson_name = models.CharField(max_length=255, blank=True, default='')
    did_number = models.CharField(max_length=20, blank=True, default='')
    changes = models.JSONField(default=dict, blank=True, help_text='{field: [old, new]}; for a delete, the removed values')
    changed_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True,
                                   related_name='+')
    changed_by_name = models.CharField(max_length=255, blank=True, default='')
    created_at = models.DateTimeField(auto_now_add=True, db_index=True)

    class Meta:
        ordering = ['-created_at', '-id']
        verbose_name = 'Telephony agent change'

    def __str__(self):
        return f"{self.get_action_display()} {self.salesperson_name} by {self.changed_by_name} at {self.created_at}"


class SmartfloCall(models.Model):
    DIRECTION_OUTBOUND = 'OUTBOUND'
    DIRECTION_INBOUND = 'INBOUND'
    DIRECTION_CHOICES = ((DIRECTION_OUTBOUND, 'Outbound (click-to-call)'), (DIRECTION_INBOUND, 'Inbound'))

    INITIATED = 'INITIATED'
    AGENT_MISSED = 'AGENT_MISSED'        # salesperson did not answer the first leg: lead never dialled
    CUSTOMER_MISSED = 'CUSTOMER_MISSED'  # salesperson answered, lead did not
    MISSED = 'MISSED'                    # inbound call not answered by the salesperson
    ANSWERED = 'ANSWERED'
    COMPLETED = 'COMPLETED'
    FAILED = 'FAILED'                    # Smartflo rejected the click-to-call request
    STATUS_CHOICES = (
        (INITIATED, 'Initiated / ringing'),
        (AGENT_MISSED, 'Missed by salesperson'),
        (CUSTOMER_MISSED, 'Missed by customer'),
        (MISSED, 'Missed (inbound)'),
        (ANSWERED, 'Answered'),
        (COMPLETED, 'Completed'),
        (FAILED, 'Failed'),
    )

    ref_id = models.CharField(max_length=100, unique=True, null=True, blank=True)
    call_id = models.CharField(max_length=150, unique=True, null=True, blank=True)
    direction = models.CharField(max_length=10, choices=DIRECTION_CHOICES)
    agent = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True,
                              related_name='smartflo_calls')
    lead = models.ForeignKey('core.Student', on_delete=models.SET_NULL, null=True, blank=True,
                             related_name='smartflo_calls')
    customer_number_e164 = models.CharField(max_length=20, blank=True, default='', db_index=True)
    did_number = models.CharField(max_length=20, blank=True, default='', db_index=True)
    status = models.CharField(max_length=20, choices=STATUS_CHOICES, default=INITIATED, db_index=True)
    status_explicit = models.BooleanField(default=False, help_text='A missed-type status came from an explicit Smartflo '
                                          'trigger (not inferred from a generic hangup payload)')
    start_at = models.DateTimeField(null=True, blank=True)
    answer_at = models.DateTimeField(null=True, blank=True)
    end_at = models.DateTimeField(null=True, blank=True)
    duration = models.PositiveIntegerField(default=0, help_text='Total call time in seconds (Smartflo duration)')
    billsec = models.PositiveIntegerField(default=0, help_text='Talk time in seconds (Smartflo billsec)')
    recording_url_raw = models.CharField(max_length=1000, blank=True, default='')
    recording_file = models.FileField(upload_to='smartflo_recordings/%Y/%m/', null=True, blank=True)
    hangup_cause = models.CharField(max_length=255, blank=True, default='')
    error_message = models.CharField(max_length=500, blank=True, default='',
                                     help_text='Why Smartflo rejected a click-to-call request')
    interaction = models.OneToOneField('crm.LeadInteraction', on_delete=models.SET_NULL, null=True, blank=True,
                                       related_name='smartflo_call')
    agent_notes = models.TextField(blank=True, default='',
                                   help_text='Notes typed by the salesperson in the call pop-up (copied to the LeadInteraction)')
    missed_push_sent_at = models.DateTimeField(null=True, blank=True,
                                               help_text='When the "missed call" push was sent (sent at most once)')
    last_payload = models.JSONField(default=dict, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ['-created_at']
        indexes = [models.Index(fields=['agent', 'status', 'created_at'], name='smartflo_agent_status_idx')]

    def __str__(self):
        return f"{self.direction} {self.customer_number_e164 or '?'} [{self.status}] ref={self.ref_id or '-'} call={self.call_id or '-'}"


class SmartfloEvent(models.Model):
    """Raw log of every webhook request, kept for debugging and replay."""
    payload = models.JSONField(default=dict, blank=True)
    headers = models.JSONField(default=dict, blank=True)
    remote_ip = models.CharField(max_length=64, blank=True, default='')
    received_at = models.DateTimeField(auto_now_add=True, db_index=True)
    processed = models.BooleanField(default=False)
    error = models.TextField(blank=True, default='')
    call = models.ForeignKey(SmartfloCall, on_delete=models.SET_NULL, null=True, blank=True, related_name='events')

    class Meta:
        ordering = ['-received_at']

    def __str__(self):
        return f"Event {self.pk} at {self.received_at} ({'ok' if self.processed else 'unprocessed'})"


class SmartfloAuthToken(models.Model):
    """Single row cache of the Smartflo API token obtained by login (static tokens live in settings)."""
    access_token = models.TextField()
    expires_at = models.DateTimeField()
    updated_at = models.DateTimeField(auto_now=True)

    def __str__(self):
        return f"Smartflo token (expires {self.expires_at})"
