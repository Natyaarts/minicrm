"""
Student enrollment workflow: newly enrolled (Converted) student -> mentor follow-up -> Academic Admin Lead
follow-up / orientation -> handed over to the Academics team -> onboarding completed (Academics team).

Deliberately separate from Student.lead_status (sales pipeline), StudentFeedback (mentor calls and call analytics)
and academics.AcademicTask: nothing outside this app reads or writes these tables.
"""
from django.conf import settings
from django.db import models
from django.utils import timezone


class EnrollmentSettings(models.Model):
    """
    One row (pk=1). go_live_at empty = the whole workflow is off. Students converted before go_live_at never
    start it (no backfill). academic_admin_leads = who gets the step-4 alert and may do steps 4-5 (more than one
    allowed for cover); chosen here, never hard-coded.
    """
    SINGLETON_PK = 1

    go_live_at = models.DateTimeField(
        null=True, blank=True,
        help_text='Empty = workflow off. Only students converted at or after this time start the workflow.')
    academic_admin_leads = models.ManyToManyField(
        settings.AUTH_USER_MODEL, blank=True, related_name='enrollment_admin_lead_of',
        help_text='Academic Admin Lead(s): notified when a mentor completes, may record contact / orientation.')
    updated_at = models.DateTimeField(auto_now=True)
    updated_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True,
                                   related_name='+')

    class Meta:
        verbose_name = 'Enrollment settings'
        verbose_name_plural = 'Enrollment settings'

    def __str__(self):
        return f"Enrollment settings (go live: {self.go_live_at or 'off'})"

    def save(self, *args, **kwargs):
        self.pk = self.SINGLETON_PK
        super().save(*args, **kwargs)

    @classmethod
    def current(cls):
        """The settings row, or None when it was never saved (= workflow off). Never writes."""
        return cls.objects.filter(pk=cls.SINGLETON_PK).first()

    @classmethod
    def load(cls):
        obj, _ = cls.objects.get_or_create(pk=cls.SINGLETON_PK)
        return obj

    def is_live(self, at=None):
        return self.go_live_at is not None and (at or timezone.now()) >= self.go_live_at


class EnrollmentWorkflow(models.Model):
    STAGE_AWAITING_MENTOR = 'AWAITING_MENTOR'
    STAGE_PENDING_MENTOR = 'PENDING_MENTOR'
    STAGE_MENTOR_CONTACTED = 'MENTOR_CONTACTED'
    STAGE_MENTOR_COMPLETED = 'MENTOR_COMPLETED'
    STAGE_ADMIN_CONTACTED = 'ADMIN_CONTACTED'
    STAGE_ORIENTATION_COMPLETED = 'ORIENTATION_COMPLETED'
    STAGE_HANDED_OVER = 'HANDED_OVER'
    STAGE_ONBOARDING_COMPLETED = 'ONBOARDING_COMPLETED'
    STAGE_CANCELLED = 'CANCELLED'
    STAGE_CHOICES = (
        (STAGE_AWAITING_MENTOR, 'Awaiting mentor (no batch / mentor yet)'),
        (STAGE_PENDING_MENTOR, 'Pending mentor contact'),
        (STAGE_MENTOR_CONTACTED, 'Mentor contacted'),
        (STAGE_MENTOR_COMPLETED, 'Mentor completed'),
        (STAGE_ADMIN_CONTACTED, 'Academic Admin contacted'),
        (STAGE_ORIENTATION_COMPLETED, 'Orientation completed'),
        (STAGE_HANDED_OVER, 'Handed over to Academics'),
        (STAGE_ONBOARDING_COMPLETED, 'Onboarding completed'),
        (STAGE_CANCELLED, 'Cancelled'),
    )
    # Stages whose mentor follows the student's batch (mentor change => re-notify)
    EARLY_STAGES = (STAGE_AWAITING_MENTOR, STAGE_PENDING_MENTOR)
    # Out of the "in progress" lists and never cancellable. HANDED_OVER still has one step left
    # (ONBOARDING_COMPLETED, by the Academics team); it is listed here so those rules stay as they were.
    FINAL_STAGES = (STAGE_HANDED_OVER, STAGE_ONBOARDING_COMPLETED, STAGE_CANCELLED)
    # "Handed over" lists: students with the Academics team, onboarding still open or completed
    HANDED_OVER_STAGES = (STAGE_HANDED_OVER, STAGE_ONBOARDING_COMPLETED)

    SOURCE_CONVERSION = 'CONVERSION'
    SOURCE_STAFF_CREATE = 'STAFF_CREATE'
    SOURCE_MANUAL = 'MANUAL'
    SOURCE_CHOICES = (
        (SOURCE_CONVERSION, 'Converted by staff'),
        (SOURCE_STAFF_CREATE, 'Created as Converted by staff'),
        (SOURCE_MANUAL, 'Started manually by an admin'),
    )

    student = models.OneToOneField('core.Student', on_delete=models.CASCADE, related_name='enrollment_workflow')
    stage = models.CharField(max_length=30, choices=STAGE_CHOICES, default=STAGE_AWAITING_MENTOR)
    # Snapshot of student.batch.primary_mentor while the workflow is in an early stage (who was notified)
    mentor = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True,
                               related_name='enrollment_workflows_as_mentor')
    source = models.CharField(max_length=20, choices=SOURCE_CHOICES)
    enrolled_at = models.DateTimeField(default=timezone.now)
    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True,
                                   related_name='+')

    mentor_contacted_at = models.DateTimeField(null=True, blank=True)
    mentor_contacted_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True,
                                            blank=True, related_name='+')
    mentor_completed_at = models.DateTimeField(null=True, blank=True)
    mentor_completed_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True,
                                            blank=True, related_name='+')
    admin_contacted_at = models.DateTimeField(null=True, blank=True)
    admin_contacted_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True,
                                           blank=True, related_name='+')
    orientation_completed_at = models.DateTimeField(null=True, blank=True)
    orientation_completed_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True,
                                                 blank=True, related_name='+')
    handed_over_at = models.DateTimeField(null=True, blank=True)
    onboarding_completed_at = models.DateTimeField(null=True, blank=True)
    onboarding_completed_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True,
                                                blank=True, related_name='+')
    cancelled_at = models.DateTimeField(null=True, blank=True)
    cancelled_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True,
                                     related_name='+')

    # Duplicate guards: set (under a row lock) before the notification is created
    mentor_notified_at = models.DateTimeField(null=True, blank=True)
    mentor_notified_to = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True,
                                           blank=True, related_name='+')
    admin_notified_at = models.DateTimeField(null=True, blank=True)
    academics_notified_at = models.DateTimeField(null=True, blank=True)

    # Optimistic concurrency: +1 on every stage change; clients may send it back with a move
    version = models.PositiveIntegerField(default=1)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ['-enrolled_at', '-id']
        indexes = [
            models.Index(fields=['stage'], name='enrol_wf_stage_idx'),
            models.Index(fields=['mentor', 'stage'], name='enrol_wf_mentor_stage_idx'),
        ]

    def __str__(self):
        return f"Enrollment of student {self.student_id} ({self.stage})"


class EnrollmentWorkflowHistory(models.Model):
    ACTION_STARTED = 'STARTED'
    ACTION_STAGE_CHANGED = 'STAGE_CHANGED'
    ACTION_MENTOR_CHANGED = 'MENTOR_CHANGED'
    ACTION_CHOICES = (
        (ACTION_STARTED, 'Started'),
        (ACTION_STAGE_CHANGED, 'Stage changed'),
        (ACTION_MENTOR_CHANGED, 'Mentor changed'),
    )

    workflow = models.ForeignKey(EnrollmentWorkflow, on_delete=models.CASCADE, related_name='history')
    actor = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True,
                              related_name='+')  # null = system
    action = models.CharField(max_length=20, choices=ACTION_CHOICES)
    from_stage = models.CharField(max_length=30, blank=True, default='')
    to_stage = models.CharField(max_length=30, blank=True, default='')
    note = models.TextField(blank=True, default='')
    details = models.JSONField(default=dict, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['created_at', 'id']

    def __str__(self):
        return f"{self.workflow_id}: {self.action} {self.from_stage}->{self.to_stage}"
