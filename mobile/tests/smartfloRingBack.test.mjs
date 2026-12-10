// Run: node --test "tests/*.test.mjs"   (Node 23.6+ strips TypeScript types natively)
// The expected ring-back of a click-to-call (src/api/telephony.js) with storage and the API mocked:
// SmartfloCallButton stores it, GlobalCallListener claims it once for the matching incoming call, and the
// missed-call event of that same call still sees it as recognised.
import { register } from 'node:module';
import { test, beforeEach } from 'node:test';
import assert from 'node:assert/strict';

register('./support/rn-loader.mjs', import.meta.url);

const {
  refreshTelephonyConfig, expectSmartfloRingBack, claimExpectedSmartfloCall, wasRecognisedSmartfloCall,
  isSmartfloEnabledCached,
} = await import('../src/api/telephony.js');

const LEAD = '+919847719073';
const SALES_CONFIG = { enabled: true, did_number: '+918041110001', smartflo_numbers: ['+918041110001'] };
const OFF_CONFIG = { enabled: false, did_number: null, smartflo_numbers: [] };

let userSeq = 0;

// Signs in a fresh user (module state is keyed by user) with this telephony config cached
const signIn = async (config = SALES_CONFIG) => {
  userSeq += 1;
  globalThis.__storage.set('userInfo', JSON.stringify({ id: userSeq }));
  globalThis.__storage.set('userToken', 'token');
  globalThis.__client.get = async (url) => (url === '/telephony/config/' ? { data: config } : { data: {} });
  await refreshTelephonyConfig();
  return userSeq;
};

beforeEach(() => {
  globalThis.__storage.clear();
  globalThis.__clientCalls.length = 0;
});

test('the truncated ring-back is claimed once, then stays recognised for its missed-call event', async () => {
  await signIn();
  await expectSmartfloRingBack(LEAD, Date.now());
  assert.equal(await claimExpectedSmartfloCall('+91719073'), true);
  assert.equal(await claimExpectedSmartfloCall('+91719073'), false, 'used up: a second call is not taken for it');
  assert.equal(await wasRecognisedSmartfloCall('+91719073'), true);
  assert.equal(await wasRecognisedSmartfloCall('+919876543210'), false);
  assert.equal(globalThis.__storage.has('smartfloExpectedRingBack'), false, 'cleared from storage after use');
});

test('the lead\'s full number and the Smartflo number are recognised too', async () => {
  await signIn();
  await expectSmartfloRingBack(LEAD, Date.now());
  assert.equal(await claimExpectedSmartfloCall('09847719073'), true);
  await expectSmartfloRingBack(LEAD, Date.now());
  assert.equal(await claimExpectedSmartfloCall('+918041110001'), true);
});

test('an unrelated call does not use up the expectation', async () => {
  await signIn();
  await expectSmartfloRingBack(LEAD, Date.now());
  assert.equal(await claimExpectedSmartfloCall('+919876543210'), false);
  assert.equal(await claimExpectedSmartfloCall('+91784951'), false);
  assert.equal(await claimExpectedSmartfloCall(''), false);
  assert.equal(await wasRecognisedSmartfloCall('+919876543210'), false);
  assert.equal(await claimExpectedSmartfloCall('+91719073'), true);
});

test('a call ringing after the ~90s deadline, or before the request, is not the ring-back', async () => {
  await signIn();
  const requestedAt = Date.now();
  await expectSmartfloRingBack(LEAD, requestedAt);
  assert.equal(await claimExpectedSmartfloCall('+91719073', Date.now() + 91_000), false);
  assert.equal(await claimExpectedSmartfloCall('+91719073', requestedAt - 5_000), false);
  // A call that rang inside the window is still recognised when it ends later (checked with its ring time)
  assert.equal(await claimExpectedSmartfloCall('+91719073', requestedAt + 2_000), true);
});

test('the ring-back can ring before the click-to-call reply arrives (checked at hang-up with its ring time)', async () => {
  await signIn();
  const requestedAt = Date.now() - 20_000;   // request sent 20s ago, phone rang 5s later, reply only now
  await expectSmartfloRingBack(LEAD, requestedAt);
  assert.equal(await claimExpectedSmartfloCall('+91719073', requestedAt + 5_000), true);
});

test('nothing is claimed without Smartflo enabled (mentors, users without an agent)', async () => {
  await signIn(OFF_CONFIG);
  assert.equal(await isSmartfloEnabledCached(), false);
  await expectSmartfloRingBack(LEAD, Date.now());
  assert.equal(await claimExpectedSmartfloCall('+91719073'), false);
  assert.equal(await claimExpectedSmartfloCall(LEAD), false);
  assert.equal(await wasRecognisedSmartfloCall('+91719073'), false);
});

test('without any click-to-call nothing is claimed (personal-number calls unchanged)', async () => {
  await signIn();
  assert.equal(await isSmartfloEnabledCached(), true);
  assert.equal(await claimExpectedSmartfloCall('+91719073'), false);
  assert.equal(await claimExpectedSmartfloCall(LEAD), false);
});

test('another user\'s expectation is never used', async () => {
  await signIn();
  await expectSmartfloRingBack(LEAD, Date.now());
  await signIn();   // a different user signs in on the same phone
  assert.equal(await claimExpectedSmartfloCall('+91719073'), false);
});

test('the expectation survives a JS reload (kept in storage)', async () => {
  await signIn();
  await expectSmartfloRingBack(LEAD, Date.now());
  const stored = JSON.parse(globalThis.__storage.get('smartfloExpectedRingBack'));
  assert.equal(stored.leadNumber, LEAD);
  assert.ok(stored.deadline > Date.now() + 80_000 && stored.deadline <= Date.now() + 90_000);
});
