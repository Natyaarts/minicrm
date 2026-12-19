import { useEffect } from 'react';
import { ActivityIndicator, View } from 'react-native';
import { router } from 'expo-router';
import AsyncStorage from '@react-native-async-storage/async-storage';
import { enterApp } from '../src/utils/appEntry';
import { bootstrapSession } from '../src/auth/userClaims';

/**
 * Startup gate. Shows a spinner instead of the login form while deciding where to go, so an
 * Android restart (process killed while the screen was locked) doesn't look like a logout.
 * bootstrapSession() checks the stored signed user claims, re-fetches /auth/me/ when online (offline:
 * the stored claims are used while their signature is valid) and rejects tampered user data. A 401
 * returns to login through the client.js interceptor.
 */
export default function Index() {
  useEffect(() => {
    let cancelled = false;
    (async () => {
      let token: string | null = null;
      try {
        token = await AsyncStorage.getItem('userToken');
      } catch (e) {
        console.warn('[Startup] Could not read userToken:', e);
      }
      if (cancelled) return;
      if (!token || !token.trim()) {
        router.replace('/login');
        return;
      }
      let session = 'invalid';
      try {
        session = await bootstrapSession();
      } catch (e) {
        console.warn('[Startup] Could not verify the stored session:', e);
      }
      if (cancelled) return;
      if (session !== 'ok') {
        // 'invalid' / 'expired': the session handlers already cleared it and are showing login
        router.replace('/login');
        return;
      }
      // An unsaved call wins (dialpad); otherwise reopen the last screen from before the restart
      await enterApp({ restoreLastRoute: true });
    })();
    return () => {
      cancelled = true;
    };
  }, []);

  return (
    <View style={{ flex: 1, justifyContent: 'center', alignItems: 'center', backgroundColor: '#FFFFFF' }}>
      <ActivityIndicator size="large" color="#3182CE" />
    </View>
  );
}
