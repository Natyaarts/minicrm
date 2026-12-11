// Run: node --test "tests/*.test.mjs"   (Node 23.6+ strips TypeScript types natively)
// The review of a missed call that was already auto-saved: one row (same mobile_call_id), nothing lost.
import { register } from 'node:module';
import { test, beforeEach } from 'node:test';
import assert from 'node:assert/strict';

register('./support/rn-loader.mjs', import.meta.url);

globalThis.FormData = class {
  constructor() { this.parts = []; }
  append(k, v) { this.parts.push([k, v]); }
  get(k) { return this.parts.find(([n]) => n === k)?.[1]; }
};

const SM = await import('../src/utils/SyncManager.ts');

const ID = 'mob_1_INC_719026_abc';
const FOLLOWUP = '2026-12-12T05:30:00.000Z';
const queue = () => {
  for (const v of globalThis.__storage.values()) {
    try { const q = JSON.parse(v); if (Array.isArray(q)) return q; } catch (_) {}
  }
  return [];
};
const calls = (method) => globalThis.__clientCalls.filter((c) => c.method === method);
const autoSaved = { mobile_call_id: ID, customer_number: '+919847719026', call_direction: 'INCOMING', call_status: 'MISSED', call_duration: 0, notes: 'Missed incoming call' };
const reviewed = { ...autoSaved, student: 9, student_name: 'Asha K', notes: 'Wants a callback', pipeline_status: '4', next_followup_date: FOLLOWUP, auto_saved_missed: true };

beforeEach(() => {
  globalThis.__storage.clear();
  globalThis.__clientCalls.length = 0;
  globalThis.__client = {};
  globalThis.__storage.set('userInfo', JSON.stringify({ id: 12 }));
});

test('an offline review replaces the queued auto-saved row instead of being dropped', async () => {
  await SM.queueOfflineCall({ ...autoSaved });
  await SM.queueOfflineCall({ ...reviewed });
  assert.equal(queue().length, 1);
  assert.equal(queue()[0].notes, 'Wants a callback');
});

test('any other repeated call id is still ignored', async () => {
  await SM.queueOfflineCall({ ...autoSaved });
  await SM.queueOfflineCall({ ...autoSaved, notes: 'again' });
  assert.equal(queue().length, 1);
  assert.equal(queue()[0].notes, 'Missed incoming call');
});

test('removeQueuedCall removes only that call', async () => {
  await SM.queueOfflineCall({ ...autoSaved });
  await SM.queueOfflineCall({ ...autoSaved, mobile_call_id: 'other' });
  await SM.removeQueuedCall(ID);
  assert.deepEqual(queue().map((q) => q.mobile_call_id), ['other']);
});

test('sync, row already on the server (200): stage and follow-up are saved too', async () => {
  await SM.queueOfflineCall({ ...reviewed });
  globalThis.__client.post = async () => ({ status: 200, data: { id: 77 } });
  await SM.syncPendingCalls();
  const [call, task] = calls('post');
  assert.equal(call.args[0].get('mobile_call_id'), ID);
  assert.equal(call.args[0].get('notes'), 'Wants a callback');
  assert.deepEqual(calls('patch').map((c) => [c.url, c.args[0]]), [['/crm/interactions/77/', { pipeline_status: '4' }]]);
  assert.equal(task.url, '/crm/tasks/');
  assert.deepEqual(
    [task.args[0].title, task.args[0].student, task.args[0].assigned_to, task.args[0].due_date, task.args[0].notes],
    ['Follow-up: Asha K', 9, 12, FOLLOWUP, 'Wants a callback'],
  );
  assert.equal(queue().length, 0);
});

test('sync, row created now (201): the server already saved everything', async () => {
  await SM.queueOfflineCall({ ...reviewed });
  globalThis.__client.post = async () => ({ status: 201, data: { id: 77 } });
  await SM.syncPendingCalls();
  assert.equal(calls('post').length, 1);
  assert.equal(calls('patch').length, 0);
});

test('an ordinary queued call never sends the extras', async () => {
  await SM.queueOfflineCall({ ...reviewed, auto_saved_missed: undefined });
  globalThis.__client.post = async () => ({ status: 200, data: { id: 77 } });
  await SM.syncPendingCalls();
  assert.equal(calls('post').length, 1);
  assert.equal(calls('patch').length, 0);
});

test('a refused stage is reported and the follow-up still saved; a network error is thrown for a retry', async () => {
  globalThis.__client.patch = async () => { throw { response: { status: 403 } }; };
  assert.deepEqual(await SM.saveAutoSavedReviewExtras(77, reviewed), ['lead stage']);
  assert.equal(calls('post').length, 1);
  globalThis.__clientCalls.length = 0;
  globalThis.__client.patch = async () => { throw new Error('Network Error'); };
  await assert.rejects(SM.saveAutoSavedReviewExtras(77, reviewed));
  assert.equal(calls('post').length, 0, 'no follow-up task yet, so the retry cannot duplicate it');
});
