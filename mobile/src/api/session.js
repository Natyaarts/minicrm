import AsyncStorage from '@react-native-async-storage/async-storage';
import { Alert } from 'react-native';
import { router } from 'expo-router';

let isHandlingSessionExpiry = false;
let isHandlingInvalidSession = false;

export const SESSION_INVALID_MESSAGE = 'Session invalid, please log in again';

/**
 * The signed user claims are missing/invalid or don't match the user data (see src/auth/userClaims.js).
 * Clears the sign-in keys (userToken, userInfo) and returns to login. Other stored data (pending call
 * sync, recordings queue, last route...) is kept, exactly as on session expiry.
 */
export const handleInvalidSession = async () => {
  // Always clear, even when an alert is already showing; only the navigation + alert are de-duplicated.
  try {
    await AsyncStorage.multiRemove(['userToken', 'userInfo']);
  } catch (err) {
    console.error('[Session] Could not clear rejected session:', err);
  }
  if (isHandlingInvalidSession) {
    return;
  }
  isHandlingInvalidSession = true;

  try {
    try {
      router.replace('/login');
    } catch (navErr) {
      console.warn('[Session] Navigation to /login failed after rejecting user data:', navErr);
    }
    Alert.alert('Session Invalid', SESSION_INVALID_MESSAGE, [{ text: 'OK' }], { cancelable: true });
  } catch (err) {
    console.error('[Session] Error handling invalid session:', err);
  } finally {
    setTimeout(() => {
      isHandlingInvalidSession = false;
    }, 2000);
  }
};

export const handleSessionExpired = async () => {
  if (isHandlingSessionExpiry) {
    return;
  }
  isHandlingSessionExpiry = true;

  try {
    await AsyncStorage.multiRemove(['userToken', 'userInfo']);

    // Navigate to login screen immediately so the UI cleanly resets
    try {
      router.replace('/login');
    } catch (navErr) {
      console.warn('[Session] Navigation to /login failed on session expiry:', navErr);
    }

    // Display native alert dialog over the clean login screen
    Alert.alert(
      'Session Expired',
      'Your session has expired. Please log in again.',
      [{ text: 'OK' }],
      { cancelable: true }
    );
  } catch (err) {
    console.error('[Session] Error handling session expiry:', err);
  } finally {
    // Keep mutex active for a debounce period to absorb parallel 401 responses
    setTimeout(() => {
      isHandlingSessionExpiry = false;
    }, 2000);
  }
};
