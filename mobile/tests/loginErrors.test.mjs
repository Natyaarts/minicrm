// Run: node --test "tests/*.test.mjs"
// Error messages of loginUser (src/api/auth.js): a failure on the phone before any request is sent
// (e.g. the native random-values module missing from the build, so encryption throws) must not be
// reported as "Server error". A throwaway RSA key is generated per run; no key is committed.
import { test, beforeEach, afterEach } from 'node:test';
import assert from 'node:assert/strict';
import { register } from 'node:module';
import { generateKeyPairSync } from 'node:crypto';
import forge from 'node-forge';

register('./support/rn-loader.mjs', import.meta.url);

const {
  loginUser, LOGIN_DEVICE_ERROR_MESSAGE, LOGIN_SERVER_ERROR_MESSAGE, LOGIN_NETWORK_ERROR_MESSAGE,
  LOGIN_FAILED_MESSAGE,
} = await import('../src/api/auth.js');

const { publicKey } = generateKeyPairSync('rsa', { modulusLength: 3072 });
const PEM = publicKey.export({ type: 'spki', format: 'pem' });
const keyResponse = { data: { public_key: PEM, kid: 'testkid', nonce: 'n'.repeat(43) } };

const httpError = (status, data = {}) => Object.assign(new Error(`Request failed with status code ${status}`), {
  isAxiosError: true, request: {}, response: { status, data },
});

const realGetBytes = forge.random.getBytes;
const realConsoleError = console.error;
let consoleErrors;

beforeEach(() => {
  globalThis.__clientCalls = [];
  globalThis.__client = { get: async () => keyResponse };
  consoleErrors = [];
  console.error = (...args) => consoleErrors.push(args);
});

afterEach(() => {
  forge.random.getBytes = realGetBytes;
  console.error = realConsoleError;
});

const posts = () => globalThis.__clientCalls.filter((c) => c.method === 'post');

test('encryption failing on the phone: device message, real error logged, no POST', async () => {
  // What the polyfill throws when org.linusu.RNGetRandomValuesPackage is not in the build
  forge.random.getBytes = () => { throw new Error('Native module not found'); };
  const result = await loginUser('bde', 'secret-password');
  assert.deepEqual(result, { success: false, error: LOGIN_DEVICE_ERROR_MESSAGE });
  assert.equal(posts().length, 0);
  assert.equal(consoleErrors.length, 1);
  assert.ok(consoleErrors[0].includes('Native module not found'));
  assert.ok(!JSON.stringify(consoleErrors).includes('secret-password'));
});

test('bad public key (local error, no HTTP response): device message', async () => {
  globalThis.__client.get = async () => ({ data: { public_key: 'not a pem', kid: 'k', nonce: 'n' } });
  const result = await loginUser('bde', 'pw');
  assert.equal(result.error, LOGIN_DEVICE_ERROR_MESSAGE);
});

test('500 response: "Server error"', async () => {
  globalThis.__client.post = async () => { throw httpError(500, '<html>Internal Server Error</html>'); };
  const result = await loginUser('bde', 'pw');
  assert.equal(posts().length, 1); // encryption worked, the request was sent
  assert.equal(result.error, LOGIN_SERVER_ERROR_MESSAGE);
  assert.equal(result.error, 'Server error. Please try again.');
});

test('503 from the public-key endpoint uses its detail', async () => {
  globalThis.__client.get = async () => { throw httpError(503, { detail: 'Secure sign-in is temporarily unavailable. Please try again later.' }); };
  const result = await loginUser('bde', 'pw');
  assert.equal(result.error, 'Secure sign-in is temporarily unavailable. Please try again later.');
});

test('wrong password (400 Invalid Credentials) shows the server message', async () => {
  globalThis.__client.post = async () => { throw httpError(400, { error: 'Invalid Credentials' }); };
  const result = await loginUser('bde', 'wrong');
  assert.equal(result.error, 'Invalid Credentials');
});

test('4xx without a message is not called a server error', async () => {
  globalThis.__client.post = async () => { throw httpError(404, ''); };
  const result = await loginUser('bde', 'pw');
  assert.equal(result.error, LOGIN_FAILED_MESSAGE);
});

test('request sent but no answer (offline): connection message', async () => {
  globalThis.__client.get = async () => { throw Object.assign(new Error('Network Error'), { isAxiosError: true, request: {} }); };
  const result = await loginUser('bde', 'pw');
  assert.equal(result.error, LOGIN_NETWORK_ERROR_MESSAGE);
});
