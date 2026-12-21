"""
Settings of the daily sales call report, parsed and checked when the command runs (config/settings.py only
reads the raw environment strings, so a typo there never stops the site from starting).
"""
import datetime
from dataclasses import dataclass, field
from zoneinfo import ZoneInfo

from django.conf import settings

IST = ZoneInfo('Asia/Kolkata')

WEEKDAYS = {'mon': 0, 'tue': 1, 'wed': 2, 'thu': 3, 'fri': 4, 'sat': 5, 'sun': 6}


class ConfigError(ValueError):
    pass


def _s(name, default=''):
    value = getattr(settings, name, default)
    return default if value is None else value


def parse_time(value, name):
    try:
        hours, minutes = str(value).strip().split(':')
        return datetime.time(int(hours), int(minutes))
    except (TypeError, ValueError):
        raise ConfigError(f'{name} must be HH:MM (24-hour, IST), got {value!r}.')


def parse_bool(value, name):
    """true / false / 1 / 0 / empty (any case) -> bool. Anything else is an error, never a silent "off":
    e.g. `True # comment` (systemd does not strip inline comments) or a typo like `ture`."""
    if isinstance(value, bool):
        return value
    text = str(value if value is not None else '').strip().lower()
    if text in ('true', '1'):
        return True
    if text in ('false', '0', ''):
        return False
    raise ConfigError(f'{name} must be true, false, 1, 0 or empty, got {str(value)[:40]!r}.')


def parse_weekdays(value):
    """'Sun', 'sat, sun', 'Saturday' or 0-6 (Monday = 0) -> set of weekday numbers."""
    days = set()
    for part in str(value or '').replace(';', ',').split(','):
        part = part.strip().lower()
        if not part:
            continue
        if part.isdigit() and 0 <= int(part) <= 6:
            days.add(int(part))
        elif part[:3] in WEEKDAYS:
            days.add(WEEKDAYS[part[:3]])
        else:
            raise ConfigError(f'CALL_REPORT_SKIP_WEEKDAYS: unknown weekday {part!r}. Use Mon..Sun.')
    return days


def parse_numbers(value, name):
    """Comma separated phone numbers -> list of E.164 strings (deduplicated, order kept)."""
    from telephony.models import E164_RE
    from telephony.phone import to_e164

    numbers = []
    for part in str(value or '').replace(';', ',').split(','):
        part = part.strip()
        if not part:
            continue
        e164 = to_e164(part)
        if not e164 or not E164_RE.match(e164):
            raise ConfigError(f'{name}: {mask_number(part)!r} is not a valid phone number. '
                              'Use E.164, e.g. +919876543210.')
        if e164 not in numbers:
            numbers.append(e164)
    return numbers


def parse_indian_numbers(value, name):
    """parse_numbers, Indian (+91) mobiles only: the Interakt body sends countryCode "+91" and the 10 digits."""
    numbers = parse_numbers(value, name)
    for number in numbers:
        if not (number.startswith('+91') and len(number) == 13):
            raise ConfigError(f'{name}: {mask_number(number)} is not an Indian (+91) mobile number.')
    return numbers


def _int(name, default, minimum):
    raw = _s(name, default)
    try:
        value = int(str(raw).strip())
    except (TypeError, ValueError):
        raise ConfigError(f'{name} must be a whole number, got {raw!r}.')
    if value < minimum:
        raise ConfigError(f'{name} must be at least {minimum}.')
    return value


def mask_number(number):
    """+919876543210 -> +91******3210 (for printed output and admin alerts)."""
    number = str(number or '')
    return number[:3] + '*' * max(len(number) - 7, 0) + number[-4:] if len(number) > 7 else '****'


@dataclass
class Config:
    enabled: bool = False
    recipients: list = field(default_factory=list)
    test_recipients: list = field(default_factory=list)
    window_end: datetime.time = datetime.time(17, 30)   # each report covers previous day window_end -> this one
    send_time: datetime.time = datetime.time(17, 35)
    cutoff_time: datetime.time = datetime.time(21, 0)
    skip_weekdays: set = field(default_factory=set)
    max_attempts: int = 3
    stuck_minutes: int = 15
    sync_lock_path: str = '/tmp/minicrm-smartflo-sync.lock'
    sync_lock_wait_seconds: int = 90
    template_name: str = 'daily_bde_call_report'
    template_lang: str = 'en'
    interakt_api_key: str = field(default='', repr=False)  # never printed
    interakt_api_url: str = 'https://api.interakt.ai/v1/public/message/'

    @property
    def whatsapp_configured(self):
        """Interakt key and template name are set."""
        return bool(self.interakt_api_key and self.template_name)

    @property
    def secrets(self):
        """Values that must never appear in logs, errors or alerts."""
        return [v for v in (self.interakt_api_key,) if v]

    def window(self, report_date):
        """[start, end) of the calls in the report for an IST date: previous day window_end up to, not including,
        report_date window_end. Fixed: it does not depend on when the report is built or sent."""
        end = datetime.datetime.combine(report_date, self.window_end, tzinfo=IST)
        return end - datetime.timedelta(days=1), end

    def latest_report_date(self, now_ist):
        """The report date of the last window that has ended at now_ist."""
        return now_ist.date() if now_ist.time() >= self.window_end else now_ist.date() - datetime.timedelta(days=1)

    def cutoff_at(self, day):
        """The cutoff of an IST date as an aware datetime."""
        return datetime.datetime.combine(day, self.cutoff_time, tzinfo=IST)

    def in_window(self, now_ist):
        """(True, '') when a scheduled run at now_ist (aware, IST) may send; else (False, reason)."""
        if now_ist.weekday() in self.skip_weekdays:
            return False, f'{now_ist:%A} is in CALL_REPORT_SKIP_WEEKDAYS'
        t = now_ist.time()
        if t < self.send_time:
            return False, f'before the send time {self.send_time:%H:%M} IST'
        if t >= self.cutoff_time:
            return False, f'after the cutoff {self.cutoff_time:%H:%M} IST'
        return True, ''


def load():
    """Config from settings. Raises ConfigError with a readable message for a bad value."""
    cfg = Config(
        enabled=parse_bool(_s('CALL_REPORT_ENABLED'), 'CALL_REPORT_ENABLED'),
        recipients=parse_indian_numbers(_s('CALL_REPORT_RECIPIENTS'), 'CALL_REPORT_RECIPIENTS'),
        test_recipients=parse_indian_numbers(_s('CALL_REPORT_TEST_RECIPIENTS'), 'CALL_REPORT_TEST_RECIPIENTS'),
        window_end=parse_time(_s('CALL_REPORT_WINDOW_END', '17:30'), 'CALL_REPORT_WINDOW_END'),
        send_time=parse_time(_s('CALL_REPORT_SEND_TIME', '17:35'), 'CALL_REPORT_SEND_TIME'),
        cutoff_time=parse_time(_s('CALL_REPORT_CUTOFF_TIME', '21:00'), 'CALL_REPORT_CUTOFF_TIME'),
        skip_weekdays=parse_weekdays(_s('CALL_REPORT_SKIP_WEEKDAYS')),
        max_attempts=_int('CALL_REPORT_MAX_ATTEMPTS', 3, 1),
        stuck_minutes=_int('CALL_REPORT_STUCK_MINUTES', 15, 1),
        sync_lock_path=str(_s('CALL_REPORT_SYNC_LOCK_PATH', '/tmp/minicrm-smartflo-sync.lock')).strip(),
        sync_lock_wait_seconds=_int('CALL_REPORT_SYNC_LOCK_WAIT_SECONDS', 90, 0),
        template_name=str(_s('CALL_REPORT_TEMPLATE_NAME', 'daily_bde_call_report')).strip(),
        template_lang=str(_s('CALL_REPORT_TEMPLATE_LANG', 'en')).strip() or 'en',
        interakt_api_key=str(_s('INTERAKT_API_KEY')).strip(),
        interakt_api_url=str(_s('INTERAKT_API_URL', 'https://api.interakt.ai/v1/public/message/')).strip(),
    )
    if not cfg.interakt_api_url.startswith('https://'):
        raise ConfigError('INTERAKT_API_URL must start with https://.')
    if cfg.send_time < cfg.window_end:
        raise ConfigError('CALL_REPORT_SEND_TIME must not be before CALL_REPORT_WINDOW_END (the window must have '
                          'ended before the report is sent).')
    if cfg.cutoff_time <= cfg.send_time:
        raise ConfigError('CALL_REPORT_CUTOFF_TIME must be later than CALL_REPORT_SEND_TIME (same IST day).')
    return cfg
