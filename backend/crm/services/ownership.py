"""
Lead ownership transfer that goes with a task ("Also transfer lead ownership to the task assignee").

Each lead moves to ITS OWN worker (LeadTaskItem.assigned_to, falling back to LeadTask.assigned_to; or
Task.assigned_to for a single follow-up task). Leads already owned by their worker are skipped, and so are
DUPLICATE leads (bulk operations never assign duplicates, as in bulk assign).

apply_transfer() moves everything inside one transaction.atomic(): all leads move or none do. It uses
queryset.update(), which skips model signals, so it writes a LeadOwnershipLog row for every moved lead and
creates the notifications itself (one grouped notification per new owner and per previous owner), after commit.
"""
import logging
from collections import OrderedDict

from django.db import transaction

logger = logging.getLogger(__name__)


class OwnershipTransferError(Exception):
    """The transfer failed and was rolled back."""


def parse_bool(value) -> bool:
    if isinstance(value, bool):
        return value
    if value is None:
        return False
    return str(value).strip().lower() in ('1', 'true', 'yes', 'on')


def _display_name(user):
    if user is None:
        return 'Unassigned'
    return (user.get_full_name() or '').strip() or user.username


def plan_transfer(pairs):
    """
    pairs: iterable of (lead, worker) with Student / User instances (worker may be None).
    Returns a dict: moves [(lead, old_owner, new_owner)], skipped_already_owned, skipped_duplicate, skipped_no_worker.
    A lead listed twice keeps its first worker.
    """
    moves = []
    seen = set()
    skipped_owned = skipped_dup = skipped_no_worker = 0
    for lead, worker in pairs:
        if lead is None or lead.pk in seen:
            continue
        seen.add(lead.pk)
        if worker is None:
            skipped_no_worker += 1
            continue
        if str(lead.lead_status or '').upper() == 'DUPLICATE':
            skipped_dup += 1
            continue
        if lead.assigned_to_id == worker.id:
            skipped_owned += 1
            continue
        moves.append((lead, lead.assigned_to, worker))
    return {
        'moves': moves,
        'skipped_already_owned': skipped_owned,
        'skipped_duplicate': skipped_dup,
        'skipped_no_worker': skipped_no_worker,
    }


def preview_payload(plan):
    """The breakdown shown in the confirmation dialog, e.g. '50 leads will move: 20 from A, 18 from E, 12 from F.'"""
    by_old = OrderedDict()
    by_new = OrderedDict()
    for _lead, old, new in plan['moves']:
        okey = old.id if old else None
        if okey not in by_old:
            by_old[okey] = {'user_id': okey, 'name': _display_name(old), 'count': 0}
        by_old[okey]['count'] += 1
        if new.id not in by_new:
            by_new[new.id] = {'user_id': new.id, 'name': _display_name(new), 'count': 0}
        by_new[new.id]['count'] += 1

    from_rows = sorted(by_old.values(), key=lambda r: (-r['count'], r['name']))
    to_rows = sorted(by_new.values(), key=lambda r: (-r['count'], r['name']))
    total = len(plan['moves'])
    if total:
        parts = ', '.join(f"{r['count']} from {r['name']}" for r in from_rows)
        noun = 'lead' if total == 1 else 'leads'
        message = f"{total} {noun} will move: {parts}."
    else:
        message = 'No leads will change owner.'
    skipped = plan['skipped_already_owned']
    if skipped:
        message += f" {skipped} already owned by their assignee (skipped)."
    if plan['skipped_duplicate']:
        message += f" {plan['skipped_duplicate']} duplicate lead(s) skipped."
    return {
        'total': total,
        'from_owners': from_rows,
        'to_owners': to_rows,
        'skipped_already_owned': skipped,
        'skipped_duplicate': plan['skipped_duplicate'],
        'skipped_no_worker': plan['skipped_no_worker'],
        'message': message,
    }


def _move_group(new_owner_id, lead_ids):
    """Moves one worker's leads (one UPDATE). Separate function so tests can force a failure mid-way."""
    from core.models import Student
    return Student.objects.filter(pk__in=lead_ids).update(assigned_to_id=new_owner_id)


def apply_transfer(pairs, changed_by, task=None, crm_task=None):
    """
    Moves each lead to its worker, atomically. Must be called with leads re-read inside the caller's
    transaction when possible; the leads are locked and their current owner re-read here anyway.
    Returns the preview payload of what was moved. Raises OwnershipTransferError (everything rolled back).
    """
    from core.models import Student
    from crm.models import LeadOwnershipLog

    pairs = [(lead, worker) for lead, worker in pairs if lead is not None]
    try:
        with transaction.atomic():
            # Lock the rows and re-read the owner so the log and the skip rule use the real current owner
            locked = {
                s.pk: s for s in Student.objects.select_for_update()
                .select_related('assigned_to').filter(pk__in=[lead.pk for lead, _ in pairs])
            }
            plan = plan_transfer([(locked.get(lead.pk), worker) for lead, worker in pairs])

            groups = OrderedDict()
            for lead, _old, new in plan['moves']:
                groups.setdefault(new.id, []).append(lead.pk)
            for new_owner_id, lead_ids in groups.items():
                _move_group(new_owner_id, lead_ids)

            LeadOwnershipLog.objects.bulk_create([
                LeadOwnershipLog(
                    lead=lead,
                    old_owner=old,
                    new_owner=new,
                    changed_by=changed_by,
                    source=LeadOwnershipLog.SOURCE_TASK_TRANSFER,
                    task=task,
                    crm_task=crm_task,
                )
                for lead, old, new in plan['moves']
            ])

            moves = list(plan['moves'])
            transaction.on_commit(lambda: notify_transfer(moves, changed_by))
    except Exception as exc:
        logger.exception('Lead ownership transfer failed; rolled back')
        raise OwnershipTransferError(str(exc)) from exc
    return preview_payload(plan)


def notify_transfer(moves, changed_by):
    """
    One grouped 'New Lead Assigned' per new owner, one 'moved' notice per previous owner.
    moves: [(lead, old_owner, new_owner)]; new_owner may be None (bulk unassign: only the old owners hear).
    Used by the task ownership transfer and by both bulk-assign endpoints (run it after commit).
    """
    from notifications.models import Notification

    if not moves:
        return
    by_new = OrderedDict()
    by_old = OrderedDict()
    for lead, old, new in moves:
        if new is not None:
            by_new.setdefault(new.id, (new, []))[1].append(lead)
        if old is not None:
            by_old.setdefault(old.id, (old, []))[1].append((lead, new))

    actor = _display_name(changed_by) if changed_by else 'A manager'

    def lead_name(lead):
        return f"{lead.first_name or ''} {lead.last_name or ''}".strip() or (lead.crm_student_id or f"Lead #{lead.pk}")

    rows = []
    for _uid, (user, leads) in by_new.items():
        if len(leads) == 1:
            message = f"You have been assigned a new lead: {lead_name(leads[0])}."
            target = f"/sales?student={leads[0].pk}"
        else:
            sample = ', '.join(lead_name(l) for l in leads[:5])
            more = f" and {len(leads) - 5} more" if len(leads) > 5 else ''
            message = f"You have been assigned {len(leads)} new leads by {actor}: {sample}{more}."
            target = "/sales"
        rows.append(Notification(user=user, title="New Lead Assigned", message=message,
                                 notification_type='INFO', target_url=target))
    for _uid, (user, items) in by_old.items():
        if len(items) == 1:
            lead, new = items[0]
            message = (f"Your lead {lead_name(lead)} was unassigned by {actor}." if new is None
                       else f"Your lead {lead_name(lead)} was moved to {_display_name(new)} by {actor}.")
        else:
            sample = ', '.join(lead_name(l) for l, _n in items[:5])
            more = f" and {len(items) - 5} more" if len(items) > 5 else ''
            targets = {n.id if n is not None else None for _l, n in items}
            where = 'unassigned' if targets == {None} else 'moved to other executives'
            message = f"{len(items)} of your leads were {where} by {actor}: {sample}{more}."
        rows.append(Notification(user=user, title="Lead Moved", message=message,
                                 notification_type='INFO', target_url="/sales"))
    try:
        # Notification.objects.create per row so post_save hooks (push delivery) still run
        for row in rows:
            row.save()
    except Exception:
        logger.exception('Lead ownership transfer notifications failed')


def bulk_assign_with_log(students, new_owner, changed_by):
    """
    Bulk assign (or unassign, new_owner=None) the leads of the `students` queryset, atomically:
    one UPDATE, one LeadOwnershipLog row per lead whose owner actually changes, and after commit the
    grouped notifications of notify_transfer (one per new owner, one per previous owner).
    queryset.update() skips model signals, which is why the log rows and notifications are written here.
    Returns the number of rows updated (same as the old students.update()).
    """
    from django.contrib.auth import get_user_model
    from crm.models import LeadOwnershipLog

    with transaction.atomic():
        locked = students.select_for_update()
        if new_owner is not None:
            locked = locked.exclude(assigned_to=new_owner)
        else:
            locked = locked.filter(assigned_to__isnull=False)
        changing = list(locked.only('pk', 'assigned_to', 'first_name', 'last_name', 'crm_student_id'))
        updated = students.update(assigned_to=new_owner)
        old_owners = get_user_model().objects.in_bulk({s.assigned_to_id for s in changing if s.assigned_to_id})
        LeadOwnershipLog.objects.bulk_create([
            LeadOwnershipLog(
                lead_id=s.pk, old_owner_id=s.assigned_to_id, new_owner=new_owner,
                changed_by=changed_by, source=LeadOwnershipLog.SOURCE_BULK_ASSIGN,
            )
            for s in changing
        ])
        moves = [(s, old_owners.get(s.assigned_to_id), new_owner) for s in changing]
        transaction.on_commit(lambda: notify_transfer(moves, changed_by))
    return updated
