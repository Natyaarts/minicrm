"""
Explicit entry points for code paths that skip model signals (queryset.update()). Each one never raises, runs
no query when called, and does its work after the surrounding transaction commits.
"""
import logging

from django.db import transaction

logger = logging.getLogger(__name__)


def students_batch_updated(students):
    """After `students.update(batch=...)` (BatchViewSet.bulk_add_students): follow the new batch mentor for
    early-stage workflows, one message per mentor. `students` is the (lazy) queryset that was updated."""
    def run():
        try:
            from .services import handle_students_batch_updated
            handle_students_batch_updated(students)
        except Exception:
            logger.exception('enrollment: bulk batch resync failed (assignment not affected)')

    try:
        transaction.on_commit(run)
    except Exception:
        logger.exception('enrollment: could not schedule the bulk batch resync (assignment not affected)')
