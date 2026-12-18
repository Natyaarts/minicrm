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
import { truncatedTail, matchesExpectedRingBack, isShortOrMaskedNumber, RING_BACK_WINDOW_MS } from '../src/utils/smartfloNumbers.ts';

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

test('another full number, an empty / hidden number and non-numbers never match', () => {
  for (const phone of ['+919876543210', '09876543210', '+14155550123', '', null, 'Unknown', 'Private']) {
    assert.equal(matchesExpectedRingBack(enabled, exp, phone, T0 + 5_000), false, String(phone));
  }
});

test('a short or masked number right after a click-to-call is its ring-back, whatever its digits', () => {
  // '+9155671' is the number Android reported in the field (5 digits after +91, not the lead's tail)
  for (const phone of ['+9155671', '+91784951', '+9119073', '55671', '+91 98765 4321', '+91XXXXXX5671', '98XXXXXX73', '*****19073']) {
    assert.equal(matchesExpectedRingBack(enabled, exp, phone, T0 + 5_000), true, phone);
  }
  // ...but only inside the window of a click-to-call this user made
  assert.equal(matchesExpectedRingBack(enabled, exp, '+9155671', T0 + RING_BACK_WINDOW_MS + 1), false);
  assert.equal(matchesExpectedRingBack(enabled, exp, '+9155671', T0 - 1), false);
  assert.equal(matchesExpectedRingBack(enabled, null, '+9155671', T0), false);
  assert.equal(matchesExpectedRingBack({ ...enabled, enabled: false }, exp, '+9155671', T0), false);
});

test('isShortOrMaskedNumber: fewer than 10 digits after the country code, or masked', () => {
  for (const raw of ['+9155671', '+91719073', '91719073', '55671', '0091 55671', '+91XXXXXX5671', '98XXXXXX73', '98****1234']) {
    assert.equal(isShortOrMaskedNumber(raw), true, raw);
  }
  for (const raw of ['+919847719073', '9847719073', '09847719073', '00919847719073', '+14155550123', '', null, 'Unknown', 'Private number']) {
    assert.equal(isShortOrMaskedNumber(raw), false, String(raw));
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

test('without the lead\'s number (older backend) Smartflo numbers and short / masked numbers match', () => {
  const noLead = { ...exp, leadNumber: '' };
  assert.equal(matchesExpectedRingBack(enabled, noLead, '08041110001', T0), true);
  assert.equal(matchesExpectedRingBack(enabled, noLead, '+9155671', T0), true);
  assert.equal(matchesExpectedRingBack(enabled, noLead, '+919876543210', T0), false);
});

test('a Smartflo DID is recognised on its last 10 digits, with or without a ring-back expected', () => {
  const did = { ...enabled, smartflo_numbers: ['918041110001'] };
  for (const phone of ['+918041110001', '08041110001', '8041110001', '+91 80411 10001']) {
    assert.equal(isSmartfloNumber(did, phone), true, phone);
    assert.equal(matchesExpectedRingBack(did, exp, phone, T0 + 5_000), true, phone);
  }
  assert.equal(isSmartfloNumber(did, '+918041110009'), false);
  assert.equal(isSmartfloNumber(did, '+9155671'), false, 'a short number alone is not a Smartflo number');
});
