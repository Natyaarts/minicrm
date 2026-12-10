/**
 * Keeps every incoming phone call's data with that call (no React Native imports, unit-tested with
 * node --test). Android repeats RINGING / OFFHOOK / IDLE for one call, and a second call can ring while the
 * first is still active, so shared variables get overwritten or handled twice. Here each call has its own
 * record, and "call ended" hands each record out exactly once.
 */
import { isSameLast10 } from './smartfloNumbers';

export interface TrackedCall {
  id: number;
  phone: string;              // '' = hidden / not known (yet)
  ringStartMs: number;
  answeredMs: number | null;  // first OFFHOOK after it rang; null = not answered
  ended: boolean;
}

// Safety nets for a lost IDLE: such an old record no longer describes a live call
const MAX_RING_MS = 2 * 60 * 1000;
const MAX_CALL_MS = 3 * 60 * 60 * 1000;

const samePhone = (a: string, b: string): boolean => a === b || isSameLast10(a, b);

export const createCallTracker = <T extends TrackedCall>(create: (base: TrackedCall) => T) => {
  let live: T[] = [];   // rung and not ended, oldest first
  let newest: T | null = null;
  let lastId = 0;

  return {
    /**
     * RINGING. `changed` is false for a repeated event of the same call that says nothing new. RINGING after
     * the live call was answered is a second (waiting) call.
     */
    ringing(phone: string, now: number): { call: T; changed: boolean } {
      live = live.filter((c) => (c.answeredMs === null ? now - c.ringStartMs <= MAX_RING_MS : now - c.answeredMs <= MAX_CALL_MS));
      const last = live[live.length - 1];
      if (last && last.answeredMs === null) {
        if (!phone || samePhone(phone, last.phone)) return { call: last, changed: false };
        last.phone = phone;   // Android first reported no number, or the previous caller's
        return { call: last, changed: true };
      }
      lastId += 1;
      const call = create({ id: lastId, phone, ringStartMs: now, answeredMs: null, ended: false });
      live.push(call);
      newest = call;
      return { call, changed: true };
    },

    /** OFFHOOK: the call just answered, or null (outgoing call, or a repeated OFFHOOK). */
    answered(now: number): T | null {
      const last = live[live.length - 1];
      if (!last || last.answeredMs !== null) return null;
      last.answeredMs = now;
      return last;
    },

    /** IDLE: the calls that just ended, newest first. Empty for an outgoing call or a repeated / stray IDLE. */
    idle(): T[] {
      const endedCalls = live.reverse();
      live = [];
      endedCalls.forEach((c) => { c.ended = true; });
      return endedCalls;
    },

    /** The last call that rang, ended or not. */
    newest(): T | null {
      return newest;
    },
  };
};
