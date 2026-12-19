import AsyncStorage from '@react-native-async-storage/async-storage';
import client from './client';
import { getCurrentUserKey } from '../utils/ActiveCallSession';
import { DISABLED_CONFIG, isSmartfloNumber, matchesExpectedRingBack, RING_BACK_WINDOW_MS } from '../utils/smartfloNumbers';

/**
 * Tata Smartflo telephony (sales only). Inert unless GET /telephony/config/ says enabled for the signed-in
 * user, so mentors and everyone else keep today's behaviour.
 *
 * The config is cached per user (memory + AsyncStorage) so the call listener can decide instantly, without
 * a network request, whether an incoming call is a Smartflo call.
 */

const STORAGE_KEY = 'smartfloTelephonyConfig';
const STALE_MS = 10 * 60 * 1000;

let memo = null; // { userKey, config, fetchedAt }
let inflight = null;

const readCached = async (userKey) => {
  if (memo && memo.userKey === userKey) return memo;
  try {
    const raw = await AsyncStorage.getItem(STORAGE_KEY);
    const parsed = raw ? JSON.parse(raw) : null;
    if (parsed && parsed.userKey === userKey) {
      memo = parsed;
      return memo;
    }
  } catch (_) {}
  return null;
};

/** Fetch the config from the server and cache it for this user. Errors keep the previous cached value. */
export const refreshTelephonyConfig = async () => {
  if (inflight) return inflight;
  inflight = (async () => {
    const userKey = await getCurrentUserKey();
    const token = await AsyncStorage.getItem('userToken');
    if (!userKey || !token) {
      memo = null;
      return DISABLED_CONFIG;
    }
    try {
      const res = await client.get('/telephony/config/');
      const config = { ...DISABLED_CONFIG, ...(res.data || {}) };
      memo = { userKey, config, fetchedAt: Date.now() };
      await AsyncStorage.setItem(STORAGE_KEY, JSON.stringify(memo));
      return config;
    } catch (_) {
      const cached = await readCached(userKey);
      return cached ? cached.config : DISABLED_CONFIG;
    }
  })();
  try {
    return await inflight;
  } finally {
    inflight = null;
  }
};

/** Cached config for the signed-in user (refreshed in the background when stale). */
export const getTelephonyConfig = async () => {
  const userKey = await getCurrentUserKey();
  if (!userKey) return DISABLED_CONFIG;
  const cached = await readCached(userKey);
  if (!cached) return refreshTelephonyConfig();
  if (Date.now() - (cached.fetchedAt || 0) > STALE_MS) refreshTelephonyConfig().catch(() => {});
  return cached.config;
};

/**
 * True when Smartflo is enabled for this user and the number is a Smartflo number: the phone must then
 * neither auto-log the call nor open the CRM save pop-up (the Smartflo webhook logs it).
 * Uses only the cached config (no network wait); never throws.
 */
export const isSmartfloAgentCall = async (phone) => {
  try {
    const userKey = await getCurrentUserKey();
    if (!userKey) return false;
    const cached = await readCached(userKey);
    return isSmartfloNumber(cached ? cached.config : null, phone);
  } catch (_) {
    return false;
  }
};

/** Cached config says Smartflo is enabled for the signed-in user (no network wait); never throws. */
export const isSmartfloEnabledCached = async () => {
  try {
    const userKey = await getCurrentUserKey();
    if (!userKey) return false;
    const cached = await readCached(userKey);
    return !!(cached && cached.config && cached.config.enabled);
  } catch (_) {
    return false;
  }
};

// ── Expected ring-back of a click-to-call ──
// After a click-to-call, Smartflo rings this salesperson's own phone. The number the phone shows for that leg
// is the lead's number, often cut to "+91" + its last 6 digits, not a Smartflo number, so the number check
// above misses it. The button stores the lead's number when it is tapped, with a deadline; the call listener
// claims it for the first matching incoming call (memory + AsyncStorage, so a JS reload in between does not
// lose it) and remembers for that call only that it was a Smartflo call.
// The expectation also keeps the CRM call id the click-to-call reply returned (callId), so the call pop-up
// shows exactly that call and never another one of this salesperson's recent calls.
const EXPECT_KEY = 'smartfloExpectedRingBack';
// Longest call whose end may still be checked against the expectation (backend MAX_CALL_SPAN is the same)
const EXPECTATION_KEEP_MS = 3 * 60 * 60 * 1000;

let expectation = null; // { userKey, leadNumber, since, deadline, callId }
// The last claimed expectation: { since, callId }. When the phone rang before the click-to-call reply came, the
// reply's call id is filled in here later (confirmSmartfloRingBack), so the caller holding it still learns it.
let lastClaim = null;

/** Positive integer call id or null. */
const toCallId = (value) => {
  const n = Number(value);
  return Number.isInteger(n) && n > 0 ? n : null;
};

const loadExpectation = async (userKey) => {
  if (expectation && expectation.userKey === userKey) return expectation;
  try {
    const raw = await AsyncStorage.getItem(EXPECT_KEY);
    const parsed = raw ? JSON.parse(raw) : null;
    expectation = parsed && parsed.userKey === userKey ? parsed : null;
  } catch (_) {
    expectation = null;
  }
  return expectation;
};

const clearExpectation = async () => {
  expectation = null;
  try { await AsyncStorage.removeItem(EXPECT_KEY); } catch (_) {}
};

const storeExpectation = async (next) => {
  expectation = next;
  try { await AsyncStorage.setItem(EXPECT_KEY, JSON.stringify(next)); } catch (_) {}
};

/**
 * Called when click-to-call is tapped, before the request is sent (the phone can ring before the reply).
 * leadNumber may be '' (only Smartflo numbers then match, until confirmSmartfloRingBack). Resolves to the
 * previous expectation, for cancelSmartfloRingBack.
 */
export const expectSmartfloRingBack = async (leadNumber, tappedAtMs) => {
  try {
    const userKey = await getCurrentUserKey();
    if (!userKey) return null;
    const previous = await loadExpectation(userKey);
    await storeExpectation({
      userKey,
      leadNumber: String(leadNumber || ''),
      since: tappedAtMs,
      deadline: tappedAtMs + RING_BACK_WINDOW_MS,
      callId: null,
    });
    return previous;
  } catch (_) {
    return null;
  }
};

/**
 * The server accepted the click-to-call tapped at tappedAtMs: use the number it dialled and keep the call id it
 * returned. Once the ring-back was claimed, only that claim learns the call id (the expectation is not brought
 * back), so a later real call from this lead is never taken for it.
 */
export const confirmSmartfloRingBack = async (leadNumber, tappedAtMs, callId = null) => {
  const id = toCallId(callId);
  if (lastClaim && lastClaim.since === tappedAtMs && id && !lastClaim.callId) lastClaim.callId = id;
  if (!expectation || expectation.since !== tappedAtMs) return;
  if (!leadNumber && !id) return;
  await storeExpectation({
    ...expectation,
    leadNumber: leadNumber ? String(leadNumber) : expectation.leadNumber,
    callId: id || toCallId(expectation.callId),
  });
};

/** The server refused the click-to-call tapped at tappedAtMs: no ring-back will come for it. */
export const cancelSmartfloRingBack = async (tappedAtMs, previous) => {
  if (!expectation || expectation.since !== tappedAtMs) return;
  if (previous) await storeExpectation(previous);
  else await clearExpectation();
};

/**
 * A claim (once) when `phone` is the expected ring-back of this user's last click-to-call, else null: the
 * expectation is then cleared (its call id with it). The claim is { callId }: the CRM call id of that
 * click-to-call, or null while its reply has not come yet (filled in on the same object when it does). Always
 * truthy, so `if (await claimExpectedSmartfloCall(...))` still means "this is a Smartflo call".
 * ringAtMs is when the call started ringing (default: now). An expectation is cleared once it has expired and
 * no call can claim it any more. Uses only cached data; never throws.
 */
export const claimExpectedSmartfloCall = async (phone, ringAtMs) => {
  try {
    const userKey = await getCurrentUserKey();
    if (!userKey) return null;
    const exp = await loadExpectation(userKey);
    if (!exp) return null;
    const now = Date.now();
    const ringAt = Number.isFinite(ringAtMs) ? ringAtMs : now;
    const cached = await readCached(userKey);
    if (!matchesExpectedRingBack(cached ? cached.config : null, exp, phone, ringAt)) {
      // Past its deadline no new call can match (a call must START ringing before it); kept only so the
      // end of a long call that rang in time is still recognised, then forgotten
      if (now > exp.deadline + EXPECTATION_KEEP_MS) await clearExpectation();
      return null;
    }
    await clearExpectation();
    lastClaim = { since: exp.since, callId: toCallId(exp.callId) };
    return lastClaim;
  } catch (_) {
    return null;
  }
};

export const clickToCall = (leadId) => client.post('/telephony/click-to-call/', { lead_id: leadId });

/**
 * The call for the Smartflo pop-up. With callId: exactly that call (any age; 404 if it is not this user's).
 * Without: the server's newest recent call of this user.
 * @param {number | null} [callId]
 */
export const getActiveCall = async (callId = null) => {
  const id = toCallId(callId);
  const res = await client.get('/telephony/active-call/', id ? { params: { call_id: id } } : undefined);
  return res.data?.call || null;
};

export const saveCallNotes = (callId, { notes, nextFollowupDate, pipelineStatus } = {}) =>
  client.post(`/telephony/calls/${callId}/notes/`, {
    notes: notes || '',
    next_followup_date: nextFollowupDate ? nextFollowupDate.toISOString() : null,
    pipeline_status: pipelineStatus || '',
  });

export const createLeadFromCall = (callId, firstName = '', lastName = '') =>
  client.post(`/telephony/calls/${callId}/create-lead/`, { first_name: firstName, last_name: lastName });

export const telephonyErrorMessage = (err, fallback = 'Could not start the Smartflo call.') =>
  err?.response?.data?.error || (err?.response ? fallback : 'Network error. Check your connection and try again.');
