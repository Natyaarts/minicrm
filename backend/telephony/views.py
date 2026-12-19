import datetime
import logging

from django.conf import settings
from django.db import transaction
from django.db.models import Q
from django.http import FileResponse, Http404
from django.utils import timezone
from rest_framework import permissions, status
from rest_framework.response import Response
from rest_framework.views import APIView

from . import client, recordings
from .access import (callable_leads, caller_id_for, enabled_agent_for, feature_enabled, owner_caller_id_user_ids,
                     visible_leads)
from .authentication import check_webhook_request, client_ip
from .models import SmartfloCall, SmartfloEvent, TelephonyAgent, is_super_admin
from .phone import format_for_smartflo, to_e164
from .serializers import call_summary, unmatched_call_row
from .services.events import EventError, process_payload
from .services.leads import LeadActionError, create_lead_from_call, save_call_notes

logger = logging.getLogger(__name__)

# A click-to-call still INITIATED after this long is treated as abandoned (no webhook arrived).
ACTIVE_INITIATED_WINDOW = datetime.timedelta(minutes=2)
# An ANSWERED call without a hangup event after this long is treated as finished (call pop-up).
ACTIVE_ANSWERED_WINDOW = datetime.timedelta(hours=2)
# Click-to-call busy check: an ANSWERED call blocks a new call only while it was updated within this many
# minutes (settings.SMARTFLO_ACTIVE_ANSWERED_MINUTES), so a call whose hangup webhook was lost stops blocking.
DEFAULT_ACTIVE_ANSWERED_MINUTES = 45


def active_answered_busy_window():
    try:
        minutes = int(getattr(settings, 'SMARTFLO_ACTIVE_ANSWERED_MINUTES', DEFAULT_ACTIVE_ANSWERED_MINUTES))
    except (TypeError, ValueError):
        minutes = DEFAULT_ACTIVE_ANSWERED_MINUTES
    if minutes <= 0:
        minutes = DEFAULT_ACTIVE_ANSWERED_MINUTES
    return datetime.timedelta(minutes=minutes)

ERROR_HTTP_STATUS = {
    'config': status.HTTP_503_SERVICE_UNAVAILABLE,
    'auth': status.HTTP_502_BAD_GATEWAY,
    'network': status.HTTP_502_BAD_GATEWAY,
    'rate_limit': status.HTTP_429_TOO_MANY_REQUESTS,
    'agent_blocked': status.HTTP_400_BAD_REQUEST,
    'originate_failed': status.HTTP_502_BAD_GATEWAY,
    'rejected': status.HTTP_400_BAD_REQUEST,
}

LOGGED_HEADERS = ('User-Agent', 'Content-Type', 'X-Forwarded-For', 'X-Real-Ip')


def _require_feature():
    if not feature_enabled():
        raise Http404()


class ClickToCallView(APIView):
    """POST {lead_id}: Smartflo rings the salesperson's mobile, then the lead, showing the salesperson's DID."""
    permission_classes = [permissions.IsAuthenticated]

    def post(self, request):
        _require_feature()
        agent = enabled_agent_for(request.user)
        if agent is None:
            return Response({'error': 'Smartflo calling is not enabled for your account.'},
                            status=status.HTTP_403_FORBIDDEN)

        lead_id = request.data.get('lead_id')
        try:
            lead_id = int(lead_id)
        except (TypeError, ValueError):
            return Response({'error': 'lead_id is required.'}, status=status.HTTP_400_BAD_REQUEST)
        # Own/team leads plus leads in the caller's task items (unassigned, duplicates, other BDEs' leads)
        lead = callable_leads(request.user).filter(pk=lead_id).first()
        if lead is None:
            return Response({'error': 'Lead not found.'}, status=status.HTTP_404_NOT_FOUND)
        destination = to_e164(lead.mobile)
        if not destination:
            return Response({'error': 'This lead has no valid mobile number.'}, status=status.HTTP_400_BAD_REQUEST)
        # Salespeople: their own number. SUPER_ADMIN: the lead owner's number by default (see caller_id_for)
        caller_id, caller_id_error = caller_id_for(request.user, agent, lead)
        if caller_id is None:
            return Response({'error': caller_id_error, 'code': 'no_caller_id'}, status=status.HTTP_400_BAD_REQUEST)

        now = timezone.now()
        with transaction.atomic():
            # Lock the agent row: one call at a time per salesperson
            TelephonyAgent.objects.select_for_update().filter(pk=agent.pk).first()
            busy = SmartfloCall.objects.filter(
                agent=request.user, direction=SmartfloCall.DIRECTION_OUTBOUND,
            ).filter(
                Q(status=SmartfloCall.INITIATED, created_at__gte=now - ACTIVE_INITIATED_WINDOW)
                | Q(status=SmartfloCall.ANSWERED, updated_at__gte=now - active_answered_busy_window())
            ).exists()
            if busy:
                return Response({'error': 'You already have a Smartflo call in progress. '
                                          'Finish it before starting another.'},
                                status=status.HTTP_409_CONFLICT)
            call = SmartfloCall.objects.create(
                direction=SmartfloCall.DIRECTION_OUTBOUND,
                agent=request.user,
                lead=lead,
                customer_number_e164=destination,
                did_number=caller_id,  # the number the lead sees
                status=SmartfloCall.INITIATED,
                # start_at is left for Smartflo's start_stamp; the ledger falls back to created_at
            )

        fmt = getattr(settings, 'SMARTFLO_NUMBER_FORMAT', 'digits') or 'digits'
        try:
            ref_id = client.click_to_call(
                agent_number=agent.smartflo_agent_id or format_for_smartflo(agent.agent_number, fmt),
                destination_number=format_for_smartflo(destination, fmt),
                caller_id=format_for_smartflo(caller_id, fmt),
                custom_identifier={'crm_call_id': str(call.pk), 'lead_id': str(lead.pk)},
            )
        except client.SmartfloCallPending as exc:
            # Smartflo got the request but answered too slowly: the call is usually ringing already. Not a
            # failure and never retried (a retry would ring the agent twice). The call stays INITIATED and
            # webhooks match it by custom_identifier.crm_call_id.
            logger.warning('[smartflo] click_to_call reply timed out for call %s, treating as pending: %s',
                           call.pk, exc)
            return Response({
                'call_id': call.pk,
                'customer_number': destination,  # the app recognises the ring-back of this call by it
                'status': 'pending',
                'message': 'Call is being connected. Please answer the incoming call.',
            }, status=status.HTTP_202_ACCEPTED)
        except client.SmartfloError as exc:
            call.status = SmartfloCall.FAILED
            call.error_message = exc.message[:500]
            call.save(update_fields=['status', 'error_message', 'updated_at'])
            logger.warning('[smartflo] click_to_call failed for call %s: %s (%s)', call.pk, exc.message, exc.kind)
            return Response({'error': exc.message, 'code': exc.kind, 'call_id': call.pk},
                            status=ERROR_HTTP_STATUS.get(exc.kind, status.HTTP_502_BAD_GATEWAY))

        if ref_id:
            call.ref_id = str(ref_id)
            call.save(update_fields=['ref_id', 'updated_at'])
        return Response({
            'call_id': call.pk,
            'ref_id': call.ref_id,
            'customer_number': destination,  # the app recognises the ring-back of this call by it
            'status': call.status,
            'message': 'Your phone will ring first. Answer it to be connected to the lead.',
        }, status=status.HTTP_202_ACCEPTED)


class SmartfloWebhookView(APIView):
    """Receives Smartflo call events. Secret header required; never throttled; always 200 once authenticated."""
    authentication_classes = []  # no session auth -> no CSRF enforcement
    permission_classes = [permissions.AllowAny]
    throttle_classes = []        # default anon/write throttles would 429 Smartflo's few source IPs

    def post(self, request):
        return self._handle(request, request.data)

    def get(self, request):
        # Smartflo webhooks can also be configured as GET with query params
        return self._handle(request, request.query_params)

    def _handle(self, request, payload):
        _require_feature()
        ok, reason = check_webhook_request(request)
        if not ok:
            logger.warning('[smartflo] webhook rejected from %s: %s', client_ip(request), reason)
            return Response({'error': 'forbidden'}, status=status.HTTP_403_FORBIDDEN)

        if hasattr(payload, 'dict'):
            payload = payload.dict()
        if not isinstance(payload, dict):
            payload = {'_raw': payload}
        event = SmartfloEvent.objects.create(
            payload=payload,
            headers={h: request.headers.get(h) for h in LOGGED_HEADERS if request.headers.get(h)},
            remote_ip=client_ip(request)[:64],
        )
        try:
            call = process_payload(payload)
            event.call = call
            event.processed = True
            event.save(update_fields=['call', 'processed'])
        except EventError as exc:
            event.error = str(exc)
            event.save(update_fields=['error'])
            logger.warning('[smartflo] webhook event %s not usable: %s', event.pk, exc)
        except Exception as exc:  # never make Smartflo retry because of our bug; the raw event is kept
            event.error = f'{type(exc).__name__}: {exc}'
            event.save(update_fields=['error'])
            logger.exception('[smartflo] webhook event %s failed', event.pk)
        return Response({'status': 'ok'}, status=status.HTTP_200_OK)


RECENTLY_ENDED_WINDOW = datetime.timedelta(minutes=15)
UNMATCHED_LOOKBACK = datetime.timedelta(days=30)


def _is_admin(user):
    return bool(user.is_superuser or getattr(user, 'role', '') in ('SUPER_ADMIN', 'ADMIN'))


def _own_call_or_error(request, call_id):
    """(call, None) for the caller's own Smartflo call (admins: any), else (None, error Response)."""
    agent = enabled_agent_for(request.user)
    if agent is None and not _is_admin(request.user):
        return None, Response({'error': 'Smartflo calling is not enabled for your account.'},
                              status=status.HTTP_403_FORBIDDEN)
    qs = SmartfloCall.objects.select_related('lead', 'lead__assigned_to')
    if not _is_admin(request.user):
        qs = qs.filter(agent=request.user)
    call = qs.filter(pk=call_id).first()
    if call is None:
        return None, Response({'error': 'Call not found.'}, status=status.HTTP_404_NOT_FOUND)
    return call, None


def _active_summary(call):
    return call_summary(call, in_progress=call.status in (SmartfloCall.INITIATED, SmartfloCall.ANSWERED))


class ActiveCallView(APIView):
    """The salesperson's Smartflo call for the pop-up, with a lead summary. {"call": null} when there is none.

    ?call_id=<id>: exactly that call (the app knows it from click-to-call), whatever its age; 404 unless it is
    the caller's own call (same rule as _own_call_or_error).
    Without call_id (older apps, incoming calls): the NEWEST call by created_at among the caller's calls
    created or ended in the last 15 minutes, plus a still-ANSWERED call (long call, hangup not arrived yet).
    Ordered by created_at, never updated_at: saving notes on an older call must not make it win over a newer
    call (e.g. a click-to-call still INITIATED because its webhooks are late)."""
    permission_classes = [permissions.IsAuthenticated]

    def get(self, request):
        _require_feature()
        if enabled_agent_for(request.user) is None:
            return Response({'error': 'Smartflo calling is not enabled for your account.'},
                            status=status.HTTP_403_FORBIDDEN)
        raw_call_id = request.query_params.get('call_id')
        if raw_call_id not in (None, ''):
            try:
                call_id = int(raw_call_id)
            except (TypeError, ValueError):
                return Response({'error': 'Call not found.'}, status=status.HTTP_404_NOT_FOUND)
            call, error = _own_call_or_error(request, call_id)
            if error:
                return error
            return Response({'call': _active_summary(call)})

        now = timezone.now()
        mine = SmartfloCall.objects.select_related('lead', 'lead__assigned_to').filter(agent=request.user)
        newest = mine.filter(
            Q(created_at__gte=now - RECENTLY_ENDED_WINDOW)
            | Q(end_at__gte=now - RECENTLY_ENDED_WINDOW)
            | Q(status=SmartfloCall.ANSWERED, updated_at__gte=now - ACTIVE_ANSWERED_WINDOW)
        ).order_by('-created_at', '-pk').first()
        return Response({'call': _active_summary(newest) if newest else None})


class UnmatchedCallsView(APIView):
    """The caller's Smartflo calls of the last 30 days with no lead (admins: everyone's), so the apps can
    offer "Create lead from this call" on exactly those rows."""
    permission_classes = [permissions.IsAuthenticated]

    def get(self, request):
        _require_feature()
        if enabled_agent_for(request.user) is None and not _is_admin(request.user):
            return Response({'results': []})
        qs = SmartfloCall.objects.filter(lead__isnull=True, interaction__isnull=False,
                                         created_at__gte=timezone.now() - UNMATCHED_LOOKBACK)
        if not _is_admin(request.user):
            qs = qs.filter(agent=request.user)
        return Response({'results': [unmatched_call_row(c) for c in qs.order_by('-created_at')[:500]]})


class CreateLeadFromCallView(APIView):
    """POST {first_name?, last_name?}: new lead from an unmatched call, assigned to the call's salesperson."""
    permission_classes = [permissions.IsAuthenticated]

    def post(self, request, call_id):
        _require_feature()
        call, error = _own_call_or_error(request, call_id)
        if error:
            return error
        try:
            lead, created = create_lead_from_call(call.pk, request.user,
                                                  first_name=request.data.get('first_name', ''),
                                                  last_name=request.data.get('last_name', ''))
        except LeadActionError as exc:
            return Response({'error': exc.message}, status=exc.http_status)
        return Response({
            'lead_id': lead.pk,
            'crm_id': lead.crm_student_id,
            'created': created,
            'message': 'Lead created and assigned to you.' if created
            else 'This number already belongs to a lead; the call is now linked to it.',
        }, status=status.HTTP_201_CREATED if created else status.HTTP_200_OK)


class CallNotesView(APIView):
    """POST {notes?, next_followup_date?, pipeline_status?}: post-call notes from the pop-up.
    Used instead of PATCH /crm/interactions/<id>/ so a Smartflo row's status/duration are never touched."""
    permission_classes = [permissions.IsAuthenticated]

    def post(self, request, call_id):
        _require_feature()
        call, error = _own_call_or_error(request, call_id)
        if error:
            return error
        followup = request.data.get('next_followup_date') or None
        if followup:
            from django.utils.dateparse import parse_datetime
            parsed = parse_datetime(str(followup))
            if parsed is None:
                return Response({'error': 'next_followup_date must be an ISO date-time.'},
                                status=status.HTTP_400_BAD_REQUEST)
            followup = parsed
        call, task = save_call_notes(call, request.user, notes=request.data.get('notes', ''),
                                     next_followup_date=followup,
                                     pipeline_status=request.data.get('pipeline_status', ''))
        call.refresh_from_db()
        return Response({'call': call_summary(call, in_progress=call.status in (SmartfloCall.INITIATED,
                                                                              SmartfloCall.ANSWERED)),
                         'task_id': task.pk if task else None})


class CallRecordingView(APIView):
    """GET: stream a Smartflo call recording (signed link, or a signed-in user who may see the call).
    The recording is copied from Smartflo on first play if the sync job has not done it yet."""
    permission_classes = [permissions.AllowAny]  # access decided below: signature or visibility

    def get(self, request, call_id):
        _require_feature()
        call = SmartfloCall.objects.select_related('lead').filter(pk=call_id).first()
        if call is None:
            raise Http404()
        if not (recordings.valid_signature(call.pk, request.query_params.get('sig'))
                or self._user_may_see(request.user, call)):
            return Response({'error': 'forbidden'}, status=status.HTTP_403_FORBIDDEN)
        if call.status not in (SmartfloCall.ANSWERED, SmartfloCall.COMPLETED) or not recordings.has_recording(call):
            raise Http404()
        if not call.recording_file and not recordings.download_recording(call):
            return Response({'error': 'The recording is not available yet. Please try again later.'},
                            status=status.HTTP_502_BAD_GATEWAY)
        try:
            handle = call.recording_file.open('rb')
        except Exception:
            logger.exception('[smartflo] stored recording for call %s could not be opened', call.pk)
            raise Http404()
        response = FileResponse(handle, content_type=recordings.content_type_for(call))
        response['Content-Disposition'] = f'inline; filename="smartflo_call_{call.pk}"'
        response['X-Content-Type-Options'] = 'nosniff'
        response['Cache-Control'] = 'private, max-age=3600'
        return response

    @staticmethod
    def _user_may_see(user, call):
        if not user or not user.is_authenticated:
            return False
        if _is_admin(user) or call.agent_id == user.id:
            return True
        return bool(call.lead_id) and visible_leads(user).filter(pk=call.lead_id).exists()


class TelephonyConfigView(APIView):
    """What the apps need to decide whether to show Smartflo buttons and skip logging Smartflo calls.
    Always 200; with the feature off (or for mentors / non-agents) it simply says enabled=false."""
    permission_classes = [permissions.IsAuthenticated]

    def get(self, request):
        agent = enabled_agent_for(request.user) if feature_enabled() else None
        if agent is None:
            return Response({'enabled': False, 'did_number': None, 'smartflo_numbers': []})
        numbers = sorted(set(TelephonyAgent.objects.exclude(did_number__isnull=True).exclude(did_number='')
                             .values_list('did_number', flat=True)))
        data = {
            'enabled': True,
            'did_number': agent.did_number,
            'smartflo_numbers': numbers,
        }
        if is_super_admin(request.user):
            # Helpers call with the lead owner's number (see caller_id_for); tell the apps whose numbers qualify,
            # so they can grey the button out up front instead of failing on click.
            data['helper'] = True
            data['owner_caller_id_user_ids'] = owner_caller_id_user_ids(request.user)
        return Response(data)
