"""
Read-only report: how many leads each user gains WORKING ACCESS to (open task on a lead someone else owns).

Run it on production before deploying the working-access feature:

    python manage.py report_working_access
    python manage.py report_working_access --user 42 --details

Columns (counts of distinct leads the user does NOT own):
  old_tasks     PENDING crm.Task assigned to the user with created_by NULL (created before crm 0026)
  new_tasks     PENDING crm.Task assigned to the user, created by someone else
  bulk_tasks    open LeadTaskItem whose worker is the user
  total         distinct leads over the three sources (what the user will be able to open)
  only_old      leads reached ONLY through old tasks (access that appears just because of the deploy)

Same rules as crm.utils.working_access_lead_ids: the user's own tasks and automatic follow-ups from their
own calls never count. Nothing is written to the database.
"""
from collections import defaultdict

from django.contrib.auth import get_user_model
from django.core.management.base import BaseCommand
from django.db.models import F, Q

from crm.models import LeadTaskItem, Task


class Command(BaseCommand):
    help = 'Read-only: leads each user gains working access to, split into old tasks (created_by NULL) and new ones.'

    def add_arguments(self, parser):
        parser.add_argument('--user', type=int, help='Only this user id.')
        parser.add_argument('--details', action='store_true',
                            help='Also list the lead ids reached only through old tasks.')

    def handle(self, *args, **options):
        only_user = options.get('user')

        tasks = (
            Task.objects.filter(status='PENDING', assigned_to__isnull=False, student__isnull=False)
            .exclude(source=Task.SOURCE_AUTO_FOLLOWUP)
            # NULL-safe: keep created_by NULL (old tasks) and unassigned leads
            .filter(Q(created_by__isnull=True) | ~Q(created_by_id=F('assigned_to_id')))
            # Leads the assignee already owns give no extra access
            .filter(Q(student__assigned_to__isnull=True) | ~Q(student__assigned_to_id=F('assigned_to_id')))
        )
        items = (
            LeadTaskItem.objects.filter(is_completed=False)
            .filter(Q(assigned_to__isnull=False) | Q(task__assigned_to__isnull=False))
        )
        if only_user:
            tasks = tasks.filter(assigned_to_id=only_user)
            items = items.filter(Q(assigned_to_id=only_user) | Q(assigned_to__isnull=True, task__assigned_to_id=only_user))

        old = defaultdict(set)
        new = defaultdict(set)
        bulk = defaultdict(set)
        for user_id, lead_id, created_by_id in tasks.values_list('assigned_to_id', 'student_id', 'created_by_id').iterator():
            (old if created_by_id is None else new)[user_id].add(lead_id)
        for item_worker, task_worker, lead_id, owner_id in items.values_list(
                'assigned_to_id', 'task__assigned_to_id', 'lead_id', 'lead__assigned_to_id').iterator():
            worker = item_worker or task_worker
            if worker and worker != owner_id and (not only_user or worker == only_user):
                bulk[worker].add(lead_id)

        user_ids = sorted(set(old) | set(new) | set(bulk))
        if not user_ids:
            self.stdout.write('No user gains working access to any lead.')
            return
        users = get_user_model().objects.in_bulk(user_ids)

        header = f"{'user_id':>7}  {'username':<24} {'role':<12} {'old_tasks':>9} {'new_tasks':>9} {'bulk_tasks':>10} {'total':>6} {'only_old':>8}"
        self.stdout.write(header)
        self.stdout.write('-' * len(header))
        totals = defaultdict(int)
        all_leads, all_only_old = set(), set()
        rows = []
        for uid in user_ids:
            total = old[uid] | new[uid] | bulk[uid]
            only_old = old[uid] - new[uid] - bulk[uid]
            rows.append((uid, total, only_old))
            u = users.get(uid)
            self.stdout.write(
                f"{uid:>7}  {(u.username if u else '?')[:24]:<24} {(getattr(u, 'role', '') or '')[:12]:<12} "
                f"{len(old[uid]):>9} {len(new[uid]):>9} {len(bulk[uid]):>10} {len(total):>6} {len(only_old):>8}"
            )
            totals['old'] += len(old[uid])
            totals['new'] += len(new[uid])
            totals['bulk'] += len(bulk[uid])
            all_leads |= total
            all_only_old |= only_old
        self.stdout.write('-' * len(header))
        self.stdout.write(
            f"Users: {len(user_ids)}. User-lead pairs: old_tasks {totals['old']}, new_tasks {totals['new']}, "
            f"bulk_tasks {totals['bulk']}. Distinct leads: {len(all_leads)} in total, "
            f"{len(all_only_old)} reachable only through old tasks."
        )
        if options.get('details'):
            for uid, _total, only_old in rows:
                if only_old:
                    self.stdout.write(f"user {uid} only_old lead ids: {', '.join(str(i) for i in sorted(only_old))}")
