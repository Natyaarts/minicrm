"""
Receivers for the enrollment workflow. They never run a query and never raise during a save:

- post_init remembers the loaded lead_status / batch_id (Student) and primary_mentor_id (Batch) from the
  instance's own __dict__ (no query, never touches a deferred field);
- post_save compares, and only when something relevant changed schedules the real work with
  transaction.on_commit, i.e. after the student / batch row is committed. That work catches and logs every
  error, so it can never block or roll back the save, and never runs if the save is rolled back.
- request_started / request_finished keep the current request context (enrollment.context).

queryset.update() skips signals; the one such path in the app (BatchViewSet.bulk_add_students) calls
enrollment.hooks.students_batch_updated explicitly.
"""
import logging

from django.core.signals import request_finished, request_started
from django.db import transaction
from django.db.models.signals import post_init, post_save
from django.dispatch import receiver

from core.models import Batch, Student

from . import context

logger = logging.getLogger(__name__)

_MISSING = object()

request_started.connect(context.on_request_started, dispatch_uid='enrollment_request_started')
request_finished.connect(context.on_request_finished, dispatch_uid='enrollment_request_finished')


def _loaded(instance, field):
    return instance.__dict__.get(field, _MISSING)


def _field_saved(update_fields, *names):
    return update_fields is None or bool(set(names) & set(update_fields))


@receiver(post_init, sender=Student, dispatch_uid='enrollment_student_post_init')
def remember_student_values(sender, instance, **kwargs):
    instance._enrollment_loaded_status = _loaded(instance, 'lead_status')
    instance._enrollment_loaded_batch_id = _loaded(instance, 'batch_id')


@receiver(post_save, sender=Student, dispatch_uid='enrollment_student_post_save')
def student_saved(sender, instance, created, raw=False, update_fields=None, **kwargs):
    if raw:
        return
    try:
        old_status = getattr(instance, '_enrollment_loaded_status', _MISSING)
        old_batch_id = getattr(instance, '_enrollment_loaded_batch_id', _MISSING)
        new_status = _loaded(instance, 'lead_status')
        new_batch_id = _loaded(instance, 'batch_id')

        status_changed = new_status is not _MISSING and _field_saved(update_fields, 'lead_status') and (
            created or (old_status is not _MISSING and old_status != new_status))
        batch_changed = (not created and new_batch_id is not _MISSING and old_batch_id is not _MISSING
                         and _field_saved(update_fields, 'batch', 'batch_id') and old_batch_id != new_batch_id)

        # The next save of this same object compares against what was just saved
        if new_status is not _MISSING:
            instance._enrollment_loaded_status = new_status
        if new_batch_id is not _MISSING:
            instance._enrollment_loaded_batch_id = new_batch_id

        if not (status_changed or batch_changed):
            return
        ctx = context.snapshot()
        student_id = instance.pk
        old = None if old_status is _MISSING else old_status
        new = None if new_status is _MISSING else new_status

        def run():
            try:
                from .services import handle_student_saved
                handle_student_saved(student_id, created, status_changed, old, new, batch_changed, ctx)
            except Exception:
                logger.exception('enrollment: workflow update failed for student %s (save not affected)',
                                 student_id)

        transaction.on_commit(run)
    except Exception:
        logger.exception('enrollment: student post_save receiver failed (save not affected)')


@receiver(post_init, sender=Batch, dispatch_uid='enrollment_batch_post_init')
def remember_batch_values(sender, instance, **kwargs):
    instance._enrollment_loaded_primary_mentor_id = _loaded(instance, 'primary_mentor_id')


@receiver(post_save, sender=Batch, dispatch_uid='enrollment_batch_post_save')
def batch_saved(sender, instance, created, raw=False, update_fields=None, **kwargs):
    if raw or created:
        return
    try:
        old = getattr(instance, '_enrollment_loaded_primary_mentor_id', _MISSING)
        new = _loaded(instance, 'primary_mentor_id')
        if new is not _MISSING:
            instance._enrollment_loaded_primary_mentor_id = new
        if old is _MISSING or new is _MISSING or old == new:
            return
        if not _field_saved(update_fields, 'primary_mentor', 'primary_mentor_id'):
            return
        batch_id = instance.pk

        def run():
            try:
                from .services import handle_batch_mentor_changed
                handle_batch_mentor_changed(batch_id)
            except Exception:
                logger.exception('enrollment: mentor resync failed for batch %s (save not affected)', batch_id)

        transaction.on_commit(run)
    except Exception:
        logger.exception('enrollment: batch post_save receiver failed (save not affected)')
