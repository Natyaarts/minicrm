import client from './client';
import { encryptFields } from './secureLogin';
import AsyncStorage from '@react-native-async-storage/async-storage';
import { Platform } from 'react-native';
import { clearActiveCall } from '../utils/ActiveCallSession';
import { clearLastRoute } from '../utils/lastRoute';
export { handleSessionExpired } from './session';
import { SESSION_INVALID_MESSAGE } from './session';
import { verifyUser, saveUserInfo } from '../auth/userClaims';

// Best effort: revoke the token of a refused login response. fetch, so a 401 can't raise another alert.
const revokeUnusedToken = (token) => {
  if (!token) return;
  fetch(`${client.defaults.baseURL}auth/logout/`, {
    method: 'POST',
    headers: { Authorization: `Token ${token}` },
  }).catch(() => {});
};

export const loginUser = async (username, password) => {
  try {
    const deviceName = Platform.OS === 'android' ? 'Android Mobile' : Platform.OS === 'ios' ? 'iOS Mobile' : 'Mobile App';
    const encrypted = await encryptFields({ username, password });
    const response = await client.post('/auth/login/', { ...encrypted, device_name: deviceName });

    
    if (response.data && response.data.token) {
      // The user data must carry valid signed claims that match it (src/auth/userClaims.js); an edited
      // login response is refused before anything is stored.
      const { token, user, user_claims: userClaims } = response.data;
      const verified = verifyUser({ ...(user || {}), user_claims: userClaims });
      if (!verified) {
        revokeUnusedToken(token);
        return { success: false, error: SESSION_INVALID_MESSAGE };
      }
      await AsyncStorage.setItem('userToken', token);
      await saveUserInfo(user, userClaims, { reject: false });
      return { success: true, user: verified };
    }
    return { success: false, error: 'Login failed' };
  } catch (error) {
    return { success: false, error: loginErrorMessage(error) };
  }
};

export const LOGIN_SERVER_ERROR_MESSAGE = 'Server error. Please try again.';
export const LOGIN_FAILED_MESSAGE = 'Login failed. Please try again.';
export const LOGIN_NETWORK_ERROR_MESSAGE = "Couldn't reach the server. Please check your connection and try again.";
export const LOGIN_DEVICE_ERROR_MESSAGE =
  "Couldn't prepare a secure login on this device. Please update the app or contact support.";

// Message for a failed login. Only a real 5xx is reported as "Server error".
const loginErrorMessage = (error) => {
  const res = error?.response;
  if (res) {
    const fromServer = res.data?.error || res.data?.detail;
    if (fromServer) return fromServer;
    return res.status >= 500 ? LOGIN_SERVER_ERROR_MESSAGE : LOGIN_FAILED_MESSAGE;
  }
  // No HTTP response. A request that was sent but got no answer is a connection problem; anything
  // else failed on the phone before a request was made (e.g. encryption in secureLogin.js).
  // Error message and stack only: the error never holds the password.
  console.error('[Login] Failed without an HTTP response:', error?.message, error?.stack);
  return error?.request || error?.isAxiosError ? LOGIN_NETWORK_ERROR_MESSAGE : LOGIN_DEVICE_ERROR_MESSAGE;
};

// Stop "Follow-up due" pushes to this phone (see src/hooks/useFollowupPush.ts). Best effort, never throws.
// Uses fetch instead of `client` so a 401 here can't trigger the session-expired alert mid-logout.
const unregisterFollowupPush = async () => {
  try {
    const [pushToken, authToken] = await Promise.all([
      AsyncStorage.getItem('followupPushToken'),
      AsyncStorage.getItem('userToken'),
    ]);
    if (pushToken && authToken && authToken.trim()) {
      const controller = new AbortController();
      const timer = setTimeout(() => controller.abort(), 5000);
      try {
        await fetch(`${client.defaults.baseURL}auth/devices/${encodeURIComponent(pushToken)}/`, {
          method: 'DELETE',
          headers: { Authorization: `Token ${authToken.trim()}` },
          signal: controller.signal,
        });
      } finally {
        clearTimeout(timer);
      }
    }
  } catch (_) {}
  try { await AsyncStorage.removeItem('followupPushToken'); } catch (_) {}
};

export const logoutUser = async () => {
  await unregisterFollowupPush();
  try {
    // Attempt graceful server-side token revocation
    await client.post('/auth/logout/').catch(() => {});
  } catch (_) {}
  await AsyncStorage.multiRemove(['userToken', 'userInfo']);
  // An explicit logout abandons any unsaved call (a session-expiry re-login keeps it)
  await clearActiveCall();
  await clearLastRoute();
};
