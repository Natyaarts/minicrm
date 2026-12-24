// src/auth/access.js
// Shared menu/route access rules. The Sidebar uses checkPermission() to decide which items to show and
// AccessRoute uses the same function to guard admin routes, so a hidden menu item can't be opened by
// typing its URL. UI only: the backend authorises every API call on its own (403).
//
// `user` must be the verified user from AuthContext (built from signed user_claims).

// Moved unchanged from Sidebar.jsx.
export const checkPermission = (user, item) => {
    if (!user) return false;
    if (item.superAdminOnly) return user.role === 'SUPER_ADMIN';
    if (['SUPER_ADMIN', 'ADMIN'].includes(user.role) || user.is_superuser) return true;
    if (user.role === 'TEAM_LEAD' && (item.module === 'SALES' || item.module?.startsWith('CRM_'))) return true;
    if (item.label === 'Dashboard' && user.role === 'STUDENT') return false;
    if (item.label === 'Teacher Module' && user.role === 'TEACHER') return true;
    if (item.label === 'Teacher Module' && user.role !== 'SUPER_ADMIN') return false;

    if (item.label === 'Mentor Module' && user.role === 'MENTOR') return true;

    // Allow Employees to see relevant HRMS modules
    const employeeModules = ['Workforce Hub', 'Attendance', 'Leave Management', 'Tasks', 'Performance Reviews', 'Payroll', 'Asset Management', 'Employee Lifecycle'];
    if (employeeModules.includes(item.label) && user.role === 'EMPLOYEE') return true;

    const isSalesRole = ['SALES', 'TEAM_LEAD', 'SALES_HEAD', 'SALES_MANAGER', 'MANAGER', 'SALES_LEAD'].includes(user.role);
    const isManager = ['SUPER_ADMIN', 'ADMIN', 'TEAM_LEAD', 'SALES_HEAD', 'SALES_MANAGER', 'MANAGER', 'SALES_LEAD'].includes(user.role) || user.is_manager;

    // Restrict manager-only CRM modules (Campaigns & Team Reports) for non-manager users
    const managerOnlyCrmModuleKeys = ['CRM_CAMPAIGNS', 'CRM_REPORTS'];
    if (managerOnlyCrmModuleKeys.includes(item.module)) {
        if (!isManager) return false;
        const explicitPerm = user.permissions?.[item.module];
        if (explicitPerm !== undefined) return explicitPerm.view === true;
        return isSalesRole;
    }

    // Allow BDE Executives (SALES) and Sales Managers access to core CRM modules
    const bdeCrmModuleKeys = ['SALES', 'CRM_DASHBOARD', 'CRM_PIPELINE', 'CRM_LEADS_TABLE', 'CRM_TASKS', 'CRM_CALL_ANALYTICS'];
    if (isSalesRole && bdeCrmModuleKeys.includes(item.module)) {
        const explicitPerm = user.permissions?.[item.module];
        if (explicitPerm !== undefined) return explicitPerm.view === true;
        return true;
    }

    if (item.module === 'COMMON') return true;

    const modulePerms = user.permissions?.[item.module];
    return modulePerms?.view === true;
};

// Admin routes the sidebar hides from users without access. The Sidebar builds its items for these
// paths from this table, so the menu and the route guard can't drift apart.
// `/admin` has no menu item; it renders the same AdminModule as `/crm/builder` and gets its rule.
export const ADMIN_ROUTES = {
    '/crm/builder': { label: 'App Creator', path: '/crm/builder', module: 'ADMIN' },
    '/admin': { label: 'App Creator', path: '/admin', module: 'ADMIN' },
    '/users': { label: 'Staff Directory', path: '/users', module: 'STAFF_DIRECTORY' },
    '/finance': { label: 'Finance Manager', path: '/finance', module: 'ADMIN' },
    '/admin/smartflo-agents': { label: 'Smartflo Agents', path: '/admin/smartflo-agents', module: 'ADMIN', superAdminOnly: true },
    '/admin/app-icon': { label: 'App Icon', path: '/admin/app-icon', module: 'ADMIN', superAdminOnly: true },
    '/admin/enrollment': { label: 'Enrollment Settings', path: '/admin/enrollment', module: 'ADMIN' },
};

export const canAccessRoute = (user, path) => {
    const item = ADMIN_ROUTES[path];
    return item ? checkPermission(user, item) : Boolean(user);
};

// Where an unauthorised user is sent: students to their portal, everyone else to the dashboard.
export const homePathFor = (user) => (user?.role === 'STUDENT' ? '/student' : '/');

// What the Layout does with a 403 from the API (requests sent with skipForbidden never get here).
// GET (page data denied): go home and toast. Writes: toast only, so the form keeps its input.
// Both re-fetch /auth/me/ (rate-limited in AuthContext) so stale menus catch up with the server.
export const forbiddenReaction = ({ method, pathname, user }) => {
    const isRead = (method || 'get').toLowerCase() === 'get';
    const home = homePathFor(user);
    return {
        redirectTo: isRead && pathname !== home ? home : null,
        toast: isRead ? 'Not authorised' : 'Not authorised to perform this action.',
        refreshUser: true,
    };
};
