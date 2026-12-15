"""Audit log rows for Academic Tasks (AcademicTaskHistory)."""
from datetime import date, datetime

from .models import AcademicTaskHistory


def _json_value(value):
    if isinstance(value, (datetime, date)):
        return value.isoformat()
    if hasattr(value, 'pk'):
        return value.pk
    return value


def record(task, actor, action, old=None, new=None):
    return AcademicTaskHistory.objects.create(
        task=task,
        actor=actor if (actor is not None and actor.is_authenticated) else None,
        action=action,
        old_values={k: _json_value(v) for k, v in (old or {}).items()},
        new_values={k: _json_value(v) for k, v in (new or {}).items()},
    )
