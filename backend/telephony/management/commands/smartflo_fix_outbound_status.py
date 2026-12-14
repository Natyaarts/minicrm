"""
Re-evaluate past click-to-call (outbound) Smartflo calls with the current rule and fix their LeadInteraction.

The rule (telephony/payload.py outbound_verdict, services/events.py outbound_transition): CONNECTED only if the
CUSTOMER answered (call_status of a hangup payload); everything else is MISSED, 0 sec, no recording link;
talk time = billsec - customer_ring_time. Each call's stored webhook events (SmartfloEvent) are replayed in the
order they arrived, through the same function the live webhook uses.

Dry run by default: nothing is written unless --apply is given. Never deletes anything. Inbound calls are not
touched. Calls with no stored hangup event (e.g. filled only by the call-records sync) are left as they are.
Agent-missed calls without a LeadInteraction get a MISSED row (author = salesperson, note
"Salesperson did not answer (Smartflo)") when the salesperson's agent row is enabled.

    python manage.py smartflo_fix_outbound_status                          # dry run, all outbound calls
    python manage.py smartflo_fix_outbound_status --since 2026-12-01
    python manage.py smartflo_fix_outbound_status --call 279 280 --show-events
    python manage.py smartflo_fix_outbound_status --since 2026-12-01 --apply
"""
import datetime

from django.core.management.base import BaseCommand, CommandError
from django.db import transaction
from django.utils import timezone
from django.utils.dateparse import parse_date, parse_datetime

from telephony import recordings
from telephony.models import SmartfloCall
from telephony.payload import FINAL_PRECEDENCE, parse_payload
from telephony.services import ledger
from telephony.services.events import outbound_transition

SIGNAL_KEYS = ('event', 'call_status', 'hangup_cause', 'billsec', 'customer_ring_time', 'duration',
               'x_call_connected', 'answer_stamp', 'end_stamp', 'missed_agents')


def replay(call):
    """(status, explicit, billsec, reason, events) from the call's stored events, oldest first."""
    status, explicit, billsec, reason = SmartfloCall.INITIATED, False, 0, 'no stored events'
    decided_by = None
    events = list(call.events.order_by('received_at', 'pk'))
    for event in events:
        ev = parse_payload(event.payload or {})
        before = (status, explicit, billsec)
        status, explicit, billsec, why = outbound_transition(status, explicit, billsec, ev)
        if (status, explicit, billsec) != before:
            decided_by = f'event {event.pk} ({ev.event or "no event"}): {why}'
    return status, explicit, billsec, decided_by or reason, events


def expected_li(call):
    """(call_status, call_duration, has recording link) the LeadInteraction should have, or None."""
    li_status = ledger.LEAD_INTERACTION_STATUS.get(call.status)
    if li_status is None:
        return None
    connected = li_status == 'CONNECTED'
    return li_status, (call.billsec if connected else 0), bool(connected and recordings.has_recording(call))


def fmt_li(values):
    status, duration, rec = values
    return f'{status} {duration}s rec={"yes" if rec else "no"}'


class Command(BaseCommand):
    help = 'Re-evaluate outbound Smartflo calls from stored events and fix their LeadInteraction (dry run unless --apply).'

    def add_arguments(self, parser):
        parser.add_argument('--since', help='Only calls created on/after this date or datetime (default: all)')
        parser.add_argument('--call', nargs='+', type=int, help='Only these SmartfloCall ids')
        parser.add_argument('--show-events', action='store_true',
                            help="Print each stored event's result signals (to check the rule against real data)")
        parser.add_argument('--apply', action='store_true', help='Write the changes (default: dry run)')
        parser.add_argument('--dry-run', action='store_true', help='Do not write anything (the default)')

    def handle(self, *args, **opts):
        if opts['apply'] and opts['dry_run']:
            raise CommandError('Use either --apply or --dry-run, not both.')
        apply = opts['apply']
        calls = SmartfloCall.objects.filter(direction=SmartfloCall.DIRECTION_OUTBOUND)
        if opts['since']:
            calls = calls.filter(created_at__gte=self._since(opts['since']))
        if opts['call']:
            calls = calls.filter(pk__in=opts['call'])

        counts = dict(examined=0, call_changed=0, li_updated=0, li_created=0, li_not_created=0,
                      no_hangup_event=0, unchanged=0)
        self.stdout.write(f"{'APPLY' if apply else 'DRY RUN (nothing written; use --apply)'}")
        for call_id in calls.order_by('created_at', 'pk').values_list('pk', flat=True):
            counts['examined'] += 1
            with transaction.atomic():
                call = SmartfloCall.objects.select_for_update(of=('self',)).select_related('agent', 'interaction').get(pk=call_id)
                self._one(call, apply, opts['show_events'], counts)
        self.stdout.write(self.style.SUCCESS(
            ('Applied: ' if apply else 'Dry run: ') + ', '.join(f'{k}={v}' for k, v in counts.items())))

    def _one(self, call, apply, show_events, counts):
        status, explicit, billsec, reason, events = replay(call)
        header = (f'call {call.pk} [ref {call.ref_id or "-"} / call {call.call_id or "-"}] '
                  f'agent={getattr(call.agent, "username", None) or "-"} lead={call.lead_id or "-"} '
                  f'{timezone.localtime(call.start_at or call.created_at):%Y-%m-%d %H:%M}')
        event_lines = [self._event_line(e) for e in events] if show_events else []

        if status not in FINAL_PRECEDENCE:
            counts['no_hangup_event'] += 1
            if show_events:
                self.stdout.write(f'{header}\n  skipped: no stored hangup event (now {call.status})')
                for line in event_lines:
                    self.stdout.write(line)
            return

        lines = []
        old_status, old_billsec = call.status, call.billsec
        if (call.status, call.status_explicit, call.billsec) != (status, explicit, billsec):
            lines.append(f'  status:  {old_status} ({old_billsec}s) -> {status} ({billsec}s)'
                         + ('' if explicit else ' [not final: no customer-leg result in the payload]'))
            counts['call_changed'] += 1
            call.status, call.status_explicit, call.billsec = status, explicit, billsec  # in memory for a dry run
            if apply:
                call.save(update_fields=['status', 'status_explicit', 'billsec', 'updated_at'])

        want = expected_li(call)
        li = call.interaction
        if li is not None and want is not None:
            have = ((li.call_status or ''), li.call_duration or 0, bool(li.recording_url))
            note = ledger._notes(call)
            fix_note = (not call.agent_notes and li.notes != note and li.notes in ledger._auto_notes(call))
            if have != want or fix_note:
                lines.append(f'  LI #{li.pk}: {fmt_li(have)} -> {fmt_li(want)}'
                             + (f' | note "{li.notes}" -> "{note}"' if fix_note else ''))
                counts['li_updated'] += 1
                if apply:
                    ledger.sync_interaction(call)
        elif want is not None:
            if call.agent_id and ledger._agent_enabled(call.agent_id):
                note = ledger._notes(call)
                lines.append(f'  LI new: {fmt_li(want)} author={call.agent.username} lead={call.lead_id or "-"} '
                             f'note="{call.agent_notes or note}"')
                counts['li_created'] += 1
                if apply:
                    created = ledger.sync_interaction(call)
                    if created is not None:
                        lines[-1] = lines[-1].replace('LI new', f'LI #{created.pk} created')
            else:
                lines.append('  LI: none created (no salesperson, or agent row disabled: the phone app logs it)')
                counts['li_not_created'] += 1

        if not lines:
            counts['unchanged'] += 1
            if not show_events:
                return
            lines.append(f'  unchanged: {call.status} ({call.billsec}s)')
        self.stdout.write(header)
        for line in lines:
            self.stdout.write(line)
        self.stdout.write(f'  reason:  {reason}')
        for line in event_lines:
            self.stdout.write(line)

    @staticmethod
    def _event_line(event):
        raw = parse_payload(event.payload or {}).raw
        signals = ' '.join(f'{k}={raw[k]!r}' for k in SIGNAL_KEYS if raw.get(k) not in (None, ''))
        return f'    event {event.pk} {timezone.localtime(event.received_at):%H:%M:%S}: {signals or "(no signals)"}'

    @staticmethod
    def _since(raw):
        dt = parse_datetime(raw)
        if dt is None:
            d = parse_date(raw)
            if d is None:
                raise CommandError(f'--since {raw!r}: use YYYY-MM-DD or an ISO datetime.')
            dt = datetime.datetime.combine(d, datetime.time.min)
        if timezone.is_naive(dt):
            dt = timezone.make_aware(dt)
        return dt
