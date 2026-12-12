// Run: node --test   (from frontend/)
// Signed user claims (src/auth/userClaims.js), the shared access rules (src/auth/access.js) and the
// 403 reaction. A throwaway RSA key is generated per run; no key is committed.
import test from 'node:test';
import assert from 'node:assert/strict';
import { generateKeyPairSync, sign } from 'node:crypto';
import { Buffer } from 'node:buffer';

import {
    buildVerifiedUser, computeKid, verifyClaimsToken, sameJson, UserClaimsError,
} from './src/auth/userClaims.js';
import { productionKeyProblems, PLACEHOLDER } from './scripts/checkUserClaimsKeys.js';
import { readFileSync } from 'node:fs';
import { checkPermission, canAccessRoute, homePathFor, forbiddenReaction, ADMIN_ROUTES } from './src/auth/access.js';

const b64url = (buf) => Buffer.from(buf).toString('base64url');
const { publicKey, privateKey } = generateKeyPairSync('rsa', { modulusLength: 2048 });
const PEM = publicKey.export({ type: 'spki', format: 'pem' });
const KID = await computeKid(PEM);
const KEYS = [{ kid: KID, pem: PEM }];
const other = generateKeyPairSync('rsa', { modulusLength: 2048 });

function makeToken(claims, { header = {}, key = privateKey } = {}) {
    const h = b64url(JSON.stringify({ alg: 'RS256', typ: 'JWT', kid: KID, ...header }));
    const p = b64url(JSON.stringify(claims));
    const sig = sign('sha256', Buffer.from(`${h}.${p}`), key);
    return `${h}.${p}.${b64url(sig)}`;
}

const SALES_PERMS = { SALES: { view: true, add: true, edit: true, delete: false }, CRM_DASHBOARD: { view: true, add: true, edit: true, delete: false } };
const plainSales = () => ({
    id: 12, username: 'bde1', email: 'b@x.org', first_name: 'B', last_name: 'D', role: 'SALES',
    sales_section: 'REGULAR', phone_number: '1', permissions: SALES_PERMS, teacher_batches_details: [],
    total_classes_conducted: 0, lms_teacher_id: null, is_manager: false,
});
const claimsOf = (u) => ({ id: u.id, role: u.role, sales_section: u.sales_section, permissions: u.permissions, is_manager: u.is_manager, iat: 1, exp: 2 });

const rejects = (promise, code) => assert.rejects(promise, (e) => e instanceof UserClaimsError && e.code === code);

test('valid claims build the user from the claims', async () => {
    const plain = plainSales();
    const user = await buildVerifiedUser(plain, makeToken(claimsOf(plain)), { keys: KEYS });
    assert.equal(user.role, 'SALES');
    assert.equal(user.id, 12);
    assert.equal(user.first_name, 'B');
    assert.deepEqual(user.permissions, SALES_PERMS);
    assert.equal('user_claims' in user, false);
});

test('exp in the past is ignored (no logout based on exp)', async () => {
    const plain = plainSales();
    const token = makeToken({ ...claimsOf(plain), iat: 1, exp: 2 }); // 1970
    assert.equal((await buildVerifiedUser(plain, token, { keys: KEYS })).role, 'SALES');
});

test('Burp: role edited in the plain response -> mismatch', async () => {
    const plain = plainSales();
    const token = makeToken(claimsOf(plain));
    await rejects(buildVerifiedUser({ ...plain, role: 'SUPER_ADMIN' }, token, { keys: KEYS }), 'mismatch');
    await rejects(buildVerifiedUser({ ...plain, is_manager: true }, token, { keys: KEYS }), 'mismatch');
    await rejects(buildVerifiedUser({ ...plain, permissions: { ...SALES_PERMS, ADMIN: { view: true } } }, token, { keys: KEYS }), 'mismatch');
    await rejects(buildVerifiedUser({ ...plain, id: 1 }, token, { keys: KEYS }), 'mismatch');
    const withoutRole = { ...plain };
    delete withoutRole.role;
    await rejects(buildVerifiedUser(withoutRole, token, { keys: KEYS }), 'mismatch');
});

test('Burp: role edited in the plain response AND in the claims payload -> bad signature', async () => {
    const plain = plainSales();
    const [h, , s] = makeToken(claimsOf(plain)).split('.');
    const forged = b64url(JSON.stringify({ ...claimsOf(plain), role: 'SUPER_ADMIN' }));
    await rejects(buildVerifiedUser({ ...plain, role: 'SUPER_ADMIN' }, `${h}.${forged}.${s}`, { keys: KEYS }), 'signature');
});

test('extra privilege fields in the plain response are dropped', async () => {
    const plain = { ...plainSales(), is_superuser: true, is_staff: true };
    const user = await buildVerifiedUser(plain, makeToken(claimsOf(plainSales())), { keys: KEYS });
    assert.equal(user.is_superuser, undefined);
    assert.equal(checkPermission(user, ADMIN_ROUTES['/finance']), false);
});

test('missing, malformed, wrong alg, unknown kid or foreign key are rejected', async () => {
    const plain = plainSales();
    await rejects(buildVerifiedUser(plain, undefined, { keys: KEYS }), 'missing');
    await rejects(buildVerifiedUser(plain, 'a.b', { keys: KEYS }), 'malformed');
    await rejects(buildVerifiedUser(plain, '!!.??.**', { keys: KEYS }), 'malformed');
    await rejects(buildVerifiedUser(plain, makeToken(claimsOf(plain), { header: { alg: 'none' } }), { keys: KEYS }), 'alg');
    await rejects(buildVerifiedUser(plain, makeToken(claimsOf(plain), { header: { alg: 'HS256' } }), { keys: KEYS }), 'alg');
    await rejects(buildVerifiedUser(plain, makeToken(claimsOf(plain), { header: { kid: 'ffffffffffffffff' } }), { keys: KEYS }), 'kid');
    await rejects(buildVerifiedUser(plain, makeToken(claimsOf(plain), { key: other.privateKey }), { keys: KEYS }), 'signature');
    await rejects(buildVerifiedUser(plain, makeToken({ id: '12', role: 'SALES' }), { keys: KEYS }), 'shape');
});

test('no embedded key -> every session is rejected (fails closed)', async () => {
    const plain = plainSales();
    await rejects(verifyClaimsToken(makeToken(claimsOf(plain)), { keys: [] }), 'kid');
});

const KEYS_SOURCE = readFileSync(new URL('./src/auth/userClaimsKeys.js', import.meta.url), 'utf8');

test('dev key sits only inside the import.meta.env.DEV branch, after the production block', () => {
    const devBranch = KEYS_SOURCE.indexOf('if (import.meta.env.DEV) {');
    assert.ok(devBranch > KEYS_SOURCE.indexOf('// <<< PRODUCTION PUBLIC KEYS <<<'));
    assert.ok(KEYS_SOURCE.indexOf("kid: 'dev-1'") > devBranch);
    assert.equal(KEYS_SOURCE.split("kid: 'dev-1'").length, 2);
});

test('build guard: placeholder / missing / wrong-kid production keys block the build', async () => {
    const wrap = (inner) => `// >>> PRODUCTION PUBLIC KEYS >>>\nexport const PRODUCTION_PUBLIC_KEYS = [\n${inner}\n];\n// <<< PRODUCTION PUBLIC KEYS <<<`;
    assert.ok(productionKeyProblems(wrap(`    // ${PLACEHOLDER}`)).length > 0);
    assert.ok(productionKeyProblems(wrap('')).length > 0);
    assert.ok(productionKeyProblems(wrap("    { kid: 'ffffffffffffffff', pem: `" + PEM + '` },')).length > 0);
    assert.deepEqual(productionKeyProblems(wrap(`    { kid: '${KID}', pem: \`${PEM}\` },`)), []);
    // Current state of the real file: placeholder still there until the server key is pasted.
    const realProblems = productionKeyProblems(KEYS_SOURCE);
    if (KEYS_SOURCE.includes(`// ${PLACEHOLDER}`)) assert.ok(realProblems.length > 0);
    else assert.deepEqual(realProblems, []);
});

test('sameJson ignores key order', () => {
    assert.equal(sameJson({ a: 1, b: { c: 2, d: 3 } }, { b: { d: 3, c: 2 }, a: 1 }), true);
    assert.equal(sameJson({ a: 1 }, { a: '1' }), false);
});

// ------------------------------------------------------------------ menus and routes per role

const SIDEBAR_ITEMS = [
    { label: 'Dashboard', path: '/', module: 'COMMON' },
    { label: 'Academic Hierarchy', path: '/academic', module: 'ACADEMIC_HIERARCHY' },
    { label: 'Coordinator Module', path: '/academic-coordinator', module: 'COORDINATOR' },
    { label: 'Teacher Module', path: '/teacher', module: 'TEACHER' },
    { label: 'Courses', path: '/courses', module: 'COURSES' },
    { label: 'Analytics', path: '/analytics', module: 'ANALYTICS' },
    { label: 'Master Calendar', path: '/calendar', module: 'COMMON' },
    { label: 'Dashboard', path: '/crm/dashboard', module: 'CRM_DASHBOARD' },
    { label: 'Campaigns', path: '/crm/campaigns', module: 'CRM_CAMPAIGNS' },
    { label: 'Pipeline', path: '/crm/pipeline', module: 'CRM_PIPELINE' },
    { label: 'Leads Table', path: '/crm/leads', module: 'CRM_LEADS_TABLE' },
    { label: 'Tasks', path: '/crm/assigned-tasks', module: 'CRM_TASKS' },
    { label: 'Reminders', path: '/crm/reminders', module: 'CRM_TASKS' },
    { label: 'Team Reports', path: '/crm/reports', module: 'CRM_REPORTS' },
    { label: 'Call Analytics', path: '/crm/analytics', module: 'CRM_CALL_ANALYTICS' },
    { label: 'Mentor Module', path: '/mentor', module: 'MENTOR' },
    { label: 'Student Portal', path: '/student', module: 'STUDENT' },
    ADMIN_ROUTES['/crm/builder'],
    { label: 'Workforce Hub', path: '/hrms', module: 'WORKFORCE' },
    { label: 'Attendance', path: '/hrms/attendance', module: 'ATTENDANCE' },
    { label: 'Payroll', path: '/hrms/payroll', module: 'PAYROLL' },
    { label: 'Leave Management', path: '/hrms/leaves', module: 'LEAVES' },
    ADMIN_ROUTES['/users'],
    ADMIN_ROUTES['/finance'],
    ADMIN_ROUTES['/admin/smartflo-agents'],
];
const visible = (user) => SIDEBAR_ITEMS.filter((i) => checkPermission(user, i)).map((i) => `${i.path}`).sort();
const crmDefaults = (mgr) => Object.fromEntries(
    ['SALES', 'CRM_DASHBOARD', 'CRM_PIPELINE', 'CRM_LEADS_TABLE', 'CRM_TASKS', 'CRM_CALL_ANALYTICS', ...(mgr ? ['CRM_CAMPAIGNS', 'CRM_REPORTS'] : [])]
        .map((m) => [m, { view: true, add: true, edit: true, delete: false }]),
);

test('admin routes and menus per role (expected values = old Sidebar logic)', () => {
    const ADMIN_PATHS = ['/admin', '/crm/builder', '/users', '/finance', '/admin/smartflo-agents'];
    const routes = (u) => ADMIN_PATHS.filter((p) => canAccessRoute(u, p));
    const cases = {
        SUPER_ADMIN: [{ role: 'SUPER_ADMIN', permissions: {}, is_manager: true }, ADMIN_PATHS],
        ADMIN: [{ role: 'ADMIN', permissions: {}, is_manager: true }, ['/admin', '/crm/builder', '/users', '/finance']],
        SALES: [{ role: 'SALES', permissions: crmDefaults(false), is_manager: false }, []],
        'SALES Head - Sales': [{ role: 'SALES', permissions: crmDefaults(true), is_manager: true }, []],
        'SALES Sales Team Lead': [{ role: 'SALES', permissions: crmDefaults(true), is_manager: true }, []],
        MENTOR: [{ role: 'MENTOR', permissions: { MENTOR: { view: true } }, is_manager: false }, []],
        'MENTOR head': [{ role: 'MENTOR', permissions: { MENTOR: { view: true } }, is_manager: true }, []],
        STUDENT: [{ role: 'STUDENT', permissions: { STUDENT: { view: true } }, is_manager: false }, []],
        EMPLOYEE: [{ role: 'EMPLOYEE', permissions: {}, is_manager: false }, []],
        'role with STAFF_DIRECTORY view': [{ role: 'ACADEMIC', permissions: { STAFF_DIRECTORY: { view: true } }, is_manager: false }, ['/users']],
    };
    for (const [name, [user, expected]] of Object.entries(cases)) {
        assert.deepEqual(routes(user), expected, name);
    }

    assert.deepEqual(visible(cases.SALES[0]), ['/', '/calendar', '/crm/analytics', '/crm/assigned-tasks', '/crm/dashboard', '/crm/leads', '/crm/pipeline', '/crm/reminders'].sort());
    assert.deepEqual(visible(cases['SALES Head - Sales'][0]), ['/', '/calendar', '/crm/analytics', '/crm/assigned-tasks', '/crm/campaigns', '/crm/dashboard', '/crm/leads', '/crm/pipeline', '/crm/reminders', '/crm/reports'].sort());
    assert.deepEqual(visible(cases.MENTOR[0]), ['/', '/calendar', '/mentor']);
    assert.deepEqual(visible(cases.STUDENT[0]), ['/calendar', '/student']);
    // The old rule matches 'Tasks' by label, so employees also get the CRM Tasks item; kept unchanged.
    assert.deepEqual(visible(cases.EMPLOYEE[0]), ['/', '/calendar', '/crm/assigned-tasks', '/hrms', '/hrms/attendance', '/hrms/leaves', '/hrms/payroll']);
    assert.equal(visible(cases.SUPER_ADMIN[0]).length, SIDEBAR_ITEMS.length); // super admins see every item
    assert.equal(visible(cases.ADMIN[0]).includes('/admin/smartflo-agents'), false);
});

test('a tampered user built from verified claims sees no admin menu', async () => {
    const plain = plainSales();
    const token = makeToken(claimsOf(plain));
    const user = await buildVerifiedUser(plain, token, { keys: KEYS });
    assert.deepEqual(['/admin', '/users', '/finance'].filter((p) => canAccessRoute(user, p)), []);
});

test('unauthorised users go to /student or /', () => {
    assert.equal(homePathFor({ role: 'STUDENT' }), '/student');
    assert.equal(homePathFor({ role: 'SALES' }), '/');
    assert.equal(homePathFor(null), '/');
});

test('403 reaction: GET redirects home, writes keep the page', () => {
    const sales = { role: 'SALES' };
    assert.deepEqual(forbiddenReaction({ method: 'get', pathname: '/finance', user: sales }), { redirectTo: '/', toast: 'Not authorised', refreshUser: true });
    assert.equal(forbiddenReaction({ method: 'get', pathname: '/', user: sales }).redirectTo, null);
    assert.equal(forbiddenReaction({ method: 'get', pathname: '/x', user: { role: 'STUDENT' } }).redirectTo, '/student');
    for (const method of ['post', 'put', 'patch', 'delete']) {
        const r = forbiddenReaction({ method, pathname: '/crm/leads', user: sales });
        assert.equal(r.redirectTo, null);
        assert.equal(r.refreshUser, true);
        assert.match(r.toast, /^Not authorised/);
    }
});
