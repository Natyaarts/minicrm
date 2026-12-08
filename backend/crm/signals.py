
from django.db import transaction
from django.db.models.signals import pre_save, post_save
from django.dispatch import receiver

from core.models import Student
from crm.services.meta_capi import queue_meta_event
import uuid


STATUS_EVENTS = {
    "FOLLOW_UP": "Contacted",
    "PAYMENT_PENDING": "QualifiedLead",
}

QUALITY_EVENTS = {
    "QUALITY": "QualityLead",
    "FAKE": "JunkLead",
}


@receiver(pre_save, sender=Student)
def remember_old_values(sender, instance, **kwargs):
    old = None

    if instance.pk:
        old = (
            Student.objects.filter(pk=instance.pk)
            .values("lead_status", "lead_quality", "assigned_to_id")
            .first()
        )

    instance._old_status = old["lead_status"] if old else None
    instance._old_quality = old["lead_quality"] if old else None
    instance._old_assigned_to_id = old["assigned_to_id"] if old else None
    instance._had_row = bool(old)


@receiver(post_save, sender=Student)
def log_ownership_change(sender, instance, created, raw=False, **kwargs):
    """
    LeadOwnershipLog row for every owner change made through Student.save() (edit form, admin, imports...).
    Callers may set instance._ownership_source / _ownership_changed_by / _ownership_task before saving.
    queryset.update() paths (bulk assign, task transfer) skip signals and write their rows explicitly.
    """
    if raw or created or not getattr(instance, "_had_row", False):
        return
    update_fields = kwargs.get("update_fields")
    if update_fields is not None and not ({"assigned_to", "assigned_to_id"} & set(update_fields)):
        return
    old_owner_id = getattr(instance, "_old_assigned_to_id", None)
    if old_owner_id == instance.assigned_to_id:
        return
    from crm.models import LeadOwnershipLog
    LeadOwnershipLog.objects.create(
        lead=instance,
        old_owner_id=old_owner_id,
        new_owner_id=instance.assigned_to_id,
        changed_by=getattr(instance, "_ownership_changed_by", None),
        source=getattr(instance, "_ownership_source", None) or LeadOwnershipLog.SOURCE_OTHER,
        task=getattr(instance, "_ownership_task", None),
    )
    # The next save of this same object compares against the new owner
    instance._old_assigned_to_id = instance.assigned_to_id


@receiver(post_save, sender=Student)
def sync_to_meta(sender, instance, created, **kwargs):
    if not instance.meta_lead_id:
        return

    events = []

    # Lead creation: use the same key as perform_create()
    if created:
        events.append(
            ("Lead", f"lead:student:{instance.pk}")
        )

    # Only send events for actual status changes
    elif instance.lead_status != getattr(instance, "_old_status", None):
        name = STATUS_EVENTS.get(instance.lead_status)
        if name:
            events.append((
                name,
                f"status:student:{instance.pk}:{uuid.uuid4()}",
            ))

    # Only send events for actual quality changes
    if instance.lead_quality != getattr(instance, "_old_quality", None):
        name = QUALITY_EVENTS.get(instance.lead_quality)
        if name:
            events.append((
                name,
                f"quality:student:{instance.pk}:{uuid.uuid4()}",
            ))

    for event_name, idempotency_key in events:
        transaction.on_commit(
            lambda name=event_name, key=idempotency_key: queue_meta_event(
                student=instance,
                event_name=name,
                action_source="other",
                idempotency_key=key,
            )
        )
