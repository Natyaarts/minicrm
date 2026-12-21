"""
Before the report is built: run the EXISTING Smartflo call-records sync (telephony.services.cdr.sync_window,
unchanged) for the report's whole window (previous day 17:30 to 17:30 IST, or up to now if that is earlier),
so calls whose webhooks are late or lost are counted.

Shared lock: minicrm-smartflo-sync.service runs `flock -n /tmp/minicrm-smartflo-sync.lock ...`. flock(1) and
Python's fcntl.flock both use the flock(2) system call, so holding the same file here means the two syncs
never overlap, without changing that unit: while we hold it, the 15-minute run exits at once (it uses -n);
while it holds it, we wait up to CALL_REPORT_SYNC_LOCK_WAIT_SECONDS and then build the report anyway
(that run is filling the same calls).

Result (stored on the send log): {'status': 'ok' | 'failed' | 'busy' | 'skipped', ...}. Only 'failed' alerts
admins; whatever the result, the report is still built and sent.
"""
import contextlib
import logging
import os
import time

from django.conf import settings
from django.utils import timezone

logger = logging.getLogger(__name__)

POLL_SECONDS = 2


@contextlib.contextmanager
def shared_sync_lock(path, wait_seconds):
    """Yields True (held), False (another process holds it after waiting) or None (no flock here: Windows)."""
    try:
        import fcntl
    except ImportError:
        yield None
        return
    fd = open_lock_file(path)
    try:
        deadline = time.monotonic() + max(wait_seconds, 0)
        while True:
            try:
                fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
                break
            except BlockingIOError:
                if time.monotonic() >= deadline:
                    yield False
                    return
                time.sleep(POLL_SECONDS)
        try:
            yield True
        finally:
            fcntl.flock(fd, fcntl.LOCK_UN)
    finally:
        os.close(fd)


class LockFileError(OSError):
    pass


def open_lock_file(path):
    """A read-only descriptor of the lock file (flock works on read-only files). An existing file is opened
    WITHOUT O_CREAT: with Ubuntu's fs.protected_regular=1, O_CREAT on a file in sticky /tmp owned by another user is
    refused even for root. Only a missing file is created. Raises LockFileError with a readable reason."""
    try:
        try:
            return os.open(path, os.O_RDONLY)
        except FileNotFoundError:
            return os.open(path, os.O_RDONLY | os.O_CREAT, 0o664)
    except OSError as exc:
        raise LockFileError(f'cannot open the shared lock file {path} ({exc.strerror or exc}); it must be readable '
                            'by the user running minicrm-daily-call-report.service (the same user as '
                            'minicrm-smartflo-sync.service)') from exc


def sync_window(cfg, report_date, start, end, now):
    """Sync the Smartflo call records of [start, min(end, now))."""
    if not getattr(settings, 'SMARTFLO_ENABLED', False):
        return {'status': 'skipped', 'reason': 'SMARTFLO_ENABLED is off'}
    end = min(end, now)
    if end <= start:
        return {'status': 'skipped', 'reason': 'the window has not started'}
    began = timezone.now()
    try:
        with shared_sync_lock(cfg.sync_lock_path, cfg.sync_lock_wait_seconds) as held:
            if held is None:
                return {'status': 'skipped', 'reason': 'file locks are not available on this platform'}
            if held is False:
                return {'status': 'busy', 'reason': f'the 15-minute Smartflo sync still held the lock after '
                                                    f'{cfg.sync_lock_wait_seconds}s'}
            from telephony.services import cdr
            summary = cdr.sync_window(start, end)
    except LockFileError as exc:  # permissions on the shared lock: the sync is skipped, never run unlocked
        logger.warning('[call_report] CDR sync for %s not run: %s', report_date, exc)
        return {'status': 'failed', 'error': str(exc)[:500], 'reason': 'lock_permission'}
    except Exception as exc:  # API errors, anything: the report still goes out
        logger.warning('[call_report] CDR sync for %s failed: %s', report_date, exc)
        return {'status': 'failed', 'error': str(getattr(exc, 'message', '') or exc)[:500],
                'seconds': round((timezone.now() - began).total_seconds(), 1)}
    return {'status': 'ok', 'summary': summary, 'from': start.isoformat(), 'to': end.isoformat(), 'seconds': round((timezone.now() - began).total_seconds(), 1)}
