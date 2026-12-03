import AsyncStorage from '@react-native-async-storage/async-storage';
import client from './client';
import { getCurrentUserKey } from '../utils/ActiveCallSession';
import { DISABLED_CONFIG, isSmartfloNumber } from '../utils/smartfloNumbers';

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

export const clickToCall = (leadId) => client.post('/telephony/click-to-call/', { lead_id: leadId });

export const getActiveCall = async () => {
  const res = await client.get('/telephony/active-call/');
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
