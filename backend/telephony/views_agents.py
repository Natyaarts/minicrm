"""SUPER_ADMIN page for Smartflo agents: /api/telephony/agents/ (list, create, update, toggle, delete)."""
from django.contrib.auth import get_user_model
from django.core.exceptions import ValidationError
from django.db.models import Max, OuterRef, Subquery
from rest_framework import permissions, status
from rest_framework.response import Response
from rest_framework.views import APIView

from .models import SALES_ROLES, SmartfloCall, TelephonyAgent, TelephonyAgentChange
from .services.agents import (AgentActionError, create_agent, delete_agent, delete_blocker, display_name,
                              set_enabled, update_agent)

User = get_user_model()

INPUT_FIELDS = ('smartflo_agent_id', 'agent_number', 'did_number', 'is_enabled')


class IsSuperAdminRole(permissions.BasePermission):
    """role == SUPER_ADMIN only. Deliberately stricter than users.permissions.IsSuperAdminUser (no is_superuser
    shortcut), so an ADMIN-role account never gets in."""

    def has_permission(self, request, view):
        user = request.user
        return bool(user and user.is_authenticated and str(getattr(user, 'role', '')).upper() == 'SUPER_ADMIN')


def _errors(exc):
    if hasattr(exc, 'message_dict'):
        return {('non_field_errors' if k == '__all__' else k): v for k, v in exc.message_dict.items()}
    return {'non_field_errors': exc.messages}


def _first_error(errors):
    for messages in errors.values():
        if messages:
            return messages[0]
    return 'Invalid data.'


def _bad_request(exc):
    errors = _errors(exc)
    return Response({'error': _first_error(errors), 'errors': errors}, status=status.HTTP_400_BAD_REQUEST)


def _input(data):
    out = {}
    for key in INPUT_FIELDS:
        if key not in data:
            continue
        value = data.get(key)
        if key == 'is_enabled':
            value = value if isinstance(value, bool) else str(value).lower() in ('1', 'true', 'yes', 'on')
        else:
            value = '' if value is None else str(value).strip()
        out[key] = value
    return out


def _user_row(user):
    return {'id': user.pk, 'name': display_name(user), 'username': user.username, 'role': user.role}


def _agent_row(agent, last_call_at=None):
    return {
        'id': agent.pk,
        'user': _user_row(agent.user),
        'smartflo_agent_id': agent.smartflo_agent_id,
        'agent_number': agent.agent_number,
        'did_number': agent.did_number or '',
        'is_enabled': agent.is_enabled,
        'last_call_at': last_call_at,
        'created_at': agent.created_at,
        'updated_at': agent.updated_at,
        'created_by_name': display_name(agent.created_by),
        'updated_by_name': display_name(agent.updated_by),
    }


def _last_call_at(agent):
    return SmartfloCall.objects.filter(agent_id=agent.user_id).aggregate(m=Max('created_at'))['m']


def _get_agent(pk):
    return TelephonyAgent.objects.select_related('user', 'created_by', 'updated_by').filter(pk=pk).first()


def _not_found():
    return Response({'error': 'Smartflo agent not found.'}, status=status.HTTP_404_NOT_FOUND)


class AgentListCreateView(APIView):
    permission_classes = [IsSuperAdminRole]

    def get(self, request):
        last_call = (SmartfloCall.objects.filter(agent_id=OuterRef('user_id')).order_by('-created_at')
                     .values('created_at')[:1])
        agents = (TelephonyAgent.objects.select_related('user', 'created_by', 'updated_by')
                  .annotate(last_call_at=Subquery(last_call)).order_by('user__first_name', 'user__username'))
        return Response({'results': [_agent_row(a, a.last_call_at) for a in agents]})

    def post(self, request):
        user_id = request.data.get('user_id') or request.data.get('user')
        try:
            user = User.objects.get(pk=int(user_id))
        except (TypeError, ValueError, User.DoesNotExist):
            return Response({'error': 'Choose a salesperson.', 'errors': {'user': ['Choose a salesperson.']}},
                            status=status.HTTP_400_BAD_REQUEST)
        try:
            agent = create_agent(request.user, user, **_input(request.data))
        except ValidationError as exc:
            return _bad_request(exc)
        return Response(_agent_row(_get_agent(agent.pk)), status=status.HTTP_201_CREATED)


class AgentDetailView(APIView):
    permission_classes = [IsSuperAdminRole]

    def get(self, request, pk):
        agent = _get_agent(pk)
        if agent is None:
            return _not_found()
        return Response(_agent_row(agent, _last_call_at(agent)))

    def patch(self, request, pk):
        agent = _get_agent(pk)
        if agent is None:
            return _not_found()
        new_user = request.data.get('user_id', request.data.get('user'))
        if new_user not in (None, '') and str(new_user) != str(agent.user_id):
            msg = ('The salesperson of an agent cannot be changed. To move this number to someone else, '
                   'make this agent inactive (or delete it) and add a new agent.')
            return Response({'error': msg, 'errors': {'user': [msg]}}, status=status.HTTP_400_BAD_REQUEST)
        try:
            agent, _ = update_agent(agent, request.user, **_input(request.data))
        except ValidationError as exc:
            return _bad_request(exc)
        agent = _get_agent(agent.pk)
        return Response(_agent_row(agent, _last_call_at(agent)))

    put = patch

    def delete(self, request, pk):
        agent = _get_agent(pk)
        if agent is None:
            return _not_found()
        try:
            delete_agent(agent, request.user)
        except AgentActionError as exc:
            return Response({'error': exc.message, 'code': exc.code}, status=status.HTTP_409_CONFLICT)
        return Response(status=status.HTTP_204_NO_CONTENT)


class AgentToggleView(APIView):
    """POST {is_enabled?}: set Active / Inactive (flips it when is_enabled is not given)."""
    permission_classes = [IsSuperAdminRole]

    def post(self, request, pk):
        agent = _get_agent(pk)
        if agent is None:
            return _not_found()
        wanted = _input(request.data).get('is_enabled', not agent.is_enabled)
        try:
            agent, _ = set_enabled(agent, request.user, wanted)
        except ValidationError as exc:
            return _bad_request(exc)
        agent = _get_agent(agent.pk)
        return Response(_agent_row(agent, _last_call_at(agent)))


class AgentDeleteCheckView(APIView):
    """GET: whether delete is allowed right now (the page asks before showing the confirmation)."""
    permission_classes = [IsSuperAdminRole]

    def get(self, request, pk):
        agent = _get_agent(pk)
        if agent is None:
            return _not_found()
        reason = delete_blocker(agent)
        return Response({'can_delete': reason is None, 'reason': reason})


class EligibleUsersView(APIView):
    """Active users who may get an agent row (sales roles + SUPER_ADMIN, see models.SALES_ROLES) and have none."""
    permission_classes = [IsSuperAdminRole]

    def get(self, request):
        users = (User.objects.filter(is_active=True, role__in=SALES_ROLES, telephony_agent__isnull=True)
                 .order_by('first_name', 'last_name', 'username'))
        return Response({'results': [_user_row(u) for u in users]})


class AgentChangesView(APIView):
    """The change log, newest first. ?agent=<id> for one agent."""
    permission_classes = [IsSuperAdminRole]

    def get(self, request):
        qs = TelephonyAgentChange.objects.all()
        agent_pk = request.query_params.get('agent')
        if agent_pk and str(agent_pk).isdigit():
            qs = qs.filter(agent_pk=int(agent_pk))
        rows = [{
            'id': c.pk, 'agent_id': c.agent_pk, 'action': c.action, 'action_label': c.get_action_display(),
            'salesperson_name': c.salesperson_name, 'did_number': c.did_number, 'changes': c.changes,
            'changed_by_name': c.changed_by_name, 'created_at': c.created_at,
        } for c in qs[:200]]
        return Response({'results': rows})
