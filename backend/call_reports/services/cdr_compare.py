"""
Read-only comparison of the report's calls with Smartflo's own call records (GET /v1/call/records).
Runs only AFTER the CEO messages were sent; its result goes to the send log and an admin alert, never to the
CEO. Writes nothing to calls (telephony.client.fetch_call_records only; never cdr.sync_window).

Each record is attributed with the same rules as the webhooks (services/events.py: inbound -> owner of the
dialled number; outbound -> the agent whose phone answered, then the number's owner). Compared per person:
outgoing and incoming counts, and the call ids on each side. Not compared, on purpose:
- talk time (the CRM keeps the customer's talk time; the record counts the salesperson's leg too),
- connected (a record says "answered" when only the salesperson answered a click-to-call).
"""
from collections import defaultdict

from telephony import client
from telephony.payload import parse_payload
from telephony.services import cdr, events

from .daily_calls import ADMIN_ROLE, REPORT_ROLES, smartflo_sales_calls

MAX_LISTED = 50


def fetch_records(start, end):
    records = []
    for page in range(1, cdr.MAX_PAGES + 1):
        data = client.fetch_call_records(from_dt=start, to_dt=end, page=page, limit=cdr.PAGE_LIMIT)
        results = data.get('results') or []
        records.extend(results)
        try:
            total = int(data.get('count') or 0)
        except (TypeError, ValueError):
            total = 0
        if not results or len(results) < cdr.PAGE_LIMIT or (total and page * cdr.PAGE_LIMIT >= total):
            break
    return records


def _agent_user(payload):
    ev = parse_payload(payload)
    if ev.direction == 'INBOUND':
        agent = events.agent_for_did(ev.called_e164)
    else:
        agent = events._agent_for_outbound(ev)
    return agent.user if agent else None


def compare(start, end):
    counts = defaultdict(lambda: {'crm': {'outgoing': 0, 'incoming': 0}, 'cdr': {'outgoing': 0, 'incoming': 0}})
    names = {}
    cdr_ids, crm_ids = set(), set()
    unattributed = admin_records = no_id = 0

    for record in fetch_records(start, end):
        payload = cdr.record_to_payload(record)
        call_id = payload.get('call_id')
        direction = {'outbound': 'outgoing', 'inbound': 'incoming'}.get(payload.get('direction'))
        if not call_id or not direction:
            no_id += 1
            continue
        user = _agent_user(payload)
        if user is None:
            unattributed += 1  # a number that is not a CRM agent's
            continue
        cdr_ids.add(str(call_id))
        role = str(user.role or '').upper().strip()
        if role == ADMIN_ROLE:
            admin_records += 1
            continue
        if role not in REPORT_ROLES:
            unattributed += 1
            continue
        counts[user.pk]['cdr'][direction] += 1
        names[user.pk] = (user.get_full_name() or '').strip() or user.username

    crm_without_call_id = 0
    rows = (smartflo_sales_calls(start, end)
            .values_list('author_id', 'author__role', 'author__username', 'author__first_name', 'author__last_name',
                         'call_direction', 'smartflo_call__call_id'))
    for author_id, role, username, first, last, direction, call_id in rows:
        if call_id:
            crm_ids.add(str(call_id))
        else:
            crm_without_call_id += 1
        if str(role or '').upper().strip() not in REPORT_ROLES:
            continue
        key = {'OUTGOING': 'outgoing', 'INCOMING': 'incoming'}.get(direction)
        if key:
            counts[author_id]['crm'][key] += 1
            names.setdefault(author_id, f'{first or ""} {last or ""}'.strip() or username)

    per_person = [
        {'user_id': uid, 'name': names.get(uid, str(uid)), **c}
        for uid, c in sorted(counts.items(), key=lambda kv: names.get(kv[0], ''))
        if c['crm'] != c['cdr']
    ]
    missing_in_crm = sorted(cdr_ids - crm_ids)
    missing_in_cdr = sorted(crm_ids - cdr_ids)
    mismatch = bool(per_person or missing_in_crm or missing_in_cdr)
    return {
        'status': 'mismatch' if mismatch else 'match',
        'window': [start.isoformat(), end.isoformat()],
        'cdr_records': len(cdr_ids) + unattributed + no_id,
        'per_person': per_person,
        'missing_in_crm': missing_in_crm[:MAX_LISTED], 'missing_in_crm_count': len(missing_in_crm),
        'missing_in_cdr': missing_in_cdr[:MAX_LISTED], 'missing_in_cdr_count': len(missing_in_cdr),
        'crm_without_call_id': crm_without_call_id,
        'cdr_admin_records': admin_records,
        'cdr_unattributed': unattributed,
        'cdr_without_id': no_id,
        'not_compared': 'talk time and connected (different definitions in the call records)',
    }


def summary_text(result):
    if result.get('status') == 'error':
        return f"CDR comparison failed: {result.get('error')}"
    parts = []
    for p in result.get('per_person', [])[:5]:
        parts.append(f"{p['name']}: CRM out {p['crm']['outgoing']}/in {p['crm']['incoming']}, "
                     f"Smartflo out {p['cdr']['outgoing']}/in {p['cdr']['incoming']}")
    if result.get('missing_in_crm_count'):
        parts.append(f"{result['missing_in_crm_count']} Smartflo call(s) not in the CRM")
    if result.get('missing_in_cdr_count'):
        parts.append(f"{result['missing_in_cdr_count']} CRM call(s) not in Smartflo records")
    return '; '.join(parts) or 'no differences'
