"""
Bulk transfer of lead ownership to the workers of EXISTING open tasks (or undo of one such run).

    python manage.py transfer_task_ownership --as-user 1                       # dry run, every open task
    python manage.py transfer_task_ownership --as-user 1 --task 12 --task 15   # only these bulk tasks
    python manage.py transfer_task_ownership --as-user 1 --owner 7 --worker 9 --created-before 2026-11-01
    python manage.py transfer_task_ownership --as-user 1 --apply               # execute
    python manage.py transfer_task_ownership --as-user 1 --undo <batch_id> [--apply]

Dry run by default: nothing is written without --apply. Only OPEN work counts (incomplete LeadTaskItems,
PENDING crm.Tasks that are not automatic follow-ups nor self-created). Each lead moves to its worker
(item.assigned_to, else task.assigned_to). Skipped: duplicates, inactive leads, converted leads (unless
--include-converted), leads already owned by their worker, and leads whose open items / tasks have different
workers (kept with the owner when the owner is one of them, "resolved"). The --as-user is recorded as changed_by
and its team limits apply (team leads: worker and current owner in their team).

--apply moves in batches of 500, one transaction per batch, all under one batch id printed at the end.
--undo puts each lead of a batch back to its old owner only if its owner has not changed since.
All rules live in crm.services.ownership.
"""
import uuid
from collections import Counter
from datetime import datetime, time

from django.contrib.auth import get_user_model
from django.core.management.base import BaseCommand, CommandError
from django.utils import timezone
from django.utils.dateparse import parse_date, parse_datetime

from crm.services.ownership import (
    BULK_CHUNK, _display_name, apply_in_batches, collect_open_task_pairs, undo_batch,
)
from crm.utils import SALES_SIDE_ROLES, can_transfer_lead_ownership

LIST_LIMIT = 50


class Command(BaseCommand):
    help = 'Transfer lead ownership to the workers of existing open tasks (dry run unless --apply), or --undo a run.'

    def add_arguments(self, parser):
        parser.add_argument('--as-user', type=int, required=True, help='User id recorded as changed_by (required).')
        parser.add_argument('--apply', action='store_true', help='Execute. Without it nothing is written.')
        parser.add_argument('--task', type=int, action='append', help='LeadTask id (repeatable). Only these bulk tasks.')
        parser.add_argument('--owner', type=int, action='append', help='Current lead owner id (repeatable).')
        parser.add_argument('--worker', type=int, action='append', help='Worker id (repeatable).')
        parser.add_argument('--created-before', help='Only tasks created before this date / datetime (YYYY-MM-DD).')
        parser.add_argument('--include-converted', action='store_true', help='Also move converted / enrolled leads.')
        parser.add_argument('--undo', metavar='BATCH_ID', help='Undo the run with this batch id.')
        parser.add_argument('--batch-size', type=int, default=BULK_CHUNK, help='Leads per transaction (default 500).')

    def handle(self, *args, **options):
        user = get_user_model().objects.filter(pk=options['as_user']).first()
        if user is None:
            raise CommandError(f"User {options['as_user']} not found.")
        if not can_transfer_lead_ownership(user):
            raise CommandError(f'User {user.username} may not transfer lead ownership (managers and admins only).')
        if options['batch_size'] < 1:
            raise CommandError('--batch-size must be at least 1.')

        if options.get('undo'):
            return self._undo(options['undo'], user, options['apply'], options['batch_size'])

        created_before = None
        if options.get('created_before'):
            created_before = self._parse_when(options['created_before'])

        collected = collect_open_task_pairs(
            lead_task_ids=options.get('task'),
            include_converted=options['include_converted'],
            owner_ids=options.get('owner'),
            worker_ids=options.get('worker'),
            created_before=created_before,
            scope_user=user,
        )
        pairs = collected['pairs']
        self._report(collected, apply=options['apply'])
        if not options['apply']:
            self.stdout.write('DRY RUN: nothing was saved. Add --apply to execute.')
            return
        if not pairs:
            self.stdout.write('Nothing to move.')
            return

        result = apply_in_batches(pairs, changed_by=user, chunk_size=options['batch_size'])
        self.stdout.write(f"Moved {result['moved']} lead(s) in {result['batches']} batch(es).")
        if result['error']:
            self.stderr.write(f"Stopped on an error (that batch was rolled back, earlier ones kept): {result['error']}")
        self.stdout.write(f"Batch id: {result['batch_id']}")
        self.stdout.write(f"Undo with: python manage.py transfer_task_ownership --as-user {user.pk} "
                          f"--undo {result['batch_id']} --apply")

    @staticmethod
    def _parse_when(value):
        dt = parse_datetime(value)
        if dt is None:
            d = parse_date(value)
            if d is None:
                raise CommandError(f'--created-before: cannot read "{value}" (use YYYY-MM-DD).')
            dt = datetime.combine(d, time.min)
        if timezone.is_naive(dt):
            dt = timezone.make_aware(dt)
        return dt

    def _report(self, collected, apply):
        pairs = collected['pairs']
        skipped = collected['skipped']
        self.stdout.write(('APPLY' if apply else 'DRY RUN') + ' - transfer lead ownership to open-task workers')
        self.stdout.write(f"Leads in selected open tasks: {collected['selected_leads']}")
        self.stdout.write(f"Will move: {len(pairs)}")

        def owner_label(owner):
            if owner is None:
                return 'Unassigned (no owner)'
            if getattr(owner, 'role', '') not in SALES_SIDE_ROLES:
                return f"{_display_name(owner)} (non-sales: {owner.role})"
            return _display_name(owner)

        breakdown = Counter((owner_label(lead.assigned_to), _display_name(worker)) for lead, worker, _t, _c in pairs)
        if breakdown:
            self.stdout.write('Owner -> worker:')
            for (old, new), n in sorted(breakdown.items(), key=lambda kv: (-kv[1], kv[0])):
                self.stdout.write(f"  {old} -> {new}: {n}")
        unassigned = sum(1 for lead, *_ in pairs if lead.assigned_to is None)
        non_sales = sum(1 for lead, *_ in pairs
                        if lead.assigned_to is not None and getattr(lead.assigned_to, 'role', '') not in SALES_SIDE_ROLES)
        if unassigned:
            self.stdout.write(f"  of which owner NULL today: {unassigned}")
        if non_sales:
            self.stdout.write(f"  of which owner is not a sales user: {non_sales}")

        labels = [
            ('conflicts', 'conflict (different workers, owner not one of them)'),
            ('resolved', 'resolved (several workers, owner is one of them: kept)'),
            ('already_owned', 'already owned by their worker'),
            ('duplicate', 'duplicate'),
            ('inactive', 'inactive'),
            ('converted', 'converted (use --include-converted)'),
            ('no_worker', 'no worker on the task'),
            ('out_of_scope', 'outside the --as-user team'),
        ]
        total_skipped = sum(len(v) for v in skipped.values())
        self.stdout.write(f"Skipped: {total_skipped}")
        for key, label in labels:
            if skipped[key]:
                self.stdout.write(f"  {label}: {len(skipped[key])}")
        if skipped['conflicts']:
            shown = skipped['conflicts'][:LIST_LIMIT]
            self.stdout.write(f"Conflicts (first {len(shown)} of {len(skipped['conflicts'])}):")
            for c in shown:
                self.stdout.write(f"  lead {c['lead_id']} {c['name']}: owner {c['owner']}; workers {', '.join(c['workers'])}")

    def _undo(self, raw_batch_id, user, apply, batch_size):
        try:
            batch_id = uuid.UUID(str(raw_batch_id))
        except ValueError:
            raise CommandError(f'--undo: "{raw_batch_id}" is not a batch id (UUID).')
        result = undo_batch(batch_id, changed_by=user, apply=apply, chunk_size=batch_size)
        if not result['found']:
            raise CommandError(f'No ownership log rows with batch id {batch_id}.')
        self.stdout.write(('APPLY' if apply else 'DRY RUN') + f' - undo batch {batch_id}')
        self.stdout.write(f"Leads in batch: {result['found']}")
        if apply:
            self.stdout.write(f"Restored: {result['restored']}")
        else:
            self.stdout.write(f"Will restore: {result['restorable']}")
        self.stdout.write(f"Skipped (owner changed since): {len(result['skipped'])}")
        for s in result['skipped'][:LIST_LIMIT]:
            self.stdout.write(f"  lead {s['lead_id']} {s['name']}: now owned by {s['current_owner']}")
        if apply:
            if result['undo_batch_id']:
                self.stdout.write(f"Undo batch id: {result['undo_batch_id']}")
        else:
            self.stdout.write('DRY RUN: nothing was saved. Add --apply to execute.')
