import React, { useEffect, useState } from 'react';
import { ActivityIndicator, Alert, StyleSheet, Text, TextStyle, TouchableOpacity, ViewStyle } from 'react-native';
import { FontAwesome5 } from '@expo/vector-icons';
import {
  cancelSmartfloRingBack, clickToCall, confirmSmartfloRingBack, expectSmartfloRingBack, getTelephonyConfig, telephonyErrorMessage,
} from '../api/telephony';
import type { TelephonyConfig } from '../utils/smartfloNumbers';

/** GET /telephony/config/ as the app sees it; helper fields are only present for SUPER_ADMIN. */
export type SmartfloConfig = TelephonyConfig & {
  helper?: boolean;
  owner_caller_id_user_ids?: (number | string)[];
};

export const NO_CALLER_ID_MESSAGE = 'Assign this lead to a BDE to call via Smartflo';

/**
 * The signed-in user's Smartflo config, read once. Screens with many rows call this once and pass the result
 * to every SmartfloCallButton via `config`, instead of each row reading it. null until loaded.
 */
export function useSmartfloConfig(): SmartfloConfig | null {
  const [cfg, setCfg] = useState<SmartfloConfig | null>(null);
  useEffect(() => {
    let alive = true;
    getTelephonyConfig().then((c: SmartfloConfig) => { if (alive) setCfg(c); }).catch(() => {});
    return () => { alive = false; };
  }, []);
  return cfg;
}

/**
 * "Call via Smartflo": Smartflo rings this salesperson's phone first, then the lead, who sees the
 * salesperson's Tata number. Renders nothing unless Smartflo is enabled for the signed-in user, so the
 * screen looks exactly as before for everyone else. The normal SIM call stays next to it.
 *
 * variant: default = full-width labelled button; "round" = 36x36 icon button for list rows;
 *          "pill" = small labelled pill for action rows (style it with `style` / `textStyle`).
 * compact: kept for existing callers, a bare 12px icon.
 * leadPhone: the lead's number, so the call listener knows the ring-back of this call from the moment of the tap.
 * assignedTo: the lead owner's user id. Pass it (even null) to grey the button out for helpers (SUPER_ADMIN)
 *             when there is no caller ID: the owner has no enabled Smartflo number and the helper has none.
 * config: pass the result of useSmartfloConfig() to skip the per-button config read.
 */
export default function SmartfloCallButton({
  leadId, leadPhone, compact = false, variant, assignedTo, config, label = 'Smartflo', style, textStyle,
}: {
  leadId?: number | string | null;
  leadPhone?: string | null;
  compact?: boolean;
  variant?: 'round' | 'pill';
  assignedTo?: number | string | null;
  config?: SmartfloConfig | null;
  label?: string;
  style?: ViewStyle;
  textStyle?: TextStyle;
}) {
  const [ownCfg, setOwnCfg] = useState<SmartfloConfig | null>(null);
  const [busy, setBusy] = useState(false);
  const usesOwnConfig = config === undefined;

  useEffect(() => {
    if (!usesOwnConfig) return undefined;
    let alive = true;
    getTelephonyConfig().then((c: SmartfloConfig) => { if (alive) setOwnCfg(c); }).catch(() => {});
    return () => { alive = false; };
  }, [usesOwnConfig]);

  const cfg = usesOwnConfig ? ownCfg : config;
  if (!cfg?.enabled || !leadId) return null;

  // Salespeople always call with their own number, so only helpers can lack a caller ID
  const noCallerId = assignedTo !== undefined && !!cfg.helper && !cfg.did_number
    && !(assignedTo != null && (cfg.owner_caller_id_user_ids || []).map(String).includes(String(assignedTo)));

  const onPress = async () => {
    if (busy) return;
    if (noCallerId) {
      Alert.alert('Smartflo unavailable', NO_CALLER_ID_MESSAGE);
      return;
    }
    setBusy(true);
    // Smartflo will ring this phone: tell the call listener to treat that ring-back as a Smartflo call
    // (no phone recording, no review screen, no missed-call row; the webhook logs it)
    const tappedAt = Date.now();
    const previous = await expectSmartfloRingBack(leadPhone || '', tappedAt);
    try {
      const res = await clickToCall(leadId);
      // Keep the CRM call id with the ring-back expectation: the call pop-up then shows exactly this call
      await confirmSmartfloRingBack(res?.data?.customer_number || '', tappedAt, res?.data?.call_id ?? null);
      if (res?.data?.status === 'pending') {
        // Smartflo replied slowly but is placing the call: not an error
        Alert.alert('Connecting…', 'Please answer your phone.');
      } else {
        Alert.alert('Calling via Smartflo', 'Your phone will ring first. Answer it to be connected to the lead.');
      }
    } catch (err: any) {
      // Refused by our server: no ring-back. No reply at all (or a gateway error page): the call may still ring.
      if (err?.response?.data?.error) await cancelSmartfloRingBack(tappedAt, previous);
      if (err?.response?.status === 409) {
        Alert.alert('Call already in progress', err.response.data?.error
          || 'You already have a Smartflo call in progress. Finish it before starting another.');
      } else {
        Alert.alert('Smartflo call failed', telephonyErrorMessage(err));
      }
    } finally {
      setBusy(false);
    }
  };

  const a11yLabel = noCallerId ? NO_CALLER_ID_MESSAGE : 'Call via Smartflo';

  if (variant === 'round') {
    return (
      <TouchableOpacity
        onPress={onPress}
        disabled={busy}
        accessibilityLabel={a11yLabel}
        hitSlop={{ top: 10, bottom: 10, left: 4, right: 4 }}
        style={[styles.round, (busy || noCallerId) && styles.muted, style]}
      >
        {busy ? <ActivityIndicator size="small" color={INDIGO} />
          : <FontAwesome5 name="phone-volume" size={14} color={noCallerId ? '#A5B4FC' : INDIGO} />}
      </TouchableOpacity>
    );
  }
  if (variant === 'pill') {
    return (
      <TouchableOpacity
        onPress={onPress}
        disabled={busy}
        accessibilityLabel={a11yLabel}
        style={[styles.pill, (busy || noCallerId) && styles.muted, style]}
      >
        {busy ? <ActivityIndicator size="small" color={INDIGO} />
          : <FontAwesome5 name="phone-volume" size={13} color={noCallerId ? '#A5B4FC' : INDIGO} />}
        <Text style={[styles.pillText, noCallerId && { color: '#A5B4FC' }, textStyle]}>{busy ? 'Calling…' : label}</Text>
      </TouchableOpacity>
    );
  }
  if (compact) {
    return (
      <TouchableOpacity onPress={onPress} disabled={busy} accessibilityLabel={a11yLabel} style={style}>
        {busy ? <ActivityIndicator size="small" color={INDIGO} /> : <FontAwesome5 name="phone-volume" size={12} color={INDIGO} />}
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

const INDIGO = '#4F46E5';

const styles = StyleSheet.create({
  button: {
    flexDirection: 'row', alignItems: 'center', justifyContent: 'center', gap: 8,
    backgroundColor: INDIGO, paddingVertical: 10, paddingHorizontal: 14, borderRadius: 10,
  },
  busy: { opacity: 0.7 },
  text: { color: '#FFF', fontWeight: '800', fontSize: 13 },
  round: {
    // Same shape as the Sales list's existing call button (styles.callBtn in app/(tabs)/two.tsx)
    width: 36, height: 36, borderRadius: 12, backgroundColor: '#EEF2FF',
    alignItems: 'center', justifyContent: 'center', flexShrink: 0,
  },
  pill: {
    flexDirection: 'row', alignItems: 'center', gap: 6, backgroundColor: '#EEF2FF',
    paddingHorizontal: 12, paddingVertical: 7, borderRadius: 8,
  },
  pillText: { color: INDIGO, fontSize: 12, fontWeight: '700' },
  muted: { opacity: 0.6 },
});
