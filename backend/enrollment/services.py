"""
Enrollment workflow rules: start, follow the batch mentor, move stages, notify, record history.

Every write happens under a row lock (select_for_update) in its own transaction. Callers outside this app (the
Student / Batch signal callbacks and the bulk hook) catch and log every exception, so a workflow problem can never
block or roll back a student save or a sales conversion.
"""
import logging
from collections import OrderedDict

from django.db import IntegrityError, transaction
from django.utils import timezone

from . import access, notify
from .models import EnrollmentSettings, EnrollmentWorkflow as W, EnrollmentWorkflowHistory as H

logger = logging.getLogger(__name__)

STAGE_VALUES = {s for s, _ in W.STAGE_CHOICES}


class WorkflowError(Exception):
    """A refused request: message for the client and the HTTP status to answer with."""

    def __init__(self, message, status=400):
        super().__init__(message)
        self.message = message
        self.status = status


# ---------------------------------------------------------------- helpers

def _cached(cache, key, fn):
    if cache is None:
        return fn()
    if key not in cache:
        cache[key] = fn()
    return cache[key]


def get_settings(cache=None):
    return _cached(cache, 'enrollment_settings', EnrollmentSettings.current)


def is_enabled(settings_obj):
    """go_live_at empty = the whole workflow is off."""
    return settings_obj is not None and settings_obj.go_live_at is not None


def _norm(value):
    return str(value if value is not None else '').strip().casefold()


def converted_values(cache=None):
    """The lead_status values that mean Converted (same source and comparison as the sales code)."""
    def compute():
        from crm.utils import get_converted_stage_values
        return {_norm(v) for v in get_converted_stage_values()}
    return _cached(cache, 'converted_values', compute)


def is_converted_status(status, cache=None):
    return _norm(status) in converted_values(cache)


def is_converted(student, cache=None):
    return is_converted_status(student.lead_status, cache)


def is_staff_actor(user):
    return bool(user and user.is_active and str(getattr(user, 'role', '') or '').upper() != 'STUDENT')


def current_mentor(student):
    """The student's batch primary mentor (an active user), or None."""
    batch = student.batch
    mentor = batch.primary_mentor if batch is not None else None
    return mentor if mentor is not None and mentor.is_active else None


def _real_user(user):
    return user if (user is not None and getattr(user, 'is_authenticated', False)) else None


def record(workflow, actor, action, from_stage='', to_stage='', note='', details=None):
    return H.objects.create(workflow=workflow, actor=_real_user(actor), action=action, from_stage=from_stage or '',
                            to_stage=to_stage or '', note=note or '', details=details or {})


def _lock(workflow_id):
    """The workflow row, locked until the surrounding transaction ends (no select_related: Postgres refuses
    FOR UPDATE on the nullable side of an outer join)."""
    wf = W.objects.select_for_update().get(pk=workflow_id)
    from core.models import Student
    wf.student = Student.objects.select_related('batch', 'batch__primary_mentor').get(pk=wf.student_id)
    return wf


def _mark_mentor_notified(wf, mentor):
    """True when `mentor` still needs the "new student" notice; sets the guard (caller holds the row lock)."""
    if wf.mentor_notified_at and wf.mentor_notified_to_id == mentor.pk:
        return False
    wf.mentor_notified_at = timezone.now()
    wf.mentor_notified_to = mentor
    wf.save(update_fields=['mentor_notified_at', 'mentor_notified_to', 'updated_at'])
    return True


# ---------------------------------------------------------------- start

def start_workflow(student, actor, source, notify_mentor=True):
    """
    Create the student's workflow if there is none. Returns (workflow, created).
    AWAITING_MENTOR without a batch primary mentor, else PENDING_MENTOR (mentor notified once).
    """
    with transaction.atomic():
        existing = W.objects.filter(student_id=student.pk).first()
        if existing is not None:
            return existing, False
        mentor = current_mentor(student)
        stage = W.STAGE_PENDING_MENTOR if mentor else W.STAGE_AWAITING_MENTOR
        try:
            with transaction.atomic():
                wf = W.objects.create(student=student, stage=stage, mentor=mentor, source=source,
                                      created_by=_real_user(actor))
        except IntegrityError:  # created concurrently: the other row wins
            return W.objects.get(student_id=student.pk), False
        record(wf, actor, H.ACTION_STARTED, to_stage=stage,
               details={'source': source, 'mentor_id': mentor.pk if mentor else None})
        if mentor and notify_mentor and _mark_mentor_notified(wf, mentor):
            notify.notify_mentor_new_student(wf, mentor, actor=actor)
    return wf, True


def manual_start(student_id, actor):
    """Admin "Start enrollment" for a Converted student with no workflow (e.g. imported from Wise)."""
    from core.models import Student
    if not access.is_admin(actor):
        raise WorkflowError('Only Admin or Super Admin can start an enrollment.', 403)
    if not is_enabled(get_settings()):
        raise WorkflowError('The enrollment workflow is off (no go-live time set).', 400)
    student = Student.objects.select_related('batch', 'batch__primary_mentor').filter(pk=student_id).first()
    if student is None:
        raise WorkflowError('Student not found.', 404)
    if not student.is_active or not is_converted(student):
        raise WorkflowError('Only an active, Converted student can be started.', 400)
    wf, created = start_workflow(student, actor, W.SOURCE_MANUAL)
    if not created:
        raise WorkflowError('This student already has an enrollment workflow.', 409)
    return wf


# ---------------------------------------------------------------- mentor follows the batch

def resync_mentor(workflow_id, actor=None, notify_mentor=True):
    """
    Early stages only: point the workflow at the student's current batch primary mentor.
    New mentor => PENDING_MENTOR and (once) a notice; no mentor => AWAITING_MENTOR.
    Returns the mentor still to be told when notify_mentor=False (caller sends a summary), else None.
    """
    with transaction.atomic():
        wf = _lock(workflow_id)
        if wf.stage not in W.EARLY_STAGES:
            return None
        mentor = current_mentor(wf.student)
        old_stage, old_mentor_id = wf.stage, wf.mentor_id
        new_stage = W.STAGE_PENDING_MENTOR if mentor else W.STAGE_AWAITING_MENTOR
        fields = []
        if (mentor.pk if mentor else None) != old_mentor_id:
            wf.mentor = mentor
            fields.append('mentor')
            record(wf, actor, H.ACTION_MENTOR_CHANGED, old_stage, new_stage,
                   details={'old_mentor_id': old_mentor_id, 'new_mentor_id': mentor.pk if mentor else None})
        if new_stage != old_stage:
            wf.stage = new_stage
            wf.version += 1
            fields += ['stage', 'version']
            record(wf, actor, H.ACTION_STAGE_CHANGED, old_stage, new_stage, details={'auto': True})
        if fields:
            wf.save(update_fields=fields + ['updated_at'])
        if mentor is None or not _mark_mentor_notified(wf, mentor):
            return None
        if notify_mentor:
            notify.notify_mentor_new_student(wf, mentor, actor=actor)
            return None
        return mentor


def resync_many(workflow_ids, actor=None):
    """Resync several workflows; each newly responsible mentor gets ONE message (a summary when > 1)."""
    per_mentor = OrderedDict()
    for wf_id in workflow_ids:
        try:
            mentor = resync_mentor(wf_id, actor=actor, notify_mentor=False)
        except Exception:
            logger.exception('enrollment: resync failed for workflow %s', wf_id)
            continue
        if mentor is not None:
            per_mentor.setdefault(mentor.pk, (mentor, []))[1].append(wf_id)
    for mentor, wf_ids in per_mentor.values():
        if len(wf_ids) == 1:
            wf = W.objects.select_related('student').get(pk=wf_ids[0])
            notify.notify_mentor_new_student(wf, mentor, actor=actor)
        else:
            notify.notify_mentor_summary(mentor, len(wf_ids), actor=actor)
    return {pk: len(ids) for pk, (_, ids) in per_mentor.items()}


def early_workflow_ids(student_ids=None, batch_id=None):
    qs = W.objects.filter(stage__in=W.EARLY_STAGES)
    if student_ids is not None:
        qs = qs.filter(student_id__in=list(student_ids))
    if batch_id is not None:
        qs = qs.filter(student__batch_id=batch_id)
    return list(qs.order_by('pk').values_list('pk', flat=True))


# ---------------------------------------------------------------- stage moves

def _valid_from(stage):
    targets = set(access.MENTOR_MOVES.get(stage, set())) | set(access.ADMIN_LEAD_MOVES.get(stage, set()))
    targets |= set(access.ACADEMICS_MOVES.get(stage, set()))
    if stage in access.CANCELLABLE_STAGES:
        targets.add(W.STAGE_CANCELLED)
    return targets


def advance(workflow_id, user, to_stage, note='', version=None):
    """Move a workflow one step for `user`. Raises WorkflowError (400 / 403 / 404 / 409)."""
    to_stage = str(to_stage or '').strip().upper()
    if to_stage not in STAGE_VALUES:
        raise WorkflowError(f'Unknown stage: {to_stage or "(empty)"}.', 400)
    if to_stage == W.STAGE_HANDED_OVER:
        raise WorkflowError('Hand-over happens automatically after Orientation Completed.', 400)
    note = str(note or '').strip()[:2000]
    if not is_enabled(get_settings()) and not access.is_admin(user):
        raise WorkflowError('The enrollment workflow is off. Only an Admin can change it now.', 403)

    leads_to_notify = None
    notify_academics = False
    with transaction.atomic():
        try:
            wf = _lock(workflow_id)
        except W.DoesNotExist:
            raise WorkflowError('Not found.', 404)
        if version not in (None, ''):
            try:
                expected = int(version)
            except (TypeError, ValueError):
                raise WorkflowError('version must be a number.', 400)
            if expected != wf.version:
                raise WorkflowError('Someone else updated this student. Reload and try again.', 409)
        if to_stage not in _valid_from(wf.stage):
            raise WorkflowError(f'Cannot move from {wf.stage} to {to_stage}.', 409)
        if to_stage not in access.allowed_moves(user, wf):
            raise WorkflowError('You are not allowed to make this change.', 403)
        if to_stage != W.STAGE_CANCELLED and (not wf.student.is_active or not is_converted(wf.student)):
            raise WorkflowError('This student is no longer Converted; only an Admin can cancel.', 400)

        now = timezone.now()
        from_stage = wf.stage
        if to_stage == W.STAGE_MENTOR_CONTACTED:
            wf.mentor_contacted_at, wf.mentor_contacted_by = now, user
        elif to_stage == W.STAGE_MENTOR_COMPLETED:
            if wf.mentor_contacted_at is None:  # one-click Completed: contact is implied
                wf.mentor_contacted_at, wf.mentor_contacted_by = now, user
            wf.mentor_completed_at, wf.mentor_completed_by = now, user
        elif to_stage == W.STAGE_ADMIN_CONTACTED:
            wf.admin_contacted_at, wf.admin_contacted_by = now, user
        elif to_stage == W.STAGE_ORIENTATION_COMPLETED:
            if wf.admin_contacted_at is None:
                wf.admin_contacted_at, wf.admin_contacted_by = now, user
            wf.orientation_completed_at, wf.orientation_completed_by = now, user
        elif to_stage == W.STAGE_ONBOARDING_COMPLETED:
            wf.onboarding_completed_at, wf.onboarding_completed_by = now, user
        elif to_stage == W.STAGE_CANCELLED:
            wf.cancelled_at, wf.cancelled_by = now, user
        wf.stage = to_stage
        wf.version += 1
        record(wf, user, H.ACTION_STAGE_CHANGED, from_stage, to_stage, note=note)

        if to_stage == W.STAGE_ORIENTATION_COMPLETED:  # automatic hand-over, recorded separately
            wf.stage = W.STAGE_HANDED_OVER
            wf.handed_over_at = now
            wf.version += 1
            record(wf, user, H.ACTION_STAGE_CHANGED, W.STAGE_ORIENTATION_COMPLETED, W.STAGE_HANDED_OVER,
                   details={'auto': True})

        if to_stage == W.STAGE_MENTOR_COMPLETED and wf.admin_notified_at is None:
            wf.admin_notified_at = now
            settings_obj = get_settings()
            leads_to_notify = list(settings_obj.academic_admin_leads.all()) if settings_obj else []
        if wf.stage == W.STAGE_HANDED_OVER and wf.academics_notified_at is None:
            wf.academics_notified_at = now
            notify_academics = True
        wf.save()

        if leads_to_notify is not None:
            notify.notify_admin_leads(wf, leads_to_notify, actor=user)
        if notify_academics:
            notify.notify_academics_team(wf, actor=user)
    return wf


# ---------------------------------------------------------------- entry points for signals / hooks

def _log_not_started(student_id, reason):
    # Student id and a fixed reason only: never tokens, cookies or personal details.
    logger.info('enrollment: conversion of student %s did not start a workflow: %s', student_id, reason)


def handle_student_saved(student_id, created, status_changed, old_status, new_status, batch_changed, ctx):
    """
    Called after a Student save commits. Starts the workflow on a staff conversion inside an HTTP request
    (never anonymous, never Wise / scripts / timers), or follows a batch change for an early-stage workflow.
    """
    cache = (ctx or {}).setdefault('cache', {}) if ctx is not None else None
    settings_obj = get_settings(cache)
    became_converted = bool(status_changed) and is_converted_status(new_status, cache) and (
        created or not is_converted_status(old_status, cache))
    if not is_enabled(settings_obj):
        if became_converted:
            _log_not_started(student_id, 'workflow is off (no go-live time set)')
        return
    if became_converted:
        from . import context
        reason = None
        if ctx is None:
            reason = 'no HTTP request (script, timer or background job)'
        elif not settings_obj.is_live():
            reason = 'before the go-live time'
        elif not context.auto_start_allowed_for_path(ctx):
            reason = 'request path is excluded from automatic start (integrations)'
        else:
            actor = context.resolve_user(ctx)
            if actor is None:
                reason = 'no logged-in user on the request'
            elif not is_staff_actor(actor):
                reason = 'the logged-in user is not staff'
            else:
                from core.models import Student
                student = Student.objects.select_related('batch', 'batch__primary_mentor').get(pk=student_id)
                _, started = start_workflow(student, actor,
                                            W.SOURCE_STAFF_CREATE if created else W.SOURCE_CONVERSION)
                if started:  # a new workflow already uses the current batch mentor
                    return
                reason = 'the student already has a workflow'
        _log_not_started(student_id, reason)
    if batch_changed and not created:
        resync_many(early_workflow_ids(student_ids=[student_id]))


def handle_batch_mentor_changed(batch_id):
    if not is_enabled(get_settings()):
        return
    resync_many(early_workflow_ids(batch_id=batch_id))


def handle_students_batch_updated(students):
    """Bulk batch assignment (queryset.update skips signals): one message per mentor.
    `students`: the updated Student queryset (or a list of ids); read only when the workflow is on."""
    if not is_enabled(get_settings()):
        return
    student_ids = list(students.values_list('pk', flat=True)) if hasattr(students, 'values_list') else students
    resync_many(early_workflow_ids(student_ids=student_ids))
