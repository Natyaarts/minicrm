// Build-time guard for src/auth/userClaimsKeys.js, used by vite.config.js (and the tests).
// A production bundle without the real production public key would reject every session, so
// `vite build` must fail instead of producing something deployable.
import { createHash } from 'node:crypto';
import { Buffer } from 'node:buffer';

export const PLACEHOLDER = '__PASTE_PRODUCTION_PUBLIC_KEY__';
const START = '// >>> PRODUCTION PUBLIC KEYS >>>';
const END = '// <<< PRODUCTION PUBLIC KEYS <<<';

const fingerprint = (pem) => {
    const der = Buffer.from(pem.replace(/-----[^-]+-----|\\n|\s/g, ''), 'base64');
    return createHash('sha256').update(der).digest('hex').slice(0, 16);
};

/** Returns a list of problems with the production keys in `source` (empty = OK). */
export function productionKeyProblems(source) {
    const start = source.indexOf(START);
    const end = source.indexOf(END);
    if (start === -1 || end === -1 || end < start) return ['production key markers not found'];
    const block = source.slice(start, end);
    const problems = [];
    if (block.includes(PLACEHOLDER)) problems.push(`placeholder ${PLACEHOLDER} is still present`);
    // Comments don't count as keys.
    const code = block.split('\n').filter((line) => !line.trim().startsWith('//')).join('\n');
    const entries = [...code.matchAll(/kid:\s*'([^']+)'\s*,\s*pem:\s*`([^`]+)`/g)];
    if (entries.length === 0) problems.push('no production public key entry');
    for (const [, kid, pem] of entries) {
        if (!pem.includes('BEGIN PUBLIC KEY')) problems.push(`key ${kid}: not a PEM public key`);
        else if (fingerprint(pem) !== kid) problems.push(`key ${kid}: kid does not match the key fingerprint ${fingerprint(pem)}`);
    }
    return problems;
}
