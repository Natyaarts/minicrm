// src/auth/userClaims.js
// Verifies the signed `user_claims` (RS256 JWT) that /api/auth/me/ and /api/auth/login/ return, so an
// edited response (e.g. through a proxy) cannot make admin menus appear. See backend/users/user_claims.py.
//
// This is UI integrity only. The backend authorises every request from the database user behind the
// token and never reads these claims.
//
// - The signature, `alg` (RS256 only) and `kid` (must be an embedded key) are checked with WebCrypto.
// - `exp` is NOT enforced: the session lives as long as the token, and /me is re-fetched on every load.
// - The plain fields of the response must equal the claims, otherwise the session is rejected.
// - The user's id, role, permissions, sales_section and is_manager are taken ONLY from the claims.

// The trusted keys live in userClaimsKeys.js (production key + a dev-only key under import.meta.env.DEV)
// and are passed in as { keys }. Without keys every token is rejected (fails closed).

export const CLAIM_FIELDS = ['id', 'role', 'sales_section', 'permissions', 'is_manager'];
// The other fields of UserSerializer, copied from the plain response for display only.
export const DISPLAY_FIELDS = [
    'username', 'email', 'first_name', 'last_name', 'phone_number',
    'teacher_batches_details', 'total_classes_conducted', 'lms_teacher_id',
    // UI only (shows the Campaign "Add Lead Manually" button); the backend checks access on every request
    'can_add_manual_lead',
];

export class UserClaimsError extends Error {
    constructor(code, message) {
        super(message || code);
        this.name = 'UserClaimsError';
        this.code = code; // missing | malformed | alg | kid | signature | shape | mismatch | crypto_unavailable
    }
}

const getSubtle = () => globalThis.crypto?.subtle;

// WebCrypto only exists in secure contexts: HTTPS, or http://localhost / 127.0.0.1 during development.
export const isCryptoAvailable = () => Boolean(getSubtle());

const base64UrlToBytes = (part) => {
    if (typeof part !== 'string' || !/^[A-Za-z0-9_-]*$/.test(part)) {
        throw new UserClaimsError('malformed');
    }
    const b64 = part.replace(/-/g, '+').replace(/_/g, '/') + '='.repeat((4 - (part.length % 4)) % 4);
    return Uint8Array.from(atob(b64), (c) => c.charCodeAt(0));
};

const decodeJson = (part) => {
    try {
        return JSON.parse(new TextDecoder().decode(base64UrlToBytes(part)));
    } catch {
        throw new UserClaimsError('malformed');
    }
};

const pemToDer = (pem) => Uint8Array.from(atob(pem.replace(/-----[^-]+-----|\s/g, '')), (c) => c.charCodeAt(0));

export async function computeKid(pem) {
    const digest = new Uint8Array(await getSubtle().digest('SHA-256', pemToDer(pem)));
    return Array.from(digest, (b) => b.toString(16).padStart(2, '0')).join('').slice(0, 16);
}

const keyCache = new Map(); // pem -> Promise<CryptoKey>
const importKey = (pem) => {
    if (!keyCache.has(pem)) {
        keyCache.set(pem, getSubtle().importKey(
            'spki', pemToDer(pem), { name: 'RSASSA-PKCS1-v1_5', hash: 'SHA-256' }, false, ['verify'],
        ));
    }
    return keyCache.get(pem);
};

// Key-order-independent comparison of JSON values.
const canonical = (value) => {
    if (Array.isArray(value)) return `[${value.map(canonical).join(',')}]`;
    if (value && typeof value === 'object') {
        return `{${Object.keys(value).sort().map((k) => `${JSON.stringify(k)}:${canonical(value[k])}`).join(',')}}`;
    }
    return JSON.stringify(value === undefined ? null : value);
};
export const sameJson = (a, b) => canonical(a) === canonical(b);

const isPlainObject = (v) => Boolean(v) && typeof v === 'object' && !Array.isArray(v);

const checkShape = (claims) => {
    const ok = isPlainObject(claims)
        && Number.isInteger(claims.id)
        && typeof claims.role === 'string' && claims.role.length > 0
        && (claims.sales_section === null || typeof claims.sales_section === 'string')
        && isPlainObject(claims.permissions)
        && typeof claims.is_manager === 'boolean';
    if (!ok) throw new UserClaimsError('shape');
};

/** Verify the compact JWT; return its claims or throw UserClaimsError. */
export async function verifyClaimsToken(token, { keys = [] } = {}) {
    if (!isCryptoAvailable()) throw new UserClaimsError('crypto_unavailable');
    if (typeof token !== 'string' || !token) throw new UserClaimsError('missing');
    const parts = token.split('.');
    if (parts.length !== 3) throw new UserClaimsError('malformed');
    const [headerB64, payloadB64, signatureB64] = parts;

    const header = decodeJson(headerB64);
    if (!isPlainObject(header) || header.alg !== 'RS256') throw new UserClaimsError('alg');
    const entry = keys.find((k) => typeof header.kid === 'string' && k.kid === header.kid);
    if (!entry) throw new UserClaimsError('kid');

    let valid = false;
    try {
        valid = await getSubtle().verify(
            { name: 'RSASSA-PKCS1-v1_5' },
            await importKey(entry.pem),
            base64UrlToBytes(signatureB64),
            new TextEncoder().encode(`${headerB64}.${payloadB64}`),
        );
    } catch {
        valid = false;
    }
    if (!valid) throw new UserClaimsError('signature');

    const claims = decodeJson(payloadB64);
    checkShape(claims);
    return claims;
}

/**
 * Verify `token` and check it against the plain user fields of the same response. Returns the user to
 * use in the app: the plain fields for display (names, email...) with id, role, permissions,
 * sales_section and is_manager replaced by the verified claims. Throws UserClaimsError.
 */
export async function buildVerifiedUser(plainUser, token, options) {
    if (!isPlainObject(plainUser)) throw new UserClaimsError('missing');
    const claims = await verifyClaimsToken(token, options);
    for (const field of CLAIM_FIELDS) {
        if (!(field in plainUser) || !sameJson(plainUser[field], claims[field])) {
            throw new UserClaimsError('mismatch');
        }
    }
    // Whitelist: a field the backend never sends (e.g. is_superuser, which checkPermission honours)
    // cannot be smuggled in by editing the response.
    const user = {};
    for (const field of DISPLAY_FIELDS) {
        if (field in plainUser) user[field] = plainUser[field];
    }
    for (const field of CLAIM_FIELDS) user[field] = claims[field];
    return user;
}
