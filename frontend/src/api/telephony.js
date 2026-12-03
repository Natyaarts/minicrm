import api from './axios';

/**
 * Tata Smartflo telephony (sales only). Everything here is inert unless the backend says
 * { enabled: true } for the signed-in user (SMARTFLO_ENABLED + an enabled TelephonyAgent).
 */

const DISABLED = { enabled: false, did_number: null, smartflo_numbers: [] };
let configPromise = null;
let configToken = null;

/** Cached per sign-in (keyed by the auth token); any error counts as "disabled". */
export const getTelephonyConfig = () => {
    const token = localStorage.getItem('token');
    if (!token) return Promise.resolve(DISABLED);
    if (!configPromise || configToken !== token) {
        configToken = token;
        configPromise = api.get('telephony/config/')
            .then((res) => ({ ...DISABLED, ...(res.data || {}) }))
            .catch(() => {
                configPromise = null; // retry on the next call
                return DISABLED;
            });
    }
    return configPromise;
};

export const clickToCall = (leadId) => api.post('telephony/click-to-call/', { lead_id: leadId });

let unmatchedPromise = null;

/** The user's Smartflo calls without a lead, keyed by LeadInteraction id (shared by all rows on a page). */
export const getUnmatchedSmartfloCalls = (refresh = false) => {
    if (refresh || !unmatchedPromise) {
        unmatchedPromise = getTelephonyConfig().then((cfg) => {
            if (!cfg.enabled) return new Map();
            return api.get('telephony/calls/unmatched/')
                .then((res) => new Map((res.data?.results || []).map((c) => [c.interaction_id, c])))
                .catch(() => new Map());
        });
    }
    return unmatchedPromise;
};

export const createLeadFromCall = (callId, firstName = '', lastName = '') =>
    api.post(`telephony/calls/${callId}/create-lead/`, { first_name: firstName, last_name: lastName })
        .then((res) => {
            unmatchedPromise = null;
            return res;
        });

/** A user-facing message for a failed telephony request. */
export const telephonyErrorMessage = (err, fallback = 'Could not start the Smartflo call.') =>
    err?.response?.data?.error || fallback;

/* ---- SUPER_ADMIN: Smartflo agents page ---- */
export const listSmartfloAgents = () => api.get('telephony/agents/');
export const listSmartfloAgentEligibleUsers = () => api.get('telephony/agents/eligible-users/');
export const listSmartfloAgentChanges = () => api.get('telephony/agents/changes/');
export const createSmartfloAgent = (data) => api.post('telephony/agents/', data);
export const updateSmartfloAgent = (id, data) => api.patch(`telephony/agents/${id}/`, data);
export const toggleSmartfloAgent = (id, isEnabled) => api.post(`telephony/agents/${id}/toggle/`, { is_enabled: isEnabled });
export const checkSmartfloAgentDelete = (id) => api.get(`telephony/agents/${id}/delete-check/`);
export const deleteSmartfloAgent = (id) => api.delete(`telephony/agents/${id}/`);
