// Run: node --test "tests/*.test.mjs"
// Signed user claims on mobile (src/auth/userClaims.js) and the 403 reporter (src/api/forbidden.js).
// A throwaway RSA key is generated per run; no key is committed.
import { test, beforeEach } from 'node:test';
import assert from 'node:assert/strict';
import { register } from 'node:module';
import { generateKeyPairSync, sign } from 'node:crypto';

register('./support/rn-loader.mjs', import.meta.url);

const claimsModule = await import('../src/auth/userClaims.js');
const {
  USER_CLAIMS_PUBLIC_KEYS, computeKid, checkUser, verifyUser, loadVerifiedUser, saveUserInfo,
  refreshUserFromServer, loadVerifiedUserAndRefresh, bootstrapSession, UserClaimsError,
} = claimsModule;
const { createForbiddenReporter, isBackgroundRequest } = await import('../src/api/forbidden.js');

const b64url = (buf) => Buffer.from(buf).toString('base64url');
const { publicKey, privateKey } = generateKeyPairSync('rsa', { modulusLength: 2048 });
const PEM = publicKey.export({ type: 'spki', format: 'pem' });
const KID = computeKid(PEM);
const other = generateKeyPairSync('rsa', { modulusLength: 2048 });

const embeddedBefore = [...USER_CLAIMS_PUBLIC_KEYS];
USER_CLAIMS_PUBLIC_KEYS.push({ kid: KID, pem: PEM }); // test key only

function makeToken(claims, { header = {}, key = privateKey } = {}) {
  const h = b64url(JSON.stringify({ alg: 'RS256', typ: 'JWT', kid: KID, ...header }));
  const p = b64url(JSON.stringify(claims));
  return `${h}.${p}.${b64url(sign('sha256', Buffer.from(`${h}.${p}`), key))}`;
}

const PERMS = { SALES: { view: true, add: true, edit: true, delete: false } };
const plain = (over = {}) => ({
  id: 5, username: 'bde', email: 'b@x.org', first_name: 'B', last_name: 'D', role: 'SALES',
  sales_section: 'BOTH', phone_number: null, permissions: PERMS, teacher_batches_details: [],
  total_classes_conducted: 0, lms_teacher_id: null, is_manager: false, ...over,
});
const claimsOf = (u) => ({ id: u.id, role: u.role, sales_section: u.sales_section, permissions: u.permissions, is_manager: u.is_manager, iat: 1, exp: 2 });
const signed = (u = plain()) => ({ ...u, user_claims: makeToken(claimsOf(u)) });

const storage = globalThis.__storage;
const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
let networkFetches = [];

beforeEach(async () => {
  storage.clear();
  globalThis.__client = {};
  globalThis.__clientCalls = [];
  globalThis.__alerts.length = 0;
  globalThis.__routerCalls.length = 0;
  networkFetches = [];
  globalThis.fetch = async (...args) => { networkFetches.push(args); return { ok: true }; };
  await sleep(0);
});

// ------------------------------------------------------------------ verification

test('valid claims: user built from the claims, display fields from the plain data', () => {
  const user = checkUser(signed());
  assert.equal(user.role, 'SALES');
  assert.equal(user.id, 5);
  assert.equal(user.username, 'bde');
  assert.equal('user_claims' in user, false);
});

test('exp in the past is ignored', () => {
  const u = plain();
  assert.equal(verifyUser({ ...u, user_claims: makeToken({ ...claimsOf(u), exp: 2 }) }).role, 'SALES');
});

test('mismatch, bad signature, alg, kid, missing and shape are rejected', () => {
  const code = (fn) => { try { fn(); return 'ok'; } catch (e) { assert.ok(e instanceof UserClaimsError); return e.code; } };
  const s = signed();
  assert.equal(code(() => checkUser({ ...s, role: 'SUPER_ADMIN' })), 'mismatch');
  assert.equal(code(() => checkUser({ ...s, is_manager: true })), 'mismatch');
  assert.equal(code(() => checkUser({ ...s, permissions: { ...PERMS, ADMIN: { view: true } } })), 'mismatch');
  const [h, , sig] = s.user_claims.split('.');
  const forged = b64url(JSON.stringify({ ...claimsOf(plain()), role: 'SUPER_ADMIN' }));
  assert.equal(code(() => checkUser({ ...s, role: 'SUPER_ADMIN', user_claims: `${h}.${forged}.${sig}` })), 'signature');
  assert.equal(code(() => checkUser({ ...s, user_claims: makeToken(claimsOf(plain()), { key: other.privateKey }) })), 'signature');
  assert.equal(code(() => checkUser({ ...s, user_claims: makeToken(claimsOf(plain()), { header: { alg: 'none' } }) })), 'alg');
  assert.equal(code(() => checkUser({ ...s, user_claims: makeToken(claimsOf(plain()), { header: { kid: 'nope' } }) })), 'kid');
  assert.equal(code(() => checkUser({ ...s, user_claims: undefined })), 'missing');
  assert.equal(code(() => checkUser({ ...s, user_claims: 'x.y' })), 'malformed');
  assert.equal(code(() => checkUser({ ...s, user_claims: makeToken({ id: 5 }) })), 'shape');
});

test('injected privilege fields are dropped', () => {
  const user = checkUser({ ...signed(), is_superuser: true, is_staff: true });
  assert.equal(user.is_superuser, undefined);
  assert.equal(user.is_staff, undefined);
});

test('embedded public keys (when present) carry the right kid', () => {
  for (const { kid, pem } of embeddedBefore) assert.equal(computeKid(pem), kid);
  // Without __DEV__ (release, and these Node tests) the dev-only key is not trusted.
  assert.equal(embeddedBefore.some((k) => k.kid === 'dev-1'), false);
});

// ------------------------------------------------------------------ storage

test('saveUserInfo stores plain fields + claims; loadVerifiedUser returns the verified user', async () => {
  storage.set('userToken', 'tok');
  const u = plain();
  const saved = await saveUserInfo(u, makeToken(claimsOf(u)));
  assert.equal(saved.role, 'SALES');
  const raw = JSON.parse(storage.get('userInfo'));
  assert.equal(raw.role, 'SALES'); // same shape as before for code that reads the raw copy
  assert.ok(raw.user_claims);
  assert.equal((await loadVerifiedUser()).role, 'SALES');
});

test('Burp: stored userInfo role edited -> logout (sign-in keys cleared, login, alert)', async () => {
  storage.set('userToken', 'tok');
  storage.set('pendingCalls', '[1]'); // unrelated data is kept
  storage.set('userInfo', JSON.stringify({ ...signed(), role: 'SUPER_ADMIN' }));
  assert.equal(await loadVerifiedUser(), null);
  assert.equal(storage.has('userToken'), false);
  assert.equal(storage.has('userInfo'), false);
  assert.equal(storage.get('pendingCalls'), '[1]');
  assert.deepEqual(globalThis.__routerCalls.at(-1), ['replace', '/login']);
  assert.match(String(globalThis.__alerts.at(-1)?.[1]), /Session invalid, please log in again/);
});

test('stored copy that is not JSON or has no claims is rejected; nothing stored -> null, no logout', async () => {
  storage.set('userToken', 'tok');
  assert.equal(await loadVerifiedUser(), null);
  assert.equal(storage.get('userToken'), 'tok');

  storage.set('userInfo', '{not json');
  assert.equal(await loadVerifiedUser(), null);
  assert.equal(storage.has('userToken'), false);

  storage.set('userToken', 'tok');
  storage.set('userInfo', JSON.stringify(plain({ role: 'SUPER_ADMIN' })));
  assert.equal(await loadVerifiedUser(), null);
  assert.equal(storage.has('userToken'), false);
});

test('Burp: /me response role edited -> refresh rejects and logs out', async () => {
  storage.set('userToken', 'tok');
  const s = signed();
  globalThis.__client.get = async () => ({ data: { ...s, role: 'SUPER_ADMIN' } });
  assert.equal(await refreshUserFromServer(), null);
  assert.equal(storage.has('userToken'), false);
  assert.deepEqual(globalThis.__clientCalls[0].args[0], { skipForbidden: true });
});

test('/me without user_claims (backend without the key) -> logout', async () => {
  storage.set('userToken', 'tok');
  globalThis.__client.get = async () => ({ data: plain() });
  assert.equal(await refreshUserFromServer(), null);
  assert.equal(storage.has('userToken'), false);
});

test('screens: stored user shown first, then the fresh verified one', async () => {
  storage.set('userToken', 'tok');
  storage.set('userInfo', JSON.stringify(signed()));
  const mentor = plain({ role: 'MENTOR', permissions: {} });
  globalThis.__client.get = async () => ({ data: signed(mentor) });
  const seen = [];
  const result = await loadVerifiedUserAndRefresh((u) => seen.push(u.role));
  assert.deepEqual(seen, ['SALES', 'MENTOR']);
  assert.equal(result.role, 'MENTOR');
});

// ------------------------------------------------------------------ start-up

test('start online: /me replaces the stored claims', async () => {
  storage.set('userToken', 'tok');
  storage.set('userInfo', JSON.stringify(signed()));
  const updated = plain({ is_manager: true });
  globalThis.__client.get = async (url, config) => {
    assert.equal(url, '/auth/me/');
    assert.ok(config.timeout > 0);
    return { data: signed(updated) };
  };
  assert.equal(await bootstrapSession(), 'ok');
  assert.equal(JSON.parse(storage.get('userInfo')).is_manager, true);
});

test('start offline: stored claims used while the signature is valid', async () => {
  storage.set('userToken', 'tok');
  storage.set('userInfo', JSON.stringify(signed()));
  globalThis.__client.get = async () => { throw new Error('Network Error'); };
  assert.equal(await bootstrapSession(), 'ok');
  assert.equal(storage.get('userToken'), 'tok');
});

test('start with an edited stored copy -> logout even when online', async () => {
  storage.set('userToken', 'tok');
  storage.set('userInfo', JSON.stringify({ ...signed(), role: 'SUPER_ADMIN' }));
  globalThis.__client.get = async () => ({ data: signed() });
  assert.equal(await bootstrapSession(), 'invalid');
  assert.equal(storage.has('userToken'), false);
  assert.equal(globalThis.__clientCalls.length, 0);
});

test('start with a copy from an older app version: upgraded from /me online, logout offline', async () => {
  storage.set('userToken', 'tok');
  storage.set('userInfo', JSON.stringify(plain()));
  globalThis.__client.get = async () => ({ data: signed() });
  assert.equal(await bootstrapSession(), 'ok');
  assert.ok(JSON.parse(storage.get('userInfo')).user_claims);

  storage.set('userInfo', JSON.stringify(plain()));
  globalThis.__client.get = async () => { throw new Error('Network Error'); };
  assert.equal(await bootstrapSession(), 'invalid');
  assert.equal(storage.has('userToken'), false);
});

test('start: 401 is left to the client interceptor; no token -> login', async () => {
  storage.set('userToken', 'tok');
  storage.set('userInfo', JSON.stringify(signed()));
  globalThis.__client.get = async () => { const e = new Error('401'); e.response = { status: 401 }; throw e; };
  assert.equal(await bootstrapSession(), 'expired');
  storage.clear();
  assert.equal(await bootstrapSession(), 'login');
});

// ------------------------------------------------------------------ 403

test('403: alert + /me refresh, throttled to once per 10 s, silent for background work', async () => {
  let t = 0;
  const alerts = [];
  let refreshes = 0;
  let active = true;
  const report = createForbiddenReporter({
    now: () => t, alert: (title) => alerts.push(title), refresh: () => { refreshes++; }, isAppActive: () => active,
  });
  assert.equal(report({ url: 'crm/leads/', method: 'get' }), true);
  await sleep(0);
  assert.deepEqual(alerts, ['Not authorised']);
  assert.equal(refreshes, 1);

  t = 5_000;
  assert.equal(report({ url: 'crm/leads/', method: 'post' }), false); // throttled
  t = 10_001;
  for (const url of ['telephony/active-call/', 'crm/interactions/12/', 'auth/me/', 'notifications/unread/', 'x/sync/']) {
    assert.equal(report({ url, method: 'get' }), false, url);
  }
  assert.equal(report({ url: 'crm/leads/', skipForbidden: true }), false);
  assert.equal(report({ url: 'crm/leads/', background: true }), false);
  active = false;
  assert.equal(report({ url: 'crm/leads/' }), false); // app in background
  active = true;
  assert.equal(report({ url: 'hrms/payroll/', method: 'patch' }), true);
  await sleep(0);
  assert.equal(alerts.length, 2);
  assert.equal(refreshes, 2);
});

test('403 background classification', () => {
  assert.equal(isBackgroundRequest({ url: 'telephony/click-to-call/' }), true);
  assert.equal(isBackgroundRequest({ url: '/auth/expo-token/' }), true);
  assert.equal(isBackgroundRequest({ url: 'crm/leads/' }), false);
  assert.equal(isBackgroundRequest({ url: 'auth/management/users/' }), false);
});
