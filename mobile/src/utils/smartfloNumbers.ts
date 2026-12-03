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

export interface TelephonyConfig {
  enabled: boolean;
  did_number: string | null;
  smartflo_numbers: string[];
}

export const DISABLED_CONFIG: TelephonyConfig = { enabled: false, did_number: null, smartflo_numbers: [] };

/** True only when Smartflo is enabled for this user and the phone number is one of the Smartflo numbers. */
export const isSmartfloNumber = (config: TelephonyConfig | null | undefined, phone?: string | null): boolean => {
  if (!config || !config.enabled || !phone) return false;
  return (config.smartflo_numbers || []).some((n) => isSameNumber(n, phone));
};
