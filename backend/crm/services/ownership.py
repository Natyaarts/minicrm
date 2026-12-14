"""
Lead ownership transfer that goes with a task ("Also transfer lead ownership to the task assignee").

Each lead moves to ITS OWN worker (LeadTaskItem.assigned_to, falling back to LeadTask.assigned_to; or
Task.assigned_to for a single follow-up task). Leads already owned by their worker are skipped, and so are
DUPLICATE leads (bulk operations never assign duplicates, as in bulk assign).

apply_transfer() moves everything inside one transaction.atomic(): all leads move or none do. It uses
queryset.update(), which skips model signals, so it writes a LeadOwnershipLog row for every moved lead and
creates the notifications itself (one grouped notification per new owner and per previous owner), after commit.

Bulk transfer of EXISTING open tasks (task detail popup button, transfer_task_ownership command):
collect_open_task_pairs() picks the open items / PENDING tasks, applies the skip and conflict rules and returns
pairs that carry their own task, which apply_transfer() then moves with source=bulk_task_transfer and a batch_id.
undo_batch() puts the leads of one batch back.
"""
import logging
import uuid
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


def _split_pair(pair):
    """(lead, worker) or (lead, worker, task, crm_task) -> (lead, worker, refs or None)."""
    if len(pair) > 2:
        return pair[0], pair[1], (pair[2], pair[3] if len(pair) > 3 else None)
    return pair[0], pair[1], None


def _pk(obj):
    """A model instance or a raw id (or None) -> the id."""
    return getattr(obj, 'pk', obj)


def plan_transfer(pairs):
    """
    pairs: iterable of (lead, worker) with Student / User instances (worker may be None), or
    (lead, worker, task, crm_task) when each lead carries its own LeadTask / crm.Task (instances or ids) for the log.
    Returns a dict: moves [(lead, old_owner, new_owner)], skipped_already_owned, skipped_duplicate, skipped_no_worker,
    and refs {lead_pk: (task, crm_task)} for the pairs that carried their own task.
    A lead listed twice keeps its first worker.
    """
    moves = []
    refs = {}
    seen = set()
    skipped_owned = skipped_dup = skipped_no_worker = 0
    for pair in pairs:
        lead, worker, ref = _split_pair(pair)
        if lead is None or lead.pk in seen:
            continue
        seen.add(lead.pk)
        if ref is not None:
            refs[lead.pk] = ref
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
        'refs': refs,
    }


def _plural(n, one, many):
    return one if n == 1 else many


def preview_payload(plan, collected=None):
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
    sk = (collected or {}).get('skipped') or {}
    skipped = plan['skipped_already_owned'] + len(sk.get('already_owned', ()))
    skipped_dup = plan['skipped_duplicate'] + len(sk.get('duplicate', ()))
    skipped_no_worker = plan['skipped_no_worker'] + len(sk.get('no_worker', ()))

    lines = []
    if total:
        parts = ', '.join(f"{r['count']} from {r['name']}" for r in from_rows)
        noun = 'lead' if total == 1 else 'leads'
        lines.append(f"{total} {noun} will move: {parts}.")
    else:
        lines.append('No leads will change owner.')
    payload = {'total': total, 'from_owners': from_rows, 'to_owners': to_rows}

    if collected is not None:
        # Owner NULL and owner outside sales (e.g. a MARKETER) are transferable, but called out on their own lines
        from crm.utils import SALES_SIDE_ROLES
        unassigned = sum(1 for _l, old, _n in plan['moves'] if old is None)
        non_sales = OrderedDict()
        for _l, old, _n in plan['moves']:
            if old is not None and getattr(old, 'role', '') not in SALES_SIDE_ROLES:
                non_sales.setdefault(old.id, [_display_name(old), 0])[1] += 1
        for row in from_rows:
            row['non_sales'] = row['user_id'] in non_sales
        if unassigned:
            lines.append(f"{unassigned} of them {_plural(unassigned, 'has', 'have')} no owner today (Unassigned).")
        if non_sales:
            n = sum(c for _name, c in non_sales.values())
            who = ', '.join(f"{name}: {c}" for name, c in non_sales.values())
            lines.append(f"{n} of them {_plural(n, 'is', 'are')} owned by a non-sales user ({who}).")
        conflicts = len(sk.get('conflicts', ()))
        resolved = len(sk.get('resolved', ()))
        inactive = len(sk.get('inactive', ()))
        converted = len(sk.get('converted', ()))
        out_of_scope = len(sk.get('out_of_scope', ()))
        if conflicts:
            lines.append(f"{conflicts} skipped: also in another open task with a different BDE.")
        if resolved:
            lines.append(f"{resolved} in several open tasks kept with the current owner (the owner is one of their BDEs).")
        if inactive:
            lines.append(f"{inactive} inactive {_plural(inactive, 'lead', 'leads')} skipped.")
        if converted:
            lines.append(f"{converted} converted {_plural(converted, 'lead', 'leads')} skipped.")
        if out_of_scope:
            lines.append(f"{out_of_scope} skipped: the BDE or the current owner is outside your team.")
        if skipped_no_worker:
            lines.append(f"{skipped_no_worker} skipped: no BDE on the task.")
        payload.update({
            'from_unassigned': unassigned,
            'from_non_sales': sum(c for _name, c in non_sales.values()),
            'skipped_conflict': conflicts,
            'resolved_conflict': resolved,
            'skipped_inactive': inactive,
            'skipped_converted': converted,
            'skipped_out_of_scope': out_of_scope,
            'selected_leads': collected.get('selected_leads', 0),
        })
    if skipped:
        lines.append(f"{skipped} already owned by their assignee (skipped).")
    if skipped_dup:
        lines.append(f"{skipped_dup} duplicate lead(s) skipped.")

    payload.update({
        'skipped_already_owned': skipped,
        'skipped_duplicate': skipped_dup,
        'skipped_no_worker': skipped_no_worker,
        'lines': lines,
        'message': ' '.join(lines),
    })
    return payload


def _move_group(new_owner_id, lead_ids):
    """Moves one worker's leads (one UPDATE). Separate function so tests can force a failure mid-way."""
    from core.models import Student
    return Student.objects.filter(pk__in=lead_ids).update(assigned_to_id=new_owner_id)


SOURCE_TASK_TRANSFER = 'task_transfer'
SOURCE_BULK_TASK_TRANSFER = 'bulk_task_transfer'
SOURCE_BULK_UNDO = 'bulk_undo'


def apply_transfer(pairs, changed_by, task=None, crm_task=None, source=SOURCE_TASK_TRANSFER, batch_id=None,
                   notify=True, moves_out=None):
    """
    Moves each lead to its worker, atomically. Must be called with leads re-read inside the caller's
    transaction when possible; the leads are locked and their current owner re-read here anyway.
    pairs: (lead, worker) logged against `task` / `crm_task`, or (lead, worker, task, crm_task) carrying their own.
    source / batch_id go on every LeadOwnershipLog row. notify=False skips the notifications (the caller sends
    them, e.g. once for a whole multi-batch run); moves_out, a list, receives the (lead, old, new) moves.
    Returns the preview payload of what was moved. Raises OwnershipTransferError (everything rolled back).
    """
    from core.models import Student
    from crm.models import LeadOwnershipLog

    pairs = [p for p in pairs if p[0] is not None]
    try:
        with transaction.atomic():
            # Lock the rows and re-read the owner so the log and the skip rule use the real current owner
            locked = {
                s.pk: s for s in Student.objects.select_for_update(of=('self',))
                .select_related('assigned_to').filter(pk__in=[p[0].pk for p in pairs])
            }
            plan = plan_transfer([(locked.get(p[0].pk),) + tuple(p[1:]) for p in pairs])
            refs = plan['refs']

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
                    source=source,
                    task_id=_pk(refs[lead.pk][0] if lead.pk in refs else task),
                    crm_task_id=_pk(refs[lead.pk][1] if lead.pk in refs else crm_task),
                    batch_id=batch_id,
                )
                for lead, old, new in plan['moves']
            ])

            moves = list(plan['moves'])
            if notify:
                transaction.on_commit(lambda: notify_transfer(moves, changed_by))
    except Exception as exc:
        logger.exception('Lead ownership transfer failed; rolled back')
        raise OwnershipTransferError(str(exc)) from exc
    if moves_out is not None:
        moves_out.extend(moves)
    result = preview_payload(plan)
    if batch_id is not None:
        result['batch_id'] = str(batch_id)
    return result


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


# --------------------------------------------------------------------------------------------------------------
# Bulk transfer of existing open tasks: popup button (POST /crm/lead-tasks/{id}/transfer-ownership/) and the
# transfer_task_ownership management command. Moving itself is apply_transfer(); undo is undo_batch().
# --------------------------------------------------------------------------------------------------------------

BULK_CHUNK = 500
_QUERY_CHUNK = 1000


def new_batch_id():
    return uuid.uuid4()


def _chunks(seq, size):
    seq = list(seq)
    for i in range(0, len(seq), size):
        yield seq[i:i + size]


def open_crm_tasks_qs():
    """
    PENDING crm.Tasks that count as open work on a lead (same rule as the report_working_access command):
    assigned, on a lead, not an automatic follow-up, not created by the assignee for themselves
    (created_by NULL, i.e. tasks older than crm 0026, is kept).
    """
    from django.db.models import F, Q
    from crm.models import Task
    return (
        Task.objects.filter(status='PENDING', assigned_to__isnull=False, student__isnull=False)
        .exclude(source=Task.SOURCE_AUTO_FOLLOWUP)
        .filter(Q(created_by__isnull=True) | ~Q(created_by_id=F('assigned_to_id')))
    )


def open_items_qs():
    """Incomplete LeadTaskItems (their worker is item.assigned_to, else task.assigned_to)."""
    from crm.models import LeadTaskItem
    return LeadTaskItem.objects.filter(is_completed=False)


def _converted_status_values():
    """lead_status values meaning converted / enrolled, read-only (crm.utils.get_converted_stage_values may create
    the Converted stage, which a dry run must not do). Compared case-insensitively."""
    from django.db.models import Q
    from crm.models import PipelineStage
    values = {'enrolled', 'converted'}
    for pk, name in PipelineStage.objects.filter(
            Q(name__icontains='convert') | Q(name__icontains='enroll')).values_list('pk', 'name'):
        values.add(str(pk))
        if name:
            values.add(name.strip().lower())
    return values


def transfer_scope_user_ids(user):
    """
    Who `user` may move leads between: None = anyone (superuser, ADMIN, SUPER_ADMIN, the sales head), otherwise
    the user and everyone reporting to them (team leads / managers): the worker AND the current owner must be in
    that set. A lead with no owner today takes nobody's lead away, so only its worker is checked.
    """
    from crm.utils import is_sales_head
    if user is None:
        return None
    if getattr(user, 'is_superuser', False) or getattr(user, 'role', '') in ('SUPER_ADMIN', 'ADMIN') or is_sales_head(user):
        return None
    subordinates = user.get_all_subordinates() if hasattr(user, 'get_all_subordinates') else []
    if not subordinates and hasattr(user, 'hrms_profile') and hasattr(user.hrms_profile, 'subordinates'):
        subordinates = [sub.user for sub in user.hrms_profile.subordinates.select_related('user').all() if sub.user]
    return {user.id} | {s.id for s in subordinates}


def _lead_name(lead):
    return f"{lead.first_name or ''} {lead.last_name or ''}".strip() or (lead.crm_student_id or f"Lead #{lead.pk}")


def collect_open_task_pairs(lead_task_ids=None, lead_ids=None, include_converted=False, owner_ids=None,
                            worker_ids=None, created_before=None, scope_user=None):
    """
    The leads of OPEN work that would move to their worker, with the skip rules applied. Nothing is written.

    Selection: open items of the LeadTasks `lead_task_ids` (crm.Tasks are then not selected), or, without it,
    every open LeadTaskItem plus every open crm.Task (open_crm_tasks_qs). Narrowed by lead_ids, owner_ids
    (current lead owner), worker_ids and created_before (task creation time). Worker = item.assigned_to, else
    task.assigned_to; for a crm.Task its assignee.

    Per lead (first selected task wins for the log), in this order:
      no_worker, inactive, duplicate, converted (unless include_converted), then the conflict check over ALL open
      LeadTaskItems and open crm.Tasks of the lead (not only the selected ones): several different workers ->
      'resolved' when the current owner is one of them (kept, nothing moves), else 'conflicts'.
      already_owned when the owner is the worker; out_of_scope when scope_user may not move it
      (transfer_scope_user_ids). Everything else becomes a pair (lead, worker, lead_task_id, crm_task_id).

    Returns {'pairs': [...], 'skipped': {reason: [dict]}, 'selected_leads': n}.
    """
    from django.contrib.auth import get_user_model
    from django.db.models import Q
    from core.models import Student

    items = open_items_qs()
    crm_tasks = open_crm_tasks_qs()
    if lead_task_ids is not None:
        items = items.filter(task_id__in=list(lead_task_ids))
        crm_tasks = crm_tasks.none()
    if lead_ids is not None:
        items = items.filter(lead_id__in=list(lead_ids))
        crm_tasks = crm_tasks.filter(student_id__in=list(lead_ids))
    if owner_ids is not None:
        items = items.filter(lead__assigned_to_id__in=list(owner_ids))
        crm_tasks = crm_tasks.filter(student__assigned_to_id__in=list(owner_ids))
    if worker_ids is not None:
        worker_ids = list(worker_ids)
        items = items.filter(Q(assigned_to_id__in=worker_ids) | Q(assigned_to__isnull=True, task__assigned_to_id__in=worker_ids))
        crm_tasks = crm_tasks.filter(assigned_to_id__in=worker_ids)
    if created_before is not None:
        items = items.filter(task__created_at__lt=created_before)
        crm_tasks = crm_tasks.filter(created_at__lt=created_before)

    # lead_id -> (worker_id, lead_task_id, crm_task_id): first selected occurrence wins (bulk tasks first)
    selected = OrderedDict()
    for lead_id, item_worker, task_worker, task_id in (
            items.order_by('task_id', 'id').values_list('lead_id', 'assigned_to_id', 'task__assigned_to_id', 'task_id')
            .iterator()):
        if lead_id not in selected:
            selected[lead_id] = (item_worker or task_worker, task_id, None)
    for lead_id, worker_id, crm_task_id in crm_tasks.order_by('id').values_list('student_id', 'assigned_to_id', 'id').iterator():
        if lead_id not in selected:
            selected[lead_id] = (worker_id, None, crm_task_id)

    # Every worker of every open item / task of those leads (conflict check), and the leads themselves
    workers_of = {lead_id: set() for lead_id in selected}
    leads = {}
    for chunk in _chunks(selected.keys(), _QUERY_CHUNK):
        for lead_id, item_worker, task_worker in open_items_qs().filter(lead_id__in=chunk).values_list(
                'lead_id', 'assigned_to_id', 'task__assigned_to_id'):
            if item_worker or task_worker:
                workers_of[lead_id].add(item_worker or task_worker)
        for lead_id, worker_id in open_crm_tasks_qs().filter(student_id__in=chunk).values_list('student_id', 'assigned_to_id'):
            workers_of[lead_id].add(worker_id)
        leads.update(Student.objects.select_related('assigned_to').in_bulk(chunk))

    user_ids = {w for ws in workers_of.values() for w in ws} | {v[0] for v in selected.values() if v[0]}
    users = get_user_model().objects.in_bulk(user_ids)
    converted_values = None if include_converted else _converted_status_values()
    scope = transfer_scope_user_ids(scope_user) if scope_user is not None else None

    skipped = {k: [] for k in ('no_worker', 'inactive', 'duplicate', 'converted', 'conflicts', 'resolved',
                               'already_owned', 'out_of_scope')}
    pairs = []
    for lead_id, (worker_id, task_id, crm_task_id) in selected.items():
        lead = leads.get(lead_id)
        if lead is None:
            continue
        info = {'lead_id': lead.pk, 'name': _lead_name(lead), 'owner_id': lead.assigned_to_id,
                'owner': _display_name(lead.assigned_to), 'task_id': task_id, 'crm_task_id': crm_task_id}
        status_value = str(lead.lead_status or '').strip()
        all_workers = workers_of.get(lead_id) or set()
        if not worker_id:
            skipped['no_worker'].append(info)
        elif not lead.is_active:
            skipped['inactive'].append(info)
        elif status_value.upper() == 'DUPLICATE':
            skipped['duplicate'].append(info)
        elif converted_values is not None and status_value.lower() in converted_values:
            skipped['converted'].append(info)
        elif len(all_workers) > 1:
            info['workers'] = sorted(_display_name(users.get(w)) for w in all_workers)
            info['worker_ids'] = sorted(all_workers)
            skipped['resolved' if lead.assigned_to_id in all_workers else 'conflicts'].append(info)
        elif lead.assigned_to_id == worker_id:
            skipped['already_owned'].append(info)
        elif scope is not None and (worker_id not in scope
                                    or (lead.assigned_to_id is not None and lead.assigned_to_id not in scope)):
            skipped['out_of_scope'].append(info)
        else:
            pairs.append((lead, users.get(worker_id), task_id, crm_task_id))
    return {'pairs': pairs, 'skipped': skipped, 'selected_leads': len(selected)}


def apply_in_batches(pairs, changed_by, batch_id=None, chunk_size=BULK_CHUNK, source=SOURCE_BULK_TASK_TRANSFER):
    """
    apply_transfer() on chunks of `chunk_size` pairs, one transaction per chunk, all under one batch_id.
    Notifications are sent once for the whole run (grouped per new / previous owner), after the last chunk.
    Returns {'batch_id', 'moved', 'batches', 'error'}; on an error the chunks already applied stay applied
    (undo them with undo_batch(batch_id)).
    """
    batch_id = batch_id or new_batch_id()
    all_moves = []
    batches = 0
    error = None
    for chunk in _chunks(pairs, chunk_size):
        try:
            apply_transfer(chunk, changed_by=changed_by, source=source, batch_id=batch_id,
                           notify=False, moves_out=all_moves)
        except OwnershipTransferError as exc:
            error = str(exc)
            break
        batches += 1
    if all_moves:
        transaction.on_commit(lambda: notify_transfer(all_moves, changed_by))
    return {'batch_id': str(batch_id), 'moved': len(all_moves), 'batches': batches, 'error': error,
            'moves': all_moves}


def undo_batch(batch_id, changed_by, apply=False, chunk_size=BULK_CHUNK):
    """
    Puts each lead of a batch back to its old owner, ONLY if its current owner is still the new owner the batch
    gave it (anything changed since is left alone and listed). Dry run unless apply=True. Applied: one transaction
    per chunk, LeadOwnershipLog rows with source bulk_undo under a new batch id, grouped notifications at the end.
    Returns {'found', 'restorable' / 'restored', 'skipped': [dict], 'undo_batch_id'}.
    """
    from django.contrib.auth import get_user_model
    from core.models import Student
    from crm.models import LeadOwnershipLog

    # Last log row per lead in the batch
    logs = OrderedDict()
    for log in LeadOwnershipLog.objects.filter(batch_id=batch_id).order_by('id'):
        logs[log.lead_id] = log
    result = {'found': len(logs), 'skipped': [], 'restored': 0, 'restorable': 0, 'undo_batch_id': None,
              'moves': []}
    if not logs:
        return result

    def split(students, lead_ids):
        ok, bad = [], []
        for lead_id in lead_ids:
            log = logs[lead_id]
            lead = students.get(lead_id)
            if lead is None:
                continue
            if lead.assigned_to_id == log.new_owner_id:
                ok.append((lead, log))
            else:
                bad.append({'lead_id': lead_id, 'name': _lead_name(lead), 'expected_owner_id': log.new_owner_id,
                            'current_owner_id': lead.assigned_to_id, 'current_owner': _display_name(lead.assigned_to)})
        return ok, bad

    if not apply:
        students = {}
        for chunk in _chunks(logs.keys(), _QUERY_CHUNK):
            students.update(Student.objects.select_related('assigned_to').in_bulk(chunk))
        ok, bad = split(students, logs.keys())
        result.update(restorable=len(ok), skipped=bad)
        return result

    undo_id = new_batch_id()
    users = get_user_model().objects.in_bulk({log.old_owner_id for log in logs.values() if log.old_owner_id})
    all_moves = []
    for chunk_ids in _chunks(logs.keys(), chunk_size):
        with transaction.atomic():
            students = Student.objects.select_for_update(of=('self',)).select_related('assigned_to').in_bulk(chunk_ids)
            ok, bad = split(students, chunk_ids)
            groups = OrderedDict()
            for lead, log in ok:
                groups.setdefault(log.old_owner_id, []).append(lead.pk)
            for old_owner_id, lead_ids in groups.items():
                _move_group(old_owner_id, lead_ids)
            LeadOwnershipLog.objects.bulk_create([
                LeadOwnershipLog(lead=lead, old_owner_id=lead.assigned_to_id, new_owner_id=log.old_owner_id,
                                 changed_by=changed_by, source=SOURCE_BULK_UNDO, task_id=log.task_id,
                                 crm_task_id=log.crm_task_id, batch_id=undo_id)
                for lead, log in ok
            ])
        all_moves.extend((lead, lead.assigned_to, users.get(log.old_owner_id)) for lead, log in ok)
        result['skipped'].extend(bad)
    if all_moves:
        transaction.on_commit(lambda: notify_transfer(all_moves, changed_by))
    result.update(restored=len(all_moves), undo_batch_id=str(undo_id) if all_moves else None, moves=all_moves)
    return result
