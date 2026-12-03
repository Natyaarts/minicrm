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
