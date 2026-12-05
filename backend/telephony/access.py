"""Who may use Smartflo, and which leads they may call."""
from django.conf import settings
from django.db.models import Q

from .models import SALES_ROLES, TelephonyAgent, is_sales_role, is_super_admin

ADMIN_CALLER_ID_MODES = ('owner', 'own')


def feature_enabled():
    return bool(getattr(settings, 'SMARTFLO_ENABLED', False))


def enabled_agent_for(user):
    """The user's enabled TelephonyAgent, or None. Mentors and other non-sales roles always get None."""
    if not user or not user.is_authenticated or not is_sales_role(user):
        return None
    return TelephonyAgent.objects.filter(user=user, is_enabled=True).first()


def caller_id_for(user, agent, lead):
    """(caller_id E.164, None) or (None, error message) for a click-to-call by `user` to `lead`.

    Salespeople: always their own Smartflo number (unchanged).
    SUPER_ADMIN (emergency calling), SMARTFLO_ADMIN_CALLER_ID_MODE:
      'owner' (default): the lead owner's Smartflo number, i.e. the number the lead already knows; if the owner
                         has no enabled number, the superadmin's own number; otherwise refused.
      'own':             the superadmin's own number; refused if they have none.
    """
    if not is_super_admin(user):
        if agent.did_number:
            return agent.did_number, None
        return None, 'Your Smartflo number is not set. Please contact your admin.'

    mode = str(getattr(settings, 'SMARTFLO_ADMIN_CALLER_ID_MODE', 'owner') or 'owner').lower().strip()
    if mode not in ADMIN_CALLER_ID_MODES:
        mode = 'owner'
    if mode == 'owner':
        owner = lead.assigned_to
        owner_agent = None
        if owner is not None and owner.pk != user.pk and is_sales_role(owner):
            owner_agent = (TelephonyAgent.objects.filter(user=owner, is_enabled=True)
                           .exclude(did_number__isnull=True).exclude(did_number='').first())
        if owner_agent:
            return owner_agent.did_number, None
        if agent.did_number:
            return agent.did_number, None
        return None, ("This lead's owner has no Smartflo number and you have no Smartflo number of your own, "
                      "so there is no number to show the lead. Ask an admin to set one.")
    if agent.did_number:
        return agent.did_number, None
    return None, 'You have no Smartflo number of your own (SMARTFLO_ADMIN_CALLER_ID_MODE=own).'


def owner_caller_id_user_ids(user):
    """For a SUPER_ADMIN: ids of the lead owners whose number caller_id_for would use (empty in 'own' mode)."""
    mode = str(getattr(settings, 'SMARTFLO_ADMIN_CALLER_ID_MODE', 'owner') or 'owner').lower().strip()
    if mode == 'own':
        return []
    rows = (TelephonyAgent.objects.filter(is_enabled=True).exclude(did_number__isnull=True).exclude(did_number='')
            .exclude(user=user).values_list('user_id', 'user__role'))
    return sorted(uid for uid, role in rows if str(role or '').upper().strip() in SALES_ROLES)


def visible_leads(user):
    """
    Leads this user may call. Mirrors the sales branch of core.views.StudentViewSet.get_queryset
    (section filter, own leads for non-managers, team for TEAM_LEAD); admins see all.
    """
    from core.models import Student
    from crm.utils import check_is_sales_manager

    qs = Student.objects.filter(is_active=True)
    if user.is_superuser or user.role in ('SUPER_ADMIN', 'ADMIN'):
        return qs

    user_section = getattr(user, 'sales_section', 'BOTH')
    if user_section and user_section != 'BOTH':
        qs = qs.filter(Q(assigned_to__sales_section=user_section) | Q(sales_section=user_section))

    if not check_is_sales_manager(user):
        return qs.filter(assigned_to=user)
    if user.role == 'TEAM_LEAD':
        subordinates = user.get_all_subordinates() if hasattr(user, 'get_all_subordinates') else []
        if not subordinates and hasattr(user, 'hrms_profile') and hasattr(user.hrms_profile, 'subordinates'):
            subordinates = [s.user for s in user.hrms_profile.subordinates.select_related('user').all() if s.user]
        if subordinates:
            qs = qs.filter(assigned_to_id__in=[user.id] + [s.id for s in subordinates])
    return qs


def callable_leads(user):
    """
    Leads this user may click-to-call: visible_leads plus, for sales users, the leads in lead-task items assigned
    to them (re-marketing tasks hand out leads that are unassigned, duplicates or owned by another BDE). Only for
    click-to-call: recordings and other access keep using visible_leads. The caller ID is unaffected (caller_id_for).
    """
    from core.models import Student

    qs = visible_leads(user)
    if not is_sales_role(user):
        return qs
    task_lead_ids = Student.objects.filter(is_active=True, lead_task_items__assigned_to=user).values('pk')
    return Student.objects.filter(Q(pk__in=qs.values('pk')) | Q(pk__in=task_lead_ids))
