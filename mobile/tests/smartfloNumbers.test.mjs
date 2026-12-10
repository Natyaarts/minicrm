// Run: node --test tests/   (Node 23.6+ strips TypeScript types natively)
import { test } from 'node:test';
import assert from 'node:assert/strict';
import { comparableDigits, isSameNumber, isSmartfloNumber, DISABLED_CONFIG } from '../src/utils/smartfloNumbers.ts';

const enabled = { enabled: true, did_number: '+918041110001', smartflo_numbers: ['+918041110001', '+918041110002'] };

test('number forms collapse to the same digits', () => {
  for (const raw of ['+91 80411 10001', '08041110001', '918041110001', '8041110001', '00918041110001']) {
    assert.equal(comparableDigits(raw), '918041110001', raw);
  }
  assert.equal(comparableDigits('12345'), '');
  assert.equal(comparableDigits(null), '');
});

test('overseas numbers are not matched on their last 10 digits', () => {
  assert.equal(isSameNumber('+449876543210', '+919876543210'), false);
  assert.equal(isSameNumber('+971501234567', '971501234567'), true);
});

test('a Smartflo number is recognised only when telephony is enabled', () => {
  assert.equal(isSmartfloNumber(enabled, '08041110002'), true);
  assert.equal(isSmartfloNumber(enabled, '+919876543210'), false);
  assert.equal(isSmartfloNumber({ ...enabled, enabled: false }, '08041110002'), false);
  assert.equal(isSmartfloNumber(DISABLED_CONFIG, '08041110001'), false);
  assert.equal(isSmartfloNumber(null, '08041110001'), false);
  assert.equal(isSmartfloNumber(enabled, ''), false);
});

// ── Expected ring-back of a click-to-call ──
import { truncatedTail, matchesExpectedRingBack, RING_BACK_WINDOW_MS } from '../src/utils/smartfloNumbers.ts';

const LEAD = '+919847719073';
const T0 = 1_800_000_000_000;
const exp = { leadNumber: LEAD, since: T0, deadline: T0 + RING_BACK_WINDOW_MS };

test('truncatedTail accepts only "+91" + exactly 6 digits', () => {
  assert.equal(truncatedTail('+91719073'), '719073');
  assert.equal(truncatedTail('+91 719073'), '719073');
  assert.equal(truncatedTail('91719073'), '');      // no "+": could be any 8-digit number
  assert.equal(truncatedTail('+9119073'), '');      // 5 digits
  assert.equal(truncatedTail('+917719073'), '');    // 7 digits
  assert.equal(truncatedTail('+919847719073'), ''); // a full number is not a truncated one
  assert.equal(truncatedTail(''), '');
  assert.equal(truncatedTail(null), '');
});

test('the ring-back matches the Smartflo number, the lead\'s full number or its "+91" + 6-digit tail', () => {
  for (const phone of ['08041110001', LEAD, '9847719073', '+91719073']) {
    assert.equal(matchesExpectedRingBack(enabled, exp, phone, T0 + 5_000), true, phone);
  }
});

test('other numbers, a different tail and an empty number never match', () => {
  for (const phone of ['+919876543210', '+91784951', '+9119073', '', null, 'Unknown']) {
    assert.equal(matchesExpectedRingBack(enabled, exp, phone, T0 + 5_000), false, String(phone));
  }
});

test('only a call that starts ringing between the request and the deadline matches', () => {
  assert.equal(matchesExpectedRingBack(enabled, exp, '+91719073', T0), true);
  assert.equal(matchesExpectedRingBack(enabled, exp, '+91719073', T0 + RING_BACK_WINDOW_MS), true);
  assert.equal(matchesExpectedRingBack(enabled, exp, '+91719073', T0 + RING_BACK_WINDOW_MS + 1), false);
  assert.equal(matchesExpectedRingBack(enabled, exp, '+91719073', T0 - 1), false);
  // An expectation without "since" (older stored value) only has the deadline
  assert.equal(matchesExpectedRingBack(enabled, { leadNumber: LEAD, deadline: T0 }, '+91719073', T0 - 60_000), true);
});

test('nothing matches without Smartflo enabled (mentors, everyone else) or without an expectation', () => {
  assert.equal(matchesExpectedRingBack({ ...enabled, enabled: false }, exp, '+91719073', T0), false);
  assert.equal(matchesExpectedRingBack(DISABLED_CONFIG, exp, LEAD, T0), false);
  assert.equal(matchesExpectedRingBack(null, exp, LEAD, T0), false);
  assert.equal(matchesExpectedRingBack(enabled, null, LEAD, T0), false);
});

test('without the lead\'s number (older backend) only Smartflo numbers match', () => {
  const noLead = { ...exp, leadNumber: '' };
  assert.equal(matchesExpectedRingBack(enabled, noLead, '+91719073', T0), false);
  assert.equal(matchesExpectedRingBack(enabled, noLead, '08041110001', T0), true);
});
