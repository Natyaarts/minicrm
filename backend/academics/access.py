"""
Who may see, create, edit, delete and move Academic Tasks. Every decision uses request.user from the database
(role, is_superuser, reports_to); nothing is read from the request body or the login response.

Levels:
  ADMIN   - SUPER_ADMIN, ADMIN, Django superuser: see all tasks, assign to any academic staff, edit/delete any.
  MANAGER - ACADEMIC (head), ACADEMIC_COORDINATOR: see tasks they created, tasks assigned to them and tasks of
            their User.reports_to subtree; assign only to academic staff in that subtree; edit/delete tasks they
            created (an ACADEMIC head may also edit tasks in their subtree).
  WORKER  - TEACHER, MENTOR (and the legacy mentor role names the code already treats as mentors): see only
            tasks assigned to them; change status, comment and attach.
  None    - everyone else (SALES, EMPLOYEE, MARKETER, STUDENT, ...): 403 on every endpoint.
"""
from django.contrib.auth import get_user_model
from django.db.models import Q

from .models import AcademicTask

MODULE = 'ACADEMIC_TASKS'

LEVEL_ADMIN = 'ADMIN'
LEVEL_MANAGER = 'MANAGER'
LEVEL_WORKER = 'WORKER'

ADMIN_ROLES = {'SUPER_ADMIN', 'ADMIN'}
MANAGER_ROLES = {'ACADEMIC', 'ACADEMIC_COORDINATOR'}
WORKER_ROLES = {'TEACHER', 'MENTOR'}
# Legacy mentor role strings listed in core.views.MENTOR_ROLES / the mobile MENTOR_ROLES. Not in
# User.ROLE_CHOICES, but may exist on old rows. They are treated as MENTOR (and use MENTOR's RolePermission row).
LEGACY_MENTOR_ROLES = {'HEAD - MENTOR', 'ACADEMIC MENTOR'}
ROLE_ALIASES = {role: 'MENTOR' for role in LEGACY_MENTOR_ROLES}

# Users who can receive an Academic Task. Deliberately excludes SALES-side roles and STUDENT.
ACADEMIC_STAFF_ROLES = MANAGER_ROLES | WORKER_ROLES | LEGACY_MENTOR_ROLES

# Status moves allowed to the assignee of a task (anyone who may edit the task may make any move)
ASSIGNEE_TRANSITIONS = {
    AcademicTask.STATUS_OPEN: {AcademicTask.STATUS_IN_PROGRESS, AcademicTask.STATUS_DONE},
    AcademicTask.STATUS_IN_PROGRESS: {AcademicTask.STATUS_OPEN, AcademicTask.STATUS_DONE},
}


def access_level(user):
    if not user or not getattr(user, 'is_authenticated', False) or not user.is_active:
        return None
    role = getattr(user, 'role', '') or ''
    if user.is_superuser or role in ADMIN_ROLES:
        return LEVEL_ADMIN
    if role in MANAGER_ROLES:
        return LEVEL_MANAGER
    if role in WORKER_ROLES or role in LEGACY_MENTOR_ROLES:
        return LEVEL_WORKER
    return None


def permission_role(user):
    """The role whose RolePermission row applies (legacy mentor names map to MENTOR)."""
    role = getattr(user, 'role', '') or ''
    return ROLE_ALIASES.get(role, role)


def subordinate_ids(user, cache=None):
    """ids of the user's User.reports_to subtree (cycle-safe, excludes the user). Optionally cached per request."""
    if cache is not None and 'subordinate_ids' in cache:
        return cache['subordinate_ids']
    ids = {u.pk for u in user.get_all_subordinates()}
    if cache is not None:
        cache['subordinate_ids'] = ids
    return ids


def visible_tasks(user, cache=None):
    """Every non-deleted task the user may see. Out-of-scope ids are simply absent (=> 404)."""
    qs = AcademicTask.objects.filter(is_deleted=False)
    level = access_level(user)
    if level == LEVEL_ADMIN:
        return qs
    if level == LEVEL_MANAGER:
        subs = subordinate_ids(user, cache)
        return qs.filter(
            Q(assigned_by=user) | Q(assigned_to=user)
            | Q(assigned_to_id__in=subs) | Q(assigned_by_id__in=subs)
        )
    if level == LEVEL_WORKER:
        return qs.filter(assigned_to=user)
    return qs.none()


def assignable_users(user, cache=None):
    """Active academic-staff users this user may assign tasks to (empty for workers and everyone else)."""
    User = get_user_model()
    base = User.objects.filter(is_active=True, role__in=ACADEMIC_STAFF_ROLES)
    level = access_level(user)
    if level == LEVEL_ADMIN:
        return base
    if level == LEVEL_MANAGER:
        return base.filter(pk__in=subordinate_ids(user, cache))
    return base.none()


def can_create(user):
    return access_level(user) in (LEVEL_ADMIN, LEVEL_MANAGER)


def can_edit_task(user, task, cache=None):
    level = access_level(user)
    if level == LEVEL_ADMIN:
        return True
    if level != LEVEL_MANAGER:
        return False
    if task.assigned_by_id == user.pk:
        return True
    if user.role == 'ACADEMIC':
        subs = subordinate_ids(user, cache)
        return task.assigned_to_id in subs or task.assigned_by_id in subs
    return False


def can_delete_task(user, task):
    level = access_level(user)
    if level == LEVEL_ADMIN:
        return True
    return level == LEVEL_MANAGER and task.assigned_by_id == user.pk


def allowed_statuses(user, task, cache=None):
    """Statuses this user may move the task to from its current status."""
    targets = set()
    if can_edit_task(user, task, cache):
        targets |= {s for s, _ in AcademicTask.STATUS_CHOICES}
    if task.assigned_to_id == user.pk:
        targets |= ASSIGNEE_TRANSITIONS.get(task.status, set())
    targets.discard(task.status)
    return targets


def can_delete_attachment(user, attachment):
    return access_level(user) == LEVEL_ADMIN or attachment.uploaded_by_id == user.pk
