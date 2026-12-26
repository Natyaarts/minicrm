"""
"Add Lead Manually" to an existing campaign (crm CampaignViewSet.add_lead / add_lead_options).

New code only: it reuses the services the imports use (acquire_lead_creation_lock, lookup_existing_student,
normalize_lead_phone / normalize_lead_email, Student.generate_next_crm_id, get_next_assigned_rep) and changes
none of them. No Meta event and no admin notification are sent for these leads.
"""
import logging
import re
import uuid

from django.contrib.auth import get_user_model
from django.db import transaction

from core.models import Program, Student
from crm.models import LeadInteraction
from crm.services.assignment import get_next_assigned_rep
from crm.services.deduplication import (
    acquire_lead_creation_lock,
    lookup_existing_student,
    normalize_lead_email,
    normalize_lead_phone,
)
from crm.utils import (
    LeadStatusResolver,
    can_add_manual_campaign_lead,
    can_work_on_lead,
    get_canonical_new_lead_stage_id,
    is_manual_lead_sales_head,
    is_sales_team_lead,
)

logger = logging.getLogger(__name__)

MANUAL_LEAD_SECTIONS = ('CAREER_ACADEMY', 'REGULAR')
SECTION_LABELS = {'CAREER_ACADEMY': 'Career Academy', 'REGULAR': 'Regular'}
AUTO_ASSIGN = 'auto'
MANUAL_SOURCE_NAME = 'Manual Entry'

FIELD_LIMITS = {'first_name': 50, 'last_name': 50, 'city': 50, 'course': 500, 'note': 2000}


class ManualLeadError(Exception):
    """A validation / permission failure: `payload` is the JSON body, `status` the HTTP status."""

    def __init__(self, payload, status=400):
        super().__init__(str(payload))
        self.payload = payload if isinstance(payload, dict) else {'error': payload}
        self.status = status


class LeadAlreadyExists(ManualLeadError):
    """
    409 body for a blocked duplicate. Always: matched_field, crm_id, owner, deleted, can_view.
    Only when the user may open the lead (active and can_work_on_lead): status and lead_id too.
    """

    def __init__(self, student, reason, user, full_phone, clean_email):
        owner = student.assigned_to
        can_view = bool(student.is_active and can_work_on_lead(user, student))
        payload = {
            'error': 'Already exists',
            'matched_field': matched_field(student, reason, full_phone, clean_email),
            'crm_id': student.crm_student_id,
            'owner': (owner.get_full_name() or owner.username) if owner else None,
            'deleted': not student.is_active,
            'can_view': can_view,
        }
        if can_view:
            payload['status'] = LeadStatusResolver().resolve(student.lead_status).stage_name
            payload['lead_id'] = student.id
        super().__init__(payload, status=409)


def matched_field(student, reason, full_phone, clean_email):
    """'phone', 'email' or 'phone_and_email': compared directly, else taken from the lookup's reason text."""
    phone_match = bool(full_phone) and normalize_lead_phone(student.mobile) == normalize_lead_phone(full_phone)
    email_match = bool(clean_email) and (student.email or '').strip().lower() == clean_email
    if phone_match and email_match:
        return 'phone_and_email'
    if phone_match:
        return 'phone'
    if email_match:
        return 'email'
    # e.g. matched through a DUPLICATE record that points to this original
    return 'email' if (reason or '').startswith('Duplicate email') else 'phone'


def _display_name(user):
    if not user:
        return None
    return user.get_full_name() or user.username


# ---------------------------------------------------------------- access / scope


def is_super_admin(user):
    return bool(getattr(user, 'is_superuser', False) or getattr(user, 'role', '') == 'SUPER_ADMIN')


def allowed_sections(user):
    """Sections the user may add leads to: their own sales_section if it is a single one, else both."""
    if is_super_admin(user):
        return list(MANUAL_LEAD_SECTIONS)
    own = (getattr(user, 'sales_section', '') or 'BOTH').strip().upper()
    if own in MANUAL_LEAD_SECTIONS:
        return [own]
    return list(MANUAL_LEAD_SECTIONS)


def can_use_auto_assign(user):
    """Auto-assign (campaign round-robin) is offered to Super Admin and Head - Sales, not to Team Leads."""
    return is_super_admin(user) or is_manual_lead_sales_head(user)


def team_member_ids(user):
    """The Team Lead and everyone reporting to them (same sources as the existing team checks)."""
    subordinates = user.get_all_subordinates() if hasattr(user, 'get_all_subordinates') else []
    if not subordinates and hasattr(user, 'hrms_profile'):
        try:
            hrms_subs = user.hrms_profile.subordinates.select_related('user').all()
            subordinates = [sub.user for sub in hrms_subs if sub.user]
        except Exception:
            subordinates = []
    return {user.id} | {s.id for s in subordinates}


def eligible_bdes(user, section):
    """Active SALES users of `section` (or BOTH); a Team Lead only gets their own team."""
    User = get_user_model()
    qs = User.objects.filter(is_active=True, role='SALES', sales_section__in=[section, 'BOTH'])
    if not is_super_admin(user) and not is_manual_lead_sales_head(user) and is_sales_team_lead(user):
        qs = qs.filter(id__in=team_member_ids(user))
    return qs.order_by('first_name', 'last_name', 'username')


def campaigns_for_section(base_qs, section):
    """ACTIVE campaigns of the section, plus campaigns marked BOTH."""
    return base_qs.filter(status='ACTIVE', section__in=[section, 'BOTH']).order_by('name')


def auto_assign_available(campaign, section):
    """
    The existing round-robin (get_next_assigned_rep) filters reps by the CAMPAIGN's section. It therefore
    only guarantees a rep valid for the chosen section when the campaign's section IS the chosen section.
    For a BOTH campaign it could pick a rep of the other section, so auto-assign is not offered there.
    """
    if not campaign or campaign.section != section:
        return False
    return campaign.auto_assign_to.filter(is_active=True, sales_section__in=[section, 'BOTH']).exists()


def program_for_section(section):
    """Same mapping as the campaign imports (bulk_upload / Google Sheets sync)."""
    program = None
    if section == 'CAREER_ACADEMY':
        program = Program.objects.filter(name='Natya Career Academy').first()
    elif section == 'REGULAR':
        program = Program.objects.filter(name='Natya').first()
    if not program:
        program = Program.objects.exclude(name="Wise Import").first() or Program.objects.first()
    return program


# ---------------------------------------------------------------- phone


def build_full_phone(country_code, phone):
    """
    '+<country code><national number>' from the two form fields, or raises ManualLeadError.
    The result must survive normalize_lead_phone() (and so Student.mobile's NormalizedMobileField) unchanged,
    otherwise it would be stored as a different number (e.g. a 10-digit total is turned into +91...).
    """
    cc = re.sub(r'[\s+]', '', str(country_code or ''))
    if not re.fullmatch(r'[1-9]\d{0,3}', cc):
        raise ManualLeadError({'country_code': 'Enter a valid country code, e.g. +91.'})

    raw = str(phone or '').strip()
    if not raw:
        raise ManualLeadError({'phone': 'Phone number is required.'})
    if not re.fullmatch(r'[\d\s\-().]+', raw):
        raise ManualLeadError({'phone': 'Phone number may only contain digits, spaces and dashes. Choose the country code separately.'})
    national = re.sub(r'\D', '', raw).lstrip('0')

    if cc == '91':
        if len(national) != 10:
            raise ManualLeadError({'phone': 'An Indian (+91) number must have 10 digits.'})
    elif not 4 <= len(national) <= 13:
        raise ManualLeadError({'phone': 'Enter a valid phone number.'})

    full = f'+{cc}{national}'
    if len(full) > 15:
        raise ManualLeadError({'phone': 'Phone number is too long (max 14 digits with the country code).'})
    if normalize_lead_phone(full) != full:
        raise ManualLeadError({'phone': 'This phone number cannot be saved correctly. Please check the country code and number.'})
    return full


# ---------------------------------------------------------------- options for the form


def build_options(user, base_campaign_qs, section=None):
    sections = allowed_sections(user)
    data = {
        'sections': [{'value': s, 'label': SECTION_LABELS[s]} for s in sections],
        'locked_section': sections[0] if len(sections) == 1 else None,
        'can_auto_assign': can_use_auto_assign(user),
        'campaigns': [],
        'bdes': [],
        'default_campaign_id': None,
    }
    if not section:
        return data
    section = str(section).strip().upper()
    if section not in sections:
        raise ManualLeadError({'section': 'You cannot add leads to this section.'}, status=403)

    campaigns = list(campaigns_for_section(base_campaign_qs, section).prefetch_related('auto_assign_to'))
    auto_ok = data['can_auto_assign']
    data['campaigns'] = [{
        'id': c.id,
        'name': c.name,
        'platform': c.platform,
        'platform_display': c.get_platform_display(),
        'section': c.section,
        'auto_assign_available': bool(auto_ok and auto_assign_available(c, section)),
    } for c in campaigns]
    walkins = [c for c in campaigns if c.platform == 'WALKIN']
    if len(walkins) == 1:
        data['default_campaign_id'] = walkins[0].id
    data['bdes'] = [
        {'id': u.id, 'name': _display_name(u), 'sales_section': u.sales_section}
        for u in eligible_bdes(user, section)
    ]
    return data


# ---------------------------------------------------------------- create


def _clean_text(data, key, required=False, label=None):
    value = str(data.get(key) or '').strip()
    if required and not value:
        raise ManualLeadError({key: f'{label or key} is required.'})
    limit = FIELD_LIMITS.get(key)
    if limit and len(value) > limit:
        raise ManualLeadError({key: f'{label or key} must be at most {limit} characters.'})
    return value


def create_manual_lead(user, campaign, data):
    """
    Validate everything on the server and create one lead in `campaign` (already section-scoped by the view).
    Returns the new Student. Raises ManualLeadError / LeadAlreadyExists.
    """
    if not can_add_manual_campaign_lead(user):
        raise ManualLeadError({'error': 'You do not have permission to add leads manually.'}, status=403)

    section = str(data.get('section') or '').strip().upper()
    if section not in MANUAL_LEAD_SECTIONS:
        raise ManualLeadError({'section': 'Choose Career Academy or Regular.'})
    if section not in allowed_sections(user):
        raise ManualLeadError({'section': 'You cannot add leads to this section.'}, status=403)

    if campaign.status != 'ACTIVE':
        raise ManualLeadError({'campaign': 'This campaign is not active.'})
    if campaign.section not in (section, 'BOTH'):
        raise ManualLeadError({'campaign': 'This campaign does not belong to the chosen section.'})

    first_name = _clean_text(data, 'first_name', required=True, label='First name')
    last_name = _clean_text(data, 'last_name', label='Last name')
    city = _clean_text(data, 'city', label='City')
    course = _clean_text(data, 'course', label='Course')
    note = _clean_text(data, 'note', label='Note')

    full_phone = build_full_phone(data.get('country_code'), data.get('phone'))

    raw_email = str(data.get('email') or '').strip()
    clean_email = normalize_lead_email(raw_email) if raw_email else ''
    if raw_email and not clean_email:
        raise ManualLeadError({'email': 'Enter a valid email address.'})

    # Assignee: an explicit BDE, or the campaign round-robin ("auto")
    raw_assignee = data.get('assigned_to')
    if raw_assignee in (None, ''):
        raise ManualLeadError({'assigned_to': 'Choose a BDE to assign this lead to.'})
    use_auto = str(raw_assignee).strip().lower() == AUTO_ASSIGN
    bde_qs = eligible_bdes(user, section)
    chosen_bde = None
    if use_auto:
        if not can_use_auto_assign(user):
            raise ManualLeadError({'assigned_to': 'You cannot use auto-assign. Choose a BDE.'}, status=403)
        if not auto_assign_available(campaign, section):
            raise ManualLeadError({'assigned_to': 'Auto-assign is not available for this campaign and section. Choose a BDE.'})
    else:
        try:
            bde_id = int(raw_assignee)
        except (TypeError, ValueError):
            raise ManualLeadError({'assigned_to': 'Invalid BDE.'})
        chosen_bde = bde_qs.filter(id=bde_id).first()
        if not chosen_bde:
            User = get_user_model()
            target = User.objects.filter(id=bde_id).first()
            if target and is_sales_team_lead(user) and not is_super_admin(user) and not is_manual_lead_sales_head(user) \
                    and target.id not in team_member_ids(user):
                raise ManualLeadError({'assigned_to': 'You can only assign leads to BDEs in your own team.'}, status=403)
            raise ManualLeadError({'assigned_to': 'This BDE is not an active sales user of the chosen section.'})

    program = program_for_section(section)
    if not program:
        raise ManualLeadError({'error': 'No program is configured. Please contact an administrator.'})

    User = get_user_model()
    with transaction.atomic():
        acquire_lead_creation_lock()

        existing, reason = lookup_existing_student(mobile=full_phone, email=clean_email or None)
        if existing:
            raise LeadAlreadyExists(existing, reason, user, full_phone, clean_email)

        if use_auto:
            chosen_bde = get_next_assigned_rep(campaign)
            # Re-check: the round-robin pointer change is rolled back with this transaction if it fails.
            if not chosen_bde or not bde_qs.filter(id=chosen_bde.id).exists():
                raise ManualLeadError({'assigned_to': 'Auto-assign could not find a valid BDE for this section. Choose a BDE.'})

        ident = re.sub(r'\D', '', full_phone) or 'lead'
        username = f'manual_{ident}_{uuid.uuid4().hex[:8]}'
        while User.objects.filter(username=username).exists():
            username = f'manual_{ident}_{uuid.uuid4().hex[:8]}'
        lead_user = User.objects.create_user(
            username=username,
            email=clean_email or '',
            first_name=first_name,
            last_name=last_name,
            role='STUDENT',
        )
        lead_user.set_unusable_password()
        lead_user.save(update_fields=['password'])

        student = Student.objects.create(
            user=lead_user,
            crm_student_id=Student.generate_next_crm_id(),
            program_type=program,
            first_name=first_name,
            last_name=last_name,
            email=clean_email or None,
            mobile=full_phone,
            perm_city=city,
            lms_course_names=course,
            cre_update=note,
            campaign=campaign,
            sales_section=section,
            assigned_to=chosen_bde,
            lead_status=get_canonical_new_lead_stage_id(),
            created_by=user,
        )

        LeadInteraction.objects.create(
            student=student,
            author=user,
            interaction_type='NOTE',
            notes=f'Added manually by {_display_name(user)}.',
            source_name=MANUAL_SOURCE_NAME,
        )

    logger.info('Manual campaign lead %s created by user %s in campaign %s', student.crm_student_id, user.pk, campaign.pk)
    return student
