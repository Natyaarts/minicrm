"""
Call-records (CDR) safety net: fills calls, durations and recordings that webhooks missed.

Every record goes through services.events.process_payload, i.e. the same matching and the same ledger as
webhooks, so a call is never logged twice. GET /v1/call/records fields used (docs, Dec 2026):
call_id, uuid, direction, status, service, date, time, end_stamp, call_duration, answered_seconds,
agent_number, client_number, did_number, recording_url, hangup_cause, missed_agents.
ASSUMPTION to confirm with a real response: 'date' + 'time' are the call start in the account timezone.

Click-to-call (outbound) records follow the same rule as webhooks (payload.outbound_verdict: connected only
if the CUSTOMER answered, per call_status), but are marked source=call_records so that they never override
a webhook's final verdict and never turn a missed call into a connected one (services/events.py).
"""
import datetime
import logging

from django.db.models import Q
from django.utils import timezone

from .. import client
from ..models import SmartfloCall
from ..payload import classify_direction, parse_ts
from ..phone import same_number, to_e164
from . import events

logger = logging.getLogger(__name__)

PAGE_LIMIT = 100
MAX_PAGES = 50
CLICK_TO_CALL_MATCH = datetime.timedelta(minutes=5)
FINAL = {SmartfloCall.COMPLETED, SmartfloCall.MISSED, SmartfloCall.CUSTOMER_MISSED, SmartfloCall.AGENT_MISSED}


def _first(record, *keys):
    for key in keys:
        value = record.get(key)
        if value not in (None, ''):
            return value
    return None


def record_direction(record):
    direction = classify_direction(record.get('direction'))
    if direction is None and 'click' in str(record.get('service') or '').lower():
        direction = 'OUTBOUND'
    return direction


def record_to_payload(record):
    """A call record as a webhook-shaped payload (event 'hangup': the call is over)."""
    direction = record_direction(record)
    client_number = _first(record, 'client_number', 'customer_number')
    did_number = _first(record, 'did_number', 'did')
    date, time_ = record.get('date'), record.get('time')
    start = f'{date} {time_}' if date and time_ and ':' not in str(date) else (date or None)
    payload = {
        'event': 'hangup',
        'source': 'call_records',
        'call_id': _first(record, 'call_id', 'uuid', 'id'),
        'direction': {'OUTBOUND': 'outbound', 'INBOUND': 'inbound'}.get(direction, record.get('direction')),
        'call_status': record.get('status'),
        'customer_number_with_prefix': client_number,
        'caller_id_number': client_number if direction == 'INBOUND' else did_number,
        'call_to_number': did_number if direction == 'INBOUND' else client_number,
        'answered_agent_number': record.get('agent_number'),
        'start_stamp': start,
        'end_stamp': record.get('end_stamp'),
        'duration': record.get('call_duration'),
        'billsec': _first(record, 'answered_seconds', 'billsec'),
        'recording_url': record.get('recording_url'),
        'hangup_cause': record.get('hangup_cause'),
        'missed_agents': record.get('missed_agents'),
    }
    return {k: v for k, v in payload.items() if v not in (None, '', [], {})}


def _attach_to_click_to_call(payload):
    """A click-to-call whose webhooks never arrived: link the record to our INITIATED/early call
    (same customer, around the same time) so it does not become a second call."""
    start = parse_ts(payload.get('start_stamp'))
    customer = to_e164(payload.get('customer_number_with_prefix') or payload.get('call_to_number'))
    if not start or not customer:
        return
    candidates = SmartfloCall.objects.filter(
        direction=SmartfloCall.DIRECTION_OUTBOUND, call_id__isnull=True,
        created_at__gte=start - CLICK_TO_CALL_MATCH, created_at__lte=start + CLICK_TO_CALL_MATCH,
    ).exclude(status=SmartfloCall.FAILED)
    for call in candidates.order_by('created_at'):
        if same_number(call.customer_number_e164, customer) and (
                not call.did_number or same_number(call.did_number, payload.get('caller_id_number'))):
            payload['custom_identifier'] = {'crm_call_id': str(call.pk)}
            return


def _already_complete(payload):
    call = SmartfloCall.objects.filter(call_id=payload.get('call_id')).first()
    if call is None or call.status not in FINAL:
        return False
    if call.direction == SmartfloCall.DIRECTION_OUTBOUND:
        # Outbound billsec is the customer's talk time, smaller than the record's billsec: compare recordings only
        return bool(call.recording_url_raw or not payload.get('recording_url'))
    try:
        billsec = int(float(payload.get('billsec') or 0))
    except (TypeError, ValueError):
        billsec = 0
    return call.billsec >= billsec and (call.recording_url_raw or not payload.get('recording_url'))


def sync_window(from_dt, to_dt, dry_run=False, log=None):
    """Returns a summary dict. Raises client.SmartfloError for API failures."""
    summary = {'records': 0, 'processed': 0, 'skipped': 0, 'unusable': 0}
    for page in range(1, MAX_PAGES + 1):
        data = client.fetch_call_records(from_dt=from_dt, to_dt=to_dt, page=page, limit=PAGE_LIMIT)
        results = data.get('results') or []
        for record in results:
            summary['records'] += 1
            payload = record_to_payload(record)
            if not payload.get('call_id'):
                summary['unusable'] += 1
                continue
            if _already_complete(payload):
                summary['skipped'] += 1
                continue
            if payload.get('direction') == 'outbound' and not SmartfloCall.objects.filter(
                    call_id=payload['call_id']).exists():
                _attach_to_click_to_call(payload)
            if dry_run:
                if log:
                    log(f'would process: {payload}')
                summary['processed'] += 1
                continue
            try:
                events.process_payload(payload)
                summary['processed'] += 1
            except events.EventError as exc:
                summary['unusable'] += 1
                logger.warning('[smartflo] call record %s not usable: %s', payload.get('call_id'), exc)
        try:
            total = int(data.get('count') or 0)
        except (TypeError, ValueError):
            total = 0
        if not results or len(results) < PAGE_LIMIT or (total and page * PAGE_LIMIT >= total):
            break
    return summary


def download_pending_recordings(since, limit=50):
    from ..recordings import download_recording
    pending = SmartfloCall.objects.filter(
        status__in=[SmartfloCall.ANSWERED, SmartfloCall.COMPLETED], created_at__gte=since,
    ).exclude(recording_url_raw='').filter(
        Q(recording_file='') | Q(recording_file__isnull=True)).order_by('-created_at')[:limit]
    ok = failed = 0
    for call in pending:
        if download_recording(call):
            ok += 1
        else:
            failed += 1
    return {'downloaded': ok, 'failed': failed}


def run(minutes=120, recording_days=2, max_downloads=50, dry_run=False, log=None):
    now = timezone.now()
    summary = sync_window(now - datetime.timedelta(minutes=minutes), now, dry_run=dry_run, log=log)
    if not dry_run:
        summary.update(download_pending_recordings(now - datetime.timedelta(days=recording_days), max_downloads))
    return summary
