/**
 * Pure helpers (no React Native imports, unit-tested with node --test) for recognising a call to/from a
 * Tata Smartflo number. Matches the backend rule (telephony/phone.py): same full number, or for Indian
 * numbers the same 10 digits whatever the prefix (+91 / 91 / 0).
 */

/** '+91 80411 10001' / '08041110001' / '918041110001' -> '918041110001'; '' when unusable. */
export const comparableDigits = (raw?: string | null): string => {
  let digits = String(raw || '').replace(/\D/g, '');
  if (digits.startsWith('00') && digits.length > 4) digits = digits.slice(2);
  if (digits.length === 11 && digits.startsWith('0')) digits = `91${digits.slice(1)}`;
  else if (digits.length === 10) digits = `91${digits}`;
  return digits.length >= 10 ? digits : '';
};

export const isSameNumber = (a?: string | null, b?: string | null): boolean => {
  const da = comparableDigits(a);
  const db = comparableDigits(b);
  return !!da && da === db;
};

/** Same last 10 digits; false unless both numbers have at least 10 digits. */
export const isSameLast10 = (a?: string | null, b?: string | null): boolean => {
  const da = String(a || '').replace(/\D/g, '');
  const db = String(b || '').replace(/\D/g, '');
  return da.length >= 10 && db.length >= 10 && da.slice(-10) === db.slice(-10);
};

export interface TelephonyConfig {
  enabled: boolean;
  did_number: string | null;
  smartflo_numbers: string[];
}

export const DISABLED_CONFIG: TelephonyConfig = { enabled: false, did_number: null, smartflo_numbers: [] };

/**
 * True only when Smartflo is enabled for this user and the phone number is one of the Smartflo numbers
 * (same number, or the same last 10 digits however each side is prefixed).
 */
export const isSmartfloNumber = (config: TelephonyConfig | null | undefined, phone?: string | null): boolean => {
  if (!config || !config.enabled || !phone) return false;
  return (config.smartflo_numbers || []).some((n) => isSameNumber(n, phone) || isSameLast10(n, phone));
};

// Only phone-number characters (digits, +, separators, mask characters): "Unknown" / "Private" are not numbers
const PHONE_CHARS = /^[+\d\s\-().xX*]+$/;

/**
 * True for a number Android reported partially or masked: it contains X / * (e.g. '+91XXXXXX5671'), or it has
 * fewer than 10 digits after the country code / trunk prefix (e.g. '+9155671', '+91719073', '55671').
 * False for an empty / hidden number and for text that is not a number ('Unknown'): those never match, because
 * Android may send the real number in a later RINGING of the same call, which must still be checked.
 */
export const isShortOrMaskedNumber = (raw?: string | null): boolean => {
  const s = String(raw || '').trim();
  if (!s || !PHONE_CHARS.test(s)) return false;
  if (/[xX*]/.test(s)) return true;
  let digits = s.replace(/\D/g, '');
  if (!digits) return false;
  if (s.startsWith('+91')) digits = digits.slice(2);
  else if (digits.startsWith('0091')) digits = digits.slice(4);
  else if (digits.startsWith('0')) digits = digits.replace(/^0+/, '');
  return digits.length < 10;
};

/**
 * Ring-back expected after a click-to-call: Smartflo rings the salesperson's own phone, and the
 * number the phone shows for that leg is often NOT a Smartflo number but "+91" + the last 6 digits of the
 * lead's number (see backend telephony/guards.py). leadNumber may be '' (not known yet).
 */
export interface SmartfloExpectation {
  leadNumber: string;
  since?: number;   // epoch ms the click-to-call request was sent: a call ringing before that is not its ring-back
  deadline: number; // epoch ms
}

/** How long after tapping click-to-call an incoming call counts as its ring-back. */
export const RING_BACK_WINDOW_MS = 120_000;

/** '+91719073' / '+91 719073' -> '719073'; '' for anything that is not exactly "+91" + 6 digits. */
export const truncatedTail = (raw?: string | null): string => {
  const s = String(raw || '').replace(/[\s\-().]/g, '');
  return /^\+91\d{6}$/.test(s) ? s.slice(3) : '';
};

/**
 * True when `phone` (an incoming call that started ringing at `ringAtMs`) is the expected Smartflo ring-back:
 * Smartflo is enabled for this user, the call rang between the click-to-call request and the deadline, and
 * the number is a Smartflo number, the lead's number (last 10 digits), "+91" + 6 digits that end the lead's
 * number, or any short / masked number (isShortOrMaskedNumber: Android does not always cut it to 6 digits,
 * e.g. '+9155671'). An empty / hidden number never matches, nor does any other full 10-digit number.
 */
export const matchesExpectedRingBack = (
  config: TelephonyConfig | null | undefined,
  expectation: SmartfloExpectation | null | undefined,
  phone: string | null | undefined,
  ringAtMs: number,
): boolean => {
  if (!config || !config.enabled || !expectation || !phone) return false;
  if (!(ringAtMs <= expectation.deadline)) return false;
  if (typeof expectation.since === 'number' && ringAtMs < expectation.since) return false;
  if (isSmartfloNumber(config, phone)) return true;
  if (isSameLast10(phone, expectation.leadNumber)) return true;
  const tail = truncatedTail(phone);
  const lead = comparableDigits(expectation.leadNumber);
  if (tail && lead && lead.endsWith(tail)) return true;
  // A partial / masked number ringing right after this user's click-to-call is its ring-back
  return isShortOrMaskedNumber(phone);
};
