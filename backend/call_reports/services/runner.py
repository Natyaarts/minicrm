"""
The daily sales call report run (call_reports send_daily_call_report). Order of a scheduled run:

1. Rows stuck in SENDING for CALL_REPORT_STUCK_MINUTES -> UNKNOWN + admin alert (never retried automatically).
2. Feature switch (remembered in DailyCallReportState.enabled_since); yesterday's report checked once if the
   server was down over its cutoff; weekday and window (CALL_REPORT_SEND_TIME <= now < CALL_REPORT_CUTOFF_TIME,
   IST); after the cutoff, today's report checked once.
3. A log row per recipient; nothing to do once every row is ACCEPTED / UNKNOWN / out of attempts.
4. The existing Smartflo CDR sync for today (shared lock). A failure alerts admins; the report still goes out.
5. Numbers (daily_calls), PNG (report_image), one image upload, then one claim + send per recipient.
6. After every send of the run: the read-only CDR comparison -> send log + admin alert. Any error there is
   only recorded: the CEO messages have already gone.
"""
import datetime
import logging

from django.db import transaction
from django.db.models import F, Q
from django.utils import timezone

from ..conf import IST, mask_number
from ..models import DailyCallReportSend, DailyCallReportState
from . import alerts, cdr_compare, cdr_today, daily_calls, image_store, interakt, report_image

logger = logging.getLogger(__name__)

RETRYABLE = (DailyCallReportSend.PENDING, DailyCallReportSend.FAILED)
# Rows that need no "not sent by the cutoff" alert: sent, in progress, or already alerted (unknown / out of attempts)
_DONE_Q = (Q(status__in=[DailyCallReportSend.ACCEPTED, DailyCallReportSend.UNKNOWN, DailyCallReportSend.SENDING])
           | Q(exhausted_alert_sent=True))


def now_ist(now=None):
    return timezone.localtime(now or timezone.now(), IST)


def _append_history(row, event, now, **extra):
    history = list(row.history or [])
    history.append({'at': now.isoformat(), 'event': event, **extra})
    return history


# ---- 1. stuck rows ---------------------------------------------------------------------------------------------

def sweep_stuck(cfg, now):
    """SENDING rows older than stuck_minutes -> UNKNOWN (the process died mid-send: WhatsApp may have sent it)."""
    limit = now - datetime.timedelta(minutes=cfg.stuck_minutes)
    stuck = list(DailyCallReportSend.objects.filter(status=DailyCallReportSend.SENDING, claimed_at__lt=limit))
    for row in stuck:
        changed = DailyCallReportSend.objects.filter(pk=row.pk, status=DailyCallReportSend.SENDING).update(
            status=DailyCallReportSend.UNKNOWN,
            last_error=f'Left in "sending" since {row.claimed_at.isoformat()} (the run stopped mid-send). '
                       'Interakt may or may not have queued it.',
            history=_append_history(row, 'stuck_sending_to_unknown', now),
        )
        if changed:
            alerts.notify_admins(
                f'{row.report_date} status unknown',
                f'The report to {mask_number(row.recipient)} for {row.report_date} was interrupted while sending. '
                'Check Interakt / WhatsApp; if it did not arrive, resend with: '
                f'manage.py send_daily_call_report --date {row.report_date} --force')
    return len(stuck)


# ---- 3. rows and claim -----------------------------------------------------------------------------------------

def ensure_rows(report_date, recipients):
    rows = []
    for number in recipients:
        row, _ = DailyCallReportSend.objects.get_or_create(report_date=report_date, recipient=number, is_test=False)
        rows.append(row)
    return rows


def force_reset(rows, now):
    """--force: every row (even ACCEPTED / UNKNOWN) goes back to PENDING with 0 attempts; the old state is kept in
    history. SENDING rows are left alone (another run is sending right now)."""
    for row in rows:
        if row.status == DailyCallReportSend.SENDING:
            continue
        DailyCallReportSend.objects.filter(pk=row.pk).exclude(status=DailyCallReportSend.SENDING).update(
            status=DailyCallReportSend.PENDING, attempts=0, exhausted_alert_sent=False,
            history=_append_history(row, 'forced_resend', now, previous_status=row.status,
                                    previous_message_id=row.message_id, previous_accepted_at=(
                                        row.accepted_at.isoformat() if row.accepted_at else None)),
        )


def claim(row_id, max_attempts, now):
    """PENDING / FAILED -> SENDING with a conditional UPDATE. True only for the one process that got it."""
    return DailyCallReportSend.objects.filter(
        pk=row_id, status__in=RETRYABLE, attempts__lt=max_attempts,
    ).update(status=DailyCallReportSend.SENDING, attempts=F('attempts') + 1, claimed_at=now,
             updated_at=timezone.now()) == 1


def _sendable(rows, max_attempts):
    fresh = DailyCallReportSend.objects.filter(pk__in=[r.pk for r in rows])
    return list(fresh.filter(status__in=RETRYABLE, attempts__lt=max_attempts).order_by('pk'))


# ---- 5. send ---------------------------------------------------------------------------------------------------

def _finish(row_id, **fields):
    DailyCallReportSend.objects.filter(pk=row_id, status=DailyCallReportSend.SENDING).update(
        updated_at=timezone.now(), **fields)


def send_rows(cfg, rows, report, png, now, write=None):
    """Claim and send each row. Returns {'accepted': [...ids], 'failed': [...], 'unknown': [...], 'skipped': [...]}.

    One image per run, shared by its recipients: uploaded to the private bucket after the claim, its pre-signed
    link passed to Interakt and then dropped (never stored, printed or logged)."""
    result = {'accepted': [], 'failed': [], 'unknown': [], 'skipped': []}
    claimed = [row for row in rows if claim(row.pk, cfg.max_attempts if not row.is_test else 1, now)]
    result['skipped'] = [row.pk for row in rows if row not in claimed]
    if not claimed:
        return result
    DailyCallReportSend.objects.filter(pk__in=[r.pk for r in claimed]).update(snapshot=report)

    try:
        key, image_url = image_store.upload_png(cfg, png)
    except image_store.ImageStoreError as exc:
        # Nothing was sent to anyone: a clear failure, retried on the next runs within the attempt limit
        error = image_store.redact(exc, cfg)
        for row in claimed:
            _finish(row.pk, status=DailyCallReportSend.FAILED, last_error=error)
            result['failed'].append(row.pk)
        logger.warning('[call_report] %s: image upload failed: %s', report['date'], error)
        return result
    DailyCallReportSend.objects.filter(pk__in=[r.pk for r in claimed]).update(image_key=key)

    params = daily_calls.template_params(report)
    for row in claimed:
        try:
            message_id = interakt.send_template(cfg, row.recipient, image_url, params, callback_data=row.pk)
        except interakt.InteraktError as exc:
            error = image_store.redact(exc.message, cfg, (image_url,))
            outcome = 'failed' if exc.retryable else 'unknown'
            _finish(row.pk, status=DailyCallReportSend.FAILED if exc.retryable else DailyCallReportSend.UNKNOWN,
                    last_error=error)
            result[outcome].append(row.pk)
            logger.warning('[call_report] %s -> %s: %s: %s', report['date'], mask_number(row.recipient), outcome, error)
        else:
            _finish(row.pk, status=DailyCallReportSend.ACCEPTED, accepted_at=timezone.now(), message_id=message_id,
                    last_error='')
            result['accepted'].append(row.pk)
            if write:
                write(f"accepted by Interakt for {mask_number(row.recipient)} (message id {message_id}; "
                      'delivery is not confirmed by this run)')
    del image_url
    return result


def _alert_send_problems(cfg, result, report_date):
    for row in DailyCallReportSend.objects.filter(pk__in=result['unknown']):
        alerts.notify_admins(
            f'{report_date} status unknown',
            f'Interakt did not confirm it accepted the report to {mask_number(row.recipient)} for {report_date} '
            f'({row.last_error[:200]}). Check Interakt / WhatsApp; if it did not arrive, resend with '
            f'--date {report_date} --force.')
    exhausted = DailyCallReportSend.objects.filter(
        pk__in=result['failed'], is_test=False, attempts__gte=cfg.max_attempts, exhausted_alert_sent=False)
    for row in exhausted:
        if DailyCallReportSend.objects.filter(pk=row.pk, exhausted_alert_sent=False).update(exhausted_alert_sent=True):
            alerts.notify_admins(
                f'{report_date} not sent',
                f'The report to {mask_number(row.recipient)} for {report_date} failed {row.attempts} times and '
                f'will not be retried: {row.last_error[:200]}. Fix the cause, then resend with: '
                f'manage.py send_daily_call_report --date {report_date} --force')


def record_switch(enabled, now):
    """Remember when the feature was switched on (cleared when a run sees it off). Writes nothing while it stays
    off and was never on."""
    if enabled:
        DailyCallReportState.objects.get_or_create(pk=1, defaults={'enabled_since': now})
        DailyCallReportState.objects.filter(pk=1, enabled_since__isnull=True).update(
            enabled_since=now, updated_at=timezone.now())
    else:
        DailyCallReportState.objects.filter(pk=1, enabled_since__isnull=False).update(
            enabled_since=None, updated_at=timezone.now())


def check_missed(cfg, report_date, note=''):
    """
    Once per report date: alert admins if it was not accepted for every recipient. Called by the first run after
    that day's cutoff, or by the first run of the next day (the server was down over the cutoff). Not for a
    skipped weekday, a day whose cutoff came before the feature was switched on, or a date already checked.
    Returns the masked-out recipients alerted about, or None when the date was not checked.
    """
    if report_date.weekday() in cfg.skip_weekdays:
        return None
    state = DailyCallReportState.objects.filter(pk=1).first()
    if state is None or state.enabled_since is None or state.enabled_since >= cfg.cutoff_at(report_date):
        return None
    claimed = DailyCallReportState.objects.filter(pk=1).filter(
        Q(missed_checked_through__isnull=True) | Q(missed_checked_through__lt=report_date),
    ).update(missed_checked_through=report_date, updated_at=timezone.now())
    if not claimed:
        return None  # already checked (and alerted if needed)
    return alert_missed_cutoff(cfg, report_date, note=note)


def alert_missed_cutoff(cfg, report_date, note=''):
    """After the cutoff: tell admins about every recipient whose report was not sent today (still failing, never
    attempted because the server was down, ...). Rows already reported (exhausted / UNKNOWN) are not repeated;
    notify_admins drops repeats of the same message, so the 5-minute runs until midnight alert once."""
    done = set(DailyCallReportSend.objects.filter(
        report_date=report_date, is_test=False, recipient__in=cfg.recipients,
    ).filter(_DONE_Q).values_list('recipient', flat=True))
    missing = [n for n in cfg.recipients if n not in done]
    if missing:
        alerts.notify_admins(
            f'{report_date} not sent by the cutoff',
            f"The report for {report_date} was not sent to {', '.join(mask_number(n) for n in missing)} before "
            f'{cfg.cutoff_time:%H:%M} IST.{note} Send it with: manage.py send_daily_call_report --date {report_date}')
    return missing


# ---- 6. CDR comparison -----------------------------------------------------------------------------------------

def run_comparison(report, row_ids):
    """Never raises."""
    try:
        result = cdr_compare.compare(datetime.datetime.fromisoformat(report['window_start']),
                                     datetime.datetime.fromisoformat(report['up_to']))
    except Exception as exc:
        logger.warning('[call_report] CDR comparison for %s failed: %s', report['date'], exc)
        result = {'status': 'error', 'error': str(getattr(exc, 'message', '') or exc)[:500]}
    try:
        DailyCallReportSend.objects.filter(pk__in=row_ids).update(cdr_compare=result)
        if result.get('status') != 'match':
            alerts.notify_admins(f"{report['date']} Smartflo records differ" if result.get('status') == 'mismatch'
                                 else f"{report['date']} CDR comparison failed",
                                 cdr_compare.summary_text(result), level='WARNING')
    except Exception:
        logger.exception('[call_report] could not store the CDR comparison')
    return result


# ---- entry points ----------------------------------------------------------------------------------------------

def build(cfg, report_date, now):
    report = daily_calls.build_report(report_date, now)
    png = report_image.render_png(report, font_path=cfg.font_path)
    return report, png


def run_scheduled(cfg, now=None, report_date=None, force=False, write=None):
    """The timer run (and --date / --force). Returns a short outcome string."""
    write = write or (lambda line: None)
    real_clock = now is None  # tests pass a fixed now; a real run builds "up to" the moment after the sync
    now = now or timezone.now()
    local = now_ist(now)
    sweep_stuck(cfg, now)

    record_switch(cfg.enabled, now)
    if not cfg.enabled:
        return 'off: CALL_REPORT_ENABLED is false'
    manual = report_date is not None or force
    report_date = report_date or local.date()
    if report_date > local.date():
        return f'nothing to do: {report_date} is in the future'
    if not manual:
        # No run after yesterday's cutoff (server down until after midnight): check it now, once
        check_missed(cfg, local.date() - datetime.timedelta(days=1),
                     note=' No run checked it at the cutoff (the server or the timer was probably down).')
        ok, reason = cfg.in_window(local)
        if not ok:
            if local.time() >= cfg.cutoff_time:
                check_missed(cfg, report_date)
            return f'nothing to do: {reason}'
    if not cfg.recipients:
        alerts.notify_admins('no recipients', 'CALL_REPORT_ENABLED is on but CALL_REPORT_RECIPIENTS is empty.')
        return 'not sent: CALL_REPORT_RECIPIENTS is empty'
    if not cfg.whatsapp_configured:
        alerts.notify_admins('Interakt not configured',
                             'CALL_REPORT_ENABLED is on but INTERAKT_API_KEY, CALL_REPORT_TEMPLATE_NAME or '
                             'CALL_REPORT_S3_BUCKET is missing.')
        return 'not sent: Interakt / S3 is not configured'

    with transaction.atomic():
        rows = ensure_rows(report_date, cfg.recipients)
    if force:
        force_reset(rows, now)
    todo = _sendable(rows, cfg.max_attempts)
    if not todo:
        return f'nothing to do: the {report_date} report is already accepted by Interakt (or waiting for an admin)'

    sync = cdr_today.sync_today(cfg, report_date, now) if report_date == local.date() else {
        'status': 'skipped', 'reason': 'not today'}
    DailyCallReportSend.objects.filter(pk__in=[r.pk for r in todo]).update(cdr_sync=sync)
    write(f"CDR sync: {sync['status']}{' - ' + sync.get('error', sync.get('reason', '')) if sync['status'] != 'ok' else ''}")
    if sync['status'] == 'failed':
        alerts.notify_admins(f'{report_date} Smartflo sync failed',
                             f"The call-records sync before the report failed ({sync.get('error', '')[:200]}). "
                             'The report will still be sent; late calls may be missing from it.')

    report, png = build(cfg, report_date, timezone.now() if real_clock else now)
    result = send_rows(cfg, todo, report, png, now, write=write)
    _alert_send_problems(cfg, result, report_date)

    if result['accepted']:
        run_comparison(report, result['accepted'])
    return (f"{report_date}: accepted {len(result['accepted'])}, failed {len(result['failed'])}, "
            f"unknown {len(result['unknown'])}, skipped {len(result['skipped'])}")


def run_test(cfg, recipients, now=None, report_date=None, write=None):
    """--test: real send to the test number(s) only. Works with the feature switched off; never touches the
    CEO's rows; no CDR sync, no comparison; one attempt per row."""
    now = now or timezone.now()
    report_date = report_date or now_ist(now).date()
    if not cfg.whatsapp_configured:
        return 'not sent: Interakt / S3 is not configured'
    report, png = build(cfg, report_date, now)
    rows = [DailyCallReportSend.objects.create(report_date=report_date, recipient=n, is_test=True)
            for n in recipients]
    result = send_rows(cfg, rows, report, png, now, write=write)
    for row in DailyCallReportSend.objects.filter(pk__in=result['failed'] + result['unknown']):
        if write:
            write(f"test send to {mask_number(row.recipient)}: {row.status} - {row.last_error}")
    return (f"test {report_date}: accepted {len(result['accepted'])}, failed {len(result['failed'])}, "
            f"unknown {len(result['unknown'])}")
