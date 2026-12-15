"""
Create the default RolePermission rows for module ACADEMIC_TASKS. Idempotent: an existing row (role, module)
is NEVER changed, so permissions edited later in the admin are kept.

    python manage.py seed_academic_task_permissions            # create missing rows
    python manage.py seed_academic_task_permissions --dry-run  # show what would be created
"""
from django.core.management.base import BaseCommand

from users.models import RolePermission

MODULE = 'ACADEMIC_TASKS'
FULL = {'can_view': True, 'can_add': True, 'can_edit': True, 'can_delete': True}
VIEW_EDIT = {'can_view': True, 'can_add': False, 'can_edit': True, 'can_delete': False}

DEFAULTS = {
    'ADMIN': FULL,
    'ACADEMIC': FULL,
    'ACADEMIC_COORDINATOR': FULL,
    'TEACHER': VIEW_EDIT,
    'MENTOR': VIEW_EDIT,
}


def seed(dry_run=False, write=print):
    created = []
    for role, flags in DEFAULTS.items():
        if RolePermission.objects.filter(role=role, module=MODULE).exists():
            write(f"exists   {role} / {MODULE} (left unchanged)")
            continue
        if dry_run:
            write(f"[dry-run] would create {role} / {MODULE} {flags}")
            continue
        _, was_created = RolePermission.objects.get_or_create(role=role, module=MODULE, defaults=flags)
        if was_created:
            created.append(role)
            write(f"created  {role} / {MODULE} {flags}")
    return created


class Command(BaseCommand):
    help = 'Create missing RolePermission rows for ACADEMIC_TASKS (never overwrites existing rows).'

    def add_arguments(self, parser):
        parser.add_argument('--dry-run', action='store_true')

    def handle(self, *args, **options):
        seed(dry_run=options['dry_run'], write=self.stdout.write)
