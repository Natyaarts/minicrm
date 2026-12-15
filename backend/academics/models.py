"""
Academic Tasks (phase 1: staff tasks).

Deliberately separate from crm.Task (sales follow-ups, reminders, lead working access) and hrms.Task (HRMS board):
nothing in crm, hrms, telephony or notifications queries these tables.
"""
import uuid

from django.conf import settings
from django.db import models

from .storage import attachment_upload_to, private_storage, validate_attachment_file


class AcademicTask(models.Model):
    STATUS_OPEN = 'OPEN'
    STATUS_IN_PROGRESS = 'IN_PROGRESS'
    STATUS_DONE = 'DONE'
    STATUS_CANCELLED = 'CANCELLED'
    STATUS_CHOICES = (
        (STATUS_OPEN, 'Open'),
        (STATUS_IN_PROGRESS, 'In Progress'),
        (STATUS_DONE, 'Done'),
        (STATUS_CANCELLED, 'Cancelled'),
    )
    ACTIVE_STATUSES = (STATUS_OPEN, STATUS_IN_PROGRESS)

    PRIORITY_CHOICES = (
        ('LOW', 'Low'),
        ('MEDIUM', 'Medium'),
        ('HIGH', 'High'),
        ('URGENT', 'Urgent'),
    )

    title = models.CharField(max_length=255)
    description = models.TextField(blank=True, default='')
    # CASCADE (like hrms.Task): PROTECT would block the existing user-deletion flows elsewhere in the app
    assigned_to = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE,
                                    related_name='academic_tasks_assigned')
    # Always request.user, never taken from the request body
    assigned_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True,
                                    related_name='academic_tasks_created')
    # One row per assignee; rows created together share a group_id
    group_id = models.UUIDField(default=uuid.uuid4, editable=False)
    status = models.CharField(max_length=20, choices=STATUS_CHOICES, default=STATUS_OPEN)
    priority = models.CharField(max_length=20, choices=PRIORITY_CHOICES, default='MEDIUM')
    due_date = models.DateTimeField(null=True, blank=True)

    completion_note = models.TextField(blank=True, default='')
    completed_at = models.DateTimeField(null=True, blank=True)
    completed_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True,
                                     related_name='academic_tasks_completed')

    # Set by send_academic_task_reminders; cleared whenever due_date (or the assignee) changes
    reminder_sent_at = models.DateTimeField(null=True, blank=True, editable=False)

    is_deleted = models.BooleanField(default=False)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ['-created_at', '-id']
        indexes = [
            models.Index(fields=['assigned_to', 'status'], name='acad_task_assignee_status_idx'),
            models.Index(fields=['assigned_by'], name='acad_task_assigned_by_idx'),
            models.Index(fields=['status', 'reminder_sent_at', 'due_date'], name='acad_task_reminder_idx'),
            models.Index(fields=['group_id'], name='acad_task_group_idx'),
        ]

    def __str__(self):
        return f"{self.title} -> {self.assigned_to_id} ({self.status})"

    @classmethod
    def from_db(cls, db, field_names, values):
        instance = super().from_db(db, field_names, values)
        instance._loaded_due_date = instance.__dict__.get('due_date')
        instance._loaded_assigned_to_id = instance.__dict__.get('assigned_to_id')
        return instance

    def save(self, *args, **kwargs):
        # A new due date (or a new assignee) must be reminded again
        if self.pk and hasattr(self, '_loaded_due_date'):
            if (self.due_date != self._loaded_due_date
                    or self.assigned_to_id != self._loaded_assigned_to_id):
                self.reminder_sent_at = None
                update_fields = kwargs.get('update_fields')
                if update_fields is not None and 'reminder_sent_at' not in update_fields:
                    kwargs['update_fields'] = list(update_fields) + ['reminder_sent_at']
        super().save(*args, **kwargs)
        self._loaded_due_date = self.due_date
        self._loaded_assigned_to_id = self.assigned_to_id


class AcademicTaskAttachment(models.Model):
    task = models.ForeignKey(AcademicTask, on_delete=models.CASCADE, related_name='attachments')
    file = models.FileField(upload_to=attachment_upload_to, storage=private_storage, max_length=255,
                            validators=[validate_attachment_file])
    original_name = models.CharField(max_length=255, blank=True, default='')
    size = models.PositiveIntegerField(default=0)
    uploaded_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True,
                                    related_name='academic_task_attachments')
    uploaded_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['uploaded_at', 'id']

    def __str__(self):
        return f"{self.original_name} (task {self.task_id})"


class AcademicTaskComment(models.Model):
    task = models.ForeignKey(AcademicTask, on_delete=models.CASCADE, related_name='comments')
    author = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True,
                               related_name='academic_task_comments')
    content = models.TextField()
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['created_at', 'id']

    def __str__(self):
        return f"Comment {self.pk} on task {self.task_id}"


class AcademicTaskHistory(models.Model):
    ACTION_CREATED = 'CREATED'
    ACTION_UPDATED = 'UPDATED'
    ACTION_REASSIGNED = 'REASSIGNED'
    ACTION_STATUS_CHANGED = 'STATUS_CHANGED'
    ACTION_DUE_DATE_CHANGED = 'DUE_DATE_CHANGED'
    ACTION_ATTACHMENT_ADDED = 'ATTACHMENT_ADDED'
    ACTION_ATTACHMENT_REMOVED = 'ATTACHMENT_REMOVED'
    ACTION_DELETED = 'DELETED'
    ACTION_CHOICES = (
        (ACTION_CREATED, 'Created'),
        (ACTION_UPDATED, 'Edited'),
        (ACTION_REASSIGNED, 'Reassigned'),
        (ACTION_STATUS_CHANGED, 'Status changed'),
        (ACTION_DUE_DATE_CHANGED, 'Due date changed'),
        (ACTION_ATTACHMENT_ADDED, 'Attachment added'),
        (ACTION_ATTACHMENT_REMOVED, 'Attachment removed'),
        (ACTION_DELETED, 'Deleted'),
    )

    task = models.ForeignKey(AcademicTask, on_delete=models.CASCADE, related_name='history')
    actor = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True,
                              related_name='academic_task_history')
    action = models.CharField(max_length=30, choices=ACTION_CHOICES)
    old_values = models.JSONField(default=dict, blank=True)
    new_values = models.JSONField(default=dict, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['created_at', 'id']

    def __str__(self):
        return f"{self.action} on task {self.task_id}"
