// src/api/secureLogin.js
// Encrypts passwords before they leave the browser (RSA-OAEP, SHA-256) - see backend/users/login_crypto.py.
// Request bodies carry { enc, kid } instead of the plain-text fields; the server decrypts them and
// burns the one-time nonce, so a captured request can't be replayed.
import api from './axios';

const pemToDer = (pem) =>
    Uint8Array.from(atob(pem.replace(/-----[^-]+-----|\s/g, '')), (c) => c.charCodeAt(0));

const toBase64 = (buf) => {
    let s = '';
    new Uint8Array(buf).forEach((b) => (s += String.fromCharCode(b)));
    return btoa(s);
};

// Encrypts { name: value } and returns { enc, kid } to spread into a request body.
export async function encryptFields(fields) {
    // WebCrypto only exists in secure contexts: HTTPS, or http://localhost during development.
    if (!window.crypto?.subtle) {
        throw new Error('Secure sign-in requires HTTPS.');
    }

    // 1. Public key, key id and a one-time nonce
    const { data } = await api.get('auth/public-key/');
    const { public_key, kid, nonce } = data;

    // 2. Encrypt with RSA-OAEP (SHA-256)
    const key = await crypto.subtle.importKey(
        'spki',
        pemToDer(public_key),
        { name: 'RSA-OAEP', hash: 'SHA-256' },
        false,
        ['encrypt']
    );

    const payload = new TextEncoder().encode(JSON.stringify({ nonce, fields }));
    const maxBytes = key.algorithm.modulusLength / 8 - 2 * 32 - 2; // OAEP-SHA-256 limit
    if (payload.length > maxBytes) {
        throw new Error('The password is too long.');
    }

    const cipher = await crypto.subtle.encrypt({ name: 'RSA-OAEP' }, key, payload);
    return { enc: toBase64(cipher), kid };
}

// Returns a copy of `payload` in which the non-empty `fieldNames` are replaced by { enc, kid }.
// If none of them has a value, the payload is returned unchanged and nothing is fetched.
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
