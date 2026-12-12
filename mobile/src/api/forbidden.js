import { Alert, AppState } from 'react-native';

// 403 handling for the API client (client.js): tell the user and re-fetch /auth/me/ so the stored,
// signed role/permissions catch up with the server. No navigation.
// - At most once per FORBIDDEN_THROTTLE_MS.
// - Never for background work (call sync, recordings, Smartflo/telephony, push registration), for
//   requests sent with { skipForbidden: true } or { background: true }, or while the app is not in
//   the foreground.

export const FORBIDDEN_THROTTLE_MS = 10_000;

const BACKGROUND_URL_PATTERNS = [
  /(^|\/)telephony\//i, // Smartflo / click-to-call / active-call polling
  /smartflo/i,
  /(^|\/)crm\/interactions\//i, // call logging + recording sync (SyncManager / CallManager)
  /recording/i,
  /sync/i,
  /(^|\/)auth\/(me|logout|devices|expo-token|public-key)\b/i, // our own /me refresh, push registration
  /(^|\/)notifications\//i, // unread-count polling
];

export const isBackgroundRequest = (config) => {
  if (!config) return true;
  if (config.skipForbidden || config.background) return true;
  const url = typeof config.url === 'string' ? config.url : '';
  return BACKGROUND_URL_PATTERNS.some((re) => re.test(url));
};

/** Factory (dependencies injectable for tests). Returns reportForbidden(config) -> true if handled. */
export function createForbiddenReporter({
  now = () => Date.now(),
  alert = (title, message) => Alert.alert(title, message),
  refresh,
  isAppActive = () => AppState.currentState === 'active',
  throttleMs = FORBIDDEN_THROTTLE_MS,
} = {}) {
  let lastHandledAt = -Infinity;
  return function reportForbidden(config) {
    if (isBackgroundRequest(config) || !isAppActive()) return false;
    const t = now();
    if (t - lastHandledAt < throttleMs) return false;
    lastHandledAt = t;
    alert('Not authorised', 'You do not have permission to perform this action.');
    Promise.resolve()
      .then(() => refresh?.())
      .catch(() => {}); // network errors: keep the current verified user
    return true;
  };
}

// Lazy require: src/auth/userClaims imports the client, which imports this module.
export const reportForbidden = createForbiddenReporter({
  refresh: () => require('../auth/userClaims').refreshUserFromServer(),
});
