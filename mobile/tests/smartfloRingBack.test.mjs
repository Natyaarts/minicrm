// Run: node --test "tests/*.test.mjs"   (Node 23.6+ strips TypeScript types natively)
// The expected ring-back of a click-to-call (src/api/telephony.js) with storage and the API mocked:
// SmartfloCallButton stores it when tapped, GlobalCallListener claims it once for the matching incoming call.
import { register } from 'node:module';
import { test, beforeEach } from 'node:test';
import assert from 'node:assert/strict';

register('./support/rn-loader.mjs', import.meta.url);

const {
  refreshTelephonyConfig, expectSmartfloRingBack, confirmSmartfloRingBack, cancelSmartfloRingBack,
  claimExpectedSmartfloCall, isSmartfloEnabledCached, isSmartfloAgentCall,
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

test('the truncated ring-back is claimed once', async () => {
  await signIn();
  await expectSmartfloRingBack(LEAD, Date.now());
  assert.equal(await claimExpectedSmartfloCall('+91719073'), true);
  assert.equal(await claimExpectedSmartfloCall('+91719073'), false, 'used up: a second call is not taken for it');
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
  assert.equal(await claimExpectedSmartfloCall(''), false);
  assert.equal(await claimExpectedSmartfloCall('Unknown'), false);
  assert.equal(await claimExpectedSmartfloCall('+91719073'), true);
});

test('a call ringing after the 2 minute deadline, or before the request, is not the ring-back', async () => {
  await signIn();
  const requestedAt = Date.now();
  await expectSmartfloRingBack(LEAD, requestedAt);
  assert.equal(await claimExpectedSmartfloCall('+91719073', requestedAt + 121_000), false);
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
  assert.ok(stored.deadline > Date.now() + 110_000 && stored.deadline <= Date.now() + 120_000);
});

test('the lead number from the tap is enough, before any reply from the server', async () => {
  await signIn();
  await expectSmartfloRingBack('98477 19073', Date.now());
  assert.equal(await claimExpectedSmartfloCall('+919847719073'), true);
});

test('a reply arriving after the ring-back was claimed does not hide a later real call from the lead', async () => {
  await signIn();
  const tappedAt = Date.now();
  await expectSmartfloRingBack(LEAD, tappedAt);
  assert.equal(await claimExpectedSmartfloCall(LEAD), true);
  await confirmSmartfloRingBack(LEAD, tappedAt);
  assert.equal(await claimExpectedSmartfloCall(LEAD), false);
});

test('the reply fills in a number that was not known at the tap', async () => {
  await signIn();
  const tappedAt = Date.now();
  await expectSmartfloRingBack('', tappedAt);
  assert.equal(await claimExpectedSmartfloCall(LEAD), false);
  await confirmSmartfloRingBack(LEAD, tappedAt);
  assert.equal(await claimExpectedSmartfloCall(LEAD), true);
});

test('a refused click-to-call is forgotten, and an earlier one still pending is kept', async () => {
  await signIn();
  const first = Date.now();
  await cancelSmartfloRingBack(first, await expectSmartfloRingBack(LEAD, first));
  assert.equal(await claimExpectedSmartfloCall(LEAD), false);

  await expectSmartfloRingBack(LEAD, first);
  const second = first + 1;
  await cancelSmartfloRingBack(second, await expectSmartfloRingBack('+919876543210', second));
  assert.equal(await claimExpectedSmartfloCall(LEAD, second), true);
});

// ── Scenarios of the "Incoming Call Review after a Smartflo call" fix ──
// GlobalCallListener skips the review screen and every phone-side upload exactly when
// isSmartfloAgentCall(phone) || claimExpectedSmartfloCall(phone, ringAt) is true (RINGING, IDLE and missed-call).
const isSkippedAsSmartflo = async (phone, ringAt) =>
  (await isSmartfloAgentCall(phone)) || (await claimExpectedSmartfloCall(phone, ringAt));

test('click-to-call, Android reports the full Smartflo DID: skipped', async () => {
  await signIn();
  await expectSmartfloRingBack(LEAD, Date.now());
  assert.equal(await isSkippedAsSmartflo('+918041110001'), true);
});

test('click-to-call, Android reports a short number (+9155671): skipped, once', async () => {
  await signIn();
  const tappedAt = Date.now();
  await expectSmartfloRingBack(LEAD, tappedAt);
  assert.equal(await isSkippedAsSmartflo('+9155671', tappedAt + 3_000), true);
  assert.equal(globalThis.__storage.has('smartfloExpectedRingBack'), false, 'pending click-to-call cleared once used');
  // The next call with a short number is not taken for a Smartflo call any more
  assert.equal(await isSkippedAsSmartflo('+9155671'), false);
});

test('click-to-call, Android reports a masked number: skipped', async () => {
  await signIn();
  await expectSmartfloRingBack(LEAD, Date.now());
  assert.equal(await isSkippedAsSmartflo('+91XXXXXX9073'), true);
});

test('short number without a recent click-to-call (or after the 2 minutes): review shown as before', async () => {
  await signIn();
  assert.equal(await isSkippedAsSmartflo('+9155671'), false);
  const tappedAt = Date.now() - 200_000;
  await expectSmartfloRingBack(LEAD, tappedAt);
  assert.equal(await isSkippedAsSmartflo('+9155671', Date.now()), false);
});

test('normal incoming call from a real customer: review shown as before', async () => {
  await signIn();
  assert.equal(await isSkippedAsSmartflo('+919876543210'), false);
  // even right after a click-to-call to another lead: the pending click-to-call is not used up by it
  await expectSmartfloRingBack(LEAD, Date.now());
  assert.equal(await isSkippedAsSmartflo('+919876543210'), false);
  assert.equal(await isSkippedAsSmartflo('+9155671'), true);
});

test('mentor (no Smartflo agent): nothing is ever skipped, short numbers included', async () => {
  await signIn(OFF_CONFIG);
  await expectSmartfloRingBack(LEAD, Date.now());
  for (const phone of ['+919876543210', '+9155671', '+91XXXXXX9073', '+918041110001', LEAD]) {
    assert.equal(await isSkippedAsSmartflo(phone), false, phone);
  }
});
