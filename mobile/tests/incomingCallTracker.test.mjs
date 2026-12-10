// Run: node --test "tests/*.test.mjs"   (Node 23.6+ strips TypeScript types natively)
import { register } from 'node:module';
import { test } from 'node:test';
import assert from 'node:assert/strict';

register('./support/rn-loader.mjs', import.meta.url);
const { createCallTracker } = await import('../src/utils/incomingCallTracker.ts');

const A = '+919847719026';
const B = '+919876543210';
const make = () => createCallTracker((base) => base);

test('repeated RINGING / OFFHOOK / IDLE are one call, ended once', () => {
  const t = make();
  const first = t.ringing(A, 1000);
  assert.equal(first.changed, true);
  assert.deepEqual(t.ringing('9847719026', 1001), { call: first.call, changed: false });
  assert.equal(t.ringing('', 1002).changed, false);
  assert.equal(t.answered(5000), first.call);
  assert.equal(t.answered(5001), null);
  assert.deepEqual(t.idle(), [first.call]);
  assert.deepEqual(t.idle(), [], 'second IDLE: nothing to handle');
  assert.equal(first.call.phone, A);
  assert.equal(first.call.answeredMs, 5000);
});

test('a stray IDLE, or an outgoing call, has nothing to handle', () => {
  const t = make();
  assert.equal(t.answered(1), null);
  assert.deepEqual(t.idle(), []);
});

test('a number that arrives late, or replaces a stale one, updates the same ringing call', () => {
  const t = make();
  const { call } = t.ringing('', 1000);
  assert.deepEqual(t.ringing(A, 1001), { call, changed: true });
  assert.equal(t.ringing(B, 1002).call, call);
  assert.equal(call.phone, B);
});

test('a hidden number is still a call', () => {
  const t = make();
  const { call } = t.ringing('', 1000);
  t.answered(2000);
  assert.deepEqual(t.idle(), [call]);
  assert.equal(call.phone, '');
});

test('a call ringing while the previous one is being finished keeps its own data', () => {
  const t = make();
  const a = t.ringing(A, 1000).call;
  t.idle();
  const b = t.ringing(B, 2000).call;
  assert.notEqual(a.id, b.id);
  assert.deepEqual([a.phone, b.phone], [A, B]);
  assert.deepEqual(t.idle(), [b]);
});

test('call waiting: both calls end at the one IDLE, newest first, each with its own number', () => {
  const t = make();
  const a = t.ringing(A, 1000).call;
  t.answered(2000);
  const b = t.ringing(B, 9000).call;
  assert.equal(t.answered(12000), b);
  assert.deepEqual(t.idle(), [b, a]);
  assert.deepEqual([a.phone, a.answeredMs, b.phone, b.answeredMs], [A, 2000, B, 12000]);
});

test('a ringing call whose IDLE never arrived does not become the next call', () => {
  const t = make();
  const lost = t.ringing(A, 1000).call;
  const next = t.ringing(B, 1000 + 10 * 60 * 1000).call;
  assert.notEqual(lost, next);
  assert.deepEqual(t.idle(), [next]);
});
