import { useEffect } from 'react';
import { Platform } from 'react-native';
import * as Notifications from 'expo-notifications';
import { router } from 'expo-router';

/**
 * Tap on a Smartflo "Missed call" push (server: telephony/services/notify.py):
 *   data = { type: 'SMARTFLO_MISSED', callId, leadId | null }
 * Opens the lead's details; for an unknown caller, the notifications screen.
 * Same pattern as useFollowupPush; other notification types are ignored here.
 */

const handled = new Set<string>();

const openMissedCall = (response: Notifications.NotificationResponse | null | undefined) => {
  const data = response?.notification?.request?.content?.data as Record<string, unknown> | undefined;
  if (!response || !data || data.type !== 'SMARTFLO_MISSED') return;
  const key = `${response.notification.request.identifier}:${response.actionIdentifier}`;
  if (handled.has(key)) return;
  handled.add(key);
  const leadId = data.leadId;
  const route = leadId !== null && leadId !== undefined && String(leadId) !== '' && String(leadId) !== '0'
    ? { pathname: '/lead-details', params: { leadId: String(leadId) } }
    : { pathname: '/notifications' };
  // Let the tabs navigator finish mounting first, so Back returns to Home
  setTimeout(() => router.push(route as any), 300);
};

export function useSmartfloMissedPush() {
  useEffect(() => {
    if (Platform.OS === 'web') return;
    const sub = Notifications.addNotificationResponseReceivedListener(openMissedCall);
    return () => sub.remove();
  }, []);

  const lastResponse = Notifications.useLastNotificationResponse();
  useEffect(() => {
    openMissedCall(lastResponse);
  }, [lastResponse]);
}
