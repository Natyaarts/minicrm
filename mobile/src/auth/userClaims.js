// Must load before node-forge (see src/api/secureLogin.js): forge reads crypto.getRandomValues when it
// is first imported, and this module may be the first to import it.
import 'react-native-get-random-values';
import forge from 'node-forge';
import AsyncStorage from '@react-native-async-storage/async-storage';
import client from '../api/client';
import { handleInvalidSession } from '../api/session';
import { TRUSTED_PUBLIC_KEYS } from './userClaimsKeys';

// Signed user claims (RS256 JWT) returned by /api/auth/me/ and /api/auth/login/ as `user_claims`.
// See backend/users/user_claims.py. UI integrity only: the backend authorises every request from the
// database user behind the token and never reads these claims.
//
// - Signature, `alg` (RS256 only) and `kid` (an embedded key) are checked with node-forge.
// - `exp` is NOT enforced.
// - The plain user fields must equal the claims (mismatch check), stored copy included.
// - id, role, permissions, sales_section and is_manager come ONLY from the verified claims.
// - Stored as AsyncStorage 'userInfo' = { ...plain user fields, user_claims } (same shape as before plus
//   one field, so code that reads the raw copy keeps working).

// Trusted keys: production key + a dev-only key under __DEV__ (see userClaimsKeys.js).
export const USER_CLAIMS_PUBLIC_KEYS = TRUSTED_PUBLIC_KEYS;

export const CLAIM_FIELDS = ['id', 'role', 'sales_section', 'permissions', 'is_manager'];
// The other UserSerializer fields, copied from the plain data for display only. Anything else (e.g. an
// injected is_superuser) is dropped from the user the screens get.
export const DISPLAY_FIELDS = [
  'username', 'email', 'first_name', 'last_name', 'phone_number',
  'teacher_batches_details', 'total_classes_conducted', 'lms_teacher_id',
];
const STORAGE_KEY = 'userInfo';
const STARTUP_ME_TIMEOUT_MS = 8000;

export class UserClaimsError extends Error {
  constructor(code) {
    super(`user claims rejected: ${code}`);
    this.name = 'UserClaimsError';
    this.code = code; // missing | malformed | alg | kid | signature | shape | mismatch
  }
}

const isPlainObject = (v) => Boolean(v) && typeof v === 'object' && !Array.isArray(v);

const base64UrlToBinary = (part) => {
  if (typeof part !== 'string' || !/^[A-Za-z0-9_-]*$/.test(part)) throw new UserClaimsError('malformed');
  const b64 = part.replace(/-/g, '+').replace(/_/g, '/') + '='.repeat((4 - (part.length % 4)) % 4);
  return forge.util.decode64(b64);
};

const decodeJson = (part) => {
  try {
    return JSON.parse(forge.util.decodeUtf8(base64UrlToBinary(part)));
  } catch {
    throw new UserClaimsError('malformed');
  }
};

export const computeKid = (pem) => {
  const der = forge.asn1.toDer(forge.pki.publicKeyToAsn1(forge.pki.publicKeyFromPem(pem))).getBytes();
  const md = forge.md.sha256.create();
  md.update(der);
  return md.digest().toHex().slice(0, 16);
};

const keyCache = new Map(); // pem -> forge public key
const publicKeyFor = (pem) => {
  if (!keyCache.has(pem)) keyCache.set(pem, forge.pki.publicKeyFromPem(pem));
  return keyCache.get(pem);
};

// Key-order-independent comparison of JSON values.
const canonical = (value) => {
  if (Array.isArray(value)) return `[${value.map(canonical).join(',')}]`;
  if (isPlainObject(value)) {
    return `{${Object.keys(value).sort().map((k) => `${JSON.stringify(k)}:${canonical(value[k])}`).join(',')}}`;
  }
  return JSON.stringify(value === undefined ? null : value);
};
export const sameJson = (a, b) => canonical(a) === canonical(b);

/** Verify the compact JWT; return its claims or throw UserClaimsError. */
export function verifyClaimsToken(token, { keys = USER_CLAIMS_PUBLIC_KEYS } = {}) {
  if (typeof token !== 'string' || !token) throw new UserClaimsError('missing');
  const parts = token.split('.');
  if (parts.length !== 3) throw new UserClaimsError('malformed');
  const [headerB64, payloadB64, signatureB64] = parts;

  const header = decodeJson(headerB64);
  if (!isPlainObject(header) || header.alg !== 'RS256') throw new UserClaimsError('alg');
  const entry = keys.find((k) => typeof header.kid === 'string' && k.kid === header.kid);
  if (!entry) throw new UserClaimsError('kid');

  let valid = false;
  try {
    const md = forge.md.sha256.create();
    md.update(`${headerB64}.${payloadB64}`); // ASCII only (base64url), no UTF-8 encoding needed
    valid = publicKeyFor(entry.pem).verify(md.digest().bytes(), base64UrlToBinary(signatureB64), 'RSASSA-PKCS1-V1_5');
  } catch {
    valid = false;
  }
  if (!valid) throw new UserClaimsError('signature');

  const claims = decodeJson(payloadB64);
  const ok = isPlainObject(claims)
    && Number.isInteger(claims.id)
    && typeof claims.role === 'string' && claims.role.length > 0
    && (claims.sales_section === null || typeof claims.sales_section === 'string')
    && isPlainObject(claims.permissions)
    && typeof claims.is_manager === 'boolean';
  if (!ok) throw new UserClaimsError('shape');
  return claims;
}

/**
 * Check { ...plain user fields, user_claims } and return the user for the screens (display fields from
 * the plain data, id/role/permissions/sales_section/is_manager from the claims). Throws UserClaimsError.
 * @returns {any}
 */
export function checkUser(userInfo, options) {
  if (!isPlainObject(userInfo)) throw new UserClaimsError('missing');
  const claims = verifyClaimsToken(userInfo.user_claims, options);
  for (const field of CLAIM_FIELDS) {
    if (!(field in userInfo) || !sameJson(userInfo[field], claims[field])) throw new UserClaimsError('mismatch');
  }
  const user = {};
  for (const field of DISPLAY_FIELDS) {
    if (field in userInfo) user[field] = userInfo[field];
  }
  for (const field of CLAIM_FIELDS) user[field] = claims[field];
  return user;
}

/** Like checkUser() but returns null instead of throwing. @returns {any} */
export function verifyUser(userInfo, options) {
  try {
    return checkUser(userInfo, options);
  } catch (err) {
    if (!(err instanceof UserClaimsError)) console.warn('[UserClaims] Unexpected verification error:', err);
    return null;
  }
}

// The last verified raw string, so screens reading the same stored copy don't re-run RSA each time.
let verifiedCache = { raw: null, user: null };

// Best effort: revoke the server token of a rejected session. fetch (not `client`) so a 401 here can't
// raise the session-expired alert on top of the session-invalid one.
const revokeToken = (token) => {
  const baseURL = client?.defaults?.baseURL;
  if (!token || !token.trim() || !baseURL || typeof fetch !== 'function') return;
  const controller = typeof AbortController === 'function' ? new AbortController() : null;
  const timer = controller ? setTimeout(() => controller.abort(), 5000) : null;
  fetch(`${baseURL}auth/logout/`, {
    method: 'POST',
    headers: { Authorization: `Token ${token.trim()}` },
    signal: controller?.signal,
  }).catch(() => {}).finally(() => timer && clearTimeout(timer));
};

/** Reject the session: revoke the token (best effort), clear sign-in keys, go to login with an alert. */
export async function rejectSession(code) {
  console.warn(`[UserClaims] User data rejected (${code}). Logging out.`);
  try {
    revokeToken(await AsyncStorage.getItem('userToken'));
  } catch (_) {}
  verifiedCache = { raw: null, user: null };
  await handleInvalidSession();
}

/**
 * The verified user from storage, or null.
 * @returns {Promise<any>}
 * - Nothing stored: null (nothing to reject; the screen's /auth/me/ refresh fills it).
 * - Stored but unparseable, without user_claims, with a bad signature or not matching the claims:
 *   the session is rejected (sign-in keys cleared, back to login) and null is returned.
 */
export async function loadVerifiedUser() {
  const raw = await AsyncStorage.getItem(STORAGE_KEY);
  if (!raw) return null;
  if (raw === verifiedCache.raw) return verifiedCache.user;
  let user = null;
  let code = 'malformed';
  try {
    user = checkUser(JSON.parse(raw));
  } catch (err) {
    code = err?.code || 'malformed';
  }
  if (!user) {
    await rejectSession(code);
    return null;
  }
  verifiedCache = { raw, user };
  return user;
}

/**
 * Verify plain user fields + their signed claims and store them as 'userInfo'. Returns the verified
 * user, or null when rejected: then the session is rejected too unless { reject: false }.
 */
/** @returns {Promise<any>} */
export async function saveUserInfo(plainUser, claimsToken, { reject = true } = {}) {
  const userInfo = isPlainObject(plainUser) ? { ...plainUser, user_claims: claimsToken } : null;
  let user = null;
  let code = 'missing';
  try {
    user = checkUser(userInfo);
  } catch (err) {
    code = err?.code || 'missing';
  }
  if (!user) {
    if (reject) await rejectSession(code);
    return null;
  }
  const raw = JSON.stringify(userInfo);
  await AsyncStorage.setItem(STORAGE_KEY, raw);
  verifiedCache = { raw, user };
  return user;
}

/**
 * GET /auth/me/ and store the verified result. Returns the verified user, or null when the response
 * was rejected (the session is then rejected). Network and HTTP errors are thrown, as before.
 * @returns {Promise<any>}
 */
export async function refreshUserFromServer(config = {}) {
  const res = await client.get('/auth/me/', { skipForbidden: true, ...config });
  const data = res?.data;
  return saveUserInfo(data, data?.user_claims);
}

/**
 * Screens: show the stored verified user right away, then refresh it from /auth/me/ when signed in.
 * Returns the freshest verified user (or null). Network errors are thrown so screens keep their
 * existing "keep cached state" handling.
 * @param {(user: any) => void} setUser
 * @returns {Promise<any>}
 */
export async function loadVerifiedUserAndRefresh(setUser) {
  const cached = await loadVerifiedUser();
  if (cached) setUser(cached);
  const token = await AsyncStorage.getItem('userToken');
  if (!token || !token.trim()) return cached;
  const fresh = await refreshUserFromServer();
  if (fresh) setUser(fresh);
  return fresh || cached;
}

/**
 * App start / auto-login. Returns 'ok' (verified user stored), 'login' (no token), 'expired' (401: the
 * client interceptor already handles it) or 'invalid' (session rejected, already on the way to login).
 * - A stored copy that carries claims is checked first, so an edited AsyncStorage copy logs out.
 * - Online: /auth/me/ replaces the stored copy (also upgrades copies saved by older app versions).
 * - Offline / server unreachable: the stored copy is used as long as its signature is valid.
 */
export async function bootstrapSession({ timeoutMs = STARTUP_ME_TIMEOUT_MS } = {}) {
  const token = await AsyncStorage.getItem('userToken');
  if (!token || !token.trim()) return 'login';

  const raw = await AsyncStorage.getItem(STORAGE_KEY);
  let stored = null;
  if (raw) {
    let parsed = null;
    try {
      parsed = JSON.parse(raw);
    } catch {
      await rejectSession('malformed');
      return 'invalid';
    }
    // A copy without user_claims was saved by an older app version: replaced from /me below.
    if (isPlainObject(parsed) && 'user_claims' in parsed) {
      stored = verifyUser(parsed);
      if (!stored) {
        let code = 'signature';
        try { checkUser(parsed); } catch (err) { code = err?.code || code; }
        await rejectSession(code);
        return 'invalid';
      }
      verifiedCache = { raw, user: stored };
    }
  }

  try {
    const fresh = await refreshUserFromServer({ timeout: timeoutMs });
    return fresh ? 'ok' : 'invalid';
  } catch (err) {
    if (err?.response?.status === 401) return 'expired';
    if (stored) return 'ok'; // offline: keep using the verified stored claims
    await rejectSession('missing'); // nothing verifiable to fall back on
    return 'invalid';
  }
}
