import React, { useEffect, useRef, useState } from 'react';
import { ActivityIndicator, Alert, KeyboardAvoidingView, Modal, Platform, ScrollView, StyleSheet, Text, TextInput, TouchableOpacity, View } from 'react-native';
import { useSafeAreaInsets } from 'react-native-safe-area-context';
import { Ionicons } from '@expo/vector-icons';
import { DateTimePickerAndroid } from '@react-native-community/datetimepicker';
import { router } from 'expo-router';
import { createLeadFromCall, getActiveCall, isSmartfloAgentCall, saveCallNotes, telephonyErrorMessage } from '../api/telephony';
import { comparableDigits, isSameLast10, isShortOrMaskedNumber, truncatedTail } from '../utils/smartfloNumbers';

/**
 * Pop-up for a Tata Smartflo call (shown by GlobalCallListener instead of the phone's own call logging).
 *  - phase 'ringing': who is calling / who is being connected (lead summary from GET /telephony/active-call/)
 *  - phase 'ended'  : notes and follow-up, saved with POST /telephony/calls/<id>/notes/ (never a PATCH of
 *                     the LeadInteraction, whose status/duration come only from Smartflo), and
 *                     "Create lead" for an unknown caller.
 * The call itself is logged by the Smartflo webhook; closing this pop-up loses nothing but the notes.
 *
 * Which call: with callId (click-to-call) only that call is fetched and shown. Without it (incoming calls, or a
 * ring before the click-to-call reply) the first result that fits the ringing number is locked in, and every
 * later result for another call is ignored, so notes can never be saved to a different lead's call.
 */

type Phase = 'ringing' | 'ended' | null;

/**
 * Does the ringing number belong to this call? 'unknown' when it cannot tell: no number, a masked number, or a
 * Smartflo number (pass '' for that).
 */
const ringingNumberMatch = (ringing: string, customer?: string | null): 'match' | 'mismatch' | 'unknown' => {
  if (!ringing || !customer) return 'unknown';
  if (isSameLast10(ringing, customer)) return 'match';
  const tail = truncatedTail(ringing);   // "+91" + last 6 digits of the lead's number
  if (tail) return (comparableDigits(customer) || customer.replace(/\D/g, '')).endsWith(tail) ? 'match' : 'mismatch';
  if (isShortOrMaskedNumber(ringing)) return 'unknown';
  return ringing.replace(/\D/g, '').length >= 10 ? 'mismatch' : 'unknown';
};

const POLL_MS = 2000;
const MAX_POLLS = 15;

const STATUS_LABEL: Record<string, string> = {
  INITIATED: 'Ringing',
  ANSWERED: 'Connected',
  COMPLETED: 'Call completed',
  MISSED: 'Missed call',
  CUSTOMER_MISSED: 'Lead did not answer',
  AGENT_MISSED: 'You missed the call',
  FAILED: 'Call failed',
};

export default function IncomingLeadPopup({ phase, callId = null, phone = '', onClose }: {
  phase: Phase;
  callId?: number | null;   // CRM call id of the click-to-call, when known
  phone?: string;           // number the phone showed for this call
  onClose: () => void;
}) {
  const [call, setCall] = useState<any>(null);
  const [loading, setLoading] = useState(false);
  const [gaveUp, setGaveUp] = useState(false);   // MAX_POLLS reached before the call was final
  const [notes, setNotes] = useState('');
  const [followup, setFollowup] = useState<Date | null>(null);
  const [saving, setSaving] = useState(false);
  const [leadFirstName, setLeadFirstName] = useState('');
  const [creatingLead, setCreatingLead] = useState(false);
  const pollRef = useRef<ReturnType<typeof setTimeout> | null>(null);
  // The one call this pop-up is about: callId, else the first result accepted. Results for any other call are ignored.
  const expectedIdRef = useRef<number | null>(null);
  const prevPhaseRef = useRef<Phase>(null);
  // The Modal is edge-to-edge: keep the footer above the Android navigation bar
  const insets = useSafeAreaInsets();

  const resetForm = () => {
    setNotes('');
    setFollowup(null);
    setLeadFirstName('');
  };

  // Poll the call: while ringing until it is known, after the call until Smartflo's final status arrives
  useEffect(() => {
    const prevPhase = prevPhaseRef.current;
    prevPhaseRef.current = phase;
    if (!phase) {
      setCall(null);
      resetForm();
      expectedIdRef.current = null;
      setGaveUp(false);
      return;
    }
    // A new call rang while the sheet of the last one was still open, or the call id changed (e.g. known only
    // after RINGING and it is not the call shown): start over, so nothing of the other call is shown or saved
    const newCall = phase === 'ringing' && prevPhase === 'ended';
    const idChanged = !!callId && expectedIdRef.current !== null && expectedIdRef.current !== callId;
    if (newCall || idChanged) {
      setCall(null);
      resetForm();
      expectedIdRef.current = null;
    }
    if (callId) {
      expectedIdRef.current = callId;
      setCall((prev: any) => (prev && prev.id !== callId ? null : prev));
    }
    setGaveUp(false);

    let alive = true;
    let polls = 0;
    let ringNumber: string | null = null;   // '' when the number cannot identify the call (Smartflo number)
    const accepts = (current: any): boolean => {
      if (!current) return false;
      if (expectedIdRef.current !== null) return current.id === expectedIdRef.current;
      const match = ringingNumberMatch(ringNumber || '', current.customer_number);
      if (match === 'mismatch') return false;
      // Ringing with no usable number: only a call that is live now, never an earlier finished one
      return match === 'match' || phase !== 'ringing' || !!current.in_progress;
    };
    const tick = async () => {
      polls += 1;
      try {
        if (ringNumber === null) ringNumber = phone && !(await isSmartfloAgentCall(phone)) ? phone : '';
        const current = await getActiveCall(expectedIdRef.current);
        if (!alive) return;
        const ok = accepts(current);
        if (ok) {
          if (expectedIdRef.current === null) expectedIdRef.current = current.id;
          setCall(current);
        }
        const done = ok && (phase === 'ringing' || !!current.is_final);
        if (done) return;
        if (polls >= MAX_POLLS) {
          setGaveUp(true);
          return;
        }
      } catch (_) {
        if (!alive) return;
        if (polls >= MAX_POLLS) {
          setGaveUp(true);
          return;
        }
      } finally {
        if (alive) setLoading(false);
      }
      pollRef.current = setTimeout(tick, POLL_MS);
    };
    setLoading(true);
    tick();
    return () => {
      alive = false;
      if (pollRef.current) clearTimeout(pollRef.current);
    };
  }, [phase, callId, phone]);

  if (!phase) return null;

  const lead = call?.lead;
  const ended = phase === 'ended';
  const canCreateLead = ended && call && !lead && call.direction === 'INBOUND' && call.interaction_id;
  const hasInput = !!notes.trim() || !!followup;
  // After the call: Smartflo has not sent the final status yet (or the call is not known yet)
  const waiting = ended && !gaveUp && (!call || !call.is_final);

  const pickFollowup = () => {
    if (Platform.OS !== 'android') return;
    DateTimePickerAndroid.open({
      value: followup || new Date(),
      mode: 'date',
      minimumDate: new Date(),
      onChange: (event, selectedDate) => {
        if (event.type !== 'set' || !selectedDate) return;
        setTimeout(() => {
          DateTimePickerAndroid.open({
            value: selectedDate,
            mode: 'time',
            onChange: (timeEvent, selectedTime) => {
              if (timeEvent.type === 'set' && selectedTime) setFollowup(selectedTime);
            },
          });
        }, 100);
      },
    });
  };

  const save = async () => {
    if (!hasInput) {
      onClose();
      return;
    }
    // Notes only ever go to the call this pop-up is about
    if (!call || (expectedIdRef.current !== null && call.id !== expectedIdRef.current)) return;
    setSaving(true);
    try {
      await saveCallNotes(call.id, { notes, nextFollowupDate: followup });
      Alert.alert('✅ Saved', 'Notes saved to the Smartflo call.');
      onClose();
    } catch (err: any) {
      Alert.alert('Could not save', telephonyErrorMessage(err, 'Could not save the notes.'));
    } finally {
      setSaving(false);
    }
  };

  const createLead = async () => {
    if (!call) return;
    setCreatingLead(true);
    try {
      const res = await createLeadFromCall(call.id, leadFirstName.trim());
      Alert.alert(res.data?.created ? 'Lead created' : 'Lead linked', res.data?.message || '');
      const refreshed = await getActiveCall(call.id).catch(() => null);
      if (refreshed && refreshed.id === call.id) setCall(refreshed);
    } catch (err: any) {
      Alert.alert('Could not create lead', telephonyErrorMessage(err, 'Could not create the lead.'));
    } finally {
      setCreatingLead(false);
    }
  };

  const openLead = () => {
    if (!lead) return;
    onClose();
    setTimeout(() => router.push({ pathname: '/lead-details', params: { leadId: String(lead.id) } } as any), 200);
  };

  return (
    <Modal visible transparent animationType="slide" onRequestClose={onClose}>
      <KeyboardAvoidingView
        style={styles.backdrop}
        behavior="padding"
      >
        <View style={[styles.sheet, { paddingBottom: 18 + insets.bottom }]}>
          <View style={styles.header}>
            <View style={styles.badge}><Text style={styles.badgeText}>SMARTFLO</Text></View>
            <Text style={styles.status}>
              {waiting ? 'Waiting for Smartflo…'
                : call ? (STATUS_LABEL[call.status] || call.status) : (ended ? 'Call ended' : 'Incoming Smartflo call')}
            </Text>
            <TouchableOpacity onPress={onClose} accessibilityLabel="Close">
              <Ionicons name="close" size={22} color="#64748B" />
            </TouchableOpacity>
          </View>

          <ScrollView keyboardShouldPersistTaps="handled" contentContainerStyle={{ paddingBottom: 8 }}>
            {ended && !call ? (
              <View style={styles.leadBox}>
                {gaveUp ? (
                  <Text style={styles.leadMeta}>Smartflo has not reported this call yet. It is still logged automatically.</Text>
                ) : (
                  <>
                    <ActivityIndicator style={{ marginVertical: 8 }} color="#4F46E5" />
                    <Text style={[styles.leadMeta, { textAlign: 'center' }]}>Waiting for Smartflo…</Text>
                  </>
                )}
              </View>
            ) : loading && !call ? (
              <ActivityIndicator style={{ marginVertical: 16 }} color="#4F46E5" />
            ) : lead ? (
              <TouchableOpacity onPress={openLead} style={styles.leadBox}>
                <Text style={styles.leadName}>{lead.name}</Text>
                <Text style={styles.leadMeta}>{lead.mobile} • {lead.stage_name}</Text>
                {lead.assigned_to_name ? <Text style={styles.leadMeta}>Owner: {lead.assigned_to_name}</Text> : null}
                {lead.last_note ? <Text style={styles.lastNote} numberOfLines={3}>Last note: {lead.last_note}</Text> : null}
                <Text style={styles.link}>Open lead ›</Text>
              </TouchableOpacity>
            ) : (
              <View style={styles.leadBox}>
                <Text style={styles.leadName}>{call?.customer_number || 'Unknown caller'}</Text>
                <Text style={styles.leadMeta}>{call ? 'Not a lead in the CRM yet' : 'Looking up the caller…'}</Text>
              </View>
            )}

            {canCreateLead && (
              <View style={styles.section}>
                <TextInput
                  style={styles.input}
                  placeholder="Caller's first name (optional)"
                  value={leadFirstName}
                  onChangeText={setLeadFirstName}
                />
                <TouchableOpacity style={styles.secondaryBtn} onPress={createLead} disabled={creatingLead}>
                  {creatingLead ? <ActivityIndicator size="small" color="#4F46E5" /> : <Text style={styles.secondaryText}>Create lead from this call</Text>}
                </TouchableOpacity>
              </View>
            )}

            {ended && (
              <View style={styles.section}>
                <TextInput
                  style={[styles.input, { minHeight: 70, textAlignVertical: 'top' }]}
                  placeholder="Call notes"
                  value={notes}
                  onChangeText={setNotes}
                  multiline
                />
                {lead && Platform.OS === 'android' && (
                  <TouchableOpacity style={styles.secondaryBtn} onPress={pickFollowup}>
                    <Text style={styles.secondaryText}>
                      {followup ? `Follow-up: ${followup.toLocaleString()}` : 'Set follow-up date'}
                    </Text>
                  </TouchableOpacity>
                )}
                {/* Done (nothing typed) always closes; Save only once this pop-up's own call is loaded */}
                <TouchableOpacity
                  style={[styles.primaryBtn, hasInput && !call && styles.disabledBtn]}
                  onPress={save}
                  disabled={saving || (hasInput && !call)}
                >
                  {saving ? <ActivityIndicator size="small" color="#FFF" />
                    : <Text style={styles.primaryText}>{hasInput ? (call ? 'Save' : 'Waiting for Smartflo…') : 'Done'}</Text>}
                </TouchableOpacity>
                <Text style={styles.hint}>The call, its duration and recording are logged automatically by Smartflo.</Text>
              </View>
            )}
          </ScrollView>
        </View>
      </KeyboardAvoidingView>
    </Modal>
  );
}

const styles = StyleSheet.create({
  backdrop: { flex: 1, backgroundColor: 'rgba(15,23,42,0.45)', justifyContent: 'flex-end' },
  sheet: { backgroundColor: '#FFF', borderTopLeftRadius: 18, borderTopRightRadius: 18, padding: 18, maxHeight: '90%' },
  header: { flexDirection: 'row', alignItems: 'center', gap: 10, marginBottom: 12 },
  badge: { backgroundColor: '#EEF2FF', paddingHorizontal: 8, paddingVertical: 3, borderRadius: 6 },
  badgeText: { color: '#4F46E5', fontWeight: '800', fontSize: 10, letterSpacing: 0.5 },
  status: { flex: 1, fontWeight: '800', fontSize: 15, color: '#0F172A' },
  leadBox: { backgroundColor: '#F8FAFC', borderRadius: 12, padding: 14, borderWidth: 1, borderColor: '#E2E8F0' },
  leadName: { fontSize: 17, fontWeight: '800', color: '#0F172A' },
  leadMeta: { fontSize: 12, color: '#475569', marginTop: 3 },
  lastNote: { fontSize: 12, color: '#334155', marginTop: 8, fontStyle: 'italic' },
  link: { color: '#4F46E5', fontWeight: '700', marginTop: 8, fontSize: 12 },
  section: { marginTop: 14, gap: 10 },
  input: { borderWidth: 1, borderColor: '#CBD5E1', borderRadius: 10, padding: 10, fontSize: 14, color: '#0F172A' },
  primaryBtn: { backgroundColor: '#4F46E5', borderRadius: 10, paddingVertical: 12, alignItems: 'center' },
  primaryText: { color: '#FFF', fontWeight: '800' },
  disabledBtn: { opacity: 0.5 },
  secondaryBtn: { borderWidth: 1, borderColor: '#C7D2FE', borderRadius: 10, paddingVertical: 10, alignItems: 'center' },
  secondaryText: { color: '#4F46E5', fontWeight: '700' },
  hint: { fontSize: 11, color: '#94A3B8', textAlign: 'center' },
});
