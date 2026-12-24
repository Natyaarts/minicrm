"""
Who may see and move enrollment workflows. Every decision uses request.user from the database (role,
is_superuser, reports_to) plus EnrollmentSettings and the student's CURRENT batch; nothing from URL parameters.

  Admin            SUPER_ADMIN, ADMIN, Django superuser: see all, do every move, cancel, start manually, settings.
  Admin Lead       users in EnrollmentSettings.academic_admin_leads: see all; steps 4-5 (from MENTOR_COMPLETED).
  Academics team   ACADEMIC, ACADEMIC_COORDINATOR: see all; the last step (HANDED_OVER -> ONBOARDING_COMPLETED),
                   which Admins may also do. Admin Leads and mentors without one of these roles may not.
  Mentor side      the student's batch primary / secondary mentor, and anyone they report to (User.reports_to,
                   any depth): see those students; steps 2-3 (PENDING_MENTOR / MENTOR_CONTACTED).
  Everyone else    (STUDENT, inactive users, unrelated staff): nothing.
"""
from django.db.models import Q

from .models import EnrollmentSettings, EnrollmentWorkflow as W

ADMIN_ROLES = {'SUPER_ADMIN', 'ADMIN'}
ACADEMICS_TEAM_ROLES = {'ACADEMIC', 'ACADEMIC_COORDINATOR'}

MENTOR_MOVES = {
    W.STAGE_PENDING_MENTOR: {W.STAGE_MENTOR_CONTACTED, W.STAGE_MENTOR_COMPLETED},
    W.STAGE_MENTOR_CONTACTED: {W.STAGE_MENTOR_COMPLETED},
}
ADMIN_LEAD_MOVES = {
    W.STAGE_MENTOR_COMPLETED: {W.STAGE_ADMIN_CONTACTED, W.STAGE_ORIENTATION_COMPLETED},
    W.STAGE_ADMIN_CONTACTED: {W.STAGE_ORIENTATION_COMPLETED},
}
ACADEMICS_MOVES = {
    W.STAGE_HANDED_OVER: {W.STAGE_ONBOARDING_COMPLETED},
}
CANCELLABLE_STAGES = {s for s, _ in W.STAGE_CHOICES} - set(W.FINAL_STAGES)


def _active(user):
    return bool(user and getattr(user, 'is_authenticated', False) and user.is_active)


def _role(user):
    return str(getattr(user, 'role', '') or '').upper().strip()


def is_admin(user):
    return _active(user) and (user.is_superuser or _role(user) in ADMIN_ROLES)


def admin_lead_ids(settings_obj=None):
    settings_obj = settings_obj if settings_obj is not None else EnrollmentSettings.current()
    if settings_obj is None:
        return set()
    return set(settings_obj.academic_admin_leads.filter(is_active=True).values_list('pk', flat=True))


def is_admin_lead(user, cache=None):
    if not _active(user):
        return False
    ids = _cached(cache, 'admin_lead_ids', admin_lead_ids)
    return user.pk in ids


def is_academics_team(user):
    return _active(user) and _role(user) in ACADEMICS_TEAM_ROLES


def _cached(cache, key, fn):
    if cache is None:
        return fn()
    if key not in cache:
        cache[key] = fn()
    return cache[key]


def mentor_scope_ids(user, cache=None):
    """The user plus everyone in their reports_to subtree (cycle-safe)."""
    def compute():
        return {user.pk} | {u.pk for u in user.get_all_subordinates()}
    return _cached(cache, 'mentor_scope_ids', compute)


def sees_all(user, cache=None):
    return is_admin(user) or is_admin_lead(user, cache) or is_academics_team(user)


def visible_workflows(user, cache=None):
    qs = (W.objects
          .select_related('student', 'student__batch', 'student__batch__primary_mentor', 'mentor',
                          'student__course', 'student__batch__course', 'student__program_type',
                          'mentor_contacted_by', 'mentor_completed_by', 'admin_contacted_by',
                          'orientation_completed_by', 'onboarding_completed_by', 'cancelled_by')
          .prefetch_related('student__batch__secondary_mentors'))
    if not _active(user) or _role(user) == 'STUDENT':
        return qs.none()
    if sees_all(user, cache):
        return qs
    scope = mentor_scope_ids(user, cache)
    ids = W.objects.filter(
        Q(student__batch__primary_mentor_id__in=scope) | Q(student__batch__secondary_mentors__id__in=scope)
    ).values('pk')
    return qs.filter(pk__in=ids)


def is_mentor_side(user, workflow, cache=None):
    """The user is the student's batch primary / secondary mentor, or one of their managers."""
    if not _active(user) or _role(user) == 'STUDENT':
        return False
    batch = workflow.student.batch
    if batch is None:
        return False
    scope = mentor_scope_ids(user, cache)
    if batch.primary_mentor_id in scope:
        return True
    # .all() so a list view's prefetch_related('student__batch__secondary_mentors') is used (no N+1)
    return any(m.pk in scope for m in batch.secondary_mentors.all())


def allowed_moves(user, workflow, cache=None):
    """Stages this user may move the workflow to from its current stage (HANDED_OVER is never manual)."""
    if not _active(user):
        return set()
    stage = workflow.stage
    targets = set()
    admin = is_admin(user)
    if stage in MENTOR_MOVES and (admin or is_mentor_side(user, workflow, cache)):
        targets |= MENTOR_MOVES[stage]
    if stage in ADMIN_LEAD_MOVES and (admin or is_admin_lead(user, cache)):
        targets |= ADMIN_LEAD_MOVES[stage]
    if stage in ACADEMICS_MOVES and (admin or is_academics_team(user)):
        targets |= ACADEMICS_MOVES[stage]
    if admin and stage in CANCELLABLE_STAGES:
        targets.add(W.STAGE_CANCELLED)
    return targets


def action_queryset(user, cache=None):
    """Workflows waiting for THIS user to act (used by needs_action=true and pending_count)."""
    visible = visible_workflows(user, cache)
    conditions = Q(pk__in=[])
    if is_admin(user) or is_admin_lead(user, cache):
        conditions |= Q(stage__in=list(ADMIN_LEAD_MOVES))
    if is_admin(user):
        conditions |= Q(stage__in=list(MENTOR_MOVES))
    else:
        scope = mentor_scope_ids(user, cache) if _active(user) else set()
        if scope:
            mentor_ids = W.objects.filter(
                Q(student__batch__primary_mentor_id__in=scope) | Q(student__batch__secondary_mentors__id__in=scope)
            ).values('pk')
            conditions |= Q(stage__in=list(MENTOR_MOVES), pk__in=mentor_ids)
    return visible.filter(conditions)
