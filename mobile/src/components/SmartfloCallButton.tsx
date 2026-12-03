import React, { useEffect, useState } from 'react';
import { ActivityIndicator, Alert, StyleSheet, Text, TouchableOpacity, ViewStyle } from 'react-native';
import { FontAwesome5 } from '@expo/vector-icons';
import { clickToCall, getTelephonyConfig, telephonyErrorMessage } from '../api/telephony';

/**
 * "Call via Smartflo": Smartflo rings this salesperson's phone first, then the lead, who sees the
 * salesperson's Tata number. Renders nothing unless Smartflo is enabled for the signed-in user, so the
 * screen looks exactly as before for everyone else. The normal SIM call stays next to it.
 */
export default function SmartfloCallButton({ leadId, compact = false, style }: {
  leadId?: number | string | null;
  compact?: boolean;
  style?: ViewStyle;
}) {
  const [enabled, setEnabled] = useState(false);
  const [busy, setBusy] = useState(false);

  useEffect(() => {
    let alive = true;
    getTelephonyConfig().then((cfg) => { if (alive) setEnabled(!!cfg?.enabled); }).catch(() => {});
    return () => { alive = false; };
  }, []);

  if (!enabled || !leadId) return null;

  const onPress = async () => {
    if (busy) return;
    setBusy(true);
    try {
      await clickToCall(leadId);
      Alert.alert('Calling via Smartflo', 'Your phone will ring first. Answer it to be connected to the lead.');
    } catch (err: any) {
      Alert.alert('Smartflo call failed', telephonyErrorMessage(err));
    } finally {
      setBusy(false);
    }
  };

  if (compact) {
    return (
      <TouchableOpacity onPress={onPress} disabled={busy} accessibilityLabel="Call via Smartflo" style={style}>
        {busy ? <ActivityIndicator size="small" color="#4F46E5" /> : <FontAwesome5 name="phone-volume" size={12} color="#4F46E5" />}
      </TouchableOpacity>
    );
  }
  return (
    <TouchableOpacity onPress={onPress} disabled={busy} style={[styles.button, busy && styles.busy, style]}>
      {busy ? <ActivityIndicator size="small" color="#FFF" /> : <FontAwesome5 name="phone-volume" size={12} color="#FFF" />}
      <Text style={styles.text}>{busy ? 'Calling…' : 'Call via Smartflo'}</Text>
    </TouchableOpacity>
  );
}

const styles = StyleSheet.create({
  button: {
    flexDirection: 'row', alignItems: 'center', justifyContent: 'center', gap: 8,
    backgroundColor: '#4F46E5', paddingVertical: 10, paddingHorizontal: 14, borderRadius: 10,
  },
  busy: { opacity: 0.7 },
  text: { color: '#FFF', fontWeight: '800', fontSize: 13 },
});
