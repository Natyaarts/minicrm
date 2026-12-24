"""
GET  /api/enrollment/workflows/                ?view=active|handed_over|cancelled|all &stage=A[,B] &needs_action=true &search=
GET  /api/enrollment/workflows/{id}/
GET  /api/enrollment/workflows/{id}/history/
POST /api/enrollment/workflows/{id}/advance/   {to_stage, note?, version?}   409 replies carry `current` (fresh row)
GET  /api/enrollment/workflows/pending_count/
GET  /api/enrollment/workflows/me/             what the web app may show this user (flags, pending count, titles)
GET  /api/enrollment/workflows/candidates/     ?search= (2+ chars)   Converted students with no workflow; Admin only
POST /api/enrollment/workflows/start/          {student_id}            Admin / Super Admin
GET|PATCH /api/enrollment/settings/            {go_live_at, academic_admin_leads: [user ids]}  Admin / Super Admin
GET  /api/enrollment/staff/                    ?search= (2+ chars)   active non-student staff, for the lead picker; Admin

Visibility always comes from enrollment.access (request.user + database). URL parameters can only narrow it.
view=handed_over lists HANDED_OVER and ONBOARDING_COMPLETED (narrow it with &stage=).
Workflow off (no go-live time): the pending count is 0 for everyone; lists are empty for everyone but Admins.
"""
from django.contrib.auth import get_user_model
from django.db.models import CharField, Q, Value
from django.db.models.functions import Concat
from django.utils.dateparse import parse_datetime
from rest_framework import permissions, status, viewsets
from rest_framework.decorators import action
from rest_framework.response import Response
from rest_framework.settings import api_settings
from rest_framework.views import APIView

from . import access, notify
from .models import EnrollmentSettings, EnrollmentWorkflow as W
from .serializers import EnrollmentHistorySerializer, EnrollmentWorkflowSerializer, student_summary
from .services import WorkflowError, advance, get_settings, is_enabled, manual_start

CANDIDATE_SEARCH_MIN_LENGTH = 2

STAGE_VALUES = {s for s, _ in W.STAGE_CHOICES}


class EnrollmentAccess(permissions.BasePermission):
    """Any active, logged-in staff user (not STUDENT); what they see is decided by access.visible_workflows."""

    def has_permission(self, request, view):
        user = request.user
        return bool(user and user.is_authenticated and user.is_active
                    and str(getattr(user, 'role', '') or '').upper() != 'STUDENT')


def _error(exc):
    return Response({'detail': exc.message}, status=exc.status)


class EnrollmentWorkflowViewSet(viewsets.ReadOnlyModelViewSet):
    serializer_class = EnrollmentWorkflowSerializer
    permission_classes = [EnrollmentAccess]

    def _access_cache(self):
        if not hasattr(self, '_cache'):
            self._cache = {}
        return self._cache

    def get_serializer_context(self):
        context = super().get_serializer_context()
        context['access_cache'] = self._access_cache()
        return context

    def _settings(self):
        cache = self._access_cache()
        return get_settings(cache)

    def _workflow_on(self):
        return is_enabled(self._settings())

    def get_queryset(self):
        qs = access.visible_workflows(self.request.user, self._access_cache())
        if self.action != 'list':
            return qs  # detail / history / advance: visible regardless of the student's current status
        if not self._workflow_on() and not access.is_admin(self.request.user):
            return qs.none()  # workflow off: nothing new appears for anyone but Admins

        # Lists show only active, Converted students (history is kept for the others)
        qs = qs.filter(student__is_active=True, student__lead_status__in=self._converted_raw_values())
        params = self.request.query_params
        view = (params.get('view') or 'active').lower()
        if view == 'active':
            qs = qs.exclude(stage__in=W.FINAL_STAGES)
        elif view == 'handed_over':
            qs = qs.filter(stage__in=W.HANDED_OVER_STAGES)
        elif view == 'cancelled':
            qs = qs.filter(stage=W.STAGE_CANCELLED)
        stages = [v.strip().upper() for v in (params.get('stage') or '').split(',')]
        stages = [v for v in stages if v in STAGE_VALUES]
        if stages:
            qs = qs.filter(stage__in=stages)
        if params.get('needs_action') == 'true':
            qs = qs.filter(pk__in=access.action_queryset(self.request.user, self._access_cache()).values('pk'))
        search = (params.get('search') or '').strip()
        if search:
            qs = qs.filter(Q(student__first_name__icontains=search) | Q(student__last_name__icontains=search)
                           | Q(student__mobile__icontains=search) | Q(student__crm_student_id__icontains=search))
        return qs.order_by('-enrolled_at', '-id')

    @staticmethod
    def _converted_raw_values():
        # lead_status is stored as-is; match every spelling get_converted_stage_values knows
        from crm.utils import get_converted_stage_values
        return list(get_converted_stage_values())

    @action(detail=True, methods=['get'])
    def history(self, request, pk=None):
        wf = self.get_object()
        rows = wf.history.select_related('actor').all()
        return Response(EnrollmentHistorySerializer(rows, many=True).data)

    @action(detail=True, methods=['post'])
    def advance(self, request, pk=None):
        wf = self.get_object()  # 404 when not visible to this user
        try:
            updated = advance(wf.pk, request.user, request.data.get('to_stage'),
                              note=request.data.get('note', ''), version=request.data.get('version'))
        except WorkflowError as exc:
            response = _error(exc)
            if exc.status == status.HTTP_409_CONFLICT:  # let the screen show the row as it is now
                current = self.get_queryset().filter(pk=wf.pk).first()
                if current is not None:
                    response.data['current'] = self.get_serializer(current).data
            return response
        fresh = self.get_queryset().get(pk=updated.pk)
        return Response(self.get_serializer(fresh).data)

    def _pending_count(self, user):
        if not self._workflow_on():
            return 0
        return access.action_queryset(user, self._access_cache()).filter(
            student__is_active=True, student__lead_status__in=self._converted_raw_values()).count()

    @action(detail=False, methods=['get'])
    def pending_count(self, request):
        return Response({'count': self._pending_count(request.user)})

    @action(detail=False, methods=['get'])
    def me(self, request):
        """What the web app may show this user. Every flag comes from the database, never from a role name alone."""
        user, cache = request.user, self._access_cache()
        settings_obj = self._settings()
        enabled = is_enabled(settings_obj)
        scope = access.mentor_scope_ids(user, cache)
        from core.models import Batch
        has_mentor_scope = Batch.objects.filter(
            Q(primary_mentor_id__in=scope) | Q(secondary_mentors__id__in=scope)).exists()
        return Response({
            'enabled': enabled,
            'is_live': bool(enabled and settings_obj.is_live()),
            'is_admin': access.is_admin(user),
            'is_admin_lead': access.is_admin_lead(user, cache),
            'is_academics_team': access.is_academics_team(user),
            'has_mentor_scope': has_mentor_scope,
            'pending_count': self._pending_count(user),
            'notification_titles': {
                'admin_lead': notify.TITLE_ADMIN_LEAD,
                'handed_over': notify.TITLE_HANDED_OVER,
            },
        })

    @action(detail=False, methods=['get'])
    def candidates(self, request):
        """Active, Converted students with no workflow, found by search only (old students match too)."""
        if not access.is_admin(request.user):
            return Response({'detail': 'Only Admin or Super Admin can start enrollment.'}, status=403)
        search = (request.query_params.get('search') or '').strip()
        if len(search) < CANDIDATE_SEARCH_MIN_LENGTH:
            return Response({'detail': f'Type at least {CANDIDATE_SEARCH_MIN_LENGTH} characters to search.'},
                            status=400)
        from core.models import Student
        qs = (Student.objects
              .filter(is_active=True, lead_status__in=self._converted_raw_values(), enrollment_workflow__isnull=True)
              .filter(Q(first_name__icontains=search) | Q(last_name__icontains=search)
                      | Q(mobile__icontains=search) | Q(crm_student_id__icontains=search))
              .select_related('batch', 'batch__course', 'batch__primary_mentor', 'course', 'program_type')
              .order_by('first_name', 'last_name', 'id'))
        page = self.paginate_queryset(qs)
        rows = []
        for s in page:
            row = student_summary(s)
            mentor = s.batch.primary_mentor if s.batch else None
            row['primary_mentor_name'] = notify.display_name(mentor) if mentor else None
            rows.append(row)
        return self.get_paginated_response(rows)

    @action(detail=False, methods=['post'])
    def start(self, request):
        try:
            wf = manual_start(request.data.get('student_id'), request.user)
        except WorkflowError as exc:
            return _error(exc)
        fresh = access.visible_workflows(request.user).get(pk=wf.pk)
        return Response(self.get_serializer(fresh).data, status=status.HTTP_201_CREATED)


class EnrollmentSettingsView(APIView):
    permission_classes = [EnrollmentAccess]

    @staticmethod
    def _payload(obj):
        leads = obj.academic_admin_leads.all().order_by('first_name', 'username')
        return {
            'go_live_at': obj.go_live_at,
            'is_on': obj.go_live_at is not None,
            'academic_admin_leads': [
                {'id': u.pk, 'name': (f"{u.first_name} {u.last_name}".strip() or u.username), 'username': u.username,
                 'role': u.role, 'is_active': u.is_active} for u in leads],
            'updated_at': obj.updated_at,
        }

    def get(self, request):
        if not access.is_admin(request.user):
            return Response({'detail': 'Only Admin or Super Admin can view enrollment settings.'}, status=403)
        obj = EnrollmentSettings.current()
        if obj is None:
            return Response({'go_live_at': None, 'is_on': False, 'academic_admin_leads': [], 'updated_at': None})
        return Response(self._payload(obj))

    def patch(self, request):
        if not access.is_admin(request.user):
            return Response({'detail': 'Only Admin or Super Admin can change enrollment settings.'}, status=403)
        data = request.data
        go_live = None
        if 'go_live_at' in data:
            raw = data.get('go_live_at')
            if raw not in (None, ''):
                go_live = parse_datetime(str(raw))
                if go_live is None:
                    return Response({'detail': 'go_live_at must be an ISO date-time or empty.'}, status=400)
        leads = None
        if 'academic_admin_leads' in data:
            raw_ids = data.get('academic_admin_leads') or []
            if not isinstance(raw_ids, (list, tuple)):
                return Response({'detail': 'academic_admin_leads must be a list of user ids.'}, status=400)
            try:
                ids = {int(i) for i in raw_ids}
            except (TypeError, ValueError):
                return Response({'detail': 'academic_admin_leads must be a list of user ids.'}, status=400)
            leads = list(get_user_model().objects.filter(pk__in=ids, is_active=True).exclude(role='STUDENT'))
            if len(leads) != len(ids):
                return Response({'detail': 'Every Academic Admin Lead must be an active staff user.'}, status=400)

        obj = EnrollmentSettings.load()
        if 'go_live_at' in data:
            obj.go_live_at = go_live
        obj.updated_by = request.user
        obj.save()
        if leads is not None:
            obj.academic_admin_leads.set(leads)
        return Response(self._payload(obj))

    put = patch


STAFF_SEARCH_MIN_LENGTH = 2


class EnrollmentStaffSearchView(APIView):
    """
    Lead picker search. Filters active, non-student users in the database BEFORE paging, so staff are never pushed
    off the page by matching students (the general users list pages first and includes students). Matches
    username, first name, last name, "first last" and email, ignoring case. Admin / Super Admin only.
    """
    permission_classes = [EnrollmentAccess]

    def get(self, request):
        if not access.is_admin(request.user):
            return Response({'detail': 'Only Admin or Super Admin can search staff.'}, status=403)
        search = ' '.join((request.query_params.get('search') or '').split())
        if len(search) < STAFF_SEARCH_MIN_LENGTH:
            return Response({'detail': f'Type at least {STAFF_SEARCH_MIN_LENGTH} characters to search.'}, status=400)
        qs = (get_user_model().objects
              .filter(is_active=True).exclude(role__iexact='STUDENT')
              .annotate(full_name=Concat('first_name', Value(' '), 'last_name', output_field=CharField()))
              .filter(Q(username__icontains=search) | Q(first_name__icontains=search)
                      | Q(last_name__icontains=search) | Q(full_name__icontains=search)
                      | Q(email__icontains=search))
              .order_by('first_name', 'last_name', 'username', 'id'))
        paginator = api_settings.DEFAULT_PAGINATION_CLASS()
        page = paginator.paginate_queryset(qs, request, view=self)
        rows = [{'id': u.pk, 'name': (f"{u.first_name} {u.last_name}".strip() or u.username), 'username': u.username,
                 'role': u.role, 'role_display': u.get_role_display()} for u in page]
        return paginator.get_paginated_response(rows)
