import api from '../api/axios';

// Roles allowed to tick "Also transfer lead ownership to the task assignee".
// Mirrors the role/is_manager part of the backend's can_transfer_lead_ownership (check_is_sales_manager);
// the backend enforces it too (403 for anyone else).
const TRANSFER_OWNERSHIP_ROLES = ['SUPER_ADMIN', 'ADMIN', 'TEAM_LEAD', 'SALES_HEAD', 'SALES_MANAGER', 'MANAGER', 'SALES_LEAD'];

export const canTransferLeadOwnership = (user) =>
    TRANSFER_OWNERSHIP_ROLES.includes(user?.role) || Boolean(user?.is_manager);

// Asks the backend (dry run) which leads would change owner, then confirms with the breakdown,
// e.g. "50 leads will move: 20 from A, 18 from E, 12 from F. Continue?"
// Resolves to true when the user confirms. Errors from the dry run (e.g. 403) are thrown to the caller.
export const confirmOwnershipTransfer = async (url, payload) => {
    const res = await api.post(url, { ...payload, transfer_ownership: true, dry_run: true });
    const message = res.data?.transfer_preview?.message || 'No leads will change owner.';
    return window.confirm(`${message}

Continue?`);
};
