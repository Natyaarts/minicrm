// Must load before node-forge: forge reads crypto.getRandomValues when it is first imported, and
// without it would fall back to weak randomness for the OAEP seed.
import 'react-native-get-random-values';
import forge from 'node-forge';
import client from './client';

// Encrypts passwords before they leave the phone (RSA-OAEP, SHA-256 for the hash and MGF1) - see
// backend/users/login_crypto.py. Request bodies carry { enc, kid } instead of the plain-text fields.

// Encrypts { name: value } and returns { enc, kid } to spread into a request body.
export async function encryptFields(fields) {
  // 1. Public key, key id and a one-time nonce
  const { data } = await client.get('/auth/public-key/');
  const { public_key, kid, nonce } = data;

  // 2. Encrypt with RSA-OAEP (SHA-256)
  const publicKey = forge.pki.publicKeyFromPem(public_key);
  const payload = forge.util.encodeUtf8(JSON.stringify({ nonce, fields }));
  const maxBytes = Math.ceil(publicKey.n.bitLength() / 8) - 2 * 32 - 2; // OAEP-SHA-256 limit
  if (payload.length > maxBytes) {
    throw new Error('The password is too long.');
  }

  const encrypted = publicKey.encrypt(payload, 'RSA-OAEP', {
    md: forge.md.sha256.create(),
    mgf1: { md: forge.md.sha256.create() },
  });
  return { enc: forge.util.encode64(encrypted), kid };
}

// Returns a copy of `payload` in which the non-empty `fieldNames` are replaced by { enc, kid }.
export async function encryptSensitive(payload, fieldNames = ['password']) {
  const rest = { ...payload };
  const secret = {};
  for (const name of fieldNames) {
    const value = rest[name];
    if (value !== undefined && value !== null && value !== '') {
      secret[name] = String(value);
      delete rest[name];
    }
  }
  if (Object.keys(secret).length === 0) return rest;
  return { ...rest, ...(await encryptFields(secret)) };
}
