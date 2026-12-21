from django.db import models
from django.db.models import Q


class DailyCallReportSend(models.Model):
    """
    Send log of the daily sales call report: one row per (India date, recipient) for the real report,
    any number of rows for --test sends.

    Never sent twice: a run moves a row PENDING/FAILED -> SENDING with a conditional UPDATE (the claim) before
    calling Interakt, so only one process can send it. SENDING -> ACCEPTED, FAILED (a clear rejection: retried on
    later runs, up to CALL_REPORT_MAX_ATTEMPTS) or UNKNOWN (timeout / Interakt 5xx: it may have been queued; never
    retried automatically, an admin checks and uses --force). A row left in SENDING by a crash becomes UNKNOWN
    after CALL_REPORT_STUCK_MINUTES.

    ACCEPTED means Interakt accepted and queued the message (it returned a message id). It does NOT mean the
    WhatsApp message was delivered: delivery is only reported by Interakt's webhooks, which are not received yet.
    """
    PENDING = 'PENDING'
    SENDING = 'SENDING'
    ACCEPTED = 'ACCEPTED'
    FAILED = 'FAILED'
    UNKNOWN = 'UNKNOWN'
    STATUS_CHOICES = (
        (PENDING, 'Pending'),
        (SENDING, 'Sending'),
        (ACCEPTED, 'Accepted by Interakt (delivery not confirmed)'),
        (FAILED, 'Failed (will retry)'),
        (UNKNOWN, 'Unknown (check Interakt, no automatic retry)'),
    )

    report_date = models.DateField(db_index=True, help_text='India (IST) date the report covers')
    recipient = models.CharField(max_length=20, help_text='E.164')
    is_test = models.BooleanField(default=False)
    status = models.CharField(max_length=10, choices=STATUS_CHOICES, default=PENDING, db_index=True)
    attempts = models.PositiveSmallIntegerField(default=0)
    claimed_at = models.DateTimeField(null=True, blank=True, help_text='When the last attempt started')
    accepted_at = models.DateTimeField(null=True, blank=True,
                                       help_text='When Interakt accepted the message (not when it was delivered)')
    message_id = models.CharField(max_length=128, blank=True, default='',
                                  help_text='Interakt message id (accepted / queued, not a delivery receipt)')
    image_key = models.CharField(max_length=300, blank=True, default='',
                                 help_text='S3 key of the report image (private; the signed link is never stored)')
    last_error = models.TextField(blank=True, default='')
    exhausted_alert_sent = models.BooleanField(default=False)
    snapshot = models.JSONField(default=dict, blank=True,
                                help_text='The numbers in the message (rows, totals, up-to time)')
    cdr_sync = models.JSONField(default=dict, blank=True, help_text='Result of the CDR sync run before building')
    cdr_compare = models.JSONField(default=dict, blank=True, help_text='Read-only Smartflo CDR comparison')
    history = models.JSONField(default=list, blank=True, help_text='Forced resends and status corrections')
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ['-report_date', 'recipient', '-id']
        verbose_name = 'Daily call report send'
        constraints = [
            models.UniqueConstraint(fields=['report_date', 'recipient'], condition=Q(is_test=False),
                                    name='uniq_daily_call_report_per_recipient'),
        ]

    def __str__(self):
        return f"{self.report_date} -> {self.recipient}{' (test)' if self.is_test else ''}: {self.status}"


class DailyCallReportState(models.Model):
    """
    One row (pk=1), written only by scheduled runs of send_daily_call_report.

    enabled_since: set by the first run that sees CALL_REPORT_ENABLED on, cleared by a run that sees it off.
    A day whose cutoff came before it is never reported as missed (the feature was not on yet).

    missed_checked_through: the last report date already checked for a missing report (by the after-cutoff run
    that day, or by the first run the next day when the server was down over the cutoff). Each day is checked,
    and alerted, at most once.
    """
    enabled_since = models.DateTimeField(null=True, blank=True)
    missed_checked_through = models.DateField(null=True, blank=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        verbose_name = 'Daily call report state'

    def __str__(self):
        return f'enabled since {self.enabled_since}; missed-report check done through {self.missed_checked_through}'
